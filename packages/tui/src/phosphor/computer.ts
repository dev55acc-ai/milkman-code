/** Live phosphor ASCII of the MilkMan CRT. Glyphs shimmer; the silhouette stays a computer. */

export const PHOSPHOR_WIDTH = 52
export const PHOSPHOR_HEIGHT = 30

const GLYPHS = "0123456789ABCDEFXSK"

export type PhosphorCell = { glyph: string; glow: 0 | 1 | 2 | 3 }

const MASK = buildMask()

export function phosphorFrame(tick: number, animate = true): PhosphorCell[][] {
  return MASK.map((row, y) =>
    row.map((density, x) => {
      if (density === 0) return { glyph: " ", glow: 0 }
      const seed = hash(x, y, 0)
      const drift = animate && (seed + tick) % 17 === 0
      const glyph = GLYPHS[(seed + (drift ? tick : 0)) % GLYPHS.length]!
      return { glyph, glow: glowFor(density, seed, tick, animate) }
    }),
  )
}

export function phosphorLines(tick: number, animate = true) {
  return phosphorFrame(tick, animate).map((row) => row.map((cell) => cell.glyph).join(""))
}

function glowFor(density: number, seed: number, tick: number, animate: boolean): 0 | 1 | 2 | 3 {
  const base = density >= 4 ? 3 : density >= 3 ? 2 : 1
  if (!animate) return base
  const shimmer = (seed + Math.floor(tick / 2)) % 9
  if (base === 3) return shimmer === 0 ? 2 : 3
  if (base === 2) return shimmer === 0 ? 3 : 2
  return shimmer === 0 ? 2 : 1
}

function hash(x: number, y: number, tick: number) {
  return Math.abs((x * 374761393 + y * 668265263 + tick * 1274126177) | 0)
}

function buildMask() {
  const rows = Array.from({ length: PHOSPHOR_HEIGHT }, () => Array<number>(PHOSPHOR_WIDTH).fill(0))
  // Filled CRT, brighter glass, fading bezel.
  fillRound(rows, 8, 1, 36, 16, 2)
  fillRound(rows, 10, 2, 32, 14, 3)
  fillRect(rows, 13, 4, 26, 10, 4)
  for (let y = 5; y <= 12; y += 2) fillRect(rows, 14, y, 24, 1, 3)
  plot(rows, 18, 7, 4)
  plot(rows, 33, 7, 4)
  fillRect(rows, 21, 11, 10, 1, 4)
  fadeEdges(rows, 8, 1, 36, 16)
  // Neck and foot
  fillRect(rows, 23, 17, 6, 2, 2)
  fillRound(rows, 16, 19, 20, 2, 2)
  // Keyboard deck
  fillRound(rows, 4, 22, 44, 7, 2)
  fillRect(rows, 6, 23, 40, 5, 3)
  for (let y = 24; y <= 26; y++) {
    for (let x = 8; x <= 42; x += 3) plot(rows, x, y, 4)
  }
  fadeEdges(rows, 4, 22, 44, 7)
  return rows
}

function fillRound(rows: number[][], x: number, y: number, width: number, height: number, density: number) {
  fillRect(rows, x + 1, y, width - 2, height, density)
  fillRect(rows, x, y + 1, width, height - 2, density)
}

function fadeEdges(rows: number[][], x: number, y: number, width: number, height: number) {
  for (let row = y; row < y + height; row++) {
    for (let col = x; col < x + width; col++) {
      const edge =
        row === y || row === y + height - 1 || col === x || col === x + width - 1
          ? 1
          : row === y + 1 || row === y + height - 2 || col === x + 1 || col === x + width - 2
            ? 2
            : 0
      if (edge && (rows[row]?.[col] ?? 0) > 0) rows[row]![col] = Math.min(rows[row]![col]!, edge)
    }
  }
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
