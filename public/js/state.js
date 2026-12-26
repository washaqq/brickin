export const COLOR_SHADES_CATEGORY = "Color Shades";

export const state = {
  auth: null,
  activeWarehouse: null,
  warehouses: [],
  locations: [],
  permissions: {},
  summary: null,
  portfolio: null,
  lookups: {},
  parts: [],
  sets: [],
  missing: [],
  loans: [],
  removals: [],
  settings: null,
  branding: null,
  rssItems: [],
  rssSourcesStatus: [],
  rssLoaded: false,
  selectedShadeFamily: "gray",
  activeTab: "ozet",
  activeTakipSubtab: "loans",
  activeReportSubtab: "purchases",
  activeSettingsSection: "general",
  lastNonSettingsTab: "ozet",
  kpiActions: [],
};

export const uiState = {
  deferredInstallPrompt: null,
  activePhotoState: null,
  activeReceiptPhotoState: null,
  activeBrandLogoState: null,
  activeManualState: null,
  activeDetailContext: null,
  activeModalCleanup: null,
  calendarYear: new Date().getFullYear(),
  calendarMonth: new Date().getMonth(),
  selectedPartIds: new Set(),
  selectedSetIds: new Set(),
  missingBrickognizePending: null,
};

export const COLOR_MAP = {
  "sar\u0131": "#facc15",
  yellow: "#facc15",
  "ye\u015fil": "#22c55e",
  green: "#22c55e",
  "a\u00e7\u0131k gri": "#cbd5e1",
  "light gray": "#cbd5e1",
  "light grey": "#cbd5e1",
  gri: "#94a3b8",
  gray: "#94a3b8",
  grey: "#94a3b8",
  "koyu gri": "#475569",
  "dark gray": "#475569",
  "dark grey": "#475569",
  "\u015feffaf k\u0131rm\u0131z\u0131": "rgba(239, 68, 68, 0.65)",
  "trans-red": "rgba(239, 68, 68, 0.65)",
  "transparent red": "rgba(239, 68, 68, 0.65)",
  "k\u0131rm\u0131z\u0131": "#ef4444",
  red: "#ef4444",
  mavi: "#3b82f6",
  blue: "#3b82f6",
  "a\u00e7\u0131k mavi": "#60a5fa",
  "light blue": "#60a5fa",
  beyaz: "#ffffff",
  white: "#ffffff",
  siyah: "#0f172a",
  black: "#0f172a",
  turuncu: "#f97316",
  orange: "#f97316",
  kahverengi: "#854d0e",
  brown: "#854d0e",
  mor: "#a855f7",
  purple: "#a855f7",
  pembe: "#ec4899",
  pink: "#ec4899",
};

export const COLOR_FAMILY_ORDER = [
  "white",
  "black",
  "gray",
  "red",
  "orange",
  "yellow",
  "green",
  "blue",
  "purple",
  "pink",
  "brown_tan",
  "transparent",
  "metallic_pearl",
  "multicolor_other",
];

export const COLOR_FAMILY_META = {
  white: {
    swatch: "#ffffff",
    cls: "",
    shades: ["pure_white", "off_white", "milky_white", "glow_in_dark"],
  },
  black: {
    swatch: "#0f172a",
    cls: "",
    shades: ["gloss_black", "matte_black"],
  },
  gray: {
    swatch: "#94a3b8",
    cls: "",
    shades: ["light_bluish_gray", "dark_bluish_gray", "light_gray", "dark_gray", "panzer_gray"],
  },
  red: {
    swatch: "#ef4444",
    cls: "",
    shades: ["bright_red", "dark_red", "crimson", "hull_red", "coral"],
  },
  orange: {
    swatch: "#f97316",
    cls: "",
    shades: ["bright_orange", "dark_orange", "medium_orange", "peach"],
  },
  yellow: {
    swatch: "#facc15",
    cls: "",
    shades: ["bright_yellow", "light_yellow", "dark_yellow", "mustard"],
  },
  green: {
    swatch: "#22c55e",
    cls: "",
    shades: ["bright_green", "dark_green", "lime", "olive_drab", "sand_green", "grass_green"],
  },
  blue: {
    swatch: "#3b82f6",
    cls: "",
    shades: ["bright_blue", "dark_blue", "light_blue", "turquoise", "sand_blue", "baby_blue"],
  },
  purple: {
    swatch: "#a855f7",
    cls: "",
    shades: ["dark_purple", "lavender", "magenta", "lilac"],
  },
  pink: {
    swatch: "#ec4899",
    cls: "",
    shades: ["bright_pink", "light_pink", "dark_pink", "rose"],
  },
  brown_tan: {
    swatch: "#854d0e",
    cls: "",
    shades: ["reddish_brown", "dark_brown", "tan", "dark_tan", "desert_sand", "nougat"],
  },
  transparent: {
    swatch: "rgba(186, 230, 253, 0.55)",
    cls: "swatch-transparent",
    shades: ["trans_clear", "trans_red", "trans_blue", "trans_green", "trans_yellow", "trans_orange", "trans_black", "trans_neon"],
  },
  metallic_pearl: {
    swatch: "linear-gradient(135deg, #f8fafc 0%, #cbd5e1 45%, #d97706 100%)",
    cls: "swatch-metallic",
    shades: ["pearl_gold", "pearl_dark_gray", "metallic_silver", "metallic_gold", "chrome_silver", "gunmetal", "copper"],
  },
  multicolor_other: {
    swatch: "conic-gradient(#ef4444, #facc15, #22c55e, #3b82f6, #a855f7, #ef4444)",
    cls: "swatch-multicolor",
    shades: ["camouflage", "printed", "marbled", "other"],
  },
};

