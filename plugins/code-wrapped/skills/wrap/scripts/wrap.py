#!/usr/bin/env python3
"""Claude Code Wrapped: aggregate local Claude Code usage into wrap.json + wrap.html (story cards).

Usage: python3 wrap.py [--days 365] [--out DIR]     needs Python 3.9+, stdlib only, reads local files only.
Reads every Claude Code config folder plus optional sources (T3 Code, pi, MCP logs). Each source is optional:
one that is missing or in an unknown format is skipped and reported. Automated sessions (SDK runs in temp or
app-data folders, with no typed prompt) are left out.
"""
import argparse, collections, datetime as dt, functools, glob, json, os, re, sqlite3, time

ap = argparse.ArgumentParser()
ap.add_argument("--days", type=int, default=365)
ap.add_argument("--out", default="claude-wrap")
ap.add_argument("--hide", default="", help="comma-separated repo names to show as 'private repo A', 'B', ... (for sharing)")
args = ap.parse_args()

now = dt.datetime.now().astimezone()
since = now - dt.timedelta(days=args.days)
IDLE = 300  # seconds; gaps longer than this don't count as active time
STOP = set("""a an the to of and or in on for is it this that be with as at by from i you we my me
our your can do does did not no yes ok okay so just also but if then there what how why when where
which will would should could have has had are was were let lets let's it's im i'm dont don't uh um
like one all any some into out up about more use make sure need want now here its they them their
these those get got see go going please""".split())


def ts(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone()


HIDE = {n.strip(): f"private repo {chr(65 + i)}" for i, n in enumerate(x for x in args.hide.split(",") if x.strip())}


def project_of(cwd):
    name = repo_of(cwd)
    return HIDE.get(name, name)


@functools.lru_cache(maxsize=None)
def repo_of(cwd):
    """Repo name for a working folder: worktrees and subfolders map to their main repo."""
    p = re.sub(r"\[\d+m\]", "", (cwd or "").split("/.claude/worktrees/")[0]).rstrip("/")
    if p == os.path.expanduser("~"):
        return "~"
    d = p
    while d and d != os.path.dirname(d):  # walk up past deleted folders to the nearest repo
        g = os.path.join(d, ".git")
        if os.path.isdir(g):
            return os.path.basename(d)
        if os.path.isfile(g):  # worktree: "gitdir: <main>/.git/worktrees/<name>"
            main = open(g).read().split("gitdir:")[-1].strip().split("/.git/")[0]
            return os.path.basename(main)
        d = os.path.dirname(d)
    # Folder gone (deleted worktree): fall back to known worktree layouts.
    for pat in (r"/\.codex/worktrees/[^/]+/([^/]+)", r"/\.supacode/repos/([^/]+)", r"/worktrees/([^/]+)/[^/]+"):
        m = re.search(pat, p)
        if m:
            return m.group(1)
    if p.startswith(os.path.expanduser("~/")) and not os.path.exists(p):  # deleted repo: folder under its nearest surviving parent
        d = p
        while d != os.path.dirname(d) and not os.path.exists(os.path.dirname(d)):
            d = os.path.dirname(d)
        return os.path.basename(d) or "~"
    return os.path.basename(p) or "~"


def prompt_text(msg):
    c = msg.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list) and not any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
        return " ".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    return None


SEEN_LINES = set()  # line uuids: resumed and forked sessions copy earlier lines into a new transcript


