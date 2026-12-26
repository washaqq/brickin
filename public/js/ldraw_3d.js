/**
 * Zero-dependency, offline-first WebGL 1.0 (with 2D <canvas> fallback) 3D LDraw previewer.
 * Coordinate system: LDraw uses -Y as UP, +X as right, +Z into screen.
 */

const IDENTITY_ROT = [1, 0, 0, 0, 1, 0, 0, 0, 1];
const ZERO_POS = [0, 0, 0];

const AVAILABILITY_COLORS = {
  ok: "#22c55e",
  partial: "#f59e0b",
  missing: "#ef4444",
};
const AVAILABILITY_FALLBACK = "#94a3b8";

const LIGHT_DIR = normalizeVec3([0.45, -0.78, -0.43]);

function normalizeVec3(v) {
  const len = Math.hypot(v[0], v[1], v[2]);
  if (!len || !Number.isFinite(len)) {
    return [0, -1, 0];
  }
  return [v[0] / len, v[1] / len, v[2] / len];
}

function dotVec3(a, b) {
  return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}

function crossVec3(a, b) {
  return [
    a[1] * b[2] - a[2] * b[1],
    a[2] * b[0] - a[0] * b[2],
    a[0] * b[1] - a[1] * b[0],
  ];
}

function det3x3(rot) {
  const [a, b, c, d, e, f, g, h, i] = rot;
  return a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g);
}

