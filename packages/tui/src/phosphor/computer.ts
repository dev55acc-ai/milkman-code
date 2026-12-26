/** Minimal violet phosphor orbit for the MilkMan canvas. */

export const PHOSPHOR_WIDTH = 21
export const PHOSPHOR_HEIGHT = 7
export const PHOSPHOR_FPS = 9

/** Clockwise cells of a 7-line ellipse. Particles step along this path. */
const PATH = [
  [10, 0],
  [13, 0],
  [16, 1],
  [18, 2],
  [19, 3],
  [18, 4],
  [16, 5],
  [13, 6],
  [10, 6],
  [7, 6],
  [4, 5],
  [2, 4],
  [1, 3],
  [2, 2],
  [4, 1],
  [7, 0],
] as const

const RING = [".", ":", ".", "*", ".", ":", ".", "+", ".", ":", ".", "*", ".", ":", ".", "+"] as const

const BODIES = [
  { glyph: "o", step: 0, glow: 3 as const },
  { glyph: "*", step: 5, glow: 2 as const },
  { glyph: "+", step: 10, glow: 2 as const },
] as const

export type PhosphorCell = { glyph: string; glow: 0 | 1 | 2 | 3 }

export function phosphorFrame(tick: number, animate = true): PhosphorCell[][] {
  const grid = Array.from({ length: PHOSPHOR_HEIGHT }, () =>
    Array.from({ length: PHOSPHOR_WIDTH }, (): PhosphorCell => ({ glyph: " ", glow: 0 })),
  )
  const spin = animate ? tick : 0
  for (const [index, glyph] of RING.entries()) {
    const cell = PATH[(index + spin) % PATH.length]!
    plot(grid, cell[0], cell[1], glyph, 1)
  }
  for (const body of BODIES) {
    const cell = PATH[(body.step + spin) % PATH.length]!
    plot(grid, cell[0], cell[1], body.glyph, body.glow)
  }
  grid[3]![10] = { glyph: "*", glow: 3 }
  return grid
}

export function phosphorLines(tick: number, animate = true) {
  return phosphorFrame(tick, animate).map((row) => row.map((cell) => cell.glyph).join(""))
}

function plot(grid: PhosphorCell[][], x: number, y: number, glyph: string, glow: 0 | 1 | 2 | 3) {
  if (grid[y]![x]!.glow > glow) return
  grid[y]![x] = { glyph, glow }
}
