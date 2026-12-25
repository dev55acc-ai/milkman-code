import { afterEach, expect, test } from "bun:test"
import {
  activeProvider,
  chatRequest,
  fetchCredits,
  routeLabel,
  setRoute,
  toggleFallback,
} from "../../src/milkman/router"

const keys = ["MILKMAN_API_KEY", "OPENROUTER_API_KEY", "MILKMAN_BASE_URL"] as const
const previous = Object.fromEntries(keys.map((key) => [key, process.env[key]]))

afterEach(() => {
  for (const key of keys) {
    if (previous[key] === undefined) delete process.env[key]
    else process.env[key] = previous[key]
  }
  setRoute({ auto: true, fallback: true })
})

test("formats an OpenAI-compatible chat request", () => {
  expect(
    chatRequest({
      baseURL: "https://milkmaninc.com/api/v1/",
      apiKey: "mm_live_test",
      model: "milkman/auto",
      messages: [{ role: "user", content: "Hello" }],
    }),
  ).toEqual({
    url: "https://milkmaninc.com/api/v1/chat/completions",
    headers: {
      Authorization: "Bearer mm_live_test",
      "Content-Type": "application/json",
    },
    body: {
      model: "milkman/auto",
      messages: [{ role: "user", content: "Hello" }],
    },
  })
})

test("labels the live route and toggles fallback", () => {
  expect(routeLabel("milkman/auto")).toBe("auto → gpt-6.3-astra")
  expect(toggleFallback().fallback).toBe(false)
  setRoute({ auto: false })
  expect(routeLabel("openai/gpt-6.3-astra", false)).toBe("model gpt-6.3-astra")
})

test("uses OpenRouter when MilkMan has no key and fallback is on", () => {
  delete process.env.MILKMAN_API_KEY
  process.env.OPENROUTER_API_KEY = "or-test"
  expect(activeProvider()).toBe("openrouter")
  setRoute({ fallback: false })
  expect(activeProvider()).toBe("milkman")
})

test("reports unconfigured and BYOK credit status without a MilkMan key", async () => {
  delete process.env.MILKMAN_API_KEY
  delete process.env.OPENROUTER_API_KEY
  expect(await fetchCredits()).toMatchObject({ kind: "unconfigured" })
  process.env.OPENROUTER_API_KEY = "or-test"
  expect(await fetchCredits()).toMatchObject({ kind: "byok" })
})

test("reads a live MilkMan balance from /me", async () => {
  process.env.MILKMAN_API_KEY = "mm_live_test"
  process.env.MILKMAN_BASE_URL = "https://milkman.example/v1"
  const status = await fetchCredits(async (url, init) => {
    expect(String(url)).toBe("https://milkman.example/v1/me")
    expect(new Headers(init?.headers).get("authorization")).toBe("Bearer mm_live_test")
    return Response.json({ balance: 24.1 })
  })
  expect(status).toEqual({ kind: "balance", balance: 24.1, currency: "USD" })
})