function parseHexRgb(hex) {
  if (typeof hex !== "string") {
    return [148, 163, 184];
  }
  const clean = hex.trim().replace(/^#/, "");
  if (clean.length === 3) {
    const r = parseInt(clean[0] + clean[0], 16);
    const g = parseInt(clean[1] + clean[1], 16);
    const b = parseInt(clean[2] + clean[2], 16);
    if (Number.isFinite(r) && Number.isFinite(g) && Number.isFinite(b)) {
      return [r, g, b];
    }
  } else if (clean.length === 6) {
    const r = parseInt(clean.slice(0, 2), 16);
    const g = parseInt(clean.slice(2, 4), 16);
    const b = parseInt(clean.slice(4, 6), 16);
    if (Number.isFinite(r) && Number.isFinite(g) && Number.isFinite(b)) {
      return [r, g, b];
    }
  }
  return [148, 163, 184];
}

function shadeHexColor(hex, intensity) {
  const [r, g, b] = parseHexRgb(hex);
  const k = Math.max(0.2, Math.min(1.15, intensity));
  const sr = Math.min(255, Math.round(r * k));
  const sg = Math.min(255, Math.round(g * k));
  const sb = Math.min(255, Math.round(b * k));
  return `rgb(${sr}, ${sg}, ${sb})`;
}

/**
 * Transform a local 3D point by LDraw translation and 3x3 row-major rotation matrix.
 * @param {number[]} p - [x, y, z]
 * @param {number[]} [pos=[0,0,0]] - [tx, ty, tz]
 * @param {number[]} [rot=[1,0,0,0,1,0,0,0,1]] - 3x3 row-major matrix
 * @returns {number[]} [rx, ry, rz]
 */
export function transformPoint(p, pos = ZERO_POS, rot = IDENTITY_ROT) {
  const px = p[0];
  const py = p[1];
  const pz = p[2];
  const t = pos || ZERO_POS;
  const r = rot && rot.length === 9 ? rot : IDENTITY_ROT;
  return [
    r[0] * px + r[1] * py + r[2] * pz + (t[0] || 0),
    r[3] * px + r[4] * py + r[5] * pz + (t[1] || 0),
    r[6] * px + r[7] * py + r[8] * pz + (t[2] || 0),
  ];
}

/**
 * Project a world-space point into 2D canvas coordinates.
 * LDraw -Y is UP, so smaller world Y projects to smaller screen Y when pitch >= 0.
 * @param {number[]} p - [x, y, z]
 * @param {{ yaw: number, pitch: number, distance: number, target: number[] }} camera
 * @param {number} width - canvas CSS width
 * @param {number} height - canvas CSS height
 * @returns {{ x: number, y: number, z: number, scale: number }}
 */
export function projectPoint(p, camera, width, height) {
  const target = (camera && camera.target) || ZERO_POS;
  const yaw = (camera && camera.yaw) || 0;
  const pitch = (camera && camera.pitch) || 0;
  const distance = Math.max(1, (camera && camera.distance) || 100);

  const dx = p[0] - (target[0] || 0);
  const dy = p[1] - (target[1] || 0);
  const dz = p[2] - (target[2] || 0);

  const cosY = Math.cos(yaw);
  const sinY = Math.sin(yaw);
  const x1 = dx * cosY - dz * sinY;
  const z1 = dx * sinY + dz * cosY;
  const y1 = dy;

  const cosP = Math.cos(pitch);
  const sinP = Math.sin(pitch);
  const y2 = y1 * cosP - z1 * sinP;
  const z2 = y1 * sinP + z1 * cosP;

  const camZ = distance + z2;
  const safeZ = camZ > 1 ? camZ : 1;
  const minDim = Math.max(1, Math.min(width || 1, height || 1));
  const fovScale = minDim * 0.95;
  const scale = fovScale / safeZ;

  return {
    x: (width || 0) * 0.5 + x1 * scale,
    y: (height || 0) * 0.5 + y2 * scale,
    z: camZ,
    scale,
  };
}

/**
 * Build world-space box faces (and optional lightweight stud caps) for an LDraw instance.
 * @param {object} inst
 * @returns {Array<{ verts: number[][], normal: number[], hex: string, alpha: number, status: string, step: number, isStud: boolean }>}
 */
export function buildBoxFaces(inst) {
  const pos = (inst && inst.pos) || ZERO_POS;
  const rot = (inst && inst.rot) || IDENTITY_ROT;
  const dims = (inst && inst.dims) || [20, 24, 20];
  const hex = (inst && inst.hex) || "#94a3b8";
  const alpha = inst && typeof inst.alpha === "number" ? inst.alpha : 1;
  const status = (inst && inst.status) || "unknown";
  const step = inst && typeof inst.step === "number" ? inst.step : 1;
  const hasStuds = Boolean(inst && inst.studs);

  const w = Math.max(1, dims[0] || 20);
  const h = Math.max(1, dims[1] || 24);
  const d = Math.max(1, dims[2] || 20);
  const hw = w * 0.5;
  const hd = d * 0.5;

  const nx = Math.max(1, Math.round(w / 20));
  const nz = Math.max(1, Math.round(d / 20));
  const useDetail = w >= 16 && d >= 16 && nx * nz <= 32;
  const useHollow = useDetail && h >= 8;

  // Official LDraw brick origin: top center at y = 0, body extends downward to y = +h.
  const localFaces = [
    {
      normal: [0, -1, 0],
      verts: [[-hw, 0, -hd], [hw, 0, -hd], [hw, 0, hd], [-hw, 0, hd]],
      isInner: false,
      shadeMul: 1,
    },
    {
      normal: [0, 0, 1],
      verts: [[-hw, 0, hd], [hw, 0, hd], [hw, h, hd], [-hw, h, hd]],
      isInner: false,
      shadeMul: 1,
    },
    {
      normal: [0, 0, -1],
      verts: [[hw, 0, -hd], [-hw, 0, -hd], [-hw, h, -hd], [hw, h, -hd]],
      isInner: false,
      shadeMul: 1,
    },
    {
      normal: [1, 0, 0],
      verts: [[hw, 0, hd], [hw, 0, -hd], [hw, h, -hd], [hw, h, hd]],
      isInner: false,
      shadeMul: 1,
    },
    {
      normal: [-1, 0, 0],
      verts: [[-hw, 0, -hd], [-hw, 0, hd], [-hw, h, hd], [-hw, h, -hd]],
      isInner: false,
      shadeMul: 1,
    },
  ];

  if (!useHollow) {
    localFaces.push({
      normal: [0, 1, 0],
      verts: [[-hw, h, hd], [hw, h, hd], [hw, h, -hd], [-hw, h, -hd]],
      isInner: false,
      shadeMul: 1,
    });
  } else {
    const wall = Math.min(3.2, w * 0.2, d * 0.2);
    const ihw = hw - wall;
    const ihd = hd - wall;
    const innerTopY = Math.min(3.2, h * 0.35);

    // 4 bottom rim quads at y = +h
    localFaces.push(
      {
        normal: [0, 1, 0],
        verts: [[-hw, h, hd], [hw, h, hd], [hw, h, ihd], [-hw, h, ihd]],
        isInner: false,
        shadeMul: 0.96,
      },
      {
        normal: [0, 1, 0],
        verts: [[-hw, h, -ihd], [hw, h, -ihd], [hw, h, -hd], [-hw, h, -hd]],
        isInner: false,
        shadeMul: 0.96,
      },
      {
        normal: [0, 1, 0],
        verts: [[ihw, h, ihd], [hw, h, ihd], [hw, h, -ihd], [ihw, h, -ihd]],
        isInner: false,
        shadeMul: 0.96,
      },
      {
        normal: [0, 1, 0],
        verts: [[-hw, h, ihd], [-ihw, h, ihd], [-ihw, h, -ihd], [-hw, h, -ihd]],
        isInner: false,
        shadeMul: 0.96,
      }
    );

    // 4 inward-facing inner cavity walls from y = innerTopY down to y = +h
    localFaces.push(
      {
        normal: [0, 0, -1],
        verts: [[ihw, innerTopY, ihd], [-ihw, innerTopY, ihd], [-ihw, h, ihd], [ihw, h, ihd]],
        isInner: true,
        shadeMul: 0.78,
      },
      {
        normal: [0, 0, 1],
        verts: [[-ihw, innerTopY, -ihd], [ihw, innerTopY, -ihd], [ihw, h, -ihd], [-ihw, h, -ihd]],
        isInner: true,
        shadeMul: 0.78,
      },
      {
        normal: [-1, 0, 0],
        verts: [[ihw, innerTopY, -ihd], [ihw, innerTopY, ihd], [ihw, h, ihd], [ihw, h, -ihd]],
        isInner: true,
        shadeMul: 0.78,
      },
      {
        normal: [1, 0, 0],
        verts: [[-ihw, innerTopY, ihd], [-ihw, innerTopY, -ihd], [-ihw, h, -ihd], [-ihw, h, ihd]],
        isInner: true,
        shadeMul: 0.78,
      }
    );

    // 1 inner ceiling quad at y = innerTopY
    localFaces.push({
      normal: [0, 1, 0],
      verts: [[-ihw, innerTopY, ihd], [ihw, innerTopY, ihd], [ihw, innerTopY, -ihd], [-ihw, innerTopY, -ihd]],
      isInner: true,
      shadeMul: 0.68,
    });

    // Underside anti-stud tubes / inner pins
    if (ihw > 3.5 && ihd > 3.5) {
      const tubeSides = 8;
      const stepX = w / nx;
      const stepZ = d / nz;

      if (nx >= 2 && nz >= 2) {
        const outerR = Math.min(6.2, ihw - 1, ihd - 1);
        const innerR = outerR * 0.68;
        for (let ix = 0; ix < nx - 1; ix += 1) {
          const cx = -hw + (ix + 1) * stepX;
          for (let iz = 0; iz < nz - 1; iz += 1) {
            const cz = -hd + (iz + 1) * stepZ;
            const outerTop = [];
            const outerBot = [];
            const innerTop = [];
            const innerBot = [];
            for (let s = 0; s < tubeSides; s += 1) {
              const ang = (s / tubeSides) * Math.PI * 2;
              const cosA = Math.cos(ang);
              const sinA = Math.sin(ang);
              outerTop.push([cx + cosA * outerR, innerTopY, cz + sinA * outerR]);
              outerBot.push([cx + cosA * outerR, h, cz + sinA * outerR]);
              innerTop.push([cx + cosA * innerR, innerTopY, cz + sinA * innerR]);
              innerBot.push([cx + cosA * innerR, h, cz + sinA * innerR]);
            }

            for (let s = 0; s < tubeSides; s += 1) {
              const next = (s + 1) % tubeSides;
              const midAng = ((s + 0.5) / tubeSides) * Math.PI * 2;
              const cosM = Math.cos(midAng);
              const sinM = Math.sin(midAng);

              // Outer side quad (outward normal)
              localFaces.push({
                normal: [cosM, 0, sinM],
                verts: [outerTop[next], outerTop[s], outerBot[s], outerBot[next]],
                isInner: true,
                shadeMul: 0.84,
              });

              // Annular bottom ring quad at y = +h (normal [0, 1, 0])
              localFaces.push({
                normal: [0, 1, 0],
                verts: [outerBot[s], innerBot[s], innerBot[next], outerBot[next]],
                isInner: true,
                shadeMul: 0.84,
              });

              // Inward inner-bore quad (inward normal)
              localFaces.push({
                normal: [-cosM, 0, -sinM],
                verts: [innerTop[s], innerTop[next], innerBot[next], innerBot[s]],
                isInner: true,
                shadeMul: 0.62,
              });
            }
          }
        }
      } else if (nx >= 2 && nz === 1) {
        const pinR = Math.min(3.0, ihd - 0.8);
        for (let ix = 0; ix < nx - 1; ix += 1) {
          const cx = -hw + (ix + 1) * stepX;
          const cz = 0;
          const topVerts = [];
          const botVerts = [];
          for (let s = 0; s < tubeSides; s += 1) {
            const ang = (s / tubeSides) * Math.PI * 2;
            const vx = cx + Math.cos(ang) * pinR;
            const vz = cz + Math.sin(ang) * pinR;
            topVerts.push([vx, innerTopY, vz]);
            botVerts.push([vx, h, vz]);
          }
          for (let s = 0; s < tubeSides; s += 1) {
            const next = (s + 1) % tubeSides;
            const midAng = ((s + 0.5) / tubeSides) * Math.PI * 2;
            localFaces.push({
              normal: [Math.cos(midAng), 0, Math.sin(midAng)],
              verts: [topVerts[next], topVerts[s], botVerts[s], botVerts[next]],
              isInner: true,
              shadeMul: 0.84,
            });
          }
          localFaces.push({
            normal: [0, 1, 0],
            verts: botVerts.slice().reverse(),
            isInner: true,
            shadeMul: 0.84,
          });
        }
      } else if (nz >= 2 && nx === 1) {
        const pinR = Math.min(3.0, ihw - 0.8);
        for (let iz = 0; iz < nz - 1; iz += 1) {
          const cx = 0;
          const cz = -hd + (iz + 1) * stepZ;
          const topVerts = [];
          const botVerts = [];
          for (let s = 0; s < tubeSides; s += 1) {
            const ang = (s / tubeSides) * Math.PI * 2;
            const vx = cx + Math.cos(ang) * pinR;
            const vz = cz + Math.sin(ang) * pinR;
            topVerts.push([vx, innerTopY, vz]);
            botVerts.push([vx, h, vz]);
          }
          for (let s = 0; s < tubeSides; s += 1) {
            const next = (s + 1) % tubeSides;
            const midAng = ((s + 0.5) / tubeSides) * Math.PI * 2;
            localFaces.push({
              normal: [Math.cos(midAng), 0, Math.sin(midAng)],
              verts: [topVerts[next], topVerts[s], botVerts[s], botVerts[next]],
              isInner: true,
              shadeMul: 0.84,
            });
          }
          localFaces.push({
            normal: [0, 1, 0],
            verts: botVerts.slice().reverse(),
            isInner: true,
            shadeMul: 0.84,
          });
        }
      }
    }
  }

  const faces = localFaces.map((f) => ({
    verts: f.verts.map((v) => transformPoint(v, pos, rot)),
    normal: normalizeVec3(transformPoint(f.normal, ZERO_POS, rot)),
    hex,
    alpha,
    status,
    step,
    isStud: false,
    isInner: Boolean(f.isInner),
    shadeMul: f.shadeMul,
  }));

  if (hasStuds && useDetail) {
    const studRadius = 5.5;
    const studTopY = -4;
    const studBotY = 0;
    const topNormal = normalizeVec3(transformPoint([0, -1, 0], ZERO_POS, rot));
    const sides = 10;
    const stepX = w / nx;
    const stepZ = d / nz;

    for (let ix = 0; ix < nx; ix += 1) {
      const cx = -hw + (ix + 0.5) * stepX;
      for (let iz = 0; iz < nz; iz += 1) {
        const cz = -hd + (iz + 0.5) * stepZ;
        const topVerts = [];
        const botVerts = [];
        for (let s = 0; s < sides; s += 1) {
          const ang = (s / sides) * Math.PI * 2;
          const vx = cx + Math.cos(ang) * studRadius;
          const vz = cz + Math.sin(ang) * studRadius;
          topVerts.push(transformPoint([vx, studTopY, vz], pos, rot));
          botVerts.push(transformPoint([vx, studBotY, vz], pos, rot));
        }

        faces.push({
          verts: topVerts,
          normal: topNormal,
          hex,
          alpha,
          status,
          step,
          isStud: true,
          isInner: false,
          shadeMul: 1,
        });

        for (let s = 0; s < sides; s += 1) {
          const next = (s + 1) % sides;
          const midAng = ((s + 0.5) / sides) * Math.PI * 2;
          const sideNormal = normalizeVec3(
            transformPoint([Math.cos(midAng), 0, Math.sin(midAng)], ZERO_POS, rot)
          );
          faces.push({
            verts: [topVerts[next], topVerts[s], botVerts[s], botVerts[next]],
            normal: sideNormal,
            hex,
            alpha,
            status,
            step,
            isStud: true,
            isInner: false,
            shadeMul: 1,
          });
        }
      }
    }
  }

  return faces;
}

/**
 * Compute an isometric-style camera framing the given scene bounds.
 * @param {{ min?: number[], max?: number[], center?: number[], radius?: number }} bounds
 * @returns {{ yaw: number, pitch: number, distance: number, target: number[] }}
 */
export function computeAutoCamera(bounds) {
  const b = bounds || {};
  const center = Array.isArray(b.center) && b.center.length === 3
    ? [Number(b.center[0]) || 0, Number(b.center[1]) || 0, Number(b.center[2]) || 0]
    : [0, 0, 0];
  const rawRadius = Number(b.radius);
  const radius = Number.isFinite(rawRadius) && rawRadius > 0 ? rawRadius : 0;
  const distance = Math.max(80, radius * 2.8);

  return {
    yaw: Math.PI / 4,
    pitch: 0.48,
    distance,
    target: center,
  };
}

function getCameraWorldPos(camera) {
  const t = camera.target || ZERO_POS;
  const cosP = Math.cos(camera.pitch);
  const sinP = Math.sin(camera.pitch);
  const cosY = Math.cos(camera.yaw);
  const sinY = Math.sin(camera.yaw);
  return [
    t[0] - camera.distance * cosP * sinY,
    t[1] - camera.distance * sinP,
    t[2] - camera.distance * cosP * cosY,
  ];
}

function resolveFaceColor(face, colorMode) {
  if (colorMode === "availability") {
    return AVAILABILITY_COLORS[face.status] || AVAILABILITY_FALLBACK;
  }
  return face.hex || AVAILABILITY_FALLBACK;
}

function normalizeColorMode(mode) {
  if (mode === "availability" || mode === "stock") {
    return "availability";
  }
  return "original";
}

function computeLayerBuckets(instances, primitives, stepCount) {
  if (stepCount > 1) {
    return {
      isStepBased: true,
      maxLayers: stepCount,
      instLayer: (inst) => Math.max(1, Math.min(stepCount, Math.round(inst.step || 1))),
      primLayer: (prim) => Math.max(1, Math.min(stepCount, Math.round(prim.step || 1))),
    };
  }

  const getInstY = (inst) => {
    if (Number.isFinite(inst.bottomY)) return inst.bottomY;
    return inst.pos && Number.isFinite(inst.pos[1]) ? inst.pos[1] : 0;
  };
  const getPrimY = (prim) => {
    const verts = prim.verts || [];
    if (!verts.length) return 0;
    let sum = 0;
    for (let i = 0; i < verts.length; i += 1) {
      sum += verts[i][1] || 0;
    }
    return sum / verts.length;
  };

  const allYs = [];
  for (let i = 0; i < instances.length; i += 1) {
    allYs.push(Math.round(getInstY(instances[i])));
  }
  for (let i = 0; i < primitives.length; i += 1) {
    allYs.push(Math.round(getPrimY(primitives[i])));
  }

  if (!allYs.length) {
    return {
      isStepBased: false,
      maxLayers: 1,
      instLayer: () => 1,
      primLayer: () => 1,
    };
  }

  // LDraw -Y is UP, so largest Y is the bottom-most layer (layer 1).
  const uniqueYs = Array.from(new Set(allYs)).sort((a, b) => b - a);
  if (uniqueYs.length <= 8) {
    const layerMap = new Map();
    uniqueYs.forEach((y, idx) => layerMap.set(y, idx + 1));
    const maxLayers = uniqueYs.length;
    return {
      isStepBased: false,
      maxLayers,
      instLayer: (inst) => layerMap.get(Math.round(getInstY(inst))) || 1,
      primLayer: (prim) => layerMap.get(Math.round(getPrimY(prim))) || 1,
    };
  }

  const maxY = uniqueYs[0];
  const minY = uniqueYs[uniqueYs.length - 1];
  const span = Math.max(1, maxY - minY);
  const maxLayers = 8;
  const bucketForY = (y) => 1 + Math.min(7, Math.max(0, Math.floor(((maxY - y) / span) * 8)));

  return {
    isStepBased: false,
    maxLayers,
    instLayer: (inst) => bucketForY(getInstY(inst)),
    primLayer: (prim) => bucketForY(getPrimY(prim)),
  };
}

const WORLD_UP = [0, -1, 0];
const CLEAR_BG_RGB = [15 / 255, 23 / 255, 42 / 255];

const TRI_VERT_SHADER = [
  "attribute vec3 aPos;",
  "attribute vec3 aNormal;",
  "attribute vec4 aColor;",
  "uniform mat4 uMVP;",
  "varying vec3 vNormal;",
  "varying vec4 vColor;",
  "varying vec3 vWorldPos;",
  "void main(void) {",
  "  gl_Position = uMVP * vec4(aPos, 1.0);",
  "  vNormal = aNormal;",
  "  vColor = aColor;",
  "  vWorldPos = aPos;",
  "}",
].join("\n");

const TRI_FRAG_SHADER = [
  "precision mediump float;",
  "uniform vec3 uLightDir;",
  "uniform vec3 uCamPos;",
  "varying vec3 vNormal;",
  "varying vec4 vColor;",
  "varying vec3 vWorldPos;",
  "void main(void) {",
  "  vec3 n = normalize(vNormal);",
  "  vec3 viewDir = normalize(uCamPos - vWorldPos);",
  "  float ndl = abs(dot(n, uLightDir));",
  "  float fill = abs(dot(n, normalize(vec3(-0.55, 0.35, 0.72)))) * 0.24;",
  "  float hemi = clamp(0.5 - 0.5 * n.y, 0.0, 1.0);",
  "  float diffuse = clamp(0.32 + 0.16 * hemi + 0.50 * ndl + fill, 0.22, 1.08);",
  "  vec3 halfVec = normalize(uLightDir + viewDir);",
  "  float spec = pow(max(abs(dot(n, halfVec)), 0.0), 32.0) * 0.14;",
  "  vec3 col = clamp(vColor.rgb * diffuse + vec3(spec), 0.0, 1.0);",
  "  gl_FragColor = vec4(col, vColor.a);",
  "}",
].join("\n");

const LINE_VERT_SHADER = [
  "attribute vec3 aPos;",
  "attribute vec4 aColor;",
  "uniform mat4 uMVP;",
  "varying vec4 vColor;",
  "void main(void) {",
  "  gl_Position = uMVP * vec4(aPos, 1.0);",
  "  vColor = aColor;",
  "}",
].join("\n");

const LINE_FRAG_SHADER = [
  "precision mediump float;",
  "varying vec4 vColor;",
  "void main(void) {",
  "  gl_FragColor = vColor;",
  "}",
].join("\n");

function buildLookAtMatrix(eye, target, up) {
  const zAxis = normalizeVec3([
    eye[0] - target[0],
    eye[1] - target[1],
    eye[2] - target[2],
  ]);
  const forward = [-zAxis[0], -zAxis[1], -zAxis[2]];
  let right = crossVec3(forward, up);
  if (Math.hypot(right[0], right[1], right[2]) < 1e-6) {
    right = [1, 0, 0];
  } else {
    right = normalizeVec3(right);
  }
  const camUp = normalizeVec3(crossVec3(right, forward));

  return new Float32Array([
    right[0], camUp[0], zAxis[0], 0,
    right[1], camUp[1], zAxis[1], 0,
    right[2], camUp[2], zAxis[2], 0,
    -dotVec3(right, eye), -dotVec3(camUp, eye), -dotVec3(zAxis, eye), 1,
  ]);
}

function buildPerspectiveMatrix(fx, fy, near, far) {
  const nf = 1 / (near - far);
  const out = new Float32Array(16);
  out[0] = fx;
  out[5] = fy;
  out[10] = (far + near) * nf;
  out[11] = -1;
  out[14] = 2 * far * near * nf;
  return out;
}

function multiplyMat4(a, b) {
  const out = new Float32Array(16);
  for (let col = 0; col < 4; col += 1) {
    const c = col * 4;
    const b0 = b[c];
    const b1 = b[c + 1];
    const b2 = b[c + 2];
    const b3 = b[c + 3];
    out[c] = a[0] * b0 + a[4] * b1 + a[8] * b2 + a[12] * b3;
    out[c + 1] = a[1] * b0 + a[5] * b1 + a[9] * b2 + a[13] * b3;
    out[c + 2] = a[2] * b0 + a[6] * b1 + a[10] * b2 + a[14] * b3;
    out[c + 3] = a[3] * b0 + a[7] * b1 + a[11] * b2 + a[15] * b3;
  }
  return out;
}

function compileShader(gl, type, source) {
  const shader = gl.createShader(type);
  if (!shader) return null;
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
    gl.deleteShader(shader);
    return null;
  }
  return shader;
}

