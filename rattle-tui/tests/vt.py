"""A pseudo-terminal harness and a small, strict terminal emulator.

The emulator knows exactly the sequences the renderer may send. Anything else is
an error, so a stray escape from a model or a tool fails the test."""

import fcntl
import os
import pty
import re
import select
import signal
import struct
import subprocess
import termios
import time
import unicodedata

CSI = re.compile(rb"\x1b\[([?<>=]?)([0-9;]*)([@-~])")
PLAIN = (0xFFFFFF, 0, frozenset())
MODES = {"1049", "7", "2004", "25", "2026"}


def width(c):
    if unicodedata.category(c) in ("Mn", "Me"):
        return 0
    return 2 if unicodedata.east_asian_width(c) in "WF" else 1


class Screen:
    def __init__(self, cols, rows):
        self.resize(cols, rows)
        self.modes = {}
        self.clears = 0
        self.synced = 0
        self.kitty = 0
        self.rest = b""
        self.on_frame = None

    def resize(self, cols, rows):
        self.cols, self.rows = cols, rows
        self.blank()
        self.x = self.y = 0

    def blank(self, style=PLAIN):
        self.cells = [[" "] * self.cols for _ in range(self.rows)]
        self.styles = [[style] * self.cols for _ in range(self.rows)]
        self.style = style

    def feed(self, data):
        data = self.rest + data
        i = 0
        self.rest = b""
        while i < len(data):
            if data[i] == 27:
                m = CSI.match(data, i)
                if not m:
                    if len(data) - i < 32:
                        self.rest = data[i:]
                        return
                    raise AssertionError(f"unknown escape {data[i:i + 20]!r}")
                self.csi(m[1].decode(), m[2].decode(), m[3].decode())
                i = m.end()
                continue
            n = 1 if data[i] < 0x80 else 2 if data[i] < 0xE0 else 3 if data[i] < 0xF0 else 4
            if i + n > len(data):
                self.rest = data[i:]
                return
            c = data[i : i + n].decode()
            assert ord(c) >= 32, f"control character {c!r} reached the terminal"
            self.char(c)
            i += n

    def csi(self, private, args, final):
        if private == "?" and final in "hl":
            assert args in MODES, f"unknown mode {args}"
            self.modes[args] = final == "h"
            self.synced += args == "2026" and final == "h"
            if args == "2026" and final == "l" and self.on_frame is not None:
                self.on_frame(self)
        elif final == "u" and private in ("<", ">"):
            self.kitty += 1 if private == ">" else -1
        elif private == "" and final == "H":
            y, x = (int(v) for v in (args or "1;1").split(";"))
            assert 1 <= y <= self.rows and 1 <= x <= self.cols, f"cursor off screen at {x},{y}"
            self.x, self.y = x - 1, y - 1
        elif private == "" and final == "J" and args == "2":
            self.clears += 1
            self.blank(self.style)
        elif private == "" and final == "m":
            self.sgr([int(v or 0) for v in args.split(";")])
        else:
            raise AssertionError(f"unexpected sequence ESC[{private}{args}{final}")

    def sgr(self, v):
        fg, bg, attrs = self.style
        i = 0
        while i < len(v):
            if v[i] == 0:
                fg, bg, attrs = PLAIN
            elif v[i] in (1, 3, 7):
                attrs |= {v[i]}
            elif v[i] in (38, 48) and v[i + 1] == 2:
                color = v[i + 2] << 16 | v[i + 3] << 8 | v[i + 4]
                fg, bg = (color, bg) if v[i] == 38 else (fg, color)
                i += 4
            else:
                raise AssertionError(f"unknown style {v}")
            i += 1
        self.style = fg, bg, attrs

    def find(self, text, after=0):
        """Row and column of text, looking down from a row."""
        for y in range(after, self.rows):
            row = [c or "\0" for c in self.cells[y]]
            for x in range(self.cols):
                if row[x] == text[0] and "".join(row[x:]).replace("\0", "").startswith(text):
                    return y, x
        raise AssertionError(f"{text!r} isn't on screen:\n{self.text()}")

    def look(self, text, after=0):
        """Foreground, background and attributes of text, which must have one style."""
        y, x = self.find(text, after)
        n = sum(width(c) for c in text)
        styles = {self.styles[y][x + i] for i in range(n) if self.cells[y][x + i] not in (" ", "")}
        assert len(styles) == 1, f"{text!r} has {len(styles)} styles"
        return styles.pop()

    def char(self, c):
        w = width(c)
        if w == 0:
            x = self.x - 1
            while x > 0 and self.cells[self.y][x] == "":
                x -= 1
            self.cells[self.y][x] += c
            return
        assert self.x + w <= self.cols, "text ran past the right edge"
        row = self.cells[self.y]
        if row[self.x] == "" and self.x:
            row[self.x - 1] = " "
        end = self.x + w
        if end < self.cols and row[end] == "":
            row[end] = " "
        row[self.x] = c
        for x in range(self.x, end):
            self.styles[self.y][x] = self.style
        if w == 2:
            row[self.x + 1] = ""
        self.x = end

    def lines(self):
        return ["".join(r).rstrip() for r in self.cells]

    def text(self):
        return "\n".join(self.lines())


