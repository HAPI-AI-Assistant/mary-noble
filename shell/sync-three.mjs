// postinstall: copy the three.js runtime subset the uplink avatar needs into
// renderer/vendor/three (gitignored — the bus static root is confined to
// shell/renderer, so node_modules cannot be served directly).
import { cpSync, mkdirSync } from "node:fs";

mkdirSync("renderer/vendor/three/build", { recursive: true });
for (const f of ["three.module.js", "three.core.js"]) {
  cpSync(`node_modules/three/build/${f}`, `renderer/vendor/three/build/${f}`);
}
cpSync("node_modules/three/examples/jsm", "renderer/vendor/three/examples/jsm", { recursive: true });
console.log("[sync-three] vendored three.js into renderer/vendor/three");
