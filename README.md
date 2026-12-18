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

The built-in `milkman` provider talks to `https://milkmaninc.com/api/v1` (OpenAI-compatible). It reads `MILKMAN_API_KEY` and, once a key is present, loads models from `GET /v1/models`. Until that list answers, MilkMan Code offers the fallback models `milkman` and `milkman-fast`.

```bash
milkman auth login
# or, via the well-known OpenCode discovery document
opencode auth login https://milkmaninc.com
```

`opencode auth login https://milkmaninc.com` reads `https://milkmaninc.com/.well-known/opencode`.

## Use

```bash
milkman
milkman run "Explain how this repository is structured"
```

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

Internal package names stay `@opencode/*` so fixes from `anomalyco/opencode` can be merged onto `dev`. Product copy, the MilkMan provider, the installers, and the release workflow are the fork-specific pieces.
