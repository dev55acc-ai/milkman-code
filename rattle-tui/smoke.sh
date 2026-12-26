#!/bin/bash
# Smoke-test the compiled milkman-rattle binary.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
bin=${1:-$here/milkman-rattle}

if [ ! -x "$bin" ]; then
  echo "missing binary: $bin" >&2
  exit 1
fi

echo "== file =="
file "$bin"
file "$bin" | grep -q 'ELF 64-bit LSB .* x86-64' 

echo "== --help =="
"$bin" --help | grep -q '/models'

echo "== frames =="
frames=$("$bin" --frames 4)
echo "$frames" | grep -q 'frame 0'
python3 - "$frames" << 'PY'
import sys
text = sys.argv[1]
blocks = [b.strip() for b in text.split("frame ") if b.strip()]
bodies = ["\n".join(b.splitlines()[1:]) for b in blocks]
assert len(blocks) == 4, len(blocks)
assert len(set(bodies)) == 4, "animation frames did not change"
print("unique_frames", len(set(bodies)))
PY

echo "== slash commands =="
out=$(printf '/models\n/credits\n/connect\n/help\n/quit\n' | "$bin")
echo "$out" | grep -q 'MilkMan Auto'
echo "$out" | grep -q 'MilkMan Code Max'
echo "$out" | grep -q 'MilkMan Fast'
echo "$out" | grep -q 'MilkMan Free'
echo "$out" | grep -q 'openai/gpt-6.3-astra'
echo "$out" | grep -q 'No MilkMan key'
echo "$out" | grep -q 'slash commands'
echo "$out" | grep -q 'rattle x86-64'

echo "== tty quit and ctrl-c =="
python3 - "$bin" << 'PY'
import os, pty, select, sys, time

bin_path = sys.argv[1]

def read_for(fd, seconds):
    out = b""
    end = time.time() + seconds
    while time.time() < end:
        ready, _, _ = select.select([fd], [], [], 0.05)
        if fd in ready:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            out += chunk
    return out

def run(keys):
    pid, fd = pty.fork()
    if pid == 0:
        os.execv(bin_path, ["milkman-rattle"])
    boot = read_for(fd, 0.3)
    for key in keys:
        os.write(fd, key)
        boot += read_for(fd, 0.25)
    boot += read_for(fd, 0.3)
    _, status = os.waitpid(pid, 0)
    return boot, status

blob, status = run([b"/models\r", b"/credits\r", b"/quit\r"])
assert os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0, status
assert b"\x1b[?1049h" in blob and b"\x1b[?1049l" in blob
assert b"MilkMan Auto" in blob
assert b"No MilkMan key" in blob

blob, status = run([b"\x03"])
assert b"\x1b[?1049l" in blob, "Ctrl-C did not restore the alternate screen"
assert b"\x1b[?25h" in blob, "Ctrl-C did not restore the cursor"
print("tty_ok")
PY

echo "smoke ok"
