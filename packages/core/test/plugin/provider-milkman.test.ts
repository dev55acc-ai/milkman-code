import { Integration } from "@opencode/core/integration"
import { Model } from "@opencode/core/model"
import { Plugin } from "@opencode/core/plugin"
import { PluginHost } from "@opencode/core/plugin/host"
import { ModelsDevPlugin } from "@opencode/core/plugin/models-dev"
import { ProviderPlugins } from "@opencode/core/plugin/provider"
import { make, MilkmanPlugin } from "@opencode/core/plugin/provider/milkman"
import { Provider } from "@opencode/core/provider"
import { describe, expect } from "bun:test"
import { Effect } from "effect"
import { withEnv } from "../fixture/env"
import { eventually } from "../lib/eventually"
import { testEffect } from "../lib/effect"
import { PluginTestLayer } from "./fixture"

const it = testEffect(PluginTestLayer)
const providerID = Provider.ID.make("milkman")
const integrationID = Integration.ID.make("milkman")
const routerIDs = ["auto", "code-max", "fast", "free"] as const

const addPlugin = Effect.fn(function* (origin?: string) {
  const plugin = yield* Plugin.Service
  const host = yield* PluginHost.make(plugin, "test")
  yield* make(origin).effect(host)
})

const addModelsDev = Effect.fn(function* () {
  const plugin = yield* Plugin.Service
  const host = yield* PluginHost.make(plugin, "test")
  yield* ModelsDevPlugin.effect(host)
})

