import { createSignal } from "solid-js"

/** MilkMan router state, credits, and OpenAI-compatible request formatting. */

export type Fetcher = (url: string, init?: RequestInit) => Promise<Response>

export const milkmanBaseURL = "https://milkmaninc.com/api/v1"
export const openrouterBaseURL = "https://openrouter.ai/api/v1"

export type RouteState = {
  auto: boolean
  fallback: boolean
}

export type CreditStatus =
  | { kind: "balance"; balance: number; currency: string }
  | { kind: "unconfigured"; message: string }
  | { kind: "byok"; message: string }
  | { kind: "error"; message: string }

const [state, setState] = createSignal<RouteState>({ auto: true, fallback: true })

export function routeState(): RouteState {
  return state()
}

export function setRoute(next: Partial<RouteState>) {
  setState((current) => ({ ...current, ...next }))
  return routeState()
}

export function resetRoute() {
  setState({ auto: true, fallback: true })
  return routeState()
}

export function toggleFallback() {
  setState((current) => ({ ...current, fallback: !current.fallback }))
  return routeState()
}

export function milkmanKey() {
  const key = process.env.MILKMAN_API_KEY
  return key && key.length > 0 ? key : undefined
}

export function openrouterKey() {
  const key = process.env.OPENROUTER_API_KEY
  return key && key.length > 0 ? key : undefined
}

/** Live route label for the status pill, such as `auto → gpt-6.3-astra`. */
export function routeLabel(modelID: string | undefined, auto = state().auto) {
  const model = shortModel(modelID)
  if (auto) return `auto → ${model}`
  return `model ${model}`
}

export function shortModel(modelID: string | undefined) {
  if (!modelID) return "gpt-6.3-astra"
  const bare = modelID.includes("/") ? modelID.slice(modelID.lastIndexOf("/") + 1) : modelID
  if (bare === "auto" || bare === "code-max") return "gpt-6.3-astra"
  return bare
}

export function formatCredits(status: CreditStatus) {
  if (status.kind === "balance") return `$${status.balance.toFixed(2)}`
  if (status.kind === "byok") return "BYOK"
  if (status.kind === "unconfigured") return "—"
  return "—"
}

export async function fetchCredits(fetcher: Fetcher = fetch): Promise<CreditStatus> {
  const key = milkmanKey()
  if (!key && openrouterKey()) {
    return { kind: "byok", message: "OpenRouter BYOK is active. MilkMan credits apply after MILKMAN_API_KEY is set." }
  }
  if (!key) {
    return {
      kind: "unconfigured",
      message: "No MilkMan key. Set MILKMAN_API_KEY, or set OPENROUTER_API_KEY to run frontier models now.",
    }
  }
  const root = (process.env.MILKMAN_BASE_URL || milkmanBaseURL).replace(/\/+$/, "")
  try {
    const response = await fetcher(`${root}/me`, {
      headers: { Authorization: `Bearer ${key}`, Accept: "application/json" },
    })
    const body = (await response.json()) as Record<string, unknown>
    if (!response.ok) {
      const message = errorMessage(body) ?? `MilkMan credits request failed (${response.status}).`
      return { kind: "error", message }
    }
    const balance = readBalance(body)
    if (balance === undefined) return { kind: "error", message: "MilkMan did not return a balance." }
    return { kind: "balance", balance, currency: "USD" }
  } catch (error) {
    return { kind: "error", message: error instanceof Error ? error.message : "MilkMan credits request failed." }
  }
}

export function chatRequest(input: {
  baseURL: string
  apiKey: string
  model: string
  messages: readonly { role: string; content: string }[]
}) {
  const root = input.baseURL.replace(/\/+$/, "")
  return {
    url: `${root}/chat/completions`,
    headers: {
      Authorization: `Bearer ${input.apiKey}`,
      "Content-Type": "application/json",
    },
    body: {
      model: input.model,
      messages: input.messages,
    },
  }
}

/** Prefer MilkMan. When fallback is on and MilkMan has no key, use OpenRouter. */
export function activeProvider() {
  if (milkmanKey()) return "milkman" as const
  if (state().fallback && openrouterKey()) return "openrouter" as const
  return "milkman" as const
}

function readBalance(body: Record<string, unknown>) {
  const direct = numberField(body, ["balance", "credits", "remaining", "usd"])
  if (direct !== undefined) return direct
  const nested = body.data
  if (nested && typeof nested === "object") return numberField(nested as Record<string, unknown>, ["balance", "credits", "remaining", "usd"])
  return undefined
}

function numberField(body: Record<string, unknown>, keys: string[]) {
  for (const key of keys) {
    const value = body[key]
    if (typeof value === "number" && Number.isFinite(value)) return value
    if (typeof value === "string" && value.trim() && Number.isFinite(Number(value))) return Number(value)
  }
  return undefined
}

function errorMessage(body: Record<string, unknown>) {
  const error = body.error
  if (error && typeof error === "object" && "message" in error && typeof error.message === "string") return error.message
  if (typeof body.message === "string") return body.message
  return undefined
}
