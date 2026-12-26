#!/bin/bash
# Build milkman-rattle and check it end to end. See tests/ for the details.
#
#   ./smoke.sh                build, then test
#   ./smoke.sh BINARY         test a binary that is already built
#
# MILKMAN_BIN is the milkman program used as the real server. It defaults to the
# one on PATH.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
milkman=$(command -v "${MILKMAN_BIN:-milkman}") || {
  echo "smoke: no milkman program; set MILKMAN_BIN" >&2
  exit 1
}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

if [ $# -gt 0 ]; then
  bin=$1
else
  bin=$here/milkman-rattle
  "$here/build.sh" "$bin" 2>&1 | tee "$tmp/build.log"
  if grep -qi 'warning' "$tmp/build.log"; then
    echo "FAIL  build printed warnings"
    exit 1
  fi
  echo "PASS  build with no warnings"
fi

file "$bin" | grep -q 'ELF 64-bit LSB .* x86-64'
echo "PASS  x86-64 ELF, $(stat -c %s "$bin") bytes"
ldd "$bin"

cc -std=c11 -g -Wall -Wextra -Werror -fsanitize=address,undefined -fno-sanitize-recover \
  "$here"/runtime/*.c "$here/tests/runtime_test.c" -lm -o "$tmp/runtime_test"
ASAN_OPTIONS=detect_leaks=0 "$tmp/runtime_test"
echo "PASS  runtime unit tests (HTTP, SSE, JSON, base64, files, balance, art and renderer) with sanitizers"

"$bin" --help | grep -q -- '--server'
echo "PASS  --help exits 0"
"$bin" --version | grep -Eq '^milkman-rattle [0-9]+\.[0-9]+\.[0-9]+$'
echo "PASS  --version exits 0"
code=0
"$bin" </dev/null >/dev/null 2>&1 || code=$?
[ "$code" = 2 ]
echo "PASS  without a terminal it exits 2"

PYTHONDONTWRITEBYTECODE=1 python3 "$here/tests/pty_smoke.py" "$bin" "$milkman"
echo "smoke ok"
