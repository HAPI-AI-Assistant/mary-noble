// TalkingHead 3D avatar integration for the Mary Noble uplink (P1.3+).
// Falls back to null on any failure — the wireframe canvas stays as backup.
import { TalkingHead } from "talkinghead";

export async function initAvatar3D({ compact }) {
  const node = document.getElementById("avatar3d");
  if (!node) return null;
  try {
    const head = new TalkingHead(node, {
      ttsEndpoint: null,
      lipsyncModules: ["en"],
      cameraView: compact ? "head" : "upper",
      mixerGainSpeech: 3,
    });
    await head.showAvatar({
      url: "./assets/avatar.glb",
      body: "F",
      avatarMood: "neutral",
      lipsyncLang: "en",
    });
    head.setLighting?.({
      lightAmbientColor: 0x1a3a4a,
      lightAmbientIntensity: 1.6,
      lightDirectColor: 0x00f3ff,
      lightDirectIntensity: 18,
      lightSpotColor: 0x00f3ff,
      lightSpotIntensity: 35,
      lightSpotDispersion: 1.4,
    });
    node.classList.add("live");
    let gazeTimer = null;
    const controller = {
      setMood(m) {
        try { head.setMood(m); } catch { /* mood list is open-ended */ }
      },
      setCompact(isCompact) {
        try { head.setView(isCompact ? "head" : "upper"); } catch { /* view switch best-effort */ }
      },
      lookAt(point, canvasNode) {
        if (!point || gazeTimer) return;
        gazeTimer = setTimeout(() => { gazeTimer = null; }, 150);
        try {
          const rect = node.getBoundingClientRect();
          const x = (point.x - rect.left) * 0.5 + rect.width * 0.25;
          const y = (point.y - rect.top) * 0.6 + rect.height * 0.2;
          head.lookAt(x, y, 400);
        } catch { /* gaze is cosmetic */ }
      },
    };
    return controller;
  } catch (err) {
    console.warn("[avatar3d] falling back to wireframe:", err);
    return null;
  }
}
