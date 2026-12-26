"""End-to-end checks of the built binary in a real pseudo-terminal.

usage: pty_smoke.py BINARY MILKMAN [CHECK...]

BINARY is milkman-rattle and MILKMAN is a released milkman that it starts as its
server. Homes and folders are temporary, no key is used and nothing is billed."""

import base64
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.request

from mock_server import SID, Mock, provider
from vt import PLAIN, Tui, width

GOLD, VIOLET, LILAC, GREEN, RED, DIM = 0xE8C872, 0xA884FF, 0xC9B3FF, 0x7FD88F, 0xFF6B6B, 0x8A8371
CODE_BG, PILL, ADD_BG, DEL_BG, PICK = 0x12101A, 0x241D38, 0x0C2113, 0x2B1013, 0x35294F
IDENT, STRING, COMMENT, TYPE, CODE, FRAME = 0xF4F4F5, 0x6EE7B7, 0x7C8798, 0x7DD3FC, 0xD8D2C2, 0x8A7A4A
BOLD, ITALIC = frozenset({1}), frozenset({3})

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

    def __init__(self, intro=False, **config):
        self.config = config
        self.intro = intro

    def __enter__(self):
        self.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.llm = provider()
        home, self.work = f"{self.dir.name}/home", f"{self.dir.name}/naïve work"
        os.mkdir(home)
        os.mkdir(self.work)
        config = {
            "model": "fake/echo",
            "permissions": [{"action": "shell", "resource": "*", "effect": "ask"}],
            "providers": {
                "fake": {
                    "package": "@opencode/ai/providers/openai-compatible",
                    "settings": {"baseURL": f"http://127.0.0.1:{self.llm.server_port}/v1", "apiKey": "none", "provider": "fake"},
                    "models": {"echo": {"name": "Echo"}, "other": {"name": "Other One"}},
                }
            },
            **self.config,
        }
        subprocess.run(["git", "init", "-q", self.work], check=True)  # the server tracks changes with Git
        with open(f"{self.work}/opencode.json", "w") as f:
            json.dump(config, f)
        self.t = Tui([BIN] if self.intro else [BIN, "--no-intro"], env(home, MILKMAN_BIN=MILKMAN), cwd=self.work)
        if self.intro:
            self.t.wait(lambda: self.t.screen.synced and self.t.children(), 1.2, "server child during the intro")
            assert not self.t.screen.modes.get("25") and "Ask for anything" not in self.t.screen.text()
        self.t.wait("● live", 40)
        self.t.wait("naïve work  ·  fake/echo", 20)  # folder and model arrive with the session
        (self.server,) = self.t.children()
        return self

    def __exit__(self, *a):
        self.t.close()
        self.llm.shutdown()
        self.dir.cleanup()


class Attached:
    def __init__(self, cols=100, rows=30, **env):
        self.env = env
        self.cols, self.rows = cols, rows

    def __enter__(self):
        self.dir = tempfile.TemporaryDirectory()
        self.m = Mock()
        self.t = Tui([BIN, "--no-intro", "--server", self.m.url], env(self.dir.name, OPENCODE_PASSWORD="mock-pass", **{k: v.replace("{url}", self.m.url) for k, v in self.env.items()}), self.cols, self.rows, cwd=self.dir.name)
        self.t.cwd = self.dir.name
        self.t.wait("● live")
        self.t.wait("/a b  ·  mock/vendor/model-x")
        return self.t, self.m

    def __exit__(self, *a):
        self.t.close()
        self.m.shutdown()
        self.dir.cleanup()


def session_id(t):
    t.send("/status\r")
    t.wait(lambda: bool(re.search(r"\bses_\w+", t.screen.text())), 5, "a full session id in /status")
    sid = re.search(r"\bses_\w+", t.screen.text())[0]
    t.send("\x1b")
    closed(t)
    return sid


def draft_rows(t):
    cells = t.screen.cells
    for y, row in enumerate(cells):
        for x in range(len(row) - 1):
            if row[x:x + 2] != ["│", ">"]:
                continue
            edge = row.index("│", x + 2)
            values = []
            for v in cells[y:]:
                if v[x] != "│":
                    break
                values.append("".join(v[x + 3:edge]).rstrip())
            if values == ["Ask for anything"]:
                values = [""]
            return x + 3, y, values
    return 0, 0, []


def draft(t):
    return "\n".join(draft_rows(t)[2])


def live():
    """real milkman serve: spawn, auth, /api/info, server.connected, session, LIVE"""
    with Live() as l:
        with open(f"/proc/{l.server}/cmdline") as f:
            argv = f.read().split("\0")[:-1]
        assert argv[1:] == ["serve", "--stdio", "--port", "0", "--hostname", "127.0.0.1"], argv
        with open(f"/proc/{l.server}/environ") as f:
            password = dict(v.split("=", 1) for v in f.read().split("\0") if "=" in v)["OPENCODE_PASSWORD"]
        assert len(password) == 64 and password not in " ".join(argv)
        sid = session_id(l.t)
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
    with Attached(71, 30) as (t, m):
        t.pump(1)
        t.send("go\r")
        t.wait("done.")
        t.wait(" ready")
        t.send("/clear\rscroll\r")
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
        line = lambda: draft(t)
        def expect(text, x):
            t.wait(lambda: line() == text and t.cursor() == (draft_rows(t)[0] + x, draft_rows(t)[1]), 3, f"{text!r} with the cursor at {x}, not {line()!r} {t.cursor()}")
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
        t.wait(lambda: line() == "a\nb\nc\nd", 3, "four lines")
        t.send("\x1b[A\x1b[AX")
        t.wait(lambda: line() == "a\nbX\nc\nd", 3, "Up within the text")
        t.send(CTRL_C + "\x1b[200~x\r\ny\x1b[2")
        t.pump(0.1)
        t.send("01~z\r")
        t.wait(lambda: m.bodies == ["x\nyz"], 3, f"the pasted prompt, not {m.bodies}")
        t.send("draft\x1b[A")
        t.wait(lambda: line() == "x\nyz", 3, "history")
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
            slowest = max(slowest, t.wait(lambda: draft(t) == typed.rstrip(), 2, f"{typed!r}"))
            t.pump(0.03)
        assert not m.done.is_set(), "the stream ended before the typing did"
        assert "working" in t.screen.lines()[-1]
        t.wait("tok99 naïve 日本語 done.")
        t.wait("1.2k in  34 out  $0.0601")
        t.wait(lambda: t.screen.lines()[-1].startswith(" ready"), 3, "the end of the turn")
        assert draft(t) == "typing while it streams"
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
            slowest = max(slowest, t.wait(lambda: draft(t) == typed, 5, "an echo"))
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


def one_clear(t):
    assert t.raw.count(b"\x1b[2J") == 1 and t.screen.clears == 1, f"{t.screen.clears} clears"


def row_styles(s, text):
    """The foregrounds and the backgrounds that text is drawn in."""
    y, x = s.find(text)
    cells = [s.styles[y][x + i] for i in range(sum(width(c) for c in text)) if s.cells[y][x + i] not in (" ", "")]
    return {c[0] for c in cells}, {c[1] for c in cells}