def read_session(path):
    s = dict(prompts=[], times=[], usage={}, tools=[], cwd=None, human=False, interrupts=0, slash=[])
    with open(path, errors="ignore") as f:
        for line in f:
            if '"type":"user"' not in line and '"type":"assistant"' not in line:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if "timestamp" not in d:
                continue
            t = ts(d["timestamp"])
            if t < since:
                continue
            s["cwd"] = s["cwd"] or d.get("cwd")
            if d.get("uuid"):
                if d["uuid"] in SEEN_LINES:
                    continue
                SEEN_LINES.add(d["uuid"])
            s["times"].append(t)
            m = d.get("message") or {}
            if d["type"] == "assistant":
                if m.get("usage") and m.get("id"):
                    s["usage"][m["id"]] = (m.get("model"), m["usage"])
                for b in m.get("content") or []:
                    if isinstance(b, dict) and b.get("type") == "tool_use":
                        s["tools"].append((b["name"], b.get("input") or {}))
                continue
            if d.get("isSidechain") or d.get("isMeta"):
                continue
            txt = prompt_text(m)
            if txt is None:
                continue
            if txt.startswith("[Request interrupted"):
                s["interrupts"] += 1
                continue
            if txt.startswith("<command-name>"):
                name = re.search(r"<command-name>/?([^<]+)", txt)
                if name:
                    s["slash"].append(name.group(1))
                continue
            if d.get("turnOrigin") in ("peer", "host_synthetic"):
                s["human"] = True  # started by one of the user's own sessions: count its usage, not its prompts
            if txt.startswith("<") or d.get("turnOrigin") not in ("human", None):
                continue
            if d.get("turnOrigin") == "human" or d.get("promptSource") == "typed":
                s["human"] = True
            s["prompts"].append((t, txt))
    # Subagent runs live beside the session: <session>/subagents/agent-*.jsonl (+ .meta.json with agentType).
    s["subagents"] = []
    for sf in glob.glob(path[:-len(".jsonl")] + "/subagents/*.jsonl"):
        meta = sf[:-len(".jsonl")] + ".meta.json"
        s["subagents"].append((json.load(open(meta)).get("agentType") if os.path.exists(meta) else None) or "unknown")
        for line in open(sf, errors="ignore"):
            if '"type":"assistant"' not in line:
                continue
            try:
                d = json.loads(line)
                t = ts(d["timestamp"])
            except (ValueError, KeyError):
                continue
            if t < since or d.get("uuid") in SEEN_LINES:
                continue
            SEEN_LINES.add(d.get("uuid"))
            s["times"].append(t)
            m = d.get("message") or {}
            if m.get("usage") and m.get("id"):
                s["usage"][m["id"]] = (m.get("model"), m["usage"])
            for b in m.get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    s["tools"].append((b["name"], b.get("input") or {}))
    return s


def active_seconds(times):
    times = sorted(times)
    return sum(min((b - a).total_seconds(), IDLE) for a, b in zip(times, times[1:]))


SPANS = []  # (start, end) of every active stretch, merged at the end so parallel sessions count once


def add_spans(times):
    times = sorted(times)
    SPANS.extend((a, b) for a, b in zip(times, times[1:]) if (b - a).total_seconds() <= IDLE)


def union_hours():
    total, end = 0.0, None
    for a, b in sorted(SPANS):
        if end is None or a > end:
            total += (b - a).total_seconds()
            end = b
        elif b > end:
            total += (b - end).total_seconds()
            end = b
    return total / 3600


t0 = time.time()
HOME = os.path.expanduser("~")
AUTOMATED = ("/private/", "/tmp/", "/var/", "/Library/Application Support/", "/.claude/spares/", "/OpenBot/")


def automated(cwd):
    """Folders where apps, bots and test harnesses run Claude Code on their own (no one typing)."""
    return not cwd or cwd == "/" or (cwd + "/").startswith(AUTOMATED[:3]) or any(a in cwd + "/" for a in AUTOMATED[3:])


def automated_slug(slug):
    """Same test on a projects/ folder name, where '/', ' ' and '.' became '-'."""
    return slug.startswith(tuple(re.sub(r"[/ .]", "-", a)[:-1] for a in AUTOMATED[:3])) or \
        any(re.sub(r"[/ .]", "-", a) in slug + "-" for a in AUTOMATED[3:])


def config_dirs():
    """Every Claude Code config folder: $CLAUDE_CONFIG_DIR, ~/.claude and ~/.claude-* (e.g. a second account)."""
    found = []
    for d in [os.environ.get("CLAUDE_CONFIG_DIR"), os.path.join(HOME, ".claude"), os.path.join(HOME, ".config", "claude"),
              *sorted(glob.glob(os.path.join(HOME, ".claude-*")))]:
        if d and os.path.isdir(d) and any(os.path.exists(os.path.join(d, x)) for x in ("projects", "history.jsonl", "stats-cache.json")):
            d = os.path.realpath(d)
            if d not in found:
                found.append(d)
    return found