export function t(key, params) {
  return window.I18n ? window.I18n.t(key, params) : String(key);
}

export function tCat(cat) {
  return window.I18n ? window.I18n.tCategory(cat) : String(cat ?? "");
}

export function tVal(val) {
  return window.I18n ? window.I18n.tValue(val) : String(val ?? "");
}

export function tColorFamily(familyId) {
  return window.I18n ? window.I18n.tColorFamily(familyId) : String(familyId ?? "");
}

export function tColorShade(rawShade) {
  return window.I18n ? window.I18n.tColorShade(rawShade) : String(rawShade ?? "");
}

export function currentLang() {
  return window.I18n ? window.I18n.getLanguage() : "en";
}

export function lookupValues(category) {
  return (state.lookups[category] || []).map((x) => x.value);
}

export function isCatalogLookupEnabled() {
  const s = state.settings;
  if (!s) return false;
  return Boolean(
    (s.rebrickable_enabled && s.has_rebrickable_key) ||
    (s.brickset_enabled && s.has_brickset_key)
  );
}

export function isBrickognizeEnabled() {
  return Boolean(state.settings?.brickognize_enabled);
}

export function can(feature) {
  if (!state.auth || state.auth.auth_mode !== "auth") return true;
  return Boolean(state.permissions?.[feature]);
}

export function isOwner() {
  if (!state.auth || state.auth.auth_mode !== "auth") return true;
  return state.auth.role === "owner";
}

export function isPlatformAdmin() {
  return !state.auth || state.auth.auth_mode !== "auth" || Boolean(state.auth.user?.is_platform_admin);
}

export function resetPartsFilters() {
  document.getElementById("parts-search").value = "";
  document.getElementById("parts-filter-brand").value = "";
  document.getElementById("parts-filter-color-family").value = "";
  document.getElementById("parts-filter-category").value = "";
  document.getElementById("parts-filter-connection").value = "";
}

export function resetSetsFilters() {
  document.getElementById("sets-search").value = "";
  document.getElementById("sets-filter-brand").value = "";
  document.getElementById("sets-filter-completeness").value = "";
}

export function resetMissingFilters() {
  document.getElementById("missing-search").value = "";
  document.getElementById("missing-filter-brand").value = "";
  document.getElementById("missing-filter-color-family").value = "";
  document.getElementById("missing-filter-status").value = "";
  document.getElementById("missing-filter-priority").value = "";
}

const VALID_TABS = new Set(["ozet", "parcalar", "setler", "eksikler", "takip", "raporlar", "ayarlar", "ldraw"]);
const VALID_TAKIP_SUBTABS = new Set(["loans", "calendar", "removals"]);
const VALID_REPORT_SUBTABS = new Set(["purchases", "valuation", "inventory", "loans"]);
const VALID_SETTINGS_SECTIONS = new Set([
  "account",
  "warehouse",
  "general",
  "lists",
  "branding",
  "admin",
  "integrations",
  "feeds",
  "labels",
  "data",
  "about",
]);
const TAB_TO_HASH = {
  ozet: "summary",
  parcalar: "parts",
  setler: "sets",
  eksikler: "missing",
  takip: "tracking",
  raporlar: "reports",
  ayarlar: "settings",
  ldraw: "ldraw",
};
const HASH_TO_TAB = {
  summary: "ozet",
  ozet: "ozet",
  parts: "parcalar",
  parcalar: "parcalar",
  sets: "setler",
  setler: "setler",
  missing: "eksikler",
  eksikler: "eksikler",
  tracking: "takip",
  takip: "takip",
  reports: "raporlar",
  raporlar: "raporlar",
  lists: "ayarlar",
  listeler: "ayarlar",
  settings: "ayarlar",
  ayarlar: "ayarlar",
  ldraw: "ldraw",
};

