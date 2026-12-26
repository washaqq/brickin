import { api, applyAuthState, applyBrandingUI, applySettingsUI, clearApiCache, loadAll, pickLocalizedBrandText } from "../api.js";
import { renderSampleLabelPreview, resolveTemplateBarcodeType } from "../modals/labels.js";
import { bindPhotoUploader, renderPhotoFieldHtml, resolveUploadedPhotoId } from "../photos.js";
import { renderLookups } from "./inventory.js";
import {
  can,
  currentLang,
  isOwner,
  isPlatformAdmin,
  setActiveTab,
  setSettingsSection,
  state,
  t,
  uiState,
} from "../state.js";
import {
  closeModal,
  esc,
  getBrandFileSlug,
  openModal,
  renderCustomFilePickerHtml,
  showToast,
  syncLangSwitcherUI,
  trLower,
  updateExportLinks,
} from "../utils.js";

const BRAND_COLOR_PRESETS = [
  "#d92323",
  "#2563eb",
  "#059669",
  "#d97706",
  "#7c3aed",
  "#0f172a",
];

const INTEGRATION_TOGGLE_KEYS = [
  "lego_deep_links_enabled",
  "bricklink_xml_export_enabled",
  "print_labels_enabled",
  "rebrickable_enabled",
  "brickset_enabled",
  "brickognize_enabled",
  "rss_news_enabled",
  "webhooks_enabled",
];

const RBAC_FEATURES = [
  "view_prices_invoices",
  "manage_inventory",
  "manage_loans",
  "export_data",
  "import_data",
  "print_labels",
  "manage_lookups",
  "manage_integrations",
];

const openLocationWarehouseIds = new Set();

function isSettingsSectionVisible(section) {
  if (section === "account" || section === "warehouse" || section === "general" || section === "lists" || section === "about") return true;
  if (section === "branding" || section === "admin") return isPlatformAdmin();
  if (section === "integrations" || section === "feeds") return can("manage_integrations");
  if (section === "labels") return can("print_labels") || can("manage_integrations");
  if (section === "data") return can("import_data");
  return false;
}

const LABEL_FIELD_META = [
  ["brand_header", "labels.fieldBrandHeader"],
  ["photo", "labels.fieldPhoto"],
  ["brand_code", "labels.fieldBrandCode"],
  ["name", "labels.fieldName"],
  ["color", "labels.fieldColor"],
  ["qty", "labels.fieldQty"],
  ["storage", "labels.fieldStorage"],
  ["category", "labels.fieldCategory"],
  ["custom_text", "labels.fieldCustomText"],
];

const LABEL_PAPER_PRESETS = {
  a4: {
    paper_mode: "sheet",
    page_width_mm: 210,
    page_height_mm: 297,
    columns: 3,
    rows: 8,
    label_width_mm: 70,
    label_height_mm: 37,
    margin_top_mm: 0.5,
    margin_left_mm: 0,
    gap_x_mm: 0,
    gap_y_mm: 0,
  },
  letter: {
    paper_mode: "sheet",
    page_width_mm: 215.9,
    page_height_mm: 279.4,
    columns: 3,
    rows: 10,
    label_width_mm: 66.7,
    label_height_mm: 25.4,
    margin_top_mm: 12.7,
    margin_left_mm: 4.8,
    gap_x_mm: 3.2,
    gap_y_mm: 0,
  },
  thermal62: {
    paper_mode: "roll",
    page_width_mm: 62,
    page_height_mm: 29,
    columns: 1,
    rows: 1,
    label_width_mm: 62,
    label_height_mm: 29,
    margin_top_mm: 1,
    margin_left_mm: 1,
    gap_x_mm: 0,
    gap_y_mm: 0,
  },
  thermal100: {
    paper_mode: "roll",
    page_width_mm: 100,
    page_height_mm: 50,
    columns: 1,
    rows: 1,
    label_width_mm: 100,
    label_height_mm: 50,
    margin_top_mm: 2,
    margin_left_mm: 2,
    gap_x_mm: 0,
    gap_y_mm: 0,
  },
};

function supportedBrandLangs() {
  const langs = window.I18n?.SUPPORTED_LANGS;
  return Array.isArray(langs) && langs.length ? langs : ["tr", "en"];
}

function brandingLangDisplayName(code) {
  const lc = String(code || "").trim().toLowerCase();
  if (!lc) return "";
  try {
    if (typeof Intl !== "undefined" && typeof Intl.DisplayNames === "function") {
      const uiLang = currentLang();
      const dn = new Intl.DisplayNames([uiLang], { type: "language" });
      const localized = dn.of(lc);
      if (localized && localized.toLowerCase() !== lc) {
        const cap = localized.charAt(0).toLocaleUpperCase(uiLang) + localized.slice(1);
        return `${cap} (${lc.toUpperCase()})`;
      }
    }
  } catch {
    // Fallback below
  }
  if (lc === "tr") return t("lookups.lang_tr");
  if (lc === "en") return t("lookups.lang_en");
  return lc.toUpperCase();
}

function renderToggleSwitch(attrs, small = false) {
  return `<label class="toggle-switch${small ? " toggle-switch-sm" : ""}">
    <input type="checkbox" role="switch" class="toggle-switch-input" ${attrs} />
    <span class="toggle-switch-track" aria-hidden="true"></span>
  </label>`;
}

function countEnabledIntegrations(s) {
  if (!s) return 0;
  return INTEGRATION_TOGGLE_KEYS.reduce((acc, k) => acc + (s[k] ? 1 : 0), 0);
}

function syncSidebarCounts() {
  const s = state.settings || {};
  const intBadge = document.getElementById("settings-integrations-nav-badge");
  if (intBadge) {
    intBadge.textContent = t("settings.activeCountBadge", {
      active: countEnabledIntegrations(s),
      total: INTEGRATION_TOGGLE_KEYS.length,
    });
  }
  const feedsBadge = document.getElementById("settings-feeds-nav-badge");
  if (feedsBadge) {
    const feeds = Array.isArray(s.rss_feeds) ? s.rss_feeds : [];
    const providers = Array.isArray(s.custom_search_providers) ? s.custom_search_providers : [];
    feedsBadge.textContent = String(feeds.length + providers.length);
  }
  const labelsBadge = document.getElementById("settings-labels-nav-badge");
  if (labelsBadge) {
    const templates = Array.isArray(s.label_templates) ? s.label_templates : [];
    labelsBadge.textContent = String(templates.length);
  }
}

export function markBrandingDirty(isDirty = true) {
  const bar = document.getElementById("branding-dirty-bar");
  if (bar) bar.classList.toggle("hidden", !isDirty);
}

export function syncBrandingSwatches(val) {
  const norm = String(val || "").trim().toLowerCase();
  document.querySelectorAll(".brand-color-swatch").forEach((sw) => {
    sw.classList.toggle("active", (sw.dataset.color || "").toLowerCase() === norm);
  });
}

export function renderSettingsRssList() {
  const container = document.getElementById("settings-rss-list");
  if (!container) return;
  const feeds = Array.isArray(state.settings?.rss_feeds) ? state.settings.rss_feeds : [];
  if (!feeds.length) {
    container.innerHTML = `<div class="muted">${esc(t("rss.emptyList"))}</div>`;
    syncSidebarCounts();
    return;
  }
  container.innerHTML = feeds
    .map(
      (f) => `
      <div class="manager-row">
        <div class="manager-row-main">
          ${renderToggleSwitch(
            `data-rss-feed-id="${esc(f.id)}" ${f.enabled ? "checked" : ""} aria-label="${esc(f.name)}"`,
            true
          )}
          <span class="manager-row-text">
            <span class="manager-row-title">${esc(f.name)}</span>
            <span class="manager-row-meta">${esc(f.url)}</span>
          </span>
        </div>
        <div class="manager-row-actions">
          <button type="button" class="btn btn-secondary btn-sm" data-action="edit-rss-feed" data-id="${esc(f.id)}" title="${esc(t("actions.edit"))}">&#9998;</button>
          <button type="button" class="btn btn-danger btn-sm" data-action="delete-rss-feed" data-id="${esc(f.id)}" title="${esc(t("actions.delete"))}">&times;</button>
        </div>
      </div>`
    )
    .join("");
  syncSidebarCounts();
}

function spScopeLabel(scope) {
  if (scope === "part") return t("searchProviders.scopePart");
  if (scope === "set") return t("searchProviders.scopeSet");
  return t("searchProviders.scopeBoth");
}

export function renderSettingsProvidersList() {
  const container = document.getElementById("settings-sp-list");
  if (!container) return;
  const providers = Array.isArray(state.settings?.custom_search_providers)
    ? state.settings.custom_search_providers
    : [];
  if (!providers.length) {
    container.innerHTML = `<div class="muted">${esc(t("searchProviders.emptyList"))}</div>`;
    syncSidebarCounts();
    return;
  }
  container.innerHTML = providers
    .map(
      (p) => `
      <div class="manager-row">
        <div class="manager-row-main">
          ${renderToggleSwitch(
            `data-sp-id="${esc(p.id)}" ${p.enabled ? "checked" : ""} aria-label="${esc(p.name)}"`,
            true
          )}
          <span class="manager-row-text">
            <span class="manager-row-title">${esc(p.name)} <span class="pill pill-neutral">${esc(spScopeLabel(p.scope))}</span></span>
            <span class="manager-row-meta">${esc(p.url_template)}</span>
          </span>
        </div>
        <div class="manager-row-actions">
          <button type="button" class="btn btn-secondary btn-sm" data-action="edit-search-provider" data-id="${esc(p.id)}" title="${esc(t("actions.edit"))}">&#9998;</button>
          <button type="button" class="btn btn-danger btn-sm" data-action="delete-search-provider" data-id="${esc(p.id)}" title="${esc(t("actions.delete"))}">&times;</button>
        </div>
      </div>`
    )
    .join("");
  syncSidebarCounts();
}

function syncRssFeedFormReset() {
  const idEl = document.getElementById("rss-feed-edit-id");
  const nameEl = document.getElementById("rss-feed-name");
  const urlEl = document.getElementById("rss-feed-url");
  const saveBtn = document.getElementById("btn-save-rss-feed");
  const cancelBtn = document.getElementById("btn-cancel-rss-edit");
  if (idEl) idEl.value = "";
  if (nameEl) nameEl.value = "";
  if (urlEl) urlEl.value = "";
  if (saveBtn) saveBtn.textContent = t("rss.addBtn");
  if (cancelBtn) cancelBtn.classList.add("hidden");
}

function syncSearchProviderFormReset() {
  const idEl = document.getElementById("sp-edit-id");
  const nameEl = document.getElementById("sp-name");
  const urlEl = document.getElementById("sp-url-template");
  const scopeEl = document.getElementById("sp-scope");
  const saveBtn = document.getElementById("btn-save-sp");
  const cancelBtn = document.getElementById("btn-cancel-sp-edit");
  if (idEl) idEl.value = "";
  if (nameEl) nameEl.value = "";
  if (urlEl) urlEl.value = "";
  if (scopeEl) scopeEl.value = "both";
  if (saveBtn) saveBtn.textContent = t("searchProviders.addBtn");
  if (cancelBtn) cancelBtn.classList.add("hidden");
}

function labelBarcodeBadge(tpl) {
  const bt = resolveTemplateBarcodeType(tpl);
  if (bt === "qr") return t("labels.qrBadge");
  if (bt === "code128") return t("labels.barcodeBadgeCode128");
  if (bt === "code39") return t("labels.barcodeBadgeCode39");
  if (bt === "ean13") return t("labels.barcodeBadgeEan13");
  return "";
}

function labelTemplateSummary(tpl) {
  const dims = `${tpl.label_width_mm}x${tpl.label_height_mm} mm`;
  const badge = labelBarcodeBadge(tpl);
  const qr = badge ? ` · ${badge}` : "";
  if (tpl.paper_mode === "roll") {
    return t("labels.rollMeta", { dims }) + qr;
  }
  return (
    t("labels.sheetMeta", {
      pageW: tpl.page_width_mm,
      pageH: tpl.page_height_mm,
      cols: tpl.columns,
      rows: tpl.rows,
      dims,
    }) + qr
  );
}