describe("MilkmanPlugin", () => {
  it.live("registers the MilkMan provider, smart-router models, API key, and MILKMAN_API_KEY", () =>
    Effect.acquireUseRelease(
      Effect.sync(() => Bun.serve({ port: 0, fetch: () => Response.json({ object: "list", data: [] }) })),
      (server) =>
        Effect.gen(function* () {
          expect(MilkmanPlugin.id).toBe("opencode.provider.milkman")
          expect(ProviderPlugins.map((item) => item.id)).toContain("opencode.provider.milkman")
          yield* addPlugin(`${server.url.origin}/v1`)
          const providers = yield* Provider.Service
          const integrations = yield* Integration.Service
          expect(yield* providers.get(providerID)).toMatchObject({
            id: providerID,
            name: "MilkMan AI",
            activation: "enabled",
            package: "@opencode/ai/providers/openai-compatible",
            integrationID,
            settings: { baseURL: `${server.url.origin}/v1`, provider: "milkman" },
          })
          expect((yield* providers.available()).map((provider) => provider.id)).toContain(providerID)
          expect(yield* integrations.get(integrationID)).toMatchObject({
            id: integrationID,
            name: "MilkMan AI",
            methods: [{ type: "key", label: "MilkMan API key" }, { type: "env", names: ["MILKMAN_API_KEY"] }],
          })
        }),
      (server) => Effect.promise(() => server.stop(true)),
    ),
  )

  it.live("uses MILKMAN_BASE_URL for the provider root", () =>
    Effect.acquireUseRelease(
      Effect.sync(() => Bun.serve({ port: 0, fetch: () => Response.json({ object: "list", data: [] }) })),
      (server) =>
        withEnv({ MILKMAN_BASE_URL: `${server.url.origin}/v1/` }, () =>
          Effect.gen(function* () {
            yield* addPlugin()
            const providers = yield* Provider.Service
            expect(yield* providers.get(providerID)).toMatchObject({
              settings: { baseURL: `${server.url.origin}/v1`, provider: "milkman" },
            })
          }),
        ),
      (server) => Effect.promise(() => server.stop(true)),
    ),
  )

  it.live("defaults to OpenRouter openai/gpt-6.3-astra when only OPENROUTER_API_KEY is set", () =>
    withEnv({ MILKMAN_API_KEY: undefined, OPENROUTER_API_KEY: "or-test" }, () =>
      Effect.acquireUseRelease(
        Effect.sync(() => Bun.serve({ port: 0, fetch: () => Response.json({ object: "list", data: [] }) })),
        (server) =>
          Effect.gen(function* () {
            yield* addModelsDev()
            yield* addPlugin(`${server.url.origin}/v1`)
            const models = yield* Model.Service
            expect(yield* models.get(Provider.ID.openrouter, Model.ID.make("openai/gpt-6.3-astra"))).toMatchObject({
              providerID: Provider.ID.openrouter,
              id: "openai/gpt-6.3-astra",
            })
            expect(yield* models.default()).toMatchObject({
              providerID: Provider.ID.openrouter,
              id: "openai/gpt-6.3-astra",
            })
          }),
        (server) => Effect.promise(() => server.stop(true)),
      ),
    ),
  )

  it.live("defaults to milkman/auto", () =>
    withEnv({ MILKMAN_API_KEY: "test-key" }, () =>
      Effect.acquireUseRelease(
        Effect.sync(() =>
          Bun.serve({
            port: 0,
            fetch: () => Response.json({ object: "list", data: [] }),
          }),
        ),
        (server) =>
          Effect.gen(function* () {
            yield* addPlugin(`${server.url.origin}/v1`)
            const models = yield* Model.Service
            const providers = yield* Provider.Service
            expect((yield* providers.available()).map((provider) => provider.id)).toContain(providerID)
            for (const id of routerIDs) {
              expect(yield* models.get(providerID, Model.ID.make(id))).toMatchObject({ id, providerID })
            }
            expect(yield* models.default()).toMatchObject({ providerID, id: "auto" })
          }),
        (server) => Effect.promise(() => server.stop(true)),
      ),
    ),
  )

  it.live("discovers /v1/models with the API key and keeps the smart-router models", () =>
    withEnv({ MILKMAN_API_KEY: "test-key" }, () =>
      Effect.acquireUseRelease(
        Effect.sync(() => {
          const headers: string[] = []
          return {
            headers,
            server: Bun.serve({
              port: 0,
              fetch: (request) => {
                headers.push(request.headers.get("authorization") ?? "")
                return Response.json({
                  object: "list",
                  data: [
                    { id: "zeta", context_length: 32_000 },
                    { id: "" },
                    { id: "alpha", max_model_len: 8_192, pricing: { prompt: "0.000002", completion: "0.000008" } },
                    { id: "auto", context_length: 128_000 },
                    { name: "missing-id" },
                  ],
                })
              },
            }),
          }
        }),
        ({ headers, server }) =>
          Effect.gen(function* () {
            const models = yield* Model.Service
            const providers = yield* Provider.Service
            yield* addPlugin(`${server.url.origin}/v1`)
            const alpha = yield* eventually(models.get(providerID, Model.ID.make("alpha")), (item) => item !== undefined)
            expect(alpha).toMatchObject({
              name: "alpha",
              capabilities: { tools: true, input: ["text", "image"], output: ["text"] },
              limit: { context: 8_192, output: 32_000 },
              cost: [{ input: 2, output: 8, cache: { read: 0, write: 0 } }],
            })
            expect(yield* models.get(providerID, Model.ID.make("zeta"))).toMatchObject({
              limit: { context: 32_000 },
            })
            expect(yield* models.get(providerID, Model.ID.make("auto"))).toMatchObject({
              name: "MilkMan Auto",
              limit: { context: 128_000 },
            })
            for (const id of routerIDs) {
              expect(yield* models.get(providerID, Model.ID.make(id))).toMatchObject({ id, providerID })
            }
            expect((yield* providers.available()).map((provider) => provider.id)).toContain(providerID)
            expect(headers.some((header) => header === "Bearer test-key")).toBe(true)
          }),
        ({ server }) => Effect.promise(() => server.stop(true)),
      ),
    ),
  )

  it.live("loads public /v1/models prices when no API key is set", () =>
    Effect.acquireUseRelease(
      Effect.sync(() =>
        Bun.serve({
          port: 0,
          fetch: (request) => {
            expect(request.headers.get("authorization")).toBeNull()
            return Response.json({
              object: "list",
              data: [{ id: "milkman/auto", name: "MilkMan Auto", pricing: { prompt: "0.0000092", completion: "0.000046" } }],
            })
          },
        }),
      ),
      (server) =>
        Effect.gen(function* () {
          const models = yield* Model.Service
          yield* addPlugin(`${server.url.origin}/v1`)
          const auto = yield* eventually(models.get(providerID, Model.ID.make("auto")), (item) => (item?.cost.length ?? 0) > 0)
          expect(auto).toMatchObject({
            name: "MilkMan Auto",
            cost: [{ input: 9.2, output: 46, cache: { read: 0, write: 0 } }],
          })
        }),
      (server) => Effect.promise(() => server.stop(true)),
    ),
  )
})
