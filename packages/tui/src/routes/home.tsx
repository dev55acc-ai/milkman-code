import { Prompt, type PromptRef } from "../component/prompt"
import { createEffect, createMemo, createSignal, onMount, Show, untrack } from "solid-js"
import { PhosphorComputer } from "../component/phosphor-computer"
import { PHOSPHOR_HEIGHT, PHOSPHOR_WIDTH } from "../phosphor/computer"
import { useArgs } from "../context/args"
import { useRouteData } from "../context/route"
import { usePromptRef } from "../context/prompt"
import { useLocal } from "../context/local"
import { useEditorContext } from "../context/editor"
import { useData } from "../context/data"
import { useLocation } from "../context/location"
import { FormPrompt } from "./session/form"
import { Slot } from "../plugin/render"
import { useTerminalDimensions } from "../util/terminal-dimensions"
import { useTheme } from "../context/theme"
import { useUpdateNotification } from "../context/update-notification"
import { useExit } from "../context/exit"
import { FadeInText } from "../component/fade-in-text"
import { MilkmanFooter, showPhosphor } from "../component/milkman-status"
import { abbreviateHome } from "../util/path-format"
import { useTuiPaths } from "../context/runtime"
import { useDialog } from "../ui/dialog"
import { useConnected } from "../component/use-connected"

export const CONNECT_HINT =
  "No key connected — press /connect (OpenRouter or MilkMan) or export OPENROUTER_API_KEY to start"

const placeholder = {
  normal: ["Ask for a change, or type /"],
  shell: ["ls -la", "git status", "pwd"],
}

export function Home() {
  const route = useRouteData("home")
  const promptRef = usePromptRef()
  const [ref, setRef] = createSignal<PromptRef | undefined>()
  const [startup, setStartup] = createSignal<string>()
  const args = useArgs()
  const local = useLocal()
  const editor = useEditorContext()
  const data = useData()
  const location = useLocation()
  const dimensions = useTerminalDimensions()
  const paths = useTuiPaths()
  const dialog = useDialog()
  const connected = useConnected()
  const currentLocation = () => route.location ?? data.location.default()
  const locationLabel = () => {
    const current = currentLocation()
    const directory = abbreviateHome(current.directory, paths.home)
    const branch = data.location.vcs.info(current)?.branch.current
    return branch ? `${directory}:${branch}` : directory
  }
  const forms = createMemo(() => data.session.form.list("global", currentLocation()) ?? [])
  const showComputer = () =>
    dialog.stack.length === 0 && showPhosphor(dimensions().width, dimensions().height, PHOSPHOR_WIDTH, PHOSPHOR_HEIGHT)
  let sent = false

  createEffect(() => {
    const target = { ...currentLocation() }
    untrack(() => location.set(target))
  })

  onMount(() => {
    editor.clearSelection()
  })

  const bind = (r: PromptRef | undefined) => {
    setRef(r)
    promptRef.set(r)
    if (!r || route.prompt) return
    const text = args.takePrompt()
    if (!text) return
    r.set({ text, files: [], agents: [], pasted: [] })
    setStartup(text)
  }

  createEffect(() => {
    const composer = ref()
    const prompt = route.prompt
    if (!composer || prompt?.text === undefined) return
    untrack(() => composer.set(prompt))
  })

  createEffect(() => {
    const r = ref()
    const text = startup()
    if (sent) return
    if (!r || !text) return
    if (!local.model.ready || !local.model.catalogReady) return
    if (!local.agent.current() || !local.model.current()) return
    if (r.current.text !== text) return
    sent = true
    r.submit()
  })

  return (
    <>
      <box
        flexGrow={1}
        flexDirection="row"
        paddingLeft={dimensions().width < 44 ? 1 : 2}
        paddingRight={dimensions().width < 44 ? 1 : 2}
      >
        <box flexGrow={1} minWidth={0} flexDirection="column">
          <box flexGrow={1} minHeight={0} />
          <UpdateNotification />
          <ConnectHint connected={connected()} />
          <box width="100%" zIndex={1000} flexShrink={0} position="relative">
            <Prompt ref={bind} placeholders={placeholder} disabled={forms().length > 0} hideFooter hideMetadata />
          </box>
        </box>
        <Show when={showComputer()}>
          <box
            flexShrink={0}
            flexDirection="column"
            justifyContent="flex-end"
            paddingBottom={1}
            paddingLeft={1}
            paddingRight={3}
          >
            <PhosphorComputer />
          </box>
        </Show>
      </box>
      <MilkmanFooter location={locationLabel()} />
      <box width="100%" flexShrink={0}>
        <Slot path="home.footer" />
      </box>
      <Show when={forms()[0]?.id} keyed>
        {(_) => {
          const form = forms()[0]
          return form ? (
            <box position="absolute" zIndex={2000} left={0} right={0} bottom={1} paddingLeft={2} paddingRight={2}>
              <box width="100%">
                <FormPrompt form={form} />
              </box>
            </box>
          ) : null
        }}
      </Show>
    </>
  )
}

function ConnectHint(props: { connected: boolean }) {
  const theme = useTheme()
  return (
    <Show when={!props.connected}>
      <box flexShrink={0} paddingBottom={1}>
        <text fg={theme.text.muted}>{CONNECT_HINT}</text>
      </box>
    </Show>
  )
}

function UpdateNotification() {
  const update = useUpdateNotification()
  const exit = useExit()
  const theme = useTheme()
  const [hovered, setHovered] = createSignal(false)
  const backdrop = () => (hovered() ? theme.background.action.primary.hovered : theme.background.base)
  createEffect(() => {
    update.notification()
    setHovered(false)
  })

  return (
    <Show when={update.notification()} keyed>
      {(state) => {
        const remote = state.source === "server" && state.remote
        return (
          <Show when={!remote || state.type === "available"}>
            <box
              flexShrink={0}
              flexDirection="row"
              gap={1}
              backgroundColor={hovered() ? theme.background.action.primary.hovered : undefined}
              onMouseOver={() => setHovered(true)}
              onMouseOut={() => setHovered(false)}
              onMouseUp={() => {
                if (remote) return update.dismiss()
                if (state.type === "installed") return exit()
                update.open?.("notification")
              }}
            >
              <FadeInText fg={theme.text.muted} backdrop={backdrop()}>
                <Show when={!remote}>
                  <span style={{ fg: theme.text.action.primary.selected }}>
                    {state.type === "installed" ? "/exit" : "/update"}
                  </span>
                </Show>
                {remote
                  ? "remote server update available"
                  : state.type === "installed"
                    ? ` restart to use v${state.version}`
                    : ` to install v${state.version}`}
              </FadeInText>
            </box>
          </Show>
        )
      }}
    </Show>
  )
}
