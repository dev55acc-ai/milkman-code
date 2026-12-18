import path from "node:path"
import { productHost, productName, productURL } from "@opencode/util/brand"

export { productHost, productName, productURL }

declare const OPENCODE_CLI_NAME: string | undefined

/** The command name this process was started as: `milkman` or `opencode`. */
export function cliName() {
  const fromEnv = process.env.MILKMAN_CLI_NAME
  if (fromEnv === "milkman" || fromEnv === "opencode") return fromEnv
  const invoked = path.basename(process.execPath, path.extname(process.execPath)).toLowerCase()
  if (invoked === "milkman" || invoked === "opencode") return invoked
  if (typeof OPENCODE_CLI_NAME === "string" && OPENCODE_CLI_NAME.length > 0) return OPENCODE_CLI_NAME
  return "opencode"
}

/**
 * `milkman auth login` with no target connects the built-in MilkMan provider.
 * A URL still goes through `/.well-known/opencode`.
 */
export function defaultAuthTarget(name: string, target?: string) {
  if (target) return target
  if (name === "milkman") return "milkman"
  return undefined
}
