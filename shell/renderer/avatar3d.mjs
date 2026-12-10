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
      mixerGainSpeech: 0, // sound belongs to the PlaybackController <audio>; this channel is viseme-only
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
    async function speak(item) {
      // Sound plays through the PlaybackController's <audio> element; this channel
      // only drives the viseme animation on the same word timeline — the head's own
      // speech gain is 0 at init, so nothing double-plays.
      try {
        const bytes = Uint8Array.from(atob(item.wav_b64), (c) => c.charCodeAt(0));
        const audio = await head.audioCtx.decodeAudioData(bytes.buffer.slice(0));
        head.speakAudio({
          audio,
          words: item.words || [],
          wtimes: item.wtimes || [],
          wdurations: item.wdurations || [],
        });
      } catch (err) {
        console.warn("[avatar3d] speak failed:", err);
      }
    }
    function stopSpeaking() {
      try { head.stopSpeaking(); } catch { /* best-effort */ }
    }
    let gazeTimer = null;
    const controller = {
      setMood(m) {
        try { head.setMood(m); } catch { /* mood list is open-ended */ }
      },
      speak,
      stopSpeaking,
      setCompact(isCompact) {
        try { head.setView(isCompact ? "head" : "upper"); } catch { /* view switch best-effort */ }
      },
      lookAt(point, canvasNode) {
        if (!point || gazeTimer) return;
        gazeTimer = setTimeout(() => { gazeTimer = null; }, 150);
        try {
          const rect = node.getBoundingClientRect();
          const cx = rect.width / 2;
          const cy = rect.height * 0.45;
          const x = cx + (point.x - rect.left - cx) * 0.45;
          const y = cy + (point.y - rect.top - cy) * 0.45;
          head.lookAt(Math.max(0, Math.min(rect.width, x)), Math.max(0, Math.min(rect.height, y)), 400);
        } catch { /* gaze is cosmetic */ }
      },
    };
    return controller;
  } catch (err) {
    console.warn("[avatar3d] falling back to wireframe:", err);
    return null;
  }
}
