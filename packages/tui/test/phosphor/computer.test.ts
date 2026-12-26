import { expect, test } from "bun:test"
import {
  PHOSPHOR_FPS,
  PHOSPHOR_HEIGHT,
  PHOSPHOR_WIDTH,
  phosphorFrame,
  phosphorLines,
} from "../../src/phosphor/computer"
import { showPhosphor } from "../../src/component/milkman-status"

test("draws a sparse orbit from crisp phosphor glyphs", () => {
  const still = phosphorLines(0, false)
  expect(still).toHaveLength(PHOSPHOR_HEIGHT)
  expect(still.every((line) => line.length === PHOSPHOR_WIDTH)).toBe(true)
  expect(PHOSPHOR_HEIGHT).toBeGreaterThanOrEqual(5)
  expect(PHOSPHOR_HEIGHT).toBeLessThanOrEqual(7)
  expect(PHOSPHOR_FPS).toBeGreaterThanOrEqual(8)
  expect(PHOSPHOR_FPS).toBeLessThanOrEqual(10)
  const drawn = still.join("")
  expect(drawn).toMatch(/[.:*o+]/)
  expect(drawn).not.toMatch(/[0-9a-f░▒▓█▀▄]/)
  expect(drawn.replace(/[ .: *o+\n]/g, "").length).toBe(0)
})

test("hides the orbit before it can collide with the transcript", () => {
  expect(showPhosphor(140, 44, PHOSPHOR_WIDTH, PHOSPHOR_HEIGHT)).toBe(true)
  expect(showPhosphor(100, 30, PHOSPHOR_WIDTH, PHOSPHOR_HEIGHT)).toBe(false)
  expect(showPhosphor(80, 44, PHOSPHOR_WIDTH, PHOSPHOR_HEIGHT)).toBe(false)
  expect(showPhosphor(140, 12, PHOSPHOR_WIDTH, PHOSPHOR_HEIGHT)).toBe(false)
})

test("orbits glyphs to new cells instead of scrambling in place", () => {
  const first = phosphorFrame(0, true)
  const later = phosphorFrame(4, true)
  const moved = first.some((row, y) =>
    row.some((cell, x) => cell.glyph !== " " && later[y]![x]!.glyph !== cell.glyph),
  )
  expect(moved).toBe(true)
  const start = findGlyph(first, "o")
  const next = findGlyph(later, "o")
  expect(start).toBeDefined()
  expect(next).toBeDefined()
  expect(next).not.toEqual(start)
  expect(phosphorLines(0, false)).toEqual(phosphorLines(9, false))
})

function findGlyph(frame: ReturnType<typeof phosphorFrame>, glyph: string) {
  for (const [y, row] of frame.entries()) {
    const x = row.findIndex((cell) => cell.glyph === glyph)
    if (x >= 0) return { x, y }
  }
}