function createProgram(gl, vertSrc, fragSrc) {
  const vert = compileShader(gl, gl.VERTEX_SHADER, vertSrc);
  const frag = compileShader(gl, gl.FRAGMENT_SHADER, fragSrc);
  if (!vert || !frag) {
    if (vert) gl.deleteShader(vert);
    if (frag) gl.deleteShader(frag);
    return null;
  }
  const program = gl.createProgram();
  if (!program) {
    gl.deleteShader(vert);
    gl.deleteShader(frag);
    return null;
  }
  gl.attachShader(program, vert);
  gl.attachShader(program, frag);
  gl.linkProgram(program);
  gl.detachShader(program, vert);
  gl.detachShader(program, frag);
  gl.deleteShader(vert);
  gl.deleteShader(frag);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    gl.deleteProgram(program);
    return null;
  }
  return program;
}

function pushTriVert(out, v, n, r, g, b, a) {
  out.push(v[0], v[1], v[2], n[0], n[1], n[2], r, g, b, a);
}

function pushLineVert(out, v, r, g, b, a) {
  out.push(v[0], v[1], v[2], r, g, b, a);
}

function pushFaceGeometry(face, colorMode, triTarget, edgeTarget, isStud) {
  const verts = face.verts;
  if (!verts || verts.length < 3) return;
  const rgb = parseHexRgb(resolveFaceColor(face, colorMode));
  const shadeMul = typeof face.shadeMul === "number" ? face.shadeMul : 1;
  const r = (rgb[0] / 255) * shadeMul;
  const g = (rgb[1] / 255) * shadeMul;
  const b = (rgb[2] / 255) * shadeMul;
  const a = typeof face.alpha === "number" ? face.alpha : 1;
  const n = normalizeVec3(face.normal || WORLD_UP);

  for (let k = 1; k < verts.length - 1; k += 1) {
    pushTriVert(triTarget, verts[0], n, r, g, b, a);
    pushTriVert(triTarget, verts[k], n, r, g, b, a);
    pushTriVert(triTarget, verts[k + 1], n, r, g, b, a);
  }

  const faceIsStud = Boolean(face.isStud ?? isStud);
  const faceIsInner = Boolean(face.isInner);
  if (edgeTarget && !faceIsInner && (!faceIsStud || verts.length === 10)) {
    const edgeAlpha = faceIsStud ? Math.min(0.22, 0.16 * a) : Math.min(0.34, 0.24 * a);
    const er = 15 / 255;
    const eg = 23 / 255;
    const eb = 42 / 255;
    for (let k = 0; k < verts.length; k += 1) {
      const next = (k + 1) % verts.length;
      pushLineVert(edgeTarget, verts[k], er, eg, eb, edgeAlpha);
      pushLineVert(edgeTarget, verts[next], er, eg, eb, edgeAlpha);
    }
  }
}

