import { renderQrSvg } from "./qrcode.js";

export const VALID_BARCODE_TYPES = ["qr", "code128", "code39", "ean13", "none"];

const TURKISH_ASCII_MAP = {
  "\u00e7": "c",
  "\u00c7": "C",
  "\u011f": "g",
  "\u011e": "G",
  "\u0131": "i",
  "\u0130": "I",
  "\u00f6": "o",
  "\u00d6": "O",
  "\u015f": "s",
  "\u015e": "S",
  "\u00fc": "u",
  "\u00dc": "U",
};

export function transliterateAscii(raw) {
  return String(raw ?? "")
    .replace(/[\u00e7\u00c7\u011f\u011e\u0131\u0130\u00f6\u00d6\u015f\u015e\u00fc\u00dc]/g, (ch) => TURKISH_ASCII_MAP[ch] || ch)
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^\x20-\x7e]/g, "");
}

// ISO/IEC 15417 Code 128 bar/space width widths (values 0..106)
const CODE128_PATTERNS = [
  "212222", "222122", "222221", "121223", "121322", "131222", "122213", "122312", "132212", "221213",
  "221312", "231212", "112232", "122132", "122231", "113222", "123122", "123221", "223211", "221132",
  "221231", "213212", "223112", "312131", "311222", "321122", "321221", "312212", "322112", "322211",
  "212123", "212321", "232121", "111323", "131123", "131321", "112313", "132113", "132311", "211313",
  "231113", "231311", "112133", "112331", "132131", "113123", "113321", "133121", "313121", "211331",
  "231131", "213113", "213311", "213131", "311123", "311321", "331121", "312113", "312311", "332111",
  "314111", "221411", "431111", "111224", "111422", "121124", "121421", "141122", "141221", "112214",
  "112412", "122114", "122411", "142112", "142211", "241211", "221114", "413111", "241112", "134111",
  "111242", "121142", "121241", "114212", "124112", "124211", "411212", "421112", "421211", "212141",
  "214121", "412121", "111143", "111341", "131141", "114113", "114311", "411113", "411311", "113141",
  "114131", "311141", "411131", "211412", "211214", "211232", "2331112",
];

function widthsToBits(pattern) {
  let out = "";
  for (let i = 0; i < pattern.length; i += 1) {
    const bit = i % 2 === 0 ? "1" : "0";
    out += bit.repeat(Number(pattern[i]));
  }
  return out;
}

export function encodeCode128B(raw) {
  const clean = transliterateAscii(raw).trim();
  if (!clean) return { bars: "", text: "" };

  const startCodeB = 104;
  const values = [startCodeB];
  let weightedSum = startCodeB;

  for (let i = 0; i < clean.length; i += 1) {
    const code = clean.charCodeAt(i);
    const val = code >= 32 && code <= 126 ? code - 32 : 0; // Space fallback
    values.push(val);
    weightedSum += val * (i + 1);
  }
  values.push(weightedSum % 103);
  values.push(106); // Stop pattern

  const bars = values.map((v) => widthsToBits(CODE128_PATTERNS[v])).join("");
  return { bars, text: clean };
}

// ISO/IEC 16388 Code 39 (9 elements: B S B S B S B S B, 'n'=narrow, 'w'=wide)
const CODE39_MAP = {
  "0": "nnnwwnwnn",
  "1": "wnnwnnnnw",
  "2": "nnwwnnnnw",
  "3": "wnwwnnnnn",
  "4": "nnnwwnnnw",
  "5": "wnnwwnnnn",
  "6": "nnwwwnnnn",
  "7": "nnnwnnwnw",
  "8": "wnnwnnwnn",
  "9": "nnwwnnwnn",
  "A": "wnnnnwnnw",
  "B": "nnwnnwnnw",
  "C": "wnwnnwnnn",
  "D": "nnnnwwnnw",
  "E": "wnnnwwnnn",
  "F": "nnwnwwnnn",
  "G": "nnnnnwwnw",
  "H": "wnnnnwwnn",
  "I": "nnwnnwwnn",
  "J": "nnnnwwwnn",
  "K": "wnnnnnnww",
  "L": "nnwnnnnww",
  "M": "wnwnnnnwn",
  "N": "nnnnwnnww",
  "O": "wnnnwnnwn",
  "P": "nnwnwnnwn",
  "Q": "nnnnnnwww",
  "R": "wnnnnnwwn",
  "S": "nnwnnnwwn",
  "T": "nnnnwnwwn",
  "U": "wwnnnnnnw",
  "V": "nwwnnnnnw",
  "W": "wwwnnnnnn",
  "X": "nwnnwnnnw",
  "Y": "wwnnwnnnn",
  "Z": "nwwnwnnnn",
  "-": "nwnnnnwnw",
  ".": "wwnnnnwnn",
  " ": "nwwnnnwnn",
  "$": "nwnwnwnnn",
  "/": "nwnwnnnwn",
  "+": "nwnnnwnwn",
  "%": "nnnwnwnwn",
  "*": "nwnnwnwnn",
};

