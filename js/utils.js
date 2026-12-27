import {
  COLOR_FAMILY_META,
  COLOR_MAP,
  can,
  currentLang,
  state,
  t,
  tColorFamily,
  tColorShade,
  tVal,
  uiState,
} from "./state.js";

export function getBrandFileSlug() {
  return state.branding?.file_slug || "inventory";
}

export function adjustHexColor(hex, factor) {
  const m = /^#([0-9a-fA-F]{6})$/.exec(String(hex || "").trim());
  if (!m) return "#b91c1c";
  const num = parseInt(m[1], 16);
  const clamp = (v) => Math.max(0, Math.min(255, Math.round(v)));
  let r = (num >> 16) & 255;
  let g = (num >> 8) & 255;
  let b = num & 255;
  if (factor < 0) {
    const k = 1 + factor;
    r = clamp(r * k);
    g = clamp(g * k);
    b = clamp(b * k);
  } else {
    r = clamp(r + (255 - r) * factor);
    g = clamp(g + (255 - g) * factor);
    b = clamp(b + (255 - b) * factor);
  }
  const toHex = (v) => v.toString(16).padStart(2, "0");
  return `#${toHex(r)}${toHex(g)}${toHex(b)}`;
}

export function esc(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function trLower(val) {
  return String(val ?? "").toLocaleLowerCase("tr-TR");
}

export function todayISO() {
  return new Date().toISOString().slice(0, 10);
}

export function formatBytes(bytes) {
  const n = Number(bytes) || 0;
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatPrice(price, currency = "USD") {
  if (price === null || price === undefined || price === "") return "-";
  const num = Number(price);
  if (Number.isNaN(num)) return "-";
  const locale = currentLang() === "en" ? "en-US" : "tr-TR";
  return `${num.toLocaleString(locale, { minimumFractionDigits: 0, maximumFractionDigits: 2 })} ${currency || "USD"}`;
}

export function resolveColorSwatchStyle(renkAilesi, renk) {
  const fam = renkAilesi && COLOR_FAMILY_META[renkAilesi] ? COLOR_FAMILY_META[renkAilesi] : null;
  const specificHex = renk ? COLOR_MAP[trLower(String(renk).trim())] : null;
  const bg = specificHex || (fam ? fam.swatch : "#e2e8f0");
  const cls = fam ? fam.cls : "";
  return { bg, cls };
}

export function colorDisplay(renkAilesi, renk) {
  const famId = String(renkAilesi || "").trim();
  const detailRaw = String(renk || "").trim();
  if (!famId && !detailRaw) return "-";

  const { bg, cls } = resolveColorSwatchStyle(famId, detailRaw);
  const famLabel = famId ? tColorFamily(famId) : "";
  const shadeLabel = detailRaw ? tColorShade(detailRaw) : "";

  let textHtml = "";
  if (famLabel && shadeLabel && trLower(famLabel) !== trLower(shadeLabel)) {
    textHtml = `<span class="color-labels"><span>${esc(famLabel)}</span><span class="color-shade-sub">${esc(shadeLabel)}</span></span>`;
  } else {
    textHtml = `<span>${esc(famLabel || shadeLabel)}</span>`;
  }

  return `<span class="color-cell"><span class="color-dot ${esc(cls)}" style="background:${esc(bg)}"></span>${textHtml}</span>`;
}

export function statusPill(canonicalText) {
  const val = String(canonicalText || "");
  const label = val ? tVal(val) : "-";
  if (val === "Complete" || val === "Found / Completed" || val === "Very Good" || val === "Returned") {
    return `<span class="pill pill-success">${esc(label)}</span>`;
  }
  if (val === "Missing Parts" || val === "Missing / Searching" || val === "High" || val === "Broken / Damaged") {
    return `<span class="pill pill-danger">${esc(label)}</span>`;
  }
  if (val === "Ordered" || val === "Medium" || val === "Unknown (Unspecified Set)" || val === "On Loan") {
    return `<span class="pill pill-warn">${esc(label)}</span>`;
  }
  if (val === "Belongs to Set" || val === "Built") {
    return `<span class="pill pill-info">${esc(label)}</span>`;
  }
  return `<span class="pill pill-neutral">${esc(label)}</span>`;
}

export function photoThumbCell(fotoUrl, title) {
  if (!fotoUrl) {
    return `<span class="photo-thumb-placeholder" aria-hidden="true">🧱</span>`;
  }
  return `
    <button type="button" class="photo-thumb-btn" data-action="preview-photo" data-src="${esc(fotoUrl)}" data-title="${esc(title)}" title="${esc(t("photos.enlarge_photo"))}">
      <img src="${esc(fotoUrl)}" alt="${esc(title)}" class="photo-thumb" loading="lazy" width="40" height="40" />
    </button>`;
}

export function sourceCellHtml(item, title) {
  const parts = [];
  if (item.source_type) {
    parts.push(`<span class="pill pill-neutral">${esc(tVal(item.source_type))}</span>`);
  }
  if (can("view_prices_invoices") && item.receipt_photo_url) {
    parts.push(
      `<button type="button" class="receipt-icon-btn" data-action="preview-photo" data-src="${esc(item.receipt_photo_url)}" data-title="${esc(t("photos.receipt_title", { title }))}" title="${esc(t("photos.view_receipt"))}">🧾</button>`
    );
  }
  if (!parts.length) return `<span class="muted">—</span>`;
  return `<div class="source-cell">${parts.join("")}</div>`;
}

export function renderCustomFilePickerHtml(inputId, accept) {
  return `
    <div class="custom-file-picker">
      <input type="file" id="${esc(inputId)}" accept="${esc(accept)}" class="sr-only" />
      <label for="${esc(inputId)}" class="btn btn-secondary btn-sm">${esc(t("common.browseFile"))}</label>
      <span id="${esc(inputId)}-filename" class="custom-file-name">${esc(t("common.noFileSelected"))}</span>
    </div>`;
}

export function showToast(msg, isError = false) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.textContent = msg;
  el.classList.toggle("error", isError);
  el.classList.remove("hidden");
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => el.classList.add("hidden"), 3200);
}

