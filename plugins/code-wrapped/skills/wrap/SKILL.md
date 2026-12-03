---
name: wrap
description: Build a Spotify-Wrapped-style year in review of the user's Claude Code usage (prompts, sessions, tokens, models, repos, tools, subagents, skills, coding hours, persona) as swipeable HTML story cards with PNG download. Use for "claude wrap", "claude code wrapped", "code wrapped", "my year in Claude Code", "usage wrapped", or /code-wrapped:wrap.
---

# Claude Code Wrapped

1. Run the aggregator from this skill's folder (Python 3.9+, stdlib only, reads local files only, ~20s):
   `python3 <this skill>/scripts/wrap.py --out ~/claude-wrap` (add `--days N` for another window; default 365).
   If the user will share the cards, ask which repos are private and pass `--hide repo1,repo2`: those names become
   "private repo A", "B", ... everywhere, including the word cards.
   It writes `~/claude-wrap/wrap.json` (the stats) and `~/claude-wrap/wrap.html` (the cards, data embedded),
   and prints the date range, the sources it used, and any it skipped.
2. Show the cards. Serve the folder (`python3 -m http.server 8765 --bind 127.0.0.1 --directory ~/claude-wrap`)
   and open `http://127.0.0.1:8765/wrap.html` (a browser pane at phone size if you have one), or `open` the file.
   Stories autoplay; tap or ← → to flip. `↓ SAVE` downloads the current card as a PNG, `↓ ALL` every card.
   Fonts and the PNG export load from Google Fonts and jsDelivr, so the viewer needs internet.
3. Tell the user the headline numbers, the date range, and what the script reported as skipped or thin.

## What it reads
Every source is optional; a missing or changed one is skipped and named in the output, never fatal.
- **Claude Code config folders:** `~/.claude`, any `~/.claude-*`, and `$CLAUDE_CONFIG_DIR`. Each one's
  `projects/*/*.jsonl` transcripts (with `<session>/subagents/*.jsonl` runs), `history.jsonl` (terminal prompts),
  `stats-cache.json` (daily counts, all-time tokens per model) and `.claude.json` (all-time skill counts, first run;
  `~/.claude.json` for the default folder).
- **T3 Code**, if installed: its usage index `~/.t3/userdata/usage-scan-cache-v*.json` (per-message usage of Claude
  transcripts, including ones Claude Code has deleted) and prompts typed in its Claude threads (`statev2.sqlite`).
- **pi**, if installed: prompts from sessions that used `pi-claude-bridge` (tokens are already in Claude Code's files).
- **Claude Code MCP logs** (`~/Library/Caches/claude-cli-nodejs`, `~/.cache/claude-cli-nodejs`): sessions found nowhere else.

## Rules
- Claude Code deletes transcripts after `cleanupPeriodDays` (default 30), so full detail (tools, subagent types, files,
  persona) only exists from `full_since`; older months come from the summaries above. Cards built on partial data say
  "since <date>"; keep that honest when changing them. To keep a full year next time, the user can raise
  `cleanupPeriodDays` in their Claude Code settings.
- Count each thing once: the T3 index is used only for transcripts gone from disk and after that folder's stats-cache
  ends, deduped by message id; history only before that folder's transcripts start.
- Automated sessions (no typed prompt, or run from temp or app-data folders) are left out; spawned sessions count
  toward usage, not prompts.
- Not covered: Claude Code on the web (cloud sessions) and sessions on SSH hosts. Their transcripts are not on this
  machine. Say so; `claude --teleport` brings a cloud session local, and the next run picks it up.
- `wrap.json` and the cards hold project names and prompt words. They stay local; publish or share only when the user asks.
- To change the cards, edit `card.html`; `__WRAP_DATA__` is replaced with the JSON. Keep the look: one flat
  Claude-palette colour per story, a teaser line then the big number, mono kickers, the ✻ spark with a hard shadow,
  Claude Code touches (spinner verbs, `⏺`/`⎿` lines), and the share studio last: styles (bento, poster, receipt,
  terminal) x formats (4:5, 1:1, 1.91:1, 9:16) x themes, each card laid out at its export proportions. Keep share
  cards uncrowded: a few big numbers with space around them, not every stat. Size big numbers to their text length.
- Fun cards (manners, one-word prompts, frustration index, after midnight, danger zone, shipping) joke about real
  counts only, never quote prompt text, and are skipped when their numbers are zero. Bash-based ones cover the
  full-log window and say so.
