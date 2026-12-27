import { can, currentLang, state, t, uiState } from "./state.js";
import { adjustHexColor, esc, updateExportLinks } from "./utils.js";
import { isAuthGateActive, renderAuthGate } from "./views/auth.js";

let refreshHandlers = {};

export function registerRefreshHandlers(handlers) {
  refreshHandlers = { ...refreshHandlers, ...handlers };
}

export async function clearApiCache() {
  if (typeof navigator !== "undefined" && navigator.serviceWorker?.controller) {
    try {
      navigator.serviceWorker.controller.postMessage({ type: "PURGE_AUTH_CACHES" });
    } catch (_err) {
      // Ignore postMessage failures.
    }
  }
  if (typeof caches === "undefined" || typeof caches.keys !== "function") return;
  try {
    const keys = await caches.keys();
    await Promise.all(
      keys
        .filter(
          (k) =>
            k.includes("-api-") ||
            k === "app-photos-v1" ||
            k.startsWith("app-photos-") ||
            k.startsWith("app-shell-")
        )
        .map((k) => caches.delete(k))
    );
  } catch (_err) {
    // Ignore cache clear failures.
  }
}

export async function api(url, options = {}) {
  const { skipAuthRedirect = false, ...fetchOptions } = options;
  const res = await fetch(url, {
    ...fetchOptions,
    headers: {
      "Content-Type": "application/json",
      "Accept-Language": currentLang(),
      ...(fetchOptions.headers || {}),
    },
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (
      res.status === 401 &&
      !skipAuthRedirect &&
      !String(url).startsWith("/api/auth/login") &&
      !String(url).startsWith("/api/auth/register") &&
      !String(url).startsWith("/api/auth/status")
    ) {
      await clearApiCache();
      try {
        const authRes = await fetch("/api/auth/status", {
          headers: { "Accept-Language": currentLang() },
        });
        if (authRes.ok) {
          const authData = await authRes.json().catch(() => null);
          if (authData) {
            applyAuthState(authData);
            renderAuthGate();
          }
        }
      } catch (_err) {
        // Ignore status check error.
      }
    }
    if (data.error_code === "OFFLINE_MUTATION") {
      throw new Error(t("offline.mutation_error"));
    }
    if (data.error_code === "OFFLINE_NO_CACHE") {
      throw new Error(t("offline.no_cache_error"));
    }
    throw new Error(data.error || t("toast.request_failed", { status: res.status }));
  }
  return data;
}

export function applyAuthUI() {
  const gateActive = isAuthGateActive();
  const s = state.settings || {};

  const whSelect = document.getElementById("warehouse-switcher");
  if (whSelect) {
    if (!gateActive && state.warehouses.length > 0) {
      whSelect.innerHTML = state.warehouses
        .map((w) => `<option value="${esc(w.id)}">${esc(w.name)}</option>`)
        .join("");
      const activeWid = String(state.auth?.warehouse_id || state.activeWarehouse?.id || "");
      if (activeWid) whSelect.value = activeWid;
      whSelect.classList.remove("hidden");
    } else {
      whSelect.innerHTML = "";
      whSelect.classList.add("hidden");
    }
  }

  const accountBtn = document.getElementById("btn-user-account");
  if (accountBtn) {
    if (!gateActive && state.auth?.auth_mode === "auth" && state.auth?.user) {
      const displayName = state.auth.user.display_name || state.auth.user.username || "";
      const roleKey = state.auth.role ? `rbac.role_${state.auth.role}` : "";
      const roleBadge = roleKey ? ` <span class="pill pill-info">${esc(t(roleKey))}</span>` : "";
      accountBtn.innerHTML = `${esc(displayName)}${roleBadge}`;
      accountBtn.classList.remove("hidden");
    } else {
      accountBtn.classList.add("hidden");
      accountBtn.innerHTML = "";
    }
  }

  const logoutBtn = document.getElementById("btn-logout");
  if (logoutBtn) {
    const showLogout = !gateActive && state.auth?.auth_mode === "auth" && Boolean(state.auth?.authenticated);
    logoutBtn.classList.toggle("hidden", !showLogout);
  }

  const settingsBtn = document.getElementById("btn-open-settings");
  if (settingsBtn) settingsBtn.classList.toggle("hidden", gateActive);

  const canManageInv = can("manage_inventory");
  document.getElementById("btn-add-part")?.classList.toggle("hidden", !canManageInv);
  document.getElementById("btn-add-set")?.classList.toggle("hidden", !canManageInv);
  document.getElementById("btn-add-missing")?.classList.toggle("hidden", !canManageInv);

  const canExport = can("export_data");
  document.getElementById("export-parts-csv")?.classList.toggle("hidden", !canExport);
  document.getElementById("export-sets-csv")?.classList.toggle("hidden", !canExport);
  document.getElementById("export-missing-csv")?.classList.toggle("hidden", !canExport);

  const xmlLink = document.getElementById("export-missing-bricklink");
  if (xmlLink) {
    xmlLink.classList.toggle("hidden", !(canExport && s.bricklink_xml_export_enabled));
  }

  const labelsAllowed = can("print_labels") && Boolean(s.print_labels_enabled);
  document.getElementById("btn-print-parts-labels")?.classList.toggle("hidden", !labelsAllowed);
  document.getElementById("btn-print-sets-labels")?.classList.toggle("hidden", !labelsAllowed);
  document.getElementById("parts-table")?.classList.toggle("labels-disabled", !labelsAllowed);
  document.getElementById("sets-table")?.classList.toggle("labels-disabled", !labelsAllowed);

  const rssManageBtn = document.querySelector('#rss-news-card [data-action="open-rss-settings"]');
  if (rssManageBtn) {
    rssManageBtn.classList.toggle("hidden", !can("manage_integrations"));
  }
}

export function applyAuthState(authPayload) {
  if (!authPayload || typeof authPayload !== "object") return;
  state.auth = authPayload;
  state.activeWarehouse = authPayload.warehouse || null;
  state.warehouses = Array.isArray(authPayload.warehouses) ? authPayload.warehouses : [];
  state.permissions =
    authPayload.permissions && typeof authPayload.permissions === "object"
      ? authPayload.permissions
      : {};
  applyAuthUI();
}

export function applySettingsUI() {
  const s = state.settings || {};
  const xmlLink = document.getElementById("export-missing-bricklink");
  if (xmlLink) xmlLink.classList.toggle("hidden", !(can("export_data") && s.bricklink_xml_export_enabled));

  const labelsAllowed = can("print_labels") && Boolean(s.print_labels_enabled);
  const printPartsBtn = document.getElementById("btn-print-parts-labels");
  const printSetsBtn = document.getElementById("btn-print-sets-labels");
  if (printPartsBtn) printPartsBtn.classList.toggle("hidden", !labelsAllowed);
  if (printSetsBtn) printSetsBtn.classList.toggle("hidden", !labelsAllowed);

  const partsTable = document.getElementById("parts-table");
  const setsTable = document.getElementById("sets-table");
  if (partsTable) partsTable.classList.toggle("labels-disabled", !labelsAllowed);
  if (setsTable) setsTable.classList.toggle("labels-disabled", !labelsAllowed);
  if (refreshHandlers.syncBulkSelectionUI) {
    refreshHandlers.syncBulkSelectionUI("parts");
    refreshHandlers.syncBulkSelectionUI("sets");
  }

  const newsCard = document.getElementById("rss-news-card");
  if (newsCard) {
    newsCard.classList.toggle("hidden", !s.rss_news_enabled);
    if (s.rss_news_enabled && !state.rssLoaded && refreshHandlers.loadRssNews) {
      refreshHandlers.loadRssNews(false);
    }
  }
  updateExportLinks();
}

export function pickLocalizedBrandText(branding, mapKey, trKey, enKey, lang, defaultLang = "en") {
  const map = branding?.[mapKey];
  if (map && typeof map === "object") {
    const exact = (map[lang] || "").trim();
    if (exact) return exact;
    const defVal = defaultLang ? (map[defaultLang] || "").trim() : "";
    if (defVal) return defVal;
    const fallbacks = lang === "en" ? ["en", "tr"] : ["tr", "en"];
    for (const fb of fallbacks) {
      const val = (map[fb] || "").trim();
      if (val) return val;
    }
    for (const val of Object.values(map)) {
      const clean = String(val || "").trim();
      if (clean) return clean;
    }
    return "";
  }
  return lang === "en"
    ? ((branding?.[enKey] || branding?.[trKey] || "").trim())
    : ((branding?.[trKey] || branding?.[enKey] || "").trim());
}

export function applyBrandingUI() {
  const b = state.branding || {};
  const lang = currentLang();
  const defLang = state.settings?.default_language || "en";
  const brandName = (b.brand_name || "").trim();
  const headingEl = document.getElementById("brand-heading");
  const subtitleEl = document.getElementById("brand-subtitle");
  const metaAppleTitle = document.getElementById("meta-apple-title");

  const effectiveBrand = brandName || t("app.title");
  if (headingEl) headingEl.textContent = effectiveBrand.toUpperCase();
  document.title = effectiveBrand;
  if (metaAppleTitle) metaAppleTitle.setAttribute("content", effectiveBrand);

  const tagline = pickLocalizedBrandText(b, "taglines", "tagline_tr", "tagline_en", lang, defLang);
  if (subtitleEl) {
    subtitleEl.textContent = tagline || t("app.subtitle");
  }

  const themeColor = /^#[0-9a-fA-F]{6}$/.test(b.theme_color || "") ? b.theme_color.toLowerCase() : "#d92323";
  const rootStyle = document.documentElement?.style;
  if (rootStyle) {
    rootStyle.setProperty("--primary", themeColor);
    rootStyle.setProperty("--primary-hover", adjustHexColor(themeColor, -0.15));
    rootStyle.setProperty("--primary-light", adjustHexColor(themeColor, 0.25));
  }
  const metaTheme = document.getElementById("meta-theme-color");
  if (metaTheme) metaTheme.setAttribute("content", themeColor);

  const defaultLogo = document.getElementById("brand-logo-default");
  const customLogo = document.getElementById("brand-logo-img");
  const faviconEl = document.getElementById("app-favicon");
  const appleIconEl = document.getElementById("app-apple-icon");
  const logoUrl = (b.logo_url || "").trim();

  if (logoUrl) {
    if (defaultLogo) defaultLogo.classList.add("hidden");
    if (customLogo) {
      customLogo.src = logoUrl;
      customLogo.alt = brandName || t("app.title");
      customLogo.classList.remove("hidden");
    }
    if (faviconEl) {
      faviconEl.setAttribute("href", logoUrl);
      faviconEl.removeAttribute("type");
    }
    if (appleIconEl) appleIconEl.setAttribute("href", logoUrl);
  } else {
    if (defaultLogo) defaultLogo.classList.remove("hidden");
    if (customLogo) {
      customLogo.src = "";
      customLogo.classList.add("hidden");
    }
    if (faviconEl) {
      faviconEl.setAttribute("href", "/icons/icon.svg");
      faviconEl.setAttribute("type", "image/svg+xml");
    }
    if (appleIconEl) appleIconEl.setAttribute("href", "/icons/icon-192.png");
  }

  const footerEl = document.getElementById("app-footer");
  if (footerEl) {
    const opName = (b.operator_name || "").trim();
    const email = (b.contact_email || "").trim();
    const socialRaw = (b.social_url || "").trim();
    const safeSocial = /^https?:\/\//i.test(socialRaw) ? socialRaw : "";
    const disclaimer = pickLocalizedBrandText(b, "disclaimers", "disclaimer_tr", "disclaimer_en", lang, defLang);

    const metaLeft = `<span>${esc(opName || brandName || t("app.title"))}</span>`;
    const linkParts = [
      `<a href="#settings/about">${esc(t("about.footerLink"))}</a>`,
    ];
    if (email) {
      linkParts.push(`<a href="mailto:${esc(email)}">${esc(t("branding.contactLinkLabel"))}: ${esc(email)}</a>`);
    }
    if (safeSocial) {
      linkParts.push(`<a href="${esc(safeSocial)}" target="_blank" rel="noopener noreferrer">${esc(t("branding.websiteLinkLabel"))}</a>`);
    }

    footerEl.classList.remove("hidden");
    footerEl.innerHTML = `
      <div class="app-footer-inner">
        <div class="app-footer-meta">
          ${metaLeft}
          <div class="app-footer-links">${linkParts.join("")}</div>
        </div>
        ${disclaimer ? `<div class="app-footer-disclaimer">${esc(disclaimer)}</div>` : ""}
      </div>`;
  }
}

function applyLoadedPayload({
  summary,
  portfolio,
  lookups,
  locations,
  parts,
  sets,
  missing,
  loans,
  removals,
  settings,
  branding,
}) {
  state.summary = summary;
  if (portfolio !== undefined) {
    state.portfolio = portfolio;
  }
  state.lookups = lookups || {};
  state.locations = Array.isArray(locations) ? locations : [];
  state.parts = parts || [];
  state.sets = sets || [];

  const partIdSet = new Set(state.parts.map((p) => p.part_id));
  for (const id of Array.from(uiState.selectedPartIds)) {
    if (!partIdSet.has(id)) uiState.selectedPartIds.delete(id);
  }
  const setIdSet = new Set(state.sets.map((s) => s.set_code));
  for (const id of Array.from(uiState.selectedSetIds)) {
    if (!setIdSet.has(id)) uiState.selectedSetIds.delete(id);
  }
  state.missing = missing || [];
  state.loans = loans || [];
  state.removals = removals || [];
  state.settings = settings;
  state.branding = branding;

  if (window.I18n) {
    if (window.I18n.setDefaultLanguage && settings?.default_language) {
      window.I18n.setDefaultLanguage(settings.default_language);
    }
    if (window.I18n.setDynamicLookups) {
      window.I18n.setDynamicLookups(state.lookups);
    }
  }

  const activeLoansCount = state.summary.kpis.active_loans ?? 0;
  document.getElementById("badge-parts").textContent = state.parts.length;
  document.getElementById("badge-sets").textContent = state.sets.length;
  document.getElementById("badge-missing").textContent = state.summary.kpis.open_missing_parts;
  document.getElementById("badge-loans").textContent = activeLoansCount;
  document.getElementById("subbadge-loans").textContent = activeLoansCount;
  document.getElementById("subbadge-removals").textContent = state.removals.length;

  applyBrandingUI();
  applySettingsUI();
  applyAuthUI();
  if (refreshHandlers.populateFilterDropdowns) refreshHandlers.populateFilterDropdowns();
  if (refreshHandlers.renderSummary) refreshHandlers.renderSummary();
  if (refreshHandlers.renderParts) refreshHandlers.renderParts();
  if (refreshHandlers.renderSets) refreshHandlers.renderSets();
  if (refreshHandlers.renderMissing) refreshHandlers.renderMissing();
  if (refreshHandlers.renderLoans) refreshHandlers.renderLoans();
  if (refreshHandlers.renderRemovals) refreshHandlers.renderRemovals();
  if (refreshHandlers.renderLookups) refreshHandlers.renderLookups();
  if (refreshHandlers.renderSettings) refreshHandlers.renderSettings();
}

export function hydrateFromBootstrap(boot) {
  if (!boot || typeof boot !== "object") return false;
  if (boot.auth) {
    applyAuthState(boot.auth);
  }
  applyLoadedPayload({
    summary: boot.summary,
    lookups: boot.lookups,
    locations: boot.locations || [],
    parts: boot.parts || [],
    sets: boot.sets || [],
    missing: boot.missing || [],
    loans: boot.loans || [],
    removals: boot.removals || [],
    settings: boot.settings,
    branding: boot.branding,
  });
  return true;
}

export async function loadAll() {
  const auth = await api("/api/auth/status", { skipAuthRedirect: true });
  applyAuthState(auth);

  if (auth?.auth_mode === "auth" && !auth?.authenticated) {
    state.portfolio = null;
    state.locations = [];
    const branding = await api("/api/branding", { skipAuthRedirect: true }).catch(() => state.branding || {});
    state.branding = branding;
    if (!state.settings) {
      state.settings = {
        default_language: "en",
        allow_public_registration: Boolean(auth.allow_public_registration),
      };
    }
    applyBrandingUI();
    renderAuthGate();
    return;
  }

  if (auth?.auth_mode === "auth" && auth?.authenticated && Number(auth?.warehouse_id || 0) <= 0) {
    state.portfolio = null;
    state.locations = [];
    const branding = await api("/api/branding", { skipAuthRedirect: true }).catch(() => state.branding || {});
    state.branding = branding;
    state.settings = state.settings || {
      default_language: "en",
      allow_public_registration: Boolean(auth.allow_public_registration),
    };
    applyBrandingUI();
    renderAuthGate();
    if (refreshHandlers.renderSettings) refreshHandlers.renderSettings();
    return;
  }

  const canViewPrices = can("view_prices_invoices");
  const [summary, lookups, locationsRes, partsRes, setsRes, missingRes, loansRes, removalsRes, settingsRes, brandingRes, portfolioRes] = await Promise.all([
    api("/api/summary"),
    api("/api/lookups"),
    api("/api/locations").catch(() => ({ items: [] })),
    api("/api/parts"),
    api("/api/sets"),
    api("/api/missing"),
    api("/api/loans"),
    api("/api/removals"),
    api("/api/settings"),
    api("/api/branding"),
    canViewPrices ? api("/api/portfolio").catch(() => null) : Promise.resolve(null),
  ]);
  applyLoadedPayload({
    summary,
    portfolio: canViewPrices ? portfolioRes : null,
    lookups,
    locations: locationsRes?.items || [],
    parts: partsRes.items || [],
    sets: setsRes.items || [],
    missing: missingRes.items || [],
    loans: loansRes.items || [],
    removals: removalsRes.items || [],
    settings: settingsRes,
    branding: brandingRes,
  });
  applyAuthState(auth);
  renderAuthGate();
}