export function renderSettingsLabelTemplatesList() {
  const container = document.getElementById("settings-label-templates-list");
  if (!container) return;
  const templates = Array.isArray(state.settings?.label_templates) ? state.settings.label_templates : [];
  if (!templates.length) {
    container.innerHTML = `<div class="muted">${esc(t("common.no_records"))}</div>`;
    syncSidebarCounts();
    return;
  }
  container.innerHTML = templates
    .map(
      (tpl) => `
      <div class="manager-row" data-tpl-row="${esc(tpl.id)}">
        <button type="button" class="manager-row-select-btn" data-action="preview-label-template" data-id="${esc(tpl.id)}">
          <span class="manager-row-text">
            <span class="manager-row-title">
              ${esc(tpl.name)}
              ${tpl.is_default ? `<span class="pill pill-success">${esc(t("labels.defaultBadge"))}</span>` : ""}
            </span>
            <span class="manager-row-meta">${esc(labelTemplateSummary(tpl))}</span>
          </span>
        </button>
        <div class="manager-row-actions">
          <button type="button" class="btn btn-secondary btn-sm" data-action="preview-label-template" data-id="${esc(tpl.id)}" title="${esc(t("labels.previewBtn"))}">&#128065;</button>
          ${!tpl.is_default ? `<button type="button" class="btn btn-secondary btn-sm" data-action="set-default-label-template" data-id="${esc(tpl.id)}" title="${esc(t("labels.setDefaultBtn"))}">&#9733;</button>` : ""}
          <button type="button" class="btn btn-secondary btn-sm" data-action="duplicate-label-template" data-id="${esc(tpl.id)}" title="${esc(t("labels.duplicateBtn"))}">&#10697;</button>
          <button type="button" class="btn btn-secondary btn-sm" data-action="edit-label-template" data-id="${esc(tpl.id)}" title="${esc(t("actions.edit"))}">&#9998;</button>
          ${templates.length > 1 ? `<button type="button" class="btn btn-danger btn-sm" data-action="delete-label-template" data-id="${esc(tpl.id)}" title="${esc(t("actions.delete"))}">&times;</button>` : ""}
        </div>
      </div>`
    )
    .join("");
  syncSidebarCounts();
}

function readLabelTemplateEditorValues() {
  const ltForm = document.getElementById("label-template-form");
  if (!ltForm) return null;
  const paperMode = document.getElementById("lt-paper-mode")?.value === "roll" ? "roll" : "sheet";
  const lblW = Math.min(300, Math.max(15, Number(document.getElementById("lt-label-w")?.value) || 70));
  const lblH = Math.min(300, Math.max(10, Number(document.getElementById("lt-label-h")?.value) || 37));
  const fields = {};
  LABEL_FIELD_META.forEach(([key]) => {
    fields[key] = Boolean(ltForm.querySelector(`input[name="field_${key}"]`)?.checked);
  });
  return {
    id: (document.getElementById("lt-edit-id")?.value || "").trim(),
    name: (document.getElementById("lt-name")?.value || "").trim(),
    paper_mode: paperMode,
    label_width_mm: lblW,
    label_height_mm: lblH,
    page_width_mm: paperMode === "roll" ? lblW : Math.min(500, Math.max(15, Number(document.getElementById("lt-page-w")?.value) || 210)),
    page_height_mm: paperMode === "roll" ? lblH : Math.min(600, Math.max(10, Number(document.getElementById("lt-page-h")?.value) || 297)),
    columns: paperMode === "roll" ? 1 : Math.min(12, Math.max(1, Math.round(Number(document.getElementById("lt-cols")?.value) || 3))),
    rows: paperMode === "roll" ? 1 : Math.min(30, Math.max(1, Math.round(Number(document.getElementById("lt-rows")?.value) || 8))),
    margin_top_mm: Math.min(100, Math.max(0, Number(document.getElementById("lt-margin-top")?.value) || 0)),
    margin_left_mm: Math.min(100, Math.max(0, Number(document.getElementById("lt-margin-left")?.value) || 0)),
    gap_x_mm: paperMode === "roll" ? 0 : Math.min(50, Math.max(0, Number(document.getElementById("lt-gap-x")?.value) || 0)),
    gap_y_mm: paperMode === "roll" ? 0 : Math.min(50, Math.max(0, Number(document.getElementById("lt-gap-y")?.value) || 0)),
    font_size_pt: Math.min(24, Math.max(5, Number(document.getElementById("lt-font-pt")?.value) || 8.5)),
    qr_size_mm: Math.min(60, Math.max(8, Number(document.getElementById("lt-qr-mm")?.value) || 16)),
    barcode_type: document.getElementById("lt-barcode-type")?.value || "qr",
    show_qr: (document.getElementById("lt-barcode-type")?.value || "qr") !== "none",
    show_border: Boolean(document.getElementById("lt-show-border")?.checked),
    is_default: Boolean(document.getElementById("lt-is-default")?.checked),
    custom_text: (document.getElementById("lt-custom-text")?.value || "").trim(),
    fields,
  };
}

function renderLabelTemplatePreview(tpl, { source = "editor", activeId = "" } = {}) {
  const badgeEl = document.getElementById("lt-preview-badge");
  const dimsEl = document.getElementById("lt-preview-dims");
  const bodyEl = document.getElementById("lt-preview-body");
  if (!bodyEl || !tpl) return;

  if (badgeEl) {
    badgeEl.textContent =
      source === "saved" && tpl.name
        ? t("labels.previewSavedBadge", { name: tpl.name })
        : t("labels.previewDraftBadge");
    badgeEl.className = `pill ${source === "saved" ? "pill-info" : "pill-warn"}`;
  }
  if (dimsEl) {
    const bt = resolveTemplateBarcodeType(tpl);
    const badge = labelBarcodeBadge(tpl);
    const qrInfo = bt === "qr" ? ` · QR ${tpl.qr_size_mm} mm` : badge ? ` · ${badge}` : "";
    dimsEl.textContent = `${tpl.label_width_mm}x${tpl.label_height_mm} mm · ${tpl.font_size_pt} pt${qrInfo}`;
  }

  bodyEl.innerHTML = renderSampleLabelPreview(tpl);

  document.querySelectorAll("#settings-label-templates-list .manager-row").forEach((row) => {
    row.classList.toggle("is-previewing", Boolean(activeId) && row.dataset.tplRow === activeId);
  });
}

function syncLabelTemplatePaperModeUI() {
  const mode = document.getElementById("lt-paper-mode")?.value || "sheet";
  const isRoll = mode === "roll";
  document.querySelectorAll(".lt-sheet-only").forEach((el) => {
    el.classList.toggle("hidden", isRoll);
  });
}

function syncLabelTemplateBarcodeUI() {
  const bt = document.getElementById("lt-barcode-type")?.value || "qr";
  const qrWrap = document.getElementById("lt-qr-size-wrap");
  if (qrWrap) qrWrap.classList.toggle("hidden", bt !== "qr");
}

function syncLabelTemplateCustomTextUI() {
  const enabled = Boolean(document.querySelector('#label-template-form input[name="field_custom_text"]')?.checked);
  const wrap = document.getElementById("lt-custom-text-wrap");
  if (wrap) wrap.classList.toggle("hidden", !enabled);
}

function loadTemplateIntoEditorForm(tpl, { asCopy = false } = {}) {
  const form = document.getElementById("label-template-form");
  if (!form || !tpl) return;
  document.getElementById("lt-edit-id").value = asCopy ? "" : tpl.id || "";
  document.getElementById("lt-preset").value = "custom";
  document.getElementById("lt-name").value = asCopy ? `${tpl.name} (${t("labels.copySuffix")})` : tpl.name || "";
  document.getElementById("lt-paper-mode").value = tpl.paper_mode === "roll" ? "roll" : "sheet";
  document.getElementById("lt-label-w").value = tpl.label_width_mm ?? 70;
  document.getElementById("lt-label-h").value = tpl.label_height_mm ?? 37;
  document.getElementById("lt-cols").value = tpl.columns ?? 3;
  document.getElementById("lt-rows").value = tpl.rows ?? 8;
  document.getElementById("lt-page-w").value = tpl.page_width_mm ?? 210;
  document.getElementById("lt-page-h").value = tpl.page_height_mm ?? 297;
  document.getElementById("lt-margin-top").value = tpl.margin_top_mm ?? 0;
  document.getElementById("lt-margin-left").value = tpl.margin_left_mm ?? 0;
  document.getElementById("lt-gap-x").value = tpl.gap_x_mm ?? 0;
  document.getElementById("lt-gap-y").value = tpl.gap_y_mm ?? 0;
  document.getElementById("lt-font-pt").value = tpl.font_size_pt ?? 8.5;
  document.getElementById("lt-qr-mm").value = tpl.qr_size_mm ?? 16;
  const btSel = document.getElementById("lt-barcode-type");
  if (btSel) btSel.value = resolveTemplateBarcodeType(tpl);
  document.getElementById("lt-show-border").checked = Boolean(tpl.show_border);
  document.getElementById("lt-is-default").checked = asCopy ? false : Boolean(tpl.is_default);
  document.getElementById("lt-custom-text").value = tpl.custom_text || "";
  const fields = tpl.fields || {};
  LABEL_FIELD_META.forEach(([key]) => {
    const cb = form.querySelector(`input[name="field_${key}"]`);
    if (cb) cb.checked = Boolean(fields[key]);
  });
  const saveBtn = document.getElementById("btn-save-lt");
  if (saveBtn) saveBtn.textContent = asCopy ? t("labels.addTemplateBtn") : t("labels.updateTemplateBtn");
  syncLabelTemplatePaperModeUI();
  syncLabelTemplateBarcodeUI();
  syncLabelTemplateCustomTextUI();
}

function resetLabelTemplateEditorForm() {
  loadTemplateIntoEditorForm(
    {
      id: "",
      name: "",
      paper_mode: "sheet",
      page_width_mm: 210,
      page_height_mm: 297,
      label_width_mm: 70,
      label_height_mm: 37,
      columns: 3,
      rows: 8,
      margin_top_mm: 0.5,
      margin_left_mm: 0,
      gap_x_mm: 0,
      gap_y_mm: 0,
      font_size_pt: 8.5,
      qr_size_mm: 16,
      barcode_type: "qr",
      show_qr: true,
      show_border: true,
      is_default: false,
      custom_text: "",
      fields: {
        brand_header: false,
        photo: true,
        brand_code: true,
        name: true,
        color: true,
        qty: true,
        storage: true,
        category: false,
        custom_text: false,
      },
    },
    { asCopy: true }
  );
  const nameInp = document.getElementById("lt-name");
  if (nameInp) nameInp.value = "";
}

export async function handleSettingsLabelTemplateAction(action, id) {
  const templates = Array.isArray(state.settings?.label_templates) ? state.settings.label_templates : [];
  if (action === "preview-label-template" || action === "edit-label-template") {
    const tpl = templates.find((x) => x.id === id);
    if (tpl) {
      loadTemplateIntoEditorForm(tpl, { asCopy: false });
      renderLabelTemplatePreview(tpl, { source: "saved", activeId: tpl.id });
    }
    return;
  }
  if (action === "new-label-template") {
    resetLabelTemplateEditorForm();
    const draft = readLabelTemplateEditorValues();
    if (draft) renderLabelTemplatePreview(draft, { source: "editor" });
    document.getElementById("lt-name")?.focus();
    return;
  }
  if (action === "duplicate-label-template") {
    const tpl = templates.find((x) => x.id === id);
    if (tpl) {
      loadTemplateIntoEditorForm(tpl, { asCopy: true });
      const draft = readLabelTemplateEditorValues();
      if (draft) renderLabelTemplatePreview(draft, { source: "editor" });
      showToast(t("labels.templateDuplicatedToast"));
    }
    return;
  }
  if (action === "cancel-label-template-edit") {
    const curId = (document.getElementById("lt-edit-id")?.value || "").trim();
    const curTpl = curId ? templates.find((x) => x.id === curId) : null;
    if (curTpl) {
      loadTemplateIntoEditorForm(curTpl, { asCopy: false });
      renderLabelTemplatePreview(curTpl, { source: "saved", activeId: curTpl.id });
    } else {
      resetLabelTemplateEditorForm();
      const draft = readLabelTemplateEditorValues();
      if (draft) renderLabelTemplatePreview(draft, { source: "editor" });
    }
    showToast(t("labels.formResetToast"));
    return;
  }
  if (action === "set-default-label-template") {
    try {
      await api(`/api/label-templates/${encodeURIComponent(id)}`, {
        method: "PUT",
        body: JSON.stringify({ is_default: true }),
      });
      state.settings = await api("/api/settings");
      renderSettingsLabelTemplatesList();
      const updatedList = Array.isArray(state.settings?.label_templates) ? state.settings.label_templates : [];
      const curId = (document.getElementById("lt-edit-id")?.value || "").trim() || id;
      const activeTpl = updatedList.find((x) => x.id === curId) || updatedList.find((x) => x.is_default) || updatedList[0];
      if (activeTpl) {
        loadTemplateIntoEditorForm(activeTpl, { asCopy: false });
        renderLabelTemplatePreview(activeTpl, { source: "saved", activeId: activeTpl.id });
      }
      showToast(t("labels.templateUpdatedToast"));
    } catch (err) {
      showToast(err.message, true);
    }
    return;
  }
  if (action === "delete-label-template") {
    const tpl = templates.find((x) => x.id === id);
    if (!tpl || !confirm(t("labels.deleteTemplateConfirm", { name: tpl.name }))) return;
    try {
      await api(`/api/label-templates/${encodeURIComponent(id)}`, { method: "DELETE" });
      state.settings = await api("/api/settings");
      renderSettingsLabelTemplatesList();
      const updatedList = Array.isArray(state.settings?.label_templates) ? state.settings.label_templates : [];
      const curId = (document.getElementById("lt-edit-id")?.value || "").trim();
      const nextTpl =
        (curId && curId !== id ? updatedList.find((x) => x.id === curId) : null) ||
        updatedList.find((x) => x.is_default) ||
        updatedList[0];
      if (nextTpl) {
        loadTemplateIntoEditorForm(nextTpl, { asCopy: false });
        renderLabelTemplatePreview(nextTpl, { source: "saved", activeId: nextTpl.id });
      }
      showToast(t("labels.templateDeletedToast"));
    } catch (err) {
      showToast(err.message, true);
    }
    return;
  }
  if (action === "reset-label-templates") {
    if (!confirm(t("labels.resetTemplatesConfirm"))) return;
    try {
      await api("/api/label-templates/reset", { method: "POST", body: JSON.stringify({}) });
      state.settings = await api("/api/settings");
      renderSettingsLabelTemplatesList();
      const updatedList = Array.isArray(state.settings?.label_templates) ? state.settings.label_templates : [];
      const defTpl = updatedList.find((x) => x.is_default) || updatedList[0];
      if (defTpl) {
        loadTemplateIntoEditorForm(defTpl, { asCopy: false });
        renderLabelTemplatePreview(defTpl, { source: "saved", activeId: defTpl.id });
      }
      showToast(t("labels.templateResetToast"));
    } catch (err) {
      showToast(err.message, true);
    }
  }
}

export async function handleSettingsRssAction(action, id) {
  const feeds = Array.isArray(state.settings?.rss_feeds) ? state.settings.rss_feeds : [];
  if (action === "edit-rss-feed") {
    const f = feeds.find((x) => x.id === id);
    if (!f) return;
    document.getElementById("rss-feed-edit-id").value = f.id;
    document.getElementById("rss-feed-name").value = f.name;
    document.getElementById("rss-feed-url").value = f.url;
    document.getElementById("btn-save-rss-feed").textContent = t("rss.updateBtn");
    document.getElementById("btn-cancel-rss-edit").classList.remove("hidden");
    return;
  }
  if (action === "cancel-rss-edit") {
    syncRssFeedFormReset();
    return;
  }
  if (action === "delete-rss-feed") {
    const f = feeds.find((x) => x.id === id);
    if (!f || !confirm(t("rss.deleteConfirm", { name: f.name }))) return;
    try {
      await api(`/api/rss-feeds/${encodeURIComponent(id)}`, { method: "DELETE" });
      state.settings = await api("/api/settings");
      state.rssLoaded = false;
      syncRssFeedFormReset();
      renderSettingsRssList();
      applySettingsUI();
      showToast(t("rss.deletedToast"));
    } catch (err) {
      showToast(err.message, true);
    }
    return;
  }
  if (action === "save-rss-feed") {
    const editId = (document.getElementById("rss-feed-edit-id")?.value || "").trim();
    const name = (document.getElementById("rss-feed-name")?.value || "").trim();
    const url = (document.getElementById("rss-feed-url")?.value || "").trim();
    try {
      if (editId) {
        await api(`/api/rss-feeds/${encodeURIComponent(editId)}`, {
          method: "PUT",
          body: JSON.stringify({ name, url }),
        });
        showToast(t("rss.updatedToast"));
      } else {
        await api("/api/rss-feeds", {
          method: "POST",
          body: JSON.stringify({ name, url, enabled: true }),
        });
        showToast(t("rss.addedToast"));
      }
      state.settings = await api("/api/settings");
      state.rssLoaded = false;
      syncRssFeedFormReset();
      renderSettingsRssList();
      applySettingsUI();
    } catch (err) {
      showToast(err.message, true);
    }
  }
}

export async function handleSettingsProviderAction(action, id) {
  const providers = Array.isArray(state.settings?.custom_search_providers)
    ? state.settings.custom_search_providers
    : [];
  if (action === "edit-search-provider") {
    const p = providers.find((x) => x.id === id);
    if (!p) return;
    document.getElementById("sp-edit-id").value = p.id;
    document.getElementById("sp-name").value = p.name;
    document.getElementById("sp-url-template").value = p.url_template;
    document.getElementById("sp-scope").value = p.scope || "both";
    document.getElementById("btn-save-sp").textContent = t("searchProviders.updateBtn");
    document.getElementById("btn-cancel-sp-edit").classList.remove("hidden");
    return;
  }
  if (action === "cancel-sp-edit") {
    syncSearchProviderFormReset();
    return;
  }
  if (action === "delete-search-provider") {
    const p = providers.find((x) => x.id === id);
    if (!p || !confirm(t("searchProviders.deleteConfirm", { name: p.name }))) return;
    try {
      await api(`/api/search-providers/${encodeURIComponent(id)}`, { method: "DELETE" });
      state.settings = await api("/api/settings");
      syncSearchProviderFormReset();
      renderSettingsProvidersList();
      showToast(t("searchProviders.deletedToast"));
    } catch (err) {
      showToast(err.message, true);
    }
    return;
  }
  if (action === "save-search-provider") {
    const editId = (document.getElementById("sp-edit-id")?.value || "").trim();
    const name = (document.getElementById("sp-name")?.value || "").trim();
    const url_template = (document.getElementById("sp-url-template")?.value || "").trim();
    const scope = (document.getElementById("sp-scope")?.value || "both").trim();
    try {
      if (editId) {
        await api(`/api/search-providers/${encodeURIComponent(editId)}`, {
          method: "PUT",
          body: JSON.stringify({ name, url_template, scope }),
        });
        showToast(t("searchProviders.updatedToast"));
      } else {
        await api("/api/search-providers", {
          method: "POST",
          body: JSON.stringify({ name, url_template, scope, enabled: true }),
        });
        showToast(t("searchProviders.addedToast"));
      }
      state.settings = await api("/api/settings");
      syncSearchProviderFormReset();
      renderSettingsProvidersList();
    } catch (err) {
      showToast(err.message, true);
    }
  }
}

export async function handleSettingsKeyAction(action, target) {
  if (target !== "rebrickable" && target !== "brickset") return;
  const keyField = target === "rebrickable" ? "rebrickable_api_key" : "brickset_api_key";
  const inp = document.getElementById(`setting-${target}-key`);
  if (action === "save-setting-key") {
    const val = (inp?.value || "").trim();
    if (!val) {
      showToast(t("settings.keyEmptyError"), true);
      inp?.focus();
      return;
    }
    try {
      state.settings = await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({ [keyField]: val }),
      });
      renderSettingsView();
      showToast(t("settings.keySavedToast"));
    } catch (err) {
      showToast(err.message, true);
    }
    return;
  }
  if (action === "clear-setting-key") {
    try {
      state.settings = await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({ [keyField]: "" }),
      });
      renderSettingsView();
      showToast(t("settings.keyClearedToast"));
    } catch (err) {
      showToast(err.message, true);
    }
  }
}

export async function saveWebhookSettings() {
  const payload = {
    webhooks_enabled: Boolean(document.getElementById("toggle-webhooks-enabled")?.checked),
    webhook_on_missing: Boolean(document.getElementById("toggle-webhook-missing")?.checked),
    webhook_on_loan_overdue: Boolean(document.getElementById("toggle-webhook-overdue")?.checked),
    telegram_chat_id: (document.getElementById("input-telegram-chat-id")?.value || "").trim(),
  };
  const discordVal = (document.getElementById("input-discord-webhook")?.value || "").trim();
  if (discordVal) payload.discord_webhook_url = discordVal;
  const telegramTokenVal = (document.getElementById("input-telegram-token")?.value || "").trim();
  if (telegramTokenVal) payload.telegram_bot_token = telegramTokenVal;

  try {
    state.settings = await api("/api/settings", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
    renderSettingsView();
    syncSidebarCounts();
    showToast(t("webhooks.savedMsg"));
  } catch (err) {
    showToast(err.message, true);
  }
}

export async function clearWebhookSecret(key) {
  if (key !== "discord_webhook_url" && key !== "telegram_bot_token") return;
  try {
    state.settings = await api("/api/settings", {
      method: "PUT",
      body: JSON.stringify({ [key]: "__CLEAR__" }),
    });
    renderSettingsView();
    syncSidebarCounts();
    showToast(t("webhooks.clearedMsg"));
  } catch (err) {
    showToast(err.message, true);
  }
}

export async function sendTestWebhook() {
  try {
    const res = await api("/api/integrations/webhooks/test", {
      method: "POST",
      body: JSON.stringify({}),
    });
    if (res?.sent) {
      const resultsObj = res.results && typeof res.results === "object" ? res.results : null;
      const hasFailedChannel =
        res.partial === true ||
        (resultsObj
          ? Object.values(resultsObj).some(
              (entry) => entry && typeof entry === "object" && entry.ok === false
            )
          : false) ||
        (Array.isArray(res.channels)
          ? res.channels.some((ch) => ch && typeof ch === "object" && ch.ok === false)
          : false);
      showToast(t(hasFailedChannel ? "webhooks.testPartialMsg" : "webhooks.testSentMsg"));
    } else {
      showToast(t("webhooks.testFailedMsg"), true);
    }
  } catch (err) {
    showToast(err.message, true);
  }
}

export async function sendOverdueWebhookDigest() {
  try {
    const res = await api("/api/integrations/webhooks/check-overdue", {
      method: "POST",
      body: JSON.stringify({}),
    });
    if (Number(res?.overdue_count || 0) === 0) {
      showToast(t("webhooks.overdueNoneMsg"));
    } else if (res?.sent) {
      showToast(t("webhooks.overdueSentMsg", { count: res.overdue_count }));
    } else {
      showToast(t("webhooks.overdueFailedMsg"), true);
    }
  } catch (err) {
    showToast(err.message, true);
  }
}

export async function enableRssQuick() {
  try {
    state.settings = await api("/api/settings", {
      method: "PUT",
      body: JSON.stringify({ rss_news_enabled: true }),
    });
    state.rssLoaded = false;
    applySettingsUI();
    renderSettingsView();
    showToast(t("settings.savedToast"));
  } catch (err) {
    showToast(err.message, true);
  }
}

export async function resetBrandingToDefaults() {
  if (!confirm(t("branding.resetConfirm"))) return;
  try {
    state.branding = await api("/api/branding/reset", { method: "POST", body: JSON.stringify({}) });
    applyBrandingUI();
    renderSettingsView();
    showToast(t("branding.resetToast"));
  } catch (err) {
    showToast(err.message, true);
  }
}

function renderAccountSectionHtml() {
  const isAuthMode = state.auth?.auth_mode === "auth";
  if (!isAuthMode) {
    return `
      <div class="settings-section-head">
        <h2>${esc(t("settings.navAccount"))}</h2>
        <p class="muted">${esc(t("auth.upgradeToAuthDesc"))}</p>
      </div>

      <div class="settings-card">
        <div class="settings-card-header">
          <h3 class="settings-card-title">${esc(t("auth.localModeActive"))}</h3>
          <span class="pill pill-neutral">${esc(t("auth.localModeBadge"))}</span>
        </div>
        <p class="muted settings-note-box">${esc(t("auth.setupLocalDesc"))}</p>
      </div>

      <div class="settings-card">
        <div class="settings-card-header">
          <h3 class="settings-card-title">${esc(t("auth.upgradeToAuthTitle"))}</h3>
        </div>
        <p class="muted settings-note-box">${esc(t("auth.upgradeToAuthDesc"))}</p>
        <form id="account-upgrade-form" class="form-grid">
          <div class="form-field">
            <label for="upgrade-username">${esc(t("auth.usernameLabel"))} *</label>
            <input id="upgrade-username" name="username" required minlength="3" maxlength="40" autocomplete="username" placeholder="${esc(t("auth.usernamePlaceholder"))}" />
          </div>
          <div class="form-field">
            <label for="upgrade-display-name">${esc(t("auth.displayNameLabel"))}</label>
            <input id="upgrade-display-name" name="display_name" maxlength="80" autocomplete="name" placeholder="${esc(t("auth.displayNamePlaceholder"))}" />
          </div>
          <div class="form-field">
            <label for="upgrade-email">${esc(t("auth.emailLabel"))}</label>
            <input id="upgrade-email" name="email" type="email" maxlength="160" autocomplete="email" placeholder="${esc(t("auth.emailPlaceholder"))}" />
          </div>
          <div class="form-field">
            <label for="upgrade-warehouse">${esc(t("auth.warehouseNameOptionalLabel"))}</label>
            <input id="upgrade-warehouse" name="warehouse_name" maxlength="80" placeholder="${esc(t("auth.warehouseNameOptionalPlaceholder"))}" />
          </div>
          <div class="form-field full">
            <label for="upgrade-password">${esc(t("auth.passwordLabel"))} *</label>
            <input id="upgrade-password" name="password" type="password" required minlength="6" autocomplete="new-password" placeholder="${esc(t("auth.passwordPlaceholder"))}" />
          </div>
          <div class="form-actions full">
            <button type="submit" class="btn btn-primary">${esc(t("auth.createOwnerBtn"))}</button>
          </div>
        </form>
      </div>`;
  }

  const user = state.auth?.user || {};
  const roleKey = state.auth?.role ? `rbac.role_${state.auth.role}` : "";
  const ownerOrAdmin = isOwner() || Boolean(user.is_platform_admin);
  const regEnabled = Boolean(
    state.settings?.allow_public_registration ?? state.auth?.allow_public_registration ?? true
  );

  return `
    <div class="settings-section-head">
      <h2>${esc(t("auth.profileTitle"))}</h2>
      <p class="muted">${esc(t("auth.profileSubtitle"))}</p>
    </div>

    <div class="settings-card">
      <div class="settings-card-header">
        <h3 class="settings-card-title">${esc(user.username || "")}</h3>
        ${
          roleKey
            ? `<span class="pill pill-info">${esc(t("auth.roleAccountLabel"))}: ${esc(t(roleKey))}</span>`
            : ""
        }
      </div>
      <form id="account-profile-form" class="form-grid">
        <div class="form-field">
          <label for="account-display-name">${esc(t("auth.displayNameLabel"))}</label>
          <input id="account-display-name" name="display_name" maxlength="80" value="${esc(user.display_name || "")}" placeholder="${esc(t("auth.displayNamePlaceholder"))}" />
        </div>
        <div class="form-field">
          <label for="account-email">${esc(t("auth.emailLabel"))}</label>
          <input id="account-email" name="email" type="email" maxlength="160" value="${esc(user.email || "")}" placeholder="${esc(t("auth.emailPlaceholder"))}" />
        </div>
        <div class="form-field full">
          <div class="muted">${esc(t("auth.passwordSectionHint"))}</div>
        </div>
        <div class="form-field">
          <label for="account-current-password">${esc(t("auth.currentPasswordLabel"))}</label>
          <input id="account-current-password" name="current_password" type="password" autocomplete="current-password" />
        </div>
        <div class="form-field">
          <label for="account-new-password">${esc(t("auth.newPasswordLabel"))}</label>
          <input id="account-new-password" name="new_password" type="password" minlength="6" autocomplete="new-password" placeholder="${esc(t("auth.passwordPlaceholder"))}" />
        </div>
        <div class="form-actions full">
          <button type="submit" class="btn btn-primary">${esc(t("actions.save"))}</button>
        </div>
      </form>
    </div>

    ${
      ownerOrAdmin
        ? `<div class="settings-card">
             <div class="settings-item-list">
               <div class="settings-item-row">
                 <div class="settings-item-info">
                   <label class="settings-item-title" for="toggle-account-public-registration">${esc(t("auth.publicRegistrationLabel"))}</label>
                   <div class="settings-item-desc">${esc(t("auth.publicRegistrationDesc"))}</div>
                 </div>
                 ${renderToggleSwitch(`id="toggle-account-public-registration" data-global-setting-toggle="allow_public_registration" ${regEnabled ? "checked" : ""} ${isOwner() ? "" : "disabled"}`)}
               </div>
             </div>
           </div>`
        : ""
    }

    <div class="settings-card">
      <div class="settings-danger-row">
        <p class="muted">${esc(t("auth.loginSubtitle"))}</p>
        <button type="button" class="btn btn-secondary" data-action="logout">${esc(t("auth.logoutBtn"))}</button>
      </div>
    </div>`;
}

function renderWarehouseSectionHtml() {
  const isAuthMode = state.auth?.auth_mode === "auth";
  const owner = isOwner();
  const activeWh = state.activeWarehouse;
  const warehouses = Array.isArray(state.warehouses) ? state.warehouses : [];
  const activeId = activeWh?.id || state.auth?.warehouse_id || 0;

  const activeWhCardHtml = activeWh
    ? `<div class="settings-card">
         <div class="settings-card-header">
           <h3 class="settings-card-title">${esc(t("warehouses.activeCardTitle"))}</h3>
           <span class="pill pill-success">${esc(t("warehouses.activeBadge"))}</span>
         </div>
         ${!owner ? `<div class="info-box settings-note-box">${esc(t("settings.ownerOnlyHint"))}</div>` : ""}
         <form id="warehouse-edit-form" class="form-grid">
           <div class="form-field">
             <label for="wh-edit-name">${esc(t("warehouses.nameLabel"))} *</label>
             <input id="wh-edit-name" name="name" required maxlength="80" value="${esc(activeWh.name || "")}" placeholder="${esc(t("warehouses.namePlaceholder"))}" ${owner ? "" : "disabled"} />
           </div>
           <div class="form-field">
             <label for="wh-edit-desc">${esc(t("warehouses.descriptionLabel"))}</label>
             <input id="wh-edit-desc" name="description" maxlength="400" value="${esc(activeWh.description || "")}" placeholder="${esc(t("warehouses.descriptionPlaceholder"))}" ${owner ? "" : "disabled"} />
           </div>
           ${
             owner
               ? `<div class="settings-form-footer full">
                    ${
                      warehouses.length > 1
                        ? `<button type="button" id="btn-delete-warehouse" class="btn btn-danger btn-sm">${esc(t("warehouses.deleteBtn"))}</button>`
                        : `<span></span>`
                    }
                    <button type="submit" class="btn btn-primary btn-sm">${esc(t("actions.save"))}</button>
                  </div>`
               : ""
           }
         </form>
       </div>`
    : "";

  const listItemsHtml = warehouses.length
    ? warehouses
        .map((w) => {
          const isCur = Number(w.id) === Number(activeId);
          const rolePill =
            isAuthMode && w.role
              ? `<span class="pill pill-info">${esc(t(`rbac.role_${w.role}`))}</span>`
              : "";
          return `
            <div class="manager-row">
              <div class="manager-row-main">
                <span class="manager-row-text">
                  <span class="manager-row-title">
                    ${esc(w.name)}
                    ${isCur ? `<span class="pill pill-success">${esc(t("warehouses.activeBadge"))}</span>` : ""}
                    ${rolePill}
                  </span>
                  ${w.description ? `<span class="manager-row-meta">${esc(w.description)}</span>` : ""}
                </span>
              </div>
              <div class="manager-row-actions">
                ${
                  !isCur
                    ? `<button type="button" class="btn btn-secondary btn-sm" data-switch-warehouse-id="${esc(w.id)}">${esc(t("warehouses.switchBtn"))}</button>`
                    : ""
                }
              </div>
            </div>
            ${isCur ? renderStorageLocationsSectionHtml({ embedded: true, warehouseId: w.id, warehouseName: w.name }) : ""}`;
        })
        .join("")
    : `<div class="muted">${esc(t("common.no_records"))}</div>`;

  const membersCardHtml = !isAuthMode
    ? `<div class="settings-card">
         <div class="settings-card-header">
           <h3 class="settings-card-title">${esc(t("warehouses.membersCardTitle"))}</h3>
         </div>
         <p class="muted settings-note-box">${esc(t("warehouses.membersLocalHint"))}</p>
       </div>`
    : activeWh
    ? `<div class="settings-card">
         <div class="settings-card-header">
           <h3 class="settings-card-title">${esc(t("warehouses.membersCardTitle"))}</h3>
         </div>
         <p class="muted settings-note-box">${esc(t(owner ? "warehouses.membersHint" : "settings.ownerOnlyHint"))}</p>
         <div id="warehouse-members-list" class="manager-list">
           <div class="muted">${esc(t("common.loading"))}</div>
         </div>
         ${
           owner
             ? `<form id="warehouse-add-member-form" class="warehouse-subform">
                  <div class="form-section-title">${esc(t("warehouses.addMemberTitle"))}</div>
                  <div class="manager-form-grid">
                    <input name="username" required minlength="3" maxlength="40" placeholder="${esc(t("auth.usernamePlaceholder"))}" aria-label="${esc(t("auth.usernameLabel"))}" />
                    <select name="role" aria-label="${esc(t("warehouses.memberRoleLabel"))}">
                      <option value="editor">${esc(t("rbac.role_editor"))}</option>
                      <option value="viewer">${esc(t("rbac.role_viewer"))}</option>
                      <option value="owner">${esc(t("rbac.role_owner"))}</option>
                    </select>
                    <input name="password" type="password" minlength="6" placeholder="${esc(t("warehouses.memberPasswordOptionalPlaceholder"))}" aria-label="${esc(t("auth.passwordLabel"))}" />
                    <div class="manager-form-actions">
                      <button type="submit" class="btn btn-primary btn-sm">${esc(t("warehouses.addMemberBtn"))}</button>
                    </div>
                  </div>
                </form>`
             : ""
         }
       </div>`
    : "";

  const matrix = activeWh?.visibility_matrix || {};
  const rbacCardHtml =
    isAuthMode && owner && activeWh
      ? `<div class="settings-card">
           <div class="settings-card-header">
             <h3 class="settings-card-title">${esc(t("rbac.matrixCardTitle"))}</h3>
           </div>
           <p class="muted settings-note-box">${esc(t("rbac.matrixCardDesc"))}</p>
           <div class="table-wrap">
             <table id="rbac-matrix-table" class="rbac-matrix-table">
               <thead>
                 <tr>
                   <th>${esc(t("rbac.colFeature"))}</th>
                   <th class="rbac-role-col">${esc(t("rbac.role_owner"))}</th>
                   <th class="rbac-role-col">${esc(t("rbac.role_editor"))}</th>
                   <th class="rbac-role-col">${esc(t("rbac.role_viewer"))}</th>
                 </tr>
               </thead>
               <tbody>
                 ${RBAC_FEATURES.map((feat) => {
                   const featLabel = t(`rbac.feature_${feat}`);
                   const edChecked = Boolean(matrix.editor?.[feat]);
                   const vwChecked = Boolean(matrix.viewer?.[feat]);
                   return `
                     <tr>
                       <td>${esc(featLabel)}</td>
                       <td class="rbac-role-col">${renderToggleSwitch(`checked disabled aria-label="${esc(featLabel)} — ${esc(t("rbac.role_owner"))}"`, true)}</td>
                       <td class="rbac-role-col">${renderToggleSwitch(`data-rbac-role="editor" data-rbac-feature="${esc(feat)}" ${edChecked ? "checked" : ""} aria-label="${esc(featLabel)} — ${esc(t("rbac.role_editor"))}"`, true)}</td>
                       <td class="rbac-role-col">${renderToggleSwitch(`data-rbac-role="viewer" data-rbac-feature="${esc(feat)}" ${vwChecked ? "checked" : ""} aria-label="${esc(featLabel)} — ${esc(t("rbac.role_viewer"))}"`, true)}</td>
                     </tr>`;
                 }).join("")}
               </tbody>
             </table>
           </div>
         </div>`
      : "";

  return `
    <div class="settings-section-head">
      <h2>${esc(t("warehouses.sectionTitle"))}</h2>
      <p class="muted">${esc(t("warehouses.sectionSubtitle"))}</p>
    </div>

    ${activeWhCardHtml}

    <div class="settings-card">
      <div class="settings-card-header">
        <h3 class="settings-card-title">${esc(t("warehouses.listCardTitle"))}</h3>
      </div>
      <div id="warehouses-list" class="manager-list">${listItemsHtml}</div>
      <form id="warehouse-create-form" class="warehouse-subform">
        <div class="form-section-title">${esc(t("warehouses.createTitle"))}</div>
        <div class="manager-form-grid">
          <input name="name" required maxlength="80" placeholder="${esc(t("warehouses.namePlaceholder"))}" aria-label="${esc(t("warehouses.nameLabel"))}" />
          <input name="description" maxlength="400" placeholder="${esc(t("warehouses.descriptionPlaceholder"))}" aria-label="${esc(t("warehouses.descriptionLabel"))}" />
          <div class="manager-form-actions">
            <button type="submit" class="btn btn-primary btn-sm">${esc(t("warehouses.createBtn"))}</button>
          </div>
        </div>
      </form>
    </div>

    ${membersCardHtml}
    ${rbacCardHtml}`;
}

function renderStorageLocationsSectionHtml({ embedded = false, warehouseId = 0, warehouseName = "" } = {}) {
  const canManage = can("manage_lookups");
  const locations = Array.isArray(state.locations) ? state.locations : [];
  const wid = String(warehouseId || "");
  const isOpen = wid ? openLocationWarehouseIds.has(wid) : false;

  const addFormHtml = canManage
    ? `<form id="loc-add-form" class="locations-add-form">
         <div class="locations-add-grid">
           <div class="form-field">
             <label for="loc-add-code">${esc(t("locations.codeLabel"))} *</label>
             <input id="loc-add-code" name="code" maxlength="64" required placeholder="${esc(t("locations.codePlaceholder"))}" />
           </div>
           <div class="form-field">
             <label for="loc-add-name">${esc(t("locations.nameLabel"))}</label>
             <input id="loc-add-name" name="name" maxlength="120" placeholder="${esc(t("locations.namePlaceholder"))}" />
           </div>
           <div class="form-field">
             <label for="loc-add-notes">${esc(t("locations.notesLabel"))}</label>
             <input id="loc-add-notes" name="notes" maxlength="400" />
           </div>
           <div class="locations-add-actions">
             <button type="button" class="btn btn-primary btn-sm" data-action="add-location">${esc(t("locations.addBtn"))}</button>
           </div>
         </div>
       </form>`
    : "";

  const rowsHtml = locations.length
    ? locations
        .map((loc) => {
          const linkedCount = (Number(loc.part_count) || 0) + (Number(loc.set_count) || 0);
          const actionsHtml = canManage
            ? `<div class="locations-row-actions">
                 <button type="button" class="btn btn-secondary btn-sm" data-action="edit-location" data-id="${esc(loc.id)}" title="${esc(t("actions.edit"))}">${esc(t("actions.edit"))}</button>
                 <button type="button" class="btn btn-danger btn-sm" data-action="delete-location" data-id="${esc(loc.id)}" title="${esc(t("actions.delete"))}">${esc(t("actions.delete"))}</button>
               </div>`
            : `<span class="muted">-</span>`;
          return `
            <tr>
              <td><code class="locations-code-badge">${esc(loc.code || "")}</code></td>
              <td>${esc(loc.name || "-")}</td>
              <td class="locations-notes-cell">${esc(loc.notes || "-")}</td>
              <td class="locations-count-col">${esc(linkedCount)}</td>
              <td class="locations-actions-col">${actionsHtml}</td>
            </tr>`;
        })
        .join("")
    : "";

  const bodyHtml = locations.length
    ? `<div class="table-wrap locations-table-wrap">
         <table class="locations-table">
           <thead>
             <tr>
               <th>${esc(t("locations.colCode"))}</th>
               <th>${esc(t("locations.colName"))}</th>
               <th>${esc(t("locations.colNotes"))}</th>
               <th class="locations-count-col">${esc(t("locations.colItems"))}</th>
               <th class="locations-actions-col">${esc(t("locations.colActions"))}</th>
             </tr>
           </thead>
           <tbody>${rowsHtml}</tbody>
         </table>
       </div>`
    : `<div class="locations-empty muted">${esc(t("locations.emptyState"))}</div>`;

  if (embedded) {
    return `
      <details class="warehouse-locations-accordion" data-warehouse-id="${esc(wid)}" ${isOpen ? "open" : ""}>
        <summary class="warehouse-locations-summary">
          <span class="warehouse-locations-summary-title">${esc(t("locations.title"))}</span>
          <span class="warehouse-locations-summary-meta">
            <span class="pill pill-neutral">${esc(locations.length)}</span>
            <svg class="warehouse-locations-chevron" width="14" height="14" viewBox="0 0 12 12" fill="none" aria-hidden="true"><path d="M3 4.5L6 7.5L9 4.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>
          </span>
        </summary>
        <div class="warehouse-locations-body">
          <p class="muted locations-subtitle">${esc(t("locations.subtitle"))}</p>
          ${addFormHtml}
          ${bodyHtml}
        </div>
      </details>`;
  }

  return `
    <div class="settings-card locations-card">
      <div class="settings-card-header">
        <div>
          <h3 class="settings-card-title">${esc(t("locations.title"))}</h3>
          <p class="muted locations-subtitle">${esc(t("locations.subtitle"))}</p>
        </div>
        <span class="pill pill-neutral">${esc(locations.length)}</span>
      </div>
      ${addFormHtml}
      ${bodyHtml}
    </div>`;
}

const DEFAULT_ACTIVE_CURRENCIES = ["USD", "EUR", "GBP", "TRY"];
const COMMON_CURRENCIES = [
  "USD", "EUR", "GBP", "TRY", "CAD", "AUD", "CHF", "JPY",
  "PLN", "SEK", "NOK", "DKK", "CZK", "HUF", "RON", "BRL",
  "MXN", "KRW", "CNY", "INR", "AED", "SAR", "SGD", "HKD",
  "NZD", "ZAR",
];

function getActiveCurrencies(settingsObj = state.settings) {
  const list = Array.isArray(settingsObj?.active_currencies) ? settingsObj.active_currencies : [];
  const normalized = [];
  for (const raw of list) {
    const code = String(raw || "").trim().toUpperCase();
    if (code && !normalized.includes(code)) normalized.push(code);
  }
  return normalized.length ? normalized : [...DEFAULT_ACTIVE_CURRENCIES];
}

let _ratesPreviewFetchInFlight = false;
let _ratesPreviewAttempted = false;
let _ratesPreviewFallbackMeta = null;

function buildLiveRateChipsHtml(rates, baseCurr, activeCurrencies = getActiveCurrencies()) {
  if (!rates || typeof rates !== "object") return "";
  const normBase = String(baseCurr || "USD").toUpperCase();
  const chips = [];
  for (const cur of activeCurrencies) {
    if (cur === normBase) continue;
    const r = Number(rates[cur]);
    if (!Number.isFinite(r) || r <= 0) continue;
    const inverse = 1 / r;
    const decimals = inverse < 0.1 ? 4 : 2;
    chips.push(`<span class="settings-rate-chip">${esc(`1 ${cur} = ${inverse.toFixed(decimals)} ${normBase}`)}</span>`);
  }
  return chips.join("");
}

export async function addActiveCurrency() {
  const inp = document.getElementById("input-add-currency");
  if (!inp) return;
  const code = String(inp.value || "").trim().toUpperCase();
  if (!code) return;
  const activeCurrencies = getActiveCurrencies(state.settings);
  if (activeCurrencies.includes(code)) {
    showToast(t("settings.currencyAlreadyActive", { code }), true);
    inp.focus();
    return;
  }
  try {
    state.settings = await api("/api/settings", {
      method: "PUT",
      body: JSON.stringify({ active_currencies: [...activeCurrencies, code] }),
    });
    _ratesPreviewAttempted = false;
    _ratesPreviewFallbackMeta = null;
    showToast(t("settings.currencyAddedToast", { code }));
    await loadAll();
    renderSettingsView();
  } catch (err) {
    showToast(err.message, true);
  }
}

export async function removeActiveCurrency(rawCode) {
  const code = String(rawCode || "").trim().toUpperCase();
  if (!code) return;
  const activeCurrencies = getActiveCurrencies(state.settings);
  const baseCurr = String(state.settings?.base_currency || "USD").toUpperCase();
  if (code === baseCurr || activeCurrencies.length <= 1) return;
  try {
    state.settings = await api("/api/settings", {
      method: "PUT",
      body: JSON.stringify({ active_currencies: activeCurrencies.filter((c) => c !== code) }),
    });
    _ratesPreviewAttempted = false;
    _ratesPreviewFallbackMeta = null;
    showToast(t("settings.currencyRemovedToast", { code }));
    await loadAll();
    renderSettingsView();
  } catch (err) {
    showToast(err.message, true);
  }
}

export async function saveManualExchangeRates() {
  const inputs = Array.from(document.querySelectorAll("[data-manual-rate-currency]"));
  if (!inputs.length) return;
  const manual_exchange_rates = {};
  for (const inp of inputs) {
    const cur = (inp.dataset.manualRateCurrency || "").trim().toUpperCase();
    if (!cur) continue;
    const raw = String(inp.value ?? "").trim();
    if (raw === "") {
      manual_exchange_rates[cur] = null;
      continue;
    }
    const num = parseFloat(raw.replace(",", "."));
    if (!Number.isFinite(num) || num <= 0) {
      showToast(t("settings.manualRatesHint"), true);
      inp.focus();
      return;
    }
    manual_exchange_rates[cur] = num;
  }
  try {
    state.settings = await api("/api/settings", {
      method: "PUT",
      body: JSON.stringify({ manual_exchange_rates }),
    });
    _ratesPreviewAttempted = false;
    _ratesPreviewFallbackMeta = null;
    showToast(t("settings.manualRatesSaved"));
    await loadAll();
    renderSettingsView();
  } catch (err) {
    showToast(err.message, true);
  }
}

function renderGeneralSectionHtml(s, brandLangs) {
  const owner = isOwner();
  const canManageRates = can("manage_integrations") || owner;
  const isAuthMode = state.auth?.auth_mode === "auth";
  const regEnabled = Boolean(
    s.allow_public_registration ?? state.auth?.allow_public_registration ?? true
  );
  const baseCurr = String(s.base_currency || "USD").toUpperCase();
  const activeCurrencies = getActiveCurrencies(s);
  const baseCurrencyOptions = activeCurrencies.includes(baseCurr)
    ? activeCurrencies
    : [baseCurr, ...activeCurrencies];
  const provider = String(s.exchange_rate_provider || "frankfurter").toLowerCase();
  const manualRates = s.manual_exchange_rates && typeof s.manual_exchange_rates === "object"
    ? s.manual_exchange_rates
    : {};
  const activeRatesMeta = state.portfolio?.rates_meta?.rates
    ? state.portfolio.rates_meta
    : _ratesPreviewFallbackMeta;
  const rateChipsHtml = buildLiveRateChipsHtml(activeRatesMeta?.rates, baseCurr, activeCurrencies);
  const activeCurrencyChipsHtml = activeCurrencies
    .map((code) => {
      const canRemove = canManageRates && code !== baseCurr && activeCurrencies.length > 1;
      return `<span class="currency-chip${code === baseCurr ? " is-base" : ""}">
        <span>${esc(code)}</span>
        ${
          canRemove
            ? `<button type="button" class="currency-chip-remove" data-action="remove-active-currency" data-code="${esc(code)}" title="${esc(t("settings.removeCurrencyTitle", { code }))}" aria-label="${esc(t("settings.removeCurrencyTitle", { code }))}">&times;</button>`
            : ""
        }
      </span>`;
    })
    .join("");
  const datalistOptionsHtml = COMMON_CURRENCIES.map((code) => `<option value="${esc(code)}"></option>`).join("");
  const manualRateRowsHtml = activeCurrencies
    .filter((cur) => cur !== baseCurr)
    .map((cur) => {
      const val = manualRates[cur];
      const prefill = val !== null && val !== undefined && Number.isFinite(Number(val)) && Number(val) > 0
        ? String(val)
        : "";
      return `
        <label class="manual-rate-row">
          <span>1 ${esc(cur)} =</span>
          <input type="number" step="any" min="0.0001" data-manual-rate-currency="${esc(cur)}" value="${esc(prefill)}" placeholder="${esc(t("settings.manualRatePlaceholder"))}" ${canManageRates ? "" : "disabled"} />
          <span>${esc(baseCurr)}</span>
        </label>`;
    })
    .join("");

  return `
    <div class="settings-section-head">
      <h2>${esc(t("settings.generalTitle"))}</h2>
      <p class="muted">${esc(t("settings.generalSubtitle"))}</p>
    </div>

    ${!owner ? `<div class="info-box settings-note-box">${esc(t("settings.ownerOnlyHint"))}</div>` : ""}

    <div class="settings-card">
      <div class="settings-item-list">
        <div class="settings-item-row">
          <div class="settings-item-info">
            <label class="settings-item-title" for="setting-default-language">${esc(t("settings.defaultLanguage"))}</label>
            <div class="settings-item-desc">${esc(t("settings.defaultLanguageHint"))}</div>
          </div>
          <select id="setting-default-language" class="settings-inline-select" name="default_language" ${owner ? "" : "disabled"}>
            ${brandLangs
              .map(
                (lc) =>
                  `<option value="${esc(lc)}" ${lc === (s.default_language || "en") ? "selected" : ""}>${esc(brandingLangDisplayName(lc))}</option>`
              )
              .join("")}
          </select>
        </div>

        <div class="settings-item-block">
          <div class="settings-item-row">
            <div class="settings-item-info">
              <label class="settings-item-title" for="setting-base-currency">${esc(t("settings.baseCurrencyLabel"))}</label>
              <div class="settings-item-desc">${esc(t("settings.baseCurrencyHint"))}</div>
            </div>
            <select id="setting-base-currency" class="settings-inline-select" name="base_currency" ${canManageRates ? "" : "disabled"}>
              ${baseCurrencyOptions
                .map(
                  (cur) =>
                    `<option value="${esc(cur)}" ${cur === baseCurr ? "selected" : ""}>${esc(cur)}</option>`
                )
                .join("")}
            </select>
          </div>

          <div class="settings-item-row settings-currencies-row">
            <div class="settings-currencies-head">
              <div class="settings-item-info">
                <label class="settings-item-title" for="input-add-currency">${esc(t("settings.activeCurrenciesLabel"))}</label>
                <div class="settings-item-desc">${esc(t("settings.activeCurrenciesHint"))} <a href="https://www.iban.com/currency-codes" target="_blank" rel="noopener noreferrer" class="settings-ref-link">${esc(t("settings.isoCodesRefLink"))} ↗</a></div>
              </div>
              ${
                canManageRates
                  ? `<div class="currency-add-row">
                       <input id="input-add-currency" type="text" maxlength="3" list="common-currencies-datalist" placeholder="${esc(t("settings.addCurrencyPlaceholder"))}" autocomplete="off" />
                       <datalist id="common-currencies-datalist">${datalistOptionsHtml}</datalist>
                       <button type="button" class="btn btn-secondary btn-sm" data-action="add-active-currency">${esc(t("settings.addCurrencyBtn"))}</button>
                     </div>`
                  : ""
              }
            </div>
            <div class="active-currencies-list">${activeCurrencyChipsHtml}</div>
          </div>

          <div class="settings-item-row">
            <div class="settings-item-info">
              <label class="settings-item-title" for="setting-exchange-rate-provider">${esc(t("settings.exchangeRateProviderLabel"))}</label>
              <div class="settings-item-desc">${esc(t("settings.exchangeRateProviderHint"))}</div>
            </div>
            <select id="setting-exchange-rate-provider" class="settings-inline-select" name="exchange_rate_provider" ${canManageRates ? "" : "disabled"}>
              <option value="frankfurter" ${provider === "frankfurter" ? "selected" : ""}>${esc(t("settings.providerFrankfurter"))}</option>
              <option value="tcmb" ${provider === "tcmb" ? "selected" : ""}>${esc(t("settings.providerTcmb"))}</option>
              <option value="manual" ${provider === "manual" ? "selected" : ""}>${esc(t("settings.providerManual"))}</option>
            </select>
          </div>

          <div id="settings-live-rates-preview" class="settings-rates-strip">
            <span class="muted">${esc(t("settings.liveRatesLabel"))}:</span>
            ${rateChipsHtml || `<span class="muted">${esc(t("settings.liveRatesEmpty"))}</span>`}
            <div class="settings-rates-actions">
              <button type="button" class="btn btn-secondary btn-sm" data-action="refresh-rates">${esc(t("portfolio.refreshRates"))}</button>
            </div>
          </div>
          <div class="settings-rates-note muted">${esc(t("settings.exchangeRateBaseNote", { base: baseCurr }))}</div>

          ${
            provider === "manual"
              ? `<div class="manual-rates-grid">
                   <div class="manual-rates-grid-head">
                     <div class="manual-rates-grid-title">${esc(t("settings.manualRatesTitle"))}</div>
                     <div class="settings-item-desc">${esc(t("settings.manualRatesHint"))}</div>
                   </div>
                   <div class="manual-rates-grid-rows">
                     ${manualRateRowsHtml}
                   </div>
                   <div class="manual-rates-actions">
                     <button type="button" class="btn btn-primary btn-sm" data-action="save-manual-rates" ${canManageRates ? "" : "disabled"}>${esc(t("settings.saveManualRatesBtn"))}</button>
                   </div>
                 </div>`
              : ""
          }
        </div>

        ${
          isAuthMode
            ? `<div class="settings-item-row">
                 <div class="settings-item-info">
                   <label class="settings-item-title" for="toggle-general-public-registration">${esc(t("auth.publicRegistrationLabel"))}</label>
                   <div class="settings-item-desc">${esc(t("auth.publicRegistrationDesc"))}</div>
                 </div>
                 ${renderToggleSwitch(`id="toggle-general-public-registration" data-global-setting-toggle="allow_public_registration" ${regEnabled ? "checked" : ""} ${owner ? "" : "disabled"}`)}
               </div>`
            : ""
        }
      </div>
    </div>`;
}

function renderBrandingSectionHtml(b, brandLangs, initialContentLang, workingTaglines, workingDisclaimers) {
  const currentTheme = /^#[0-9a-fA-F]{6}$/.test(b.theme_color || "")
    ? b.theme_color.toLowerCase()
    : "#d92323";

  return `
    <div class="settings-section-head">
      <h2>${esc(t("settings.navBranding"))}</h2>
      <p class="muted">${esc(t("branding.subtitle"))}</p>
    </div>

    <form id="branding-form" class="settings-stack">
      <div class="settings-card">
        <div class="settings-card-header">
          <h3 class="settings-card-title">${esc(t("branding.cardIdentityTitle"))}</h3>
        </div>
        <div class="form-grid">
          <div class="form-field full">
            <label for="brand-name-input">${esc(t("branding.brandNameLabel"))}</label>
            <input id="brand-name-input" name="brand_name" required maxlength="80" value="${esc(b.brand_name || "")}" placeholder="${esc(t("branding.brandNamePlaceholder"))}" />
          </div>
          <div class="form-field full">
            <label for="brand-theme-color-picker">${esc(t("branding.themeColorLabel"))}</label>
            <div class="brand-color-picker-row">
              <input type="color" id="brand-theme-color-picker" class="brand-color-input" value="${esc(currentTheme)}" />
              <input type="text" id="brand-theme-color-hex" name="theme_color" class="brand-color-hex-input" value="${esc(currentTheme)}" maxlength="7" />
              <div class="brand-color-swatches">
                ${BRAND_COLOR_PRESETS.map(
                  (hex) =>
                    `<button type="button" class="brand-color-swatch ${hex === currentTheme ? "active" : ""}" style="background:${esc(hex)}" data-action="pick-brand-color" data-color="${esc(hex)}" aria-label="${esc(hex)}" title="${esc(hex)}"></button>`
                ).join("")}
              </div>
            </div>
            <div class="muted">${esc(t("branding.themeColorHint"))}</div>
          </div>
          ${renderPhotoFieldHtml(
            b.logo_url || "",
            t("branding.logoLabel"),
            "modal-brand-logo",
            "clear-brand-logo",
            "branding.clearLogo",
            "branding.currentLogo"
          )}
        </div>
      </div>

      <div class="settings-card">
        <div class="settings-card-header">
          <h3 class="settings-card-title">${esc(t("branding.localizedSectionTitle"))}</h3>
          <select id="brand-content-lang" class="settings-inline-select" aria-label="${esc(t("branding.contentLangLabel"))}">
            ${brandLangs
              .map(
                (lc) =>
                  `<option value="${esc(lc)}" ${lc === initialContentLang ? "selected" : ""}>${esc(brandingLangDisplayName(lc))}</option>`
              )
              .join("")}
          </select>
        </div>
        <div class="form-grid">
          <div class="form-field full">
            <label for="brand-tagline-input">${esc(t("branding.taglineLabel"))}</label>
            <input id="brand-tagline-input" maxlength="240" value="${esc(workingTaglines[initialContentLang] || "")}" />
          </div>
          <div class="form-field full">
            <label for="brand-disclaimer-input">${esc(t("branding.disclaimerLabel"))}</label>
            <textarea id="brand-disclaimer-input" rows="2" maxlength="600">${esc(workingDisclaimers[initialContentLang] || "")}</textarea>
          </div>
        </div>
      </div>

      <div class="settings-card">
        <div class="settings-card-header">
          <h3 class="settings-card-title">${esc(t("branding.cardOperatorTitle"))}</h3>
        </div>
        <div class="form-grid">
          <div class="form-field full">
            <label for="brand-operator-name">${esc(t("branding.operatorNameLabel"))}</label>
            <input id="brand-operator-name" name="operator_name" maxlength="120" value="${esc(b.operator_name || "")}" placeholder="${esc(t("branding.operatorNamePlaceholder"))}" />
          </div>
          <div class="form-field">
            <label for="brand-contact-email">${esc(t("branding.contactEmailLabel"))}</label>
            <input type="email" id="brand-contact-email" name="contact_email" maxlength="160" value="${esc(b.contact_email || "")}" />
          </div>
          <div class="form-field">
            <label for="brand-social-url">${esc(t("branding.socialUrlLabel"))}</label>
            <input type="url" id="brand-social-url" name="social_url" maxlength="300" value="${esc(b.social_url || "")}" placeholder="https://" />
          </div>
        </div>
      </div>

      <div class="form-actions">
        <button type="submit" class="btn btn-primary">${esc(t("actions.save"))}</button>
      </div>
    </form>

    <div id="branding-dirty-bar" class="settings-dirty-bar hidden" role="region" aria-live="polite">
      <div class="settings-dirty-status">
        <span class="settings-dirty-dot" aria-hidden="true"></span>
        <span>${esc(t("settings.unsavedChanges"))}</span>
      </div>
      <div class="settings-dirty-actions">
        <button type="button" class="btn btn-secondary btn-sm" data-action="revert-branding">${esc(t("settings.revertChanges"))}</button>
        <button type="submit" form="branding-form" class="btn btn-primary btn-sm">${esc(t("actions.save"))}</button>
      </div>
    </div>`;
}

function renderKeyDisclosurePanel(target, hasKey, labelKey, isEnabled) {
  return `
    <div id="panel-key-${esc(target)}" class="settings-disclosure-panel ${isEnabled ? "" : "hidden"}">
      <div class="settings-key-meta">
        <label for="setting-${esc(target)}-key"><strong>${esc(t(labelKey))}</strong></label>
        <span class="pill ${hasKey ? "pill-success" : "pill-neutral"}" id="${esc(target)}-key-status">${esc(hasKey ? t("settings.keyConfigured") : t("settings.keyNotConfigured"))}</span>
      </div>
      <div class="input-with-btn">
        <input type="password" id="setting-${esc(target)}-key" autocomplete="off" placeholder="${esc(t("settings.keyPlaceholder"))}" />
        <button type="button" class="btn btn-primary btn-sm" data-action="save-setting-key" data-target="${esc(target)}">${esc(t("settings.saveKey"))}</button>
        ${hasKey ? `<button type="button" class="btn btn-danger btn-sm" data-action="clear-setting-key" data-target="${esc(target)}">${esc(t("settings.clearKey"))}</button>` : ""}
      </div>
    </div>`;
}

function renderIntegrationsSectionHtml(s) {
  const extBadge = `<span class="pill pill-info">${esc(t("settings.externalBadge"))}</span>`;
  return `
    <div class="settings-section-head">
      <h2>${esc(t("settings.navIntegrations"))}</h2>
      <p class="muted">${esc(t("settings.integrationsSubtitle"))}</p>
    </div>

    <div class="settings-card">
      <div class="settings-card-header">
        <h3 class="settings-card-title">${esc(t("settings.sectionOffline"))}</h3>
      </div>
      <div class="settings-item-list">
        <div class="settings-item-row">
          <div class="settings-item-info">
            <label class="settings-item-title" for="toggle-lego-links">${esc(t("settings.legoDeepLinks"))}</label>
            <div class="settings-item-desc">${esc(t("settings.descLegoDeepLinks"))}</div>
          </div>
          ${renderToggleSwitch(`id="toggle-lego-links" data-setting-toggle="lego_deep_links_enabled" ${s.lego_deep_links_enabled ? "checked" : ""}`)}
        </div>

        <div class="settings-item-row">
          <div class="settings-item-info">
            <label class="settings-item-title" for="toggle-bricklink-xml">${esc(t("settings.bricklinkXml"))}</label>
            <div class="settings-item-desc">${esc(t("settings.descBricklinkXml"))}</div>
          </div>
          ${renderToggleSwitch(`id="toggle-bricklink-xml" data-setting-toggle="bricklink_xml_export_enabled" ${s.bricklink_xml_export_enabled ? "checked" : ""}`)}
        </div>

        <div class="settings-item-row">
          <div class="settings-item-info">
            <label class="settings-item-title" for="toggle-print-labels">${esc(t("settings.printLabels"))}</label>
            <div class="settings-item-desc">${esc(t("settings.descPrintLabels"))}</div>
          </div>
          ${renderToggleSwitch(`id="toggle-print-labels" data-setting-toggle="print_labels_enabled" ${s.print_labels_enabled ? "checked" : ""}`)}
        </div>
      </div>
    </div>

    <div class="settings-card">
      <div class="settings-card-header">
        <h3 class="settings-card-title">${esc(t("settings.sectionExternal"))}</h3>
      </div>
      <div class="settings-item-list">
        <div class="settings-item-block">
          <div class="settings-item-row">
            <div class="settings-item-info">
              <div class="settings-item-title-line">
                <label class="settings-item-title" for="toggle-rebrickable">${esc(t("settings.rebrickableEnabled"))}</label>
                ${extBadge}
              </div>
              <div class="settings-item-desc">${esc(t("settings.descRebrickable"))}</div>
            </div>
            ${renderToggleSwitch(`id="toggle-rebrickable" data-setting-toggle="rebrickable_enabled" ${s.rebrickable_enabled ? "checked" : ""}`)}
          </div>
          ${renderKeyDisclosurePanel("rebrickable", Boolean(s.has_rebrickable_key), "settings.rebrickableApiKey", Boolean(s.rebrickable_enabled))}
        </div>

        <div class="settings-item-block">
          <div class="settings-item-row">
            <div class="settings-item-info">
              <div class="settings-item-title-line">
                <label class="settings-item-title" for="toggle-brickset">${esc(t("settings.bricksetEnabled"))}</label>
                ${extBadge}
              </div>
              <div class="settings-item-desc">${esc(t("settings.descBrickset"))}</div>
            </div>
            ${renderToggleSwitch(`id="toggle-brickset" data-setting-toggle="brickset_enabled" ${s.brickset_enabled ? "checked" : ""}`)}
          </div>
          ${renderKeyDisclosurePanel("brickset", Boolean(s.has_brickset_key), "settings.bricksetApiKey", Boolean(s.brickset_enabled))}
        </div>

        <div class="settings-item-row">
          <div class="settings-item-info">
            <div class="settings-item-title-line">
              <label class="settings-item-title" for="toggle-brickognize">${esc(t("settings.brickognizeEnabled"))}</label>
              ${extBadge}
            </div>
            <div class="settings-item-desc">${esc(t("settings.descBrickognize"))}</div>
          </div>
          ${renderToggleSwitch(`id="toggle-brickognize" data-setting-toggle="brickognize_enabled" ${s.brickognize_enabled ? "checked" : ""}`)}
        </div>

        <div class="settings-item-row">
          <div class="settings-item-info">
            <div class="settings-item-title-line">
              <label class="settings-item-title" for="toggle-rss-news">${esc(t("settings.rssEnabled"))}</label>
              ${extBadge}
              <button type="button" class="btn btn-ghost btn-sm" data-action="settings-nav" data-section="feeds">${esc(t("settings.manageFeedsLink"))}</button>
            </div>
            <div class="settings-item-desc">${esc(t("settings.descRss"))}</div>
          </div>
          ${renderToggleSwitch(`id="toggle-rss-news" data-setting-toggle="rss_news_enabled" ${s.rss_news_enabled ? "checked" : ""}`)}
        </div>
      </div>
    </div>

    <!-- Optional Discord & Telegram Webhooks card intentionally hidden from UI by default. -->
    <div class="settings-card hidden" aria-hidden="true" data-feature="f1-webhooks">
      <div class="settings-card-header">
        <h3 class="settings-card-title">${esc(t("webhooks.title"))}</h3>
        <p class="muted">${esc(t("webhooks.desc"))}</p>
      </div>
      <div class="settings-item-list">
        <div class="settings-item-row">
          <div class="settings-item-info">
            <label class="settings-item-title" for="toggle-webhooks-enabled">${esc(t("webhooks.enabledLabel"))}</label>
          </div>
          ${renderToggleSwitch(`id="toggle-webhooks-enabled" ${s.webhooks_enabled ? "checked" : ""}`)}
        </div>

        <div class="settings-item-row">
          <div class="settings-item-info">
            <label class="settings-item-title" for="toggle-webhook-missing">${esc(t("webhooks.onMissingLabel"))}</label>
          </div>
          ${renderToggleSwitch(`id="toggle-webhook-missing" ${s.webhook_on_missing !== false ? "checked" : ""}`, true)}
        </div>

        <div class="settings-item-row">
          <div class="settings-item-info">
            <label class="settings-item-title" for="toggle-webhook-overdue">${esc(t("webhooks.onLoanOverdueLabel"))}</label>
          </div>
          ${renderToggleSwitch(`id="toggle-webhook-overdue" ${s.webhook_on_loan_overdue !== false ? "checked" : ""}`, true)}
        </div>

        <div class="settings-item-block">
          <div class="settings-key-meta">
            <label for="input-discord-webhook"><strong>Discord Webhook URL</strong></label>
            <span class="pill ${s.has_discord_webhook ? "pill-success" : "pill-neutral"}">${esc(s.has_discord_webhook ? t("webhooks.configuredBadge") : t("webhooks.notConfiguredBadge"))}</span>
          </div>
          <div class="input-with-btn">
            <input type="password" id="input-discord-webhook" autocomplete="off" placeholder="${esc(t("webhooks.discordUrlPlaceholder"))}" />
            ${s.has_discord_webhook ? `<button type="button" class="btn btn-danger btn-sm" data-action="clear-discord-webhook">${esc(t("webhooks.clearBtn"))}</button>` : ""}
          </div>
        </div>

        <div class="settings-item-block">
          <div class="settings-key-meta">
            <label for="input-telegram-token"><strong>Telegram Bot Token</strong></label>
            <span class="pill ${s.has_telegram_bot_token ? "pill-success" : "pill-neutral"}">${esc(s.has_telegram_bot_token ? t("webhooks.configuredBadge") : t("webhooks.notConfiguredBadge"))}</span>
          </div>
          <div class="input-with-btn">
            <input type="password" id="input-telegram-token" autocomplete="off" placeholder="${esc(t("webhooks.telegramTokenPlaceholder"))}" />
            ${s.has_telegram_bot_token ? `<button type="button" class="btn btn-danger btn-sm" data-action="clear-telegram-token">${esc(t("webhooks.clearBtn"))}</button>` : ""}
          </div>
        </div>

        <div class="settings-item-block">
          <div class="settings-key-meta">
            <label for="input-telegram-chat-id"><strong>Telegram Chat ID</strong></label>
          </div>
          <div class="input-with-btn">
            <input type="text" id="input-telegram-chat-id" autocomplete="off" value="${esc(s.telegram_chat_id || "")}" placeholder="${esc(t("webhooks.telegramChatIdPlaceholder"))}" />
          </div>
        </div>

        <div class="settings-item-row">
          <div class="input-with-btn">
            <button type="button" class="btn btn-primary btn-sm" data-action="save-webhook-settings">${esc(t("webhooks.saveBtn"))}</button>
            <button type="button" class="btn btn-secondary btn-sm" data-action="test-webhook">${esc(t("webhooks.testBtn"))}</button>
            <button type="button" class="btn btn-secondary btn-sm" data-action="send-overdue-webhook">${esc(t("webhooks.overdueBtn"))}</button>
          </div>
        </div>
      </div>
    </div>`;
}

function renderFeedsSectionHtml(s) {
  return `
    <div class="settings-section-head">
      <h2>${esc(t("settings.navFeeds"))}</h2>
      <p class="muted">${esc(t("settings.feedsSubtitle"))}</p>
    </div>

    <div class="settings-card">
      <div class="settings-card-header">
        <h3 class="settings-card-title">${esc(t("settings.rssSources"))}</h3>
      </div>
      ${
        !s.rss_news_enabled
          ? `<div class="info-box settings-inline-banner">
               <span>${esc(t("settings.rssDisabledBanner"))}</span>
               <button type="button" class="btn btn-secondary btn-sm" data-action="enable-rss-quick">${esc(t("settings.enableRssQuickBtn"))}</button>
             </div>`
          : ""
      }
      <div id="settings-rss-list" class="manager-list"></div>
      <div class="manager-form-grid">
        <input type="hidden" id="rss-feed-edit-id" />
        <input id="rss-feed-name" maxlength="80" placeholder="${esc(t("rss.namePlaceholder"))}" />
        <input id="rss-feed-url" type="url" maxlength="500" placeholder="${esc(t("rss.urlPlaceholder"))}" />
        <div class="manager-form-actions">
          <button type="button" id="btn-cancel-rss-edit" class="btn btn-secondary btn-sm hidden" data-action="cancel-rss-edit">${esc(t("actions.cancel"))}</button>
          <button type="button" id="btn-save-rss-feed" class="btn btn-primary btn-sm" data-action="save-rss-feed">${esc(t("rss.addBtn"))}</button>
        </div>
      </div>
    </div>

    <div class="settings-card">
      <div class="settings-card-header">
        <h3 class="settings-card-title">${esc(t("searchProviders.sectionTitle"))}</h3>
      </div>
      <div class="muted">${esc(t("searchProviders.sectionHint"))}</div>
      <div id="settings-sp-list" class="manager-list"></div>
      <div class="manager-form-grid">
        <input type="hidden" id="sp-edit-id" />
        <input id="sp-name" maxlength="60" placeholder="${esc(t("searchProviders.namePlaceholder"))}" />
        <input id="sp-url-template" maxlength="500" placeholder="${esc(t("searchProviders.urlTemplatePlaceholder"))}" />
        <select id="sp-scope">
          <option value="both">${esc(t("searchProviders.scopeBoth"))}</option>
          <option value="part">${esc(t("searchProviders.scopePart"))}</option>
          <option value="set">${esc(t("searchProviders.scopeSet"))}</option>
        </select>
        <div class="manager-form-actions">
          <button type="button" id="btn-cancel-sp-edit" class="btn btn-secondary btn-sm hidden" data-action="cancel-sp-edit">${esc(t("actions.cancel"))}</button>
          <button type="button" id="btn-save-sp" class="btn btn-primary btn-sm" data-action="save-search-provider">${esc(t("searchProviders.addBtn"))}</button>
        </div>
      </div>
    </div>`;
}

function renderLabelsSectionHtml() {
  return `
    <div class="settings-section-head">
      <h2>${esc(t("settings.navLabels"))}</h2>
      <p class="muted">${esc(t("labels.templatesSectionSubtitle"))}</p>
    </div>

    <div class="settings-labels-layout">
      <div class="settings-labels-col-left">
        <div class="settings-card">
          <div class="settings-card-header">
            <h3 class="settings-card-title">${esc(t("labels.savedTemplatesTitle"))}</h3>
            <button type="button" class="btn btn-secondary btn-sm" data-action="new-label-template">${esc(t("labels.newTemplateBtn"))}</button>
          </div>
          <div id="settings-label-templates-list" class="manager-list"></div>
        </div>

        <form id="label-template-form" class="settings-card label-tpl-editor">
          <div class="settings-card-header">
            <h3 class="settings-card-title">${esc(t("labels.templateEditorTitle"))}</h3>
          </div>
          <input type="hidden" id="lt-edit-id" />
          <div class="label-tpl-dims-grid">
            <div class="form-field lt-span-2">
              <label for="lt-name">${esc(t("labels.templateNameLabel"))} *</label>
              <input id="lt-name" maxlength="80" required placeholder="${esc(t("labels.templateNamePlaceholder"))}" />
            </div>
            <div class="form-field">
              <label for="lt-preset">${esc(t("labels.paperPresetLabel"))}</label>
              <select id="lt-preset">
                <option value="custom">${esc(t("labels.presetCustom"))}</option>
                <option value="a4">${esc(t("labels.presetA4"))}</option>
                <option value="letter">${esc(t("labels.presetLetter"))}</option>
                <option value="thermal62">${esc(t("labels.presetThermal62"))}</option>
                <option value="thermal100">${esc(t("labels.presetThermal100"))}</option>
              </select>
            </div>
            <div class="form-field">
              <label for="lt-paper-mode">${esc(t("labels.paperModeLabel"))}</label>
              <select id="lt-paper-mode">
                <option value="sheet">${esc(t("labels.paperModeSheet"))}</option>
                <option value="roll">${esc(t("labels.paperModeRoll"))}</option>
              </select>
            </div>
            <div class="form-field">
              <label for="lt-label-w">${esc(t("labels.labelWidthMm"))}</label>
              <input type="number" id="lt-label-w" min="15" max="300" step="0.1" value="70" required />
            </div>
            <div class="form-field">
              <label for="lt-label-h">${esc(t("labels.labelHeightMm"))}</label>
              <input type="number" id="lt-label-h" min="10" max="300" step="0.1" value="37" required />
            </div>
            <div class="form-field lt-sheet-only">
              <label for="lt-cols">${esc(t("labels.columnsLabel"))}</label>
              <input type="number" id="lt-cols" min="1" max="12" step="1" value="3" />
            </div>
            <div class="form-field lt-sheet-only">
              <label for="lt-rows">${esc(t("labels.rowsLabel"))}</label>
              <input type="number" id="lt-rows" min="1" max="30" step="1" value="8" />
            </div>
            <div class="form-field lt-sheet-only">
              <label for="lt-page-w">${esc(t("labels.pageWidthMm"))}</label>
              <input type="number" id="lt-page-w" min="15" max="500" step="0.1" value="210" />
            </div>
            <div class="form-field lt-sheet-only">
              <label for="lt-page-h">${esc(t("labels.pageHeightMm"))}</label>
              <input type="number" id="lt-page-h" min="10" max="600" step="0.1" value="297" />
            </div>
            <div class="form-field">
              <label for="lt-margin-top">${esc(t("labels.marginTopMm"))}</label>
              <input type="number" id="lt-margin-top" min="0" max="100" step="0.1" value="0.5" />
            </div>
            <div class="form-field">
              <label for="lt-margin-left">${esc(t("labels.marginLeftMm"))}</label>
              <input type="number" id="lt-margin-left" min="0" max="100" step="0.1" value="0" />
            </div>
            <div class="form-field lt-sheet-only">
              <label for="lt-gap-x">${esc(t("labels.gapXMm"))}</label>
              <input type="number" id="lt-gap-x" min="0" max="50" step="0.1" value="0" />
            </div>
            <div class="form-field lt-sheet-only">
              <label for="lt-gap-y">${esc(t("labels.gapYMm"))}</label>
              <input type="number" id="lt-gap-y" min="0" max="50" step="0.1" value="0" />
            </div>
            <div class="form-field">
              <label for="lt-font-pt">${esc(t("labels.fontSizePt"))}</label>
              <input type="number" id="lt-font-pt" min="5" max="24" step="0.5" value="8.5" />
            </div>
            <div class="form-field">
              <label for="lt-barcode-type">${esc(t("labels.barcodeTypeLabel"))}</label>
              <select id="lt-barcode-type">
                <option value="qr">${esc(t("labels.barcodeQr"))}</option>
                <option value="code128">${esc(t("labels.barcodeCode128"))}</option>
                <option value="code39">${esc(t("labels.barcodeCode39"))}</option>
                <option value="ean13">${esc(t("labels.barcodeEan13"))}</option>
                <option value="none">${esc(t("labels.barcodeNone"))}</option>
              </select>
            </div>
            <div class="form-field" id="lt-qr-size-wrap">
              <label for="lt-qr-mm">${esc(t("labels.qrSizeMm"))}</label>
              <input type="number" id="lt-qr-mm" min="8" max="60" step="0.5" value="16" />
            </div>
          </div>
          <div class="studio-bulk-actions">
            <label class="checkbox-option"><input type="checkbox" id="lt-show-border" checked /><span>${esc(t("labels.fieldBorder"))}</span></label>
            <label class="checkbox-option"><input type="checkbox" id="lt-is-default" /><span>${esc(t("labels.setDefaultLabel"))}</span></label>
          </div>
          <div class="form-field">
            <label>${esc(t("labels.fieldsLabel"))}</label>
            <div class="label-tpl-fields-grid">
              ${LABEL_FIELD_META.map(
                ([key, i18nKey]) =>
                  `<label class="checkbox-option"><input type="checkbox" name="field_${esc(key)}" ${["photo", "brand_code", "name", "color", "qty", "storage"].includes(key) ? "checked" : ""} /><span>${esc(t(i18nKey))}</span></label>`
              ).join("")}
            </div>
          </div>
          <div id="lt-custom-text-wrap" class="form-field">
            <label for="lt-custom-text">${esc(t("labels.customTextLabel"))}</label>
            <input id="lt-custom-text" maxlength="120" placeholder="${esc(t("labels.customTextPlaceholder"))}" />
            <div class="cell-sub">${esc(t("labels.customTextHint"))}</div>
          </div>
          <div class="settings-form-footer">
            <button type="button" class="btn btn-danger btn-sm" data-action="reset-label-templates">${esc(t("labels.resetTemplatesBtn"))}</button>
            <div class="settings-dirty-actions">
              <button type="button" class="btn btn-secondary btn-sm" data-action="cancel-label-template-edit">${esc(t("labels.resetFormBtn"))}</button>
              <button type="submit" id="btn-save-lt" class="btn btn-primary btn-sm">${esc(t("labels.addTemplateBtn"))}</button>
            </div>
          </div>
        </form>
      </div>

      <div class="settings-labels-col-preview">
        <div id="lt-preview-panel" class="settings-card lt-preview-panel">
          <div class="lt-preview-header">
            <h3 class="settings-card-title">${esc(t("labels.previewTitle"))}</h3>
            <div class="lt-preview-meta">
              <span id="lt-preview-badge" class="pill pill-info"></span>
              <span id="lt-preview-dims" class="muted"></span>
            </div>
          </div>
          <div id="lt-preview-body"></div>
        </div>
      </div>
    </div>`;
}

function bindPublicRegistrationToggles() {
  document.querySelectorAll('[data-global-setting-toggle="allow_public_registration"]').forEach((chk) => {
    chk.addEventListener("change", async () => {
      const checked = Boolean(chk.checked);
      try {
        const updated = await api("/api/settings", {
          method: "PUT",
          body: JSON.stringify({ allow_public_registration: checked }),
        });
        state.settings = { ...(state.settings || {}), ...updated };
        if (state.auth) {
          state.auth.allow_public_registration = Boolean(updated.allow_public_registration);
        }
        showToast(t("settings.savedToast"));
      } catch (err) {
        chk.checked = !checked;
        showToast(err.message, true);
      }
    });
  });
}

function bindAccountSectionEvents() {
  const upgradeForm = document.getElementById("account-upgrade-form");
  if (upgradeForm) {
    upgradeForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const submitBtn = upgradeForm.querySelector('button[type="submit"]');
      if (submitBtn) submitBtn.disabled = true;
      const payload = Object.fromEntries(new FormData(upgradeForm).entries());
      try {
        const res = await api("/api/auth/register", {
          method: "POST",
          body: JSON.stringify(payload),
          skipAuthRedirect: true,
        });
        await clearApiCache();
        applyAuthState(res);
        const name = res.user?.display_name || res.user?.username || "";
        showToast(t("auth.registerSuccessToast", { name }));
        await loadAll();
      } catch (err) {
        showToast(err.message, true);
      } finally {
        if (submitBtn) submitBtn.disabled = false;
      }
    });
  }

  const profileForm = document.getElementById("account-profile-form");
  if (profileForm) {
    profileForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const submitBtn = profileForm.querySelector('button[type="submit"]');
      if (submitBtn) submitBtn.disabled = true;
      const fd = new FormData(profileForm);
      const payload = {
        display_name: (fd.get("display_name") || "").toString().trim(),
        email: (fd.get("email") || "").toString().trim(),
      };
      const newPw = (fd.get("new_password") || "").toString();
      if (newPw) {
        payload.current_password = (fd.get("current_password") || "").toString();
        payload.new_password = newPw;
      }
      try {
        const res = await api("/api/auth/profile", {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        applyAuthState(res);
        showToast(t("auth.profileSavedToast"));
        renderSettingsView();
      } catch (err) {
        showToast(err.message, true);
      } finally {
        if (submitBtn) submitBtn.disabled = false;
      }
    });
  }

  bindPublicRegistrationToggles();
}

async function loadWarehouseMembersList(wid) {
  const container = document.getElementById("warehouse-members-list");
  if (!container || !wid) return;
  const owner = isOwner();
  try {
    const res = await api(`/api/warehouses/${encodeURIComponent(wid)}/members`);
    const items = Array.isArray(res.items) ? res.items : [];
    if (!items.length) {
      container.innerHTML = `<div class="muted">${esc(t("common.no_records"))}</div>`;
      return;
    }
    container.innerHTML = items
      .map((m) => {
        const display = m.display_name || m.username;
        const metaParts = [`@${m.username}`, m.email].filter(Boolean).join(" · ");
        const actionsHtml = m.is_owner
          ? `<span class="pill pill-info">${esc(t("warehouses.ownerTag"))}</span>`
          : owner
          ? `<select class="settings-inline-select member-role-select" data-member-uid="${esc(m.user_id)}" aria-label="${esc(t("warehouses.memberRoleLabel"))}">
               <option value="owner" ${m.role === "owner" ? "selected" : ""}>${esc(t("rbac.role_owner"))}</option>
               <option value="editor" ${m.role === "editor" ? "selected" : ""}>${esc(t("rbac.role_editor"))}</option>
               <option value="viewer" ${m.role === "viewer" ? "selected" : ""}>${esc(t("rbac.role_viewer"))}</option>
             </select>
             <button type="button" class="btn btn-danger btn-sm" data-remove-member-uid="${esc(m.user_id)}" data-member-name="${esc(display)}">${esc(t("warehouses.removeMemberBtn"))}</button>`
          : `<span class="pill pill-neutral">${esc(t(`rbac.role_${m.role}`))}</span>`;

        return `
          <div class="manager-row member-row">
            <div class="manager-row-main">
              <span class="manager-row-text">
                <span class="manager-row-title">${esc(display)}</span>
                <span class="manager-row-meta">${esc(metaParts)}</span>
              </span>
            </div>
            <div class="manager-row-actions">${actionsHtml}</div>
          </div>`;
      })
      .join("");
  } catch (err) {
    container.innerHTML = `<div class="muted">${esc(err.message)}</div>`;
  }
}

function bindWarehouseSectionEvents() {
  const isAuthMode = state.auth?.auth_mode === "auth";
  const activeWh = state.activeWarehouse;
  const activeWid = activeWh?.id || state.auth?.warehouse_id || 0;

  const editForm = document.getElementById("warehouse-edit-form");
  if (editForm && activeWh && isOwner()) {
    editForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(editForm);
      const payload = {
        name: (fd.get("name") || "").toString().trim(),
        description: (fd.get("description") || "").toString().trim(),
      };
      try {
        await api(`/api/warehouses/${encodeURIComponent(activeWh.id)}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        await clearApiCache();
        showToast(t("warehouses.updatedToast"));
        await loadAll();
      } catch (err) {
        showToast(err.message, true);
      }
    });
  }

  const delBtn = document.getElementById("btn-delete-warehouse");
  if (delBtn && activeWh && isOwner()) {
    delBtn.addEventListener("click", async () => {
      if (!confirm(t("warehouses.deleteConfirm", { name: activeWh.name }))) return;
      delBtn.disabled = true;
      try {
        await api(`/api/warehouses/${encodeURIComponent(activeWh.id)}`, { method: "DELETE" });
        await clearApiCache();
        showToast(t("warehouses.deletedToast"));
        await loadAll();
      } catch (err) {
        showToast(err.message, true);
      } finally {
        delBtn.disabled = false;
      }
    });
  }

  document.querySelectorAll("#warehouses-list .warehouse-locations-accordion").forEach((detailsEl) => {
    detailsEl.addEventListener("toggle", () => {
      const wid = String(detailsEl.dataset.warehouseId || "");
      if (!wid) return;
      if (detailsEl.open) {
        openLocationWarehouseIds.add(wid);
      } else {
        openLocationWarehouseIds.delete(wid);
      }
    });
  });

  document.getElementById("warehouses-list")?.addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-switch-warehouse-id]");
    if (!btn) return;
    const wid = btn.dataset.switchWarehouseId;
    if (!wid) return;
    btn.disabled = true;
    try {
      const res = await api(`/api/warehouses/${encodeURIComponent(wid)}/switch`, {
        method: "POST",
        body: JSON.stringify({}),
      });
      await clearApiCache();
      uiState.selectedPartIds.clear();
      uiState.selectedSetIds.clear();
      state.rssLoaded = false;
      state.rssItems = [];
      state.rssSourcesStatus = [];
      applyAuthState(res);
      showToast(t("warehouses.switchedToast", { name: res.warehouse?.name || "" }));
      await loadAll();
    } catch (err) {
      showToast(err.message, true);
    } finally {
      btn.disabled = false;
    }
  });

  const createForm = document.getElementById("warehouse-create-form");
  if (createForm) {
    createForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const submitBtn = createForm.querySelector('button[type="submit"]');
      if (submitBtn) submitBtn.disabled = true;
      const fd = new FormData(createForm);
      const name = (fd.get("name") || "").toString().trim();
      const description = (fd.get("description") || "").toString().trim();
      try {
        const created = await api("/api/warehouses", {
          method: "POST",
          body: JSON.stringify({ name, description }),
        });
        await clearApiCache();
        createForm.reset();
        showToast(t("warehouses.createdToast", { name: created.name || name }));
        await loadAll();
      } catch (err) {
        showToast(err.message, true);
      } finally {
        if (submitBtn) submitBtn.disabled = false;
      }
    });
  }

  if (isAuthMode && activeWid) {
    loadWarehouseMembersList(activeWid);

    const membersListEl = document.getElementById("warehouse-members-list");
    if (membersListEl && isOwner()) {
      membersListEl.addEventListener("change", async (e) => {
        const sel = e.target.closest("[data-member-uid]");
        if (!sel) return;
        const uid = sel.dataset.memberUid;
        const role = sel.value;
        try {
          await api(`/api/warehouses/${encodeURIComponent(activeWid)}/members/${encodeURIComponent(uid)}`, {
            method: "PUT",
            body: JSON.stringify({ role }),
          });
          showToast(t("warehouses.memberUpdatedToast"));
          await loadWarehouseMembersList(activeWid);
        } catch (err) {
          showToast(err.message, true);
          await loadWarehouseMembersList(activeWid);
        }
      });

      membersListEl.addEventListener("click", async (e) => {
        const rmBtn = e.target.closest("[data-remove-member-uid]");
        if (!rmBtn) return;
        const uid = rmBtn.dataset.removeMemberUid;
        const name = rmBtn.dataset.memberName || "";
        if (!confirm(t("warehouses.removeMemberConfirm", { name }))) return;
        rmBtn.disabled = true;
        try {
          await api(`/api/warehouses/${encodeURIComponent(activeWid)}/members/${encodeURIComponent(uid)}`, {
            method: "DELETE",
          });
          showToast(t("warehouses.memberRemovedToast"));
          await loadWarehouseMembersList(activeWid);
        } catch (err) {
          showToast(err.message, true);
          rmBtn.disabled = false;
        }
      });
    }

    const addMemberForm = document.getElementById("warehouse-add-member-form");
    if (addMemberForm && isOwner()) {
      addMemberForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const submitBtn = addMemberForm.querySelector('button[type="submit"]');
        if (submitBtn) submitBtn.disabled = true;
        const payload = Object.fromEntries(new FormData(addMemberForm).entries());
        try {
          await api(`/api/warehouses/${encodeURIComponent(activeWid)}/members`, {
            method: "POST",
            body: JSON.stringify(payload),
          });
          addMemberForm.reset();
          showToast(t("warehouses.memberAddedToast"));
          await loadWarehouseMembersList(activeWid);
        } catch (err) {
          showToast(err.message, true);
        } finally {
          if (submitBtn) submitBtn.disabled = false;
        }
      });
    }

    const matrixTable = document.getElementById("rbac-matrix-table");
    if (matrixTable && isOwner()) {
      matrixTable.addEventListener("change", async (e) => {
        const chk = e.target.closest("[data-rbac-role][data-rbac-feature]");
        if (!chk) return;
        const role = chk.dataset.rbacRole;
        const feature = chk.dataset.rbacFeature;
        const checked = Boolean(chk.checked);
        try {
          const res = await api(`/api/warehouses/${encodeURIComponent(activeWid)}/permissions`, {
            method: "PUT",
            body: JSON.stringify({ visibility_matrix: { [role]: { [feature]: checked } } }),
          });
          if (res?.visibility_matrix) {
            if (state.activeWarehouse) {
              state.activeWarehouse.visibility_matrix = res.visibility_matrix;
            }
            const whInList = state.warehouses.find((w) => Number(w.id) === Number(activeWid));
            if (whInList) whInList.visibility_matrix = res.visibility_matrix;
          }
          showToast(t("rbac.matrixSavedToast"));
        } catch (err) {
          chk.checked = !checked;
          showToast(err.message, true);
        }
      });
    }
  }
}