function buildGridLineData(bounds, target) {
  const maxY = Array.isArray(bounds.max) && Number.isFinite(bounds.max[1]) ? bounds.max[1] : 0;
  const cx = target[0] || 0;
  const cz = target[2] || 0;
  const step = 40;
  const halfSpan = Math.max(120, Math.ceil((bounds.radius || 60) / step) * step);
  const gridRadius = Math.min(400, halfSpan);
  const r = 148 / 255;
  const g = 163 / 255;
  const b = 184 / 255;
  const a = 0.16;
  const data = [];

  for (let offset = -gridRadius; offset <= gridRadius; offset += step) {
    pushLineVert(data, [cx + offset, maxY, cz - gridRadius], r, g, b, a);
    pushLineVert(data, [cx + offset, maxY, cz + gridRadius], r, g, b, a);
    pushLineVert(data, [cx - gridRadius, maxY, cz + offset], r, g, b, a);
    pushLineVert(data, [cx + gridRadius, maxY, cz + offset], r, g, b, a);
  }
  return new Float32Array(data);
}

function initWebGLState(canvas, bounds, gridTarget) {
  let gl = null;
  try {
    gl = canvas.getContext("webgl", { antialias: true, alpha: false })
      || canvas.getContext("experimental-webgl", { antialias: true, alpha: false });
  } catch (_err) {
    return null;
  }
  if (!gl) return null;

  const triProgram = createProgram(gl, TRI_VERT_SHADER, TRI_FRAG_SHADER);
  const lineProgram = createProgram(gl, LINE_VERT_SHADER, LINE_FRAG_SHADER);
  if (!triProgram || !lineProgram) {
    if (triProgram) gl.deleteProgram(triProgram);
    if (lineProgram) gl.deleteProgram(lineProgram);
    return null;
  }

  const opaqueTriBuf = gl.createBuffer();
  const transTriBuf = gl.createBuffer();
  const opaqueLineBuf = gl.createBuffer();
  const transLineBuf = gl.createBuffer();
  const gridBuf = gl.createBuffer();
  if (!opaqueTriBuf || !transTriBuf || !opaqueLineBuf || !transLineBuf || !gridBuf) {
    if (opaqueTriBuf) gl.deleteBuffer(opaqueTriBuf);
    if (transTriBuf) gl.deleteBuffer(transTriBuf);
    if (opaqueLineBuf) gl.deleteBuffer(opaqueLineBuf);
    if (transLineBuf) gl.deleteBuffer(transLineBuf);
    if (gridBuf) gl.deleteBuffer(gridBuf);
    gl.deleteProgram(triProgram);
    gl.deleteProgram(lineProgram);
    return null;
  }

  const gridData = buildGridLineData(bounds, gridTarget);
  gl.bindBuffer(gl.ARRAY_BUFFER, gridBuf);
  gl.bufferData(gl.ARRAY_BUFFER, gridData, gl.STATIC_DRAW);

  gl.enable(gl.DEPTH_TEST);
  gl.depthFunc(gl.LEQUAL);
  gl.disable(gl.CULL_FACE);
  gl.clearColor(CLEAR_BG_RGB[0], CLEAR_BG_RGB[1], CLEAR_BG_RGB[2], 1.0);

  return {
    gl,
    triProgram,
    triLoc: {
      aPos: gl.getAttribLocation(triProgram, "aPos"),
      aNormal: gl.getAttribLocation(triProgram, "aNormal"),
      aColor: gl.getAttribLocation(triProgram, "aColor"),
      uMVP: gl.getUniformLocation(triProgram, "uMVP"),
      uLightDir: gl.getUniformLocation(triProgram, "uLightDir"),
      uCamPos: gl.getUniformLocation(triProgram, "uCamPos"),
    },
    lineProgram,
    lineLoc: {
      aPos: gl.getAttribLocation(lineProgram, "aPos"),
      aColor: gl.getAttribLocation(lineProgram, "aColor"),
      uMVP: gl.getUniformLocation(lineProgram, "uMVP"),
    },
    opaqueTriBuf,
    opaqueTriVertCount: 0,
    transTriBuf,
    transTriVertCount: 0,
    opaqueLineBuf,
    opaqueLineVertCount: 0,
    transLineBuf,
    transLineVertCount: 0,
    gridBuf,
    gridVertCount: gridData.length / 7,
  };
}