export function encodeCode39(raw) {
  const clean = transliterateAscii(raw)
    .toUpperCase()
    .replace(/[^0-9A-Z\-. $/+%]/g, "-")
    .replace(/\s+/g, " ")
    .trim();
  if (!clean) return { bars: "", text: "" };

  const full = `*${clean}*`;
  const parts = [];
  for (let i = 0; i < full.length; i += 1) {
    const pat = CODE39_MAP[full[i]] || CODE39_MAP["-"];
    let seq = "";
    for (let j = 0; j < 9; j += 1) {
      const bit = j % 2 === 0 ? "1" : "0";
      seq += bit.repeat(pat[j] === "w" ? 3 : 1);
    }
    parts.push(seq);
  }
  return { bars: parts.join("0"), text: clean };
}

// ISO/IEC 15420 EAN-13
const EAN_L = [
  "0001101", "0011001", "0010011", "0111101", "0100011",
  "0110001", "0101111", "0111011", "0110111", "0001011",
];
const EAN_R = EAN_L.map((p) => p.replace(/[01]/g, (b) => (b === "1" ? "0" : "1")));
const EAN_G = EAN_R.map((p) => p.split("").reverse().join(""));
const EAN13_PARITY = [
  "LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG",
  "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL",
];

export function computeEan13CheckDigit(digits12) {
  const clean = String(digits12 || "").replace(/\D/g, "").slice(0, 12).padStart(12, "0");
  let sum = 0;
  for (let i = 0; i < 12; i += 1) {
    sum += Number(clean[i]) * (i % 2 === 0 ? 1 : 3);
  }
  return String((10 - (sum % 10)) % 10);
}

export function isValidEan13Input(raw) {
  const clean = String(raw ?? "").trim();
  if (/^\d{12}$/.test(clean)) return true;
  if (/^\d{13}$/.test(clean)) {
    return clean[12] === computeEan13CheckDigit(clean.slice(0, 12));
  }
  return false;
}

export function generateLocalEan13(scope, seed, usedSet = new Set()) {
  const typeDigit = scope === "sets" || scope === "set" ? "2" : "1";
  const digits = String(seed ?? "").replace(/\D/g, "");
  let seq = 0;
  if (digits) {
    seq = Number(digits.slice(-9));
  } else {
    let hash = 0;
    const str = String(seed ?? "");
    for (let i = 0; i < str.length; i += 1) {
      hash = (hash * 31 + str.charCodeAt(i)) >>> 0;
    }
    seq = hash % 1_000_000_000;
  }
  for (let i = 0; i < 10_000; i += 1) {
    const body12 = `20${typeDigit}${String((seq + i) % 1_000_000_000).padStart(9, "0")}`;
    const candidate = body12 + computeEan13CheckDigit(body12);
    if (!usedSet.has(candidate)) {
      return candidate;
    }
  }
  return `20${typeDigit}000000001${computeEan13CheckDigit(`20${typeDigit}000000001`)}`;
}

