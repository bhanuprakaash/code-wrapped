# Code Wrapped

Your year in Claude Code, in the style of Spotify Wrapped. It is a Claude Code plugin: ask Claude for "claude wrap"
and it reads your local Claude Code history, plays your year back as story cards, and lets you export a share card.

Unofficial fan project. Not affiliated with or endorsed by Anthropic.

<p align="center"><img src="assets/demo.gif" width="300" alt="The cards playing as a story"> &nbsp; <img src="assets/share-card.png" width="300" alt="A share card"></p>

## Install

In Claude Code:

```
/plugin marketplace add bhanuprakaash/code-wrapped
/plugin install code-wrapped@code-wrapped
```

Then ask Claude for "claude wrap", or run `/code-wrapped:wrap`. Claude runs the script, opens your cards in a browser,
and tells you the headline numbers.

To update later: `/plugin marketplace update code-wrapped`. To remove: `/plugin uninstall code-wrapped@code-wrapped`.

## What you get

Story cards that play like Spotify Wrapped: prompts, tokens, top repos, busiest month, coding hours, tool calls,
subagents, models, personal bests, your most-typed words, and a persona. Then the fun ones: how often you said
"please" (and "thank you"), your favourite one-word prompt, a frustration index, your latest-night prompt, how many
`rm -rf` Claude ran for you, and how many commits it made.

The story ends in a share studio. Pick a style (Bento, Poster, Receipt or Terminal), a size (4:5 for LinkedIn and
Instagram, 1:1, wide 1.91:1, or 9:16 for stories) and a colour theme, and switch on "Hide repos" if your repo names
are private. Save image exports at full size, such as 1080×1350 for 4:5.

## What it reads

Only files on your machine. Nothing is uploaded, and the script makes no network calls. The page loads fonts and the
PNG exporter from Google Fonts and jsDelivr.

- Claude Code transcripts, prompt history, stats cache and `.claude.json` in `~/.claude`, any `~/.claude-*` folder,
  and `$CLAUDE_CONFIG_DIR`.
- T3 Code and pi, if you use them to run Claude Code.
- Claude Code's MCP logs, which keep session dates after transcripts are gone.

Sessions run by bots, test harnesses or apps in temp folders are left out. The script prints which sources it used and
which it skipped.

## Why some numbers say "since"

Claude Code deletes transcripts after 30 days by default (`cleanupPeriodDays`). The script fills older months from the
history file and stats cache, which keep less detail. Cards built on partial data name the date their data starts and
any gaps. To keep a full year for next time, raise `cleanupPeriodDays` in your Claude Code settings.

Cloud sessions (Claude Code on the web) and sessions on SSH hosts are not on your machine, so they are not counted.

## Privacy

`wrap.json` and the cards contain your repo names and your most-used words. They stay on your machine until you share
them. Use the "Hide repos" switch, or run the script with `--hide repo1,repo2`, before you post.

## How the plugin is put together

```
.claude-plugin/marketplace.json            this repo is a one-plugin marketplace
plugins/code-wrapped/.claude-plugin/       plugin.json and icon
plugins/code-wrapped/skills/wrap/          the skill: SKILL.md, card.html, scripts/wrap.py
```

`/plugin marketplace add` reads `marketplace.json` from this repo. `/plugin install` copies `plugins/code-wrapped`
into Claude Code's plugin cache. The skill then loads in every session: Claude sees its description and uses it when
you ask for a wrap. `scripts/wrap.py` is Python 3.9+ with the standard library only.

## License

MIT
