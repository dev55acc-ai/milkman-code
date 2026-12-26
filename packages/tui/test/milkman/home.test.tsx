import { expect, test } from "bun:test"
import { createAppFixture } from "../fixture/app"
import { json } from "../fixture/tui-client"
import { CONNECT_HINT } from "../../src/routes/home"
import { phosphorLines } from "../../src/phosphor/computer"

const location = {
  directory: "/tmp/opencode/packages/tui",
  project: { id: "project", directory: "/tmp/opencode", canonical: "/tmp/opencode" },
}

test("home shows the orbit, connect hint, and no simulated transcript", async () => {
  await using setup = await createAppFixture({
    width: 140,
    height: 44,
    config: { animations: false },
    fetch: async (url) => {
      if (url.pathname === "/api/agent")
        return json({ location, data: [{ id: "build", mode: "primary", hidden: false, permissions: [] }] })
      if (url.pathname === "/api/provider") return json({ location, data: [{ id: "milkman", name: "MilkMan AI" }] })
      if (url.pathname === "/api/model")
        return json({
          location,
          data: [{ id: "auto", providerID: "milkman", name: "MilkMan Auto", variants: [] }],
        })
      if (url.pathname === "/api/integration")
        return json({
          location,
          data: [
            { id: "milkman", name: "MilkMan AI", methods: [{ type: "key", label: "API key" }], connections: [] },
            { id: "openrouter", name: "OpenRouter", methods: [{ type: "key", label: "API key" }], connections: [] },
          ],
        })
      return undefined
    },
  })

  await setup.ready
  await setup.waitForFrame((frame) => frame.includes("Ask for a change, or type /") && frame.includes("/connect"))
  const frame = setup.captureCharFrame()
  expect(frame).toContain(CONNECT_HINT)
  expect(frame).toContain("milkman-code")
  expect(frame).toContain("fallback:")
  expect(frame).not.toContain("Preview, replies are simulated")
  expect(frame).not.toContain("Rotate the refresh token")
  expect(frame).not.toMatch(/[0-9a-f]{8,}/)
  expect(phosphorLines(0, false).some((line) => frame.includes(line.trim()) && line.trim().length > 0)).toBe(true)

  await setup.mockInput.typeText("/connect")
  setup.mockInput.pressEnter()
  await setup.waitForFrame((next) => next.includes("MilkMan AI") && next.includes("OpenRouter"))
  const connect = setup.captureCharFrame()
  expect(connect.indexOf("MilkMan AI")).toBeLessThan(connect.indexOf("OpenRouter"))
  expect(connect).not.toContain(phosphorLines(0, false)[3]!.trim())
})
