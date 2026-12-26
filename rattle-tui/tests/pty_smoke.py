"""End-to-end checks of the built binary in a real pseudo-terminal.

usage: pty_smoke.py BINARY MILKMAN

BINARY is milkman-rattle and MILKMAN is a released milkman that it starts as its
server. Homes and folders are temporary, no key is used and nothing is billed."""

import base64
import json
import os
import signal
import sys
import tempfile
import time
import traceback
import urllib.request

from mock_server import SID, Mock, provider
from vt import Tui

BIN, MILKMAN = (os.path.abspath(p) for p in sys.argv[1:3])
CTRL_C = "\x03"
results = []


def check(fn):
    try:
        note = fn() or ""
        results.append(True)
        print(f"PASS  {fn.__doc__}{'  [' + note + ']' if note else ''}", flush=True)
    except Exception:
        results.append(False)
        print(f"FAIL  {fn.__doc__}\n{traceback.format_exc()}", flush=True)


def env(home, **extra):
    return {"HOME": home, "PATH": "/usr/bin:/bin", "TERM": "xterm-256color", "LANG": "C.UTF-8", **extra}


def alive(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


def gone(pid, seconds=5):
    end = time.time() + seconds
    while alive(pid):
        assert time.time() < end, f"process {pid} is still running"
        time.sleep(0.02)


class Live:
    """The TUI with the real server, in a folder whose model is a local fake."""

    def __enter__(self):
        self.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.llm = provider()
        home, self.work = f"{self.dir.name}/home", f"{self.dir.name}/naïve work"
        os.mkdir(home)
        os.mkdir(self.work)
        config = {
            "model": "fake/echo",
            "providers": {
                "fake": {
                    "package": "@opencode/ai/providers/openai-compatible",
                    "settings": {"baseURL": f"http://127.0.0.1:{self.llm.server_port}/v1", "apiKey": "none", "provider": "fake"},
                    "models": {"echo": {"name": "Echo"}},
                }
            },
        }
        with open(f"{self.work}/opencode.json", "w") as f:
            json.dump(config, f)
        self.t = Tui([BIN], env(home, MILKMAN_BIN=MILKMAN), cwd=self.work)
        self.t.wait("● LIVE", 40)
        self.t.wait("ses_", 20)
        (self.server,) = self.t.children()
        return self

    def __exit__(self, *a):
        self.t.close()
        self.llm.shutdown()
        self.dir.cleanup()


class Attached:
    def __enter__(self, **size):
        self.dir = tempfile.TemporaryDirectory()
        self.m = Mock()
        self.t = Tui([BIN, "--server", self.m.url], env(self.dir.name, OPENCODE_PASSWORD="mock-pass"), cwd=self.dir.name)
        self.t.wait("● LIVE")
        self.t.wait(SID)
        return self.t, self.m

    def __exit__(self, *a):
        self.t.close()
        self.m.shutdown()
        self.dir.cleanup()


def live():
    """real milkman serve: spawn, auth, /api/info, server.connected, session, LIVE"""
    with Live() as l:
        with open(f"/proc/{l.server}/cmdline") as f:
            argv = f.read().split("\0")[:-1]
        assert argv[1:] == ["serve", "--stdio", "--port", "0", "--hostname", "127.0.0.1"], argv
        with open(f"/proc/{l.server}/environ") as f:
            password = dict(v.split("=", 1) for v in f.read().split("\0") if "=" in v)["OPENCODE_PASSWORD"]
        assert len(password) == 64 and password not in " ".join(argv)
        sid = next(w for w in l.t.screen.lines()[0].split() if w.startswith("ses_"))
        l.t.send("/connect\r")
        l.t.wait("Connected to milkman 3")  # the version comes from /api/info
        url = listening(l.server)
        req = urllib.request.Request(url + "/api/session/" + sid)
        req.add_header("Authorization", "Basic " + base64.b64encode(f"opencode:{password}".encode()).decode())
        got = json.load(urllib.request.urlopen(req, timeout=10))["data"]
        assert got["id"] == sid and got["location"]["directory"] == l.work, got
        l.t.send(CTRL_C)
        assert l.t.exit() == 0
        l.t.assert_restored()
        gone(l.server)
        return sid


def listening(pid):
    inodes = set()
    for fd in os.listdir(f"/proc/{pid}/fd"):
        try:
            inodes.add(os.readlink(f"/proc/{pid}/fd/{fd}"))
        except OSError:
            pass
    with open("/proc/net/tcp") as f:
        for row in f.readlines()[1:]:
            v = row.split()
            if v[3] == "0A" and f"socket:[{v[9]}]" in inodes:
                return f"http://127.0.0.1:{int(v[1].split(':')[1], 16)}"
    raise AssertionError("the server isn't listening")


def live_reply():
    """real milkman serve: a prompt streams a reply from the engine (local fake model)"""
    with Live() as l:
        l.t.send("hello\r")
        l.t.wait("The real engine streamed this.", 40)
        l.t.wait("ready", 20)
        l.t.wait("fake/echo", 5)
        l.t.send(CTRL_C)
        assert l.t.exit() == 0
        gone(l.server)


def no_orphans():
    """no milkman serve survives Ctrl-C, SIGTERM, SIGHUP, a panic (SIGILL) or SIGKILL"""
    for sig in (None, signal.SIGTERM, signal.SIGHUP, signal.SIGILL, signal.SIGSEGV, signal.SIGKILL):
        with Live() as l:
            if sig is None:
                l.t.send(CTRL_C)
            else:
                l.t.p.send_signal(sig)
            code = l.t.exit()
            want = 0 if sig is None else 128 + sig if sig in (signal.SIGTERM, signal.SIGHUP) else -sig
            assert code == want, (sig, code)
            if sig != signal.SIGKILL:  # nothing can restore after SIGKILL
                l.t.assert_restored()
            gone(l.server)


def server_dies():
    """a killed server shows OFFLINE, keeps the prompt, and /connect starts a new one"""
    with Live() as l:
        os.kill(l.server, signal.SIGKILL)
        l.t.wait("OFFLINE")
        l.t.send("keep me\r")
        l.t.wait("nothing was sent")
        l.t.wait("> keep me")
        l.t.send(CTRL_C + "/connect\r")
        l.t.wait("● LIVE", 40)
        (l.server,) = l.t.children()
        l.t.send(CTRL_C)
        assert l.t.exit() == 0
        gone(l.server)


def no_clears():
    """no ESC[2J after the first frame, across animation, typing, streaming and scrolling"""
    with Attached() as (t, m):
        t.pump(1)
        t.send("scroll\r")
        t.wait("row 199")
        t.send("\x1b[5~\x1b[5~abc")
        t.pump(0.3)
        assert t.raw.count(b"\x1b[2J") == 1 and t.screen.clears == 1, t.screen.clears
        frames, size = t.screen.synced, len(t.raw)
        assert frames > 20, frames
        assert size / frames < 1500, f"{size // frames} bytes a frame"
        t.pump(0.2)
        idle = len(t.raw)
        t.pump(1)
        assert len(t.raw) == idle, "an idle screen must send nothing"
        return f"{frames} frames, {size // frames} bytes on average, 0 when idle"


def editing():
    """UTF-8 typing, Left/Right/Home/End/Backspace/Delete, words, multi-line, paste, history"""
    with Attached() as (t, m):
        line = lambda: t.screen.lines()[-2][3:]
        def expect(text, x):
            t.wait(lambda: line() == text and t.cursor() == (3 + x, 28), 3, f"{text!r} with the cursor at {x}, not {line()!r} {t.cursor()}")
        t.send("héllo 世界 e\u0301")
        expect("héllo 世界 e\u0301", 12)
        t.send("\x1b[D\x1b[D\x1b[D")
        expect("héllo 世界 e\u0301", 8)
        t.send("\x7f")
        expect("héllo 界 e\u0301", 6)
        t.send("\x1b[H" + "¡")
        expect("¡héllo 界 e\u0301", 1)
        t.send("\x1b[F\x7f")
        expect("¡héllo 界", 10)
        t.send("\x1b[1;5D\x1b[3~")
        expect("¡héllo", 7)
        t.send("\x15" + "one two\x17")
        expect("one", 4)
        t.send("two\x01\x0b")
        expect("", 0)
        for b in "é世".encode():  # a character split across reads
            t.send(bytes([b]))
            t.pump(0.01)
        expect("é世", 3)
        t.send("\x15a\x1b\rb\x1b[13;2uc\x0ad")  # Alt-Enter, Shift-Enter, Ctrl-J
        t.wait(lambda: [v.strip() for v in t.screen.lines()[-5:-1]] == ["> a", "b", "c", "d"], 3, "four lines")
        t.send("\x1b[A\x1b[AX")
        t.wait(lambda: t.screen.lines()[-4].strip() == "bX", 3, "Up within the text")
        t.send(CTRL_C + "\x1b[200~x\r\ny\x1b[2")
        t.pump(0.1)
        t.send("01~z\r")
        t.wait(lambda: m.bodies == ["x\nyz"], 3, f"the pasted prompt, not {m.bodies}")
        t.send("draft\x1b[A")
        t.wait(lambda: "> x" in t.screen.lines()[-3] and "yz" in line(), 3, "history")
        t.send("\x1b[B\x1b[B")
        expect("draft", 5)
        t.send("\x15/mo\t")
        expect("/models", 7)


def resizing():
    """live SIGWINCH from 300x80 down to 1x1 redraws cleanly and keeps the text"""
    with Attached() as (t, m):
        t.send("scroll\r")
        t.wait("row 199")
        t.send("世界 stays")
        for cols, rows in ((60, 15), (300, 80), (20, 6), (3, 2), (1, 1), (100, 30)):
            before = t.screen.clears
            t.resize(cols, rows)
            t.wait(lambda: t.screen.clears == before + 1, 3, f"a redraw at {cols}x{rows}")
            t.pump(0.05)
            assert t.p.poll() is None, f"died at {cols}x{rows}"
            if cols >= 20:
                t.wait("世界 stays", 3)
                t.wait("row 199", 3)
        assert t.screen.lines()[-1].startswith(" ready")


def streaming():
    """typing stays immediate while text, reasoning and tools stream (chunked SSE)"""
    with Attached() as (t, m):
        t.send("go\r")
        t.wait("tok3")
        assert "✓ shell  echo hi" in t.screen.text() and "hi from tool" in t.screen.text()
        assert "Thinking it over" in t.screen.text()
        typed, slowest = "", 0
        for c in "typing while it streams":
            typed += c
            t.send(c)
            slowest = max(slowest, t.wait(lambda: t.screen.lines()[-2][3:] == typed.rstrip(), 2, f"{typed!r}"))
            t.pump(0.03)
        assert not m.done.is_set(), "the stream ended before the typing did"
        assert "working" in t.screen.lines()[-1]
        t.wait("tok99 naïve 日本語 done.")
        t.wait("1.2k in  34 out  $0.0601")
        t.wait(lambda: t.screen.lines()[-1].startswith(" ready"), 3, "the end of the turn")
        assert t.screen.lines()[-2] == " > typing while it streams"
        shown, clears = t.screen.lines(), t.screen.clears
        t.p.send_signal(signal.SIGWINCH)  # redraws every cell
        t.wait(lambda: t.screen.clears == clears + 1, 3, "a full redraw")
        t.pump(0.05)
        assert t.screen.lines() == shown, "the accumulated differences don't add up to the full frame"
        assert m.directories == {t_dir(t)}, m.directories
        assert slowest < 0.15, f"an echo took {slowest * 1000:.0f} ms"
        return f"slowest echo {slowest * 1000:.1f} ms during the stream"


def t_dir(t):
    return os.readlink(f"/proc/{t.p.pid}/cwd").replace("/", "%2F")


def flood():
    """200,000 tokens at full speed: typing stays immediate and the view keeps up"""
    with Attached() as (t, m):
        t.send("flood\r")
        t.wait("● w0", 20)
        slowest, typed, start, echoes = 0, "", time.time(), 0
        while f"w{Mock.FLOOD - 1} end" not in t.screen.text():
            assert time.time() - start < 60, "the flood never ended"
            typed += "x"
            t.send("x")
            slowest = max(slowest, t.wait(lambda: t.screen.lines()[-2][3:] == typed, 5, "an echo"))
            echoes += 1
            t.pump(0.02)
            if len(typed) == 60:
                t.send("\x15")
                typed = ""
        assert echoes >= 5, "the flood was too short to type during"
        assert slowest < 0.25, f"an echo took {slowest * 1000:.0f} ms"
        return f"{time.time() - start:.1f} s, slowest of {echoes} echoes {slowest * 1000:.0f} ms"


def scrolling():
    """PgUp holds its place while text arrives, and PgDn or Esc returns to the end"""
    with Attached() as (t, m):
        t.send("scroll\r")
        t.wait("row 199")
        t.send("\x1b[5~")
        t.wait("more lines")
        held = t.screen.lines()[2:20]
        m.event("session.text.delta", assistantMessageID="msg_b", ordinal=0, delta="late\nnews")
        t.pump(0.3)
        assert t.screen.lines()[2:20] == held and "news" not in t.screen.text()
        t.send("\x1b[6~\x1b[6~")
        t.wait("news")
        t.send("\x1b[5~" * 20)
        t.wait("> scroll")
        t.send("\x1b")
        t.wait("news")


def stopping():
    """Ctrl-C interrupts a reply without quitting, and quits when idle"""
    with Attached() as (t, m):
        t.send("stop me\r")
        t.wait("going on")
        t.send(CTRL_C)
        t.wait("Stopped.")
        assert f"POST /api/session/{SID}/interrupt" in m.log and t.p.poll() is None
        t.send(CTRL_C)
        assert t.exit() == 0
        t.assert_restored()


def permissions():
    """a permission request is shown, /allow answers it, and the tool's failure shows"""
    with Attached() as (t, m):
        t.send("ask\r")
        t.wait("wants to use shell: rm x")
        t.send("/allow\r")
        t.wait("✗ shell  rm x")
        t.wait("no such file")
        assert m.bodies[-1] == {"decision": "once"}, m.bodies


def failures():
    """rejected prompts, failed turns, a dropped stream and a wrong password are reported"""
    with Attached() as (t, m):
        t.send("refuse\r")
        t.wait("Not sent: session is archived.")
        t.wait("> refuse")
        t.send(CTRL_C + "fail\r")
        t.wait('quota "used" up')
        m.drop()
        t.wait(lambda: m.log.count("GET /api/event") == 2, 5, "a reconnect")
        t.wait("● LIVE")
        assert m.log.count("POST /api/session") == 1, "reconnecting must keep the session"
        t.send("/models mock/m7\r")
        t.wait("Now using mock/m7.")
        assert m.bodies[-1] == {"model": {"id": "m7", "providerID": "mock"}}
        bad = Tui([BIN, "--server", m.url, "--password", "wrong"], env("/nonexistent"))
        bad.wait("rejected the password")
        bad.wait("OFFLINE")
        bad.close()


def hostile():
    """escape sequences in model output never reach the terminal"""
    with Attached() as (t, m):
        t.send("hostile\r")  # the emulator rejects any sequence the renderer doesn't use
        t.wait("safe")
        t.wait("end")
        assert b"owned" not in t.raw and t.screen.clears == 1


for test in (live, live_reply, no_clears, editing, resizing, streaming, flood, scrolling, stopping,
             permissions, failures, hostile, server_dies, no_orphans):
    check(test)
print(f"{sum(results)} of {len(results)} terminal checks passed")
sys.exit(not all(results))
