/** Dense live phosphor CRT. Bezel, glass, stand, and keyboard stay readable; edges fade into black. */

export const PHOSPHOR_WIDTH = 58
export const PHOSPHOR_HEIGHT = 32

const BODY = "0123456789ABCDEFXSK"
const FADE = " .:·"

export type PhosphorCell = { glyph: string; glow: 0 | 1 | 2 | 3 }

const MASK = buildMask()

export function phosphorFrame(tick: number, animate = true): PhosphorCell[][] {
  return MASK.map((row, y) =>
    row.map((density, x) => {
      if (density === 0) return { glyph: " ", glow: 0 }
      const seed = hash(x, y, 0)
      const drift = animate && density >= 3 && (seed + tick) % 29 === 0
      const palette = density <= 1 ? FADE : BODY
      const glyph = palette[(seed + (drift ? tick : 0)) % palette.length]!
      return { glyph, glow: glowFor(density, seed, tick, animate) }
    }),
  )
}

export function phosphorLines(tick: number, animate = true) {
  return phosphorFrame(tick, animate).map((row) => row.map((cell) => cell.glyph).join(""))
}

function glowFor(density: number, seed: number, tick: number, animate: boolean): 0 | 1 | 2 | 3 {
  const base = density >= 5 ? 3 : density >= 3 ? 2 : 1
  if (!animate) return base
  const shimmer = (seed + Math.floor(tick / 2)) % 13
  if (base === 3) return shimmer === 0 ? 2 : 3
  if (base === 2) return shimmer === 0 ? 3 : 2
  return shimmer === 0 ? 2 : 1
}

function hash(x: number, y: number, tick: number) {
  return Math.abs((x * 374761393 + y * 668265263 + tick * 1274126177) | 0)
}

function buildMask() {
  const rows = Array.from({ length: PHOSPHOR_HEIGHT }, () => Array<number>(PHOSPHOR_WIDTH).fill(0))
  // CRT shell and a darker glass so the monitor reads as a computer, not a hex block.
  fillRect(rows, 12, 1, 34, 16, 2)
  fillRect(rows, 13, 2, 32, 14, 5)
  fillRect(rows, 15, 4, 28, 10, 3)
  for (let y = 5; y <= 12; y += 2) fillRect(rows, 16, y, 26, 1, 4)
  plot(rows, 22, 7, 5)
  plot(rows, 23, 7, 5)
  plot(rows, 34, 7, 5)
  plot(rows, 35, 7, 5)
  fillRect(rows, 25, 11, 8, 1, 5)
  fadeBox(rows, 12, 1, 34, 16)
  // Neck and foot.
  fillRect(rows, 26, 17, 6, 2, 4)
  fillRect(rows, 20, 19, 18, 2, 3)
  fadeBox(rows, 20, 19, 18, 2)
  // Keyboard deck with key gaps.
  fillRect(rows, 4, 22, 50, 8, 2)
  fillRect(rows, 5, 23, 48, 6, 4)
  for (let y = 24; y <= 27; y++) {
    for (let x = 7; x <= 50; x += 3) {
      plot(rows, x, y, 5)
      plot(rows, x + 1, y, 5)
    }
  }
  fadeBox(rows, 4, 22, 50, 8)
  return rows
}

function fadeBox(rows: number[][], x: number, y: number, width: number, height: number) {
  for (let row = y; row < y + height; row++) {
    for (let col = x; col < x + width; col++) {
      const current = rows[row]?.[col] ?? 0
      if (current === 0) continue
      const edge = row === y || row === y + height - 1 || col === x || col === x + width - 1
      const near = row === y + 1 || row === y + height - 2 || col === x + 1 || col === x + width - 2
      if (edge) rows[row]![col] = 1
      else if (near) rows[row]![col] = Math.min(current, 2)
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
