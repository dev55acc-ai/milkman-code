import { define, type Context } from "@opencode/plugin/effect/plugin"
import { Effect, Option, Schema } from "effect"
import { HttpClient, HttpClientRequest, HttpClientResponse } from "effect/http"
import { Money } from "@opencode/schema/money"
import { App } from "../../app.js"
import { Integration } from "../../integration.js"
import { Model } from "../../model.js"
import { Provider } from "../../provider.js"
import { configuredSettings } from "./configured.js"
import { activeCredential } from "./credential-settings.js"
import { ProviderRefresh } from "./refresh.js"

const providerID = Provider.ID.make("milkman")
const integrationID = Integration.ID.make("milkman")
const modelPackage = "@opencode/ai/providers/openai-compatible"
/** OpenAI-compatible MilkMan API, including `GET /models`. */
export const baseURL = "https://milkmaninc.com/api/v1"
const keyEnv = "MILKMAN_API_KEY"
const baseURLEnv = "MILKMAN_BASE_URL"
const defaultModelID = "auto"
const byokModelID = "openai/gpt-6.3-astra"
/** Smart-router models that stay listed even after `GET /models` answers. `auto` is the default. */
const routerModels = [
  { id: "auto", name: "MilkMan Auto" },
  { id: "code-max", name: "MilkMan Code Max" },
  { id: "fast", name: "MilkMan Fast" },
  { id: "free", name: "MilkMan Free" },
] as const
const routerIDs = new Set<string>(routerModels.map((model) => model.id))

const RemoteModel = Schema.Struct({
  id: Schema.NonEmptyString,
  name: Schema.optional(Schema.String),
  context_length: Schema.optional(Schema.NullOr(Schema.Finite)),
  max_model_len: Schema.optional(Schema.NullOr(Schema.Finite)),
  pricing: Schema.optional(
    Schema.Struct({
      prompt: Schema.optional(Schema.Union([Schema.String, Schema.Finite])),
      completion: Schema.optional(Schema.Union([Schema.String, Schema.Finite])),
    }),
  ),
})
type RemoteModel = typeof RemoteModel.Type
const ModelsResponse = Schema.Struct({ data: Schema.Array(Schema.Unknown) })
const decodeModel = Schema.decodeUnknownOption(RemoteModel)

/**
 * Built-in OpenAI-compatible provider for MilkMan AI.
 * One plugin, so upstream catalog refreshes do not have to know about it.
 * `MILKMAN_API_KEY` or `milkman auth login` supplies the key. `MILKMAN_BASE_URL` overrides the API root.
 * `GET {baseURL}/models` is public and adds discovered models and prices beside the smart-router defaults.
 * When `MILKMAN_API_KEY` is unset and `OPENROUTER_API_KEY` is set, the default model is OpenRouter `openai/gpt-6.3-astra`.
 */
export function make(origin?: string) {
  return define({
    id: "opencode.provider.milkman",
    effect: Effect.fn(function* (ctx) {
      const http = HttpClient.filterStatusOk(yield* HttpClient.HttpClient)
      const state: { models?: readonly Model.Info[]; fingerprint?: string } = {}

      yield* ctx.integration.transform((editor) => {
        editor.update(integrationID, (integration) => {
          integration.name = "MilkMan AI"
        })
        editor.method.update({
          integrationID,
          method: { type: "key", label: "MilkMan API key" },
        })
        editor.method.update({ integrationID, method: { type: "env", names: [keyEnv] } })
      })

      yield* ctx.provider.transform((providers) => {
        providers.add({
          info: {
            id: providerID,
            integrationID,
            name: "MilkMan AI",
            activation: "enabled",
            package: modelPackage,
            settings: { baseURL: resolveBaseURL(origin), provider: "milkman" },
          },
          models: state.models?.length ? state.models : catalog(),
        })
        // Bundled catalogs can lag the live OpenRouter list. Keep the BYOK default selectable.
        if (!process.env[keyEnv] && process.env.OPENROUTER_API_KEY && providers.get(Provider.ID.openrouter)) {
          providers.models.update(Provider.ID.openrouter, byokModelID, (model) => {
            if (!model.name || model.name === byokModelID) model.name = "GPT-6.3 Astra"
            model.modelID = Model.ID.make(byokModelID)
          })
        }
      })

      yield* ctx.model.transform((editor) => {
        const current = editor.default.get()
        const milkmanAuto = current?.providerID === providerID && current.modelID === defaultModelID
        if (current && !milkmanAuto) return
        const milkmanReady = Boolean(process.env[keyEnv])
        const openrouterReady = Boolean(process.env.OPENROUTER_API_KEY)
        if (!milkmanReady && openrouterReady && editor.get(Provider.ID.openrouter, byokModelID)) {
          editor.default.set(Provider.ID.openrouter, byokModelID)
          return
        }
        if (current) return
        if (!editor.get(providerID, defaultModelID)) return
        editor.default.set(providerID, defaultModelID)
      })

      const discover = Effect.fn("MilkmanPlugin.discover")(function* () {
        const key = yield* readKey(ctx)
        const root = yield* endpoint(origin)
        // Core tests refuse the public network. An explicit origin, base URL, or key still discovers.
        if (!key && root === baseURL && process.argv.some((arg) => /\.test\.[cm]?[jt]sx?$/.test(arg))) return
        const listed = yield* fetchModels(http, ctx.app, root, key)
        if (listed.length === 0) return
        const models = catalog(listed)
        const fingerprint = models.map((model) => `${model.id}:${model.limit.context}:${model.cost[0]?.input ?? ""}`).join("\n")
        if (fingerprint === state.fingerprint) return
        state.fingerprint = fingerprint
        state.models = models
        yield* ctx.provider.reload()
      })

      const run = discover().pipe(
        Effect.catch((cause) => Effect.logWarning("failed to discover MilkMan models", { cause })),
      )
      yield* run.pipe(Effect.forkScoped({ startImmediately: true }))
      yield* ProviderRefresh.onSwitch(integrationID, run)
    }),
  })
}