/**
 * Create an interactive WebGL 1.0 (with 2D canvas fallback) 3D LDraw scene viewer.
 * @param {HTMLCanvasElement} canvas
 * @param {object} scene
 * @param {object} [options]
 */
export function createLDraw3DViewer(canvas, scene, options = {}) {
  const safeScene = scene || {};
  const instances = Array.isArray(safeScene.instances) ? safeScene.instances : [];
  const primitives = Array.isArray(safeScene.primitives) ? safeScene.primitives : [];
  const bounds = safeScene.bounds || { min: [0, 0, 0], max: [0, 0, 0], center: [0, 0, 0], radius: 0 };
  const stepCount = Number(safeScene.step_count) || 1;
  const emptyLabel = typeof options.emptyLabel === "string" ? options.emptyLabel : "";

  let colorMode = normalizeColorMode(options.colorMode);
  const onLayerChange = typeof options.onLayerChange === "function" ? options.onLayerChange : null;

  const autoCamera = computeAutoCamera(bounds);
  const camera = {
    yaw: autoCamera.yaw,
    pitch: autoCamera.pitch,
    distance: autoCamera.distance,
    target: [...autoCamera.target],
  };
  const minDistance = Math.max(45, (bounds && Number.isFinite(bounds.radius) ? bounds.radius : 40) * 1.35);
  const maxDistance = Math.max(2000, autoCamera.distance * 5);

  const glState = initWebGLState(canvas, bounds, autoCamera.target);
  const ctx = glState ? null : canvas.getContext("2d");

  // Precompute box faces per instance with positive-determinant flag for safe 2D culling.
  const preparedInstances = instances.map((inst) => {
    const rot = (inst && inst.rot && inst.rot.length === 9) ? inst.rot : IDENTITY_ROT;
    const dims = (inst && inst.dims) || [20, 24, 20];
    const h = Math.max(1, dims[1] || 24);
    const faces = buildBoxFaces(inst);
    const bodyFaces = [];
    const studFaces = [];
    let bottomY = -Infinity;

    for (let f = 0; f < faces.length; f += 1) {
      const face = faces[f];
      if (face.isStud) {
        studFaces.push(face);
      } else {
        bodyFaces.push(face);
        for (let k = 0; k < face.verts.length; k += 1) {
          if (face.verts[k][1] > bottomY) {
            bottomY = face.verts[k][1];
          }
        }
      }
    }

    return {
      pos: inst && inst.pos,
      step: inst && inst.step,
      bottomY: Number.isFinite(bottomY) ? bottomY : 0,
      center: transformPoint([0, h * 0.5, 0], inst && inst.pos, rot),
      positiveDet: det3x3(rot) > 0,
      bodyFaces,
      studFaces,
    };
  });

  const layering = computeLayerBuckets(preparedInstances, primitives, stepCount);
  let currentLayer = layering.maxLayers;
  for (let i = 0; i < preparedInstances.length; i += 1) {
    preparedInstances[i].layer = layering.instLayer(preparedInstances[i]);
  }

  const preparedPrimitives = primitives.map((prim) => {
    const verts = Array.isArray(prim.verts) ? prim.verts : [];
    let normal = [0, -1, 0];
    let sumY = 0;
    for (let k = 0; k < verts.length; k += 1) {
      sumY += verts[k][1] || 0;
    }
    if (verts.length >= 3) {
      const e1 = [verts[1][0] - verts[0][0], verts[1][1] - verts[0][1], verts[1][2] - verts[0][2]];
      const e2 = [verts[2][0] - verts[0][0], verts[2][1] - verts[0][1], verts[2][2] - verts[0][2]];
      normal = normalizeVec3(crossVec3(e1, e2));
    }
    return {
      layer: layering.primLayer(prim),
      verts,
      centerY: verts.length ? sumY / verts.length : 0,
      normal,
      hex: prim.hex || AVAILABILITY_FALLBACK,
      alpha: typeof prim.alpha === "number" ? prim.alpha : 1,
      status: prim.status || "unknown",
    };
  });

  let cssWidth = 320;
  let cssHeight = 240;
  let dpr = 1;
  let isDragging = false;
  let lastPointerX = 0;
  let lastPointerY = 0;
  let destroyed = false;

  canvas.style.cursor = "grab";
  canvas.style.touchAction = "none";

  function rebuildWebGLBuffers() {
    if (!glState || destroyed) return;
    const { gl } = glState;
    const opaqueTris = [];
    const transTris = [];
    const opaqueLines = [];
    const transLines = [];

    for (let i = 0; i < preparedInstances.length; i += 1) {
      const pInst = preparedInstances[i];
      if (pInst.layer > currentLayer) continue;

      for (let f = 0; f < pInst.bodyFaces.length; f += 1) {
        const face = pInst.bodyFaces[f];
        if (face.alpha < 1) {
          pushFaceGeometry(face, colorMode, transTris, transLines, false);
        } else {
          pushFaceGeometry(face, colorMode, opaqueTris, opaqueLines, false);
        }
      }

      for (let f = 0; f < pInst.studFaces.length; f += 1) {
        const face = pInst.studFaces[f];
        if (face.alpha < 1) {
          pushFaceGeometry(face, colorMode, transTris, transLines, true);
        } else {
          pushFaceGeometry(face, colorMode, opaqueTris, opaqueLines, true);
        }
      }
    }

    for (let i = 0; i < preparedPrimitives.length; i += 1) {
      const prim = preparedPrimitives[i];
      if (prim.layer > currentLayer || prim.verts.length < 2) continue;

      if (prim.verts.length === 2) {
        const rgb = parseHexRgb(resolveFaceColor(prim, colorMode));
        const r = rgb[0] / 255;
        const g = rgb[1] / 255;
        const b = rgb[2] / 255;
        const target = prim.alpha < 1 ? transLines : opaqueLines;
        pushLineVert(target, prim.verts[0], r, g, b, prim.alpha);
        pushLineVert(target, prim.verts[1], r, g, b, prim.alpha);
      } else if (prim.alpha < 1) {
        pushFaceGeometry(prim, colorMode, transTris, transLines, false);
      } else {
        pushFaceGeometry(prim, colorMode, opaqueTris, opaqueLines, false);
      }
    }

    gl.bindBuffer(gl.ARRAY_BUFFER, glState.opaqueTriBuf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(opaqueTris), gl.STATIC_DRAW);
    glState.opaqueTriVertCount = opaqueTris.length / 10;

    gl.bindBuffer(gl.ARRAY_BUFFER, glState.transTriBuf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(transTris), gl.STATIC_DRAW);
    glState.transTriVertCount = transTris.length / 10;

    gl.bindBuffer(gl.ARRAY_BUFFER, glState.opaqueLineBuf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(opaqueLines), gl.STATIC_DRAW);
    glState.opaqueLineVertCount = opaqueLines.length / 7;

    gl.bindBuffer(gl.ARRAY_BUFFER, glState.transLineBuf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(transLines), gl.STATIC_DRAW);
    glState.transLineVertCount = transLines.length / 7;
  }

  function resize() {
    if (destroyed) return;
    const rect = canvas.getBoundingClientRect ? canvas.getBoundingClientRect() : null;
    const parent = canvas.parentElement;
    const w = (rect && rect.width) || (parent && parent.clientWidth) || canvas.clientWidth || 320;
    const h = (rect && rect.height) || (parent && parent.clientHeight) || canvas.clientHeight || 240;
    cssWidth = Math.max(1, Math.round(w));
    cssHeight = Math.max(1, Math.round(h));
    dpr = typeof window !== "undefined" && window.devicePixelRatio ? Math.min(window.devicePixelRatio, 2) : 1;

    canvas.width = Math.max(1, Math.round(cssWidth * dpr));
    canvas.height = Math.max(1, Math.round(cssHeight * dpr));
    if (glState) {
      glState.gl.viewport(0, 0, canvas.width, canvas.height);
    } else if (ctx) {
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
  }

  function drawTriBuffer(buffer, vertCount) {
    if (vertCount <= 0) return;
    const { gl, triLoc } = glState;
    const stride = 10 * 4;
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    if (triLoc.aPos >= 0) {
      gl.enableVertexAttribArray(triLoc.aPos);
      gl.vertexAttribPointer(triLoc.aPos, 3, gl.FLOAT, false, stride, 0);
    }
    if (triLoc.aNormal >= 0) {
      gl.enableVertexAttribArray(triLoc.aNormal);
      gl.vertexAttribPointer(triLoc.aNormal, 3, gl.FLOAT, false, stride, 3 * 4);
    }
    if (triLoc.aColor >= 0) {
      gl.enableVertexAttribArray(triLoc.aColor);
      gl.vertexAttribPointer(triLoc.aColor, 4, gl.FLOAT, false, stride, 6 * 4);
    }
    gl.drawArrays(gl.TRIANGLES, 0, vertCount);
  }

  function drawLineBuffer(buffer, vertCount) {
    if (vertCount <= 0) return;
    const { gl, lineLoc } = glState;
    const stride = 7 * 4;
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    if (lineLoc.aPos >= 0) {
      gl.enableVertexAttribArray(lineLoc.aPos);
      gl.vertexAttribPointer(lineLoc.aPos, 3, gl.FLOAT, false, stride, 0);
    }
    if (lineLoc.aColor >= 0) {
      gl.enableVertexAttribArray(lineLoc.aColor);
      gl.vertexAttribPointer(lineLoc.aColor, 4, gl.FLOAT, false, stride, 3 * 4);
    }
    gl.drawArrays(gl.LINES, 0, vertCount);
  }

  function renderWebGL() {
    const { gl } = glState;
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.depthMask(true);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);

    const eye = getCameraWorldPos(camera);
    const view = buildLookAtMatrix(eye, camera.target, WORLD_UP);
    const minDim = Math.max(1, Math.min(cssWidth, cssHeight));
    const fovScale = minDim * 0.95;
    const fx = (2 * fovScale) / cssWidth;
    const fy = (2 * fovScale) / cssHeight;
    const sceneRadius = Math.max(20, Number.isFinite(bounds.radius) ? bounds.radius : 40);
    const near = Math.max(1, Math.min(20, camera.distance * 0.04));
    const far = Math.max(near + 200, camera.distance + sceneRadius * 4 + 600);
    const proj = buildPerspectiveMatrix(fx, fy, near, far);
    const mvp = multiplyMat4(proj, view);

    // Pass 1: Opaque triangles with depth write and polygon offset to prevent z-fighting with edges.
    if (glState.opaqueTriVertCount > 0) {
      gl.disable(gl.BLEND);
      gl.depthMask(true);
      gl.enable(gl.POLYGON_OFFSET_FILL);
      gl.polygonOffset(1.0, 1.0);
      gl.useProgram(glState.triProgram);
      gl.uniformMatrix4fv(glState.triLoc.uMVP, false, mvp);
      gl.uniform3f(glState.triLoc.uLightDir, LIGHT_DIR[0], LIGHT_DIR[1], LIGHT_DIR[2]);
      gl.uniform3f(glState.triLoc.uCamPos, eye[0], eye[1], eye[2]);
      drawTriBuffer(glState.opaqueTriBuf, glState.opaqueTriVertCount);
      gl.disable(gl.POLYGON_OFFSET_FILL);
    }

    // Subtle ground reference grid and opaque brick/primitive edge outlines.
    if (glState.gridVertCount > 0 || glState.opaqueLineVertCount > 0) {
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
      gl.depthMask(false);
      gl.useProgram(glState.lineProgram);
      gl.uniformMatrix4fv(glState.lineLoc.uMVP, false, mvp);
      drawLineBuffer(glState.gridBuf, glState.gridVertCount);
      drawLineBuffer(glState.opaqueLineBuf, glState.opaqueLineVertCount);
    }

    // Pass 2: Translucent geometry with alpha blending and depth writes disabled.
    if (glState.transTriVertCount > 0 || glState.transLineVertCount > 0) {
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
      gl.depthMask(false);

      if (glState.transTriVertCount > 0) {
        gl.enable(gl.POLYGON_OFFSET_FILL);
        gl.polygonOffset(1.0, 1.0);
        gl.useProgram(glState.triProgram);
        gl.uniformMatrix4fv(glState.triLoc.uMVP, false, mvp);
        gl.uniform3f(glState.triLoc.uLightDir, LIGHT_DIR[0], LIGHT_DIR[1], LIGHT_DIR[2]);
        gl.uniform3f(glState.triLoc.uCamPos, eye[0], eye[1], eye[2]);
        drawTriBuffer(glState.transTriBuf, glState.transTriVertCount);
        gl.disable(gl.POLYGON_OFFSET_FILL);
      }

      if (glState.transLineVertCount > 0) {
        gl.useProgram(glState.lineProgram);
        gl.uniformMatrix4fv(glState.lineLoc.uMVP, false, mvp);
        drawLineBuffer(glState.transLineBuf, glState.transLineVertCount);
      }
    }

    gl.disable(gl.BLEND);
    gl.depthMask(true);
  }

  function drawGrid2D() {
    const maxY = Array.isArray(bounds.max) && Number.isFinite(bounds.max[1]) ? bounds.max[1] : 0;
    const cx = camera.target[0] || 0;
    const cz = camera.target[2] || 0;
    const step = 40;
    const halfSpan = Math.max(120, Math.ceil((bounds.radius || 60) / step) * step);
    const gridRadius = Math.min(400, halfSpan);

    ctx.save();
    ctx.strokeStyle = "rgba(148, 163, 184, 0.16)";
    ctx.lineWidth = 1;
    ctx.beginPath();

    for (let offset = -gridRadius; offset <= gridRadius; offset += step) {
      const a1 = projectPoint([cx + offset, maxY, cz - gridRadius], camera, cssWidth, cssHeight);
      const a2 = projectPoint([cx + offset, maxY, cz + gridRadius], camera, cssWidth, cssHeight);
      ctx.moveTo(a1.x, a1.y);
      ctx.lineTo(a2.x, a2.y);

      const b1 = projectPoint([cx - gridRadius, maxY, cz + offset], camera, cssWidth, cssHeight);
      const b2 = projectPoint([cx + gridRadius, maxY, cz + offset], camera, cssWidth, cssHeight);
      ctx.moveTo(b1.x, b1.y);
      ctx.lineTo(b2.x, b2.y);
    }

    ctx.stroke();
    ctx.restore();
  }

  function render2D() {
    if (!ctx) return;

    ctx.save();
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cssWidth, cssHeight);

    drawGrid2D();

    if (instances.length === 0 && primitives.length === 0) {
      if (emptyLabel) {
        ctx.fillStyle = "rgba(148, 163, 184, 0.85)";
        ctx.font = "500 13px system-ui, -apple-system, sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(emptyLabel, cssWidth * 0.5, cssHeight * 0.5);
      }
      ctx.restore();
      return;
    }

    const camPos = getCameraWorldPos(camera);
    const renderGroups = [];

    function projectFaceItem(face) {
      const verts = face.verts;
      const projected = new Array(verts.length);
      let sumZ = 0;
      for (let k = 0; k < verts.length; k += 1) {
        const pt = projectPoint(verts[k], camera, cssWidth, cssHeight);
        projected[k] = pt;
        sumZ += pt.z;
      }
      const lambert = Math.max(0, dotVec3(face.normal, LIGHT_DIR));
      const shadeMul = typeof face.shadeMul === "number" ? face.shadeMul : 1;
      const intensity = (0.42 + 0.58 * lambert) * shadeMul;
      return {
        avgZ: sumZ / verts.length,
        projected,
        fill: shadeHexColor(resolveFaceColor(face, colorMode), intensity),
        alpha: face.alpha,
        isLine: false,
      };
    }

    function drawItem(item) {
      const pts = item.projected;
      ctx.globalAlpha = item.alpha;

      if (item.isLine) {
        ctx.beginPath();
        ctx.moveTo(pts[0].x, pts[0].y);
        ctx.lineTo(pts[1].x, pts[1].y);
        ctx.strokeStyle = item.fill;
        ctx.lineWidth = 1.25;
        ctx.stroke();
        return;
      }

      ctx.beginPath();
      ctx.moveTo(pts[0].x, pts[0].y);
      for (let k = 1; k < pts.length; k += 1) {
        ctx.lineTo(pts[k].x, pts[k].y);
      }
      ctx.closePath();

      ctx.fillStyle = item.fill;
      ctx.fill();

      ctx.strokeStyle = `rgba(15, 23, 42, ${Math.min(0.32, 0.24 * item.alpha)})`;
      ctx.lineWidth = 0.75;
      ctx.stroke();
    }

    for (let i = 0; i < preparedInstances.length; i += 1) {
      const pInst = preparedInstances[i];
      if (pInst.layer > currentLayer) continue;

      const bodyItems = [];
      for (let f = 0; f < pInst.bodyFaces.length; f += 1) {
        const face = pInst.bodyFaces[f];
        if (pInst.positiveDet && face.alpha >= 1) {
          const v0 = face.verts[0];
          const toCam = [camPos[0] - v0[0], camPos[1] - v0[1], camPos[2] - v0[2]];
          if (dotVec3(face.normal, toCam) <= 0) {
            continue;
          }
        }
        bodyItems.push(projectFaceItem(face));
      }

      const studItems = [];
      for (let f = 0; f < pInst.studFaces.length; f += 1) {
        studItems.push(projectFaceItem(pInst.studFaces[f]));
      }

      if (!bodyItems.length && !studItems.length) continue;

      bodyItems.sort((a, b) => b.avgZ - a.avgZ);
      studItems.sort((a, b) => b.avgZ - a.avgZ);

      const topFace = pInst.bodyFaces[0];
      const studsInFront = !topFace || dotVec3(
        topFace.normal,
        [camPos[0] - topFace.verts[0][0], camPos[1] - topFace.verts[0][1], camPos[2] - topFace.verts[0][2]]
      ) > 0;

      const centerProj = projectPoint(pInst.center, camera, cssWidth, cssHeight);
      renderGroups.push({
        isBrick: true,
        depth: centerProj.z,
        worldY: pInst.center[1],
        studsInFront,
        bodyItems,
        studItems,
      });
    }

    for (let i = 0; i < preparedPrimitives.length; i += 1) {
      const prim = preparedPrimitives[i];
      if (prim.layer > currentLayer || prim.verts.length < 2) continue;

      const projected = new Array(prim.verts.length);
      let sumZ = 0;
      for (let k = 0; k < prim.verts.length; k += 1) {
        const pt = projectPoint(prim.verts[k], camera, cssWidth, cssHeight);
        projected[k] = pt;
        sumZ += pt.z;
      }

      const avgZ = sumZ / prim.verts.length;
      const baseHex = resolveFaceColor(prim, colorMode);
      const item = prim.verts.length === 2
        ? {
            avgZ,
            projected,
            fill: baseHex,
            alpha: prim.alpha,
            isLine: true,
          }
        : {
            avgZ,
            projected,
            fill: shadeHexColor(baseHex, 0.45 + 0.55 * Math.abs(dotVec3(prim.normal, LIGHT_DIR))),
            alpha: prim.alpha,
            isLine: false,
          };

      renderGroups.push({
        isBrick: false,
        depth: avgZ,
        worldY: prim.centerY,
        item,
      });
    }

    renderGroups.sort((a, b) => {
      const dy = b.worldY - a.worldY;
      if (Math.abs(dy) > 1) return camera.pitch >= 0 ? dy : -dy;
      return b.depth - a.depth;
    });

    for (let i = 0; i < renderGroups.length; i += 1) {
      const group = renderGroups[i];
      if (group.isBrick) {
        if (group.studsInFront) {
          for (let j = 0; j < group.bodyItems.length; j += 1) {
            drawItem(group.bodyItems[j]);
          }
          for (let j = 0; j < group.studItems.length; j += 1) {
            drawItem(group.studItems[j]);
          }
        } else {
          for (let j = 0; j < group.studItems.length; j += 1) {
            drawItem(group.studItems[j]);
          }
          for (let j = 0; j < group.bodyItems.length; j += 1) {
            drawItem(group.bodyItems[j]);
          }
        }
      } else {
        drawItem(group.item);
      }
    }

    ctx.restore();
  }

  function render() {
    if (destroyed) return;
    if (glState) {
      renderWebGL();
    } else {
      render2D();
    }
  }

  function orbitBy(dx, dy) {
    camera.yaw += dx * 0.008;
    camera.pitch = Math.max(-1.45, Math.min(1.45, camera.pitch + dy * 0.008));
    render();
  }

  function handleMouseDown(e) {
    if (e.button !== 0) return;
    isDragging = true;
    lastPointerX = e.clientX;
    lastPointerY = e.clientY;
    canvas.style.cursor = "grabbing";
  }

  function handleMouseMove(e) {
    if (!isDragging) return;
    const dx = e.clientX - lastPointerX;
    const dy = e.clientY - lastPointerY;
    lastPointerX = e.clientX;
    lastPointerY = e.clientY;
    orbitBy(dx, dy);
  }

  function handleMouseUp() {
    if (!isDragging) return;
    isDragging = false;
    canvas.style.cursor = "grab";
  }

  function handleTouchStart(e) {
    if (e.touches.length !== 1) return;
    isDragging = true;
    lastPointerX = e.touches[0].clientX;
    lastPointerY = e.touches[0].clientY;
  }

  function handleTouchMove(e) {
    if (!isDragging || e.touches.length !== 1) return;
    e.preventDefault();
    const dx = e.touches[0].clientX - lastPointerX;
    const dy = e.touches[0].clientY - lastPointerY;
    lastPointerX = e.touches[0].clientX;
    lastPointerY = e.touches[0].clientY;
    orbitBy(dx, dy);
  }

  function handleTouchEnd() {
    isDragging = false;
  }

  function handleWheel(e) {
    e.preventDefault();
    const factor = 1 + Math.max(-0.35, Math.min(0.35, e.deltaY * 0.0012));
    camera.distance = Math.max(minDistance, Math.min(maxDistance, camera.distance * factor));
    render();
  }

  function handleWindowResize() {
    resize();
    render();
  }

  canvas.addEventListener("mousedown", handleMouseDown);
  canvas.addEventListener("touchstart", handleTouchStart, { passive: true });
  canvas.addEventListener("touchmove", handleTouchMove, { passive: false });
  canvas.addEventListener("touchend", handleTouchEnd);
  canvas.addEventListener("touchcancel", handleTouchEnd);
  canvas.addEventListener("wheel", handleWheel, { passive: false });

  if (typeof window !== "undefined") {
    window.addEventListener("mousemove", handleMouseMove);
    window.addEventListener("mouseup", handleMouseUp);
    window.addEventListener("resize", handleWindowResize);
  }

  rebuildWebGLBuffers();
  resize();
  render();

  return {
    setColorMode(mode) {
      if (destroyed) return;
      colorMode = normalizeColorMode(mode);
      rebuildWebGLBuffers();
      render();
    },
    setMaxStep(step) {
      if (destroyed) return;
      const next = Math.max(1, Math.min(layering.maxLayers, Math.round(Number(step) || 1)));
      const changed = next !== currentLayer;
      currentLayer = next;
      rebuildWebGLBuffers();
      render();
      if (changed && onLayerChange) {
        onLayerChange(currentLayer, layering.maxLayers);
      }
    },
    zoomIn() {
      if (destroyed) return;
      camera.distance = Math.max(minDistance, camera.distance * 0.8);
      render();
    },
    zoomOut() {
      if (destroyed) return;
      camera.distance = Math.min(maxDistance, camera.distance * 1.25);
      render();
    },
    resetView() {
      if (destroyed) return;
      camera.yaw = autoCamera.yaw;
      camera.pitch = autoCamera.pitch;
      camera.distance = autoCamera.distance;
      camera.target = [...autoCamera.target];
      render();
    },
    resize: handleWindowResize,
    render,
    destroy() {
      if (destroyed) return;
      destroyed = true;
      canvas.removeEventListener("mousedown", handleMouseDown);
      canvas.removeEventListener("touchstart", handleTouchStart);
      canvas.removeEventListener("touchmove", handleTouchMove);
      canvas.removeEventListener("touchend", handleTouchEnd);
      canvas.removeEventListener("touchcancel", handleTouchEnd);
      canvas.removeEventListener("wheel", handleWheel);
      if (typeof window !== "undefined") {
        window.removeEventListener("mousemove", handleMouseMove);
        window.removeEventListener("mouseup", handleMouseUp);
        window.removeEventListener("resize", handleWindowResize);
      }
      if (glState) {
        const { gl } = glState;
        gl.deleteBuffer(glState.opaqueTriBuf);
        gl.deleteBuffer(glState.transTriBuf);
        gl.deleteBuffer(glState.opaqueLineBuf);
        gl.deleteBuffer(glState.transLineBuf);
        gl.deleteBuffer(glState.gridBuf);
        gl.deleteProgram(glState.triProgram);
        gl.deleteProgram(glState.lineProgram);
      }
    },
    getInfo() {
      return {
        maxLayers: layering.maxLayers,
        currentLayer,
        isStepBased: layering.isStepBased,
        instanceCount: Number(safeScene.instance_count ?? instances.length),
        primitiveCount: Number(safeScene.primitive_count ?? primitives.length),
        truncated: Boolean(safeScene.truncated),
        renderer: glState ? "webgl" : "canvas2d",
      };
    },
  };
}