export function syncOfflineBanner() {
  const banner = document.getElementById("offline-banner");
  if (!banner) return;
  banner.classList.toggle("hidden", navigator.onLine);
}

export function syncLangSwitcherUI() {
  const lang = currentLang();
  document.querySelectorAll("#lang-switcher [data-lang]").forEach((btn) => {
    const active = btn.dataset.lang === lang;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", active ? "true" : "false");
  });
}

export function updateExportLinks() {
  const lang = encodeURIComponent(currentLang());
  const partsLink = document.getElementById("export-parts-csv");
  const setsLink = document.getElementById("export-sets-csv");
  const missingLink = document.getElementById("export-missing-csv");
  const xmlLink = document.getElementById("export-missing-bricklink");
  if (partsLink) partsLink.href = `/api/export/parts.csv?lang=${lang}`;
  if (setsLink) setsLink.href = `/api/export/sets.csv?lang=${lang}`;
  if (missingLink) missingLink.href = `/api/export/missing.csv?lang=${lang}`;
  if (xmlLink) xmlLink.href = `/api/export/missing_bricklink.xml?lang=${lang}`;
}

function runModalCleanup() {
  if (typeof uiState.activeModalCleanup === "function") {
    const cleanup = uiState.activeModalCleanup;
    uiState.activeModalCleanup = null;
    try {
      cleanup();
    } catch (_err) {
      // Ignore modal cleanup errors.
    }
  }
}

let savedModalScrollY = 0;

export function openModal(title, html) {
  runModalCleanup();
  if (typeof document !== "undefined") {
    const modalTitle = document.getElementById("modal-title");
    const modalBody = document.getElementById("modal-body");
    const modalBackdrop = document.getElementById("modal-backdrop");
    if (modalTitle) modalTitle.textContent = title;
    if (modalBody) {
      modalBody.innerHTML = html;
      modalBody.scrollTop = 0;
    }
    if (document.body && !document.body.classList.contains("modal-open")) {
      savedModalScrollY = typeof window !== "undefined" ? (window.scrollY || window.pageYOffset || 0) : 0;
      document.body.style.top = `-${savedModalScrollY}px`;
      document.body.classList.add("modal-open");
    }
    if (modalBackdrop) modalBackdrop.classList.remove("hidden");
  }
}

