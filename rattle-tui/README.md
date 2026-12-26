# MilkMan Rattle TUI

A native x86-64 Linux and WSL terminal client for MilkMan, written in
[Anthropic Rattle](https://github.com/anthropics/rattle) (`.rt`, `#![dialect(Rust)]`) with a
small C runtime. It starts `milkman serve` privately and works through its API, so it has the
same models, tools and sessions. [ARCHITECTURE.md](ARCHITECTURE.md) explains how it works.

## Build and run

~~~bash
cd rattle-tui
./build.sh
./milkman-rattle
~~~

Building needs `curl`, `tar`, `sha256sum`, `file` and `cc`/`gcc`, on a CPU with AVX2. Running
needs `milkman` on `PATH` or in `~/.local/bin`, or named by `MILKMAN_BIN`.
The Linux executable links against glibc (`libc.so.6` and `libm.so.6`).

The opening leads into Home while the server starts. Press any key to skip it and keep
that input. Use `--no-intro` or `MILKMAN_NO_INTRO=1` to start at Home, or
`MILKMAN_REDUCED_MOTION=1` to turn off all decorative motion. `/intro` replays the opening;
type it on its own last line to replay without sending the draft above it.

To use a server that is already running on this machine:

~~~bash
OPENCODE_PASSWORD=... ./milkman-rattle --server http://127.0.0.1:4096
~~~

## Keys

| Key | Action |
| --- | --- |
| Enter | Send |
| Alt-Enter, Shift-Enter, Ctrl-J | New line. Shift-Enter needs a terminal that reports it |
| Up, Down | Move between lines, then through earlier prompts |
| Ctrl-Left, Ctrl-Right | Move by word |
| Ctrl-A, Ctrl-E, Ctrl-U, Ctrl-K, Ctrl-W | Line start, line end, cut to start, cut to end, cut word |
| Tab | Complete a slash command or mention; otherwise move between Chat and the open workbench |
| @ | List the files of this folder. Tab or Enter puts one in the prompt, and it is sent along |
| Enter, Space in `/mcp` | Connect or disconnect the chosen server |
| r in `/mcp`, `/lsp`, `/status` | Ask the server again. Type `/` first to filter by a word that starts with r |
| Ctrl-G | Show the main session and its subagents as a tree |
| Ctrl-T | Switch between fullscreen Chat and split. Below 104 columns, switch between fullscreen panes |
| Up, Down in the workbench | Select a file, agent, or MCP server |
| Enter in the workbench | Expand the selected diff, open the agent transcript, or open `/mcp` |
| PgUp, PgDn, Home, End in the workbench | Scroll the selected diff |
| Esc or typing in the workbench | Return to the composer; typed text goes into the draft |
| PgUp, PgDn, Esc | Scroll, return to the end |
| Ctrl-O | Show or clip long tool output and edits, including raw subagent messages |
| Esc or Backspace, with nothing typed | Return from a subagent's transcript |
| Ctrl-C | Stop the reply, else clear the prompt, else quit |

Commands: `/models [word or id]`, `/sessions`, `/agent [name]`, `/swarm`, `/mcp`, `/lsp`, `/status`, `/new`, `/diff`,
`/credits`, `/connect [provider or list]`, `/split`, `/focus`, `/intro`, `/clear`, `/help`, `/quit`.

The workbench shows files changed by tools in the session, their live diffs, subagents, MCP and
usage. At 116 columns or more it opens once on the first edit or subagent unless you have already
chosen a layout. `/split` opens it and `/focus` gives the transcript the full terminal. Resizing
preserves selection, scroll position, and the draft.

`/connect milkman` or `/connect openrouter` opens a box for an API key, which shows as dots, and saves it
with the server. `/connect list` shows every provider that takes a key. `/credits` shows what the session
used and, when `MILKMAN_API_KEY` is set and `curl` is installed, the balance of that key's account.

`/mcp` lists the MCP servers of this folder with their state and any error. The header counts those that are
connected, failed or need a sign-in. Turning one on or off lasts until the server restarts; `opencode.json`
decides how it starts. `/lsp` lists the language servers in the config. The MilkMan server can't run them yet, so
there are no diagnostics. `/status` shows the whole setup on one screen, and Enter opens the list behind a row.

The pickers filter as you type. Up, Down, PgUp and PgDn move, Enter chooses and Esc closes.
`/models` ranks model ID and name segments first. A provider name matches whole words only.

When a tool asks for permission, `1` or `a` allows it once, `2` or `A` always, and `3` or `d`
rejects it. These keys work while the prompt is empty, so a draft is never taken for an answer.
`/allow`, `/always` and `/deny` do the same.

## Test

~~~bash
MILKMAN_BIN=/path/to/milkman ./smoke.sh
~~~

This needs Python 3 and a compiler with sanitizers. It uses no key and calls no paid model.

`python3 tools/capture.py DIRECTORY` records screenshots and a 30 fps video of the built
binary on a PTY. It uses the local mock, Pillow, DejaVu Sans Mono, and ffmpeg.
`python3 tools/gen-art.py --help` shows the inputs for rebuilding the checked-in art table.

## Compiler

Anthropic has not published official Rattle binaries, and a full proof bootstrap of
`anthropics/rattle` takes many hours. `build.sh` downloads an unofficial x86-64 Linux build of
commit `3237c14` and checks it:

- Archive: `https://github.com/oh-meh/rattle-unofficial-build/releases/download/3237c14-1/rattle-3237c14-x86_64-linux.tar.gz`
- Archive SHA-256: `4d1c2af7b9edb14b70ed5a2db8db6e2b75b8c9723425e0686201b0b14277f7ad`
- `bin/rattle` SHA-256: `f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0`

The program is linked with `rattle link --unproved`, so its proofs are not checked. Rattle is a
research preview and is not security-audited.
