#!/usr/bin/env bash
# Install MilkMan Code and optionally save MILKMAN_API_KEY.
set -euo pipefail

REPO="${MILKMAN_REPO:-dev55acc-ai/milkman-code}"
INSTALL_DIR="${MILKMAN_INSTALL_DIR:-$HOME/.milkman/bin}"
ENV_FILE="${MILKMAN_ENV_FILE:-$HOME/.milkman/env}"

MUTED='\033[0;2m'
RED='\033[0;31m'
NC='\033[0m'

usage() {
  cat <<EOF
MilkMan Code installer

Usage: install.sh [options]

Options:
  -h, --help              Show this help
  -v, --version <version> Release tag (v1.2.3 or 1.2.3). Default: latest GitHub release
  -b, --binary <path>     Install this local binary instead of downloading
      --api-key <key>     Save MILKMAN_API_KEY (or set the env var before running)
      --no-modify-path    Do not edit shell startup files

The script installs milkman and opencode into ${INSTALL_DIR}.
EOF
}

version=""
binary_path=""
api_key="${MILKMAN_API_KEY:-}"
no_modify_path=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help)
      usage
      exit 0
      ;;
    -v|--version)
      version="${2:-}"
      if [[ -z "$version" ]]; then
        echo -e "${RED}Error: --version requires a release tag${NC}" >&2
        exit 1
      fi
      shift 2
      ;;
    -b|--binary)
      binary_path="${2:-}"
      if [[ -z "$binary_path" ]]; then
        echo -e "${RED}Error: --binary requires a path${NC}" >&2
        exit 1
      fi
      shift 2
      ;;
    --api-key)
      api_key="${2:-}"
      if [[ -z "$api_key" ]]; then
        echo -e "${RED}Error: --api-key requires a value${NC}" >&2
        exit 1
      fi
      shift 2
      ;;
    --no-modify-path)
      no_modify_path=true
      shift
      ;;
    *)
      echo -e "${RED}Unknown option: $1${NC}" >&2
      usage >&2
      exit 1
      ;;
  esac
done

os="$(uname -s)"
case "$os" in
  Darwin) os="darwin" ;;
  Linux) os="linux" ;;
  MINGW*|MSYS*|CYGWIN*)
    echo "On Windows, run install.ps1 from PowerShell." >&2
    exit 1
    ;;
  *)
    echo -e "${RED}Unsupported operating system: $os${NC}" >&2
    exit 1
    ;;
esac

arch="$(uname -m)"
case "$arch" in
  x86_64|amd64) arch="x64" ;;
  aarch64|arm64) arch="arm64" ;;
  *)
    echo -e "${RED}Unsupported architecture: $arch${NC}" >&2
    exit 1
    ;;
esac

if [[ "$os" == "darwin" && "$arch" == "x64" ]]; then
  if [[ "$(sysctl -n sysctl.proc_translated 2>/dev/null || echo 0)" == "1" ]]; then
    arch="arm64"
  fi
fi

target="${os}-${arch}"
if [[ "$os" == "linux" ]]; then
  if [[ -f /etc/alpine-release ]] || { command -v ldd >/dev/null 2>&1 && ldd --version 2>&1 | grep -qi musl; }; then
    target="${target}-musl"
  fi
fi

mkdir -p "$INSTALL_DIR"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

if [[ -n "$binary_path" ]]; then
  if [[ ! -f "$binary_path" ]]; then
    echo -e "${RED}Binary not found: $binary_path${NC}" >&2
    exit 1
  fi
  cp "$binary_path" "$INSTALL_DIR/milkman"
  cp "$binary_path" "$INSTALL_DIR/opencode"
else
  if [[ -z "$version" ]]; then
    version="$(curl -fsSL "https://api.github.com/repos/${REPO}/releases/latest" | sed -n 's/.*"tag_name": *"\([^"]*\)".*/\1/p')"
    if [[ -z "$version" ]]; then
      echo -e "${RED}Could not read the latest MilkMan Code release from ${REPO}${NC}" >&2
      exit 1
    fi
  fi
  case "$version" in
    v*) ;;
    *) version="v${version}" ;;
  esac
  asset="milkman-${target}.tar.gz"
  url="https://github.com/${REPO}/releases/download/${version}/${asset}"
  echo -e "${MUTED}Downloading ${url}${NC}"
  curl -fL "$url" -o "$tmp/$asset"
  tar -xzf "$tmp/$asset" -C "$tmp"
  if [[ ! -f "$tmp/milkman" || ! -f "$tmp/opencode" ]]; then
    echo -e "${RED}Release archive ${asset} did not contain milkman and opencode${NC}" >&2
    exit 1
  fi
  mv "$tmp/milkman" "$INSTALL_DIR/milkman"
  mv "$tmp/opencode" "$INSTALL_DIR/opencode"
fi

chmod +x "$INSTALL_DIR/milkman" "$INSTALL_DIR/opencode"

# ~/.local/bin is already on PATH for many shells, so a symlink makes milkman
# available immediately without opening a new terminal.
local_bin="$HOME/.local/bin"
local_bin_on_path=false
case ":${PATH}:" in
  *":${local_bin}:"*) local_bin_on_path=true ;;
esac
if [[ "$local_bin_on_path" == "true" || -d "$local_bin" ]]; then
  mkdir -p "$local_bin"
  ln -sfn "$INSTALL_DIR/milkman" "$local_bin/milkman"
  ln -sfn "$INSTALL_DIR/opencode" "$local_bin/opencode"
fi

if [[ -z "$api_key" && -t 0 ]]; then
  read -r -s -p "MilkMan API key (leave blank to skip): " api_key
  echo
fi

if [[ -n "$api_key" ]]; then
  mkdir -p "$(dirname "$ENV_FILE")"
  umask 077
  printf 'MILKMAN_API_KEY=%q\n' "$api_key" > "$ENV_FILE"
  chmod 600 "$ENV_FILE"
  echo "Saved MILKMAN_API_KEY to ${ENV_FILE}"
fi

path_line="export PATH=\"${INSTALL_DIR}:\$PATH\""
env_line="[ -f \"${ENV_FILE}\" ] && . \"${ENV_FILE}\""

if [[ "$no_modify_path" == "false" ]]; then
  for rc in "$HOME/.zshrc" "$HOME/.bashrc" "$HOME/.profile"; do
    [[ -f "$rc" || "$rc" == "$HOME/.profile" ]] || continue
    touch "$rc"
    if ! grep -F "$INSTALL_DIR" "$rc" >/dev/null 2>&1; then
      printf '\n# MilkMan Code\n%s\n%s\n' "$path_line" "$env_line" >> "$rc"
    fi
  done
fi

echo "Installed MilkMan Code to ${INSTALL_DIR}"
if command -v milkman >/dev/null 2>&1; then
  echo "Run: milkman"
else
  echo "milkman is not on PATH in this shell. Run:"
  echo "export PATH=\"\$HOME/.milkman/bin:\$PATH\" && milkman"
fi
echo "Then: milkman auth login"
echo "Or connect with well-known discovery: opencode auth login https://milkmaninc.com"
