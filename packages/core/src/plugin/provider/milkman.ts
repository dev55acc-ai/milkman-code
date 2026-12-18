import { define, type Context } from "@opencode/plugin/effect/plugin"
import { Effect, Option, Schema } from "effect"
import { HttpClient, HttpClientRequest, HttpClientResponse } from "effect/http"
import { productName } from "@opencode/util/brand"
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
const envName = "MILKMAN_API_KEY"

const RemoteModel = Schema.Struct({
  id: Schema.NonEmptyString,
  context_length: Schema.optional(Schema.NullOr(Schema.Finite)),
  max_model_len: Schema.optional(Schema.NullOr(Schema.Finite)),
})
type RemoteModel = typeof RemoteModel.Type
const ModelsResponse = Schema.Struct({ data: Schema.Array(Schema.Unknown) })
const decodeModel = Schema.decodeUnknownOption(RemoteModel)

/**
 * Built-in OpenAI-compatible provider for MilkMan AI.
 * One plugin, so upstream catalog refreshes do not have to know about it.
 * `MILKMAN_API_KEY` or `milkman auth login` supplies the key. `GET {baseURL}/models` replaces the fallback models.
 */
export function make(origin?: string) {
  return define({
    id: "opencode.provider.milkman",
    effect: Effect.fn(function* (ctx) {
      const http = HttpClient.filterStatusOk(yield* HttpClient.HttpClient)
      const state: { models?: readonly Model.Info[]; fingerprint?: string } = {}

      yield* ctx.integration.transform((editor) => {
        editor.update(integrationID, (integration) => {
          integration.name = "MilkMan"
        })
        editor.method.update({
          integrationID,
          method: { type: "key", label: "MilkMan API key" },
        })
        editor.method.update({ integrationID, method: { type: "env", names: [envName] } })
      })

      yield* ctx.provider.transform((providers) => {
        providers.add({
          info: {
            id: providerID,
            integrationID,
            name: "MilkMan",
            activation: "auto",
            package: modelPackage,
            settings: { baseURL: trimSlash(origin ?? baseURL), provider: "milkman" },
          },
          models: state.models?.length ? state.models : fallbackModels(),
        })
      })

      const discover = Effect.fn("MilkmanPlugin.discover")(function* () {
        const key = yield* readKey(ctx)
        if (!key) return
        const root = yield* endpoint(origin)
        const listed = yield* fetchModels(http, ctx.app, root, key)
        if (listed.length === 0) return
        const models = listed.map((item) => remoteModel(item))
        const fingerprint = models.map((model) => `${model.id}:${model.limit.context}`).join("\n")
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

function fallbackModels() {
  return [named("milkman", productName), named("milkman-fast", "MilkMan Fast")]
}

function named(id: string, name: string) {
  const modelID = Model.ID.make(id)
  return { ...Model.Info.default(providerID, modelID), name, modelID }
}

function remoteModel(item: RemoteModel) {
  const model = named(item.id, item.id)
  const context = positive(item.context_length) ?? positive(item.max_model_len)
  if (!context) return model
  return { ...model, limit: { ...model.limit, context } }
}

function positive(value: number | null | undefined) {
  if (typeof value === "number" && Number.isFinite(value) && value > 0) return Math.floor(value)
  return undefined
}

function trimSlash(url: string) {
  return url.replace(/\/+$/, "")
}

const endpoint = Effect.fnUntraced(function* (origin: string | undefined) {
  const settings = yield* configuredSettings(providerID)
  const configured = settings?.baseURL
  if (typeof configured === "string" && configured.length > 0) return trimSlash(configured)
  return trimSlash(origin ?? baseURL)
})

function readKey(ctx: Context) {
  return Effect.gen(function* () {
    const { credential } = yield* activeCredential(ctx, integrationID)
    if (credential?.type === "key" && credential.key) return credential.key
    if (credential?.type === "oauth" && credential.access) return credential.access
    const env = process.env[envName]
    if (env) return env
    return undefined
  })
}

function fetchModels(http: HttpClient.HttpClient, app: App.Info, root: string, key: string) {
  return http
    .execute(
      HttpClientRequest.get(`${root}/models`).pipe(
        HttpClientRequest.acceptJson,
        HttpClientRequest.setHeader("User-Agent", App.useragent(app)),
        HttpClientRequest.setHeader("Authorization", `Bearer ${key}`),
      ),
    )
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
