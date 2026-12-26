#!/usr/bin/env python3
"""Record the real TUI against the local mock: tools/capture.py DIRECTORY [--bin BINARY]."""
import argparse
from functools import lru_cache
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import time

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
from mock_server import Mock
from vt import Tui


CW, CH = 11, 22
FONT_DIR = Path('/usr/share/fonts/truetype/dejavu')
FONTS = {style: ImageFont.truetype(str(FONT_DIR / f'DejaVuSansMono{face}.ttf'), 18)
         for style, face in (('plain', ''), ('bold', '-Bold'), ('italic', '-Oblique'))
         if (FONT_DIR / f'DejaVuSansMono{face}.ttf').exists()}


def rgb(n):
    return (n >> 16, n >> 8 & 255, n & 255)


@lru_cache(maxsize=8192)
def ink(glyph, attrs, w):
    im = Image.new('L', (w * CW + 4, CH + 4))
    d = ImageDraw.Draw(im)
    font = FONTS.get('bold' if 1 in attrs else 'italic' if 3 in attrs else 'plain', FONTS['plain'])
    mid_x, mid_y = CW // 2 + 2, CH // 2 + 2
    if glyph == '─':
        d.line((2, mid_y, w * CW + 1, mid_y), 255)
    elif glyph == '│':
        d.line((mid_x, 2, mid_x, CH + 1), 255)
    elif glyph in '╭╮╰╯┬' and glyph:
        if glyph in '╭╰┬':
            d.line((mid_x, mid_y, CW + 1, mid_y), 255)
        if glyph in '╮╯┬':
            d.line((2, mid_y, mid_x, mid_y), 255)
        d.line((mid_x, mid_y, mid_x, CH + 1 if glyph in '╭╮┬' else 2), 255)
    else:
        d.text((w * CW / 2 + 2, CH - 3 + 2), glyph, font=font, fill=255, anchor='ms')
    return im


def snap(s):
    cursor = (s.x, s.y) if s.modes.get('25') else None
    rows = tuple(tuple(zip(g, st)) for g, st in zip(s.cells, s.styles))
    return s.cols, s.rows, rows, cursor


def paint(frame):
    cols, rows, cells, cursor = frame
    im = Image.new('RGB', (cols * CW, rows * CH))
    d = ImageDraw.Draw(im)
    for y, row in enumerate(cells):
        for x, (_, (fg, bg, attrs)) in enumerate(row):
            fill = fg if 7 in attrs else bg
            if fill:
                d.rectangle((x * CW, y * CH, (x + 1) * CW - 1, (y + 1) * CH - 1), fill=rgb(fill))
    for y, row in enumerate(cells):
        for x, (glyph, (fg, bg, attrs)) in enumerate(row):
            if not glyph.strip():
                continue
            wide = x + 1 < cols and row[x + 1][0] == ''
            mask = ink(glyph, attrs, 2 if wide else 1)
            box = (x * CW - 2, y * CH - 2, x * CW - 2 + mask.width, y * CH - 2 + mask.height)
            im.paste(rgb(bg if 7 in attrs else fg), box, mask)
    if cursor:
        x, y = cursor
        ImageDraw.Draw(im).rectangle((x * CW, y * CH + 3, x * CW + 1, y * CH + CH - 3), fill='#f1d78c')
    return im


