import { useLocal } from "../context/local"
import { milkmanKey, openrouterKey, routeState, setRoute } from "../milkman/router"
import { DialogSelect } from "../ui/dialog-select"
import { useDialog } from "../ui/dialog"
import { useToast } from "../ui/toast"

export function DialogRoute() {
  const dialog = useDialog()
  const local = useLocal()
  const toast = useToast()
  const route = routeState()

  return (
    <DialogSelect
      title="Route"
      skipFilter
      current={route.auto ? "auto" : route.fallback ? "fallback-on" : "fallback-off"}
      options={[
        {
          title: route.auto ? "Auto  on" : "Auto  off",
          value: "auto",
          description: "Send each prompt through the MilkMan router.",
        },
        {
          title: route.fallback ? "Fallback  on" : "Fallback  off",
          value: route.fallback ? "fallback-on" : "fallback-off",
          description: "When MilkMan has no key, OPENROUTER_API_KEY runs the request.",
        },
      ]}
      onSelect={(option) => {
        if (option.value === "auto") {
          const next = setRoute({ auto: !routeState().auto })
          if (next.auto && (milkmanKey() || !openrouterKey())) {
            local.model.set({ providerID: "milkman", modelID: "auto" }, { recent: true })
          }
          if (next.auto && !milkmanKey() && openrouterKey() && routeState().fallback) {
            local.model.set({ providerID: "openrouter", modelID: "openai/gpt-6.3-astra" }, { recent: true })
          }
          toast.show({ message: next.auto ? "Routing set to auto." : "Auto routing is off.", variant: "info" })
          dialog.clear()
          return
        }
        const next = setRoute({ fallback: !routeState().fallback })
        if (!milkmanKey() && next.fallback && openrouterKey()) {
          local.model.set({ providerID: "openrouter", modelID: "openai/gpt-6.3-astra" }, { recent: true })
        }
        toast.show({
          message: next.fallback ? "Fallback is on." : "Fallback is off.",
          variant: "info",
        })
        dialog.clear()
      }}
    />
  )
}
