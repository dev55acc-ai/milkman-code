# MilkMan Rattle TUI

Experimental native x86-64 Linux/WSL MilkMan terminal UI written in
[Anthropic Rattle](https://github.com/anthropics/rattle) (`.rt`, `#![dialect(Rust)]`).

This is a research prototype. It paints a slim phosphor header, a 6-line ASCII
orbital mark with frame-by-frame motion on a black canvas, and a prompt loop
with `/models`, `/credits`, `/connect`, `/help`, and `/quit`.

## Compiler

Anthropic has not published official Rattle binaries. A full proof bootstrap of
`anthropics/rattle` takes many hours, so this prototype uses the unofficial
x86-64 Linux build of commit `3237c14`:

- Archive: `https://github.com/oh-meh/rattle-unofficial-build/releases/download/3237c14-1/rattle-3237c14-x86_64-linux.tar.gz`
- Archive SHA-256: `4d1c2af7b9edb14b70ed5a2db8db6e2b75b8c9723425e0686201b0b14277f7ad`
- `bin/rattle` SHA-256: `f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0`

The TUI is linked with `rattle link --unproved`. Proofs are not checked. Rattle
is a research preview and is not security-audited.

Rattle's standard library cannot start a process, and user crates cannot declare
syscalls. `src/host.c` therefore does POSIX `fork` + `execve` of `/usr/bin/curl`
(or `/bin/curl`) for HTTPS, and owns `termios` plus `SIGINT`/`SIGTERM` restore.
The Rattle `ioctl_tcgets` helper is TCGETS-only, so raw mode is set in C.

## Requirements

- x86-64 Linux or WSL with AVX2
- `curl`, `tar`, `sha256sum`, `cc`/`gcc`
- `curl` on `PATH` at runtime (`/usr/bin/curl` or `/bin/curl`)

## Build

```bash
cd rattle-tui
./build.sh
```

`build.sh` downloads and checksums the unofficial toolchain into `.toolchain/`
if needed, compiles `src/main.rt`, links `src/host.c`, and writes
`./milkman-rattle`.

## Run

```bash
./milkman-rattle
```

On a TTY the UI uses the alternate screen, hides the cursor, and restores both
on `/quit`, Ctrl-D, or Ctrl-C. Without a TTY it runs a line-oriented loop so
scripts can drive it.

```bash
./milkman-rattle --help
./milkman-rattle --frames 8
printf '/models\n/credits\n/quit\n' | ./milkman-rattle
```

## Keys and routing

Set one of:

```bash
export MILKMAN_API_KEY=mm_live_...
# or, for OpenRouter fallback:
export OPENROUTER_API_KEY=sk-or-...
```

- `MILKMAN_API_KEY` posts to `https://milkmaninc.com/api/v1/chat/completions` with `milkman/auto`.
- Otherwise `OPENROUTER_API_KEY` posts to `https://openrouter.ai/api/v1/chat/completions` with `openai/gpt-6.3-astra`.
- If neither key is set, a one-line hint sits above the prompt. `/connect` prints the export lines.

`/credits` calls `https://milkmaninc.com/api/v1/me` when a MilkMan key is present.

## Smoke test

```bash
./smoke.sh
```