CFGS = config_dirs()
tok = collections.Counter()
model_out = collections.Counter()
tools, mcp, skills, agents, slash = (collections.Counter() for _ in range(5))
proj_secs, proj_prompts, proj_sessions = collections.Counter(), collections.Counter(), collections.Counter()
month_prompts, month_proj = collections.Counter(), collections.defaultdict(collections.Counter)
day_prompts = collections.Counter()
heat = [[0] * 24 for _ in range(7)]
words = collections.Counter()
files_touched = set()
sessions = skipped = interrupts = 0
longest = None
prompt_lens = []
active = set()                      # active days from sources without prompts
known_ids = set()                   # session ids seen anywhere (to dedupe MCP-log sessions)
seen_msgs = set()                   # message ids already counted (to dedupe the T3 index)
cfg_full = {}                       # per config: when its surviving transcripts start
cfg_last = {}                       # per config: when its surviving transcripts end
stats_until = {}                    # per config: last day its stats-cache covers
backfill_sessions = backfill_tool_calls = tool_calls = 0
stats_ranges = []                   # (first, last) day of every stats-cache's daily counts
t3_after = {}                       # per config: first day the T3 index adds tokens after its stats-cache
read_files = set()                  # content hashes of history/stats files already read (backup copies)
read_stems = set()                  # transcript session ids already read (same session in two configs)
extra_secs = 0                      # active time from the T3 index
tokens_from = hours_from = agents_from = first_start = None
agents_earlier = mcp_sessions = 0
used = []                           # sources that contributed, for the coverage line


fun = collections.Counter()        # counts behind the joke cards
one_word = collections.Counter()
latest_prompt = None                # latest time of night anyone should be typing to Claude
FUN_PROMPT = {
    "please": r"\bplease\b|\bpls\b|\bplz\b",
    "thanks": r"\bthanks?\b|\bthank you\b|\bthx\b|\bty\b",
    "sorry": r"\bsorry\b|\bmy bad\b|\boops\b",
    "still_broken": r"\bstill (?:not|doesn'?t|broken|failing|wrong|the same)\b|\bnot working\b|\bdoesn'?t work\b",
    "why": r"^\s*why\b",
    "wtf": r"\bwtf\b|\bugh+\b|\bffs\b|\bargh+\b|\bsigh\b",
}
FUN_BASH = {
    "rm_rf": r"\brm\s+-[a-zA-Z]*(?:r[a-zA-Z]*f|f[a-zA-Z]*r)",
    "force_push": r"\bgit push\b[^\n;&|]*\s(?:--force(?:-with-lease)?|-f)\b",
    "sudo": r"\bsudo\b",
    "kill9": r"\bkill -9\b|\bpkill\b",
    "commits": r"\bgit commit\b",
    "pushes": r"\bgit push\b",
    "prs": r"\bgh pr create\b",
}


def fun_prompt(t, txt):
    global latest_prompt
    low = txt.lower()
    for k, rx in FUN_PROMPT.items():
        fun[k] += len(re.findall(rx, low))
    letters = [c for c in txt if c.isalpha()]
    fun["caps"] += len(letters) >= 10 and "".join(letters).isupper()
    fun["bangs"] += "!!" in txt
    w = txt.split()
    if len(w) == 1 and len(w[0]) <= 15 and w[0].strip(".!?,").lower() not in HIDE:
        one_word[w[0].strip(".!?,").lower()] += 1
    if t.hour < 5:
        fun["after_midnight"] += 1
        if not latest_prompt or (t.hour, t.minute) > (latest_prompt.hour, latest_prompt.minute):
            latest_prompt = t


PROMPT_KEYS = collections.Counter()  # (text, day) of prompts already counted, to drop copies from other sources


def prompt_key(t, txt):
    return " ".join(txt.split())[:80], t.date().isoformat()


def add_prompt(t, txt, proj, dedupe=False):
    """dedupe=True for harness records (T3, pi) whose prompts may also be in history or a transcript."""
    key = prompt_key(t, txt)
    if dedupe and PROMPT_KEYS[key] > 0:
        PROMPT_KEYS[key] -= 1
        return
    if not dedupe:
        PROMPT_KEYS[key] += 1
    fun_prompt(t, txt)
    proj_prompts[proj] += 1
    heat[t.weekday()][t.hour] += 1
    month_prompts[t.strftime("%Y-%m")] += 1
    month_proj[t.strftime("%Y-%m")][proj] += 1
    day_prompts[t.date().isoformat()] += 1
    prompt_lens.append(len(txt.split()))
    words.update(w for w in re.findall(r"[a-z][a-z'\-]{2,}", txt.lower()) if w not in STOP and w not in HIDE)


