import { For } from "solid-js"
import { useTheme } from "../context/theme"

const SESSION = [
  {
    line: "18",
    sign: " ",
    kind: "context",
    parts: [
      ["keyword", "export"],
      ["plain", " "],
      ["keyword", "async"],
      ["plain", " "],
      ["keyword", "function"],
      ["plain", " "],
      ["function", "login"],
      ["plain", "(user: "],
      ["type", "User"],
      ["plain", ") {"],
    ],
  },
  {
    line: "19",
    sign: " ",
    kind: "context",
    parts: [
      ["plain", "  "],
      ["keyword", "const"],
      ["plain", " token = "],
      ["function", "sign"],
      ["plain", "(user.id)"],
    ],
  },
  {
    line: "20",
    sign: "-",
    kind: "removed",
    parts: [
      ["plain", "  "],
      ["keyword", "const"],
      ["plain", " refresh = "],
      ["keyword", "await"],
      ["plain", " "],
      ["function", "getRefresh"],
      ["plain", "(user.id)"],
    ],
  },
  {
    line: "20",
    sign: "+",
    kind: "added",
    parts: [
      ["plain", "  "],
      ["keyword", "await"],
      ["plain", " "],
      ["function", "revokeRefresh"],
      ["plain", "(user.id)"],
    ],
  },
  {
    line: "21",
    sign: "+",
    kind: "added",
    parts: [
      ["plain", "  "],
      ["keyword", "const"],
      ["plain", " refresh = "],
      ["keyword", "await"],
      ["plain", " "],
      ["function", "issueRefresh"],
      ["plain", "(user.id)"],
    ],
  },
  {
    line: "22",
    sign: " ",
    kind: "context",
    parts: [
      ["plain", "  "],
      ["keyword", "return"],
      ["plain", " { token, refresh }"],
    ],
  },
  {
    line: "23",
    sign: " ",
    kind: "context",
    parts: [["plain", "}"]],
  },
] as const

const TEST = [
  { line: "41", sign: " ", kind: "context", text: "})" },
  { line: "42", sign: " ", kind: "context", text: "" },
  { line: "43", sign: "+", kind: "added", text: 'test("old token is retired", async () => {' },
  { line: "44", sign: "+", kind: "added", text: "  const { refresh } = await login(user)" },
  { line: "45", sign: "+", kind: "added", text: "  await login(user)" },
  { line: "46", sign: "+", kind: "added", text: "  expect(await live(refresh)).toBe(false)" },
  { line: "47", sign: "+", kind: "added", text: "})" },
] as const

export function SessionPreview() {
  const theme = useTheme()

  return (
    <box flexDirection="column" flexGrow={1} minHeight={0} paddingTop={1} paddingRight={1}>
      <box flexDirection="row" gap={1}>
        <text fg={theme.text.action.primary.selected}>│</text>
        <text fg={theme.text.base}>Rotate the refresh token every time someone signs in. Keep the public API the same.</text>
      </box>
      <box height={1} />
      <text fg={theme.text.base}>I'll read the session module, change it in one place, then cover it with a test.</text>
      <box height={1} />
      <text fg={theme.text.muted}>→ Read src/auth/session.ts  64 lines</text>
      <text fg={theme.text.muted}>→ Search issueRefresh  3 matches in src</text>
      <text fg={theme.text.muted}>← Edit 2 files</text>
      <box height={1} />
      <text fg={theme.text.base}>
        src/auth/session.ts  <span style={{ fg: theme.text.feedback.success.base }}>+2</span>{" "}
        <span style={{ fg: theme.text.feedback.error.base }}>-1</span>
      </text>
      <text fg={theme.syntax.comment}>@@ -18,5 +18,6 @@</text>
      <For each={SESSION}>{(row) => <DiffLine row={row} />}</For>
      <box height={1} />
      <text fg={theme.text.base}>
        src/auth/session.test.ts  <span style={{ fg: theme.text.feedback.success.base }}>+5</span>
      </text>
      <text fg={theme.syntax.comment}>@@ -41,2 +41,7 @@</text>
      <For each={TEST}>
        {(row) => (
          <text
            bg={row.kind === "added" ? theme.diff.background.added : undefined}
          >
            <span style={{ fg: theme.diff.lineNumber.text }}>{row.line} </span>
            <span
              style={{
                fg: row.kind === "added" ? theme.diff.text.added : theme.text.muted,
              }}
            >
              {row.sign}{" "}
            </span>
            <span style={{ fg: row.kind === "added" ? theme.diff.highlight.added : theme.text.muted }}>{row.text}</span>
          </text>
        )}
      </For>
      <box height={1} />
      <text fg={theme.text.base}>
        <span style={{ fg: theme.text.action.primary.selected }}>$ </span>bun test src/auth
      </text>
      <text>
        <span style={{ fg: theme.text.feedback.success.base }}>14 pass</span>
        <span style={{ fg: theme.text.muted }}>  0 fail</span>
      </text>
      <box height={1} />
      <text fg={theme.text.base}>
        Done. Signing in now retires the old refresh token and issues a new one. login() returns the same shape, so
        nothing that calls it has to change.
      </text>
      <box height={1} />
      <text fg={theme.text.muted}>2 files · 14 tests passed · 18s · gpt-6.3-astra · 8,412 tokens · $0.100</text>
      <box flexGrow={1} />
    </box>
  )
}

function DiffLine(props: {
  row: {
    line: string
    sign: string
    kind: "context" | "added" | "removed"
    parts: readonly (readonly [string, string])[]
  }
}) {
  const theme = useTheme()
  const row = props.row
  return (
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
      <For each={row.parts}>
        {(part) => <span style={{ fg: syntaxColor(theme, row.kind, part[0]) }}>{part[1]}</span>}
      </For>
    </text>
  )
}

function syntaxColor(
  theme: ReturnType<typeof useTheme>,
  kind: "context" | "added" | "removed",
  role: string,
) {
  if (kind === "removed") return theme.diff.highlight.removed
  if (kind === "added") return theme.diff.highlight.added
  if (role === "keyword") return theme.syntax.keyword
  if (role === "function") return theme.syntax.function
  if (role === "type") return theme.syntax.type
  return theme.syntax.variable
}
