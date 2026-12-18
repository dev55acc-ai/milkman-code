import { Integration } from "@opencode/core/integration"
import { Model } from "@opencode/core/model"
import { Plugin } from "@opencode/core/plugin"
import { PluginHost } from "@opencode/core/plugin/host"
import { ProviderPlugins } from "@opencode/core/plugin/provider"
import { baseURL, make, MilkmanPlugin } from "@opencode/core/plugin/provider/milkman"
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

const addPlugin = Effect.fn(function* (origin?: string) {
  const plugin = yield* Plugin.Service
  const host = yield* PluginHost.make(plugin, "test")
  yield* make(origin).effect(host)
})

describe("MilkmanPlugin", () => {
  it.effect("registers the MilkMan provider, API key, and MILKMAN_API_KEY", () =>
    Effect.gen(function* () {
      expect(MilkmanPlugin.id).toBe("opencode.provider.milkman")
      expect(ProviderPlugins.map((item) => item.id)).toContain("opencode.provider.milkman")
      yield* addPlugin()
      const providers = yield* Provider.Service
      const integrations = yield* Integration.Service
      expect(yield* providers.get(providerID)).toMatchObject({
        id: providerID,
        name: "MilkMan",
        activation: "auto",
        package: "@opencode/ai/providers/openai-compatible",
        integrationID,
        settings: { baseURL, provider: "milkman" },
      })
      expect((yield* providers.available()).map((provider) => provider.id)).not.toContain(providerID)
      expect(yield* integrations.get(integrationID)).toMatchObject({
        id: integrationID,
        name: "MilkMan",
        methods: [{ type: "key", label: "MilkMan API key" }, { type: "env", names: ["MILKMAN_API_KEY"] }],
      })
    }),
  )

  it.live("discovers /v1/models with the API key and replaces the fallback models", () =>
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
                    { id: "alpha", max_model_len: 8_192 },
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
            })
            expect(yield* models.get(providerID, Model.ID.make("zeta"))).toMatchObject({
              limit: { context: 32_000 },
            })
            expect(yield* models.get(providerID, Model.ID.make("milkman"))).toBeUndefined()
            expect((yield* providers.available()).map((provider) => provider.id)).toContain(providerID)
            expect(headers.some((header) => header === "Bearer test-key")).toBe(true)
          }),
        ({ server }) => Effect.promise(() => server.stop(true)),
      ),
    ),
  )
})
