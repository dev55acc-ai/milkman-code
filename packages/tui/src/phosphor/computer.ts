/** Live phosphor ASCII of a CRT computer. Characters shimmer and scramble in place. */

export const PHOSPHOR_WIDTH = 46
export const PHOSPHOR_HEIGHT = 28

const GLYPHS = "0123456789ABCDEFXSK"

type Cell = { glyph: string; glow: 0 | 1 | 2 | 3 }

const MASK = buildMask()

export function phosphorFrame(tick: number, animate = true): Cell[][] {
  return MASK.map((row, y) =>
    row.map((density, x) => {
      if (density === 0) return { glyph: " ", glow: 0 }
      const seed = hash(x, y, animate ? tick : 0)
      const scramble = animate && seed % 11 === tick % 11
      const glyph = scramble ? GLYPHS[(seed + tick) % GLYPHS.length]! : GLYPHS[seed % GLYPHS.length]!
      const glow = glowFor(density, seed, tick, animate)
      return { glyph, glow }
    }),
  )
}

export function phosphorLines(tick: number, animate = true) {
  return phosphorFrame(tick, animate).map((row) => row.map((cell) => cell.glyph).join(""))
}

function glowFor(density: number, seed: number, tick: number, animate: boolean): 0 | 1 | 2 | 3 {
  if (!animate) return density >= 3 ? 3 : density >= 2 ? 2 : 1
  const shimmer = (seed + tick) % 7
  if (density >= 3) return shimmer === 0 ? 2 : 3
  if (density === 2) return shimmer <= 1 ? 3 : 2
  return shimmer === 0 ? 2 : 1
}

function hash(x: number, y: number, tick: number) {
  return Math.abs((x * 374761393 + y * 668265263 + tick * 1274126177) | 0)
}

function buildMask() {
  const rows = Array.from({ length: PHOSPHOR_HEIGHT }, () => Array<number>(PHOSPHOR_WIDTH).fill(0))
  // CRT outline, with a dimmer glass and a brighter scan.
  strokeRect(rows, 7, 1, 32, 15, 3)
  fillRect(rows, 9, 3, 28, 11, 1)
  for (let y = 4; y <= 12; y += 2) fillRect(rows, 11, y, 24, 1, 2)
  plot(rows, 16, 6, 3)
  plot(rows, 29, 6, 3)
  fillRect(rows, 18, 10, 10, 1, 3)
  // Neck and foot
  fillRect(rows, 21, 16, 4, 2, 2)
  strokeRect(rows, 15, 18, 16, 2, 3)
  // Keyboard deck and keys
  strokeRect(rows, 4, 21, 38, 6, 3)
  fillRect(rows, 6, 22, 34, 4, 1)
  for (let y = 23; y <= 25; y++) {
    for (let x = 8; x <= 36; x += 3) plot(rows, x, y, 3)
  }
  return rows
}

function strokeRect(rows: number[][], x: number, y: number, width: number, height: number, density: number) {
  fillRect(rows, x, y, width, 1, density)
  fillRect(rows, x, y + height - 1, width, 1, density)
  fillRect(rows, x, y, 1, height, density)
  fillRect(rows, x + width - 1, y, 1, height, density)
}

function fillRect(rows: number[][], x: number, y: number, width: number, height: number, density: number) {
  for (let row = y; row < y + height; row++) {
    for (let col = x; col < x + width; col++) plot(rows, col, row, density)
  }
}

function plot(rows: number[][], x: number, y: number, density: number) {
  if (y < 0 || y >= rows.length) return
  const row = rows[y]
  if (!row || x < 0 || x >= row.length) return
  row[x] = Math.max(row[x] ?? 0, density)
}