function bindGeneralSectionEvents() {
  bindPublicRegistrationToggles();
  const canManageRates = can("manage_integrations") || isOwner();

  const baseCurSel = document.getElementById("setting-base-currency");
  if (baseCurSel && canManageRates) {
    baseCurSel.addEventListener("change", async () => {
      const prevCur = state.settings?.base_currency || "USD";
      const nextCur = baseCurSel.value || prevCur;
      if (nextCur === prevCur) return;
      try {
        state.settings = await api("/api/settings", {
          method: "PUT",
          body: JSON.stringify({ base_currency: nextCur }),
        });
        _ratesPreviewAttempted = false;
        _ratesPreviewFallbackMeta = null;
        showToast(t("settings.baseCurrencySaved"));
        await loadAll();
        renderSettingsView();
      } catch (err) {
        baseCurSel.value = prevCur;
        showToast(err.message, true);
      }
    });
  }

  const addCurrInp = document.getElementById("input-add-currency");
  if (addCurrInp && canManageRates) {
    addCurrInp.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        addActiveCurrency();
      }
    });
  }

  const providerSel = document.getElementById("setting-exchange-rate-provider");
  if (providerSel && canManageRates) {
    providerSel.addEventListener("change", async () => {
      const prevProvider = state.settings?.exchange_rate_provider || "frankfurter";
      const nextProvider = providerSel.value || prevProvider;
      if (nextProvider === prevProvider) return;
      try {
        state.settings = await api("/api/settings", {
          method: "PUT",
          body: JSON.stringify({ exchange_rate_provider: nextProvider }),
        });
        _ratesPreviewAttempted = false;
        _ratesPreviewFallbackMeta = null;
        showToast(t("settings.savedToast"));
        await loadAll();
        renderSettingsView();
      } catch (err) {
        providerSel.value = prevProvider;
        showToast(err.message, true);
      }
    });
  }

  if (!state.portfolio?.rates_meta?.rates && !_ratesPreviewFetchInFlight && !_ratesPreviewAttempted) {
    _ratesPreviewFetchInFlight = true;
    _ratesPreviewAttempted = true;
    api("/api/currency/rates")
      .then((data) => {
        if (data && typeof data === "object") {
          _ratesPreviewFallbackMeta = data;
          if (state.activeTab === "ayarlar" && (state.activeSettingsSection || "general") === "general") {
            renderSettingsView();
          }
        }
      })
      .catch(() => {
        // Keep _ratesPreviewAttempted = true so we do not loop infinitely
      })
      .finally(() => {
        _ratesPreviewFetchInFlight = false;
      });
  }

  const langSel = document.getElementById("setting-default-language");
  if (!langSel || !isOwner()) return;
  langSel.addEventListener("change", async () => {
    const prevLang = state.settings?.default_language || "en";
    const nextLang = langSel.value || prevLang;
    if (nextLang === prevLang) return;
    try {
      state.settings = await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({ default_language: nextLang }),
      });
      if (nextLang !== currentLang() && window.I18n?.setLanguage) {
        await window.I18n.setLanguage(nextLang);
        syncLangSwitcherUI();
        updateExportLinks();
        showToast(t("settings.savedToast"));
        await loadAll();
        return;
      }
      renderSettingsView();
      showToast(t("settings.savedToast"));
    } catch (err) {
      langSel.value = prevLang;
      showToast(err.message, true);
    }
  });
}