def add_usage(model, u):
    out = u.get("output_tokens", 0)
    tok["input"] += u.get("input_tokens", 0)
    tok["output"] += out
    tok["cache_read"] += u.get("cache_read_input_tokens", 0)
    tok["cache_write"] += u.get("cache_creation_input_tokens", 0)
    tok["thinking"] += (u.get("output_tokens_details") or {}).get("thinking_tokens", 0)
    if model and not model.startswith("<"):
        model_out[re.sub(r"-\d{8}$", "", model)] += out


def read_transcripts(cfg):
    """Full session logs: everything (prompts, tokens, tools, subagents) for the sessions that survive."""
    global sessions, skipped, interrupts, longest, tool_calls
    files = glob.glob(os.path.join(cfg, "projects", "*", "*.jsonl"))
    known_ids.update(os.path.basename(f)[:-6] for f in files)
    for f in files:
        stem = os.path.basename(f)[:-6]
        if os.path.getmtime(f) < since.timestamp() or stem in read_stems:
            continue
        read_stems.add(stem)
        try:
            s = read_session(f)
        except Exception:  # unreadable or unexpected file: skip it, keep going
            continue
        if not s["times"]:
            continue
        # No typed prompt, but run from the user's own folder (T3/pi/SDK harnesses, mirrored SSH sessions):
        # count its usage, not its prompts (those come from the harness's own records).
        if automated(s["cwd"]) or not (s["human"] or s["usage"]):
            skipped += 1
            continue
        if not s["human"]:
            s["prompts"], s["slash"], s["interrupts"] = [], [], 0
        sessions += 1
        interrupts += s["interrupts"]
        proj = project_of(s["cwd"])
        secs = active_seconds(s["times"])
        add_spans(s["times"])
        proj_secs[proj] += secs
        tool_calls += len(s["tools"])
        proj_sessions[proj] += 1
        cfg_full[cfg] = min(filter(None, [cfg_full.get(cfg), min(s["times"])]))
        cfg_last[cfg] = max(filter(None, [cfg_last.get(cfg), max(s["times"])]))
        if not longest or secs > longest["secs"]:
            longest = dict(secs=secs, project=proj, date=min(s["times"]).date().isoformat(), prompts=len(s["prompts"]))
        for mid, (model, u) in s["usage"].items():
            if mid not in seen_msgs:
                seen_msgs.add(mid)
                add_usage(model, u)
        agents.update(t or "general-purpose" for t in s["subagents"])
        for name, inp in s["tools"]:
            if name == "Bash" and isinstance(inp.get("command"), str):
                for k, rx in FUN_BASH.items():
                    fun[k] += len(re.findall(rx, inp["command"]))
            if name.startswith("mcp__"):
                if not name.startswith("mcp__ccd_"):
                    mcp[name.split("__")[1]] += 1
            else:
                tools[name] += 1
            if name == "Skill" and inp.get("skill"):
                skills[inp["skill"]] += 1
            if name in ("Agent", "Task") and not s["subagents"]:  # older sessions keep no subagent files
                agents[inp.get("subagent_type") or "general-purpose"] += 1
            if name in ("Edit", "Write", "MultiEdit") and inp.get("file_path"):
                files_touched.add(inp["file_path"])
        slash.update(s["slash"])
        for t, txt in s["prompts"]:
            add_prompt(t, txt, proj)
    return bool(files)


