import { createResource, Show } from "solid-js"
import { useTheme } from "../context/theme"
import { fetchCredits } from "../milkman/router"
import { DialogHeader, DialogLayout, useDialog } from "../ui/dialog"

export function DialogCredits() {
  const dialog = useDialog()
  const theme = useTheme().surface("dialog")
  const [credits] = createResource(() => fetchCredits())

  return (
    <DialogLayout
      header={<DialogHeader title="Credits" closeLabel="esc" />}
      footer={{ actions: { primary: [{ title: "ok", key: "esc", onTrigger: () => dialog.clear() }] } }}
    >
      <Show when={!credits.loading} fallback={<text fg={theme.text.muted}>Checking MilkMan balance…</text>}>
        <CreditsBody status={credits()} />
      </Show>
    </DialogLayout>
  )
}

function CreditsBody(props: { status: Awaited<ReturnType<typeof fetchCredits>> | undefined }) {
  const theme = useTheme().surface("dialog")
  const status = props.status
  if (!status) return <text fg={theme.text.muted}>No credit status yet.</text>
  if (status.kind === "balance") {
    const burn = 0.1
    const left = Math.floor(status.balance / burn)
    return (
      <box flexDirection="column" gap={1}>
        <text fg={theme.text.action.primary.selected}>
          <b>${status.balance.toFixed(2)}</b>
        </text>
        <text fg={theme.text.muted}>
          burn rate ${burn.toFixed(3)} per task, about {left.toLocaleString("en-US")} tasks left
        </text>
        <text fg={theme.text.muted}>top up $1   $25 +15%   $100 +22%   or type /credits 25</text>
      </box>
    )
  }
  return (
    <box flexDirection="column" gap={1}>
      <text fg={theme.text.base}>{status.kind === "byok" ? "BYOK" : status.kind === "unconfigured" ? "Not configured" : "Credits unavailable"}</text>
      <text fg={theme.text.muted}>{status.message}</text>
    </box>
  )
}