function bindBrandingSectionEvents(b, initialContentLang, workingTaglines, workingDisclaimers) {
  bindPhotoUploader(
    "modal-brand-logo",
    b.logo_photo_id || "",
    b.logo_url || "",
    (st) => {
      uiState.activeBrandLogoState = st;
    },
    () => uiState.activeBrandLogoState
  );

  const colorPicker = document.getElementById("brand-theme-color-picker");
  const colorHex = document.getElementById("brand-theme-color-hex");
  if (colorPicker && colorHex) {
    colorPicker.addEventListener("input", () => {
      colorHex.value = colorPicker.value.toLowerCase();
      syncBrandingSwatches(colorHex.value);
      markBrandingDirty();
    });
    colorHex.addEventListener("input", () => {
      const val = colorHex.value.trim();
      if (/^#[0-9a-fA-F]{6}$/.test(val)) {
        colorPicker.value = val.toLowerCase();
        syncBrandingSwatches(val);
      } else {
        syncBrandingSwatches("");
      }
      markBrandingDirty();
    });
  }

  const brandContentLang = document.getElementById("brand-content-lang");
  const brandTaglineInp = document.getElementById("brand-tagline-input");
  const brandDisclaimerInp = document.getElementById("brand-disclaimer-input");
  if (brandContentLang && brandTaglineInp && brandDisclaimerInp) {
    brandTaglineInp.addEventListener("input", () => {
      const lc = brandContentLang.value;
      if (brandTaglineInp.value.trim()) workingTaglines[lc] = brandTaglineInp.value.trim();
      else delete workingTaglines[lc];
      markBrandingDirty();
    });
    brandDisclaimerInp.addEventListener("input", () => {
      const lc = brandContentLang.value;
      if (brandDisclaimerInp.value.trim()) workingDisclaimers[lc] = brandDisclaimerInp.value.trim();
      else delete workingDisclaimers[lc];
      markBrandingDirty();
    });
    brandContentLang.addEventListener("change", () => {
      const lc = brandContentLang.value;
      brandTaglineInp.value = workingTaglines[lc] || "";
      brandDisclaimerInp.value = workingDisclaimers[lc] || "";
    });
  }

  const brandForm = document.getElementById("branding-form");
  if (!brandForm) return;
  brandForm.addEventListener("input", (e) => {
    if (e.target?.id === "brand-content-lang") return;
    markBrandingDirty();
  });
  brandForm.addEventListener("change", (e) => {
    if (e.target?.id === "brand-content-lang") return;
    markBrandingDirty();
  });

  brandForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      if (brandContentLang && brandTaglineInp && brandDisclaimerInp) {
        const curLc = brandContentLang.value || initialContentLang;
        if (brandTaglineInp.value.trim()) workingTaglines[curLc] = brandTaglineInp.value.trim();
        else delete workingTaglines[curLc];
        if (brandDisclaimerInp.value.trim()) workingDisclaimers[curLc] = brandDisclaimerInp.value.trim();
        else delete workingDisclaimers[curLc];
      }
      const logoPhotoId = await resolveUploadedPhotoId(uiState.activeBrandLogoState, b.logo_photo_id || "");
      const fd = new FormData(brandForm);
      const payload = {
        brand_name: (fd.get("brand_name") || "").toString().trim(),
        taglines: workingTaglines,
        tagline_tr: workingTaglines.tr || "",
        tagline_en: workingTaglines.en || "",
        theme_color: (fd.get("theme_color") || "").toString().trim(),
        logo_photo_id: logoPhotoId,
        operator_name: (fd.get("operator_name") || "").toString().trim(),
        contact_email: (fd.get("contact_email") || "").toString().trim(),
        social_url: (fd.get("social_url") || "").toString().trim(),
        disclaimers: workingDisclaimers,
        disclaimer_tr: workingDisclaimers.tr || "",
        disclaimer_en: workingDisclaimers.en || "",
      };
      state.branding = await api("/api/branding", { method: "PUT", body: JSON.stringify(payload) });
      applyBrandingUI();
      renderSettingsView();
      showToast(t("branding.savedToast"));
    } catch (err) {
      showToast(err.message, true);
    }
  });
}

