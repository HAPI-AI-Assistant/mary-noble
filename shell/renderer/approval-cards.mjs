export function approvalActionability(request) {
  if (!request || typeof request !== "object") return { actionable: false, reason: "invalid approval request" };
  if (request.tier === "T3") {
    return { actionable: false, reason: "use the approver panel or Telegram", summonOnly: true };
  }
  const channels = Array.isArray(request.channels_allowed) ? request.channels_allowed : [];
  if (!channels.includes("hud")) return { actionable: false, reason: "HUD decisions are not allowed for this request" };
  if (request.tier !== "T1" && request.tier !== "T2") return { actionable: false, reason: `unsupported tier ${request.tier}` };
  return { actionable: true, reason: "" };
}

export function approvalCardModel(request) {
  const action = approvalActionability(request);
  return {
    id: request.id,
    tier: request.tier,
    summaryPlain: request.summary_plain || "",
    facts: Array.isArray(request.facts) ? request.facts.map((f) => ({ ...f })) : [],
    risks: Array.isArray(request.risks) ? request.risks.map((r) => ({ ...r })) : [],
    undoHint: request.undo_hint || "",
    marySays: request.mary_says || "",
    highAttention: Boolean(request.high_attention),
    actionable: action.actionable,
    summonOnly: Boolean(action.summonOnly),
    unavailableReason: action.reason,
  };
}
