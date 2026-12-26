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


CW, CH = 10, 20
FONT_DIR = Path('/usr/share/fonts/truetype/dejavu')
FONTS = {style: ImageFont.truetype(str(FONT_DIR / f'DejaVuSansMono{face}.ttf'), 16)
         for style, face in (('plain', ''), ('bold', '-Bold'), ('italic', '-Oblique'))
         if (FONT_DIR / f'DejaVuSansMono{face}.ttf').exists()}


def rgb(n):
    return (n >> 16, n >> 8 & 255, n & 255)


@lru_cache(maxsize=8192)
def tile(glyph, style, w):
    fg, bg, attrs = style
    if 7 in attrs:
        fg, bg = bg, fg
    im = Image.new('RGB', (w * CW, CH), rgb(bg))
    d = ImageDraw.Draw(im)
    font = FONTS.get('bold' if 1 in attrs else 'italic' if 3 in attrs else 'plain', FONTS['plain'])
    if glyph == '─':
        d.line((0, CH // 2, w * CW, CH // 2), rgb(fg))
    elif glyph == '│':
        d.line((CW // 2, 0, CW // 2, CH), rgb(fg))
    elif glyph in '╭╮╰╯┬' and glyph:
        x, y = CW // 2, CH // 2
        if glyph in '╭╰┬':
            d.line((x, y, CW, y), rgb(fg))
        if glyph in '╮╯┬':
            d.line((0, y, x, y), rgb(fg))
        d.line((x, y, x, CH if glyph in '╭╮┬' else 0), rgb(fg))
    elif glyph.strip():
        d.text((w * CW / 2, CH - 5), glyph, font=font, fill=rgb(fg), anchor='ms')
    return im


def snap(s):
    cursor = (s.x, s.y) if s.modes.get('25') else None
    rows = tuple(tuple(zip(g, st)) for g, st in zip(s.cells, s.styles))
    return s.cols, s.rows, rows, cursor


def paint(frame):
    cols, rows, cells, cursor = frame
    im = Image.new('RGB', (cols * CW, rows * CH))
    for y, row in enumerate(cells):
        for x, (glyph, style) in enumerate(row):
            if not glyph or glyph == ' ' and style[1] == 0 and 7 not in style[2]:
                continue
            wide = x + 1 < cols and row[x + 1][0] == ''
            im.paste(tile(glyph, style, 2 if wide else 1), (x * CW, y * CH))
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
        t = Tui([str(binary), '--server', m.url], env, 120, 36, cwd=home)
        start = time.monotonic()
        t.screen.on_frame = lambda s: frames.append((time.monotonic() - start, snap(s)))

        def still(name):
            shots[name] = frames[-1][1]

        try:
            for name, at in [('01-opening-core', .18), ('02-wordmark-flight', 1.20), ('03-wordmark-locked', 1.72),
                             ('04-arriving-home', 2.27), ('05-home-ready', 2.72)]:
                t.pump(max(0, start + at - time.monotonic()))
                still(name)
            t.wait('Ask for anything')
            t.pump(.32)
            t.send('/focus\r')  # keep the first turn fullscreen
            t.send('Polish the argument parser\r')
            t.pump(.28)
            still('06-entering-chat')
            t.wait('All four argument tests pass.')
            t.wait(' ready')
            t.pump(.35)
            still('07-chat')
            m.mcp_set('docs', 'connected', title='Project documentation')
            m.mcp_set('repository', 'connected', title='Repository tools')
            t.wait('MCP ●2')
            t.send('/split\r')
            t.wait('DIFF  /  src/args.rs')
            t.pump(.36)
            still('08-split')
            t.send('\t')
            t.wait('WORKBENCH FOCUS')
            t.pump(.26)
            still('09-workbench-focus')
            t.resize(160, 45)
            t.wait(lambda: t.screen.clears == 2)
            t.pump(.24)
            still('10-split-wide')
            t.resize(80, 24)
            t.wait(lambda: t.screen.clears == 3)
            t.pump(.25)
            still('11-workbench-narrow')
            t.send('\x1b')
            t.wait('All four argument tests pass.')
            t.pump(.34)
            still('12-chat-narrow')
            duration = time.monotonic() - start
        finally:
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