def read_stats_cache(cfg):
    """stats-cache.json: daily counts, plus all-time tokens per model (cumulative, so only when wholly in the window)."""
    global backfill_sessions, backfill_tool_calls, tokens_from
    raw = open(os.path.join(cfg, "stats-cache.json"), "rb").read()
    if hash(raw) in read_files:
        return False
    read_files.add(hash(raw))
    c = json.loads(raw)
    until, first = c.get("lastComputedDate", ""), c.get("firstSessionDate", "")[:10]
    days = [d["date"] for d in c.get("dailyActivity", []) if d.get("date")]
    if days:
        stats_ranges.append((min(days), max(days)))
    full = cfg_full[cfg].date().isoformat()
    if first and first >= since.date().isoformat() and until < full:
        stats_until[cfg] = until
        tokens_from = min(filter(None, [tokens_from, first]))
        for model, u in c.get("modelUsage", {}).items():
            add_usage(model, {"input_tokens": u.get("inputTokens", 0), "output_tokens": u.get("outputTokens", 0),
                              "cache_read_input_tokens": u.get("cacheReadInputTokens", 0),
                              "cache_creation_input_tokens": u.get("cacheCreationInputTokens", 0)})
    for d in c.get("dailyActivity", []):
        if since.date().isoformat() <= d["date"] < full:
            active.add(d["date"])
            backfill_sessions += d.get("sessionCount", 0)
            backfill_tool_calls += d.get("toolCallCount", 0)
    return True


def model_key(m):
    return re.sub(r"-\d{8}$", "", m)


def read_history(cfg):
    """history.jsonl: prompts typed in the terminal (no desktop app), before this config's transcripts start."""
    global backfill_sessions
    ids = collections.defaultdict(set)
    after = stats_until.get(cfg, "")
    raw = open(os.path.join(cfg, "history.jsonl"), "rb").read()
    if hash(raw) in read_files:
        return False
    read_files.add(hash(raw))
    for line in raw.decode("utf-8", "ignore").splitlines():
        try:
            r = json.loads(line)
            t = dt.datetime.fromtimestamp(r["timestamp"] / 1000).astimezone()
        except (ValueError, KeyError, TypeError):
            continue
        sid = r.get("sessionId")
        txt, project = r.get("display") or "", r.get("project") or ""
        # a prompt whose session transcript was read is already counted
        if t < since or sid in read_stems or automated(project):
            known_ids.add(sid)
            continue
        known_ids.add(sid)
        if txt.startswith("/"):
            slash[txt[1:].split()[0] if txt[1:].split() else "/"] += 1
            continue
        proj = project_of(project)
        if t.date().isoformat() > after:  # stats-cache already counted sessions up to its last day
            ids[proj].add(r.get("sessionId"))
        add_prompt(t, txt, proj)
    for p, v in ids.items():
        proj_sessions[p] += len(v)
        backfill_sessions += len(v)
    return True


def read_t3_index():
    """T3 Code indexes per-message usage of Claude transcripts, including ones Claude Code has deleted.
    Used only for transcripts gone from disk, after their config's stats-cache ends.
    Record: [ms, model_idx, _, input, cache_read, cache_write, output, ..., "msg_id:req_id"]."""
    global extra_secs, agents_earlier, hours_from, agents_from
    paths = sorted(glob.glob(os.path.join(HOME, ".t3", "userdata", "usage-scan-cache-v*.json")),
                   key=lambda p: int(re.search(r"-v(\d+)\.json$", p).group(1)))
    if not paths:
        return False
    c3 = json.load(open(paths[-1]))
    if not isinstance(c3.get("files"), dict) or not isinstance(c3.get("models"), list):
        raise ValueError(f"unknown format in {os.path.basename(paths[-1])}")
    by_session = collections.defaultdict(list)  # a session and its subagents share one timeline
    for path, v in c3.get("files", {}).items():
        if v.get("p") != "claude" or "/projects/" not in path or os.path.exists(path):
            continue
        cfg, rest = path.split("/projects/", 1)
        known_ids.add(os.path.basename(path.split("/subagents/")[0]).removesuffix(".jsonl"))
        if automated_slug(rest.split("/")[0]) or not v.get("r"):
            continue
        recs = [r for r in v["r"] if isinstance(r, list) and len(r) > 8 and isinstance(r[8], str)
                and isinstance(r[1], int) and r[1] < len(c3["models"]) and r[0] / 1000 >= since.timestamp()]
        if not recs:
            continue
        if "/subagents/" in path:  # one subagent run (type unknown: its meta file is gone)
            agents_earlier += 1
            agents_from = min(filter(None, [agents_from, dt.date.fromtimestamp(recs[0][0] / 1000).isoformat()]))
        times = by_session[path.split("/subagents/")[0].removesuffix(".jsonl")]
        after = stats_until.get(os.path.realpath(cfg), "")
        for r in recs:
            t = dt.datetime.fromtimestamp(r[0] / 1000).astimezone()
            times.append(t)
            active.add(t.date().isoformat())
            mid = r[8].split(":")[0]
            if t.date().isoformat() > after and mid not in seen_msgs:
                seen_msgs.add(mid)
                tok["input"] += r[3]; tok["cache_read"] += r[4]; tok["cache_write"] += r[5]; tok["output"] += r[6]
                model_out[model_key(c3["models"][r[1]])] += r[6]
                key = os.path.realpath(cfg)
                t3_after[key] = min(filter(None, [t3_after.get(key), t.date().isoformat()]))
    for times in by_session.values():
        if times:
            extra_secs += active_seconds(times)
            add_spans(times)
            hours_from = min(filter(None, [hours_from, min(times).date().isoformat()]))
    return True


