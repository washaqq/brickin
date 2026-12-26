(function (globalScope) {
  const SUPPORTED_LANGS = ["en", "tr"];
  const DEFAULT_LANG = "en";
  const STORAGE_KEY = "app_lang";

  const LEGACY_CATEGORY_ALIASES = {
    Markalar: "Brands",
    "Uyumluluk Sistemi": "Compatibility System",
    Kategoriler: "Categories",
    "Set Bağlantısı": "Set Connection",
    Kondisyon: "Condition",
    "Set Tamlık Durumu": "Set Completeness",
    "Kutu / Kitapçık": "Box / Manual",
    "Temin Durumu": "Procurement Status",
    "Öncelik": "Priority",
    "Kaynak Türü": "Source Type",
    "Çıkış Nedeni": "Removal Reason",
    "Emanet Türü": "Loan Type",
    "Renk Tonları": "Color Shades",
  };

  let currentLang = DEFAULT_LANG;
  let defaultLang = DEFAULT_LANG;
  const localeCache = {};
  let dynamicValueMap = {};
  let dynamicShadeItems = [];

  function setDynamicLookups(lookups) {
    dynamicValueMap = {};
    dynamicShadeItems = [];
    if (!lookups || typeof lookups !== "object") return;
    Object.keys(lookups).forEach((cat) => {
      const items = lookups[cat];
      if (!Array.isArray(items)) return;
      items.forEach((item) => {
        if (!item || !item.value) return;
        const mergedLabels = {};
        if (item.labels && typeof item.labels === "object") {
          Object.keys(item.labels).forEach((lk) => {
            const lv = String(item.labels[lk] || "").trim();
            if (lv) mergedLabels[String(lk).toLowerCase()] = lv;
          });
        }
        const trLbl = String(item.label_tr || "").trim();
        const enLbl = String(item.label_en || "").trim();
        if (trLbl && !mergedLabels.tr) mergedLabels.tr = trLbl;
        if (enLbl && !mergedLabels.en) mergedLabels.en = enLbl;
        const entry = {
          value: String(item.value),
          label_tr: mergedLabels.tr || trLbl,
          label_en: mergedLabels.en || enLbl,
          labels: mergedLabels,
          parent_key: String(item.parent_key || "").trim(),
        };
        const labelKeys = Object.keys(mergedLabels);
        if (labelKeys.length > 0) {
          dynamicValueMap[entry.value] = entry;
          labelKeys.forEach((lk) => {
            dynamicValueMap[mergedLabels[lk]] = entry;
          });
        }
        if (cat === "Color Shades" || cat === "Renk Tonları") {
          dynamicShadeItems.push(entry);
        }
      });
    });
  }

  function pickDynamicLabel(entry) {
    if (!entry) return "";
    const labels = entry.labels || {};
    if (labels[currentLang]) return labels[currentLang];
    if (defaultLang && labels[defaultLang]) return labels[defaultLang];
    if (currentLang === "tr") {
      return entry.label_tr || entry.label_en || Object.values(labels)[0] || entry.value;
    }
    return entry.label_en || entry.label_tr || Object.values(labels)[0] || entry.value;
  }

  // Built-in TR/EN alias table for standard color names & shades so tColorShade
  // works cleanly even when only one locale dictionary is loaded in cache.
  const COLOR_ALIAS_MAP = {
    // Families (TR + EN)
    beyaz: "family:white",
    white: "family:white",
    siyah: "family:black",
    black: "family:black",
    gri: "family:gray",
    gray: "family:gray",
    grey: "family:gray",
    "kırmızı": "family:red",
    kirmizi: "family:red",
    red: "family:red",
    turuncu: "family:orange",
    orange: "family:orange",
    "sarı": "family:yellow",
    sari: "family:yellow",
    yellow: "family:yellow",
    "yeşil": "family:green",
    yesil: "family:green",
    green: "family:green",
    mavi: "family:blue",
    blue: "family:blue",
    mor: "family:purple",
    purple: "family:purple",
    pembe: "family:pink",
    pink: "family:pink",
    kahverengi: "family:brown_tan",
    brown: "family:brown_tan",
    "kahverengi & bej": "family:brown_tan",
    "brown & tan": "family:brown_tan",
    "şeffaf": "family:transparent",
    seffaf: "family:transparent",
    transparent: "family:transparent",
    "metalik & sedef": "family:metallic_pearl",
    "metallic & pearl": "family:metallic_pearl",
    "çok renkli / diğer": "family:multicolor_other",
    "multicolor / other": "family:multicolor_other",
    // Common Shades (TR + EN)
    "saf beyaz": "shade:pure_white",
    "pure white": "shade:pure_white",
    "kırık beyaz": "shade:off_white",
    "off-white": "shade:off_white",
    "süt beyazı": "shade:milky_white",
    "milky white": "shade:milky_white",
    "karanlıkta parlayan": "shade:glow_in_dark",
    "glow in the dark": "shade:glow_in_dark",
    "parlak siyah": "shade:gloss_black",
    "gloss black": "shade:gloss_black",
    "mat siyah": "shade:matte_black",
    "matte black": "shade:matte_black",
    "açık mavimsi gri": "shade:light_bluish_gray",
    "light bluish gray": "shade:light_bluish_gray",
    "light bluish grey": "shade:light_bluish_gray",
    "koyu mavimsi gri": "shade:dark_bluish_gray",
    "dark bluish gray": "shade:dark_bluish_gray",
    "dark bluish grey": "shade:dark_bluish_gray",
    "açık gri": "shade:light_gray",
    "acik gri": "shade:light_gray",
    "light gray": "shade:light_gray",
    "light grey": "shade:light_gray",
    "koyu gri": "shade:dark_gray",
    "dark gray": "shade:dark_gray",
    "dark grey": "shade:dark_gray",
    "panzer grisi": "shade:panzer_gray",
    "panzer gray": "shade:panzer_gray",
    "parlak kırmızı": "shade:bright_red",
    "bright red": "shade:bright_red",
    "koyu kırmızı": "shade:dark_red",
    "dark red": "shade:dark_red",
    "koyu kızıl": "shade:crimson",
    crimson: "shade:crimson",
    "gövde kırmızısı": "shade:hull_red",
    "hull red": "shade:hull_red",
    mercan: "shade:coral",
    coral: "shade:coral",
    "parlak turuncu": "shade:bright_orange",
    "bright orange": "shade:bright_orange",
    "koyu turuncu": "shade:dark_orange",
    "dark orange": "shade:dark_orange",
    "orta turuncu": "shade:medium_orange",
    "medium orange": "shade:medium_orange",
    "şeftali": "shade:peach",
    peach: "shade:peach",
    "parlak sarı": "shade:bright_yellow",
    "bright yellow": "shade:bright_yellow",
    "açık sarı": "shade:light_yellow",
    "light yellow": "shade:light_yellow",
    "koyu sarı": "shade:dark_yellow",
    "dark yellow": "shade:dark_yellow",
    hardal: "shade:mustard",
    mustard: "shade:mustard",
    "parlak yeşil": "shade:bright_green",
    "bright green": "shade:bright_green",
    "koyu yeşil": "shade:dark_green",
    "dark green": "shade:dark_green",
    "limon yeşili": "shade:lime",
    lime: "shade:lime",
    "zeytin yeşili": "shade:olive_drab",
    "olive drab": "shade:olive_drab",
    "kum yeşili": "shade:sand_green",
    "sand green": "shade:sand_green",
    "çimen yeşili": "shade:grass_green",
    "grass green": "shade:grass_green",
    "parlak mavi": "shade:bright_blue",
    "bright blue": "shade:bright_blue",
    "koyu mavi": "shade:dark_blue",
    "dark blue": "shade:dark_blue",
    "açık mavi": "shade:light_blue",
    "light blue": "shade:light_blue",
    turkuaz: "shade:turquoise",
    turquoise: "shade:turquoise",
    "kum mavisi": "shade:sand_blue",
    "sand blue": "shade:sand_blue",
    "bebek mavisi": "shade:baby_blue",
    "baby blue": "shade:baby_blue",
    "koyu mor": "shade:dark_purple",
    "dark purple": "shade:dark_purple",
    lavanta: "shade:lavender",
    lavender: "shade:lavender",
    macenta: "shade:magenta",
    magenta: "shade:magenta",
    lila: "shade:lilac",
    lilac: "shade:lilac",
    "parlak pembe": "shade:bright_pink",
    "bright pink": "shade:bright_pink",
    "açık pembe": "shade:light_pink",
    "light pink": "shade:light_pink",
    "koyu pembe": "shade:dark_pink",
    "dark pink": "shade:dark_pink",
    "gül pembesi": "shade:rose",
    rose: "shade:rose",
    "kızıl kahverengi": "shade:reddish_brown",
    "reddish brown": "shade:reddish_brown",
    "koyu kahverengi": "shade:dark_brown",
    "dark brown": "shade:dark_brown",
    bej: "shade:tan",
    tan: "shade:tan",
    "bej / tan": "shade:tan",
    "koyu bej": "shade:dark_tan",
    "dark tan": "shade:dark_tan",
    "koyu bej / dark tan": "shade:dark_tan",
    "çöl kumu": "shade:desert_sand",
    "desert sand": "shade:desert_sand",
    nuga: "shade:nougat",
    nougat: "shade:nougat",
    "nuga / ten rengi": "shade:nougat",
    "şeffaf renksiz": "shade:trans_clear",
    "trans-clear": "shade:trans_clear",
    "transparent clear": "shade:trans_clear",
    "şeffaf kırmızı": "shade:trans_red",
    "seffaf kirmizi": "shade:trans_red",
    "trans-red": "shade:trans_red",
    "transparent red": "shade:trans_red",
    "şeffaf mavi": "shade:trans_blue",
    "trans-blue": "shade:trans_blue",
    "transparent blue": "shade:trans_blue",
    "şeffaf yeşil": "shade:trans_green",
    "trans-green": "shade:trans_green",
    "transparent green": "shade:trans_green",
    "şeffaf sarı": "shade:trans_yellow",
    "trans-yellow": "shade:trans_yellow",
    "transparent yellow": "shade:trans_yellow",
    "şeffaf turuncu": "shade:trans_orange",
    "trans-orange": "shade:trans_orange",
    "transparent orange": "shade:trans_orange",
    "şeffaf siyah": "shade:trans_black",
    "şeffaf siyah / füme": "shade:trans_black",
    "trans-black": "shade:trans_black",
    "şeffaf neon": "shade:trans_neon",
    "trans-neon": "shade:trans_neon",
    "sedef altın": "shade:pearl_gold",
    "pearl gold": "shade:pearl_gold",
    "sedef koyu gri": "shade:pearl_dark_gray",
    "pearl dark gray": "shade:pearl_dark_gray",
    "metalik gümüş": "shade:metallic_silver",
    "metallic silver": "shade:metallic_silver",
    "metalik altın": "shade:metallic_gold",
    "metallic gold": "shade:metallic_gold",
    "krom gümüş": "shade:chrome_silver",
    "chrome silver": "shade:chrome_silver",
    gunmetal: "shade:gunmetal",
    "silah metalik / gunmetal": "shade:gunmetal",
    "bakır": "shade:copper",
    copper: "shade:copper",
    kamuflaj: "shade:camouflage",
    camouflage: "shade:camouflage",
    "baskılı / desenli": "shade:printed",
    printed: "shade:printed",
    "mermer / karışık": "shade:marbled",
    marbled: "shade:marbled",
  };

  function trLower(val) {
    return String(val ?? "").toLocaleLowerCase("tr-TR");
  }

  function normalizeLang(lang) {
    if (!lang) return DEFAULT_LANG;
    const raw = String(lang).trim().toLowerCase();
    const base = raw.split(/[-_]/)[0];
    return SUPPORTED_LANGS.includes(base) ? base : DEFAULT_LANG;
  }

  function setDefaultLanguage(lang) {
    defaultLang = normalizeLang(lang || DEFAULT_LANG);
    return defaultLang;
  }

  function getDefaultLanguage() {
    return defaultLang;
  }

  function detectInitialLang(serverDefaultLang) {
    if (serverDefaultLang && SUPPORTED_LANGS.includes(String(serverDefaultLang).trim().toLowerCase())) {
      setDefaultLanguage(serverDefaultLang);
    }
    try {
      if (typeof localStorage !== "undefined" && localStorage) {
        const saved = localStorage.getItem(STORAGE_KEY);
        if (saved && SUPPORTED_LANGS.includes(saved.trim().toLowerCase())) {
          return saved.trim().toLowerCase();
        }
      }
    } catch {
      // Ignore storage access errors
    }

    if (serverDefaultLang && SUPPORTED_LANGS.includes(String(serverDefaultLang).trim().toLowerCase())) {
      return String(serverDefaultLang).trim().toLowerCase();
    }

    try {
      if (typeof navigator !== "undefined" && navigator && navigator.language) {
        const nav = String(navigator.language).trim().toLowerCase();
        return nav.startsWith("tr") ? "tr" : "en";
      }
    } catch {
      // Ignore navigator errors
    }

    return defaultLang || DEFAULT_LANG;
  }

  function resolveKey(dict, key) {
    if (!dict || !key) return undefined;
    if (Object.prototype.hasOwnProperty.call(dict, key)) {
      return dict[key];
    }
    const parts = String(key).split(".");
    let cur = dict;
    for (let i = 0; i < parts.length; i += 1) {
      if (cur === null || cur === undefined || typeof cur !== "object") {
        return undefined;
      }
      const part = parts[i];
      if (!Object.prototype.hasOwnProperty.call(cur, part)) {
        return undefined;
      }
      cur = cur[part];
    }
    return cur;
  }

  function interpolate(template, params) {
    if (typeof template !== "string") return String(template ?? "");
    if (!params || typeof params !== "object") return template;
    return template.replace(/\{([a-zA-Z0-9_]+)\}/g, (match, name) => {
      if (Object.prototype.hasOwnProperty.call(params, name) && params[name] !== undefined && params[name] !== null) {
        return String(params[name]);
      }
      return match;
    });
  }

  async function loadLocale(lang) {
    const target = normalizeLang(lang);
    const url = `/locales/${target}.json`;
    let res;
    try {
      res = await fetch(url, { cache: "no-store" });
    } catch {
      res = await fetch(url);
    }
    if (!res || !res.ok) {
      throw new Error(`Failed to load locale: ${target}`);
    }
    const dict = await res.json();
    localeCache[target] = dict;
    currentLang = target;
    return dict;
  }

  function setLocaleData(lang, dict) {
    const target = normalizeLang(lang);
    localeCache[target] = dict || {};
    currentLang = target;
    return localeCache[target];
  }

  function getLanguage() {
    return currentLang;
  }

  function t(key, params = {}) {
    const dict = localeCache[currentLang] || localeCache[DEFAULT_LANG];
    const val = resolveKey(dict, key);
    if (typeof val === "string") {
      return interpolate(val, params);
    }
    if (typeof console !== "undefined" && console.warn) {
      console.warn(`[i18n] Missing translation key "${key}" for lang "${currentLang}"`);
    }
    return String(key);
  }

  function tCategory(canonicalCat) {
    if (!canonicalCat) return "";
    const key = String(canonicalCat);
    const dict = localeCache[currentLang] || localeCache[DEFAULT_LANG];
    const categories = dict && dict.lookupCategories;
    if (categories) {
      if (Object.prototype.hasOwnProperty.call(categories, key)) {
        return categories[key];
      }
      const mapped = LEGACY_CATEGORY_ALIASES[key];
      if (mapped && Object.prototype.hasOwnProperty.call(categories, mapped)) {
        return categories[mapped];
      }
    }
    return key;
  }

  function tValue(canonicalVal) {
    if (canonicalVal === null || canonicalVal === undefined || canonicalVal === "") return "";
    const key = String(canonicalVal);
    const dict = localeCache[currentLang] || localeCache[DEFAULT_LANG];
    const values = dict && dict.lookupValues;
    if (Object.prototype.hasOwnProperty.call(dynamicValueMap, key)) {
      const entry = dynamicValueMap[key];
      const exactDyn = entry.labels && entry.labels[currentLang];
      if (exactDyn) return exactDyn;
      if (values && Object.prototype.hasOwnProperty.call(values, entry.value)) {
        return values[entry.value];
      }
      if (values && Object.prototype.hasOwnProperty.call(values, key)) {
        return values[key];
      }
      const dyn = pickDynamicLabel(entry);
      if (dyn) return dyn;
    }
    if (values && Object.prototype.hasOwnProperty.call(values, key)) {
      return values[key];
    }
    const cachedLangs = Object.keys(localeCache);
    for (let i = 0; i < cachedLangs.length; i += 1) {
      const otherValues = localeCache[cachedLangs[i]] && localeCache[cachedLangs[i]].lookupValues;
      if (!otherValues) continue;
      const keys = Object.keys(otherValues);
      for (let j = 0; j < keys.length; j += 1) {
        const canonical = keys[j];
        if (otherValues[canonical] === key && values && Object.prototype.hasOwnProperty.call(values, canonical)) {
          return values[canonical];
        }
      }
    }
    return key;
  }

  function tColorFamily(familyId) {
    if (familyId === null || familyId === undefined || familyId === "") return "";
    const key = String(familyId).trim();
    if (!key) return "";
    const dict = localeCache[currentLang] || localeCache[DEFAULT_LANG];
    const families = dict && dict.colorFamilies;
    if (families && Object.prototype.hasOwnProperty.call(families, key)) {
      return families[key];
    }
    return key;
  }

  function tColorShade(rawShade) {
    if (rawShade === null || rawShade === undefined || rawShade === "") return "";
    const trimmed = String(rawShade).trim();
    if (!trimmed) return "";

    const normTr = trLower(trimmed);
    const normEn = trimmed.toLowerCase();

    // 0. Dynamic user-defined custom color shades (Renk Tonları)
    for (let i = 0; i < dynamicShadeItems.length; i += 1) {
      const item = dynamicShadeItems[i];
      const lbls = item.labels || {};
      const matchedLabel = Object.keys(lbls).some((lk) => {
        const lv = lbls[lk];
        return lv && (trLower(lv) === normTr || lv.toLowerCase() === normEn);
      });
      if (
        item.value === trimmed ||
        trLower(item.value) === normTr ||
        (item.label_tr && trLower(item.label_tr) === normTr) ||
        (item.label_en && item.label_en.toLowerCase() === normEn) ||
        matchedLabel
      ) {
        return pickDynamicLabel(item);
      }
    }

    const dict = localeCache[currentLang] || localeCache[DEFAULT_LANG];
    const shades = dict && dict.colorShades;
    const families = dict && dict.colorFamilies;

    // 1. Canonical shade key (e.g. "light_gray", "trans_red")
    if (shades && Object.prototype.hasOwnProperty.call(shades, trimmed)) {
      return shades[trimmed];
    }

    // 2. Canonical family key passed as shade
    if (families && Object.prototype.hasOwnProperty.call(families, trimmed)) {
      return families[trimmed];
    }

    // 3. Standard TR/EN color or shade alias lookup
    const mapped = COLOR_ALIAS_MAP[normTr] || COLOR_ALIAS_MAP[normEn];
    if (mapped) {
      if (mapped.startsWith("family:")) {
        return tColorFamily(mapped.slice(7));
      }
      if (mapped.startsWith("shade:")) {
        const shadeKey = mapped.slice(6);
        if (shades && Object.prototype.hasOwnProperty.call(shades, shadeKey)) {
          return shades[shadeKey];
        }
      }
    }

    // 4. Reverse lookup across any cached locales
    const cachedLangs = Object.keys(localeCache);
    for (let i = 0; i < cachedLangs.length; i += 1) {
      const otherDict = localeCache[cachedLangs[i]];
      if (!otherDict) continue;
      if (otherDict.colorShades) {
        const sKeys = Object.keys(otherDict.colorShades);
        for (let j = 0; j < sKeys.length; j += 1) {
          const sk = sKeys[j];
          const sv = otherDict.colorShades[sk];
          if (trLower(sv) === normTr || String(sv).toLowerCase() === normEn) {
            if (shades && Object.prototype.hasOwnProperty.call(shades, sk)) {
              return shades[sk];
            }
          }
        }
      }
      if (otherDict.colorFamilies) {
        const fKeys = Object.keys(otherDict.colorFamilies);
        for (let j = 0; j < fKeys.length; j += 1) {
          const fk = fKeys[j];
          const fv = otherDict.colorFamilies[fk];
          if (trLower(fv) === normTr || String(fv).toLowerCase() === normEn) {
            return tColorFamily(fk);
          }
        }
      }
    }

    // 5. Custom user text — preserve as-is
    return trimmed;
  }

  function applyDomTranslations(root, opts) {
    const doc = typeof document !== "undefined" ? document : null;
    const scope = root || doc;
    if (!scope) return;
    const options = opts || {};

    scope.querySelectorAll("[data-i18n]").forEach((el) => {
      const key = el.getAttribute("data-i18n");
      if (key) el.textContent = t(key);
    });

    scope.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
      const key = el.getAttribute("data-i18n-placeholder");
      if (key) el.setAttribute("placeholder", t(key));
    });

    scope.querySelectorAll("[data-i18n-title]").forEach((el) => {
      const key = el.getAttribute("data-i18n-title");
      if (key) el.setAttribute("title", t(key));
    });

    scope.querySelectorAll("[data-i18n-aria-label]").forEach((el) => {
      const key = el.getAttribute("data-i18n-aria-label");
      if (key) el.setAttribute("aria-label", t(key));
    });

    if (doc && (!root || root === doc)) {
      if (doc.documentElement) {
        doc.documentElement.lang = currentLang;
      }
      if (options.updateTitle !== false && (options.forceTitle || !doc.title)) {
        doc.title = t("app.title");
      }
    }
  }

  function persistLangCookie(lang) {
    try {
      if (typeof document !== "undefined" && document && typeof document.cookie === "string") {
        document.cookie = `app_lang=${encodeURIComponent(lang)}; Path=/; Max-Age=31536000; SameSite=Lax`;
      }
    } catch {
      // Ignore cookie errors in restricted environments
    }
  }

  async function setLanguage(lang) {
    const target = normalizeLang(lang);
    await loadLocale(target);
    try {
      if (typeof localStorage !== "undefined" && localStorage) {
        localStorage.setItem(STORAGE_KEY, target);
      }
    } catch {
      // Ignore storage errors
    }
    persistLangCookie(target);
    applyDomTranslations(null, { forceTitle: true });
    return target;
  }

  function hydrateFromBootstrap(lang, dict) {
    if (!dict || typeof dict !== "object") return false;
    const norm = normalizeLang(lang);
    localeCache[norm] = dict;
    currentLang = norm;
    try {
      if (typeof localStorage !== "undefined" && localStorage && !localStorage.getItem(STORAGE_KEY)) {
        localStorage.setItem(STORAGE_KEY, norm);
      }
    } catch {
      // Ignore storage errors
    }
    persistLangCookie(norm);
    return true;
  }

  async function initI18n() {
    const lang = detectInitialLang();
    await loadLocale(lang);
    try {
      if (typeof localStorage !== "undefined" && localStorage && !localStorage.getItem(STORAGE_KEY)) {
        localStorage.setItem(STORAGE_KEY, lang);
      }
    } catch {
      // Ignore storage errors
    }
    persistLangCookie(lang);
    applyDomTranslations(null, { forceTitle: false });
    return lang;
  }

  const I18n = {
    SUPPORTED_LANGS,
    DEFAULT_LANG,
    STORAGE_KEY,
    normalizeLang,
    detectInitialLang,
    hydrateFromBootstrap,
    initI18n,
    loadLocale,
    setLocaleData,
    setDynamicLookups,
    setDefaultLanguage,
    getDefaultLanguage,
    setLanguage,
    getLanguage,
    t,
    tCategory,
    tValue,
    tColorFamily,
    tColorShade,
    applyDomTranslations,
  };

  if (typeof globalScope !== "undefined") {
    globalScope.I18n = I18n;
  }
  if (typeof module !== "undefined" && module.exports) {
    module.exports = I18n;
  }
})(typeof globalThis !== "undefined" ? globalThis : typeof window !== "undefined" ? window : this);
