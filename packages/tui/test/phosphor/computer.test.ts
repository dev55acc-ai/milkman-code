import { expect, test } from "bun:test"
import { PHOSPHOR_HEIGHT, PHOSPHOR_WIDTH, phosphorFrame, phosphorLines } from "../../src/phosphor/computer"
import { showPhosphor } from "../../src/component/milkman-status"

test("draws the violet computer silhouette from the approved grid", () => {
  const still = phosphorLines(0, false)
  expect(still).toHaveLength(PHOSPHOR_HEIGHT)
  expect(still.every((line) => line.length === PHOSPHOR_WIDTH)).toBe(true)
  expect(still.join("")).toMatch(/[0-9a-f]/)
  expect(still.join("")).not.toMatch(/[░▒▓█▀▄]/)
  const widths = still.map((line) => line.trimEnd().length - line.search(/\S|$/))
  const monitor = Math.max(...widths.slice(1, 11))
  const stand = Math.min(...widths.slice(11, 13).filter((width) => width > 0))
  const keyboard = Math.max(...widths.slice(13, 17))
  expect(stand).toBeLessThan(monitor)
  expect(keyboard).toBeGreaterThan(stand)
})

test("hides the computer before it can collide with the transcript", () => {
  expect(showPhosphor(140, 44, PHOSPHOR_WIDTH, PHOSPHOR_HEIGHT)).toBe(true)
  expect(showPhosphor(80, 44, PHOSPHOR_WIDTH, PHOSPHOR_HEIGHT)).toBe(false)
  expect(showPhosphor(140, 24, PHOSPHOR_WIDTH, PHOSPHOR_HEIGHT)).toBe(false)
})

test("shimmers and scrambles glyphs across ticks", () => {
  const first = phosphorFrame(0, true)
  const later = phosphorFrame(4, true)
  const changed = first.some((row, y) => row.some((cell, x) => cell.glyph !== later[y]![x]!.glyph || cell.glow !== later[y]![x]!.glow))
  expect(changed).toBe(true)
  expect(phosphorLines(0, false)).toEqual(phosphorLines(9, false))
})