def read_t3_prompts():
    """Prompts typed into T3 Code's Claude threads: they reach Claude Code through the SDK, so no other file has them."""
    db = os.path.join(HOME, ".t3", "userdata", "statev2.sqlite")
    if not os.path.exists(db):
        return False
    con = sqlite3.connect(f"file:{db}?immutable=1", uri=True)
    for created, txt, root in con.execute("""
        select m.created_at, json_extract(m.payload_json, '$.text'), p.workspace_root
        from orchestration_v2_projection_messages m
        join orchestration_v2_projection_threads t using (thread_id)
        left join projection_projects p on p.project_id = t.project_id
        where m.role = 'user' and json_extract(m.payload_json, '$.createdBy') = 'user'
          and coalesce(t.provider_instance_id, t.default_provider) like 'claudeAgent%'"""):
        t = ts(created)
        if since <= t and txt:
            add_prompt(t, txt, project_of(root), dedupe=True)
    return True


def read_pi_prompts():
    """Prompts typed into pi in sessions that used pi-claude-bridge (Claude Code via the Agent SDK; its tokens are
    already in Claude Code's own files, so only prompts are added)."""
    hit = False
    for f in glob.glob(os.path.join(HOME, ".pi", "agent", "sessions", "**", "*.jsonl"), recursive=True):
        lines = open(f, errors="ignore").read().splitlines()
        if not any('"provider":"claude-bridge"' in l for l in lines):
            continue
        hit, cwd = True, None
        for l in lines:
            try:
                d = json.loads(l)
            except ValueError:
                continue
            if d.get("type") == "session":
                cwd = d.get("cwd")
            m = d.get("message") or {}
            if d.get("type") == "message" and m.get("role") == "user" and "timestamp" in d:
                t = ts(d["timestamp"])
                txt = " ".join(b.get("text", "") for b in m.get("content") or [] if isinstance(b, dict) and b.get("type") == "text")
                if since <= t and txt and not txt.startswith("<"):
                    add_prompt(t, txt, project_of(cwd), dedupe=True)
    return hit


def read_mcp_logs():
    """Claude Code's MCP logs outlive transcripts. Each file's first line names a session, its time and folder:
    count sessions found nowhere else, from before the full logs."""
    global mcp_sessions
    first = {}
    for base in (os.path.join(HOME, "Library", "Caches", "claude-cli-nodejs"), os.path.join(HOME, ".cache", "claude-cli-nodejs")):
        for f in glob.glob(os.path.join(base, "*", "mcp-logs-*", "*.jsonl")):
            try:
                d = json.loads(open(f, errors="ignore").readline())
                sid, t = d["sessionId"], ts(d["timestamp"])
            except (ValueError, KeyError, OSError):
                continue
            if sid not in first or t < first[sid][0]:
                first[sid] = (t, d.get("cwd"))
    upto = max(cfg_full.values(), default=now)
    for sid, (t, cwd) in first.items():
        day = t.date().isoformat()
        if sid in known_ids or not since <= t < upto or automated(cwd) or any(a <= day <= b for a, b in stats_ranges):
            continue
        mcp_sessions += 1
        proj_sessions[project_of(cwd)] += 1
        active.add(t.date().isoformat())
    return bool(first)


