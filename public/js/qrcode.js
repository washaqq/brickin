/**
 * Pure zero-dependency ISO/IEC 18004 QR Code encoder (Byte mode, EC Level M, V1-V6)
 * returning a crisp binary matrix or inline SVG.
 */

const VERSION_SPECS = [
  { version: 1, size: 21, totalData: 16, ecPerBlock: 10, blocks: 1, align: [] },
  { version: 2, size: 25, totalData: 28, ecPerBlock: 16, blocks: 1, align: [6, 18] },
  { version: 3, size: 29, totalData: 44, ecPerBlock: 26, blocks: 1, align: [6, 22] },
  { version: 4, size: 33, totalData: 64, ecPerBlock: 18, blocks: 2, align: [6, 26] },
  { version: 5, size: 37, totalData: 86, ecPerBlock: 24, blocks: 2, align: [6, 30] },
  { version: 6, size: 41, totalData: 108, ecPerBlock: 16, blocks: 4, align: [6, 34] },
];

const GF_EXP = new Uint8Array(512);
const GF_LOG = new Uint8Array(256);
(() => {
  let x = 1;
  for (let i = 0; i < 255; i += 1) {
    GF_EXP[i] = x;
    GF_LOG[x] = i;
    x <<= 1;
    if (x & 0x100) x ^= 0x11d;
  }
  for (let i = 255; i < 512; i += 1) {
    GF_EXP[i] = GF_EXP[i - 255];
  }
})();

function gfMul(a, b) {
  if (a === 0 || b === 0) return 0;
  return GF_EXP[GF_LOG[a] + GF_LOG[b]];
}

function rsGeneratorPoly(degree) {
  let poly = [1];
  for (let i = 0; i < degree; i += 1) {
    const next = new Array(poly.length + 1).fill(0);
    const factor = GF_EXP[i];
    for (let j = 0; j < poly.length; j += 1) {
      next[j] ^= poly[j];
      next[j + 1] ^= gfMul(poly[j], factor);
    }
    poly = next;
  }
  return poly;
}

function rsComputeEc(dataBytes, ecCount) {
  const gen = rsGeneratorPoly(ecCount);
  const res = new Uint8Array(ecCount);
  for (let i = 0; i < dataBytes.length; i += 1) {
    const factor = dataBytes[i] ^ res[0];
    for (let j = 0; j < ecCount - 1; j += 1) {
      res[j] = res[j + 1] ^ gfMul(gen[j + 1], factor);
    }
    res[ecCount - 1] = gfMul(gen[ecCount], factor);
  }
  return res;
}

function utf8BytesTruncated(text, maxBytes) {
  const raw = new TextEncoder().encode(String(text ?? ""));
  if (raw.length <= maxBytes) return raw;
  // Back off continuation bytes (10xxxxxx) to keep valid UTF-8 boundary
  let end = maxBytes;
  while (end > 0 && (raw[end] & 0xc0) === 0x80) {
    end -= 1;
  }
  return raw.slice(0, end);
}

function encodeDataCodewords(bytes, spec) {
  const bits = [];
  const pushBits = (val, count) => {
    for (let i = count - 1; i >= 0; i -= 1) {
      bits.push((val >>> i) & 1);
    }
  };
  // Byte mode indicator (0100) + 8-bit char count
  pushBits(0b0100, 4);
  pushBits(bytes.length, 8);
  for (let i = 0; i < bytes.length; i += 1) {
    pushBits(bytes[i], 8);
  }
  const totalDataBits = spec.totalData * 8;
  const terminator = Math.min(4, totalDataBits - bits.length);
  for (let i = 0; i < terminator; i += 1) bits.push(0);
  while (bits.length % 8 !== 0) bits.push(0);

  const codewords = [];
  for (let i = 0; i < bits.length; i += 8) {
    let b = 0;
    for (let j = 0; j < 8; j += 1) b = (b << 1) | bits[i + j];
    codewords.push(b);
  }
  const padBytes = [0xec, 0x11];
  let padIdx = 0;
  while (codewords.length < spec.totalData) {
    codewords.push(padBytes[padIdx % 2]);
    padIdx += 1;
  }
  return Uint8Array.from(codewords);
}

function buildFinalCodewords(dataCodewords, spec) {
  const blockSize = Math.floor(spec.totalData / spec.blocks);
  const dataBlocks = [];
  const ecBlocks = [];
  for (let b = 0; b < spec.blocks; b += 1) {
    const slice = dataCodewords.slice(b * blockSize, (b + 1) * blockSize);
    dataBlocks.push(slice);
    ecBlocks.push(rsComputeEc(slice, spec.ecPerBlock));
  }
  const out = [];
  for (let i = 0; i < blockSize; i += 1) {
    for (let b = 0; b < spec.blocks; b += 1) {
      out.push(dataBlocks[b][i]);
    }
  }
  for (let i = 0; i < spec.ecPerBlock; i += 1) {
    for (let b = 0; b < spec.blocks; b += 1) {
      out.push(ecBlocks[b][i]);
    }
  }
  return Uint8Array.from(out);
}