export function closeModal() {
  runModalCleanup();
  if (typeof document !== "undefined") {
    const backdrop = document.getElementById("modal-backdrop");
    if (backdrop) {
      backdrop.classList.add("hidden");
      const modalEl = backdrop.querySelector(".modal");
      if (modalEl) modalEl.classList.remove("modal-wide");
    }
    const dynPrintStyle = document.getElementById("dynamic-label-print-style");
    if (dynPrintStyle) dynPrintStyle.remove();
    if (document.body && document.body.classList.contains("modal-open")) {
      document.body.classList.remove("modal-open");
      document.body.style.top = "";
      if (typeof window !== "undefined" && typeof window.scrollTo === "function") {
        window.scrollTo(0, savedModalScrollY);
      }
      savedModalScrollY = 0;
    }
  }
  uiState.activePhotoState = null;
  uiState.activeReceiptPhotoState = null;
  uiState.activeBrandLogoState = null;
  uiState.activeManualState = null;
  uiState.activeDetailContext = null;
}

export function selectOptions(values, selected, translateLabels = true) {
  const opts = [...values];
  if (selected && !opts.includes(selected)) opts.unshift(selected);
  return opts
    .map((v) => `<option value="${esc(v)}" ${v === selected ? "selected" : ""}>${esc(translateLabels ? tVal(v) : v)}</option>`)
    .join("");
}

export function sourcePersonLabel(sourceType) {
  if (sourceType === "Purchase") return t("source.field_person_purchase");
  if (sourceType === "Gift") return t("source.field_person_gift");
  if (sourceType === "Found") return t("source.field_person_found");
  if (sourceType === "Trade") return t("source.field_person_trade");
  return t("source.field_person_other");
}

export function removePersonLabel(reason) {
  if (reason === "Gifted") return t("removals.field_target_gift");
  if (reason === "Lost / Missing") return t("removals.field_target_lost");
  if (reason === "Sold") return t("removals.field_target_sold");
  if (reason === "Traded") return t("removals.field_target_traded");
  return t("removals.field_target_default");
}

export function renderDeepLinksSection(itemType, code, name) {
  const rawCode = String(code || "").trim();
  const query = String(rawCode || name || "").trim();
  if (!query) return "";
  const qEnc = encodeURIComponent(query);
  const codeEnc = encodeURIComponent(rawCode || query);
  const setNum = query.includes("-") ? query : `${query}-1`;
  const setEnc = encodeURIComponent(setNum);
  const legoLinksEnabled = Boolean(state.settings?.lego_deep_links_enabled);
  const lang = currentLang();
  const links = [];

  const providers = Array.isArray(state.settings?.custom_search_providers)
    ? state.settings.custom_search_providers
    : [];

  providers.forEach((p) => {
    if (!p || !p.enabled) return;
    if (p.builtin && !legoLinksEnabled) return;
    if (p.scope !== "both" && p.scope !== itemType) return;
    const rawTpl = lang === "en" && p.url_template_en ? p.url_template_en : p.url_template;
    const builtUrl = String(rawTpl || "")
      .replaceAll("{code}", codeEnc)
      .replaceAll("{query}", qEnc)
      .replaceAll("{set_num}", setEnc);
    if (/^https?:\/\//i.test(builtUrl)) {
      const label = p.id === "lego_instructions" ? t("integrations.legoInstructionsLink") : p.name;
      links.push({ label, url: builtUrl, custom: !p.builtin });
    }
  });

  if (!links.length) return "";

  return `
    <div class="detail-section">
      <h4>${esc(t("integrations.quickLinksTitle"))}</h4>
      <div class="deep-links-grid">
        ${links
          .map(
            (lnk) =>
              `<a class="btn btn-secondary btn-sm ${lnk.custom ? "btn-custom-link" : ""}" href="${esc(lnk.url)}" target="_blank" rel="noopener noreferrer">${esc(lnk.label)}</a>`
          )
          .join("")}
      </div>
    </div>`;
}