def read_claude_json(cfg):
    """~/.claude.json (or <config>/.claude.json): all-time skill counts and the first-run date."""
    global first_start
    # The default config keeps it in the home folder; a CLAUDE_CONFIG_DIR keeps it inside the folder.
    default = cfg == os.path.realpath(os.path.join(HOME, ".claude"))
    p = os.path.join(HOME, ".claude.json") if default else os.path.join(cfg, ".claude.json")
    if not os.path.exists(p):
        return False
    c = json.load(open(p))
    start = (c.get("firstStartTime") or "")[:10]
    if not start:
        return False
    first_start = min(filter(None, [first_start, start]))
    if start >= since.date().isoformat():  # counters are all-time: use them only when all of it is in the window
        for name, u in (c.get("skillUsage") or {}).items():
            all_skills[name] += u.get("usageCount", 0)
    return True


all_skills = collections.Counter()
failed = []


def run(label, fn, *a):
    """Run one optional source; a source that breaks is reported, never fatal."""
    try:
        if fn(*a):
            used.append(label)
    except Exception as e:
        failed.append(f"{label}: {type(e).__name__}: {e}"[:200])


short = lambda p: p.replace(HOME, "~")
for cfg in CFGS:
    run(f"transcripts {short(cfg)}", read_transcripts, cfg)
    cfg_full.setdefault(cfg, now)
for cfg in CFGS:
    if os.path.exists(os.path.join(cfg, "stats-cache.json")):
        run(f"stats-cache {short(cfg)}", read_stats_cache, cfg)
    if os.path.exists(os.path.join(cfg, "history.jsonl")):
        run(f"history {short(cfg)}", read_history, cfg)
    run(f".claude.json {short(cfg)}", read_claude_json, cfg)
run("T3 Code usage index", read_t3_index)
run("T3 Code prompts", read_t3_prompts)
run("pi (claude-bridge) prompts", read_pi_prompts)
run("Claude Code MCP logs", read_mcp_logs)
skills_from = None
if sum(all_skills.values()) > sum(skills.values()):
    skills, skills_from = all_skills, first_start
full_since = min(cfg_full.values(), default=now)
hours_from = min(filter(None, [hours_from, max(cfg_full.values(), default=now).date().isoformat()]))
agents_from = agents_from or max(cfg_full.values(), default=now).date().isoformat()
files = [f for c in CFGS for f in glob.glob(os.path.join(c, "projects", "*", "*.jsonl"))]

days = sorted(active | set(day_prompts))
streak = best = 0
prev = best_end = None
for d in days:
    cur = dt.date.fromisoformat(d)
    streak = streak + 1 if prev and (cur - prev).days == 1 else 1
    if streak > best:
        best, best_end = streak, cur
    prev = cur

hours = [sum(heat[w][h] for w in range(7)) for h in range(24)]
weekdays = [sum(r) for r in heat]
n_prompts = sum(hours)
night = sum(hours[h] for h in list(range(22, 24)) + list(range(0, 5)))
early = sum(hours[h] for h in range(5, 9))
total_tools = sum(tools.values()) + sum(mcp.values())
n_agents = sum(agents.values()) + agents_earlier
n_agents_full = sum(agents.values())  # persona compares like with like: the full-log window only
edits = sum(tools[k] for k in ("Edit", "Write", "MultiEdit"))
reads = sum(tools[k] for k in ("Read", "Grep", "Glob"))

if n_agents_full > max(30, sessions * 0.5):
    persona = ("The Conductor", "You don't code alone. You run an orchestra of subagents.")
elif night > n_prompts * 0.25:
    persona = ("The Night Owl", "Your best ideas show up after 10pm, and so does Claude.")
elif reads > edits * 4:
    persona = ("The Archaeologist", "You read before you write. Every repo is a dig site.")
elif tools["Bash"] > total_tools * 0.4:
    persona = ("The Shell Whisperer", "Half your conversations end in a terminal command.")
elif edits > total_tools * 0.25:
    persona = ("The Surgeon", "Small, precise cuts. Diff after diff after diff.")
else:
    persona = ("The Builder", "Steady sessions, steady shipping. You just get it done.")

# Token coverage gaps: days after a config's stats-cache ends and before anything else covers its tokens.
token_gaps = []
for cfg, until in stats_until.items():
    nxt = min(filter(None, [t3_after.get(cfg), cfg_full[cfg].date().isoformat() if cfg_full[cfg] != now else None]), default=None)
    gap_start = (dt.date.fromisoformat(until) + dt.timedelta(days=1)).isoformat()
    if nxt and nxt > gap_start:
        token_gaps.append([gap_start, (dt.date.fromisoformat(nxt) - dt.timedelta(days=1)).isoformat()])