function syncUrlHash() {
  if (typeof window === "undefined") return;
  const baseSlug = TAB_TO_HASH[state.activeTab] || "summary";
  let targetHash = `#${baseSlug}`;
  if (state.activeTab === "takip" && state.activeTakipSubtab !== "loans") {
    targetHash = `#${baseSlug}/${state.activeTakipSubtab}`;
  } else if (state.activeTab === "raporlar" && state.activeReportSubtab !== "purchases") {
    targetHash = `#${baseSlug}/${state.activeReportSubtab}`;
  } else if (state.activeTab === "ayarlar" && state.activeSettingsSection !== "general") {
    targetHash = `#${baseSlug}/${state.activeSettingsSection}`;
  }
  if (window.location.hash !== targetHash) {
    window.history.replaceState(null, "", targetHash);
  }
}

export function setActiveTab(tabId, { updateHash = true } = {}) {
  const safeTab = VALID_TABS.has(tabId) ? tabId : "ozet";
  state.activeTab = safeTab;
  if (safeTab !== "ayarlar") {
    state.lastNonSettingsTab = safeTab;
  }
  document.querySelectorAll(".tab").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === safeTab);
  });
  const activeTabEl = document.querySelector("#main-tabs .tab.active");
  if (typeof activeTabEl?.scrollIntoView === "function") activeTabEl.scrollIntoView({ inline: "center", block: "nearest", behavior: "instant" });
  document.getElementById("btn-open-settings")?.classList.toggle("active", safeTab === "ayarlar");
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `tab-${safeTab}`);
  });
  if (safeTab === "takip") {
    setTakipSubtab(state.activeTakipSubtab, { updateHash: false });
  }
  if (updateHash) syncUrlHash();
}

export function setTakipSubtab(subtab, { updateHash = true } = {}) {
  const safeSubtab = VALID_TAKIP_SUBTABS.has(subtab) ? subtab : "loans";
  state.activeTakipSubtab = safeSubtab;
  document.querySelectorAll(".subtab").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.subtab === safeSubtab);
  });
  document.getElementById("takip-loans-panel")?.classList.toggle("active", safeSubtab === "loans");
  document.getElementById("takip-calendar-panel")?.classList.toggle("active", safeSubtab === "calendar");
  document.getElementById("takip-removals-panel")?.classList.toggle("active", safeSubtab === "removals");
  if (updateHash && state.activeTab === "takip") syncUrlHash();
}

export function setReportSubtab(subtab, { updateHash = true } = {}) {
  const safeSubtab = VALID_REPORT_SUBTABS.has(subtab) ? subtab : "purchases";
  state.activeReportSubtab = safeSubtab;
  if (updateHash && state.activeTab === "raporlar") syncUrlHash();
}

export function setSettingsSection(section, { updateHash = true } = {}) {
  const safeSection = VALID_SETTINGS_SECTIONS.has(section) ? section : "general";
  state.activeSettingsSection = safeSection;
  if (updateHash && state.activeTab === "ayarlar") syncUrlHash();
}

export function restoreTabFromHash() {
  if (typeof window === "undefined") return;
  const raw = (window.location.hash || "").replace(/^#\/?/, "").trim().toLowerCase();
  if (!raw) return;
  const [tabPart, subPart] = raw.split("/");
  if (tabPart === "lists" || tabPart === "listeler") {
    setActiveTab("ayarlar", { updateHash: false });
    setSettingsSection("lists", { updateHash: false });
    syncUrlHash();
    return;
  }
  const tabId = HASH_TO_TAB[tabPart];
  if (tabId && VALID_TABS.has(tabId)) {
    setActiveTab(tabId, { updateHash: false });
    if (tabId === "takip" && VALID_TAKIP_SUBTABS.has(subPart)) {
      setTakipSubtab(subPart, { updateHash: false });
    } else if (tabId === "raporlar" && VALID_REPORT_SUBTABS.has(subPart)) {
      setReportSubtab(subPart, { updateHash: false });
    } else if (tabId === "ayarlar") {
      setSettingsSection(VALID_SETTINGS_SECTIONS.has(subPart) ? subPart : "general", { updateHash: false });
    }
    syncUrlHash();
  }
}