function bindIntegrationsSectionEvents() {
  const root = document.getElementById("settings-console-root");
  if (!root) return;
  root.querySelectorAll("[data-setting-toggle]").forEach((chk) => {
    chk.addEventListener("change", async () => {
      const key = chk.dataset.settingToggle;
      if (!key) return;
      const checked = Boolean(chk.checked);
      try {
        state.settings = await api("/api/settings", {
          method: "PUT",
          body: JSON.stringify({ [key]: checked }),
        });
        if (key === "rss_news_enabled") state.rssLoaded = false;
        applySettingsUI();
        if (key === "rebrickable_enabled") {
          document.getElementById("panel-key-rebrickable")?.classList.toggle("hidden", !checked);
        } else if (key === "brickset_enabled") {
          document.getElementById("panel-key-brickset")?.classList.toggle("hidden", !checked);
        }
        syncSidebarCounts();
        showToast(t("settings.savedToast"));
      } catch (err) {
        chk.checked = !checked;
        showToast(err.message, true);
      }
    });
  });

  ["rebrickable", "brickset"].forEach((target) => {
    const inp = document.getElementById(`setting-${target}-key`);
    if (!inp) return;
    inp.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        handleSettingsKeyAction("save-setting-key", target);
      }
    });
  });
}

function bindFeedsSectionEvents() {
  document.getElementById("settings-rss-list")?.addEventListener("change", async (e) => {
    const chk = e.target.closest("[data-rss-feed-id]");
    if (!chk) return;
    try {
      await api(`/api/rss-feeds/${encodeURIComponent(chk.dataset.rssFeedId)}`, {
        method: "PUT",
        body: JSON.stringify({ enabled: Boolean(chk.checked) }),
      });
      state.settings = await api("/api/settings");
      state.rssLoaded = false;
      applySettingsUI();
    } catch (err) {
      chk.checked = !chk.checked;
      showToast(err.message, true);
    }
  });

  document.getElementById("settings-sp-list")?.addEventListener("change", async (e) => {
    const chk = e.target.closest("[data-sp-id]");
    if (!chk) return;
    try {
      await api(`/api/search-providers/${encodeURIComponent(chk.dataset.spId)}`, {
        method: "PUT",
        body: JSON.stringify({ enabled: Boolean(chk.checked) }),
      });
      state.settings = await api("/api/settings");
    } catch (err) {
      chk.checked = !chk.checked;
      showToast(err.message, true);
    }
  });
}

