import { describe, expect, test } from "bun:test"
import { cliName, defaultAuthTarget, productName, productURL } from "../src/brand"

describe("MilkMan Code branding", () => {
  test("names the product and keeps both CLI entry points", () => {
    expect(productName).toBe("MilkMan Code")
    expect(productURL).toBe("https://milkmaninc.com")
    const previous = process.env.MILKMAN_CLI_NAME
    process.env.MILKMAN_CLI_NAME = "milkman"
    expect(cliName()).toBe("milkman")
    process.env.MILKMAN_CLI_NAME = "opencode"
    expect(cliName()).toBe("opencode")
    if (previous === undefined) delete process.env.MILKMAN_CLI_NAME
    else process.env.MILKMAN_CLI_NAME = previous
  })

  test("milkman auth login connects MilkMan unless a well-known URL is passed", () => {
    expect(defaultAuthTarget("milkman", undefined)).toBe("milkman")
    expect(defaultAuthTarget("milkman", "https://milkmaninc.com")).toBe("https://milkmaninc.com")
    expect(defaultAuthTarget("opencode", undefined)).toBeUndefined()
    expect(defaultAuthTarget("opencode", "https://milkmaninc.com")).toBe("https://milkmaninc.com")
  })
})
