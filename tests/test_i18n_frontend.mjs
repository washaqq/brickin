import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT_DIR = path.resolve(__dirname, "..");
const LOCALES_DIR = path.join(ROOT_DIR, "public", "locales");

const require = createRequire(import.meta.url);
const I18n = require(path.join(ROOT_DIR, "public", "i18n.js"));

const trDict = JSON.parse(fs.readFileSync(path.join(LOCALES_DIR, "tr.json"), "utf8"));
const enDict = JSON.parse(fs.readFileSync(path.join(LOCALES_DIR, "en.json"), "utf8"));

test("normalizeLang maps locale variants and falls back to en", () => {
  assert.equal(I18n.normalizeLang("tr"), "tr");
  assert.equal(I18n.normalizeLang("tr-TR"), "tr");
  assert.equal(I18n.normalizeLang("en"), "en");
  assert.equal(I18n.normalizeLang("en-US"), "en");
  assert.equal(I18n.normalizeLang("en_GB"), "en");
  assert.equal(I18n.normalizeLang("de-DE"), "en");
  assert.equal(I18n.normalizeLang(""), "en");
  assert.equal(I18n.normalizeLang(null), "en");
});

test("t() translates keys, interpolates {var} placeholders, and warns on missing keys", () => {
  I18n.setLocaleData("tr", trDict);
  I18n.setLocaleData("en", enDict);

  assert.equal(I18n.getLanguage(), "en");
  const enTitle = I18n.t("app.title");
  assert.ok(enTitle.length > 0);
  assert.equal(enTitle, enDict.app.title);
  assert.equal(I18n.t("app.title_with_brand", { brandName: "TestBrand" }), "TestBrand — Brick Inventory");
  assert.equal(I18n.t("template.filename", { brandSlug: "test_brand" }), "test_brand_template.xlsx");

  I18n.setLocaleData("tr", trDict);
  assert.equal(I18n.t("app.title_with_brand", { brandName: "TestBrand" }), "TestBrand — Brick Envanteri");
  assert.equal(I18n.t("template.filename", { brandSlug: "test_brand" }), "test_brand_sablon.xlsx");
  I18n.setLocaleData("en", enDict);

  // Interpolation with real placeholder key from locales
  I18n.setLocaleData("en", {
    greet: "Hello {name}, {count} items left!",
  });
  assert.equal(I18n.t("greet", { name: "Ada", count: 3 }), "Hello Ada, 3 items left!");
  assert.equal(I18n.t("greet", { name: "Ada" }), "Hello Ada, {count} items left!");

  // Restore full enDict and verify missing key warning
  I18n.setLocaleData("en", enDict);
  const warnings = [];
  const origWarn = console.warn;
  console.warn = (...args) => warnings.push(args.join(" "));
  try {
    const missing = I18n.t("nonexistent.deep.key");
    assert.equal(missing, "nonexistent.deep.key");
    assert.equal(warnings.length, 1);
    assert.match(warnings[0], /nonexistent\.deep\.key/);
  } finally {
    console.warn = origWarn;
  }
});

test("tCategory() and tValue() translate canonical English lookup strings in TR and EN", () => {
  I18n.setLocaleData("tr", trDict);
  assert.equal(I18n.tCategory("Brands"), trDict.lookupCategories["Brands"]);
  assert.notEqual(I18n.tCategory("Brands"), "Brands");
  assert.equal(I18n.tValue("Missing / Searching"), trDict.lookupValues["Missing / Searching"]);
  assert.notEqual(I18n.tValue("Missing / Searching"), "Missing / Searching");

  I18n.setLocaleData("en", enDict);
  assert.equal(I18n.tCategory("Brands"), enDict.lookupCategories["Brands"]);
  assert.equal(I18n.tValue("Missing / Searching"), enDict.lookupValues["Missing / Searching"]);

  // Unknown category/value falls back gracefully
  assert.equal(I18n.tCategory("CustomCat"), "CustomCat");
  assert.equal(I18n.tValue("CustomVal"), "CustomVal");
  assert.equal(I18n.tValue(""), "");
});