model_total = sum(model_out.values()) or 1
# Holes in the full-log window: days between one config's last transcript and the next config's first.
detail_gaps, reach = [], None
for a, b in sorted((cfg_full[c], cfg_last[c]) for c in cfg_last):
    if reach and a.date() > reach.date() + dt.timedelta(days=1):
        detail_gaps.append([(reach.date() + dt.timedelta(days=1)).isoformat(), (a.date() - dt.timedelta(days=1)).isoformat()])
    reach = max(filter(None, [reach, b]))


def top(c, n=5):
    return [[k, v] for k, v in c.most_common(n)]

wrap = dict(
    generated=now.isoformat(timespec="seconds"),
    range=[(min(days) if days else since.date().isoformat()), now.date().isoformat()],
    full_since=full_since.date().isoformat(),
    sessions=sessions + backfill_sessions + mcp_sessions, full_sessions=sessions, skipped_sessions=skipped, prompts=n_prompts,
    backfill_tool_calls=backfill_tool_calls, first_start=first_start, sources=used,
    active_hours=round(union_hours(), 1), hours_from=hours_from,
    tokens_from=tokens_from, token_gaps=sorted(token_gaps),
    prompts_from=min(day_prompts) if day_prompts else None, skills_from=skills_from,
    tool_calls_total=tool_calls + backfill_tool_calls, detail_gaps=detail_gaps,
    fun=dict(fun), one_word=top(one_word, 5),
    latest_prompt=latest_prompt.isoformat(timespec="minutes") if latest_prompt else None,
    active_days=len(days), best_streak=best,
    best_streak_range=[(best_end - dt.timedelta(days=best - 1)).isoformat(), best_end.isoformat()] if best_end else None,
    daily={d: day_prompts.get(d, 1) for d in days},
    busiest_day=list(day_prompts.most_common(1)[0]) if day_prompts else None,
    longest_session=longest and dict(longest, hours=round(longest["secs"] / 3600, 1)),
    tokens={k: tok[k] for k in ("input", "output", "cache_read", "cache_write", "thinking")}, models=[[m, n, round(100 * n / model_total, 1)] for m, n in model_out.most_common(6)],
    projects=[[p, n, proj_sessions[p]] for p, n in proj_prompts.most_common(5)],
    tools=top(tools, 8), mcp=top(mcp, 5), skills=top(skills, 5), agents=top(agents, 5), agents_total=n_agents, agents_from=agents_from,
    slash=top(slash, 5), files_touched=len(files_touched), interrupts=interrupts,
    heat=heat, hours=hours, weekdays=weekdays,
    peak_hour=hours.index(max(hours)) if n_prompts else None,
    night_pct=round(100 * night / n_prompts) if n_prompts else 0,
    early_pct=round(100 * early / n_prompts) if n_prompts else 0,
    months=[[m, month_prompts[m], month_proj[m].most_common(1)[0][0]] for m in sorted(month_prompts)],
    words=top(words, 12),
    avg_prompt_words=round(sum(prompt_lens) / len(prompt_lens)) if prompt_lens else 0,
    persona=list(persona),
)
os.makedirs(args.out, exist_ok=True)
with open(os.path.join(args.out, "wrap.json"), "w") as f:
    json.dump(wrap, f, indent=1)
template = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "card.html")).read()
html_path = os.path.join(args.out, "wrap.html")
with open(html_path, "w") as f:
    f.write(template.replace("__WRAP_DATA__", json.dumps(wrap)))
print(f"{wrap['range'][0]} -> {wrap['range'][1]}: {n_prompts} prompts, {wrap['sessions']} sessions "
      f"({sessions} with full logs, {skipped} automated left out), {time.time() - t0:.0f}s")
print("sources used:   " + ("; ".join(used) or "none"))
if not n_prompts and not wrap["sessions"]:
    print("no Claude Code usage found in this window: the cards will be mostly empty")
if failed:
    print("sources skipped: " + "; ".join(failed))
print(f"cards: {os.path.abspath(html_path)}")