def fade(color):
    return sum((color >> n & 255) * 5 // 8 << n for n in (0, 8, 16))


def color(s, line, word):
    """The color of word on the row that holds line."""
    y, _ = s.find(line)
    row = "".join(c or "\0" for c in s.cells[y])
    x = row.index(line) + line.index(word)
    found = {s.styles[y][x + i][0] for i in range(len(word))}
    assert len(found) == 1, f"{word!r} in {line!r} has {len(found)} colors"
    return found.pop()


def model_picker():
    """/models: list from the server, live filter, Enter switches and updates the header"""
    with Attached() as (t, m):
        t.send("/models\r")
        t.wait("Models 501")
        t.wait("Model X")  # opens on the model in use, the last of the list
        fg, bg, attrs = t.screen.look("Model X")
        assert bg == PICK and "● Model X" in t.screen.text() and "free" in t.screen.text()
        t.send("MODEL 42")
        t.wait("15 of 501")
        assert "200.0k context  $3.00 in $15.00 out" in t.screen.text()
        assert t.screen.look("Model 42")[1] == PICK and t.screen.look("Model 420")[1] != PICK
        t.send("\x1b[B\x1b[B\x1b[A")
        t.wait(lambda: t.screen.look("Model 420")[1] == PICK, 3, "prefix match next, using the arrows")
        t.send("\x1b[6~\x1b[6~")
        t.wait(lambda: t.screen.look("Model 442")[1] == PICK, 3, "PgDn")
        t.send("\x7f\x7f\x7f zz")
        t.wait("Nothing matches.")
        t.send("\x15m7 7")
        t.wait("Model 77")
        t.send("\x1b[5~\r")
        t.wait("Now using mock/m7")
        name = m.bodies[-1]["model"]["id"]
        assert m.bodies[-1] == {"model": {"id": name, "providerID": "mock"}} and f"POST /api/session/{SID}/model" in m.log
        assert f"mock/{name}" in t.screen.lines()[0] and "Esc close" not in t.screen.text()
        t.send("/models model 49\r")  # a search opens the list already filtered
        t.wait("of 501")
        t.send("\x1b")
        t.wait(lambda: "Esc close" not in t.screen.text(), 3, "Esc")
        assert t.p.poll() is None and len(m.bodies) == 1
        one_clear(t)


def session_picker():
    """/sessions: list, switch, full paged history with prompts, thinking, tools; /new starts fresh"""
    with Attached() as (t, m):
        m.sessions["ses_old"] = {"title": "Fix the 日本語 parser", "messages": []}
        for i in range(410):  # three pages
            m.add("user", "ses_old", text=f"old prompt {i}")
        m.add("assistant", "ses_old", content=[
            {"type": "reasoning", "text": "An old thought"},
            {"type": "text", "text": "An **old** reply"},
            {"type": "tool", "id": "call_1", "name": "edit", "state": {"status": "completed", "input": {"path": "a.c", "oldString": "x", "newString": "y"}, "content": []}},
            {"type": "tool", "id": "call_2", "name": "read", "state": {"status": "error", "input": {"path": "b.c"}, "error": {"message": "no such file"}}},
        ])
        m.add("idle", "ses_old", outcome="interrupted")
        t.send("hello from the first\r")
        t.wait("done.")
        t.send("/sessions\r")
        t.wait("Fix the 日本語 parser")
        assert "2h ago" in t.screen.text() and "● First session" in t.screen.text(), t.screen.text()
        t.send("parser\r")
        t.wait("Stopped.")
        text = t.screen.text()
        assert "Fix the 日本語 parser" in t.screen.lines()[0]
        assert text.count("> old prompt 409") == 1, text
        assert "│ An old thought" in text and "● An old reply" in text and "✓ edit  a.c  +1 -1" in text and "✗ read  b.c" in text
        assert "hello from the first" not in text and "5 in  6 out  $0.5000" in text
        assert sum("ses_old/message" in v for v in m.log) == 3, m.log
        t.send("\x1b[5~" * 60)
        t.wait("> old prompt 0")
        assert t.screen.lines()[2:6] == ["▌> old prompt 0", "", "▌> old prompt 1", ""], t.screen.text()
        m.event("session.text.delta", assistantMessageID="x", ordinal=0, delta="for the other session")
        t.send("/new\r")
        t.wait("@ files")
        assert session_id(t) == "ses_new1"
        assert m.creates[-1]["model"] == {"id": "vendor/model-x", "providerID": "mock"}, m.creates
        assert "old prompt" not in t.screen.text() and "for the other" not in t.screen.text()
        t.send("/sessions\r")
        t.wait("2h ago")
        t.send("First\r")
        t.wait("> hello from the first")
        one_clear(t)


def markdown():
    """Markdown: headings, bold, italic, code, lists, fences, streamed in pieces and wrapped"""
    with Attached() as (t, m):
        t.send("markdown\r")
        t.wait("Unclosed **mark")
        t.wait(lambda: t.screen.lines()[-1].startswith(" ready"), 3, "the end")
        s = t.screen
        text = s.text()
        assert s.look("Big plan") == (GOLD, 0, BOLD) and s.look("Steps") == (GOLD, 0, BOLD) and s.look("End") == (VIOLET, 0, BOLD)
        assert s.look("bold words")[2] == BOLD and s.look("slanted ones")[2] == ITALIC
        assert s.look("inline_code()") == (LILAC, PILL, PLAIN[2])
        assert "Some bold words and slanted ones with inline_code(), but 2 * 3 * 4 and snake_case_name stay." in text
        y, x = s.find("• first point")
        assert s.lines()[y + 1].startswith(" " * (x + 2)) and s.lines()[y + 1][x + 2] != " ", "a hanging indent"
        assert "1. numbered" in text and "#" not in "\n".join(s.lines()[2:]) and "`" not in text
        y, x = s.find("╭─ rust ─")
        assert row_styles(s, "fn main() { **not bold** }")[1] == {CODE_BG} and s.lines()[y + 1][x] == "│" and s.lines()[y + 2][x] == "╰"
        assert s.styles[y + 1][s.cols - 2][1] == CODE_BG, "the panel is as wide as the text"
        assert "Unclosed **mark and naïve 日本語 text." in text
        for cols in (30, 12, 5, 100):  # the narrow ones only have to survive
            t.resize(cols, 30)
            t.pump(0.15)
            assert t.p.poll() is None, cols
        assert t.screen.text() == text, "resizing back must give the same screen"


def diffs():
    """/diff shows files, hunks, green + and red - lines; edit, write and shell cards; Ctrl-O"""
    with Attached() as (t, m):
        t.send("/diff\r")
        t.wait("No changes are recorded")
        patch = "diff --git a/src/a.rs b/src/a.rs\nindex 1..2 100644\n--- a/src/a.rs\n+++ b/src/a.rs\n@@ -1,3 +1,3 @@ fn a\n same line\n--- old text\n+new text\n"
        m.diffs = [
            {"file": "src/a.rs", "patch": patch, "additions": 1, "deletions": 1, "status": "modified"},
            {"file": "gone.txt", "patch": "--- a/gone.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-bye\n", "additions": 0, "deletions": 1, "status": "deleted"},
        ]
        t.send("/diff\r")
        t.wait("The last turn changed 2 files: +1 -2")
        s = t.screen
        assert "± src/a.rs  +1 -1  modified" in s.text() and "± gone.txt  +0 -1  deleted" in s.text()
        # The sign keeps the color of the change, and the code has its own.
        fg, bg = row_styles(s, "+new text")
        assert fg == {GREEN, IDENT} and bg == {ADD_BG}, (fg, bg)
        fg, bg = row_styles(s, "--- old text")
        assert fg == {RED, CODE, IDENT} and bg == {DEL_BG}, (fg, bg)
        assert s.look("@@ -1,3 +1,3 @@ fn a")[0] == VIOLET and s.look(" same line")[0] == fade(IDENT)
        assert s.look("-bye") == (RED, DEL_BG, PLAIN[2]), "a .txt file has no language"
        assert "index 1..2" not in s.text() and "+++ b/" not in s.text()
        t.send("/clear\redit\r")
        t.wait("✗ shell  make")  # it exited with 2
        t.wait("Exit code: 2")
        t.wait(" ready")
        assert "✓ edit  src/main.rs  +2 -1" in s.text() and "✓ write  big.txt  +40 -0" in s.text()
        assert row_styles(s, "-    old();") == ({RED, IDENT, CODE}, {DEL_BG}) and row_styles(s, "+    more();") == ({GREEN, IDENT, CODE}, {ADD_BG})
        assert "… 30 more lines  Ctrl-O shows all" in s.text() and "Exit code: 2" in s.text() and "line 25" not in s.text()
        t.send("\x0f")
        t.wait("+line 39")
        t.send("\x0f")
        t.wait("… 30 more lines")
        one_clear(t)


def hotkeys():
    """permission card: 1, 2 and 3 (and a, A, d) answer it; a draft is never taken for an answer"""
    with Attached() as (t, m):
        want = [("1", "once"), ("2", "always"), ("3", "reject"), ("a", "once"), ("A", "always"), ("d", "reject")]
        for i, (key, decision) in enumerate(want):
            m.event("permission.asked", id=f"per_{i}", sessionID=SID, action="shell", resources=[f"rm {i}", "ls"], save=["rm *"])
            t.wait(f"MilkMan wants to use shell: rm {i}")
            assert t.screen.look(f"MilkMan wants to use shell: rm {i}")[1] == GOLD
            assert "[1/a] Allow once   [2/A] Always allow   [3/d] Reject" in t.screen.text() and "Always covers: rm *" in t.screen.text()
            t.pump(0.4)
            t.send(key)
            t.wait(lambda: m.bodies and m.log[-1].endswith(f"/permission/per_{i}/reply"), 3, "the reply")
            assert m.bodies[-1] == {"decision": decision}, (key, m.bodies)
            t.wait(lambda: "[1/a]" not in t.screen.text(), 3, "the card to go")
        sent = len(m.bodies)
        t.send("draf")
        m.event("permission.asked", id="per_x", sessionID=SID, action="edit", resources=["a.txt"])
        t.wait("wants to use edit: a.txt")
        t.pump(0.4)
        t.send("t 1ad")
        t.wait("> draft 1ad")
        assert len(m.bodies) == sent, "typing answered the question"
        t.send("\x15")
        t.pump(0.1)
        m.event("permission.replied", sessionID=SID, requestID="per_x", reply="once")  # answered elsewhere
        t.wait(lambda: "[1/a]" not in t.screen.text(), 3, "the card to go")
        one_clear(t)


def forms():
    """question forms: choices, conditions, multi-select, numbers, skipping, and dismissing"""
    with Attached() as (t, m):
        t.send("question\r")
        t.wait("Questions: Color")
        assert "> 1. Red  warm" in t.screen.text() and "3. Something else" in t.screen.text()
        t.send("2")
        t.wait("Questions: Why")
        t.send("it's \"nice\"\r")
        t.wait("Questions: Sizes")
        t.send(" \x1b[B\x1b[B \r")
        t.wait("Questions: How many")
        t.send("4.5\r")
        t.wait("whole number")
        t.send("\x15-12\r")
        t.wait("Questions: Sure")
        t.send("2")
        t.wait("Your answers")
        assert m.bodies[-1] == {"answer": {"q0": "blue", "why": 'it\'s "nice"', "sizes": ["S", "L"], "count": -12, "sure": False}}, m.bodies
        t.wait(lambda: "Sending" not in t.screen.text(), 3, "the card to go")
        t.wait(lambda: t.screen.lines()[-1].startswith(" ready"), 3, "the end")
        t.send("question\r")
        t.wait("Questions: Color")
        t.send("\x1b")
        t.wait("Dismissed: Questions")
        t.wait(lambda: f"DELETE /api/session/{SID}/form/frm_1" in m.log, 3, "the cancel")
        m.reply.set()
        one_clear(t)


def resync():
    """a dropped stream shows RECONNECTING, backs off, and fills in what was missed, once"""
    with Attached() as (t, m):
        t.send("/help\rfail\r")
        t.wait('quota "used" up')
        t.send("cut off\r")
        t.wait("It starts here")
        t.wait("RECONNECTING")
        start, tried = time.time(), []
        while len(tried) < 4:
            t.pump(0.01)
            n = m.log.count("GET /api/event") - 1
            tried += [time.time() - start] * (n - len(tried))
            assert time.time() - start < 8, tried
        gaps = [b - a for a, b in zip(tried, tried[1:])]
        assert all(abs(g - w) < 0.2 for g, w in zip(gaps, (0.5, 1, 2))), gaps
        assert "working" in t.screen.lines()[-1]
        m.asks = [{"id": "per_late", "sessionID": SID, "action": "shell", "resources": ["late"]}]
        m.down = False
        t.wait("● LIVE", 5)
        t.wait("A missed second reply.")
        t.wait("wants to use shell: late")  # asked while the stream was down
        t.pump(0.4)
        t.send("1")
        t.wait(lambda: t.screen.lines()[-1].startswith(" ready"), 3, "the turn to be over")
        once = ["It starts here and ends there.", "It starts here", "A missed second reply.", "✓ shell  date", "missed output", "> cut off", "> fail", 'quota "used" up', "  /help  "]
        shown = t.screen.text()
        assert [shown.count(v) for v in once[:-1]] == [1] * (len(once) - 1), shown
        m.asks = []
        m.drop()  # a second round with nothing new changes nothing
        t.wait(lambda: m.log.count("GET /api/session/active") == 2, 5, "the second resync")
        t.pump(0.1)
        assert t.screen.text() == shown
        assert m.log.count("POST /api/session") == 1
        one_clear(t)
        return "retries after " + ", ".join(f"{g:.2f}" for g in gaps) + " s"


def small_windows():
    """pickers, permission cards and question forms survive every size, and stay usable at 40x12"""
    with Attached() as (t, m):
        t.send("markdown\r")
        t.wait("Unclosed **mark")
        steps = (
            (lambda: t.send("/models\r"), "Esc close", lambda: t.send("\x1b")),
            (lambda: t.send("/mcp\r"), "MCP servers", lambda: t.send("\x1b")),
            (lambda: t.send("/status\r"), "Status", lambda: t.send("\x1b")),
            (lambda: m.event("permission.asked", id="per_1", sessionID=SID, action="shell", resources=["word " * 60, "ls"]), "MilkMan wants", lambda: t.send("\x153")),
            (lambda: t.send("question\r"), "Esc dismisses", lambda: t.send("\x1b")),
        )
        for start, mark, finish in steps:
            t.resize(100, 30)
            t.pump(0.1)
            start()
            t.wait(mark)
            for cols, rows in ((1, 1), (2, 5), (7, 4), (20, 6), (13, 9), (300, 5), (24, 80), (40, 12)):
                t.resize(cols, rows)
                t.pump(0.06)
                t.send("\x1b[B\x1b[A")
                t.pump(0.03)
                assert t.p.poll() is None, f"died at {cols}x{rows} with {mark}"
            t.wait(mark, 3)
            if mark == "MilkMan wants":
                t.wait("Clear your draft, then 1, 2 or 3")  # the arrows recalled a prompt
            t.pump(0.4)
            finish()
            t.wait(lambda: mark not in t.screen.text(), 3, "it to close")
        assert {"decision": "reject"} in m.bodies


def live_work():
    """real milkman serve: write, edit, permission, question, /diff, /models, /new, /sessions with history"""
    with Live() as l:
        t = l.t
        t.send("use tools\r")
        t.wait("wants to use shell: echo from the shell", 40)
        t.pump(0.4)
        t.send("1")
        t.wait("Which one?", 20)
        t.send("\x1b[B\r")
        t.wait("The real engine streamed this.", 20)
        t.wait("ready", 20)
        shown = t.screen.text()
        for want in ("✓ write  a.txt  +2 -0", "✓ edit  a.txt  +2 -1", "✓ shell  echo from the shell", "│ from the shell", "Pick: Right"):
            assert want in shown, f"{want!r} isn't in\n{shown}"
        sid = session_id(t)
        t.send("/clear\r/diff\r")
        t.wait("± a.txt  +3 -0  added")
        assert t.screen.look("+one") == (GREEN, ADD_BG, PLAIN[2])
        t.send("/models\r")
        t.wait("Esc close")
        t.send("other one")
        t.wait("1 of")
        t.send("\r")
        t.wait("Now using fake/other.")
        assert "fake/other" in t.screen.lines()[0]
        t.send("/new\r")
        t.wait("@ files", 10)
        t.wait("naïve work  ·  fake/other", 10)
        assert session_id(t) != sid
        assert "fake/other" in t.screen.text()
        t.send("/sessions\r")
        t.wait(sid[:16])
        t.send(sid + "\r")
        t.wait("> use tools")
        shown = t.screen.text()
        for want in ("> use tools", "✓ write  a.txt  +2 -0", "✓ edit  a.txt  +2 -1", "✓ shell  echo from the shell", "✓ question"):
            assert shown.count(want) == 1, f"{want!r} isn't in\n{shown}"
        one_clear(t)


def highlighting():
    """syntax colors in Rust, TypeScript, Python, JSON and diff fences, the same streamed, wrapped and resized"""
    with Attached() as (t, m):
        t.resize(100, 50)
        t.send("code\r")
        t.wait("let plain = 42;")
        t.wait(lambda: t.screen.lines()[-1].startswith(" ready"), 3, "the end")
        want = [
            ("// count the words", "// count the words", COMMENT),
            ("fn count(text: &str) -> Option<usize> {", "fn", VIOLET),
            ("fn count(text: &str) -> Option<usize> {", "count", IDENT),
            ("fn count(text: &str) -> Option<usize> {", "str", TYPE),
            ("fn count(text: &str) -> Option<usize> {", "Option", TYPE),
            ("let total = 42; /* a note", "42", GOLD),
            ("let total = 42; /* a note", "/* a note", COMMENT),
            ("that goes on */ let c = 'x';", "that goes on */", COMMENT),
            ("that goes on */ let c = 'x';", "let", VIOLET),
            ("that goes on */ let c = 'x';", "'x'", STRING),
            ('println!("hi {}", MAX_SIZE);', "println!", TYPE),
            ('println!("hi {}", MAX_SIZE);', '"hi {}"', STRING),
            ('println!("hi {}", MAX_SIZE);', "MAX_SIZE", GOLD),
            ("const answer: number = await load(`a ${b}`); // done", "const", VIOLET),
            ("const answer: number = await load(`a ${b}`); // done", "number", TYPE),
            ("const answer: number = await load(`a ${b}`); // done", "await", VIOLET),
            ("const answer: number = await load(`a ${b}`); // done", "`a ${b}`", STRING),
            ("const answer: number = await load(`a ${b}`); // done", "// done", COMMENT),
            ("def area(r=1.5):", "def", VIOLET),
            ("def area(r=1.5):", "1.5", GOLD),
            ('"""Doc', '"""Doc', STRING),
            ('string"""', 'string"""', STRING),
            ("return None", "None", GOLD),
            ('{"name": "milk", "size": 12, "ok": true}', '"name"', TYPE),
            ('{"name": "milk", "size": 12, "ok": true}', '"milk"', STRING),
            ('{"name": "milk", "size": 12, "ok": true}', "12", GOLD),
            ('{"name": "milk", "size": 12, "ok": true}', "true", GOLD),
            ("-return nil", "-", RED),
            ("-return nil", "return", VIOLET),
            ('+return "new"', "+", GREEN),
            ('+return "new"', '"new"', STRING),
            ("let plain = 42;", "let plain = 42;", CODE),
        ]
        s = t.screen
        for line, word, wanted in want:
            got = color(s, line, word)
            assert got == wanted, f"{word!r} in {line!r} is {got:06x}, not {wanted:06x}"
        assert row_styles(s, '+return "new"')[1] == {ADD_BG} and row_styles(s, "-return nil")[1] == {DEL_BG}
        whole = (s.cells, s.styles)
        t.resize(20, 50)
        t.pump(0.2)
        text = "".join(v[5:] for v in s.lines()).replace(" ", "")
        assert "thatgoeson*/letc='x';" in text and 'println!("hi{}",MAX_SIZE);' in text, s.text()
        t.resize(100, 50)
        t.wait(lambda: s.cells[:-1] == whole[0][:-1] and s.styles[:-1] == whole[1][:-1], 3, "the same picture after a resize")
        return f"{len(want)} tokens"


def tables():
    """Markdown tables: box borders line up, gold header, alignment, wrapping, and any width"""
    with Attached() as (t, m):
        t.send("table\r")
        t.wait("After | it.")
        t.wait(lambda: t.screen.lines()[-1].startswith(" ready"), 3, "the end")
        s = t.screen

        def box():
            y, x = s.find("┌")
            rows = []
            while s.cells[y][x] in "┌│├└":
                rows.append(s.cells[y][x:])
                y += 1
            bars = [i for i, c in enumerate(rows[0]) if c in "┌┬┐"]
            for r in rows:
                assert [i for i, c in enumerate(r) if c and c in "┌┬┐├┼┤└┴┘│"] == bars, "crooked:\n" + s.text()
            assert "".join(rows[-1]).strip().strip("└┘").replace("┴", "").strip("─") == "", s.text()
            return ["".join(r).rstrip() for r in rows]

        rows = box()
        assert len(rows) == 6 and rows[0].count("┬") == 2 and rows[2].count("┼") == 2 and rows[5].count("┴") == 2, rows
        assert s.look("Model") == (GOLD, 0, BOLD) and s.look("Notes") == (GOLD, 0, BOLD) and s.look("┌")[0] == FRAME
        assert s.look("fast")[2] == BOLD and s.look("a|b") == (LILAC, PILL, PLAIN[2]), rows
        assert "│  $0.10 │" in rows[3] and "│ $12.00 │" in rows[4] and "│ 日本語 │" in rows[4], rows
        assert "Before it." in s.text() and "**" not in s.text() and "---" not in s.text()
        t.resize(50, 30)
        t.wait(lambda: "long note that" in s.text() and "narrow " in s.text(), 3, "the wrapped note")
        rows = box()
        assert len(rows) > 7 and max(sum(width(c) for c in r) for r in rows) <= 46 and rows[4].startswith("├"), rows
        for cols in (30, 12, 5, 1, 100):
            t.resize(cols, 30)
            t.pump(0.1)
            assert t.p.poll() is None, cols
        assert len(box()) == 6


def swarm():
    """subagents: live badge, /swarm tree with states, Enter opens a transcript, Backspace, Esc and /swarm go back"""
    with Attached() as (t, m):
        s = t.screen
        t.send("swarm\r")
        t.wait("◆ 3 agents")
        assert s.look("◆")[0] == VIOLET and s.look("3 agents") == (GOLD, 0, BOLD) and "3 agents" in s.lines()[0]
        t.send("/swarm\r")
        t.wait("Read the fixtures")
        text = s.text()
        for want in ("main", "├─ explore  Map the parser", "└─ general  Write the tests", "   └─ explore  Read the fixtures"):
            assert want in text, f"{want!r} isn't in\n{text}"
        assert text.count("● running") == 4, text
        m.child_done("ses_kid3", ok=False)
        t.wait("✗ error")
        t.wait("◆ 2 agents")
        t.send("\x1b[B\r")
        t.wait("Found three so far.")
        text = s.text()
        assert "> Find every parser entry point." in text and "Splitting the work" not in text, text
        assert "↳ explore" in s.lines()[0] and "Map the parser" in s.lines()[0] and "Esc back to the main session" in text
        m.event("session.text.delta", sessionID="ses_kid1", assistantMessageID="msg_k", ordinal=0, delta="Live from the child")
        t.wait("Live from the child")
        m.event("permission.asked", id="per_k", sessionID="ses_kid2", action="shell", resources=["ls"])
        t.wait("wants to use shell: ls")  # a sibling's question reaches every transcript
        t.pump(0.4)
        t.send("1")
        t.wait(lambda: "POST /api/session/ses_kid2/permission/per_k/reply" in m.log, 3, "the answer")
        t.send("\x7f")
        t.wait("> swarm")
        assert "First session" in s.lines()[0] and "Found three" not in s.text() and "↳" not in s.text(), s.text()
        for back in ("\x1b", "/swarm\r"):
            t.send("\x07")  # Ctrl-G
            t.wait("Enter open its transcript")
            t.send("parser\r")
            t.wait("Found three so far.")
            t.send("draft\x7f\x7f\x7f\x7f\x7f")
            t.pump(0.1)
            assert "Map the parser" in s.lines()[0], "Backspace that deletes text must not leave"
            t.send(back)
            t.wait("> swarm")
        m.child_done("ses_kid1")
        t.wait("◆ 1 agent")
        m.child_done("ses_kid2")
        t.wait(lambda: "◆" not in s.lines()[0], 3, "the badge to go")
        m.drop()  # the tree comes back from GET /api/session?parentID=
        t.wait(lambda: m.log.count("GET /api/event") == 2, 5, "a reconnect")
        t.wait("● LIVE")
        t.send("\x07")
        t.wait("Write the tests")
        t.wait(lambda: s.text().count("✓ done") == 2 and s.text().count("✗ error") == 1, 3, "the finished ones")
        t.send("\x07")
        t.wait(lambda: "Esc close" not in s.text(), 3, "Ctrl-G to close it")
        assert any(v.startswith("GET /api/session?") and f"parentID={SID}" in v for v in m.log)
        one_clear(t)


def agents():
    """/agent: primary agents from the server, the active one marked, switching by list, by name and for /new"""
    with Attached() as (t, m):
        s = t.screen
        t.send("/agent\r")
        t.wait("Plans without changing files")
        text = s.text()
        assert "● Build" in text and "Explore" not in text and "Title" not in text, text
        t.send("pla")
        t.wait("1 of 2")
        t.send("\r")
        t.wait("Now working with the plan agent.")
        assert m.bodies[-1] == {"agent": "plan"} and f"POST /api/session/{SID}/agent" in m.log
        assert " plan " in s.lines()[0]
        t.send("/agent\r")
        t.wait("● Plan")
        t.send("\x1b")
        t.wait(lambda: "Esc close" not in s.text(), 3, "Esc")
        t.send("/agent build\r")
        t.wait("Now working with the build agent.")
        assert m.bodies[-1] == {"agent": "build"}
        t.send("/agent plan\r")
        t.wait(lambda: m.bodies[-1] == {"agent": "plan"}, 3, "the switch")
        t.send("/new\r")
        t.wait("@ files")
        assert session_id(t) == "ses_new1"
        assert m.creates[-1]["agent"] == "plan", m.creates
        one_clear(t)


def mentions():
    """@ lists files of the folder, filters as you type, inserts with Tab or Enter, and attaches them"""
    with Attached() as (t, m):
        s, root = t.screen, t.cwd
        for path in ("src/parser.rs", "src/lexer.rs", "src/日本 x.md", "docs/parser.md", "node_modules/parser.js", ".git/parser", "target/parser.o"):
            os.makedirs(os.path.dirname(f"{root}/{path}"), exist_ok=True)
            open(f"{root}/{path}", "w").close()
        line = lambda: draft(t)
        t.send("a@b ")
        t.pump(0.1)
        assert "src/lexer.rs" not in s.text(), "an address isn't a mention"
        t.send("look at @")
        t.wait("src/lexer.rs")
        text = s.text()
        assert "node_modules" not in text and ".git/" not in text and "target/" not in text and "4 of 4 files" in text, text
        t.send("PARS")
        t.wait("2 of 4 files")
        assert s.look("parser.md")[:2] == (GOLD, PICK) and "lexer" not in s.text()
        t.send("\x1b[B")
        t.wait(lambda: s.look("parser.rs")[1] == PICK, 3, "Down")
        t.send("\t")
        t.wait(lambda: line() == "a@b look at @src/parser.rs", 3, "the path")
        assert "of 4 files" not in s.text() and t.cursor()[0] == draft_rows(t)[0] + 27
        t.send("and @x.m")
        t.wait("1 of 4 files")
        t.send("\r")
        t.wait(lambda: line() == "a@b look at @src/parser.rs and @src/日本 x.md", 3, "the second path")
        assert m.bodies == [], "Enter chose a file and must not send"
        t.send("@lex")
        t.wait("1 of 4 files")
        t.send("\x1b")
        t.wait(lambda: "of 4 files" not in s.text(), 3, "Esc")
        t.send("er")
        t.pump(0.1)
        assert "of 4 files" not in s.text(), "a dismissed list stays closed"
        t.send("\x17\r")
        t.wait(lambda: m.bodies, 3, "the prompt")
        assert m.bodies[0].strip() == "a@b look at @src/parser.rs and @src/日本 x.md", m.bodies
        files = m.files[0]
        assert [f["name"] for f in files] == ["src/parser.rs", "src/日本 x.md"], files
        assert files[0]["uri"] == "file://" + os.path.realpath(root) + "/src/parser.rs" and files[1]["uri"].endswith("/src/%E6%97%A5%E6%9C%AC%20x.md")
        for f in files:
            a, b = f["mention"]["start"], f["mention"]["end"]
            assert m.bodies[0][a:b] == f["mention"]["text"] == "@" + f["name"]
        one_clear(t)


def connecting():
    """/connect: the key shows as dots only, reaches the key route, and never the screen, argv or history"""
    with Attached() as (t, m):
        s, key = t.screen, "sk-or-S3cret\"k"
        t.send("/connect openrouter\r")
        t.wait("API key for openrouter")
        t.send(key[:6])
        t.wait("••••••")
        t.send(f"\x1b[200~{key[6:]}\n\x1b[201~")
        t.wait("•" * len(key))
        assert "•" * (len(key) + 1) not in s.text()
        with open(f"/proc/{t.p.pid}/cmdline") as f:
            assert "S3c" not in f.read()
        t.send("\r")
        t.wait("Saved your key for openrouter.")
        assert m.keys == [("openrouter", {"key": key})] and "POST /api/integration/openrouter/connect/key" in m.log
        t.send("/connect nope\r")
        t.wait("API key for nope")
        t.send("sk-S3cret\r")
        t.wait("Your key wasn't saved: Integration not found: nope.")
        t.send("/connect strict\r")
        t.wait("API key for strict")
        t.send("sk-S3cret\r")
        t.wait("the server answered HTTP 400")
        t.send("/connect milkman\r")
        t.wait("API key for milkman")
        t.send("sk-S3cret\x15ab\x1b")
        t.wait(lambda: "API key for milkman" not in s.text(), 3, "Esc")
        t.send("/connect list\r")
        t.wait("● connected")
        assert "> " in s.text() and "MilkMan AI" in s.lines()[4] and "Only SSO" not in s.text(), s.text()
        t.send("\r")
        t.wait("API key for milkman")
        t.send("\x03")
        assert len(m.keys) == 1
        t.send("\x1b[A")
        t.pump(0.2)
        assert b"S3c" not in t.raw and b"sk-" not in t.raw, "the key reached the terminal"
        t.send("\x15/connect openrouter sk-typed\r")
        t.wait("Don't type a key after the command")
        t.send("\x1b[A")
        t.wait(lambda: draft(t) == "/connect list", 3, "a history without the key")
        one_clear(t)


def credits():
    """/credits: session use at once, then the balance from a background request; typing never waits"""
    for key, want in (("mm_live_ok", "MilkMan balance: $12.35"), ("mm_live_bad", "MilkMan doesn't accept"), ("", "Start with MILKMAN_API_KEY set")):
        with Attached(MILKMAN_API_KEY=key, MILKMAN_BASE_URL="{url}/v1") as (t, m):
            t.send("/credits\r")
            t.wait("This session: $0.0000")
            slowest = 0
            if key:
                t.wait(lambda: m.account, 5, "the request")
                for i in range(1, 11):
                    t.send("x")
                    slowest = max(slowest, t.wait(lambda: draft(t) == "x" * i, 2, "the echo"))
                assert "MilkMan balance" not in t.screen.text() and "accept" not in t.screen.text(), "the reply came before the typing"
                assert m.account == ["Bearer " + key]
                echo = slowest
            t.wait(want)
            one_clear(t)
            assert t.children() == [], "curl is still here"
    return f"slowest echo {echo * 1000:.1f} ms while it waits"


def live_swarm():
    """real milkman serve: a subagent in the badge and /swarm, /agent, a mention with its file, /connect"""
    with Live() as l:
        t, s = l.t, l.t.screen
        with open(f"{l.work}/notes.md", "w") as f:
            f.write("the secret word is marzipan\n")
        t.send("/agent\r")
        t.wait("● Build", 20)
        t.send("plan\r")
        t.wait("Now working with the plan agent.")
        t.send("/agent build\r")
        t.wait("Now working with the build agent.")
        t.send("read @note\t")
        t.wait("> read @notes.md")
        t.send("\r")
        t.wait("The real engine streamed this.", 40)
        t.wait(lambda: s.lines()[-1].startswith(" ready"), 20, "the end")
        assert any("marzipan" in v for v in l.llm.asked), "the file didn't reach the model"
        t.send("delegate it\r")
        t.wait("◆ 1 agent", 40)
        t.send("/swarm\r")
        t.wait("└─ explore  Look around")
        t.send("\x1b[B\r")
        t.wait("> Look at everything", 20)
        assert "↳ explore" in s.lines()[0], s.text()
        t.wait("The real engine streamed this.", 40)
        t.send("\x7f")
        t.wait("> delegate it", 20)
        t.wait(lambda: "◆" not in s.lines()[0], 40, "the subagent to finish")
        t.send("/connect openrouter\r")
        t.wait("API key for openrouter")
        t.send("sk-or-not-a-key\r")
        t.wait("Saved your key for openrouter.")
        t.send("/connect list\r")
        t.wait("● connected", 20)
        assert "MilkMan AI" in s.text() and "OpenRouter" in s.text(), s.text()
        assert b"not-a-key" not in t.raw
        one_clear(t)


def closed(t):
    t.wait(lambda: "Esc close" not in t.screen.text(), 3, "it to close")


def mcp():
    """/mcp: states, errors, Enter and Space over HTTP, live events, hotkeys and filter, header badge, empty state"""
    with Attached() as (t, m):
        s = t.screen
        t.send("/connect\r")
        t.wait("● LIVE")
        assert "MCP" not in s.lines()[0]
        t.send("/mcp\r")
        t.wait("No MCP servers are set up")
        t.wait("milkman mcp add NAME")
        assert "opencode.json" in s.text()
        long = "spawn failed: " + "very " * 25 + "wrong at the end"
        m.mcp = [{"name": "docs", "status": {"status": "disabled"}}]
        m.mcp_set("broken", "failed", long)  # its event fills the open panel
        t.wait("● failed")
        m.mcp_set("files", "connected", title="File Tools")
        m.mcp_set("hub", "needs_auth", "Unauthorized")
        m.mcp_set("a/b x", "disabled")
        t.wait("● needs sign-in")
        text = s.text()
        assert "File Tools" in text and "milkman mcp auth hub" in text and text.count("○ disabled") == 2, text
        assert s.look("● connected")[0] == GREEN and s.look("● failed")[0] == RED and s.look("● needs sign-in")[0] == GOLD
        assert s.look("○ disabled")[0] == DIM
        head = s.lines()[0]
        assert "MCP ●1 ✗1 !1" in head and s.look("●1")[0] == GREEN and s.look("✗1")[0] == RED, head

        posts = lambda: [v for v in m.log if v.startswith("POST /api/experimental")]
        assert "wrong at the end" in text, "the chosen row's error shows in full below the list"
        t.send("\x1b[B")  # from broken, the first to come, to docs
        m.settle.clear()
        t.send("\r")
        t.wait("◌ connecting")
        t.send("\r \r")  # busy, so these do nothing
        t.pump(0.3)
        assert posts() == ["POST /api/experimental/mcp/docs/connect"], posts()
        m.settle.set()
        t.wait(lambda: s.text().count("● connected") == 2, 3, "docs to connect")
        assert "MCP ●2" in s.lines()[0] and "Esc close" in s.text()
        t.send(" ")
        t.wait(lambda: s.text().count("● connected") == 1, 3, "docs to disconnect")
        assert posts()[1:] == ["POST /api/experimental/mcp/docs/disconnect"], posts()

        t.send("\x1b[A")  # a failed one is tried again
        m.mcp_errors["broken"] = "still no good"
        t.send("\r")
        t.wait("still no good")
        t.wait("● failed")
        t.send("\x1b[A\r")  # a name that must be escaped
        t.wait(lambda: s.text().count("● connected") == 2, 3, "a/b x to connect")
        assert posts()[-1] == "POST /api/experimental/mcp/a%2Fb%20x/connect", posts()

        asked = lambda: m.log.count("GET /api/mcp")
        t.pump(0.3)
        before = asked()
        t.send("r")
        t.wait(lambda: asked() == before + 1, 3, "r to refresh")
        assert "> Type to filter, or / first" in s.text()
        t.send("/r")
        t.wait("> r")  # now a letter like any other
        assert asked() == before + 1
        t.send("\x7ffil")
        t.wait("1 of 5")
        m.mcp = [r for r in m.mcp if r["name"] != "files"]
        t.send("\r")
        t.wait("MCP server not found: files.")
        t.wait("Nothing matches.")
        t.send("\x1b")
        closed(t)

        t.pump(0.3)
        before = asked()
        m.raw(b'data: {"type":"mcp.status.changed","data":{"server":"docs"}}\n\n' * 200)
        t.pump(0.6)
        burst = asked() - before
        assert 1 <= burst < 20, f"{burst} requests for 200 events"
        m.mcp_set("late", "failed", "gone")
        t.wait("✗2")
        m.drop()
        m.mcp = []
        t.wait(lambda: "MCP" not in s.lines()[0] and "● LIVE" in s.text(), 5, "the badge to follow a reconnect")
        one_clear(t)
        return f"{burst} requests for 200 events"


def lsp():
    """/lsp: servers from all config files, honest about what runs, true and false, filter, empty state"""
    with Attached() as (t, m):
        s = t.screen
        t.send("/lsp\r")
        t.wait("No language servers are set up")
        t.wait("can't run language servers yet")
        doc = lambda lsp: {"type": "document", "path": "x", "info": {"lsp": lsp}}
        m.config = [doc({"rust": {"command": ["old-one"]}, "old": {"command": ["gone"]}}), {"type": "directory", "path": "y"}, {"type": "document", "path": "z", "info": {}},
                    doc({"rust": {"command": ["rust-analyzer", "--log"], "extensions": [".rs", ".ron"]}, "vue.js": {"disabled": True}})]
        m.event("config.updated")
        t.wait("rust-analyzer --log  .rs .ron")
        text = s.text()
        assert "old-one" not in text and "vue.js" in text and "○ disabled" in text and text.count("○ not running") == 2, text
        assert "● " not in "\n".join(s.lines()[2:]), "nothing may look as if it runs"
        t.send("\r")
        t.pump(0.2)
        assert "Esc close" in s.text(), "Enter has nothing to do here"
        t.send("vue")
        t.wait("1 of 3")
        t.send("\x7f\x7f\x7f")
        m.config.append(doc(True))
        t.send("r")
        t.wait("built-in servers")
        assert "rust-analyzer" not in s.text()
        m.config.append(doc(False))
        t.send("r")
        t.wait("No language servers are set up")
        t.send("\x1b")
        closed(t)
        assert not any("lsp" in v for v in m.log), "the server has no such route"
        one_clear(t)


def status():
    """/status: server, model, agent, usage, MCP, LSP, subagents, plugins and providers, live; Enter opens a row"""
    with Attached() as (t, m):
        s = t.screen
        m.mcp = [{"name": "one", "status": {"status": "connected"}}, {"name": "two", "status": {"status": "failed", "error": "x"}}]
        m.config = [{"type": "document", "info": {"lsp": {"go": {"command": ["gopls"]}}}}]
        m.plugins.append({"source": {"type": "local", "path": "/p.ts"}, "state": {"status": "failed", "error": "bad"}})
        row = lambda name: next((v for v in s.lines() if f" {name} " in v and "│" in v), "")
        t.send("/status\r")
        t.wait("1 connected, 1 failed")
        t.wait("1 configured, none running")
        t.wait("1 added, 3 built in, failed: /p.ts")
        t.wait("Mock AI")
        assert "milkman mock  pid 1" in row("Server") and "● live" in row("Server"), s.text()
        assert "/a b" in row("Folder") and "mock/vendor/model-x" in row("Model") and SID in row("Session"), s.text()
        assert "Off AI" not in s.text() and "S3cret" not in s.text() and "none" in row("Subagents"), s.text()
        m.event("session.usage.updated", cost=0.25, tokens={"input": 1500, "output": 20})
        t.wait("1.5k tokens in, 20 out, $0.2500")
        m.child("ses_kid1", "explore", "Map the parser")
        t.wait("1 working, 1 in all")
        m.mcp_set("two", "connected")
        t.wait("2 connected")
        t.send("\r")
        t.pump(0.2)
        assert "Esc close" in s.text(), "the server row opens nothing"
        t.send("mcp\r")
        t.wait("connect/disconnect")
        t.wait("● connected")
        t.send("\x1b")
        closed(t)
        t.send("/status\r")
        t.wait("Subagents")
        t.send("subag\r")
        t.wait("Map the parser")
        t.send("\x1b")
        closed(t)
        one_clear(t)


def live_setup():
    """real milkman serve: /mcp connects, fails and toggles a real MCP server, then /lsp and /status"""
    here = os.path.dirname(os.path.abspath(__file__))
    tool = {"type": "local", "command": ["python3", f"{here}/mcp_server.py"]}
    servers = {"demo": tool, "off.one two": {**tool, "disabled": True}, "broken": {"type": "local", "command": ["/no/such/program"]}}
    with Live(mcp={"servers": servers}, lsp={"rust": {"command": ["rust-analyzer"], "extensions": [".rs"]}}) as l:
        t, s = l.t, l.t.screen
        t.send("/connect\r")
        t.wait("MCP ●1 ✗1", 20)
        t.send("/mcp\r")
        t.wait("Demo Tools")
        assert "● failed" in s.text() and "/no/such/program" in s.text() and "○ disabled" in s.text(), s.text()
        t.send("demo\r")
        t.wait("○ disabled")
        t.wait(lambda: "●1" not in s.lines()[0], 5, "the badge")
        t.send(" ")
        t.wait("● connected")
        t.send("\x15two\r")
        t.wait("MCP ●2 ✗1")
        t.wait("● connected")
        t.send("\x1b")
        closed(t)
        t.send("/lsp\r")
        t.wait("rust-analyzer  .rs")
        t.wait("○ not running")
        t.send("\x1b")
        closed(t)
        t.send("/status\r")
        t.wait("2 connected, 1 failed")
        t.wait("1 configured, none running")
        t.wait("0 added, ")
        text = s.text()
        assert f"pid {l.server} " in text and "http://127.0.0.1:" in text and "fake/echo" in text and "fake" in text, text
        one_clear(t)


def raw_tui(m, home, *flags, cols=120, rows=40, **extra):
    m.created = 0  # each client is a fresh fixture; the mock's canned turns target SID
    return Tui([BIN, *flags, "--server", m.url], env(home, OPENCODE_PASSWORD="mock-pass", **extra), cols, rows, cwd=home)


def intro_scenes():
    """intro moves real art at 120x40, starts the server alongside, settles into Home and goes silent"""
    with Live(intro=True) as live:
        assert live.t.children() == [live.server]
    with tempfile.TemporaryDirectory() as home:
        m = Mock()
        log = f"{home}/frames"
        t = raw_tui(m, home, MILKMAN_FRAME_LOG=log)
        start = time.monotonic()
        try:
            t.wait(lambda: t.screen.synced >= 2)
            first = t.screen.lines()
            assert not t.screen.modes.get("25") and "MilkMan" not in t.screen.text()
            core = ''.join(row[30:90] for row in first[10:30])
            assert len(set(core) & set('0368X9SA')) >= 6 and sum(a != b for a, b in zip(core, core[1:])) > len(core) / 2
            t.pump(.37)
            second = t.screen.lines()
            changed = sum(a != b for row1, row2 in zip(first, second) for a, b in zip(row1, row2))
            assert changed > 500, changed  # glyphs move to different cells, independently of palette changes
            assert "POST /api/session" in m.log and "● live" not in t.screen.text()
            t.wait(lambda: t.screen.modes.get("25") and draft(t) == "" and "● live" in t.screen.text(), 4, "Home with the composer")
            elapsed = time.monotonic() - start
            assert 2.4 <= elapsed <= 3.1, elapsed
            frame = t.screen.lines()
            assert "#mock" not in t.screen.text() and "MilkMan" not in t.screen.text(), "Home has no masthead"
            assert "● live  ·  /a b  ·  mock/vendor/model-x" in t.screen.text() and "default agent" not in t.screen.text()

            def mask():
                return [''.join('#' if bg >> 16 > 100 and (bg >> 16) > (bg & 255) else '.'
                                for _, bg, _ in row[3:69]) for row in t.screen.styles[8:16]]

            gold = mask()
            assert gold[0] == "###....###.####.####....####.####.###....###.....##.....###...####"
            assert gold[-1] == "####..####.####.#######.####.####.####..####.####..####.####....##"
            assert all(r.count('#') >= 21 for r in gold)
            assert t.screen.styles[8][3][:2] == (0x8f7539, 0xe8bd5c), "top-left bevel has the prototype's soft ink"
            box_y = draft_rows(t)[1] - 1
            assert t.screen.cells[box_y][3] == '╭' and t.screen.cells[box_y][68] == '╮'
            frames = [tuple(map(int, ln.split())) for ln in open(log)]
            intro = [f for f in frames if f[0] - frames[0][0] < 2_600_000]
            assert 50 < len(intro) <= 87, len(intro)
            t.pump(.16)
            assert mask() == gold and t.screen.lines() != frame
            one_clear(t)
            t.pump(10.2)
            idle = len(t.raw)
            t.pump(.65)
            assert idle == len(t.raw), "Home wrote after its idle deadline"
            reduced = raw_tui(m, home, MILKMAN_REDUCED_MOTION="1")
            try:
                reduced.wait("Ask for anything")
                reduced.wait("mock/vendor/model-x")
                assert reduced.screen.lines() == frame, "the last Intro frame is the static Home composition"
            finally:
                reduced.close()
            sizes = [f[1] for f in intro]
            return f"{len(sizes)} intro frames, {min(sizes)}–{max(sizes)} bytes/frame (mean {sum(sizes) // len(sizes)}), worst present {max(f[2] for f in intro) / 1000:.1f} ms, idle 0 bytes"
        finally:
            t.close()
            m.shutdown()


def intro_input():
    """intro: skips without losing a key, UTF-8 or paste; Ctrl-C quits; flags, replay, and tiny resize"""
    with tempfile.TemporaryDirectory() as home:
        m = Mock()
        try:
            for keys, wanted in (("a", "a"), ("é界", "é界"), ("\x1b[200~paste\r\n世界\x1b[201~", "paste\n世界"), (CTRL_C, None)):
                t = raw_tui(m, home)
                try:
                    t.wait(lambda: t.screen.synced >= 1)
                    assert not t.screen.modes.get("25")
                    for b in keys.encode():
                        t.send(bytes([b]))
                        t.pump(.003)
                    if wanted is None:
                        assert t.exit(2) == 0
                        t.assert_restored()
                    else:
                        t.wait(lambda: draft(t) == wanted, .8, "the first input in Home")
                        one_clear(t)
                finally:
                    t.close()
            for flags, options in ((["--no-intro"], {}), ([], {"MILKMAN_NO_INTRO": "1"}), ([], {"MILKMAN_REDUCED_MOTION": "1"})):
                t = raw_tui(m, home, *flags, **options)
                try:
                    t.wait("Ask for anything", .8)
                    assert t.screen.modes.get("25")
                    if options.get("MILKMAN_REDUCED_MOTION"):
                        t.wait("mock/vendor/model-x")
                        t.pump(.12)
                        n = len(t.raw)
                        t.pump(.45)
                        assert n == len(t.raw)
                        t.send("/intro\r")
                        t.pump(.15)
                        assert t.screen.modes.get("25") and draft(t) == ""
                        t.send("stop me\r")
                        t.wait("going on")
                        edge = t.screen.cells[1][:]
                        t.pump(.32)
                        assert t.screen.cells[1] == edge
                        t.wait("working 1s", 2)
                        t.send(CTRL_C)
                        t.wait("Stopped.")
                finally:
                    t.close()
            t = raw_tui(m, home)
            try:
                t.wait(lambda: t.screen.synced >= 1)
                t.resize(1, 1)
                t.wait(lambda: t.screen.clears == 2)
                t.send("t")
                t.resize(120, 36)
                t.wait(lambda: draft(t) == "t")
                t.send("\x15scroll\r")
                t.wait("row 199")
                t.wait(" ready")
                t.send("draft 雪\x1b\r/intro\r")
                t.wait(lambda: not t.screen.modes.get("25") and "row 199" not in t.screen.text(), 1.0, "replayed intro")
                t.wait("row 199", 4)
                assert draft(t) == "draft 雪"
            finally:
                t.close()
            t = raw_tui(m, home, cols=59, rows=15)
            try:
                t.wait("Ask for anything", .8)
                assert t.screen.modes.get("25")
                assert t.screen.look("MILKMAN") == (GOLD, 0, BOLD)
            finally:
                t.close()
            t = raw_tui(m, home, "--no-intro", cols=64, rows=20)
            try:
                t.wait("Ask for anything", .8)
                mask = [''.join('#' if bg else '.' for _, bg, _ in row[2:45]) for row in t.screen.styles[4:9]]
                assert mask[0] == "##...##.##.##....##.##.##...##..###..##..##"
                assert mask[-1] == "##...##.##.#####.##.##.##...##.##.##.##..##"
            finally:
                t.close()
        finally:
            m.shutdown()


def slow_intro():
    """terminal backpressure drops late intro frames and jumps to Home"""
    with tempfile.TemporaryDirectory() as home:
        m = Mock()
        log = f"{home}/frames"
        t = raw_tui(m, home, MILKMAN_FRAME_LOG=log)
        start = time.monotonic()
        try:
            t.pump(.42)
            frames = []
            t.screen.on_frame = lambda _: frames.append(time.monotonic())
            for _ in range(6):
                count_before = len(frames)
                time.sleep(.15)
                deadline = time.monotonic() + .5
                while len(frames) == count_before:
                    assert time.monotonic() < deadline, "the blocked frame never arrived"
                    t.pump(0)
                if "Ask for anything" in t.screen.text():
                    break
            t.wait("Ask for anything", .65)
            took = time.monotonic() - start
            assert took < 2.1, took
            costs = [int(line.split()[2]) for line in open(log)]
            assert any(all(v > 90_000 for v in costs[i:i + 3]) for i in range(len(costs) - 2)), costs
            one_clear(t)
            return f"Home after {took:.2f}s with a {max(costs) / 1000:.0f} ms blocked present"
        finally:
            t.close()
            m.shutdown()


def scene_rail():
    """the collapsing disc lands within a dim violet emblem and leaves an even idle rule"""
    with Attached(120, 36) as (t, m):
        rail = []
        t.screen.on_frame = lambda s: rail.append(s.styles[1][:]) if s.lines()[0].startswith(" MilkMan") else None
        m.event("session.text.delta", assistantMessageID="msg_rail", ordinal=0, delta="The transcript opens.")
        t.wait("The transcript opens.")
        t.wait(" ready")
        assert len(rail) >= 3 and any(row[:14] != rail[-1][:14] for row in rail[:-1]), "the disc animated into the emblem"
        assert all(row[14:] == rail[-1][14:] for row in rail), "art escaped the emblem onto the idle rule"
        assert len(set(rail[-1][14:])) == 1
        assert max(bg & 255 for _, bg, _ in rail[-1][:14]) < 190
        assert all((fg & 255) > (bg & 255) for fg, bg, _ in rail[-1][:12])
        one_clear(t)


def workspace():
    """Home-to-Chat typing, real edit aggregation and diff, auto-open, layout commands, focus and resize"""
    with Attached(120, 36) as (t, m):
        s = t.screen
        left = lambda: "\n".join(row[:s.cols * 58 // 100] for row in s.lines()[2:])
        right = lambda: "\n".join(row[s.cols * 58 // 100:] for row in s.lines()[2:-1])
        t.send("scroll\r")
        t.pump(.11)
        t.send("during")
        t.wait(lambda: draft(t) == "during" and draft_rows(t)[1] < 33, .35, "echo while the composer moves")
        t.wait("row 199")
        t.wait(" ready")
        assert draft(t) == "during" and draft_rows(t)[1] == 33
        assert s.lines()[0].startswith(" MilkMan  ● LIVE") and len(set(s.styles[1][14:])) == 1
        t.send("\x15")
        m.event("session.execution.started")
        long = "let extended = call(argument_one, argument_two, argument_three, argument_four);"
        m.tool("one", "edit", {"path": "src/a.rs", "oldString": "old();", "newString": f"new();\n{long}"})
        t.wait(lambda: "EDITS" in right() and "+new();" in right(), 3, "auto-opening live edit")
        m.tool_result("one", "Edited src/a.rs")
        t.wait(lambda: "✓ edit  src/a.rs  +2 -1" in left(), 3, "one-line edit card")
        t.wait(lambda: "+new();" not in left() and "…" in right() and "argument_four" not in right(), 3, "one clipped diff after the split settles")
        t.send("\x0f")
        t.wait(lambda: "+new();" in left(), 3, "Ctrl-O opens edit previews in split")
        t.send("\x0f")
        t.wait(lambda: "+new();" not in left(), 3, "Ctrl-O restores one-line edits")
        m.tool("bad", "write", {"path": "failed.txt", "content": "wrong"})
        m.event("session.tool.failed", id="bad", error={"message": "not written"})
        m.tool("two", "edit", {"path": "src/a.rs", "oldString": "new();", "newString": "latest();\nextra();"})
        m.tool_result("two", "Edited again")
        m.tool("three", "write", {"path": "many.txt", "content": "".join(f"example {i}\n" for i in range(75))})
        m.tool_result("three", "Wrote the file")
        m.event("session.execution.succeeded")
        t.wait(lambda: "src/a.rs" in right() and "DIFF  /  many.txt" in right() and "+4 -2" in right(), 3, "two edits aggregated, newest selected")
        assert "failed.txt" not in right()
        m.event("session.usage.updated", cost=.25, tokens={"input": 3300, "output": 22})
        t.wait("3.3k in  22 out  $0.2500")
        assert s.text().count("$0.2500") == 1 and "$0.2500" not in s.lines()[-1]
        m.child("ses_work", "explore", "Read parser fixtures")
        m.add("user", "ses_work", text="List parser fixtures")
        m.add("assistant", "ses_work", content=[{"type": "text", "text": "Parser fixtures found."}])
        m.mcp_set("docs", "connected")
        t.wait(lambda: "Read parser fixtures" in right() and "docs" in right(), 4, "real agents and MCP rows")
        # The comet reaches both the rule and the spine, and becomes silent after both sessions settle.
        samples = []
        for _ in range(30):
            t.pump(.1)
            x = s.cols * 58 // 100
            samples.append((tuple(s.cells[1]), tuple(r[x] for r in s.cells[2:-1])))
        assert len({a for a, _ in samples}) > 5 and len({b for _, b in samples}) > 3
        m.child_done("ses_work")
        t.wait(lambda: "✓ done" in right() and "◆ 1 agent" not in s.lines()[0], 3, "child to settle")
        t.pump(.1)
        idle = len(t.raw)
        t.pump(.55)
        assert len(t.raw) == idle
        one_clear(t)

        t.send("\t\x1b[B")
        t.wait(lambda: "DIFF  /  src/a.rs" in right() and "latest();" in right(), 3, "Tab and Down choose a file")
        assert "WORKBENCH FOCUS" in s.text()
        at = s.cols * 58 // 100
        y = next(i for i, row in enumerate(s.lines()) if "+latest();" in row[at:])
        x = s.lines()[y].index("+latest();", at)
        assert {bg for _, bg, _ in s.styles[y][x:x + len("+latest();")]} == {ADD_BG}
        t.send("\r")
        t.wait(lambda: "argument_four" in right() and "EDITS" not in right(), 3, "expanded diff wraps")
        wrap_y = next(i for i, row in enumerate(s.lines()) if "argument_four" in row[at:])
        assert s.cells[wrap_y][at + 2:at + 4] == [" ", " "] and s.styles[wrap_y][at + 2][1] == ADD_BG
        t.send("\r")
        t.wait(lambda: "EDITS" in right(), 3, "close expanded diff")
        t.send("\x1b[A\r\x1b[F")
        t.wait(lambda: "example 74" in right() and "EDITS" not in right(), 3, "Enter expands and End scrolls")
        t.resize(80, 24)
        t.wait(lambda: "WORKBENCH" in s.lines()[-1] and "DIFF  /  many.txt" in s.text() and "example 74" in s.text(), 3, "narrow focused pane")
        t.resize(1, 1)
        t.pump(.12)
        assert t.p.poll() is None
        t.resize(120, 36)
        t.wait(lambda: "WORKBENCH FOCUS" in s.lines()[-1] and "DIFF  /  many.txt" in right() and "example 74" in right(), 3, "selection, scroll and focus restored")
        t.send("\x1b[5~")
        t.wait(lambda: "example 74" not in right(), 3, "PgUp scrolls the file")
        t.send("\x1b[H")
        t.wait(lambda: "example 0" in right(), 3, "Home scrolls to the top of the file")
        t.send("é")
        t.wait(lambda: draft(t) == "é", 2, "typing returns to chat and inserts the character")
        t.send("\t\r\x1b[B\x1b[B\x1b[B\x1b[B\r")
        t.wait("MCP servers")
        assert "> docs" in s.text() and "● connected" in s.text()
        t.send("\x1b")
        closed(t)
        t.send("\x1b")
        t.wait(lambda: draft(t) == "é" and "WORKBENCH FOCUS" not in s.text(), 2, "Esc returns focus")
        t.send("\x15/focus\r")
        t.wait(lambda: "EDITS" not in right(), 3, "focus closes the split")
        t.send("/split\r")
        t.wait(lambda: "EDITS" in right(), 3, "split reopens it")
        t.send("\x14")
        t.wait(lambda: "EDITS" not in right(), 3, "Ctrl-T closes it")
        t.pump(.22)
        t.resize(80, 24)
        t.wait(lambda: "Ask for anything" in s.text() and s.clears == 5, 3, "narrow chat redraw")
        t.send("\x14")
        t.wait("DIFF  /  src/a.rs")
        t.send("\x14")
        t.wait("Ask for anything")
        assert "EDITS" not in s.text() and "example 0" in left()
        t.send("\x14\x1b[A\r")
        t.wait("Parser fixtures found.")
        assert "↳ explore" in s.lines()[0]


def auto_agent():
    """a subagent opens wide split once; a user layout choice wins; /clear keeps the edit index"""
    for explicit in (False, True):
        with Attached(116, 30) as (t, m):
            if explicit:
                t.send("/focus\r")
                t.pump(.1)
            m.event("session.text.delta", assistantMessageID="msg_delegating", ordinal=0, delta="Delegating the examples.")
            m.child("ses_work", "explore", "Gather parser examples")
            t.wait("◆ 1 agent")
            t.pump(.5)
            assert ("AGENTS" in t.screen.text()) == (not explicit)
            m.child_done("ses_work")
            m.tool("one", "edit", {"path": "src/a.rs", "oldString": "old();", "newString": "new();"})
            m.tool_result("one", "Edited")
            t.wait("✓ edit  src/a.rs")
            t.send("/clear\r")
            t.wait(lambda: "@ files" in t.screen.text(), 3, "Home after clearing the transcript")
            t.send("/split\r")
            t.wait("DIFF  /  src/a.rs")
            assert "+new();" in t.screen.text()


def workspace_flood():
    """split keeps keystroke echo under a token flood and writes zero bytes once idle"""
    with Attached(120, 36) as (t, m):
        t.send("/split\r")
        t.wait("Edits appear as tools change files.")
        assert "0 in  0 out" not in t.screen.text()
        t.send("flood\r")
        t.wait("● w0", 20)
        typed, slowest = "", 0
        while not m.done.is_set() and len(typed) < 48:
            typed += "x"
            t.send("x")
            slowest = max(slowest, t.wait(lambda: draft(t) == typed, 2, "a split echo"))
            t.pump(.02)
        assert len(typed) >= 5 and slowest < .25, (len(typed), slowest)
        t.wait(f"w{m.FLOOD - 1} end", 20)
        t.wait(" ready")
        t.pump(.12)
        idle = len(t.raw)
        t.pump(.42)
        assert len(t.raw) == idle
        one_clear(t)
        return f"worst of {len(typed)} echoes: {slowest * 1000:.1f} ms"


def subagent_preview():
    """subagent card shows its task, live state and answer; Ctrl-O reveals the original output"""
    with Attached() as (t, m):
        m.event("session.execution.started")
        m.tool("delegate", "subagent", {"agent": "explore", "description": "Trace the parser", "prompt": "Find it"})
        m.child("ses_trace", "explore", "Trace the parser")
        m.tool_result("delegate", "The subagent is working in the background (sessionID: ses_trace).\nDO NOT sleep, poll, or duplicate this subagent's work.")
        t.wait("explore · running · Trace the parser")
        assert "DO NOT sleep" not in t.screen.text()
        m.event("session.text.ended", sessionID="ses_trace", assistantMessageID="child_answer", ordinal=0, text="The parser starts in cli.rs.")
        m.child_done("ses_trace")
        m.event("session.execution.succeeded")
        t.wait("explore · done · Trace the parser")
        t.wait("The parser starts in cli.rs.")
        t.send("\x0f")
        t.wait("DO NOT sleep, poll")
        t.send("\x0f")
        t.wait(lambda: "DO NOT sleep" not in t.screen.text(), 3, "collapse raw instructions")
        one_clear(t)


def model_rank():
    """model search ranks id/name prefixes ahead of substrings and matches only whole provider words"""
    with Attached() as (t, m):
        m.models = [{"id": f"m{i}", "name": f"Other {i}", "providerID": "milkman"} for i in range(495)]
        m.models += [{"id": "skim", "name": "Oatmilk Extended", "providerID": "cows"},
                     {"id": "vendor/milky-mini", "name": "Dairy Mini", "providerID": "cows"},
                     {"id": "barista", "name": "Milk Barista", "providerID": "cows"}]
        m.providers += [{"id": "milkman", "name": "MilkMan AI", "activation": "enabled"}]
        t.send("/models milk\r")
        t.wait("3 of 498")
        s = t.screen
        assert s.find("Milk Barista")[0] < s.find("Dairy Mini")[0] < s.find("Oatmilk Extended")[0]
        t.send("\x15milkman")
        t.wait("495 of 498")
        t.send("\x15AI")
        t.wait(lambda: "> AI" in s.text() and "496 of 498" in s.text(), 3, "provider display name whole word")
        assert s.find("Dairy Mini")[0] < s.find("Other 0")[0], "provider matches rank below model substrings"
        t.send("\x15cows/milk")
        t.wait("Nothing matches.")
        t.send("\x15cows/vendor/milk")
        t.wait("1 of 498")
        assert s.look("Dairy Mini")[1] == PICK
        one_clear(t)


def responsive_menu():
    """medium Home keeps its disc; slash suggestions replace the hint and follow Tab in Home and Chat"""
    with Attached(80, 24, MILKMAN_REDUCED_MOTION="1") as (t, m):
        s = t.screen
        assert any(bg & 255 > 120 for row in s.styles[4:20] for _, bg, _ in row[56:])
        assert sum(1 for _, bg, _ in s.styles[5][2:45] if bg >> 16 > 100) >= 15
        hint_y, _ = s.find("Enter send   / commands")

        def selected():
            text = draft(t)
            return text.startswith('/') and any(row.lstrip().startswith(f'> {text} ') for row in s.lines())

        t.send("/\t")
        t.wait(selected, 2, "visible Home selection")
        assert "/models" in s.lines()[hint_y] and "Enter send   / commands" not in s.text()
        assert "choose a model, or switch to one by id" in s.text()
        t.send("\t" * 11)
        t.wait(lambda: draft(t) != "/models" and selected(), 2, "Home selection follows Tab below the fold")
        assert "/models" not in s.text()
        t.send("\x15/connect\r")
        t.wait("● LIVE")
        t.resize(49, 12)
        t.wait("Ask for anything")
        t.send("/\t")
        t.wait(selected, 2, "visible Chat selection")
        assert "choose a model, or switch to one…" in s.text()
        t.send("\t" * 11)
        t.wait(lambda: draft(t) != "/models" and selected(), 2, "Chat selection follows Tab below the fold")


for test in (live, live_reply, no_clears, editing, resizing, streaming, flood, scrolling, stopping,
             permissions, failures, hostile, server_dies, no_orphans, model_picker, session_picker,
             markdown, diffs, hotkeys, forms, resync, small_windows, live_work, highlighting, tables,
             swarm, agents, mentions, connecting, credits, live_swarm, mcp, lsp, status, live_setup,
             intro_scenes, intro_input, slow_intro, scene_rail, workspace, auto_agent, workspace_flood, subagent_preview, model_rank, responsive_menu):
    if len(sys.argv) < 4 or test.__name__ in sys.argv[3:]:
        check(test)
print(f"{sum(results)} of {len(results)} terminal checks passed")
sys.exit(not all(results))
