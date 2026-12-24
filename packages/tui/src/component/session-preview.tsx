import { For } from "solid-js"
import { useTheme } from "../context/theme"

const DIFF = [
  { line: "18", sign: " ", code: "export async function login(user: User) {", kind: "context" },
  { line: "19", sign: " ", code: "  const token = sign(user.id)", kind: "context" },
  { line: "20", sign: "-", code: "  const refresh = await currentRefresh(user.id)", kind: "removed" },
  { line: "20", sign: "+", code: "  await revokeRefresh(user.id)", kind: "added" },
  { line: "21", sign: "+", code: "  const refresh = await issueRefresh(user.id)", kind: "added" },
  { line: "22", sign: " ", code: "  return { token, refresh }", kind: "context" },
] as const

export function SessionPreview() {
  const theme = useTheme()

  return (
    <box flexDirection="column" flexGrow={1} minHeight={0} paddingTop={1} paddingRight={1}>
      <box flexDirection="row" gap={1}>
        <text fg={theme.text.action.primary.selected}>│</text>
        <box flexDirection="column">
          <text fg={theme.text.base}>Rotate the refresh token every time someone signs in.</text>
          <text fg={theme.text.base}>Keep the public API the same.</text>
        </box>
      </box>
      <box height={1} />
      <text fg={theme.text.base}>I'll read the session module first, then change it in one place.</text>
      <box height={1} />
      <text fg={theme.text.muted}>→ Read src/auth/session.ts</text>
      <text fg={theme.text.muted}>→ Grep "issueRefresh" in src (3 matches)</text>
      <text fg={theme.text.muted}>← Edit src/auth/session.ts</text>
      <box flexDirection="column" paddingLeft={2} paddingTop={1}>
        <For each={DIFF}>
          {(row) => (
            <text
              bg={
                row.kind === "added"
                  ? theme.diff.background.added
                  : row.kind === "removed"
                    ? theme.diff.background.removed
                    : undefined
              }
            >
              <span style={{ fg: theme.diff.lineNumber.text }}>{row.line} </span>
              <span
                style={{
                  fg:
                    row.kind === "added"
                      ? theme.diff.text.added
                      : row.kind === "removed"
                        ? theme.diff.text.removed
                        : theme.text.muted,
                }}
              >
                {row.sign}{" "}
              </span>
              <span
                style={{
                  fg:
                    row.kind === "added"
                      ? theme.diff.highlight.added
                      : row.kind === "removed"
                        ? theme.diff.highlight.removed
                        : theme.text.base,
                }}
              >
                {row.code}
              </span>
            </text>
          )}
        </For>
      </box>
      <box height={1} />
      <text fg={theme.text.muted}>$ bun test src/auth</text>
      <text fg={theme.text.action.primary.selected}>14 pass</text>
      <text fg={theme.text.muted}>0 fail</text>
      <box height={1} />
      <text fg={theme.text.base}>Done. Signing in now revokes the old refresh token and issues a new one.</text>
      <text fg={theme.text.base}>login() returns the same shape, so nothing that calls it has to change.</text>
      <box height={1} />
      <text fg={theme.text.action.primary.selected}>Build milkman/code-max · 18s</text>
      <box flexGrow={1} />
    </box>
  )
}
