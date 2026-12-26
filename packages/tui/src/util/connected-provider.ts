import type { IntegrationInfo, ModelInfo, ProviderInfo } from "@opencode/client"

// Any stored or detected connection, or a listed provider with models beyond the always-on catalogs
// (OpenCode and MilkMan), such as one declared only in config. MilkMan lists router models before a
// key exists, so those models alone do not count as connected.
export function hasConnectedProvider(input: {
  integrations: readonly Pick<IntegrationInfo, "connections">[]
  providers: readonly Pick<ProviderInfo, "id">[]
  models: readonly Pick<ModelInfo, "providerID" | "status">[]
}) {
  if (input.integrations.some((integration) => integration.connections.length > 0)) return true
  const providers = new Set(input.providers.map((provider) => provider.id))
  return input.models.some(
    (model) =>
      model.providerID !== "opencode" &&
      model.providerID !== "milkman" &&
      model.status !== "deprecated" &&
      providers.has(model.providerID),
  )
}