test("tColorFamily() and tColorShade() translate families, canonical shades, legacy TR/EN text, and preserve custom shades", () => {
  I18n.setLocaleData("tr", trDict);
  assert.equal(I18n.tColorFamily("red"), trDict.colorFamilies.red);
  assert.equal(I18n.tColorFamily("transparent"), trDict.colorFamilies.transparent);
  assert.equal(I18n.tColorShade("light_bluish_gray"), trDict.colorShades.light_bluish_gray);
  assert.equal(I18n.tColorShade("Light Gray"), trDict.colorShades.light_gray);
  assert.equal(I18n.tColorShade("Trans-Red"), trDict.colorShades.trans_red);
  assert.equal(I18n.tColorShade("Özel Simli Karışım"), "Özel Simli Karışım");

  I18n.setLocaleData("en", enDict);
  assert.equal(I18n.tColorFamily("red"), enDict.colorFamilies.red);
  assert.equal(I18n.tColorFamily("transparent"), enDict.colorFamilies.transparent);
  assert.equal(I18n.tColorShade("light_bluish_gray"), enDict.colorShades.light_bluish_gray);
  assert.equal(I18n.tColorShade("Sarı"), enDict.colorFamilies.yellow);
  assert.equal(I18n.tColorShade("Açık Gri"), enDict.colorShades.light_gray);
  assert.equal(I18n.tColorShade("Şeffaf Kırmızı"), enDict.colorShades.trans_red);
  assert.equal(I18n.tColorShade("Light Gray"), enDict.colorShades.light_gray);
  assert.equal(I18n.tColorShade("Trans-Red"), enDict.colorShades.trans_red);
  assert.equal(I18n.tColorShade("Custom Glitter Mix"), "Custom Glitter Mix");
  assert.equal(I18n.tColorShade(""), "");
});

test("setDynamicLookups() translates custom user-defined TR/EN lookups and custom color shades", () => {
  I18n.setDynamicLookups({
    Brands: [
      {
        id: 101,
        category: "Brands",
        value: "Custom Brand",
        label_tr: "Özel Marka",
        label_en: "Custom Brand",
        labels: { tr: "Özel Marka", en: "Custom Brand", de: "Sondermarke" },
      },
    ],
    "Color Shades": [
      {
        id: 201,
        category: "Color Shades",
        value: "Midnight Blue",
        parent_key: "blue",
        label_tr: "Gece Mavisi",
        label_en: "Midnight Blue",
      },
    ],
  });

  I18n.setLocaleData("tr", trDict);
  assert.equal(I18n.tValue("Custom Brand"), "Özel Marka");
  assert.equal(I18n.tColorShade("Gece Mavisi"), "Gece Mavisi");
  assert.equal(I18n.tColorShade("Midnight Blue"), "Gece Mavisi");

  I18n.setLocaleData("en", enDict);
  assert.equal(I18n.tValue("Özel Marka"), "Custom Brand");
  assert.equal(I18n.tValue("Sondermarke"), "Custom Brand");
  assert.equal(I18n.tColorShade("Gece Mavisi"), "Midnight Blue");
  assert.equal(I18n.tColorShade("Midnight Blue"), "Midnight Blue");

  // Built-in option overridden only in TR keeps built-in EN translation intact
  I18n.setDynamicLookups({
    "Box / Manual": [
      { id: 301, category: "Box / Manual", value: "Manual Only", label_tr: "Yalnızca Kitapçık", labels: { tr: "Yalnızca Kitapçık" } },
    ],
  });
  I18n.setLocaleData("tr", trDict);
  assert.equal(I18n.tValue("Manual Only"), "Yalnızca Kitapçık");
  I18n.setLocaleData("en", enDict);
  assert.equal(I18n.tValue("Manual Only"), "Manual Only");

  // Clean up dynamic lookups for subsequent tests
  I18n.setDynamicLookups({});
});

