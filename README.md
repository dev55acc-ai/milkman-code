<p align="center">
  <a href="https://milkmaninc.com">
    <img src=".github/assets/logo-ornate-light.svg" alt="MilkMan Code">
  </a>
</p>

<p align="center"><b>MilkMan Code</b> is the official CLI and TUI coding agent for <a href="https://milkmaninc.com">MilkMan AI</a>.</p>

MilkMan Code is a fork of [OpenCode](https://github.com/anomalyco/opencode) by Anomaly. It is distributed under the MIT License. The original copyright notice is preserved in [LICENSE](./LICENSE):

> Copyright (c) 2025 opencode

## Install

macOS and Linux:

```bash
curl -fsSL https://raw.githubusercontent.com/dev55acc-ai/milkman-code/dev/install.sh | bash
```

Windows (PowerShell):

```powershell
irm https://raw.githubusercontent.com/dev55acc-ai/milkman-code/dev/install.ps1 | iex
```

Both scripts install the `milkman` and `opencode` commands and can save `MILKMAN_API_KEY`. Pass a key without a prompt:

```bash
MILKMAN_API_KEY=... bash install.sh
```

```powershell
./install.ps1 -ApiKey $env:MILKMAN_API_KEY
```

## Authenticate

The built-in `milkman` provider talks to `https://milkmaninc.com/api/v1` (OpenAI-compatible). It reads `MILKMAN_API_KEY` and optional `MILKMAN_BASE_URL`. The smart-router models are `milkman/auto` (default), `milkman/code-max`, `milkman/fast`, and `milkman/free`. MilkMan Code loads the live catalog and prices from `GET /v1/models` and keeps the router models listed beside that catalog.

If MilkMan production keys are not set yet, set `OPENROUTER_API_KEY` and leave fallback on. MilkMan Code then runs live frontier models through OpenRouter until a MilkMan key is saved. `/connect` lists MilkMan AI first and OpenRouter second.

Inside the TUI:

- `/connect` saves a provider key
- `/models` lists live models and prices, and switches the session model
- `/credits` shows the MilkMan balance, or a clean unconfigured / BYOK status
- `/route` turns auto routing and fallback on or off
- `/clear` starts a fresh session
- `/help` lists commands

In this MilkMan Code fork, run `/connect` and choose **MilkMan AI**. Stock upstream OpenCode does not ship this provider, so its `/connect` list will not show MilkMan unless you add the config below.

```bash
milkman auth login
# or, via the well-known OpenCode discovery document
opencode auth login https://milkmaninc.com
```

`opencode auth login https://milkmaninc.com` reads `https://milkmaninc.com/.well-known/opencode`.

### Connect the MilkMan AI router from another tool

Any OpenAI-compatible client can use the same router. Point it at this base URL and send the MilkMan API key as a Bearer token:

```text
Base URL: https://milkmaninc.com/api/v1
API key:  $MILKMAN_API_KEY   # live keys look like mm_live_…
Models:   milkman/code-max, milkman/auto, milkman/fast, milkman/free
```

`GET /models` currently lists router IDs as `milkman/auto`, `milkman/code-max`, `milkman/fast`, and `milkman/free`.

```bash
curl https://milkmaninc.com/api/v1/models \
  -H "Authorization: Bearer $MILKMAN_API_KEY"

curl https://milkmaninc.com/api/v1/chat/completions \
  -H "Authorization: Bearer $MILKMAN_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model":"milkman/code-max","messages":[{"role":"user","content":"Hello"}]}'
```

Paste this into `opencode.json` for upstream OpenCode, or into this fork if you want the same custom provider entry. Save `MILKMAN_API_KEY` in the environment first. After reload, `/models` lists the MilkMan models.

```json
{
  "$schema": "https://opencode.ai/config.json",
  "model": "milkman/code-max",
  "providers": {
    "milkman": {
      "name": "MilkMan AI",
      "package": "@opencode/ai/providers/openai-compatible",
      "env": ["MILKMAN_API_KEY"],
      "settings": {
        "baseURL": "https://milkmaninc.com/api/v1"
      },
      "models": {
        "code-max": { "modelID": "milkman/code-max", "name": "MilkMan Code Max" },
        "auto": { "modelID": "milkman/auto", "name": "MilkMan Auto" },
        "fast": { "modelID": "milkman/fast", "name": "MilkMan Fast" },
        "free": { "modelID": "milkman/free", "name": "MilkMan Free" }
      }
    }
  }
}
```

## Use

```bash
milkman
milkman run "Explain how this repository is structured"
```

From a checkout, before a release binary is installed:

```bash
bun install
bun run --cwd packages/cli src/index.ts
```

Set `MILKMAN_API_KEY` for the MilkMan router. If that key is not ready, set `OPENROUTER_API_KEY` and leave fallback on.

`milkman` and `opencode` are the same program. Help text uses whichever name you invoked.

## Build and release

From a checkout, with [Bun](https://bun.sh) 1.4.4:

```bash
bun install
cd packages/cli
# one platform, no desktop web bundle
OPENCODE_TARGET=linux-x64 bun run build -- --skip-web-ui
```

`OPENCODE_TARGET` is one of `linux-x64`, `linux-arm64`, `linux-x64-musl`, `linux-arm64-musl`, `darwin-arm64`, `darwin-x64`, `windows-x64`, or `windows-arm64`. The binary is written under `packages/cli/dist/`.

Pushing a `v*` tag runs [`.github/workflows/milkman-release.yml`](./.github/workflows/milkman-release.yml). That workflow builds those targets and attaches `milkman-<target>.tar.gz` (Windows: `.zip`) to the GitHub release. Each archive contains `milkman` and `opencode` (or `.exe` on Windows), which are the same compiled CLI and TUI.

## Upstream

Internal package names stay `@opencode/*` so fixes from `anomalyco/opencode` can be merged onto `dev`. Product copy lives in `@opencode/util/brand`, `packages/cli/src/brand.ts`, and `opencode_util::brand`. The MilkMan provider is `packages/core/src/plugin/provider/milkman.ts`. Installers and `.github/workflows/milkman-release.yml` are the other fork-specific pieces. Shared files keep a one-line hook or a brand import so later upstream merges stay small.
