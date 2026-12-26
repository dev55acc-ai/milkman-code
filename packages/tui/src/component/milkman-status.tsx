import { createEffect, createResource, createSignal, Show } from "solid-js"
import { useLocal } from "../context/local"
import { useTheme } from "../context/theme"
import { useTerminalDimensions } from "../util/terminal-dimensions"
import { fetchCredits, formatCredits, routeLabel, routeState } from "../milkman/router"

export function MilkmanStatus() {
  const theme = useTheme()
  const local = useLocal()
  const dimensions = useTerminalDimensions()
  const [credits] = createResource(() => fetchCredits())
  const [seen, setSeen] = createSignal<string>()
  createEffect(() => {
    const id = local.model.current()?.modelID
    if (id) setSeen(id)
  })
  const model = () => local.model.current()?.modelID ?? seen()
  const route = routeState
  const wide = () => dimensions().width >= 88

  return (
    <Show when={dimensions().height >= 16}>
      <box
        width="100%"
        height={2}
        flexShrink={0}
        flexDirection="row"
        paddingLeft={2}
        paddingRight={2}
        gap={2}
        border={["bottom"]}
        borderColor={theme.border.base}
      >
        <text fg={theme.text.base} wrapMode="none">
          <b>milkman-code</b>
        </text>
        <text fg={theme.text.action.primary.selected} bg={theme.background.raised.base} wrapMode="none">
          {" "}
          {routeLabel(model(), route().auto)}{" "}
        </text>
        <Show when={wide()}>
          <text fg={theme.text.muted} wrapMode="none">
            fallback:{" "}
            <span style={{ fg: route().fallback ? theme.text.feedback.success.base : theme.text.muted }}>
              {route().fallback ? "on" : "off"}
            </span>
          </text>
        </Show>
        <box flexGrow={1} />
        <text fg={theme.text.base} wrapMode="none">
          {credits.loading ? "…" : formatCredits(credits() ?? { kind: "unconfigured", message: "" })}
        </text>
        <Show when={wide()}>
          <text fg={theme.text.muted} wrapMode="none">
            Site
          </text>
          <text fg={theme.text.muted} wrapMode="none">
            Dashboard
          </text>
        </Show>
      </box>
    </Show>
  )
}

export function MilkmanFooter(props: { location: string }) {
  const theme = useTheme()
  const dimensions = useTerminalDimensions()
  const commands = () => dimensions().width >= 40
  const stats = () => dimensions().width >= 140
  const label = () => {
    const text = `${props.location} · Preview, replies are simulated`
    const reserved = stats() ? 52 : commands() ? 20 : 4
    const budget = Math.max(12, dimensions().width - reserved)
    if (text.length <= budget) return text
    return `${text.slice(0, budget - 1)}…`
  }
  return (
    <box width="100%" height={1} flexShrink={0} paddingLeft={2} paddingRight={2} flexDirection="row" justifyContent="space-between">
      <text fg={theme.text.muted} wrapMode="none">
        {label()}
      </text>
      <Show when={commands()}>
        <text fg={theme.text.muted} wrapMode="none">
          {stats() ? "ctrl+p commands   8,412 tokens   $0.100 this session" : "ctrl+p commands"}
        </text>
      </Show>
    </box>
  )
}

export function showPhosphor(width: number, height: number, artWidth: number, artHeight: number) {
  return width >= artWidth + 72 && height >= artHeight + 8
}