export const MilkmanPlugin = make()

/** Configured URL, then a test origin, then `MILKMAN_BASE_URL`, then the public MilkMan API. */
export function resolveBaseURL(origin?: string) {
  if (origin) return trimSlash(origin)
  const env = process.env[baseURLEnv]
  if (typeof env === "string" && env.length > 0) return trimSlash(env)
  return baseURL
}

function catalog(listed: readonly RemoteModel[] = []) {
  const discovered = new Map(listed.map((item) => [stripProvider(item.id), item]))
  const routers = routerModels.map((item) => withContext(named(item.id, item.name), discovered.get(item.id)))
  const extras = listed
    .filter((item) => !routerIDs.has(stripProvider(item.id)))
    .map((item) => remoteModel({ ...item, id: stripProvider(item.id) }))
  return [...routers, ...extras]
}

function named(id: string, name: string) {
  const modelID = Model.ID.make(id)
  return {
    ...Model.Info.default(providerID, modelID),
    name,
    modelID,
    // Available-model lists sort by release time. Keep the router ahead of catalog defaults.
    time: { released: routerIDs.has(id) ? 4_000_000_000_000 - routerModels.findIndex((item) => item.id === id) : 0 },
  }
}

function remoteModel(item: RemoteModel) {
  return withContext(named(item.id, item.name || item.id), item)
}

function withContext(model: Model.Info, item: RemoteModel | undefined) {
  const context = positive(item?.context_length) ?? positive(item?.max_model_len)
  const cost = price(item?.pricing)
  return {
    ...model,
    ...(context ? { limit: { ...model.limit, context } } : {}),
    ...(cost ? { cost: [cost] } : {}),
  }
}

function price(pricing: RemoteModel["pricing"]) {
  const input = perMillion(pricing?.prompt)
  const output = perMillion(pricing?.completion)
  if (input === undefined || output === undefined) return undefined
  return {
    input: Money.USDPerMillionTokens.make(input),
    output: Money.USDPerMillionTokens.make(output),
    cache: { read: Money.USDPerMillionTokens.zero, write: Money.USDPerMillionTokens.zero },
  }
}

function perMillion(value: string | number | undefined) {
  const amount = typeof value === "string" ? Number(value) : value
  if (typeof amount !== "number" || !Number.isFinite(amount) || amount < 0) return undefined
  return amount * 1_000_000
}

function positive(value: number | null | undefined) {
  if (typeof value === "number" && Number.isFinite(value) && value > 0) return Math.floor(value)
  return undefined
}

function trimSlash(url: string) {
  return url.replace(/\/+$/, "")
}

function stripProvider(id: string) {
  return id.startsWith("milkman/") ? id.slice("milkman/".length) : id
}

const endpoint = Effect.fnUntraced(function* (origin: string | undefined) {
  const settings = yield* configuredSettings(providerID)
  const configured = settings?.baseURL
  if (typeof configured === "string" && configured.length > 0) return trimSlash(configured)
  return resolveBaseURL(origin)
})

function readKey(ctx: Context) {
  return Effect.gen(function* () {
    const { credential } = yield* activeCredential(ctx, integrationID)
    if (credential?.type === "key" && credential.key) return credential.key
    if (credential?.type === "oauth" && credential.access) return credential.access
    const env = process.env[keyEnv]
    if (env) return env
    return undefined
  })
}

function fetchModels(http: HttpClient.HttpClient, app: App.Info, root: string, key: string | undefined) {
  const request = HttpClientRequest.get(`${root}/models`).pipe(
    HttpClientRequest.acceptJson,
    HttpClientRequest.setHeader("User-Agent", App.useragent(app)),
  )
  return http
    .execute(key ? request.pipe(HttpClientRequest.setHeader("Authorization", `Bearer ${key}`)) : request)
    .pipe(
      Effect.flatMap(HttpClientResponse.schemaBodyJson(ModelsResponse)),
      Effect.map((page) =>
        page.data
          .flatMap((item) => Option.toArray(decodeModel(item)))
          .toSorted((left, right) => left.id.localeCompare(right.id)),
      ),
      Effect.timeout("15 seconds"),
    )
}