export function buildHybridQrUrl(kind, value, origin = "") {
  const cleanKind = kind === "set" || kind === "box" ? kind : "part";
  const cleanVal = String(value ?? "").trim();
  const token = `${cleanKind}:${cleanVal}`;
  const resolvedOrigin =
    String(origin || "").replace(/\/+$/, "") ||
    (typeof window !== "undefined" && /^https?:\/\//i.test(window.location?.origin || "")
      ? window.location.origin.replace(/\/+$/, "")
      : "");
  if (!resolvedOrigin) return token;
  return `${resolvedOrigin}/?scan=${cleanKind}:${encodeURIComponent(cleanVal)}`;
}

export function normalizeEan13(raw) {
  const digits = String(raw ?? "").replace(/\D/g, "");
  let body12 = "";
  if (digits.length >= 13) {
    body12 = digits.slice(0, 12);
    const expected = computeEan13CheckDigit(body12);
    if (digits.length === 13 && digits[12] === expected) {
      return digits;
    }
    return body12 + expected;
  }
  if (digits.length === 12) {
    return digits + computeEan13CheckDigit(digits);
  }
  if (digits.length > 0) {
    // GS1 in-store prefix '20' + 10-digit body
    body12 = `20${digits.padStart(10, "0").slice(-10)}`;
    return body12 + computeEan13CheckDigit(body12);
  }
  const ascii = transliterateAscii(raw).trim();
  if (!ascii) return "";
  let hash = 0;
  for (let i = 0; i < ascii.length; i += 1) {
    hash = (hash * 31 + ascii.charCodeAt(i)) >>> 0;
  }
  body12 = `20${String(hash).padStart(10, "0").slice(-10)}`;
  return body12 + computeEan13CheckDigit(body12);
}

export function encodeEan13(raw) {
  const code = normalizeEan13(raw);
  if (!code || code.length !== 13) return { bars: "", text: "" };

  const parity = EAN13_PARITY[Number(code[0])];
  let bars = "101"; // Start guard
  for (let i = 1; i <= 6; i += 1) {
    const d = Number(code[i]);
    bars += parity[i - 1] === "G" ? EAN_G[d] : EAN_L[d];
  }
  bars += "01010"; // Center guard
  for (let i = 7; i <= 12; i += 1) {
    bars += EAN_R[Number(code[i])];
  }
  bars += "101"; // End guard
  return { bars, text: code };
}