function createMatrix(size) {
  return {
    size,
    modules: Array.from({ length: size }, () => new Uint8Array(size)),
    isFunc: Array.from({ length: size }, () => new Uint8Array(size)),
  };
}

function setFuncModule(m, r, c, dark) {
  if (r < 0 || r >= m.size || c < 0 || c >= m.size) return;
  m.modules[r][c] = dark ? 1 : 0;
  m.isFunc[r][c] = 1;
}

function placeFinder(m, top, left) {
  for (let dr = -1; dr <= 7; dr += 1) {
    for (let dc = -1; dc <= 7; dc += 1) {
      const r = top + dr;
      const c = left + dc;
      if (r < 0 || r >= m.size || c < 0 || c >= m.size) continue;
      const inOuter = dr >= 0 && dr <= 6 && dc >= 0 && dc <= 6;
      const dark =
        inOuter &&
        (dr === 0 || dr === 6 || dc === 0 || dc === 6 || (dr >= 2 && dr <= 4 && dc >= 2 && dc <= 4));
      setFuncModule(m, r, c, dark);
    }
  }
}

function placeAlignment(m, centerR, centerC) {
  for (let dr = -2; dr <= 2; dr += 1) {
    for (let dc = -2; dc <= 2; dc += 1) {
      const dist = Math.max(Math.abs(dr), Math.abs(dc));
      setFuncModule(m, centerR + dr, centerC + dc, dist !== 1);
    }
  }
}

function placeFunctionPatterns(m, spec) {
  placeFinder(m, 0, 0);
  placeFinder(m, 0, m.size - 7);
  placeFinder(m, m.size - 7, 0);

  for (let i = 8; i < m.size - 8; i += 1) {
    setFuncModule(m, 6, i, i % 2 === 0);
    setFuncModule(m, i, 6, i % 2 === 0);
  }

  for (const ar of spec.align) {
    for (const ac of spec.align) {
      if (m.isFunc[ar][ac]) continue;
      placeAlignment(m, ar, ac);
    }
  }

  // Dark module & reserved format info cells
  setFuncModule(m, 4 * spec.version + 9, 8, true);
  for (let i = 0; i < 9; i += 1) {
    if (i !== 6) {
      setFuncModule(m, 8, i, false);
      setFuncModule(m, i, 8, false);
    }
  }
  for (let i = 0; i < 8; i += 1) {
    setFuncModule(m, 8, m.size - 1 - i, false);
  }
  for (let i = 0; i < 7; i += 1) {
    setFuncModule(m, m.size - 1 - i, 8, false);
  }
}

function placeDataBits(m, finalCodewords) {
  let bitIdx = 0;
  const totalBits = finalCodewords.length * 8;
  let upward = true;
  for (let right = m.size - 1; right >= 1; right -= 2) {
    if (right === 6) right -= 1;
    for (let step = 0; step < m.size; step += 1) {
      const r = upward ? m.size - 1 - step : step;
      for (let colOffset = 0; colOffset < 2; colOffset += 1) {
        const c = right - colOffset;
        if (m.isFunc[r][c]) continue;
        let bit = 0;
        if (bitIdx < totalBits) {
          bit = (finalCodewords[bitIdx >>> 3] >>> (7 - (bitIdx & 7))) & 1;
          bitIdx += 1;
        }
        m.modules[r][c] = bit;
      }
    }
    upward = !upward;
  }
}

function maskCondition(mask, r, c) {
  switch (mask) {
    case 0: return (r + c) % 2 === 0;
    case 1: return r % 2 === 0;
    case 2: return c % 3 === 0;
    case 3: return (r + c) % 3 === 0;
    case 4: return (Math.floor(r / 2) + Math.floor(c / 3)) % 2 === 0;
    case 5: return ((r * c) % 2 + (r * c) % 3) === 0;
    case 6: return (((r * c) % 2 + (r * c) % 3) % 2) === 0;
    case 7: return (((r + c) % 2 + (r * c) % 3) % 2) === 0;
    default: return false;
  }
}

function applyMask(m, mask) {
  for (let r = 0; r < m.size; r += 1) {
    for (let c = 0; c < m.size; c += 1) {
      if (!m.isFunc[r][c] && maskCondition(mask, r, c)) {
        m.modules[r][c] ^= 1;
      }
    }
  }
}