class Tui:
    def __init__(self, argv, env, cols=100, rows=30, cwd=None):
        self.master, self.slave = pty.openpty()
        self.set_size(cols, rows)
        self.before = termios.tcgetattr(self.slave)
        self.screen = Screen(cols, rows)
        self.raw = b""

        def own_tty():
            os.setsid()
            fcntl.ioctl(0, termios.TIOCSCTTY, 0)

        self.p = subprocess.Popen(
            argv, stdin=self.slave, stdout=self.slave, stderr=self.slave, env=env, cwd=cwd, preexec_fn=own_tty
        )

    def set_size(self, cols, rows):
        fcntl.ioctl(self.slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def resize(self, cols, rows):
        self.pump(0.1)
        self.screen.resize(cols, rows)
        self.set_size(cols, rows)

    def pump(self, seconds):
        end = time.time() + seconds
        while True:
            left = end - time.time()
            if not select.select([self.master], [], [], max(left, 0))[0]:
                return
            data = os.read(self.master, 65536)
            self.raw += data
            self.feed(data)
            if left <= 0:
                return

    def feed(self, data):
        # After the program leaves the alternate screen, plain output may follow.
        if self.screen.modes.get("1049") is not False:
            head, mark, _ = data.partition(b"\x1b[?1049l")
            self.screen.feed(head + mark)

    def send(self, keys):
        os.write(self.master, keys if isinstance(keys, bytes) else keys.encode())

    def wait(self, check, seconds=10, what=""):
        """Wait until check, a string on screen or a function, holds."""
        ok = (lambda: check in self.screen.text()) if isinstance(check, str) else check
        start = time.time()
        while self.screen.modes.get("2026") or not ok():
            if time.time() - start > seconds:
                raise AssertionError(f"timed out waiting for {what or check!r}. Screen:\n{self.screen.text()}")
            self.pump(0.005)
        return time.time() - start

    def cursor(self):
        return self.screen.x, self.screen.y

    def children(self):
        with open(f"/proc/{self.p.pid}/task/{self.p.pid}/children") as f:
            return [int(v) for v in f.read().split()]

    def exit(self, seconds=10):
        end = time.time() + seconds
        while self.p.poll() is None:
            assert time.time() < end, "the program did not exit"
            self.pump(0.02)
        self.pump(0.1)
        return self.p.returncode

    def assert_restored(self):
        m = self.screen.modes
        assert m.get("1049") is False, "still on the alternate screen"
        assert m.get("25") is True and m.get("7") is True and m.get("2004") is False, m
        assert self.screen.kitty == 0, "keyboard protocol left on"
        assert termios.tcgetattr(self.slave) == self.before, "termios was not restored"

    def close(self):
        if self.p.poll() is None:
            self.p.send_signal(signal.SIGKILL)
            self.p.wait()
        os.close(self.master)
        os.close(self.slave)