function escapeXml(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function build1DBarcodeSvg(bars, displayText, { quietLeft = 10, quietRight = 10, height = 30, showText = true, isEan13 = false } = {}) {
  if (!bars) return "";
  const totalWidth = quietLeft + bars.length + quietRight;
  const hriHeight = showText ? 11 : 0;
  const totalHeight = height + hriHeight;
  const guardBarHeight = isEan13 && showText ? height + 4 : height;

  const isEanGuardIndex = (idx) =>
    isEan13 && (idx < 3 || (idx >= 45 && idx < 50) || idx >= 92);

  let shortPath = "";
  let guardPath = "";

  let i = 0;
  while (i < bars.length) {
    if (bars[i] === "1") {
      const start = i;
      const guard = isEanGuardIndex(i);
      while (i < bars.length && bars[i] === "1" && isEanGuardIndex(i) === guard) {
        i += 1;
      }
      const x = quietLeft + start;
      const w = i - start;
      const cmd = `M${x} 0h${w}v${guard ? guardBarHeight : height}h-${w}z`;
      if (guard && guardBarHeight !== height) {
        guardPath += cmd;
      } else {
        shortPath += cmd;
      }
    } else {
      i += 1;
    }
  }

  let hriMarkup = "";
  if (showText && displayText) {
    if (isEan13 && displayText.length === 13) {
      const first = displayText[0];
      const left6 = displayText.slice(1, 7);
      const right6 = displayText.slice(7, 13);
      const yText = height + 9.5;
      hriMarkup =
        `<text x="${quietLeft - 2}" y="${yText}" text-anchor="end" font-family="ui-monospace,Consolas,monospace" font-size="8.5" fill="#0f172a">${escapeXml(first)}</text>` +
        `<text x="${quietLeft + 24}" y="${yText}" text-anchor="middle" font-family="ui-monospace,Consolas,monospace" font-size="8.5" fill="#0f172a">${escapeXml(left6)}</text>` +
        `<text x="${quietLeft + 71}" y="${yText}" text-anchor="middle" font-family="ui-monospace,Consolas,monospace" font-size="8.5" fill="#0f172a">${escapeXml(right6)}</text>`;
    } else {
      const yText = height + 9;
      hriMarkup = `<text x="${totalWidth / 2}" y="${yText}" text-anchor="middle" font-family="ui-monospace,Consolas,monospace" font-size="8" fill="#0f172a">${escapeXml(displayText)}</text>`;
    }
  }

  return (
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${totalWidth} ${totalHeight}" ` +
    `preserveAspectRatio="xMidYMid meet" shape-rendering="crispEdges" role="img" aria-label="${escapeXml(displayText)}">` +
    `<rect width="${totalWidth}" height="${totalHeight}" fill="#ffffff"/>` +
    (shortPath ? `<path d="${shortPath}" fill="#0f172a"/>` : "") +
    (guardPath ? `<path d="${guardPath}" fill="#0f172a"/>` : "") +
    hriMarkup +
    `</svg>`
  );
}

export function renderBarcodeSvg(text, opts = {}) {
  const type = VALID_BARCODE_TYPES.includes(opts.type) ? opts.type : "qr";
  if (type === "none") return "";
  const raw = String(text ?? "").trim();
  if (!raw) return "";

  if (type === "qr") {
    return renderQrSvg(raw);
  }
  const showText = opts.showText !== false;
  const height = Number(opts.height) > 0 ? Number(opts.height) : 30;

  if (type === "code128") {
    const { bars, text: display } = encodeCode128B(raw);
    return build1DBarcodeSvg(bars, display, { quietLeft: 10, quietRight: 10, height, showText });
  }
  if (type === "code39") {
    const { bars, text: display } = encodeCode39(raw);
    return build1DBarcodeSvg(bars, display, { quietLeft: 10, quietRight: 10, height, showText });
  }
  if (type === "ean13") {
    const { bars, text: display } = encodeEan13(raw);
    return build1DBarcodeSvg(bars, display, {
      quietLeft: 11,
      quietRight: 7,
      height,
      showText,
      isEan13: true,
    });
  }
  return "";
}

export function parseScanPayload(raw) {
  const trimmed = String(raw ?? "").trim();
  if (!trimmed) return { kind: "empty", value: "", raw: "" };

  if (
    /^https?:\/\//i.test(trimmed) ||
    trimmed.startsWith("/?") ||
    trimmed.startsWith("?") ||
    trimmed.includes("?scan=") ||
    trimmed.includes("#scan=")
  ) {
    try {
      const parsedUrl = new URL(trimmed, "http://local.invalid");
      let scanParam = parsedUrl.searchParams.get("scan");
      if (!scanParam && parsedUrl.hash) {
        const hashParams = new URLSearchParams(parsedUrl.hash.replace(/^#/, ""));
        scanParam = hashParams.get("scan");
      }
      if (scanParam && scanParam.trim()) {
        const inner = parseScanPayload(scanParam);
        return { ...inner, raw: trimmed };
      }
    } catch (_err) {
      // Fall through to plain token parsing
    }
  }

  const partMatch = /^part:(.+)$/i.exec(trimmed);
  if (partMatch && partMatch[1].trim()) {
    return { kind: "part", value: partMatch[1].trim(), raw: trimmed };
  }

  const setMatch = /^set:(.+)$/i.exec(trimmed);
  if (setMatch && setMatch[1].trim()) {
    return { kind: "set", value: setMatch[1].trim(), raw: trimmed };
  }

  const boxMatch = /^box:(.+)$/i.exec(trimmed);
  if (boxMatch && boxMatch[1].trim()) {
    return { kind: "box", value: boxMatch[1].trim(), raw: trimmed };
  }

  if (/^\d{8,14}$/.test(trimmed)) {
    return { kind: "barcode", value: trimmed, raw: trimmed };
  }

  return { kind: "query", value: trimmed, raw: trimmed };
}
