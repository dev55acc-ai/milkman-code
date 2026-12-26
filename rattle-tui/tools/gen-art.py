#!/usr/bin/env python3
"""Bake homepage cells and two Cinzel wordmarks into runtime/rt_art.h."""
import argparse
import base64
import io
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


GLYPHS = '03689XSA'
AUDIT = Path('/workspace/milkman-motion/vision/home/src/15-Spiral-Galaxy.json')
FISHER = Path('/cursor/stores/user/canvases/01943577-b31f-4ca2-9b90-d0ab00aaaa89/assets/gold-fisherman.png')
FONT = Path('/usr/share/fonts/truetype/sand-box/google/Cinzel/Cinzel-VariableFont_wght.ttf')
MONO = '/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf'


def average(pixels):
    return tuple(round(sum(c) / len(c)) for c in zip(*pixels))


def rgb(color):
    return '0x' + ''.join(f'{v:02x}' for v in color)


def palette(pixels, steps):
    # Blue-channel levels give the dark arms more steps. Each color is a mean
    # of actual source cells in that bin.
    edges = [22 + round(234 * (i / (steps - 1)) ** 1.35) for i in range(steps)]
    bins = [[] for _ in edges]
    for p in pixels:
        bins[level(p[2], edges)].append(p)
    colors = [(0, 0, 0)]
    for i, b in enumerate(bins[1:], 1):
        colors.append(average(b) if b else colors[i - 1])
    return colors, edges


def level(b, edges):
    return sum(b >= edge for edge in edges[:-1])


def norm(im):
    box = im.point(lambda v: 255 if v >= 45 else 0).getbbox()
    return tuple(im.crop(box).resize((12, 16), Image.Resampling.BOX).getdata()) if box else ()


def galaxy(path):
    data = json.loads(path.read_text())
    w, h = data['cols'], data['rows']
    bg, fg = (base64.b64decode(data[k]) for k in ('bg', 'fg'))
    atlas = Image.open(io.BytesIO(base64.b64decode(data['atlas'].split(',')[1]))).convert('L')
    aw, ah = atlas.width // w, atlas.height // h
    templates = []
    for c in GLYPHS:
        im = Image.new('L', (64, 64))
        ImageDraw.Draw(im).text((4, 0), c, font=ImageFont.truetype(MONO, 48), fill=255, stroke_width=1)
        templates.append(norm(im))
    pixels = [tuple(bg[i:i + 3]) for i in range(0, len(bg), 4)]
    colors, edges = palette(pixels, 29)
    cells = []
    for i, p in enumerate(pixels):
        x, y = i % w, i // w
        ink = (x * 37 ^ y * 73 ^ (x * y * 11)) % len(GLYPHS)
        if fg[4 * i + 3]:
            image = norm(atlas.crop((x * aw, y * ah, (x + 1) * aw, (y + 1) * ah)))
            if image:
                ink = min(range(len(GLYPHS)), key=lambda k: sum((a - b) ** 2 for a, b in zip(image, templates[k])))
        cells.append(level(p[2], edges) << 3 | ink if p[2] >= edges[0] else 0)
    return w, h, colors, cells


def gold(path):
    im = Image.open(path).convert('RGB')
    pixels = sorted((p for p in im.resize((400, 600)).getdata() if p[0] > 62 and p[2] < p[0] * .83), key=lambda p: sum(p))
    quantiles = [.05, .20, .38, .54, .67, .76, .84, .90, .95, .98, .992, .998]
    return [(0, 0, 0)] + [average(pixels[max(0, i - 32):i + 32]) for i in (int(q * len(pixels)) for q in quantiles)]


def wordmark(path, height, widths):
    font = ImageFont.truetype(str(path), 144)
    if 'Variable' in path.name:
        font.set_variation_by_axes([900])
    letters = []
    for char, width in zip('MILKMAN', widths):
        l, t, r, b = font.getbbox(char)
        im = Image.new('L', (r - l, b - t))
        ImageDraw.Draw(im).text((-l, -t), char, font=font, fill=255)
        mask = im.crop(im.getbbox()).resize((width, height), Image.Resampling.BOX)
        letters.append([[mask.getpixel((x, y)) for x in range(width)] + [0] for y in range(height)])
    shape = [sum((letter[y] for letter in letters), [])[:-1] for y in range(height)]
    w = len(shape[0])
    cells = []
    for y, row in enumerate(shape):
        for x, cov in enumerate(row):
            if cov < (71 if height > 5 else 63):
                cells.append(0)
                continue
            top = y == 0 or shape[y - 1][x] < 71
            left = x == 0 or row[x - 1] < 71
            bottom = y + 1 == height or shape[y + 1][x] < 71
            right = x + 1 == w or row[x + 1] < 71
            shade = 7 + (height - 1 - y) * 2 // height
            shade += 3 if top else 1 if left else 0
            shade -= 2 if bottom and not top else 1 if right and not top else 0
            shade -= 2 if cov < 130 else 0
            cells.append(shade << 3 | ((x * 73 ^ y * 17 ^ x * y * 7) % 8))
    return w, height, cells


def table(name, ctype, width, cells):
    return (f'static const {ctype} {name}[] = {{\n' + ''.join(
        '    ' + ', '.join(map(str, cells[i:i + width])) + ',\n' for i in range(0, len(cells), width)
    ) + '};\n\n')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--galaxy', type=Path, default=AUDIT)
    p.add_argument('--gold', type=Path, default=FISHER)
    p.add_argument('--font', type=Path, default=FONT)
    p.add_argument('--out', type=Path, default=Path(__file__).resolve().parents[1] / 'runtime/rt_art.h')
    a = p.parse_args()
    w, h, violet, cells = galaxy(a.galaxy)
    out = '/* Generated by tools/gen-art.py. A cell packs palette index : glyph index (5 : 3). */\n'
    out += f'#define GALAXY_W {w}\n#define GALAXY_H {h}\nstatic const char ART_GLYPHS[] = "{GLYPHS}";\n\n'
    out += table('VIOLET_RAMP', 'uint32_t', 8, list(map(rgb, violet)))
    out += table('GOLD_RAMP', 'uint32_t', 8, list(map(rgb, gold(a.gold))))
    out += table('GALAXY', 'uint8_t', w, cells)
    for name, height, widths in [('LARGE', 8, [10, 4, 7, 8, 10, 9, 10]), ('SMALL', 5, [6, 2, 4, 6, 6, 5, 5])]:
        w, h, cells = wordmark(a.font, height, widths)
        out += f'#define {name}_W {w}\n#define {name}_H {h}\n' + table(name, 'uint8_t', w, cells)
    a.out.write_text(out.rstrip() + '\n')


if __name__ == '__main__':
    main()