def video(path, frames, duration):
    size = (max(f[0] for _, f in frames) * CW, max(f[1] for _, f in frames) * CH)
    args = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-f', 'rawvideo', '-pixel_format', 'rgb24',
            '-video_size', f'{size[0]}x{size[1]}', '-framerate', '30', '-i', '-', '-an',
            '-c:v', 'libx264', '-crf', '17', '-pix_fmt', 'yuv420p', str(path)]
    with subprocess.Popen(args, stdin=subprocess.PIPE) as proc:
        i, previous, pixels = 0, -1, b''
        for n in range(round(duration * 30)):
            while i + 1 < len(frames) and frames[i + 1][0] <= n / 30:
                i += 1
            if i != previous:
                im = paint(frames[i][1])
                canvas = Image.new('RGB', size)
                canvas.paste(im, ((size[0] - im.width) // 2, (size[1] - im.height) // 2))
                pixels = canvas.tobytes()
                previous = i
            proc.stdin.write(pixels)
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError('ffmpeg failed')


def record(binary, out):
    m = Mock()
    frames, shots = [], {}
    with tempfile.TemporaryDirectory(prefix='rattle-capture-') as home:
        env = {'HOME': home, 'PATH': os.environ.get('PATH', ''), 'TERM': 'xterm-256color',
               'LANG': 'C.UTF-8', 'OPENCODE_PASSWORD': 'mock-pass'}
        m.directory = f'{home}/src/milkman'
        m.coding_edits.clear()
        m.coding_finish.clear()
        t = Tui([str(binary), '--server', m.url], env, 120, 36, cwd=home)
        start = time.monotonic()
        t.screen.on_frame = lambda s: frames.append((time.monotonic() - start, snap(s)))

        def still(name):
            shots[name] = frames[-1][1]

        try:
            for name, at in [('01-opening-core', .11), ('02-wordmark-flight', 1.20), ('03-wordmark-locked', 1.72),
                             ('04-arriving-home', 2.27), ('05-home-ready', 2.72)]:
                t.pump(max(0, start + at - time.monotonic()))
                still(name)
            t.wait('Ask for anything')
            t.pump(.65)
            for i, c in enumerate('Polish the argument parser'):
                t.send(c)
                t.pump(.045 if i % 4 else .075)
            t.pump(.38)
            t.send('\r')
            t.pump(.22)
            still('06-entering-chat')
            t.pump(.10)
            still('06b-arriving-rule')
            t.wait('Parser boundary')
            t.pump(.7)
            m.mcp_set('docs', 'connected', title='Project documentation')
            m.mcp_set('repository', 'connected', title='Repository tools')
            t.wait('MCP ●2')
            m.coding_edits.set()  # the arriving edit opens the workbench
            t.wait('DIFF  /  src/args.rs')
            t.wait(lambda: t.screen.cells[1][69] == '┬')
            t.wait(lambda: any(c in '0368X9SA' for c in t.screen.cells[1][18:67]) and 'working' in t.screen.lines()[-1])
            still('13-comet-busy')
            t.pump(.48)
            m.coding_finish.set()
            t.wait('All four argument tests pass.')
            t.wait(' ready')
            t.pump(.65)
            still('08-split')
            t.send('\t')
            t.wait('WORKBENCH FOCUS')
            t.pump(.26)
            still('09-workbench-focus')
            t.resize(160, 45)
            t.wait(lambda: t.screen.clears == 2)
            t.pump(.24)
            still('10-split-wide')
            t.resize(120, 36)
            t.wait(lambda: t.screen.clears == 3)
            t.send('\x14')
            t.pump(.3)
            t.wait('All four argument tests pass.')
            if '▌> Polish the argument parser' not in t.screen.text():
                t.send('\x1b[5~')
                t.wait('▌> Polish the argument parser')
            still('07-chat')
            t.pump(.52)
            t.send('\x1b')
            t.resize(80, 24)
            t.wait(lambda: t.screen.clears == 4)
            t.send('\x14')
            t.wait('DIFF  /  src/args.rs')
            t.pump(.25)
            still('11-workbench-narrow')
            t.send('\x1b')
            t.wait('All four argument tests pass.')
            t.pump(.34)
            still('12-chat-narrow')
            t.resize(160, 45)
            t.wait(lambda: t.screen.clears == 5)
            t.send('/clear\r')
            t.wait('● live  ·  ~/src/milkman')
            t.pump(.48)
            still('14-home-wide')
            duration = time.monotonic() - start
        finally:
            m.coding_edits.set()
            m.coding_finish.set()
            t.close()
            m.shutdown()
    for name, frame in shots.items():
        paint(frame).save(out / f'{name}.png')
    video(out / 'scenes.mp4', frames, duration)
    print(f'{len(shots)} PNGs and {duration:.1f}s video ({len(frames)} real frames) in {out}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--bin', type=Path, default=ROOT / 'milkman-rattle')
    a = parser.parse_args()
    a.directory.mkdir(parents=True, exist_ok=True)
    record(a.bin.resolve(), a.directory)