test("setLanguage() fetches locale, persists to localStorage, and applyDomTranslations() updates DOM", async () => {
  const store = new Map();
  const mockLocalStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
  };

  function makeEl(attrs = {}) {
    const map = new Map(Object.entries(attrs));
    return {
      textContent: "",
      getAttribute: (k) => (map.has(k) ? map.get(k) : null),
      setAttribute: (k, v) => map.set(k, String(v)),
    };
  }

  const textEl = makeEl({ "data-i18n": "app.title" });
  const phEl = makeEl({ "data-i18n-placeholder": "app.subtitle" });
  const titleEl = makeEl({ "data-i18n-title": "app.title" });
  const ariaEl = makeEl({ "data-i18n-aria-label": "app.lang_switch_label" });

  const mockDocument = {
    title: "",
    documentElement: { lang: "tr" },
    querySelectorAll(selector) {
      if (selector === "[data-i18n]") return [textEl];
      if (selector === "[data-i18n-placeholder]") return [phEl];
      if (selector === "[data-i18n-title]") return [titleEl];
      if (selector === "[data-i18n-aria-label]") return [ariaEl];
      return [];
    },
  };

  const origFetch = globalThis.fetch;
  const origLocalStorage = globalThis.localStorage;
  const origDocument = globalThis.document;

  globalThis.localStorage = mockLocalStorage;
  globalThis.document = mockDocument;
  globalThis.fetch = async (url) => {
    const dict = url.endsWith("/en.json") ? enDict : trDict;
    return {
      ok: true,
      async json() {
        return dict;
      },
    };
  };

  try {
    const switched = await I18n.setLanguage("en");
    assert.equal(switched, "en");
    assert.equal(I18n.getLanguage(), "en");
    assert.equal(mockLocalStorage.getItem(I18n.STORAGE_KEY), "en");
    assert.equal(mockDocument.documentElement.lang, "en");
    assert.equal(mockDocument.title, enDict.app.title);
    assert.equal(textEl.textContent, enDict.app.title);
    assert.equal(phEl.getAttribute("placeholder"), enDict.app.subtitle);
    assert.equal(titleEl.getAttribute("title"), enDict.app.title);
    assert.equal(ariaEl.getAttribute("aria-label"), enDict.app.lang_switch_label);

    // Also verify switching back to TR updates DOM & storage
    const backToTr = await I18n.setLanguage("tr");
    assert.equal(backToTr, "tr");
    assert.equal(mockLocalStorage.getItem(I18n.STORAGE_KEY), "tr");
    assert.equal(mockDocument.documentElement.lang, "tr");
    assert.equal(textEl.textContent, trDict.app.title);
  } finally {
    globalThis.fetch = origFetch;
    globalThis.localStorage = origLocalStorage;
    globalThis.document = origDocument;
  }
});

