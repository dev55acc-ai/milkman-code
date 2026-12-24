import { useTheme, useThemes } from "../context/theme"
import { PatchDiff } from "./patch-diff"

const DIFF = `--- a/src/auth/session.ts
+++ b/src/auth/session.ts
@@ -18,5 +18,6 @@
 export async function login(user: User) {
   const token = sign(user.id)
-  const refresh = await currentRefresh(user.id)
+  await revokeRefresh(user.id)
+  const refresh = await issueRefresh(user.id)
   return { token, refresh }
 }`

export function SessionPreview() {
  const theme = useTheme()
  const { currentSyntax: syntax } = useThemes()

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
      <box paddingLeft={2} paddingTop={1}>
        <PatchDiff
          diff={DIFF}
          hunkFg={theme.diff.text.hunkHeader}
          view="unified"
          filetype="typescript"
          syntaxStyle={syntax()}
          showLineNumbers={true}
          width="100%"
          fg={theme.text.base}
          addedBg={theme.diff.background.added}
          removedBg={theme.diff.background.removed}
          contextBg={theme.diff.background.context}
          lineNumberFg={theme.diff.lineNumber.text}
          lineNumberBg={theme.diff.background.context}
          addedLineNumberBg={theme.diff.lineNumber.background.added}
          removedLineNumberBg={theme.diff.lineNumber.background.removed}
          addedSignColor={theme.diff.text.added}
          removedSignColor={theme.diff.text.removed}
        />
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
