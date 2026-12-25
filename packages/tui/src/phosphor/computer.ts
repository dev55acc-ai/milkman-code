/** Violet phosphor computer drawn for the approved v2 still. */

export const PHOSPHOR_WIDTH = 38
export const PHOSPHOR_HEIGHT = 22

const BODY = "0123456789abcdef"

/**
 * Hex silhouette of the approved CRT: monitor, face, stand, and keyboard.
 * Spaces stay black. Digits are the phosphor body.
 */
const ART = [
  "                                      ",
  "      88888888888888888888888888      ",
  "     8a888888888888888888888888a8     ",
  "     8a8                      8a8     ",
  "     8a8    ee          ee    8a8     ",
  "     8a8    ee          ee    8a8     ",
  "     8a8                      8a8     ",
  "     8a8      eeeeeeeeee      8a8     ",
  "     8a8                      8a8     ",
  "     8a888888888888888888888888a8     ",
  "      88888888888888888888888888      ",
  "               88888888               ",
  "               88888888               ",
  "          888888888888888888          ",
  "     8888888888888888888888888888     ",
  "     8 8 8 8 8 8 8 8 8 8 8 8 8 8      ",
  "     8888888888888888888888888888     ",
  "                                      ",
  "                                      ",
  "                                      ",
  "                                      ",
  "                                      ",
]

export type PhosphorCell = { glyph: string; glow: 0 | 1 | 2 | 3; screen: boolean }

export function phosphorFrame(tick: number, animate = true): PhosphorCell[][] {
  return ART.map((row, y) =>
    [...row].map((glyph, x) => {
      if (glyph === " ") return { glyph: " ", glow: 0, screen: false }
      const seed = hash(x, y, 0)
      const screen = y >= 3 && y <= 8 && x >= 8 && x <= 29
      const shimmer = animate && (seed + tick) % 23 === 0
      const drawn = shimmer ? BODY[(seed + tick) % BODY.length]! : glyph
      const glow = glowFor(glyph, seed, tick, animate)
      return { glyph: drawn, glow, screen }
    }),
  )
}

export function phosphorLines(tick: number, animate = true) {
  return phosphorFrame(tick, animate).map((row) => row.map((cell) => cell.glyph).join(""))
}

function glowFor(glyph: string, seed: number, tick: number, animate: boolean): 0 | 1 | 2 | 3 {
  const base = glyph === "e" || glyph === "a" ? 3 : glyph === "8" ? 2 : 1
  if (!animate) return base
  const shimmer = (seed + Math.floor(tick / 2)) % 19
  if (shimmer !== 0) return base
  if (base === 3) return 2
  return 3
}

function hash(x: number, y: number, tick: number) {
  return Math.abs((x * 374761393 + y * 668265263 + tick * 1274126177) | 0)
}