function writeFormatInfo(m, mask) {
  // EC Level M = 00
  const data = (0b00 << 3) | mask;
  let rem = data << 10;
  for (let i = 14; i >= 10; i -= 1) {
    if ((rem >>> i) & 1) rem ^= 0x537 << (i - 10);
  }
  const bits = ((data << 10) | rem) ^ 0x5412;

  for (let i = 0; i <= 5; i += 1) setFuncModule(m, 8, i, ((bits >>> i) & 1) === 1);
  setFuncModule(m, 8, 7, ((bits >>> 6) & 1) === 1);
  setFuncModule(m, 8, 8, ((bits >>> 7) & 1) === 1);
  setFuncModule(m, 7, 8, ((bits >>> 8) & 1) === 1);
  for (let i = 9; i < 15; i += 1) setFuncModule(m, 14 - i, 8, ((bits >>> i) & 1) === 1);

  for (let i = 0; i < 7; i += 1) {
    setFuncModule(m, m.size - 1 - i, 8, ((bits >>> i) & 1) === 1);
  }
  for (let i = 7; i < 15; i += 1) {
    setFuncModule(m, 8, m.size - 15 + i, ((bits >>> i) & 1) === 1);
  }
}

function computePenalty(m) {
  const n = m.size;
  let penalty = 0;
  let darkCount = 0;

  // N1 & N3 horizontal + vertical
  for (let r = 0; r < n; r += 1) {
    let runColor = m.modules[r][0];
    let runLen = 1;
    let colRunColor = m.modules[0][r];
    let colRunLen = 1;
    for (let c = 1; c < n; c += 1) {
      if (m.modules[r][c] === runColor) {
        runLen += 1;
      } else {
        if (runLen >= 5) penalty += 3 + (runLen - 5);
        runColor = m.modules[r][c];
        runLen = 1;
      }
      if (m.modules[c][r] === colRunColor) {
        colRunLen += 1;
      } else {
        if (colRunLen >= 5) penalty += 3 + (colRunLen - 5);
        colRunColor = m.modules[c][r];
        colRunLen = 1;
      }
    }
    if (runLen >= 5) penalty += 3 + (runLen - 5);
    if (colRunLen >= 5) penalty += 3 + (colRunLen - 5);
  }

  // N2 (2x2 same-color blocks) & darkCount
  for (let r = 0; r < n; r += 1) {
    for (let c = 0; c < n; c += 1) {
      const val = m.modules[r][c];
      darkCount += val;
      if (
        r < n - 1 &&
        c < n - 1 &&
        val === m.modules[r][c + 1] &&
        val === m.modules[r + 1][c] &&
        val === m.modules[r + 1][c + 1]
      ) {
        penalty += 3;
      }
    }
  }

  // N4 dark ratio deviation from 50%
  const total = n * n;
  const pct = (darkCount * 100) / total;
  const steps = Math.floor(Math.abs(pct - 50) / 5);
  penalty += steps * 10;
  return penalty;
}

/**
 * Encode text into a QR matrix (Byte mode, EC Level M, Versions 1..6).
 * @param {string} text
 * @returns {{ version: number, size: number, modules: number[][] }}
 */
export function encodeQrMatrix(text) {
  const maxPayloadBytes = VERSION_SPECS[VERSION_SPECS.length - 1].totalData - 2;
  const payload = utf8BytesTruncated(text, maxPayloadBytes);
  const spec =
    VERSION_SPECS.find((s) => 12 + payload.length * 8 <= s.totalData * 8) ||
    VERSION_SPECS[VERSION_SPECS.length - 1];

  const dataCw = encodeDataCodewords(payload, spec);
  const finalCw = buildFinalCodewords(dataCw, spec);

  const m = createMatrix(spec.size);
  placeFunctionPatterns(m, spec);
  placeDataBits(m, finalCw);

  let bestMask = 0;
  let bestPenalty = Infinity;
  for (let mask = 0; mask < 8; mask += 1) {
    applyMask(m, mask);
    writeFormatInfo(m, mask);
    const p = computePenalty(m);
    if (p < bestPenalty) {
      bestPenalty = p;
      bestMask = mask;
    }
    applyMask(m, mask);
  }

  applyMask(m, bestMask);
  writeFormatInfo(m, bestMask);

  return {
    version: spec.version,
    size: m.size,
    modules: m.modules.map((row) => Array.from(row)),
  };
}

/**
 * Render an inline SVG QR code for crisp screen and print output.
 * @param {string} text
 * @param {{ quietZone?: number, className?: string }} [options]
 * @returns {string}
 */
export function renderQrSvg(text, { quietZone = 2, className = "print-label-qr-svg" } = {}) {
  const cleaned = String(text ?? "").trim();
  if (!cleaned) return "";
  const { size, modules } = encodeQrMatrix(cleaned);
  const qz = Math.max(0, Number(quietZone) || 0);
  const total = size + qz * 2;
  const pathParts = [];
  for (let r = 0; r < size; r += 1) {
    for (let c = 0; c < size; c += 1) {
      if (modules[r][c]) {
        pathParts.push(`M${c + qz},${r + qz}h1v1h-1z`);
      }
    }
  }
  const safeClass = String(className || "print-label-qr-svg").replace(/[^a-zA-Z0-9_-]/g, "");
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${total} ${total}" class="${safeClass}" shape-rendering="crispEdges" role="img" aria-hidden="true"><rect width="${total}" height="${total}" fill="#ffffff"/><path d="${pathParts.join("")}" fill="#0f172a"/></svg>`;
}
