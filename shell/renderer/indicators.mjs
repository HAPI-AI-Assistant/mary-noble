export function initialIndicatorState() {
  return {
    senses: "unknown",
    sensesPausedByDenylist: false,
    senseDetail: "",
    mic: "off",
    micMutedByCallApp: false,
    brain: "unknown",
    model: "unknown",
    safeMode: false,
    degraded: [],
    status: "idle",
  };
}

export function reduceIndicatorState(state, event) {
  const next = { ...state, degraded: [...state.degraded] };
  const data = event?.data || {};
  switch (event?.topic) {
    case "system.hello": {
      const route = data.route || {};
      next.brain = route.brain || next.brain;
      const routedModel = route.brain === "cloud" ? route.cloud_model : route.local_model;
      next.model = routedModel && routedModel !== "none" ? routedModel : next.model;
      if (data.voice?.mic) next.mic = data.voice.mic;
      if (typeof data.safe_mode === "boolean") next.safeMode = data.safe_mode;
      return next;
    }
    case "sense.indicator": {
      const senses = typeof data.senses === "string" ? data.senses : data.state || "unknown";
      next.senses = senses;
      next.sensesPausedByDenylist = Boolean(data.denylist_hit || data.paused_by_denylist || senses === "paused");
      next.senseDetail = data.app || data.reason || "";
      return next;
    }
    case "voice.mic": {
      const mic = data.state || data.mic || "off";
      next.mic = mic;
      next.micMutedByCallApp = mic === "muted" || mic === "muted(call-app)" || data.reason === "call-app" || Boolean(data.call_app);
      return next;
    }
    case "system.health": {
      next.safeMode = Boolean(data.safe_mode);
      next.degraded = [];
      for (const [name, component] of Object.entries(data.components || {})) {
        if (component?.state === "degraded" || component?.state === "down") {
          next.degraded.push(`${name}: ${component.reason || component.state}`);
        }
      }
      return next;
    }
    case "status.state":
      next.status = data.state || next.status;
      return next;
    case "turn.started":
      if (data.model) next.model = data.model;
      if (data.route) next.brain = data.route;
      return next;
    default:
      return next;
  }
}
