import { onAnimationTick } from "@opentui/solid"
import { For, createSignal } from "solid-js"
import { useConfig } from "../config"
import { useTheme } from "../context/theme"
import { phosphorFrame } from "../phosphor/computer"

export function PhosphorComputer() {
  const theme = useTheme()
  const config = useConfig().data
  const [tick, setTick] = createSignal(0)
  const animate = () => config.animations ?? true
  onAnimationTick(
    () => (animate() ? 140 : undefined),
    (_delta, ticks) => setTick((value) => value + ticks),
  )
  const glow = (cell: { glow: 0 | 1 | 2 | 3; screen: boolean }) => {
    if (cell.screen) return theme.text.base
    if (cell.glow >= 2) return theme.text.action.primary.selected
    return theme.text.muted
  }

  return (
    <box flexDirection="column" flexShrink={0}>
      <For each={phosphorFrame(tick(), animate())}>
        {(row) => (
          <text selectable={false}>
            <For each={row}>{(cell) => <span style={{ fg: glow(cell) }}>{cell.glyph}</span>}</For>
          </text>
        )}
      </For>
    </box>
  )
}