test("qrcode.js encodes valid QR matrices across versions and renders SVG", async () => {
  const { encodeQrMatrix, renderQrSvg } = await import(
    new URL("../public/js/qrcode.js", import.meta.url).href
  );

  // Version 1 (short ASCII payload)
  const v1 = encodeQrMatrix("part:P-001");
  assert.equal(v1.version, 1);
  assert.equal(v1.size, 21);
  assert.equal(v1.modules.length, 21);
  // Top-left finder corners + center + dark module
  assert.equal(v1.modules[0][0], 1);
  assert.equal(v1.modules[3][3], 1);
  assert.equal(v1.modules[7][7], 0);
  assert.equal(v1.modules[4 * v1.version + 9][8], 1);
  // Timing pattern alternation along row 6
  assert.equal(v1.modules[6][8], 1);
  assert.equal(v1.modules[6][9], 0);

  // Version 2+ UTF-8 payload (Turkish box location)
  const v2 = encodeQrMatrix("box:Çekmece Üstü A-12 / Özel Kutular");
  assert.ok(v2.version >= 2);
  assert.equal(v2.size, 17 + 4 * v2.version);
  assert.equal(v2.modules[4 * v2.version + 9][8], 1);

  // SVG output & empty input handling
  const svg = renderQrSvg("set:10698");
  assert.match(svg, /^<svg[^>]*viewBox="0 0 25 25"/);
  assert.match(svg, /<path d="M/);
  assert.equal(renderQrSvg(""), "");
});

test("calendar.js builds valid RFC 5545 .ics events with date rollover, escaping, and folding", async () => {
  const {
    buildLoanIcs,
    buildLoanIcsFilename,
    escapeIcsText,
    foldIcsLine,
    nextIsoDate,
  } = await import(new URL("../public/js/calendar.js", import.meta.url).href);

  assert.equal(nextIsoDate("2026-12-31"), "20270101");
  assert.equal(nextIsoDate("2024-02-28"), "20240229");
  assert.equal(nextIsoDate("2025-02-30"), null);
  assert.equal(escapeIcsText("A, B; C\\D\nLine2"), "A\\, B\\; C\\\\D\\nLine2");

  const folded = foldIcsLine(`SUMMARY:${"Ş".repeat(50)}`);
  for (const part of folded.split("\r\n")) {
    assert.ok(Buffer.byteLength(part, "utf8") <= 75);
  }

  const ics = buildLoanIcs(
    {
      id: 42,
      expected_return_date: "2026-12-31",
      item_name: "Classic Box",
      item_id: "10698",
      loan_type: "Loaned to Person",
      recipient_or_location: "Ada",
      quantity: 1,
      loan_date: "2026-11-28",
      notes: "",
      status: "On Loan",
    },
    {
      brandSlug: "Bricked In",
      summary: "Return: Classic Box, Ada; Office",
      description: "Line 1\nLine 2",
      alarmDescription: "Reminder",
      nowDate: new Date(Date.UTC(2026, 10, 28, 12, 0, 0)),
    }
  );

  assert.ok(ics.endsWith("\r\n"));
  assert.match(ics, /BEGIN:VCALENDAR\r\nVERSION:2\.0/);
  assert.match(ics, /DTSTAMP:20261128T120000Z\r\n/);
  assert.match(ics, /DTSTART;VALUE=DATE:20261231\r\n/);
  assert.match(ics, /DTEND;VALUE=DATE:20270101\r\n/);
  assert.match(ics, /SUMMARY:Return: Classic Box\\, Ada\\; Office\r\n/);
  assert.match(ics, /BEGIN:VALARM\r\nACTION:DISPLAY\r\nTRIGGER:-P1D\r\n/);
  assert.equal(buildLoanIcsFilename({ id: 42, expected_return_date: "2026-12-31" }, "My Brand"), "my-brand_loan_42_20261231.ics");
  assert.throws(() => buildLoanIcs({ id: 1, expected_return_date: "" }), /INVALID_DUE_DATE/);
});

test("barcode.js encodes Code 128B, Code 39, EAN-13 SVG barcodes and parses USB & Hybrid URL scan payloads", async () => {
  const {
    buildHybridQrUrl,
    computeEan13CheckDigit,
    encodeCode128B,
    encodeCode39,
    encodeEan13,
    generateLocalEan13,
    isValidEan13Input,
    normalizeEan13,
    parseScanPayload,
    renderBarcodeSvg,
  } = await import(new URL("../public/js/barcode.js", import.meta.url).href);

  // Code 128B: Start(104) + chars + Checksum + Stop(106, 13 bits)
  const c128 = encodeCode128B("P-001 Çekmece");
  assert.equal(c128.text, "P-001 Cekmece");
  // Length = (1 + 13 + 1) * 11 + 13 = 178 bits
  assert.equal(c128.bars.length, 178);
  assert.match(renderBarcodeSvg("P-001", { type: "code128" }), /^<svg[^>]*><rect[^>]*\/><path d="M/);

  // Code 39: start '*' + chars + stop '*' (3:1 wide/narrow ratio), separated by single narrow '0'
  const c39 = encodeCode39("10698");
  assert.equal(c39.text, "10698");
  assert.ok(c39.bars.startsWith("1000101110111010")); // '*' sentinel + inter-character '0'
  assert.ok(c39.bars.endsWith("0100010111011101")); // inter-character '0' + '*' stop sentinel
  assert.match(renderBarcodeSvg("10698", { type: "code39" }), />10698<\/text><\/svg>$/);

  // EAN-13: ISO 95 modules & GS1 Mod-10 check digit
  assert.equal(computeEan13CheckDigit("590123412345"), "7");
  assert.equal(normalizeEan13("590123412345"), "5901234123457");
  assert.equal(normalizeEan13("10698"), "2000000106984");
  const ean = encodeEan13("5901234123457");
  assert.equal(ean.text, "5901234123457");
  assert.equal(ean.bars.length, 95);
  assert.match(renderBarcodeSvg("5901234123457", { type: "ean13" }), /viewBox="0 0 113 /);
  assert.equal(renderBarcodeSvg("P-001", { type: "none" }), "");

  // USB scan payload classification
  assert.deepEqual(parseScanPayload("  part:P-001  "), { kind: "part", value: "P-001", raw: "part:P-001" });
  assert.deepEqual(parseScanPayload("SET:10698"), { kind: "set", value: "10698", raw: "SET:10698" });
  assert.deepEqual(parseScanPayload("box:Çekmece B2"), { kind: "box", value: "Çekmece B2", raw: "box:Çekmece B2" });
  assert.deepEqual(parseScanPayload("5702016117264"), { kind: "barcode", value: "5702016117264", raw: "5702016117264" });
  assert.deepEqual(parseScanPayload("3001"), { kind: "query", value: "3001", raw: "3001" });
  assert.deepEqual(parseScanPayload("   "), { kind: "empty", value: "", raw: "" });

  // Hybrid URL QR payload generation & parsing
  assert.equal(buildHybridQrUrl("part", "P-001", "http://192.168.1.5:8080"), "http://192.168.1.5:8080/?scan=part:P-001");
  assert.equal(buildHybridQrUrl("box", "Kutu A1", "http://192.168.1.5:8080"), "http://192.168.1.5:8080/?scan=box:Kutu%20A1");
  assert.equal(buildHybridQrUrl("set", "10698", ""), "set:10698");
  assert.deepEqual(parseScanPayload("http://192.168.1.5:8080/?scan=part:P-001"), {
    kind: "part",
    value: "P-001",
    raw: "http://192.168.1.5:8080/?scan=part:P-001",
  });
  assert.deepEqual(parseScanPayload("https://app.local/?scan=set:10698"), {
    kind: "set",
    value: "10698",
    raw: "https://app.local/?scan=set:10698",
  });
  assert.deepEqual(parseScanPayload("/?scan=box:Kutu%20A1"), {
    kind: "box",
    value: "Kutu A1",
    raw: "/?scan=box:Kutu%20A1",
  });

  // EAN-13 validation and local unique generator
  assert.equal(isValidEan13Input("5901234123457"), true);
  assert.equal(isValidEan13Input("590123412345"), true);
  assert.equal(isValidEan13Input("5901234123450"), false);
  assert.equal(isValidEan13Input("ABC-123"), false);
  const gen1 = generateLocalEan13("parts", "P-001", new Set());
  const gen2 = generateLocalEan13("parts", "P-001", new Set([gen1]));
  assert.equal(isValidEan13Input(gen1), true);
  assert.equal(isValidEan13Input(gen2), true);
  assert.notEqual(gen1, gen2);
});

test("ldraw_3d.js transformPoint, projectPoint (-Y UP), and computeAutoCamera work accurately", async () => {
  const {
    computeAutoCamera,
    projectPoint,
    transformPoint,
  } = await import(new URL("../public/js/ldraw_3d.js", import.meta.url).href);

  // 90-degree Y rotation [0,0,1; 0,1,0; -1,0,0] + translation [20, 10, -5]
  const rotated = transformPoint([10, 4, 2], [20, 10, -5], [0, 0, 1, 0, 1, 0, -1, 0, 0]);
  assert.deepEqual(rotated, [22, 14, -15]);

  // LDraw -Y is UP: smaller world Y (e.g. -24) must project to smaller screen Y than world Y=0 when pitch >= 0
  const cam = { yaw: 0, pitch: 0.4, distance: 200, target: [0, 0, 0] };
  const topProj = projectPoint([0, -24, 0], cam, 400, 300);
  const botProj = projectPoint([0, 0, 0], cam, 400, 300);
  assert.ok(topProj.y < botProj.y, `Expected topProj.y (${topProj.y}) < botProj.y (${botProj.y}) for -Y UP`);
  assert.ok(topProj.scale > 0);

  // computeAutoCamera frames bounds center and clamps minimum distance to 80
  const autoCam = computeAutoCamera({ center: [10, -12, 5], radius: 50 });
  assert.equal(autoCam.yaw, Math.PI / 4);
  assert.equal(autoCam.pitch, 0.48);
  assert.equal(autoCam.distance, 140);
  assert.deepEqual(autoCam.target, [10, -12, 5]);

  const minCam = computeAutoCamera({ center: [0, 0, 0], radius: 10 });
  assert.equal(minCam.distance, 80);
});

test("ldraw_3d.js buildBoxFaces builds hollow undersides, 10-sided studs on [-4, 0], anti-stud tubes, and caps large baseplates", async () => {
  const { buildBoxFaces } = await import(new URL("../public/js/ldraw_3d.js", import.meta.url).href);

  // 1x1 tile (20x8x20, studs: false) -> hollow underside (>6 faces), no studs, inner faces, Y in [0, 8]
  const tileFaces = buildBoxFaces({
    pos: [0, 0, 0],
    rot: [1, 0, 0, 0, 1, 0, 0, 0, 1],
    dims: [20, 8, 20],
    hex: "#c91a09",
    alpha: 1,
    status: "ok",
    step: 1,
    studs: false,
  });
  assert.ok(tileFaces.length > 6);
  assert.ok(tileFaces.every((f) => f.isStud === false));
  assert.ok(tileFaces.some((f) => f.isInner === true));
  const tileYs = tileFaces.flatMap((f) => f.verts.map((v) => v[1]));
  assert.ok(tileYs.every((y) => y >= 0 && y <= 8));

  // 1x2 brick (40x24x20, studs: true) -> 2 smooth 10-sided stud tops, inner pin + hollow underside, Y in [-4, 24]
  const brick1x2Faces = buildBoxFaces({
    pos: [0, 0, 0],
    rot: [1, 0, 0, 0, 1, 0, 0, 0, 1],
    dims: [40, 24, 20],
    hex: "#0055bf",
    alpha: 1,
    status: "ok",
    step: 1,
    studs: true,
  });
  const brick1x2StudTops = brick1x2Faces.filter((f) => f.isStud && f.verts.length === 10);
  assert.equal(brick1x2StudTops.length, 2);
  assert.ok(brick1x2Faces.some((f) => f.isInner === true));
  const brick1x2Ys = brick1x2Faces.flatMap((f) => f.verts.map((v) => v[1]));
  assert.ok(brick1x2Ys.every((y) => y >= -4 && y <= 24));

  // 2x4 brick (80x24x40, studs: true) -> 8 smooth 10-sided stud tops on [-4, 0], hollow underside + 3 anti-stud tubes, Y in [-4, 24]
  const brick2x4Faces = buildBoxFaces({
    pos: [0, 0, 0],
    rot: [1, 0, 0, 0, 1, 0, 0, 0, 1],
    dims: [80, 24, 40],
    hex: "#f2cd37",
    alpha: 1,
    status: "ok",
    step: 1,
    studs: true,
  });
  const brick2x4StudTops = brick2x4Faces.filter((f) => f.isStud && f.verts.length === 10);
  assert.equal(brick2x4StudTops.length, 8);
  const brick2x4StudYs = brick2x4Faces.filter((f) => f.isStud).flatMap((f) => f.verts.map((v) => v[1]));
  assert.ok(brick2x4StudYs.every((y) => y >= -4 && y <= 0));
  assert.ok(brick2x4Faces.some((f) => f.isInner === true));
  const brick2x4Ys = brick2x4Faces.flatMap((f) => f.verts.map((v) => v[1]));
  assert.ok(brick2x4Ys.every((y) => y >= -4 && y <= 24));

  // 32x32 large baseplate (640x8x640, studs: true) -> capped to lightweight 6-face solid box, zero studs, zero inner faces
  const baseplateFaces = buildBoxFaces({
    pos: [0, 0, 0],
    rot: [1, 0, 0, 0, 1, 0, 0, 0, 1],
    dims: [640, 8, 640],
    hex: "#237841",
    alpha: 1,
    status: "ok",
    step: 1,
    studs: true,
  });
  assert.equal(baseplateFaces.length, 6);
  assert.ok(baseplateFaces.every((f) => !f.isStud));
  assert.ok(baseplateFaces.every((f) => !f.isInner));
});
