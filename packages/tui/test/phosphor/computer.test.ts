import { expect, test } from "bun:test"
import { PHOSPHOR_HEIGHT, PHOSPHOR_WIDTH, phosphorFrame, phosphorLines } from "../../src/phosphor/computer"

test("draws a stable CRT computer from live terminal characters", () => {
  const still = phosphorLines(0, false)
  expect(still).toHaveLength(PHOSPHOR_HEIGHT)
  expect(still.every((line) => line.length === PHOSPHOR_WIDTH)).toBe(true)
  expect(still.join("")).toMatch(/[0-9A-F]/)
  expect(still.some((line) => line.trim().length > 20)).toBe(true)
  expect(still.join("")).not.toMatch(/[░▒▓█▀▄]/)
  const widths = still.map((line) => line.trimEnd().length - line.search(/\S|$/))
  const monitor = Math.max(...widths.slice(2, 16))
  const stand = Math.min(...widths.slice(18, 21).filter((width) => width > 0))
  const keyboard = Math.max(...widths.slice(22, 29))
  expect(stand).toBeLessThan(monitor)
  expect(keyboard).toBeGreaterThan(stand)
})

test("shimmers and scrambles glyphs across ticks", () => {
  const first = phosphorFrame(0, true)
  const later = phosphorFrame(4, true)
  const changed = first.some((row, y) => row.some((cell, x) => cell.glyph !== later[y]![x]!.glyph || cell.glow !== later[y]![x]!.glow))
  expect(changed).toBe(true)
  expect(phosphorLines(0, false)).toEqual(phosphorLines(9, false))
})