function bindLabelsSectionEvents() {
  renderSettingsLabelTemplatesList();
  syncLabelTemplatePaperModeUI();
  syncLabelTemplateBarcodeUI();
  syncLabelTemplateCustomTextUI();

  const initTemplates = Array.isArray(state.settings?.label_templates) ? state.settings.label_templates : [];
  const initPreviewTpl = initTemplates.find((x) => x.is_default) || initTemplates[0];
  if (initPreviewTpl) {
    loadTemplateIntoEditorForm(initPreviewTpl, { asCopy: false });
    renderLabelTemplatePreview(initPreviewTpl, { source: "saved", activeId: initPreviewTpl.id });
  }

  const ltFormEl = document.getElementById("label-template-form");
  const refreshDraftPreview = () => {
    const draft = readLabelTemplateEditorValues();
    if (draft) {
      renderLabelTemplatePreview(draft, {
        source: draft.id ? "saved" : "editor",
        activeId: draft.id,
      });
    }
  };
  ltFormEl?.addEventListener("input", refreshDraftPreview);
  ltFormEl?.addEventListener("change", refreshDraftPreview);

  document.getElementById("lt-paper-mode")?.addEventListener("change", syncLabelTemplatePaperModeUI);
  document.getElementById("lt-barcode-type")?.addEventListener("change", syncLabelTemplateBarcodeUI);
  document.querySelector('#label-template-form input[name="field_custom_text"]')?.addEventListener("change", (e) => {
    syncLabelTemplateCustomTextUI();
    if (e.target.checked) document.getElementById("lt-custom-text")?.focus();
  });
  document.getElementById("lt-preset")?.addEventListener("change", (e) => {
    const preset = LABEL_PAPER_PRESETS[e.target.value];
    if (!preset) return;
    document.getElementById("lt-paper-mode").value = preset.paper_mode;
    document.getElementById("lt-page-w").value = preset.page_width_mm;
    document.getElementById("lt-page-h").value = preset.page_height_mm;
    document.getElementById("lt-cols").value = preset.columns;
    document.getElementById("lt-rows").value = preset.rows;
    document.getElementById("lt-label-w").value = preset.label_width_mm;
    document.getElementById("lt-label-h").value = preset.label_height_mm;
    document.getElementById("lt-margin-top").value = preset.margin_top_mm;
    document.getElementById("lt-margin-left").value = preset.margin_left_mm;
    document.getElementById("lt-gap-x").value = preset.gap_x_mm;
    document.getElementById("lt-gap-y").value = preset.gap_y_mm;
    syncLabelTemplatePaperModeUI();
    refreshDraftPreview();
  });

  ltFormEl?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const ltForm = e.target;
    const editId = (document.getElementById("lt-edit-id")?.value || "").trim();
    const paperMode = document.getElementById("lt-paper-mode")?.value || "sheet";
    const lblW = Number(document.getElementById("lt-label-w")?.value || 70);
    const lblH = Number(document.getElementById("lt-label-h")?.value || 37);
    const fields = {};
    LABEL_FIELD_META.forEach(([key]) => {
      fields[key] = Boolean(ltForm.querySelector(`input[name="field_${key}"]`)?.checked);
    });
    const payload = {
      name: (document.getElementById("lt-name")?.value || "").trim(),
      paper_mode: paperMode,
      label_width_mm: lblW,
      label_height_mm: lblH,
      page_width_mm: paperMode === "roll" ? lblW : Number(document.getElementById("lt-page-w")?.value || 210),
      page_height_mm: paperMode === "roll" ? lblH : Number(document.getElementById("lt-page-h")?.value || 297),
      columns: paperMode === "roll" ? 1 : Number(document.getElementById("lt-cols")?.value || 3),
      rows: paperMode === "roll" ? 1 : Number(document.getElementById("lt-rows")?.value || 8),
      margin_top_mm: Number(document.getElementById("lt-margin-top")?.value || 0),
      margin_left_mm: Number(document.getElementById("lt-margin-left")?.value || 0),
      gap_x_mm: paperMode === "roll" ? 0 : Number(document.getElementById("lt-gap-x")?.value || 0),
      gap_y_mm: paperMode === "roll" ? 0 : Number(document.getElementById("lt-gap-y")?.value || 0),
      font_size_pt: Number(document.getElementById("lt-font-pt")?.value || 8.5),
      qr_size_mm: Number(document.getElementById("lt-qr-mm")?.value || 16),
      barcode_type: document.getElementById("lt-barcode-type")?.value || "qr",
      show_qr: (document.getElementById("lt-barcode-type")?.value || "qr") !== "none",
      show_border: Boolean(document.getElementById("lt-show-border")?.checked),
      is_default: Boolean(document.getElementById("lt-is-default")?.checked),
      custom_text: (document.getElementById("lt-custom-text")?.value || "").trim(),
      fields,
    };
    try {
      if (editId) {
        const savedTpl = await api(`/api/label-templates/${encodeURIComponent(editId)}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        state.settings = await api("/api/settings");
        renderSettingsLabelTemplatesList();
        loadTemplateIntoEditorForm(savedTpl, { asCopy: false });
        renderLabelTemplatePreview(savedTpl, { source: "saved", activeId: savedTpl.id });
        showToast(t("labels.templateUpdatedToast"));
      } else {
        const savedTpl = await api("/api/label-templates", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        state.settings = await api("/api/settings");
        renderSettingsLabelTemplatesList();
        loadTemplateIntoEditorForm(savedTpl, { asCopy: false });
        renderLabelTemplatePreview(savedTpl, { source: "saved", activeId: savedTpl.id });
        showToast(t("labels.templateAddedToast"));
      }
    } catch (err) {
      showToast(err.message, true);
    }
  });
}

function getLiveSummaryText() {
  return t("import.live_summary", {
    parts: state.parts.length,
    sets: state.sets.length,
    missing: state.missing.length,
    loans: state.summary?.kpis?.active_loans ?? 0,
  });
}

const EXT_IMPORT_MAX_BYTES = 5 * 1024 * 1024;
const extImportState = {
  fileData: "",
  filename: "",
  source: "auto",
  strategy: "skip",
  preview: null,
};

function extImportSourceLabel(code) {
  if (code === "bricklink_xml") return t("importer.sourceBricklink");
  if (code === "rebrickable_csv") return t("importer.sourceRebrickable");
  if (code === "brickset_csv") return t("importer.sourceBrickset");
  if (code === "brickfact_csv") return t("importer.sourceBrickfact");
  return code || t("common.unspecified");
}

function renderExtImportPreviewHtml(preview) {
  if (!preview) return "";
  const totalRows = Number(preview.total_rows || 0);
  const warnings = Array.isArray(preview.warnings) ? preview.warnings : [];
  const sampleSets = Array.isArray(preview.sample_sets) ? preview.sample_sets : [];
  const sampleParts = Array.isArray(preview.sample_parts) ? preview.sample_parts : [];

  const statsHtml = `
    <div class="ext-import-stats">
      <div class="ext-import-stat">
        <span class="ext-import-stat-label">${esc(t("importer.setsToAdd"))}</span>
        <span class="ext-import-stat-val">${esc(String(preview.sets_to_add ?? 0))}</span>
      </div>
      <div class="ext-import-stat">
        <span class="ext-import-stat-label">${esc(t("importer.setsExisting"))}</span>
        <span class="ext-import-stat-val">${esc(String(preview.sets_existing ?? 0))}</span>
      </div>
      <div class="ext-import-stat">
        <span class="ext-import-stat-label">${esc(t("importer.partsToAdd"))}</span>
        <span class="ext-import-stat-val">${esc(String(preview.parts_to_add ?? 0))}</span>
      </div>
      <div class="ext-import-stat">
        <span class="ext-import-stat-label">${esc(t("importer.partsExisting"))}</span>
        <span class="ext-import-stat-val">${esc(String(preview.parts_existing ?? 0))}</span>
      </div>
    </div>`;

  const warningsHtml = warnings.length
    ? `<div class="ext-import-warnings">
         <strong>${esc(t("importer.warningsTitle"))}</strong>
         <ul>${warnings.map((w) => `<li>${esc(String(w))}</li>`).join("")}</ul>
       </div>`
    : "";

  let sampleHtml = "";
  if (sampleSets.length || sampleParts.length) {
    const rowsHtml = [
      ...sampleSets.map(
        (s) => `
        <tr>
          <td><span class="pill pill-info">${esc(t("common.set"))}</span></td>
          <td>${esc(String(s.set_code || ""))}</td>
          <td>${esc(String(s.set_name || ""))}</td>
          <td>${esc(s.year ? String(s.year) : "-")}</td>
          <td class="num">${esc(String(s.qty ?? 1))}</td>
          <td><span class="pill ${s.exists ? "pill-neutral" : "pill-success"}">${esc(s.exists ? t("importer.setsExisting") : t("importer.setsToAdd"))}</span></td>
        </tr>`
      ),
      ...sampleParts.map(
        (p) => `
        <tr>
          <td><span class="pill pill-neutral">${esc(t("common.part"))}</span></td>
          <td>${esc(String(p.part_code || ""))}</td>
          <td>${esc(String(p.part_name || ""))}</td>
          <td>${esc(String(p.color || "-"))}</td>
          <td class="num">${esc(String(p.quantity ?? 0))}</td>
          <td><span class="pill ${p.exists ? "pill-neutral" : "pill-success"}">${esc(p.exists ? t("importer.partsExisting") : t("importer.partsToAdd"))}</span></td>
        </tr>`
      ),
    ].join("");

    sampleHtml = `
      <div class="ext-import-sample-section">
        <div class="ext-import-sample-title">${esc(t("importer.sampleTitle"))}</div>
        <div class="ext-import-sample-wrap">
          <table class="ext-import-sample-table">
            <thead>
              <tr>
                <th>${esc(t("common.record"))}</th>
                <th>${esc(t("parts.field_part_code"))}</th>
                <th>${esc(t("parts.field_part_name"))}</th>
                <th>${esc(t("parts.field_color"))}</th>
                <th class="num">${esc(t("common.qty"))}</th>
                <th>${esc(t("common.status"))}</th>
              </tr>
            </thead>
            <tbody>${rowsHtml}</tbody>
          </table>
        </div>
      </div>`;
  }

  const emptyHtml = totalRows <= 0 ? `<div class="muted">${esc(t("importer.noItemsFound"))}</div>` : "";

  return `
    <div class="ext-import-detected">
      <span class="muted">${esc(t("importer.detectedLabel"))}:</span>
      <span class="pill pill-info">${esc(extImportSourceLabel(preview.detected_source))}</span>
    </div>
    ${statsHtml}
    ${warningsHtml}
    ${emptyHtml}
    ${sampleHtml}`;
}

function resetExtImportPreviewUI() {
  extImportState.preview = null;
  const previewBox = document.getElementById("ext-import-preview-box");
  if (previewBox) {
    previewBox.innerHTML = "";
    previewBox.classList.add("hidden");
  }
  const commitBtn = document.getElementById("ext-import-commit-btn");
  if (commitBtn) commitBtn.disabled = true;
}

export function pickExternalImportFile() {
  const inp = document.getElementById("ext-import-file");
  if (inp) inp.click();
}

export async function previewExternalImport() {
  if (!extImportState.fileData) {
    showToast(t("importer.noFileSelected"), true);
    return;
  }
  const previewBtn = document.getElementById("ext-import-preview-btn");
  const commitBtn = document.getElementById("ext-import-commit-btn");
  const previewBox = document.getElementById("ext-import-preview-box");
  if (previewBtn) previewBtn.disabled = true;
  if (commitBtn) commitBtn.disabled = true;

  try {
    const res = await api("/api/import/external", {
      method: "POST",
      body: JSON.stringify({
        data: extImportState.fileData,
        filename: extImportState.filename,
        source: extImportState.source,
        mode: "preview",
        strategy: extImportState.strategy,
      }),
    });
    extImportState.preview = res;
    if (previewBox) {
      previewBox.innerHTML = renderExtImportPreviewHtml(res);
      previewBox.classList.remove("hidden");
    }
    const total = Number(res?.total_rows || 0);
    if (commitBtn) commitBtn.disabled = total <= 0;
    showToast(t("importer.previewDoneToast", { total }));
  } catch (err) {
    showToast(err.message, true);
  } finally {
    if (previewBtn) previewBtn.disabled = false;
  }
}

export async function commitExternalImport() {
  if (!extImportState.fileData || !extImportState.preview) {
    return;
  }
  const previewBtn = document.getElementById("ext-import-preview-btn");
  const commitBtn = document.getElementById("ext-import-commit-btn");
  if (previewBtn) previewBtn.disabled = true;
  if (commitBtn) commitBtn.disabled = true;

  try {
    const res = await api("/api/import/external", {
      method: "POST",
      body: JSON.stringify({
        data: extImportState.fileData,
        filename: extImportState.filename,
        source: extImportState.source,
        mode: "commit",
        strategy: extImportState.strategy,
      }),
    });
    showToast(
      t("importer.commitSuccessToast", {
        setsAdded: res?.sets_added ?? 0,
        partsAdded: res?.parts_added ?? 0,
        setsUpdated: res?.sets_updated ?? 0,
        partsUpdated: res?.parts_updated ?? 0,
      })
    );
    resetExtImportPreviewUI();
    await loadAll();
  } catch (err) {
    showToast(err.message, true);
    if (commitBtn && Number(extImportState.preview?.total_rows || 0) > 0) {
      commitBtn.disabled = false;
    }
  } finally {
    if (previewBtn) previewBtn.disabled = false;
  }
}

function renderDataSectionHtml() {
  const liveSummaryText = getLiveSummaryText();
  const confirmKeyword = t("import.confirmKeyword");
  const templateUrl = `/api/templates/import.xlsx?lang=${encodeURIComponent(currentLang())}`;
  const extPreview = extImportState.preview;
  const extHasPreview = Boolean(extPreview);
  const extCommitDisabled = !(extHasPreview && Number(extPreview?.total_rows || 0) > 0);
  const extFilenameText = extImportState.filename || t("importer.noFileSelected");

  return `
    <div class="settings-section-head">
      <h2>${esc(t("settings.navData"))}</h2>
      <p class="muted">${esc(t("settings.dataSubtitle"))}</p>
    </div>

    <div class="settings-card">
      <div class="settings-card-header">
        <h3 class="settings-card-title">${esc(t("import.step1_title"))}</h3>
      </div>
      <p class="muted settings-note-box">${esc(t("import.template_help"))}</p>
      <div>
        <a class="btn btn-secondary" href="${esc(templateUrl)}" download="${esc(t("template.filename", { brandSlug: getBrandFileSlug() }))}">${esc(t("actions.download_template"))}</a>
      </div>
    </div>

    <div class="settings-card">
      <div class="settings-card-header">
        <h3 class="settings-card-title">${esc(t("import.modal_title"))}</h3>
      </div>
      <div class="info-box settings-note-box">${esc(liveSummaryText)}</div>

      <form id="import-xlsx-form" class="import-form">
        <div class="form-field">
          <label>${esc(t("import.step2_title"))}</label>
          <label class="radio-option">
            <input type="radio" name="import_mode" value="merge" checked />
            <span>${esc(t("import.mode_merge"))}</span>
          </label>
          <label class="radio-option">
            <input type="radio" name="import_mode" value="replace" />
            <span>${esc(t("import.mode_replace"))}</span>
          </label>
        </div>

        <div id="import-replace-warning" class="danger-alert danger-confirm-box hidden">
          <div class="danger-confirm-summary">
            <strong>${esc(t("import.high_risk_label"))}</strong> ${esc(liveSummaryText)}
          </div>
          <label class="checkbox-option danger-checkbox">
            <input type="checkbox" id="import-replace-ack" />
            <span>${esc(t("import.ack_label"))}</span>
          </label>
          <div class="form-field danger-confirm-field">
            <label for="import-replace-confirm-text">${esc(t("import.type_to_confirm", { keyword: confirmKeyword }))}</label>
            <input type="text" id="import-replace-confirm-text" class="danger-confirm-input" autocomplete="off" placeholder="${esc(confirmKeyword)}" />
          </div>
        </div>

        <div class="form-field">
          <label for="import-xlsx-file">${esc(t("import.step3_title"))}</label>
          ${renderCustomFilePickerHtml("import-xlsx-file", ".xlsx")}
        </div>

        <div class="form-actions">
          <button type="submit" id="import-submit-btn" class="btn btn-primary">${esc(t("actions.upload_and_import"))}</button>
        </div>
      </form>
    </div>

    <div class="settings-card">
      <div class="settings-card-header">
        <h3 class="settings-card-title">${esc(t("importer.title"))}</h3>
      </div>
      <p class="muted settings-note-box">${esc(t("importer.subtitle"))}</p>

      <div class="ext-import-controls">
        <div class="form-field">
          <label for="ext-import-source">${esc(t("importer.sourceLabel"))}</label>
          <select id="ext-import-source">
            <option value="auto"${extImportState.source === "auto" ? " selected" : ""}>${esc(t("importer.sourceAuto"))}</option>
            <option value="bricklink_xml"${extImportState.source === "bricklink_xml" ? " selected" : ""}>${esc(t("importer.sourceBricklink"))}</option>
            <option value="rebrickable_csv"${extImportState.source === "rebrickable_csv" ? " selected" : ""}>${esc(t("importer.sourceRebrickable"))}</option>
            <option value="brickset_csv"${extImportState.source === "brickset_csv" ? " selected" : ""}>${esc(t("importer.sourceBrickset"))}</option>
            <option value="brickfact_csv"${extImportState.source === "brickfact_csv" ? " selected" : ""}>${esc(t("importer.sourceBrickfact"))}</option>
          </select>
        </div>

        <div class="form-field">
          <label for="ext-import-strategy">${esc(t("importer.strategyLabel"))}</label>
          <select id="ext-import-strategy">
            <option value="skip"${extImportState.strategy === "skip" ? " selected" : ""}>${esc(t("importer.strategySkip"))}</option>
            <option value="merge"${extImportState.strategy === "merge" ? " selected" : ""}>${esc(t("importer.strategyMerge"))}</option>
          </select>
        </div>

        <div class="ext-import-file-row">
          <input id="ext-import-file" type="file" accept=".xml,.bsx,.csv" class="hidden" />
          <button type="button" class="btn btn-secondary" data-action="ext-import-pick">${esc(t("importer.pickFileBtn"))}</button>
          <span id="ext-import-filename" class="muted">${esc(extFilenameText)}</span>
        </div>

        <div class="form-actions">
          <button type="button" id="ext-import-preview-btn" class="btn btn-secondary" data-action="ext-import-preview">${esc(t("importer.previewBtn"))}</button>
          <button type="button" id="ext-import-commit-btn" class="btn btn-primary" data-action="ext-import-commit"${extCommitDisabled ? " disabled" : ""}>${esc(t("importer.commitBtn"))}</button>
        </div>
      </div>

      <div id="ext-import-preview-box" class="ext-import-summary${extHasPreview ? "" : " hidden"}">${extHasPreview ? renderExtImportPreviewHtml(extPreview) : ""}</div>
    </div>`;
}

function bindDataSectionEvents() {
  const form = document.getElementById("import-xlsx-form");
  if (!form) return;

  const warnBox = document.getElementById("import-replace-warning");
  const ackCheckbox = document.getElementById("import-replace-ack");
  const confirmInput = document.getElementById("import-replace-confirm-text");
  const submitBtn = document.getElementById("import-submit-btn");
  const xlsxFileInput = document.getElementById("import-xlsx-file");
  const xlsxFilenameEl = document.getElementById("import-xlsx-file-filename");
  const confirmKeyword = t("import.confirmKeyword");
  const liveSummaryText = getLiveSummaryText();

  if (xlsxFileInput && xlsxFilenameEl) {
    xlsxFileInput.addEventListener("change", () => {
      const f = xlsxFileInput.files?.[0];
      xlsxFilenameEl.textContent = f ? f.name : t("common.noFileSelected");
    });
  }

  const isConfirmWordValid = (val) => {
    const trimmed = String(val ?? "").trim();
    if (!trimmed) return false;
    return (
      trLower(trimmed) === trLower(confirmKeyword) ||
      trimmed.toUpperCase() === confirmKeyword.toUpperCase() ||
      trLower(trimmed) === "s\u0131f\u0131rla" ||
      trimmed.toUpperCase() === "SIFIRLA" ||
      trimmed.toUpperCase() === "RESET"
    );
  };

  const syncImportGuard = () => {
    const isReplace = form.querySelector('input[name="import_mode"]:checked')?.value === "replace";
    warnBox?.classList.toggle("hidden", !isReplace);
    if (!isReplace) {
      if (ackCheckbox) ackCheckbox.checked = false;
      if (confirmInput) confirmInput.value = "";
      submitBtn.classList.remove("btn-danger-solid");
      submitBtn.classList.add("btn-primary");
      submitBtn.textContent = t("actions.upload_and_import");
      submitBtn.disabled = false;
    } else {
      submitBtn.classList.remove("btn-primary");
      submitBtn.classList.add("btn-danger-solid");
      submitBtn.textContent = t("actions.delete_all_and_upload");
      submitBtn.disabled = !(ackCheckbox?.checked && isConfirmWordValid(confirmInput?.value));
    }
  };

  form.querySelectorAll('input[name="import_mode"]').forEach((r) => r.addEventListener("change", syncImportGuard));
  ackCheckbox?.addEventListener("change", syncImportGuard);
  confirmInput?.addEventListener("input", syncImportGuard);
  syncImportGuard();

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const file = xlsxFileInput?.files?.[0];
    if (!file) {
      showToast(t("import.no_file_selected"), true);
      return;
    }
    const isReplace = form.querySelector('input[name="import_mode"]:checked')?.value === "replace";
    if (isReplace) {
      if (!(ackCheckbox?.checked && isConfirmWordValid(confirmInput?.value))) {
        syncImportGuard();
        return;
      }
      if (!confirm(t("import.confirm_replace_final", { summary: liveSummaryText }))) return;
    }

    submitBtn.disabled = true;
    const reader = new FileReader();
    reader.onload = async () => {
      try {
        const res = await api("/api/import/xlsx", {
          method: "POST",
          body: JSON.stringify({ data: reader.result, replace: isReplace }),
        });
        showToast(
          t("toast.import_success", {
            sets: res.imported.sets,
            parts: res.imported.parts,
            missing: res.imported.missing_parts,
          })
        );
        await loadAll();
      } catch (err) {
        showToast(err.message, true);
        syncImportGuard();
      }
    };
    reader.onerror = () => {
      showToast(t("toast.file_read_error"), true);
      syncImportGuard();
    };
    reader.readAsDataURL(file);
  });

  const extSourceSel = document.getElementById("ext-import-source");
  const extStrategySel = document.getElementById("ext-import-strategy");
  const extFileInput = document.getElementById("ext-import-file");
  const extFilenameEl = document.getElementById("ext-import-filename");

  if (extSourceSel) {
    extSourceSel.addEventListener("change", () => {
      extImportState.source = extSourceSel.value || "auto";
      resetExtImportPreviewUI();
    });
  }
  if (extStrategySel) {
    extStrategySel.addEventListener("change", () => {
      extImportState.strategy = extStrategySel.value || "skip";
    });
  }
  if (extFileInput) {
    extFileInput.addEventListener("change", () => {
      const f = extFileInput.files?.[0];
      if (!f) {
        extImportState.fileData = "";
        extImportState.filename = "";
        if (extFilenameEl) extFilenameEl.textContent = t("importer.noFileSelected");
        resetExtImportPreviewUI();
        return;
      }
      if (f.size > EXT_IMPORT_MAX_BYTES) {
        showToast(t("errors.import_file_too_large"), true);
        extFileInput.value = "";
        extImportState.fileData = "";
        extImportState.filename = "";
        if (extFilenameEl) extFilenameEl.textContent = t("importer.noFileSelected");
        resetExtImportPreviewUI();
        return;
      }
      const extReader = new FileReader();
      extReader.onload = () => {
        extImportState.fileData = String(extReader.result || "");
        extImportState.filename = f.name;
        if (extFilenameEl) extFilenameEl.textContent = f.name;
        resetExtImportPreviewUI();
      };
      extReader.onerror = () => {
        showToast(t("toast.file_read_error"), true);
      };
      extReader.readAsDataURL(f);
    });
  }
}

const adminViewState = {
  loaded: false,
  loading: false,
  error: "",
  overview: null,
  users: [],
  warehouses: [],
  showCreateUser: false,
  editingUserId: null,
};

function formatAdminDbSize(bytes) {
  const n = Number(bytes) || 0;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(2)} MB`;
}

function parseContentDispositionFilename(headerValue) {
  if (!headerValue) return "";
  const utf8Match = /filename\*\s*=\s*UTF-8''([^;]+)/i.exec(headerValue);
  if (utf8Match && utf8Match[1]) {
    try {
      return decodeURIComponent(utf8Match[1].trim().replace(/^["']|["']$/g, ""));
    } catch (_err) {
      return utf8Match[1].trim().replace(/^["']|["']$/g, "");
    }
  }
  const plainMatch = /filename\s*=\s*("?)([^";]+)\1/i.exec(headerValue);
  return plainMatch && plainMatch[2] ? plainMatch[2].trim() : "";
}

function arrayBufferToBase64(buffer) {
  const bytes = new Uint8Array(buffer);
  const chunkSize = 0x8000;
  let binary = "";
  for (let i = 0; i < bytes.length; i += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunkSize));
  }
  return btoa(binary);
}

function renderAdminSectionIntoContainer() {
  if (state.activeTab !== "ayarlar" || state.activeSettingsSection !== "admin") return;
  const container = document.getElementById("admin-console-container");
  if (!container) return;
  container.innerHTML = renderAdminContentHtml();
  bindAdminSectionEvents();
}

async function loadAdminData(force = false) {
  if (adminViewState.loading) return;
  if (adminViewState.loaded && !force) return;
  adminViewState.loading = true;
  adminViewState.error = "";
  renderAdminSectionIntoContainer();
  try {
    const [overview, usersRes, warehousesRes] = await Promise.all([
      api("/api/admin/overview"),
      api("/api/admin/users"),
      api("/api/admin/warehouses"),
    ]);
    adminViewState.overview = overview || null;
    adminViewState.users = Array.isArray(usersRes) ? usersRes : (usersRes?.users || []);
    adminViewState.warehouses = Array.isArray(warehousesRes) ? warehousesRes : (warehousesRes?.warehouses || []);
    adminViewState.loaded = true;
    adminViewState.error = "";
  } catch (err) {
    adminViewState.loaded = true;
    adminViewState.error = err.message || t("toast.request_failed", { status: err.status || "" });
  } finally {
    adminViewState.loading = false;
    renderAdminSectionIntoContainer();
  }
}

function renderAdminSectionHtml() {
  return `<div id="admin-console-container">${renderAdminContentHtml()}</div>`;
}

function renderAdminContentHtml() {
  const ov = adminViewState.overview || {};
  const users = Array.isArray(adminViewState.users) ? adminViewState.users : [];
  const warehouses = Array.isArray(adminViewState.warehouses) ? adminViewState.warehouses : [];
  const currentUserId = state.auth?.user?.id ?? null;
  const activeAdminsCount = users.filter((u) => u.is_active && u.is_platform_admin).length;
  const activeUsers = users.filter((u) => u.is_active);
  const authMode = ov.auth_mode || state.auth?.auth_mode || "local";
  const allowPublicReg = ov.allow_public_registration !== undefined
    ? Boolean(ov.allow_public_registration)
    : Boolean(state.settings?.allow_public_registration ?? state.auth?.allow_public_registration);

  const partsCount = Number(ov.parts_count) || 0;
  const setsCount = Number(ov.sets_count) || 0;
  const missingCount = Number(ov.missing_count) || 0;
  const photosCount = Number(ov.photos_count) || 0;
  const manualsCount = Number(ov.manuals_count) || 0;
  const usersTotal = Number(ov.users_total) || users.length;
  const usersActive = Number(ov.users_active ?? activeUsers.length) || 0;
  const adminsTotal = Number(ov.admins_count ?? activeAdminsCount) || 0;
  const warehousesCount = Number(ov.warehouses_count ?? warehouses.length) || 0;

  if (adminViewState.loading && !adminViewState.overview) {
    return `
      <div class="settings-section-head">
        <h2>${esc(t("admin.title"))}</h2>
        <p class="muted">${esc(t("admin.subtitle"))}</p>
      </div>
      <div class="settings-card">
        <p class="muted">${esc(t("admin.loading"))}</p>
      </div>`;
  }

  const errorBanner = adminViewState.error
    ? `<div class="admin-warning-box">${esc(adminViewState.error)}</div>`
    : "";

  const createUserFormHtml = adminViewState.showCreateUser
    ? `
      <form id="admin-create-user-form" class="admin-inline-form">
        <div class="admin-inline-form-grid">
          <div class="form-field">
            <label for="admin-new-username">${esc(t("admin.colUsername"))}</label>
            <input type="text" id="admin-new-username" required autocomplete="off" placeholder="${esc(t("admin.usernamePlaceholder"))}" />
          </div>
          <div class="form-field">
            <label for="admin-new-display-name">${esc(t("admin.colDisplayName"))}</label>
            <input type="text" id="admin-new-display-name" autocomplete="off" placeholder="${esc(t("admin.displayNamePlaceholder"))}" />
          </div>
          <div class="form-field">
            <label for="admin-new-email">${esc(t("admin.colEmail"))}</label>
            <input type="email" id="admin-new-email" autocomplete="off" placeholder="${esc(t("admin.emailPlaceholder"))}" />
          </div>
          <div class="form-field">
            <label for="admin-new-password">${esc(t("admin.passwordPlaceholder"))}</label>
            <input type="password" id="admin-new-password" required autocomplete="new-password" placeholder="${esc(t("admin.passwordPlaceholder"))}" />
          </div>
          <div class="form-field">
            <label for="admin-new-warehouse-name">${esc(t("admin.colWarehouseName"))}</label>
            <input type="text" id="admin-new-warehouse-name" autocomplete="off" placeholder="${esc(t("admin.warehouseNamePlaceholder"))}" />
          </div>
        </div>
        <div class="admin-inline-form-checks">
          <label class="checkbox-option">
            <input type="checkbox" id="admin-new-is-admin" />
            <span>${esc(t("admin.createUserAdminLabel"))}</span>
          </label>
          <label class="checkbox-option">
            <input type="checkbox" id="admin-new-create-warehouse" checked />
            <span>${esc(t("admin.createUserWarehouseLabel"))}</span>
          </label>
        </div>
        <div class="admin-inline-form-actions">
          <button type="button" class="btn btn-secondary btn-sm" id="admin-cancel-create-user">${esc(t("actions.cancel"))}</button>
          <button type="submit" class="btn btn-primary btn-sm">${esc(t("admin.createUserSubmit"))}</button>
        </div>
      </form>`
    : "";

  const userRowsHtml = users.length
    ? users
        .map((u) => {
          const isSelf = currentUserId !== null && Number(u.id) === Number(currentUserId);
          const isLastActiveAdmin = Boolean(u.is_active && u.is_platform_admin && activeAdminsCount <= 1);
          const guardDisabled = isSelf || isLastActiveAdmin;
          const isEditing = Number(adminViewState.editingUserId) === Number(u.id);

          const mainRow = `
            <tr>
              <td>
                <strong>${esc(u.username)}</strong>
                ${isSelf ? ` <span class="admin-badge admin-badge-self">${esc(t("admin.selfBadge"))}</span>` : ""}
              </td>
              <td>${esc(u.display_name || "-")}</td>
              <td>${esc(u.email || "-")}</td>
              <td>
                <span class="admin-badge ${u.is_platform_admin ? "admin-badge-admin" : "admin-badge-user"}">
                  ${esc(u.is_platform_admin ? t("admin.roleAdmin") : t("admin.roleUser"))}
                </span>
              </td>
              <td>
                <span class="admin-badge ${u.is_active ? "admin-badge-active" : "admin-badge-inactive"}">
                  ${esc(u.is_active ? t("admin.statusActive") : t("admin.statusInactive"))}
                </span>
              </td>
              <td>${esc(String(u.warehouses_count ?? 0))}</td>
              <td>${esc(String(u.active_sessions_count ?? u.sessions_count ?? 0))}</td>
              <td>
                <div class="admin-actions-cell">
                  <button type="button" class="btn btn-secondary btn-sm" data-action="admin-edit-user" data-user-id="${esc(u.id)}">${esc(t("admin.editBtn"))}</button>
                  <button type="button" class="btn btn-secondary btn-sm" data-action="admin-toggle-user-active" data-user-id="${esc(u.id)}" data-next-active="${u.is_active ? "0" : "1"}" ${guardDisabled ? "disabled" : ""}>${esc(u.is_active ? t("admin.deactivateBtn") : t("admin.activateBtn"))}</button>
                  <button type="button" class="btn btn-secondary btn-sm" data-action="admin-toggle-user-admin" data-user-id="${esc(u.id)}" data-next-admin="${u.is_platform_admin ? "0" : "1"}" ${guardDisabled ? "disabled" : ""}>${esc(u.is_platform_admin ? t("admin.revokeAdminBtn") : t("admin.grantAdminBtn"))}</button>
                  <button type="button" class="btn btn-danger btn-sm" data-action="admin-delete-user" data-user-id="${esc(u.id)}" data-username="${esc(u.username)}" ${guardDisabled ? "disabled" : ""}>${esc(t("actions.delete"))}</button>
                </div>
              </td>
            </tr>`;

          if (!isEditing) return mainRow;
          return `${mainRow}
            <tr>
              <td colspan="8">
                <form class="admin-inline-form" data-admin-edit-user-form="${esc(u.id)}">
                  <strong>${esc(t("admin.editUserTitle", { username: u.username }))}</strong>
                  <div class="admin-inline-form-grid">
                    <div class="form-field">
                      <label>${esc(t("admin.colDisplayName"))}</label>
                      <input type="text" name="display_name" value="${esc(u.display_name || "")}" placeholder="${esc(t("admin.displayNamePlaceholder"))}" />
                    </div>
                    <div class="form-field">
                      <label>${esc(t("admin.colEmail"))}</label>
                      <input type="email" name="email" value="${esc(u.email || "")}" placeholder="${esc(t("admin.emailPlaceholder"))}" />
                    </div>
                    <div class="form-field">
                      <label>${esc(t("admin.newPasswordLabel"))}</label>
                      <input type="password" name="new_password" autocomplete="new-password" placeholder="${esc(t("admin.newPasswordPlaceholder"))}" />
                    </div>
                  </div>
                  <div class="admin-inline-form-actions">
                    <button type="button" class="btn btn-secondary btn-sm" data-action="admin-cancel-edit-user">${esc(t("actions.cancel"))}</button>
                    <button type="submit" class="btn btn-primary btn-sm">${esc(t("actions.save"))}</button>
                  </div>
                </form>
              </td>
            </tr>`;
        })
        .join("")
    : `<tr><td colspan="8" class="muted">${esc(t("admin.noUsers"))}</td></tr>`;

  const warehouseRowsHtml = warehouses.length
    ? warehouses
        .map((w) => {
          const ownerLabel = w.owner_display_name || w.owner_username || t("admin.ownerUnassigned");
          const ownerOptions = activeUsers
            .map(
              (u) =>
                `<option value="${esc(u.id)}" ${Number(u.id) === Number(w.owner_user_id) ? "selected" : ""}>${esc(u.display_name || u.username)} (${esc(u.username)})</option>`
            )
            .join("");
          return `
            <tr>
              <td><strong>${esc(w.name)}</strong></td>
              <td>${esc(ownerLabel)}</td>
              <td>${esc(String(w.members_count ?? 0))}</td>
              <td>${esc(t("admin.recordsSummary", { parts: w.parts_count ?? 0, sets: w.sets_count ?? 0, missing: w.missing_count ?? 0 }))}</td>
              <td>
                <div class="admin-actions-cell">
                  <div class="admin-transfer-group">
                    <select aria-label="${esc(t("admin.transferOwnerLabel"))}" data-admin-owner-select="${esc(w.id)}">
                      ${ownerOptions}
                    </select>
                    <button type="button" class="btn btn-secondary btn-sm" data-action="admin-transfer-owner" data-warehouse-id="${esc(w.id)}" ${activeUsers.length === 0 ? "disabled" : ""}>${esc(t("admin.transferOwnerBtn"))}</button>
                  </div>
                  <button type="button" class="btn btn-danger btn-sm" data-action="admin-delete-warehouse" data-warehouse-id="${esc(w.id)}" data-warehouse-name="${esc(w.name)}" ${warehouses.length <= 1 ? "disabled" : ""}>${esc(t("actions.delete"))}</button>
                </div>
              </td>
            </tr>`;
        })
        .join("")
    : `<tr><td colspan="5" class="muted">${esc(t("admin.noWarehouses"))}</td></tr>`;

  return `
    <div class="settings-section-head">
      <h2>${esc(t("admin.title"))}</h2>
      <p class="muted">${esc(t("admin.subtitle"))}</p>
    </div>

    ${errorBanner}

    <div class="settings-card">
      <div class="settings-card-header">
        <h3 class="settings-card-title">${esc(t("admin.overviewTitle"))}</h3>
        <div class="admin-actions-cell">
          <span class="pill ${authMode === "auth" ? "pill-info" : "pill-neutral"}">${esc(authMode === "auth" ? t("admin.authModeAuth") : t("admin.authModeLocal"))}</span>
          <button type="button" class="btn btn-secondary btn-sm" id="admin-refresh-btn">${esc(t("admin.refreshBtn"))}</button>
        </div>
      </div>
      <div class="admin-kpi-grid">
        <div class="admin-kpi-card">
          <span class="admin-kpi-label">${esc(t("admin.kpiUsers"))}</span>
          <span class="admin-kpi-value">${esc(String(usersTotal))}</span>
          <span class="admin-kpi-hint">${esc(t("admin.kpiUsersHint", { active: usersActive, admins: adminsTotal }))}</span>
        </div>
        <div class="admin-kpi-card">
          <span class="admin-kpi-label">${esc(t("admin.kpiWarehouses"))}</span>
          <span class="admin-kpi-value">${esc(String(warehousesCount))}</span>
        </div>
        <div class="admin-kpi-card">
          <span class="admin-kpi-label">${esc(t("admin.kpiRecords"))}</span>
          <span class="admin-kpi-value">${esc(String(partsCount + setsCount + missingCount))}</span>
          <span class="admin-kpi-hint">${esc(t("admin.kpiRecordsHint", { parts: partsCount, sets: setsCount, missing: missingCount }))}</span>
        </div>
        <div class="admin-kpi-card">
          <span class="admin-kpi-label">${esc(t("admin.kpiMedia"))}</span>
          <span class="admin-kpi-value">${esc(String(photosCount + manualsCount))}</span>
          <span class="admin-kpi-hint">${esc(t("admin.kpiMediaHint", { photos: photosCount, manuals: manualsCount }))}</span>
        </div>
        <div class="admin-kpi-card">
          <span class="admin-kpi-label">${esc(t("admin.kpiDbSize"))}</span>
          <span class="admin-kpi-value">${esc(formatAdminDbSize(ov.db_size_bytes))}</span>
          <span class="admin-kpi-hint">${esc(t("admin.kpiAuthMode"))}: ${esc(authMode === "auth" ? t("admin.authModeAuth") : t("admin.authModeLocal"))}</span>
        </div>
      </div>
    </div>

    <div class="settings-card">
      <div class="settings-card-header">
        <div>
          <h3 class="settings-card-title">${esc(t("admin.accessTitle"))}</h3>
          <p class="muted">${esc(t("admin.accessDesc"))}</p>
        </div>
        <button type="button" class="btn btn-secondary btn-sm" id="admin-open-branding-btn">${esc(t("admin.openBrandingBtn"))}</button>
      </div>
      <label class="checkbox-option">
        <input type="checkbox" id="admin-allow-public-reg" ${allowPublicReg ? "checked" : ""} />
        <span>
          <strong>${esc(t("admin.allowPublicRegLabel"))}</strong><br />
          <span class="muted">${esc(t("admin.allowPublicRegHint"))}</span>
        </span>
      </label>
    </div>

    <div class="settings-card">
      <div class="settings-card-header">
        <div>
          <h3 class="settings-card-title">${esc(t("admin.usersTitle"))}</h3>
          <p class="muted">${esc(t("admin.usersDesc"))}</p>
        </div>
        <button type="button" class="btn btn-primary btn-sm" id="admin-toggle-create-user-btn">${esc(t("admin.newUserBtn"))}</button>
      </div>
      ${createUserFormHtml}
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>${esc(t("admin.colUsername"))}</th>
              <th>${esc(t("admin.colDisplayName"))}</th>
              <th>${esc(t("admin.colEmail"))}</th>
              <th>${esc(t("admin.colRole"))}</th>
              <th>${esc(t("admin.colStatus"))}</th>
              <th>${esc(t("admin.colWarehouses"))}</th>
              <th>${esc(t("admin.colSessions"))}</th>
              <th>${esc(t("admin.colActions"))}</th>
            </tr>
          </thead>
          <tbody>
            ${userRowsHtml}
          </tbody>
        </table>
      </div>
    </div>

    <div class="settings-card">
      <div class="settings-card-header">
        <div>
          <h3 class="settings-card-title">${esc(t("admin.warehousesTitle"))}</h3>
          <p class="muted">${esc(t("admin.warehousesDesc"))}</p>
        </div>
      </div>
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>${esc(t("admin.colWarehouseName"))}</th>
              <th>${esc(t("admin.colOwner"))}</th>
              <th>${esc(t("admin.colMembers"))}</th>
              <th>${esc(t("admin.colRecords"))}</th>
              <th>${esc(t("admin.colActions"))}</th>
            </tr>
          </thead>
          <tbody>
            ${warehouseRowsHtml}
          </tbody>
        </table>
      </div>
    </div>

    <div class="settings-card">
      <div class="settings-card-header">
        <h3 class="settings-card-title">${esc(t("admin.backupTitle"))}</h3>
      </div>
      <div class="mobile-only-notice info-box">${esc(t("admin.backupDesktopOnlyNotice"))}</div>
      <div class="desktop-only-control">
        <div class="admin-backup-grid">
          <div class="admin-backup-box">
            <h4>${esc(t("admin.backupTitle"))}</h4>
            <p class="muted">${esc(t("admin.backupDesc"))}</p>
            <div>
              <button type="button" class="btn btn-primary btn-sm" id="admin-download-backup-btn">${esc(t("admin.downloadBackupBtn"))}</button>
            </div>
          </div>
          <div class="admin-backup-box">
            <h4>${esc(t("admin.restoreTitle"))}</h4>
            <p class="muted">${esc(t("admin.restoreDesc"))}</p>
            <div class="admin-warning-box">${esc(t("admin.restoreWarning"))}</div>
            <div class="form-field">
              <label for="admin-restore-file">${esc(t("admin.restoreFileLabel"))}</label>
              ${renderCustomFilePickerHtml("admin-restore-file", ".db,.sqlite,.sqlite3")}
            </div>
            <div>
              <button type="button" class="btn btn-danger btn-sm" id="admin-restore-btn">${esc(t("admin.restoreBtn"))}</button>
            </div>
          </div>
        </div>
      </div>
    </div>`;
}

function bindAdminSectionEvents() {
  const container = document.getElementById("admin-console-container");
  if (!container) return;

  container.querySelector("#admin-refresh-btn")?.addEventListener("click", () => {
    loadAdminData(true);
  });

  container.querySelector("#admin-open-branding-btn")?.addEventListener("click", () => {
    openSettingsPage("branding");
  });

  container.querySelector("#admin-allow-public-reg")?.addEventListener("change", async (e) => {
    const checkbox = e.currentTarget;
    const nextVal = Boolean(checkbox.checked);
    checkbox.disabled = true;
    try {
      await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({ allow_public_registration: nextVal }),
      });
      if (adminViewState.overview) adminViewState.overview.allow_public_registration = nextVal;
      if (state.auth) state.auth.allow_public_registration = nextVal;
      if (state.settings) state.settings.allow_public_registration = nextVal;
      showToast(t("admin.accessUpdated"));
    } catch (err) {
      checkbox.checked = !nextVal;
      showToast(err.message, true);
    } finally {
      checkbox.disabled = false;
    }
  });

  container.querySelector("#admin-toggle-create-user-btn")?.addEventListener("click", () => {
    adminViewState.showCreateUser = !adminViewState.showCreateUser;
    renderAdminSectionIntoContainer();
  });

  container.querySelector("#admin-cancel-create-user")?.addEventListener("click", () => {
    adminViewState.showCreateUser = false;
    renderAdminSectionIntoContainer();
  });

  container.querySelector("#admin-create-user-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = e.currentTarget;
    const submitBtn = form.querySelector('button[type="submit"]');
    if (submitBtn) submitBtn.disabled = true;
    const payload = {
      username: form.querySelector("#admin-new-username")?.value?.trim() || "",
      display_name: form.querySelector("#admin-new-display-name")?.value?.trim() || "",
      email: form.querySelector("#admin-new-email")?.value?.trim() || "",
      password: form.querySelector("#admin-new-password")?.value || "",
      warehouse_name: form.querySelector("#admin-new-warehouse-name")?.value?.trim() || "",
      is_platform_admin: Boolean(form.querySelector("#admin-new-is-admin")?.checked),
      create_warehouse_for_user: Boolean(form.querySelector("#admin-new-create-warehouse")?.checked),
    };
    try {
      await api("/api/admin/users", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      adminViewState.showCreateUser = false;
      showToast(t("admin.userCreated"));
      await loadAdminData(true);
    } catch (err) {
      showToast(err.message, true);
      if (submitBtn) submitBtn.disabled = false;
    }
  });

  container.querySelectorAll('[data-action="admin-edit-user"]').forEach((btn) => {
    btn.addEventListener("click", () => {
      const uid = Number(btn.dataset.userId);
      adminViewState.editingUserId = adminViewState.editingUserId === uid ? null : uid;
      renderAdminSectionIntoContainer();
    });
  });

  container.querySelectorAll('[data-action="admin-cancel-edit-user"]').forEach((btn) => {
    btn.addEventListener("click", () => {
      adminViewState.editingUserId = null;
      renderAdminSectionIntoContainer();
    });
  });

  container.querySelectorAll("[data-admin-edit-user-form]").forEach((form) => {
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const uid = Number(form.dataset.adminEditUserForm);
      const submitBtn = form.querySelector('button[type="submit"]');
      if (submitBtn) submitBtn.disabled = true;
      const payload = {
        display_name: form.querySelector('input[name="display_name"]')?.value?.trim() || "",
        email: form.querySelector('input[name="email"]')?.value?.trim() || "",
      };
      const newPassword = form.querySelector('input[name="new_password"]')?.value || "";
      if (newPassword) payload.new_password = newPassword;
      try {
        await api(`/api/admin/users/${uid}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        adminViewState.editingUserId = null;
        showToast(t("admin.userUpdated"));
        await loadAdminData(true);
      } catch (err) {
        showToast(err.message, true);
        if (submitBtn) submitBtn.disabled = false;
      }
    });
  });

  container.querySelectorAll('[data-action="admin-toggle-user-active"]').forEach((btn) => {
    btn.addEventListener("click", async () => {
      const uid = Number(btn.dataset.userId);
      const nextActive = btn.dataset.nextActive === "1";
      btn.disabled = true;
      try {
        await api(`/api/admin/users/${uid}`, {
          method: "PUT",
          body: JSON.stringify({ is_active: nextActive }),
        });
        showToast(t("admin.userUpdated"));
        await loadAdminData(true);
      } catch (err) {
        showToast(err.message, true);
        btn.disabled = false;
      }
    });
  });

  container.querySelectorAll('[data-action="admin-toggle-user-admin"]').forEach((btn) => {
    btn.addEventListener("click", async () => {
      const uid = Number(btn.dataset.userId);
      const nextAdmin = btn.dataset.nextAdmin === "1";
      btn.disabled = true;
      try {
        await api(`/api/admin/users/${uid}`, {
          method: "PUT",
          body: JSON.stringify({ is_platform_admin: nextAdmin }),
        });
        showToast(t("admin.userUpdated"));
        await loadAdminData(true);
      } catch (err) {
        showToast(err.message, true);
        btn.disabled = false;
      }
    });
  });

  container.querySelectorAll('[data-action="admin-delete-user"]').forEach((btn) => {
    btn.addEventListener("click", async () => {
      const uid = Number(btn.dataset.userId);
      const username = btn.dataset.username || "";
      if (!confirm(t("admin.deleteUserConfirm", { username }))) return;
      btn.disabled = true;
      try {
        await api(`/api/admin/users/${uid}`, { method: "DELETE" });
        showToast(t("admin.userDeleted"));
        await loadAdminData(true);
      } catch (err) {
        showToast(err.message, true);
        btn.disabled = false;
      }
    });
  });

  container.querySelectorAll('[data-action="admin-transfer-owner"]').forEach((btn) => {
    btn.addEventListener("click", async () => {
      const wid = Number(btn.dataset.warehouseId);
      const selectEl = container.querySelector(`[data-admin-owner-select="${wid}"]`);
      const nextOwnerId = Number(selectEl?.value);
      if (!nextOwnerId) return;
      btn.disabled = true;
      try {
        await api(`/api/admin/warehouses/${wid}`, {
          method: "PUT",
          body: JSON.stringify({ owner_user_id: nextOwnerId }),
        });
        showToast(t("admin.warehouseUpdated"));
        await loadAdminData(true);
        await loadAll();
      } catch (err) {
        showToast(err.message, true);
        btn.disabled = false;
      }
    });
  });

  container.querySelectorAll('[data-action="admin-delete-warehouse"]').forEach((btn) => {
    btn.addEventListener("click", async () => {
      const wid = Number(btn.dataset.warehouseId);
      const name = btn.dataset.warehouseName || "";
      if (!confirm(t("admin.deleteWarehouseConfirm", { name }))) return;
      btn.disabled = true;
      try {
        await api(`/api/admin/warehouses/${wid}`, { method: "DELETE" });
        showToast(t("admin.warehouseDeleted"));
        await loadAdminData(true);
        await loadAll();
      } catch (err) {
        showToast(err.message, true);
        btn.disabled = false;
      }
    });
  });

  container.querySelector("#admin-download-backup-btn")?.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      const res = await fetch("/api/admin/backup", { credentials: "same-origin" });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.error || t("toast.request_failed", { status: res.status }));
      }
      const disp = res.headers.get("Content-Disposition") || "";
      const filename = parseContentDispositionFilename(disp) || `${getBrandFileSlug()}-backup.db`;
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      showToast(t("admin.backupDownloaded"));
    } catch (err) {
      showToast(err.message, true);
    } finally {
      btn.disabled = false;
    }
  });

  const restoreFileInput = container.querySelector("#admin-restore-file");
  const restoreFilenameEl = container.querySelector("#admin-restore-file-filename");
  if (restoreFileInput && restoreFilenameEl) {
    restoreFileInput.addEventListener("change", () => {
      const f = restoreFileInput.files?.[0];
      restoreFilenameEl.textContent = f ? f.name : t("common.noFileSelected");
    });
  }

  container.querySelector("#admin-restore-btn")?.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    const file = restoreFileInput?.files?.[0];
    if (!file) {
      showToast(t("admin.restoreNoFile"), true);
      return;
    }
    if (!confirm(t("admin.restoreConfirm"))) return;
    btn.disabled = true;
    try {
      const buf = await file.arrayBuffer();
      const dataBase64 = arrayBufferToBase64(buf);
      await api("/api/admin/restore", {
        method: "POST",
        body: JSON.stringify({ data_base64: dataBase64 }),
      });
      await clearApiCache();
      adminViewState.loaded = false;
      showToast(t("admin.restoreSuccess"));
      await loadAll();
      renderSettingsView();
    } catch (err) {
      showToast(err.message || t("admin.restoreInvalidFile"), true);
      btn.disabled = false;
    }
  });
}

function renderAboutSectionHtml(branding, workingDisclaimers) {
  const brandName = (branding?.brand_name || "").trim() || t("app.title");
  const lang = currentLang();
  const defLang = state.settings?.default_language || "en";
  const mergedBranding = {
    ...(branding || {}),
    disclaimers: workingDisclaimers || branding?.disclaimers,
  };
  const activeDisclaimer = pickLocalizedBrandText(
    mergedBranding,
    "disclaimers",
    "disclaimer_tr",
    "disclaimer_en",
    lang,
    defLang
  );

  const providers = [
    ["about.providerRebrickableName", "about.providerRebrickableDesc"],
    ["about.providerBricksetName", "about.providerBricksetDesc"],
    ["about.providerBrickognizeName", "about.providerBrickognizeDesc"],
    ["about.providerBrickLinkName", "about.providerBrickLinkDesc"],
    ["about.providerStandardsName", "about.providerStandardsDesc"],
  ];

  const portabilityItems = [
    "about.portabilityXlsx",
    "about.portabilityCsv",
    "about.portabilityXml",
    "about.portabilityDb",
  ];

  return `
    <div class="settings-section-head">
      <h2>${esc(t("about.sectionTitle"))}</h2>
      <p class="muted">${esc(t("about.sectionDesc", { brand: brandName }))}</p>
    </div>

    <div class="about-grid">
      <section class="settings-card about-card">
        <div class="settings-card-header">
          <h3 class="settings-card-title">${esc(t("about.platformCardTitle"))}</h3>
          <span class="about-license-badge">${esc(t("about.licenseBadge"))}</span>
        </div>
        <p class="about-card-text">${esc(t("about.platformSummary", { brand: brandName }))}</p>
        <div class="about-meta-list">
          <div class="about-meta-row">
            <span class="about-meta-label">${esc(t("about.stackLabel"))}</span>
            <span class="about-meta-value">${esc(t("about.stackValue"))}</span>
          </div>
          <div class="about-meta-row">
            <span class="about-meta-label">${esc(t("about.docsLabel"))}</span>
            <div class="about-doc-actions">
              <button type="button" class="btn btn-secondary btn-sm" data-action="view-legal-doc" data-doc="license">${esc(t("about.viewLicenseBtn"))}</button>
              <button type="button" class="btn btn-secondary btn-sm" data-action="view-legal-doc" data-doc="notices">${esc(t("about.viewNoticesBtn"))}</button>
            </div>
          </div>
        </div>
      </section>

      <section class="settings-card about-card">
        <div class="settings-card-header">
          <h3 class="settings-card-title">${esc(t("about.providersCardTitle"))}</h3>
        </div>
        <p class="about-card-text muted">${esc(t("about.providersIntro", { brand: brandName }))}</p>
        <ul class="about-provider-list">
          ${providers
            .map(
              ([nameKey, descKey]) => `
            <li>
              <strong>${esc(t(nameKey))}</strong>
              <span>${esc(t(descKey))}</span>
            </li>`
            )
            .join("")}
        </ul>
      </section>

      <section class="settings-card about-card">
        <div class="settings-card-header">
          <h3 class="settings-card-title">${esc(t("about.trademarksCardTitle"))}</h3>
        </div>
        ${
          activeDisclaimer
            ? `<div class="about-disclaimer-box">
                <div class="about-meta-label">${esc(t("about.operatorDisclaimerLabel"))}</div>
                <p class="about-card-text">${esc(activeDisclaimer)}</p>
              </div>`
            : ""
        }
        <p class="about-card-text muted">${esc(t("about.multiBrandNotice"))}</p>
      </section>

      <section class="settings-card about-card">
        <div class="settings-card-header">
          <h3 class="settings-card-title">${esc(t("about.portabilityCardTitle"))}</h3>
        </div>
        <p class="about-card-text">${esc(t("about.portabilitySummary"))}</p>
        <ul class="about-provider-list">
          ${portabilityItems.map((key) => `<li><span>${esc(t(key))}</span></li>`).join("")}
        </ul>
      </section>
    </div>`;
}

function renderListsSectionHtml() {
  return `
    <div class="settings-section-head">
      <h2>${esc(t("nav.lookups"))}</h2>
      <p class="muted">${esc(t("settings.listsDesc"))}</p>
    </div>
    <div class="lookups-grid" id="lookups-grid"></div>`;
}

export function renderSettingsView() {
  const root = document.getElementById("settings-console-root");
  if (!root || state.activeTab !== "ayarlar") return;

  const s = state.settings || (state.auth?.authenticated ? {} : null);
  const b = state.branding;
  if (!s || !b) {
    root.innerHTML = "";
    return;
  }

  let activeSection = state.activeSettingsSection || "general";
  if (!isSettingsSectionVisible(activeSection)) {
    activeSection = "account";
    setSettingsSection("account", { updateHash: false });
  }

  const brandLangs = supportedBrandLangs();
  const initialContentLang = brandLangs.includes(currentLang()) ? currentLang() : brandLangs[0];
  const workingTaglines = { ...(b.taglines || {}) };
  if (b.tagline_tr && workingTaglines.tr === undefined) workingTaglines.tr = b.tagline_tr;
  if (b.tagline_en && workingTaglines.en === undefined) workingTaglines.en = b.tagline_en;
  const workingDisclaimers = { ...(b.disclaimers || {}) };
  if (b.disclaimer_tr && workingDisclaimers.tr === undefined) workingDisclaimers.tr = b.disclaimer_tr;
  if (b.disclaimer_en && workingDisclaimers.en === undefined) workingDisclaimers.en = b.disclaimer_en;

  const feedsCount = (Array.isArray(s.rss_feeds) ? s.rss_feeds.length : 0) +
    (Array.isArray(s.custom_search_providers) ? s.custom_search_providers.length : 0);
  const labelsCount = Array.isArray(s.label_templates) ? s.label_templates.length : 0;

  let mainHtml = "";
  if (activeSection === "account") {
    mainHtml = renderAccountSectionHtml();
  } else if (activeSection === "warehouse") {
    mainHtml = renderWarehouseSectionHtml();
  } else if (activeSection === "lists") {
    mainHtml = renderListsSectionHtml();
  } else if (activeSection === "branding") {
    mainHtml = renderBrandingSectionHtml(b, brandLangs, initialContentLang, workingTaglines, workingDisclaimers);
  } else if (activeSection === "admin") {
    mainHtml = renderAdminSectionHtml();
  } else if (activeSection === "integrations") {
    mainHtml = renderIntegrationsSectionHtml(s);
  } else if (activeSection === "feeds") {
    mainHtml = renderFeedsSectionHtml(s);
  } else if (activeSection === "labels") {
    mainHtml = renderLabelsSectionHtml();
  } else if (activeSection === "data") {
    mainHtml = renderDataSectionHtml();
  } else if (activeSection === "about") {
    mainHtml = renderAboutSectionHtml(b, workingDisclaimers);
  } else {
    mainHtml = renderGeneralSectionHtml(s, brandLangs);
  }

  const navItemsHtml = [
    `<button type="button" class="settings-nav-item ${activeSection === "account" ? "active" : ""}" data-action="settings-nav" data-section="account" role="tab" aria-selected="${activeSection === "account" ? "true" : "false"}">
       <span class="settings-nav-label">${esc(t("settings.navAccount"))}</span>
     </button>`,
    `<button type="button" class="settings-nav-item ${activeSection === "warehouse" ? "active" : ""}" data-action="settings-nav" data-section="warehouse" role="tab" aria-selected="${activeSection === "warehouse" ? "true" : "false"}">
       <span class="settings-nav-label">${esc(t("settings.navWarehouse"))}</span>
     </button>`,
    `<button type="button" class="settings-nav-item ${activeSection === "general" ? "active" : ""}" data-action="settings-nav" data-section="general" role="tab" aria-selected="${activeSection === "general" ? "true" : "false"}">
       <span class="settings-nav-label">${esc(t("settings.navGeneral"))}</span>
     </button>`,
    `<button type="button" class="settings-nav-item ${activeSection === "lists" ? "active" : ""}" data-action="settings-nav" data-section="lists" role="tab" aria-selected="${activeSection === "lists" ? "true" : "false"}">
       <span class="settings-nav-label">${esc(t("nav.lookups"))}</span>
     </button>`,
    isSettingsSectionVisible("branding")
      ? `<button type="button" class="settings-nav-item ${activeSection === "branding" ? "active" : ""}" data-action="settings-nav" data-section="branding" role="tab" aria-selected="${activeSection === "branding" ? "true" : "false"}">
           <span class="settings-nav-label">${esc(t("settings.navBranding"))}</span>
         </button>`
      : "",
    isSettingsSectionVisible("admin")
      ? `<button type="button" class="settings-nav-item ${activeSection === "admin" ? "active" : ""}" data-action="settings-nav" data-section="admin" role="tab" aria-selected="${activeSection === "admin" ? "true" : "false"}">
           <span class="settings-nav-label">${esc(t("settings.navAdmin"))}</span>
         </button>`
      : "",
    isSettingsSectionVisible("integrations")
      ? `<button type="button" class="settings-nav-item ${activeSection === "integrations" ? "active" : ""}" data-action="settings-nav" data-section="integrations" role="tab" aria-selected="${activeSection === "integrations" ? "true" : "false"}">
           <span class="settings-nav-label">${esc(t("settings.navIntegrations"))}</span>
           <span id="settings-integrations-nav-badge" class="settings-nav-count">${esc(t("settings.activeCountBadge", { active: countEnabledIntegrations(s), total: INTEGRATION_TOGGLE_KEYS.length }))}</span>
         </button>`
      : "",
    isSettingsSectionVisible("feeds")
      ? `<button type="button" class="settings-nav-item ${activeSection === "feeds" ? "active" : ""}" data-action="settings-nav" data-section="feeds" role="tab" aria-selected="${activeSection === "feeds" ? "true" : "false"}">
           <span class="settings-nav-label">${esc(t("settings.navFeeds"))}</span>
           <span id="settings-feeds-nav-badge" class="settings-nav-count">${esc(String(feedsCount))}</span>
         </button>`
      : "",
    isSettingsSectionVisible("labels")
      ? `<button type="button" class="settings-nav-item ${activeSection === "labels" ? "active" : ""}" data-action="settings-nav" data-section="labels" role="tab" aria-selected="${activeSection === "labels" ? "true" : "false"}">
           <span class="settings-nav-label">${esc(t("settings.navLabels"))}</span>
           <span id="settings-labels-nav-badge" class="settings-nav-count">${esc(String(labelsCount))}</span>
         </button>`
      : "",
    isSettingsSectionVisible("data")
      ? `<button type="button" class="settings-nav-item ${activeSection === "data" ? "active" : ""}" data-action="settings-nav" data-section="data" role="tab" aria-selected="${activeSection === "data" ? "true" : "false"}">
           <span class="settings-nav-label">${esc(t("settings.navData"))}</span>
         </button>`
      : "",
    `<button type="button" class="settings-nav-item ${activeSection === "about" ? "active" : ""}" data-action="settings-nav" data-section="about" role="tab" aria-selected="${activeSection === "about" ? "true" : "false"}">
       <span class="settings-nav-label">${esc(t("settings.navAbout"))}</span>
     </button>`,
  ].join("");

  root.innerHTML = `
    <div class="settings-header">
      <div>
        <h1 class="settings-title">${esc(t("settings.consoleTitle"))}</h1>
        <p class="muted settings-subtitle">${esc(t("settings.consoleSubtitle"))}</p>
      </div>
      <button type="button" class="btn btn-secondary btn-sm" data-action="settings-back">${esc(t("settings.backToInventory"))}</button>
    </div>

    <div class="settings-layout">
      <aside class="settings-sidebar">
        <nav class="settings-nav" role="tablist">
          ${navItemsHtml}
        </nav>
      </aside>

      <div class="settings-main${activeSection === "labels" ? " settings-main-wide" : ""}">
        ${mainHtml}
      </div>
    </div>`;

  if (activeSection === "account") {
    bindAccountSectionEvents();
  } else if (activeSection === "warehouse") {
    bindWarehouseSectionEvents();
  } else if (activeSection === "general") {
    bindGeneralSectionEvents();
  } else if (activeSection === "lists") {
    renderLookups();
  } else if (activeSection === "branding") {
    bindBrandingSectionEvents(b, initialContentLang, workingTaglines, workingDisclaimers);
  } else if (activeSection === "admin") {
    bindAdminSectionEvents();
    if (!adminViewState.loaded && !adminViewState.loading) {
      loadAdminData(true);
    }
  } else if (activeSection === "integrations") {
    bindIntegrationsSectionEvents();
  } else if (activeSection === "feeds") {
    renderSettingsRssList();
    renderSettingsProvidersList();
    bindFeedsSectionEvents();
  } else if (activeSection === "labels") {
    bindLabelsSectionEvents();
  } else if (activeSection === "data") {
    bindDataSectionEvents();
  }

  const activeNav = root.querySelector(".settings-nav-item.active");
  if (typeof activeNav?.scrollIntoView === "function") activeNav.scrollIntoView({ inline: "center", block: "nearest", behavior: "instant" });
}

export function openSettingsPage(section = null) {
  closeModal();
  if (section) {
    setSettingsSection(section, { updateHash: false });
  }
  setActiveTab("ayarlar");
  renderSettingsView();
  if (typeof window !== "undefined" && typeof window.scrollTo === "function") {
    window.scrollTo({ top: 0, behavior: "instant" });
  }
}

export async function openLegalDocModal(docKey) {
  const isLicense = docKey === "license";
  const url = isLicense ? "/api/legal/license" : "/api/legal/notices";
  const title = t(isLicense ? "about.licenseDocTitle" : "about.noticesDocTitle");
  try {
    const res = await fetch(url, { cache: "no-store" });
    if (!res.ok) {
      throw new Error(t("about.docLoadError"));
    }
    const text = await res.text();
    const html = `
      <div class="legal-doc-toolbar">
        <a class="btn btn-ghost btn-sm" href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(t("about.openRawLink"))}</a>
      </div>
      <pre class="legal-doc-pre">${esc(text)}</pre>`;
    openModal(title, html);
  } catch (_err) {
    showToast(t("about.docLoadError"), true);
  }
}

export async function addStorageLocation() {
  if (!can("manage_lookups")) return;
  const codeEl = document.getElementById("loc-add-code");
  const nameEl = document.getElementById("loc-add-name");
  const notesEl = document.getElementById("loc-add-notes");
  const code = (codeEl?.value || "").trim();
  const name = (nameEl?.value || "").trim();
  const notes = (notesEl?.value || "").trim();
  if (!code) {
    codeEl?.focus();
    return;
  }
  try {
    await api("/api/locations", {
      method: "POST",
      body: JSON.stringify({ code, name, notes }),
    });
    if (codeEl) codeEl.value = "";
    if (nameEl) nameEl.value = "";
    if (notesEl) notesEl.value = "";
    await loadAll();
    showToast(t("locations.addedToast"));
  } catch (err) {
    showToast(err.message, true);
  }
}

export function openEditLocationModal(locId) {
  if (!can("manage_lookups")) return;
  const loc = (Array.isArray(state.locations) ? state.locations : []).find(
    (item) => Number(item.id) === Number(locId)
  );
  if (!loc) return;
  openModal(
    t("locations.editModalTitle"),
    `<form id="loc-edit-form">
      <div class="form-grid">
        <div class="form-field">
          <label for="loc-edit-code">${esc(t("locations.codeLabel"))} *</label>
          <input id="loc-edit-code" name="code" required maxlength="64" value="${esc(loc.code || "")}" placeholder="${esc(t("locations.codePlaceholder"))}" />
        </div>
        <div class="form-field">
          <label for="loc-edit-name">${esc(t("locations.nameLabel"))}</label>
          <input id="loc-edit-name" name="name" maxlength="120" value="${esc(loc.name || "")}" placeholder="${esc(t("locations.namePlaceholder"))}" />
        </div>
        <div class="form-field full">
          <label for="loc-edit-notes">${esc(t("locations.notesLabel"))}</label>
          <textarea id="loc-edit-notes" name="notes" rows="2" maxlength="400">${esc(loc.notes || "")}</textarea>
        </div>
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-secondary" data-action="close-modal">${esc(t("actions.cancel"))}</button>
        <button type="submit" class="btn btn-primary">${esc(t("actions.save"))}</button>
      </div>
    </form>`
  );
  const form = document.getElementById("loc-edit-form");
  if (!form) return;
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const submitBtn = form.querySelector('button[type="submit"]');
    if (submitBtn) submitBtn.disabled = true;
    const code = (document.getElementById("loc-edit-code")?.value || "").trim();
    const name = (document.getElementById("loc-edit-name")?.value || "").trim();
    const notes = (document.getElementById("loc-edit-notes")?.value || "").trim();
    try {
      await api(`/api/locations/${encodeURIComponent(loc.id)}`, {
        method: "PUT",
        body: JSON.stringify({ code, name, notes }),
      });
      closeModal();
      await loadAll();
      showToast(t("locations.updatedToast"));
    } catch (err) {
      showToast(err.message, true);
    } finally {
      if (submitBtn) submitBtn.disabled = false;
    }
  });
}

export async function deleteStorageLocation(locId) {
  if (!can("manage_lookups")) return;
  const loc = (Array.isArray(state.locations) ? state.locations : []).find(
    (item) => Number(item.id) === Number(locId)
  );
  if (!loc || !confirm(t("locations.deleteConfirm"))) return;
  try {
    await api(`/api/locations/${encodeURIComponent(loc.id)}`, {
      method: "DELETE",
    });
    await loadAll();
    showToast(t("locations.deletedToast"));
  } catch (err) {
    showToast(err.message, true);
  }
}
