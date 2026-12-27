import { api, loadAll } from "../api.js";
import { generateLocalEan13 } from "../barcode.js";
import { bindPhotoUploader, compressImageFile, renderPhotoFieldHtml, resolveUploadedPhotoId } from "../photos.js";
import {
  COLOR_FAMILY_META,
  COLOR_FAMILY_ORDER,
  COLOR_SHADES_CATEGORY,
  can,
  isBrickognizeEnabled,
  isCatalogLookupEnabled,
  lookupValues,
  state,
  t,
  tColorFamily,
  tColorShade,
  tVal,
  uiState,
} from "../state.js";
import {
  closeModal,
  colorDisplay,
  esc,
  formatBytes,
  formatPrice,
  openModal,
  renderCustomFilePickerHtml,
  renderDeepLinksSection,
  resolveColorSwatchStyle,
  selectOptions,
  showToast,
  sourcePersonLabel,
  statusPill,
  todayISO,
  trLower,
} from "../utils.js";

import { EOL_STATUS_OPTIONS, formatEolBadge } from "../views/inventory.js";

const COMPAT_DEFAULT = "Standard / System";
const MAX_MANUAL_BYTES = 7 * 1024 * 1024;


function renderColorPickerHtml(existingFamily, existingDetail) {
  const curFam = String(existingFamily || "").trim();
  const curDetail = String(existingDetail || "").trim();
  const { bg, cls } = resolveColorSwatchStyle(curFam, curDetail);
  const famOpts = `<option value="">${esc(t("modals.selectColorFamily"))}</option>` +
    COLOR_FAMILY_ORDER.map(
      (fid) => `<option value="${esc(fid)}" ${fid === curFam ? "selected" : ""}>${esc(tColorFamily(fid))}</option>`
    ).join("");

  return `
    <div class="form-field">
      <label for="modal-color-family">${esc(t("modals.colorFamily"))}</label>
      <div class="color-family-row">
        <span id="modal-color-swatch" class="color-dot color-dot-lg ${esc(cls)}" style="background:${esc(bg)}" aria-hidden="true"></span>
        <select name="color_family" id="modal-color-family">${famOpts}</select>
      </div>
    </div>
    <div class="form-field">
      <label for="modal-color-detail">${esc(t("modals.colorDetail"))}</label>
      <input name="color" id="modal-color-detail" value="${esc(curDetail)}" placeholder="${esc(t("modals.colorDetailPlaceholder"))}" />
    </div>
    <div id="modal-color-shades-wrap" class="form-field full color-shades-wrap ${curFam ? "" : "hidden"}">
      <div class="color-shades-label">${esc(t("modals.colorShadeSuggestions"))}</div>
      <div id="modal-color-shades" class="color-shade-chips"></div>
    </div>`;
}

function initColorPicker() {
  const famSel = document.getElementById("modal-color-family");
  const detailInp = document.getElementById("modal-color-detail");
  const swatchEl = document.getElementById("modal-color-swatch");
  const shadesWrap = document.getElementById("modal-color-shades-wrap");
  const shadesEl = document.getElementById("modal-color-shades");
  if (!famSel || !detailInp || !swatchEl || !shadesWrap || !shadesEl) return;

  const renderChips = () => {
    const famId = famSel.value;
    const meta = famId && COLOR_FAMILY_META[famId] ? COLOR_FAMILY_META[famId] : null;
    const { bg, cls } = resolveColorSwatchStyle(famId, detailInp.value);
    swatchEl.style.background = bg;
    swatchEl.className = `color-dot color-dot-lg ${cls}`.trim();

    const customShades = (state.lookups[COLOR_SHADES_CATEGORY] || []).filter((x) => x.parent_key === famId);
    const builtinKeys = meta ? meta.shades : [];
    if (!builtinKeys.length && !customShades.length) {
      shadesWrap.classList.add("hidden");
      shadesEl.innerHTML = "";
      return;
    }

    const curNorm = trLower(detailInp.value.trim());
    const seen = new Set();
    const chipItems = [];
    const addChip = (label, rawKey) => {
      const norm = trLower(label);
      if (seen.has(norm)) return;
      seen.add(norm);
      chipItems.push({ label, active: Boolean(curNorm && (curNorm === norm || curNorm === trLower(rawKey))) });
    };
    builtinKeys.forEach((sk) => addChip(tColorShade(sk), sk));
    customShades.forEach((item) => addChip(tColorShade(item.value), item.value));

    shadesWrap.classList.remove("hidden");
    shadesEl.innerHTML = chipItems
      .map(
        (c) =>
          `<button type="button" class="color-shade-chip ${c.active ? "active" : ""}" data-action="pick-color-shade" data-shade="${esc(c.label)}">${esc(c.label)}</button>`
      )
      .join("");
  };

  famSel.addEventListener("change", renderChips);
  detailInp.addEventListener("input", renderChips);
  renderChips();
}

function getActiveBaseCurrency() {
  return String(state.portfolio?.base_currency || state.settings?.base_currency || "USD").trim().toUpperCase();
}

function formatRateValue(val) {
  const num = Number(val);
  if (!Number.isFinite(num) || num <= 0) return "";
  return num < 0.1 ? num.toFixed(6).replace(/\.?0+$/, "") : num.toFixed(4).replace(/\.?0+$/, "");
}

function getCurrencyOptions(existingCurrency) {
  const baseList =
    Array.isArray(state.settings?.active_currencies) && state.settings.active_currencies.length
      ? state.settings.active_currencies
      : ["USD", "EUR", "GBP", "TRY"];
  const options = [];
  for (const raw of baseList) {
    const code = String(raw || "").trim().toUpperCase();
    if (code && !options.includes(code)) options.push(code);
  }
  const ex = String(existingCurrency || "").trim().toUpperCase();
  if (ex && !options.includes(ex)) options.push(ex);
  return options;
}

function renderSourceSectionHtml(existing) {
  const canViewPrices = can("view_prices_invoices");
  const sourceTypes = lookupValues("Source Type");
  const curType = existing?.source_type || "";
  const baseCurr = getActiveBaseCurrency();
  const curCurrency = String(existing?.currency || baseCurr).trim().toUpperCase();
  const currencyOptions = getCurrencyOptions(existing?.currency);
  const showRateRow = curType === "Purchase" && Boolean(curCurrency) && curCurrency !== baseCurr;
  const existingRate = existing?.purchase_exchange_rate ?? "";
  const existingRateBase = existing?.purchase_rate_base || (existingRate !== "" && existingRate !== null ? baseCurr : "");
  const curTradeRemovalId = existing?.trade_removal_id ? String(existing.trade_removal_id) : "";
  const tradeRemovals = state.removals.filter((r) => r.reason === "Traded");
  const tradeOpts = `<option value="">${esc(t("trade.noTradeRemovalSelected"))}</option>` +
    tradeRemovals
      .map(
        (r) =>
          `<option value="${esc(r.id)}" ${String(r.id) === curTradeRemovalId ? "selected" : ""}>#${esc(r.id)} — ${esc(r.item_name || r.item_id)} (${esc(r.removal_date || "-")})</option>`
      )
      .join("");

  const purchaseFieldsHtml = canViewPrices
    ? `<div id="modal-purchase-fields" class="form-grid full ${curType === "Purchase" ? "" : "hidden"}">
         <div class="form-field">
           <label for="modal-purchase-price">${esc(t("source.field_price"))}</label>
           <input type="number" step="0.01" min="0" id="modal-purchase-price" name="purchase_price" value="${existing?.purchase_price ?? ""}" placeholder="${esc(t("source.placeholder_price"))}" />
         </div>
         <div class="form-field">
           <label for="modal-purchase-currency">${esc(t("source.field_currency"))}</label>
           <select id="modal-purchase-currency" name="currency">
             ${selectOptions(currencyOptions, curCurrency, false)}
           </select>
         </div>
         <div id="modal-purchase-rate-wrap" class="form-field full ${showRateRow ? "" : "hidden"}">
           <label for="modal-purchase-rate">${esc(t("source.field_purchase_rate"))}</label>
           <div class="input-with-btn">
             <input type="number" step="any" min="0.0001" id="modal-purchase-rate" name="purchase_exchange_rate" value="${esc(existingRate)}" />
             <button type="button" id="btn-verify-historical-rate" class="btn btn-secondary btn-sm">${esc(t("source.verify_historical_btn"))}</button>
           </div>
           <input type="hidden" id="modal-purchase-rate-base" name="purchase_rate_base" value="${esc(existingRateBase)}" />
           <small id="modal-purchase-rate-hint" class="field-hint">${esc(t("source.purchase_rate_hint", { currency: curCurrency, base: baseCurr }))}</small>
           <div id="historical-rate-verify-result" class="historical-verify-box hidden"></div>
         </div>
         <div id="modal-purchase-rate-same-hint" class="field-hint full ${!showRateRow ? "" : "hidden"}">${esc(t("source.purchase_rate_same_currency_hint", { base: baseCurr }))}</div>
         ${renderPhotoFieldHtml(existing?.receipt_photo_url, t("photos.receipt_label"), "modal-receipt", "clear-receipt-photo", "actions.clear_receipt_photo", "photos.current_receipt")}
       </div>`
    : "";

  return `
    <div class="form-section full">
      <div class="form-section-title">${esc(t("source.section_title"))}</div>
      <div class="form-grid">
        <div class="form-field full">
          <label for="modal-source-type">${esc(t("source.field_type"))}</label>
          <select name="source_type" id="modal-source-type">
            <option value="">${esc(t("common.unspecified"))}</option>
            ${selectOptions(sourceTypes, curType)}
          </select>
        </div>
        <div id="modal-source-details" class="form-grid full ${curType ? "" : "hidden"}">
          <div class="form-field">
            <label for="modal-source-date">${esc(t("source.field_date"))}</label>
            <input type="date" id="modal-source-date" name="source_date" value="${esc(existing?.source_date || "")}" />
          </div>
          <div class="form-field">
            <label for="modal-source-person" id="modal-source-person-label">${esc(sourcePersonLabel(curType))}</label>
            <input id="modal-source-person" name="source_person_place" value="${esc(existing?.source_person_place || "")}" />
          </div>
          ${purchaseFieldsHtml}
          <div id="modal-trade-source-fields" class="form-grid full ${curType === "Trade" ? "" : "hidden"}">
            <div class="form-field">
              <label for="modal-trade-given">${esc(t("trade.givenInTrade"))}</label>
              <input id="modal-trade-given" name="trade_given_description" value="${esc(existing?.trade_given_description || "")}" placeholder="${esc(t("trade.givenPlaceholder"))}" />
            </div>
            <div class="form-field">
              <label for="modal-trade-removal-link">${esc(t("trade.linkExistingRemoval"))}</label>
              <select id="modal-trade-removal-link" name="trade_removal_id">${tradeOpts}</select>
            </div>
          </div>
          <div class="form-field full">
            <label for="modal-source-note">${esc(t("source.field_note"))}</label>
            <input id="modal-source-note" name="source_note" value="${esc(existing?.source_note || "")}" placeholder="${esc(t("source.placeholder_note"))}" />
          </div>
        </div>
      </div>
    </div>`;
}

function initSourceSection(existing) {
  if (can("view_prices_invoices")) {
    bindPhotoUploader(
      "modal-receipt",
      existing?.receipt_photo_id,
      existing?.receipt_photo_url,
      (st) => { uiState.activeReceiptPhotoState = st; },
      () => uiState.activeReceiptPhotoState
    );
  } else {
    uiState.activeReceiptPhotoState = null;
  }

  const typeSel = document.getElementById("modal-source-type");
  const detailsWrap = document.getElementById("modal-source-details");
  const purchaseWrap = document.getElementById("modal-purchase-fields");
  const tradeWrap = document.getElementById("modal-trade-source-fields");
  const personLbl = document.getElementById("modal-source-person-label");
  const curSel = document.getElementById("modal-purchase-currency");
  const dateInp = document.getElementById("modal-source-date");
  const rateWrap = document.getElementById("modal-purchase-rate-wrap");
  const rateInp = document.getElementById("modal-purchase-rate");
  const rateBaseInp = document.getElementById("modal-purchase-rate-base");
  const rateHint = document.getElementById("modal-purchase-rate-hint");
  const sameCurrencyHint = document.getElementById("modal-purchase-rate-same-hint");
  const verifyBtn = document.getElementById("btn-verify-historical-rate");
  const verifyResult = document.getElementById("historical-rate-verify-result");

  const baseCurr = getActiveBaseCurrency();
  const isNewRecord = !existing;
  let lastAutoFilled = false;

  const clearVerifyResult = () => {
    if (!verifyResult) return;
    verifyResult.innerHTML = "";
    verifyResult.classList.add("hidden");
  };

  const syncRateUI = ({ currencyChanged = false } = {}) => {
    if (!rateWrap || !curSel) return;
    const isPurchase = typeSel.value === "Purchase";
    const cur = String(curSel.value || baseCurr).trim().toUpperCase();
    const showRate = isPurchase && Boolean(cur) && cur !== baseCurr;
    rateWrap.classList.toggle("hidden", !showRate);
    if (sameCurrencyHint) {
      sameCurrencyHint.textContent = t("source.purchase_rate_same_currency_hint", { base: baseCurr });
      sameCurrencyHint.classList.toggle("hidden", !(isPurchase && cur === baseCurr));
    }
    if (rateHint) {
      rateHint.textContent = t("source.purchase_rate_hint", { currency: cur, base: baseCurr });
    }
    if (currencyChanged) {
      clearVerifyResult();
    }
    if (showRate && isNewRecord && rateInp) {
      const curVal = String(rateInp.value || "").trim();
      if (!curVal || (currencyChanged && lastAutoFilled)) {
        const r = Number(state.portfolio?.rates_meta?.rates?.[cur]);
        if (Number.isFinite(r) && r > 0) {
          rateInp.value = formatRateValue(1 / r);
          if (rateBaseInp) rateBaseInp.value = baseCurr;
          lastAutoFilled = true;
        } else if (currencyChanged && lastAutoFilled) {
          rateInp.value = "";
          if (rateBaseInp) rateBaseInp.value = "";
          lastAutoFilled = false;
        }
      }
    }
    if (!showRate) {
      clearVerifyResult();
    }
  };

  if (curSel) {
    curSel.addEventListener("change", () => syncRateUI({ currencyChanged: true }));
  }
  if (rateInp) {
    rateInp.addEventListener("input", () => {
      lastAutoFilled = false;
      const num = Number(rateInp.value);
      if (rateBaseInp) {
        rateBaseInp.value = Number.isFinite(num) && num > 0 ? baseCurr : "";
      }
    });
  }
  if (verifyBtn && verifyResult) {
    verifyBtn.addEventListener("click", async () => {
      const dateVal = String(dateInp?.value || "").trim();
      if (!dateVal) {
        verifyResult.textContent = t("source.verify_need_date");
        verifyResult.classList.remove("hidden");
        return;
      }
      const cur = String(curSel?.value || "").trim().toUpperCase();
      const base = String(rateBaseInp?.value || baseCurr).trim().toUpperCase() || baseCurr;
      const recRaw = String(rateInp?.value || "").trim();
      const params = new URLSearchParams({ date: dateVal, currency: cur, base });
      if (recRaw) params.set("recorded_rate", recRaw);

      verifyBtn.disabled = true;
      try {
        const data = await api(`/api/currency/verify-historical?${params.toString()}`);
        if (!data || data.provider_rate == null) {
          verifyResult.textContent = t("source.verify_unavailable");
          verifyResult.classList.remove("hidden");
          return;
        }
        const fmtRate = formatRateValue(data.provider_rate);
        const effDate = data.effective_date || dateVal;
        const respBase = data.base_currency || base;
        const respCur = data.item_currency || cur;
        const fmtPct = data.diff_pct != null ? Number(data.diff_pct).toFixed(2) : "0.00";
        let msg;
        if (!recRaw && data.recorded_rate == null) {
          msg = t("source.verify_no_recorded", {
            date: effDate,
            provider_rate: fmtRate,
            base: respBase,
            currency: respCur,
          });
        } else if (data.matches) {
          msg = t("source.verify_match", {
            date: effDate,
            provider_rate: fmtRate,
            base: respBase,
            currency: respCur,
            diff_pct: fmtPct,
          });
        } else {
          msg = t("source.verify_diff", {
            date: effDate,
            provider_rate: fmtRate,
            base: respBase,
            currency: respCur,
            diff_pct: fmtPct,
          });
        }
        verifyResult.innerHTML = `
          <div>${esc(msg)}</div>
          <div class="historical-verify-actions">
            <button type="button" id="btn-verify-keep" class="btn btn-secondary btn-sm">${esc(t("source.verify_keep_btn"))}</button>
            <button type="button" id="btn-verify-apply" class="btn btn-primary btn-sm">${esc(t("source.verify_apply_btn"))}</button>
          </div>`;
        verifyResult.classList.remove("hidden");
        const keepBtn = verifyResult.querySelector("#btn-verify-keep");
        const applyBtn = verifyResult.querySelector("#btn-verify-apply");
        if (keepBtn) {
          keepBtn.addEventListener("click", clearVerifyResult);
        }
        if (applyBtn) {
          applyBtn.addEventListener("click", () => {
            if (rateInp) rateInp.value = formatRateValue(data.provider_rate) || String(data.provider_rate);
            if (rateBaseInp) rateBaseInp.value = respBase;
            lastAutoFilled = false;
            clearVerifyResult();
          });
        }
      } catch (_err) {
        verifyResult.textContent = t("source.verify_unavailable");
        verifyResult.classList.remove("hidden");
      } finally {
        verifyBtn.disabled = false;
      }
    });
  }

  const syncSourceUI = () => {
    const val = typeSel.value;
    detailsWrap.classList.toggle("hidden", !val);
    if (purchaseWrap) purchaseWrap.classList.toggle("hidden", val !== "Purchase");
    if (tradeWrap) tradeWrap.classList.toggle("hidden", val !== "Trade");
    personLbl.textContent = sourcePersonLabel(val);
    syncRateUI();
  };
  typeSel.addEventListener("change", syncSourceUI);
  syncSourceUI();
}

export async function performCatalogLookup(itemType, triggerBtn) {
  const form = document.getElementById(itemType === "set" ? "set-form" : "part-form");
  if (!form) return;
  const codeInp = form.querySelector(itemType === "set" ? 'input[name="set_code"]' : 'input[name="part_code"]');
  const code = (codeInp?.value || "").trim();
  if (!code) {
    showToast(t("integrations.lookupEnterCode"), true);
    return;
  }
  if (triggerBtn) triggerBtn.disabled = true;
  try {
    const res = await api(`/api/integrations/lookup?type=${encodeURIComponent(itemType)}&code=${encodeURIComponent(code)}`);
    if (itemType === "set") {
      const nameInp = form.querySelector('input[name="set_name"]');
      const themeInp = form.querySelector('input[name="theme_series"]');
      const yearInp = form.querySelector('input[name="year"]');
      const partsInp = form.querySelector('input[name="catalog_part_count"]');
      if (nameInp && res.name) nameInp.value = res.name;
      if (themeInp && res.theme) themeInp.value = res.theme;
      if (yearInp && res.year) yearInp.value = res.year;
      if (partsInp && res.num_parts) partsInp.value = res.num_parts;
    } else {
      const nameInp = form.querySelector('input[name="part_name"]');
      if (nameInp && res.name) nameInp.value = res.name;
    }
    showToast(t("integrations.lookupSuccess", { provider: res.provider || "API" }));
  } catch (err) {
    showToast(err.message, true);
  } finally {
    if (triggerBtn) triggerBtn.disabled = false;
  }
}

export function generateFormBarcode(scope = "parts") {
  const isSets = scope === "sets";
  const form = document.getElementById(isSets ? "set-form" : "part-form");
  if (!form) return;
  const barcodeInp = form.querySelector('input[name="barcode"]');
  if (!barcodeInp) return;

  const used = new Set();
  state.parts.forEach((p) => { if (p.barcode) used.add(String(p.barcode).trim()); });
  state.sets.forEach((s) => { if (s.barcode) used.add(String(s.barcode).trim()); });

  const seed = isSets
    ? (form.querySelector('input[name="set_code"]')?.value || "SET")
    : (form.querySelector('input[name="part_id"]')?.value || form.querySelector('input[name="part_code"]')?.value || "PART");

  barcodeInp.value = generateLocalEan13(isSets ? "sets" : "parts", seed.trim() || "ITEM", used);
  showToast(t("toast.barcode_generated"));
}

function sanitizeManualUrl(url) {
  const raw = String(url || "").trim();
  if (!raw) return "";
  if (/^https?:\/\//i.test(raw)) return raw;
  if (/^\/api\/manuals\/[^\s"'<>]+$/i.test(raw)) return raw;
  return "";
}

function renderManualFieldHtml(existing) {
  const safePdfUrl = sanitizeManualUrl(existing?.manual_pdf_url);
  const hasPdf = Boolean(safePdfUrl);
  const currentInfoHtml = hasPdf
    ? `<div class="manual-current-row">
         <a href="${esc(safePdfUrl)}" target="_blank" rel="noopener noreferrer" class="btn btn-secondary btn-sm">${esc(t("manuals.openPdfBtn"))}</a>
         <span class="muted">${esc(existing.manual_pdf_filename || t("manuals.currentPdfSaved"))}${existing.manual_pdf_size ? ` (${esc(formatBytes(existing.manual_pdf_size))})` : ""}</span>
       </div>`
    : "";

  return `
    <div class="form-section full">
      <div class="form-section-title">${esc(t("manuals.sectionTitle"))}</div>
      <div class="form-grid">
        <div class="form-field full manual-section-box">
          <label for="modal-manual-input">${esc(t("manuals.pdfFileLabel"))}</label>
          <div class="photo-upload-controls">
            ${renderCustomFilePickerHtml("modal-manual-input", "application/pdf,.pdf")}
            <button type="button" id="modal-manual-clear" class="btn btn-danger btn-sm ${hasPdf ? "" : "hidden"}" data-action="clear-manual">${esc(t("manuals.clearPdf"))}</button>
          </div>
          <div id="modal-manual-info" class="photo-info ${hasPdf ? "" : "hidden"}">${currentInfoHtml}</div>
        </div>
        <div class="form-field full">
          <label for="modal-manual-url">${esc(t("manuals.externalUrlLabel"))}</label>
          <input type="url" id="modal-manual-url" name="manual_url" maxlength="500" value="${esc(existing?.manual_url || "")}" placeholder="${esc(t("manuals.externalUrlPlaceholder"))}" />
        </div>
      </div>
    </div>`;
}

function bindManualUploader(existing) {
  uiState.activeManualState = {
    existingId: existing?.manual_pdf_id || "",
    existingUrl: existing?.manual_pdf_url || "",
    pendingManual: null,
    removed: false,
  };
  const input = document.getElementById("modal-manual-input");
  const filenameEl = document.getElementById("modal-manual-input-filename");
  const infoEl = document.getElementById("modal-manual-info");
  const clearBtn = document.getElementById("modal-manual-clear");
  if (!input) return;

  input.addEventListener("change", (e) => {
    const file = e.target.files?.[0];
    if (!file) {
      if (filenameEl) filenameEl.textContent = t("common.noFileSelected");
      return;
    }
    const lowerName = (file.name || "").toLowerCase();
    const isPdf = file.type === "application/pdf" || lowerName.endsWith(".pdf");
    if (!isPdf) {
      showToast(t("manuals.errorInvalidPdf"), true);
      e.target.value = "";
      if (filenameEl) filenameEl.textContent = t("common.noFileSelected");
      return;
    }
    if (file.size > MAX_MANUAL_BYTES) {
      showToast(t("manuals.errorTooLarge"), true);
      e.target.value = "";
      if (filenameEl) filenameEl.textContent = t("common.noFileSelected");
      return;
    }
    if (filenameEl) filenameEl.textContent = file.name;
    const reader = new FileReader();
    reader.onload = () => {
      const st = uiState.activeManualState;
      if (!st) return;
      st.pendingManual = {
        dataUrl: String(reader.result || ""),
        filename: file.name || "manual.pdf",
        size: file.size,
      };
      st.removed = false;
      if (infoEl) {
        infoEl.classList.remove("hidden");
        infoEl.innerHTML = `<span class="muted">${esc(t("manuals.selectedInfo", { name: file.name, size: formatBytes(file.size) }))}</span>`;
      }
      if (clearBtn) clearBtn.classList.remove("hidden");
    };
    reader.onerror = () => {
      showToast(t("toast.file_read_error"), true);
      e.target.value = "";
    };
    reader.readAsDataURL(file);
  });
}

export function clearManualUploader() {
  const st = uiState.activeManualState;
  if (!st) return;
  st.pendingManual = null;
  st.removed = true;
  const input = document.getElementById("modal-manual-input");
  const filenameEl = document.getElementById("modal-manual-input-filename");
  const infoEl = document.getElementById("modal-manual-info");
  const clearBtn = document.getElementById("modal-manual-clear");
  if (input) input.value = "";
  if (filenameEl) filenameEl.textContent = t("common.noFileSelected");
  if (infoEl) {
    infoEl.textContent = st.existingUrl ? t("manuals.removedPending") : "";
    infoEl.classList.toggle("hidden", !st.existingUrl);
  }
  if (clearBtn) clearBtn.classList.add("hidden");
}

async function resolveUploadedManualId(manualState, fallbackId) {
  if (!manualState) return fallbackId || "";
  if (manualState.pendingManual) {
    const m = manualState.pendingManual;
    const uploaded = await api("/api/manuals", {
      method: "POST",
      body: JSON.stringify({ data: m.dataUrl, filename: m.filename }),
    });
    return uploaded.manual_pdf_id;
  }
  if (manualState.removed) return "";
  return fallbackId || "";
}

function renderBrickognizeBoxHtml(scope) {
  if (!isBrickognizeEnabled()) return "";
  const isMissing = scope === "missing";
  return `
    <div class="form-field full brickognize-box">
      <div class="brickognize-header">
        <div>
          <strong>${esc(t("brickognize.boxTitle"))}</strong>
          <div class="cell-sub">${esc(t(isMissing ? "brickognize.missingHint" : "brickognize.partPhotoHint"))}</div>
        </div>
        <button type="button" class="btn btn-secondary btn-sm" data-action="brickognize-recognize" data-scope="${esc(scope)}">${esc(t("brickognize.recognizeBtn"))}</button>
      </div>
      ${
        isMissing
          ? `<div class="brickognize-picker-row">${renderCustomFilePickerHtml("missing-brickognize-input", "image/*")}</div>`
          : ""
      }
      <div id="brickognize-results" class="brickognize-results hidden"></div>
    </div>`;
}

function bindMissingBrickognizePicker() {
  uiState.missingBrickognizePending = null;
  const input = document.getElementById("missing-brickognize-input");
  const filenameEl = document.getElementById("missing-brickognize-input-filename");
  if (!input) return;
  input.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) {
      uiState.missingBrickognizePending = null;
      if (filenameEl) filenameEl.textContent = t("common.noFileSelected");
      return;
    }
    if (filenameEl) filenameEl.textContent = file.name;
    try {
      uiState.missingBrickognizePending = await compressImageFile(file);
    } catch (err) {
      uiState.missingBrickognizePending = null;
      e.target.value = "";
      if (filenameEl) filenameEl.textContent = t("common.noFileSelected");
      showToast(err.message || t("photos.error_process_image"), true);
    }
  });
}

export async function runBrickognizeRecognition(scope, triggerBtn) {
  const resultsEl = document.getElementById("brickognize-results");
  let payload = null;
  if (scope === "missing") {
    if (uiState.missingBrickognizePending?.dataUrl) {
      payload = { data: uiState.missingBrickognizePending.dataUrl };
    }
  } else {
    const st = uiState.activePhotoState;
    if (st?.pendingPhoto?.dataUrl) {
      payload = { data: st.pendingPhoto.dataUrl };
    } else if (st && !st.removed && st.existingPhotoId) {
      payload = { photo_id: st.existingPhotoId };
    }
  }

  if (!payload) {
    showToast(t("brickognize.selectPhotoFirst"), true);
    return;
  }

  if (triggerBtn) triggerBtn.disabled = true;
  if (resultsEl) {
    resultsEl.classList.remove("hidden");
    resultsEl.innerHTML = `<div class="muted">${esc(t("brickognize.recognizing"))}</div>`;
  }
  try {
    const res = await api("/api/integrations/brickognize", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    const items = Array.isArray(res.items) ? res.items : [];
    if (!items.length) {
      if (resultsEl) resultsEl.innerHTML = `<div class="muted">${esc(t("brickognize.noMatches"))}</div>`;
      return;
    }
    if (resultsEl) {
      resultsEl.innerHTML = items
        .map((item) => {
          const pct = Math.round(Number(item.score || 0) * 100);
          const thumbHtml = item.img_url
            ? `<img src="${esc(item.img_url)}" alt="${esc(item.name || item.id)}" class="brickognize-thumb" loading="lazy" />`
            : `<span class="brickognize-thumb brickognize-thumb-empty" aria-hidden="true">🧱</span>`;
          return `
            <div class="brickognize-item">
              ${thumbHtml}
              <div class="brickognize-meta">
                <div class="cell-primary">${esc(item.name || item.id)}</div>
                <div class="cell-sub">${esc(item.id || "-")} · ${esc(t("brickognize.confidenceLabel", { pct }))}${item.category ? ` · ${esc(item.category)}` : ""}</div>
              </div>
              <button type="button" class="btn btn-primary btn-sm" data-action="apply-brickognize-result" data-scope="${esc(scope)}" data-code="${esc(item.id || "")}" data-name="${esc(item.name || "")}">${esc(t("brickognize.applyBtn"))}</button>
            </div>`;
        })
        .join("");
    }
  } catch (err) {
    if (resultsEl) {
      resultsEl.innerHTML = `<div class="muted">${esc(err.message)}</div>`;
    }
    showToast(err.message, true);
  } finally {
    if (triggerBtn) triggerBtn.disabled = false;
  }
}

export function applyBrickognizeCandidate(scope, code, name) {
  const form = document.getElementById(scope === "missing" ? "missing-form" : "part-form");
  if (!form) return;
  const codeInp = form.querySelector('input[name="part_code"]');
  const nameInp = form.querySelector('input[name="part_name"]');
  if (codeInp && code) codeInp.value = code;
  if (nameInp && name) nameInp.value = name;
  showToast(t("brickognize.appliedToast", { name: name || code }));
}

function renderSubstitutesListHtml(missingItem) {
  const candidates = Array.isArray(missingItem?.substitute_suggestions) ? missingItem.substitute_suggestions : [];
  if (!candidates.length) {
    return `<p class="muted">${esc(t("missing.noSubstitutesFound"))}</p>`;
  }
  return `<ul class="substitute-list">
    ${candidates
      .map(
        (c) => `
        <li class="substitute-item">
          <div class="substitute-item-main">
            <div class="substitute-item-top">
              <strong>${esc(c.part_name)}</strong>
              <span class="pill pill-neutral">${esc(tVal(c.brand))}</span>
              ${c.cross_brand ? `<span class="pill pill-info">${esc(t("missing.crossBrandBadge"))}</span>` : ""}
              <span class="pill pill-neutral">${esc(tVal(c.compatibility_system || COMPAT_DEFAULT))}</span>
            </div>
            <div class="cell-sub">
              <code>${esc(c.part_id)}</code>${c.part_code ? ` · <code>${esc(c.part_code)}</code>` : ""}
              · ${colorDisplay(c.color_family, c.color)}
              · <strong>${esc(c.on_hand_quantity)}</strong> ${esc(t("common.pcs_suffix"))}
              · ${esc(c.storage_location || "-")}
            </div>
          </div>
          <div class="actions-cell">
            <button type="button" class="btn btn-secondary btn-sm" data-action="detail-part" data-id="${esc(c.part_id)}">${esc(t("actions.detail"))}</button>
          </div>
        </li>`
      )
      .join("")}
  </ul>`;
}

export function openSubstitutesModal(missingId) {
  const m = state.missing.find((x) => x.missing_id === missingId);
  if (!m) return;
  const subCount = Array.isArray(m.substitute_suggestions) ? m.substitute_suggestions.length : 0;
  openModal(
    t("missing.substitutesModalTitle", { id: m.missing_id }),
    `<div class="info-box">
       <div><strong>${esc(m.part_name)}</strong> (${esc(tVal(m.brand))}${m.part_code ? ` · ${esc(m.part_code)}` : ""})</div>
       <div class="cell-sub">${colorDisplay(m.color_family, m.color)} · ${esc(tVal(m.compatibility_system || COMPAT_DEFAULT))} · <strong>${esc(m.missing_quantity)}</strong> ${esc(t("common.pcs_suffix"))}</div>
     </div>
     <div class="detail-section">
       <h4>${esc(t("missing.substitutesListTitle", { count: subCount }))}</h4>
       ${renderSubstitutesListHtml(m)}
     </div>
     <div class="form-actions">
       ${
         can("manage_inventory") && m.procurement_status !== "Substituted with Spare" && subCount > 0
           ? `<button type="button" class="btn btn-primary" data-action="mark-substituted-missing" data-id="${esc(m.missing_id)}">${esc(t("missing.markSubstitutedBtn"))}</button>`
           : ""
       }
       <button type="button" class="btn btn-secondary" data-action="close-modal">${esc(t("actions.close"))}</button>
     </div>`
  );
}

function formatLocationLabel(loc) {
  if (!loc) return "";
  const code = String(loc.code || "").trim();
  const name = String(loc.name || "").trim();
  return name ? `${code} \u2014 ${name}` : code;
}

function renderLocationFieldsHtml(existing, prefix, storageLabel, storagePlaceholder = "") {
  const locations = Array.isArray(state.locations) ? state.locations : [];
  const selectedId = existing?.location_id != null && existing?.location_id !== "" ? Number(existing.location_id) : null;
  const matchedLoc = selectedId ? locations.find((l) => Number(l.id) === selectedId) : null;
  const optionsHtml = `<option value="">${esc(t("locations.manualOption"))}</option>` +
    locations
      .map(
        (loc) =>
          `<option value="${esc(loc.id)}" ${matchedLoc && Number(loc.id) === Number(matchedLoc.id) ? "selected" : ""}>${esc(formatLocationLabel(loc))}</option>`
      )
      .join("");
  const storageValue = matchedLoc ? formatLocationLabel(matchedLoc) : (existing?.storage_location || "");
  const placeholderAttr = storagePlaceholder ? ` placeholder="${esc(storagePlaceholder)}"` : "";
  return `
        <div class="form-field">
          <label for="${esc(prefix)}-location-id">${esc(storageLabel)}</label>
          <select name="location_id" id="${esc(prefix)}-location-id">${optionsHtml}</select>
        </div>
        <div class="form-field${matchedLoc ? " hidden" : ""}" id="${esc(prefix)}-manual-storage-wrap">
          <label for="${esc(prefix)}-storage-input">${esc(t("locations.manualOption"))}</label>
          <input name="storage_location" id="${esc(prefix)}-storage-input" value="${esc(storageValue)}"${placeholderAttr} ${matchedLoc ? "readonly" : ""} />
        </div>`;
}

function bindLocationSync(prefix) {
  const locSel = document.getElementById(`${prefix}-location-id`);
  const storageInp = document.getElementById(`${prefix}-storage-input`);
  const manualWrap = document.getElementById(`${prefix}-manual-storage-wrap`);
  if (!locSel || !storageInp) return;
  const sync = () => {
    const rawId = locSel.value;
    if (!rawId) {
      storageInp.readOnly = false;
      if (manualWrap) manualWrap.classList.remove("hidden");
      return;
    }
    const loc = (Array.isArray(state.locations) ? state.locations : []).find(
      (item) => Number(item.id) === Number(rawId)
    );
    if (loc) {
      storageInp.value = formatLocationLabel(loc);
      storageInp.readOnly = true;
      if (manualWrap) manualWrap.classList.add("hidden");
    } else {
      storageInp.readOnly = false;
      if (manualWrap) manualWrap.classList.remove("hidden");
    }
  };
  locSel.addEventListener("change", sync);
  sync();
}

function findBrandMismatch(partBrand, setCode) {
  const cleanCode = String(setCode || "").trim();
  const cleanPartBrand = String(partBrand || "").trim();
  if (!cleanCode || cleanCode === "-" || cleanCode === "UNKNOWN" || !cleanPartBrand) {
    return null;
  }
  const linkedSet = state.sets.find((s) => String(s.set_code || "").trim() === cleanCode);
  const setBrand = String(linkedSet?.brand || "").trim();
  if (!linkedSet || !setBrand) return null;
  if (cleanPartBrand.toLowerCase() === setBrand.toLowerCase()) return null;
  return { partBrand: cleanPartBrand, setBrand, setCode: linkedSet.set_code };
}

export function openPartModal(partId = null) {
  const existing = partId ? state.parts.find((p) => p.part_id === partId) : null;
  const existingSetCode = existing?.linked_set_code && existing.linked_set_code !== "-" ? existing.linked_set_code : "";
  const activeSetCodes = new Set(state.sets.map((s) => s.set_code));

  let setSelectOptions = `<option value="">${esc(t("parts.select_set_placeholder"))}</option>` +
    state.sets
      .map(
        (s) =>
          `<option value="${esc(s.set_code)}" ${s.set_code === existingSetCode ? "selected" : ""}>${esc(s.set_code)} — ${esc(s.set_name)} (${esc(tVal(s.brand))})</option>`
      )
      .join("");
  if (existingSetCode && !activeSetCodes.has(existingSetCode)) {
    setSelectOptions += `<option value="${esc(existingSetCode)}" selected>${esc(t("parts.archived_set_option", { code: existingSetCode }))}</option>`;
  }

  const noSetsHint = state.sets.length === 0 && !existingSetCode
    ? `<small class="field-hint">${esc(t("parts.no_sets_available"))}</small>`
    : "";

  openModal(
    existing ? t("modals.edit_part", { id: existing.part_id }) : t("modals.new_part"),
    `<form id="part-form">
      <div class="form-grid">
        <div class="form-field">
          <label>${esc(t("parts.field_record_id_auto"))}</label>
          <input name="part_id" value="${esc(existing?.part_id || "")}" ${existing ? "readonly" : ""} placeholder="${esc(t("parts.placeholder_record_id"))}" />
        </div>
        <div class="form-field">
          <label>${esc(t("parts.field_brand"))}</label>
          <select name="brand">${selectOptions(lookupValues("Brands"), existing?.brand || "LEGO")}</select>
        </div>
        <div class="form-field">
          <label>${esc(t("parts.field_part_code"))}</label>
          <div class="input-with-btn">
            <input name="part_code" value="${esc(existing?.part_code || "")}" placeholder="${esc(t("parts.placeholder_part_code"))}" />
            ${
              isCatalogLookupEnabled()
                ? `<button type="button" class="btn btn-secondary btn-sm" data-action="catalog-lookup" data-type="part">${esc(t("integrations.lookupBtnShort"))}</button>`
                : ""
            }
          </div>
        </div>
        <div class="form-field">
          <label>${esc(t("parts.field_part_name"))} *</label>
          <input name="part_name" required value="${esc(existing?.part_name || "")}" placeholder="${esc(t("parts.placeholder_part_name"))}" />
        </div>
        <div class="form-field full">
          <label>${esc(t("parts.field_barcode"))}</label>
          <div class="input-with-btn">
            <input name="barcode" value="${esc(existing?.barcode || "")}" placeholder="${esc(t("parts.placeholder_barcode"))}" />
            <button type="button" class="btn btn-secondary btn-sm" data-action="generate-form-barcode" data-scope="parts">${esc(t("actions.generate_barcode"))}</button>
          </div>
        </div>
        ${renderColorPickerHtml(existing?.color_family, existing?.color)}
        <div class="form-field">
          <label>${esc(t("parts.field_compatibility"))}</label>
          <select name="compatibility_system">${selectOptions(lookupValues("Compatibility System"), existing?.compatibility_system || COMPAT_DEFAULT)}</select>
        </div>
        <div class="form-field">
          <label>${esc(t("parts.field_category"))}</label>
          <select name="category">${selectOptions(lookupValues("Categories"), existing?.category || "Brick")}</select>
        </div>
        <div class="form-field full">
          <label>${esc(t("parts.field_set_connection"))}</label>
          <select name="set_connection" id="part-set-conn">${selectOptions(lookupValues("Set Connection"), existing?.set_connection || "Loose / Single Part")}</select>
        </div>
        <div class="form-field full" id="part-set-code-wrap">
          <label>${esc(t("parts.field_linked_set"))} *</label>
          <select name="linked_set_code" id="part-set-code">${setSelectOptions}</select>
          ${noSetsHint}
          <div id="part-brand-mismatch-warn" class="info-box warn-box full hidden"></div>
        </div>
        <div class="form-field">
          <label>${esc(t("parts.field_current_qty"))} *</label>
          <input type="number" min="0" name="quantity" required value="${esc(existing?.quantity ?? 1)}" />
        </div>
        <div class="form-field">
          <label>${esc(t("parts.field_target_qty"))}</label>
          <input type="number" min="0" name="target_quantity" value="${existing?.target_quantity ?? ""}" placeholder="${esc(t("parts.placeholder_optional"))}" />
        </div>
        ${renderLocationFieldsHtml(existing, "part", t("parts.field_storage"), t("parts.placeholder_storage"))}
        <div class="form-field full">
          <label>${esc(t("parts.field_condition"))}</label>
          <select name="condition">${selectOptions(lookupValues("Condition"), existing?.condition || "Good")}</select>
        </div>
        <div class="form-field full">
          <label>${esc(t("parts.field_notes"))}</label>
          <textarea name="notes" rows="2">${esc(existing?.notes || "")}</textarea>
        </div>
        ${renderPhotoFieldHtml(existing?.photo_url, t("photos.part_photo_label"))}
        ${renderBrickognizeBoxHtml("part")}
        ${renderSourceSectionHtml(existing)}
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-secondary" data-action="close-modal">${esc(t("actions.cancel"))}</button>
        <button type="submit" class="btn btn-primary">${esc(t("actions.save"))}</button>
      </div>
    </form>`
  );

  bindPhotoUploader(
    "modal-photo",
    existing?.photo_id,
    existing?.photo_url,
    (st) => { uiState.activePhotoState = st; },
    () => uiState.activePhotoState
  );
  initColorPicker();
  initSourceSection(existing);
  bindLocationSync("part");

  const connSel = document.getElementById("part-set-conn");
  const codeWrap = document.getElementById("part-set-code-wrap");
  const codeSel = document.getElementById("part-set-code");
  const partForm = document.getElementById("part-form");
  const partBrandSel = partForm.querySelector('select[name="brand"]');
  const partMismatchEl = document.getElementById("part-brand-mismatch-warn");
  const syncPartBrandWarn = () => {
    if (!partMismatchEl) return;
    const isSet = connSel.value === "Belongs to Set";
    const m = isSet ? findBrandMismatch(partBrandSel?.value, codeSel.value) : null;
    if (m) {
      partMismatchEl.textContent = t("parts.brandMismatchWarn", {
        partBrand: tVal(m.partBrand),
        setBrand: tVal(m.setBrand),
        setCode: m.setCode,
      });
      partMismatchEl.classList.remove("hidden");
    } else {
      partMismatchEl.textContent = "";
      partMismatchEl.classList.add("hidden");
    }
  };
  const syncCodeState = () => {
    const isSet = connSel.value === "Belongs to Set";
    codeWrap.classList.toggle("hidden", !isSet);
    codeSel.disabled = !isSet;
    codeSel.required = isSet;
    if (!isSet) codeSel.value = "";
    syncPartBrandWarn();
  };
  connSel.addEventListener("change", syncCodeState);
  codeSel.addEventListener("change", syncPartBrandWarn);
  if (partBrandSel) partBrandSel.addEventListener("change", syncPartBrandWarn);
  syncCodeState();

  partForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const submitBtn = e.target.querySelector('button[type="submit"]');
    if (submitBtn) submitBtn.disabled = true;
    const payload = Object.fromEntries(new FormData(e.target).entries());
    payload.location_id = payload.location_id ? Number(payload.location_id) : "";
    if (connSel.value !== "Belongs to Set") payload.linked_set_code = "-";
    if (connSel.value === "Belongs to Set") {
      const m = findBrandMismatch(payload.brand, payload.linked_set_code);
      if (
        m &&
        !confirm(
          t("parts.brandMismatchConfirm", {
            partBrand: tVal(m.partBrand),
            setBrand: tVal(m.setBrand),
            setCode: m.setCode,
          })
        )
      ) {
        if (submitBtn) submitBtn.disabled = false;
        return;
      }
    }
    const baseCurr = getActiveBaseCurrency();
    if (payload.source_type !== "Purchase") {
      payload.purchase_price = "";
      payload.purchase_exchange_rate = "";
      payload.purchase_rate_base = "";
    } else if (String(payload.currency || baseCurr).trim().toUpperCase() === baseCurr || !String(payload.purchase_exchange_rate || "").trim()) {
      payload.purchase_exchange_rate = "";
      payload.purchase_rate_base = "";
    } else if (!String(payload.purchase_rate_base || "").trim()) {
      payload.purchase_rate_base = baseCurr;
    }
    if (payload.source_type !== "Trade") {
      payload.trade_given_description = "";
      payload.trade_removal_id = "";
    }
    try {
      payload.photo_id = await resolveUploadedPhotoId(uiState.activePhotoState, existing?.photo_id);
      if (can("view_prices_invoices")) {
        payload.receipt_photo_id = await resolveUploadedPhotoId(uiState.activeReceiptPhotoState, existing?.receipt_photo_id);
      }
      if (existing) {
        await api(`/api/parts/${encodeURIComponent(existing.part_id)}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        showToast(t("toast.part_updated"));
      } else {
        await api("/api/parts", { method: "POST", body: JSON.stringify(payload) });
        showToast(t("toast.part_added"));
      }
      closeModal();
      await loadAll();
    } catch (err) {
      showToast(err.message, true);
    } finally {
      if (submitBtn) submitBtn.disabled = false;
    }
  });
}

export function openSetModal(setCode = null) {
  const existing = setCode ? state.sets.find((s) => s.set_code === setCode) : null;
  openModal(
    existing ? t("modals.edit_set", { code: existing.set_code }) : t("modals.new_set"),
    `<form id="set-form">
      <div class="form-grid">
        <div class="form-field">
          <label>${esc(t("sets.field_set_code"))} *</label>
          <div class="input-with-btn">
            <input name="set_code" required value="${esc(existing?.set_code || "")}" ${existing ? "readonly" : ""} placeholder="${esc(t("sets.placeholder_set_code"))}" />
            ${
              isCatalogLookupEnabled()
                ? `<button type="button" class="btn btn-secondary btn-sm" data-action="catalog-lookup" data-type="set">${esc(t("integrations.lookupBtnShort"))}</button>`
                : ""
            }
          </div>
        </div>
        <div class="form-field">
          <label>${esc(t("sets.field_brand"))}</label>
          <select name="brand">${selectOptions(lookupValues("Brands"), existing?.brand || "LEGO")}</select>
        </div>
        <div class="form-field full">
          <label>${esc(t("sets.field_set_name"))} *</label>
          <input name="set_name" required value="${esc(existing?.set_name || "")}" />
        </div>
        <div class="form-field full">
          <label>${esc(t("sets.field_barcode"))}</label>
          <div class="input-with-btn">
            <input name="barcode" value="${esc(existing?.barcode || "")}" placeholder="${esc(t("sets.placeholder_barcode"))}" />
            <button type="button" class="btn btn-secondary btn-sm" data-action="generate-form-barcode" data-scope="sets">${esc(t("actions.generate_barcode"))}</button>
          </div>
        </div>
        <div class="form-field">
          <label>${esc(t("sets.field_compatibility"))}</label>
          <select name="compatibility_system">${selectOptions(lookupValues("Compatibility System"), existing?.compatibility_system || COMPAT_DEFAULT)}</select>
        </div>
        <div class="form-field">
          <label>${esc(t("sets.field_theme"))}</label>
          <input name="theme_series" value="${esc(existing?.theme_series || "")}" />
        </div>
        <div class="form-field">
          <label>${esc(t("sets.field_year"))}</label>
          <input type="number" name="year" value="${existing?.year ?? ""}" />
        </div>
        <div class="form-field">
          <label>${esc(t("sets.field_catalog_parts"))}</label>
          <input type="number" min="0" name="catalog_part_count" value="${existing?.catalog_part_count ?? ""}" />
        </div>
        <div class="form-field">
          <label>${esc(t("sets.field_completeness"))}</label>
          <select name="completeness_status">${selectOptions(lookupValues("Set Completeness"), existing?.completeness_status || "Complete")}</select>
        </div>
        <div class="form-field">
          <label>${esc(t("sets.field_box_manual"))}</label>
          <select name="box_manual">${selectOptions(lookupValues("Box / Manual"), existing?.box_manual || "None")}</select>
        </div>
        <div class="form-field">
          <label for="set-eol-status">${esc(t("sets.eolStatus"))}</label>
          <select id="set-eol-status" name="eol_status">
            ${EOL_STATUS_OPTIONS.map((opt) => `<option value="${esc(opt)}" ${opt === (existing?.eol_status || "") ? "selected" : ""}>${esc(t(`eol.${opt || "none"}`))}</option>`).join("")}
          </select>
        </div>
        ${
          can("view_prices_invoices")
            ? `<div class="form-field">
                 <label for="set-current-value">${esc(t("sets.currentValue"))}</label>
                 <input type="number" step="0.01" min="0" id="set-current-value" name="current_value" value="${existing?.current_value ?? ""}" placeholder="${esc(t("sets.currentValuePlaceholder"))}" />
               </div>`
            : ""
        }
        ${renderLocationFieldsHtml(existing, "set", t("sets.field_storage"))}
        <div class="form-field full">
          <label>${esc(t("sets.field_notes"))}</label>
          <textarea name="notes" rows="2">${esc(existing?.notes || "")}</textarea>
        </div>
        ${renderManualFieldHtml(existing)}
        ${renderPhotoFieldHtml(existing?.photo_url, t("photos.set_photo_label"))}
        ${renderSourceSectionHtml(existing)}
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-secondary" data-action="close-modal">${esc(t("actions.cancel"))}</button>
        <button type="submit" class="btn btn-primary">${esc(t("actions.save"))}</button>
      </div>
    </form>`
  );

  bindPhotoUploader(
    "modal-photo",
    existing?.photo_id,
    existing?.photo_url,
    (st) => { uiState.activePhotoState = st; },
    () => uiState.activePhotoState
  );
  bindManualUploader(existing);
  initSourceSection(existing);
  bindLocationSync("set");

  document.getElementById("set-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const submitBtn = e.target.querySelector('button[type="submit"]');
    if (submitBtn) submitBtn.disabled = true;
    const payload = Object.fromEntries(new FormData(e.target).entries());
    payload.location_id = payload.location_id ? Number(payload.location_id) : "";
    if (!can("view_prices_invoices")) delete payload.current_value;
    const baseCurr = getActiveBaseCurrency();
    if (payload.source_type !== "Purchase") {
      payload.purchase_price = "";
      payload.purchase_exchange_rate = "";
      payload.purchase_rate_base = "";
    } else if (String(payload.currency || baseCurr).trim().toUpperCase() === baseCurr || !String(payload.purchase_exchange_rate || "").trim()) {
      payload.purchase_exchange_rate = "";
      payload.purchase_rate_base = "";
    } else if (!String(payload.purchase_rate_base || "").trim()) {
      payload.purchase_rate_base = baseCurr;
    }
    if (payload.source_type !== "Trade") {
      payload.trade_given_description = "";
      payload.trade_removal_id = "";
    }
    try {
      payload.photo_id = await resolveUploadedPhotoId(uiState.activePhotoState, existing?.photo_id);
      if (can("view_prices_invoices")) {
        payload.receipt_photo_id = await resolveUploadedPhotoId(uiState.activeReceiptPhotoState, existing?.receipt_photo_id);
      }
      payload.manual_pdf_id = await resolveUploadedManualId(uiState.activeManualState, existing?.manual_pdf_id);
      if (existing) {
        await api(`/api/sets/${encodeURIComponent(existing.set_code)}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        showToast(t("toast.set_updated"));
      } else {
        await api("/api/sets", { method: "POST", body: JSON.stringify(payload) });
        showToast(t("toast.set_added"));
      }
      closeModal();
      await loadAll();
    } catch (err) {
      showToast(err.message, true);
    } finally {
      if (submitBtn) submitBtn.disabled = false;
    }
  });
}

export function openMissingModal(missingId = null) {
  const existing = missingId ? state.missing.find((m) => m.missing_id === missingId) : null;
  const curSetCode = existing?.related_set_code || "UNKNOWN";
  const activeSetCodes = new Set(state.sets.map((s) => s.set_code));

  let setSelectOptions = `<option value="UNKNOWN" ${curSetCode === "UNKNOWN" ? "selected" : ""}>${esc(t("missing.unknown_set_option"))}</option>` +
    state.sets
      .map(
        (s) =>
          `<option value="${esc(s.set_code)}" ${s.set_code === curSetCode ? "selected" : ""}>${esc(s.set_code)} — ${esc(s.set_name)} (${esc(tVal(s.brand))})</option>`
      )
      .join("");
  if (curSetCode && curSetCode !== "UNKNOWN" && !activeSetCodes.has(curSetCode)) {
    setSelectOptions += `<option value="${esc(curSetCode)}" selected>${esc(t("parts.archived_set_option", { code: curSetCode }))}</option>`;
  }

  openModal(
    existing ? t("modals.edit_missing", { id: existing.missing_id }) : t("modals.new_missing"),
    `<form id="missing-form">
      <div class="form-grid">
        <div class="form-field">
          <label>${esc(t("missing.field_missing_id_auto"))}</label>
          <input name="missing_id" value="${esc(existing?.missing_id || "")}" ${existing ? "readonly" : ""} placeholder="${esc(t("missing.placeholder_missing_id"))}" />
        </div>
        <div class="form-field">
          <label>${esc(t("missing.field_related_set"))}</label>
          <select name="related_set_code">${setSelectOptions}</select>
        </div>
        <div class="form-field">
          <label>${esc(t("missing.field_brand"))}</label>
          <select name="brand">${selectOptions(lookupValues("Brands"), existing?.brand || "LEGO")}</select>
        </div>
        <div id="missing-brand-mismatch-warn" class="info-box warn-box full hidden"></div>
        <div class="form-field">
          <label>${esc(t("missing.field_compatibility"))}</label>
          <select name="compatibility_system">${selectOptions(lookupValues("Compatibility System"), existing?.compatibility_system || COMPAT_DEFAULT)}</select>
        </div>
        <div class="form-field">
          <label>${esc(t("missing.field_part_code"))}</label>
          <input name="part_code" value="${esc(existing?.part_code || "")}" />
        </div>
        <div class="form-field">
          <label>${esc(t("missing.field_part_name"))} *</label>
          <input name="part_name" required value="${esc(existing?.part_name || "")}" />
        </div>
        ${renderColorPickerHtml(existing?.color_family, existing?.color)}
        <div class="form-field">
          <label>${esc(t("missing.field_missing_qty"))} *</label>
          <input type="number" min="1" required name="missing_quantity" value="${esc(existing?.missing_quantity ?? 1)}" />
        </div>
        <div class="form-field">
          <label>${esc(t("missing.field_procurement"))}</label>
          <select name="procurement_status">${selectOptions(lookupValues("Procurement Status"), existing?.procurement_status || "Missing / Searching")}</select>
        </div>
        <div class="form-field">
          <label>${esc(t("missing.field_priority"))}</label>
          <select name="priority">${selectOptions(lookupValues("Priority"), existing?.priority || "Medium")}</select>
        </div>
        <div class="form-field">
          <label>${esc(t("missing.field_found_date"))}</label>
          <input type="date" name="detected_date" value="${esc(existing?.detected_date || todayISO())}" />
        </div>
        <div class="form-field full">
          <label>${esc(t("missing.field_notes"))}</label>
          <textarea name="notes" rows="2">${esc(existing?.notes || "")}</textarea>
        </div>
        ${renderBrickognizeBoxHtml("missing")}
      </div>
      ${
        existing && Array.isArray(existing.substitute_suggestions) && existing.substitute_suggestions.length
          ? `<div class="detail-section"><h4>${esc(t("missing.substitutesListTitle", { count: existing.substitute_suggestions.length }))}</h4>${renderSubstitutesListHtml(existing)}</div>`
          : ""
      }
      ${existing ? renderDeepLinksSection("part", existing.part_code, existing.part_name) : ""}
      <div class="form-actions">
        <button type="button" class="btn btn-secondary" data-action="close-modal">${esc(t("actions.cancel"))}</button>
        <button type="submit" class="btn btn-primary">${esc(t("actions.save"))}</button>
      </div>
    </form>`
  );

  initColorPicker();
  bindMissingBrickognizePicker();

  const missingForm = document.getElementById("missing-form");
  const missingSetSel = missingForm.querySelector('select[name="related_set_code"]');
  const missingBrandSel = missingForm.querySelector('select[name="brand"]');
  const missingMismatchEl = document.getElementById("missing-brand-mismatch-warn");
  const syncMissingBrandWarn = () => {
    if (!missingMismatchEl) return;
    const m = findBrandMismatch(missingBrandSel?.value, missingSetSel?.value);
    if (m) {
      missingMismatchEl.textContent = t("parts.brandMismatchWarn", {
        partBrand: tVal(m.partBrand),
        setBrand: tVal(m.setBrand),
        setCode: m.setCode,
      });
      missingMismatchEl.classList.remove("hidden");
    } else {
      missingMismatchEl.textContent = "";
      missingMismatchEl.classList.add("hidden");
    }
  };
  if (missingSetSel) missingSetSel.addEventListener("change", syncMissingBrandWarn);
  if (missingBrandSel) missingBrandSel.addEventListener("change", syncMissingBrandWarn);
  syncMissingBrandWarn();

  missingForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = Object.fromEntries(new FormData(e.target).entries());
    const m = findBrandMismatch(payload.brand, payload.related_set_code);
    if (
      m &&
      !confirm(
        t("parts.brandMismatchConfirm", {
          partBrand: tVal(m.partBrand),
          setBrand: tVal(m.setBrand),
          setCode: m.setCode,
        })
      )
    ) {
      return;
    }
    try {
      if (existing) {
        await api(`/api/missing/${encodeURIComponent(existing.missing_id)}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        showToast(t("toast.missing_updated"));
      } else {
        await api("/api/missing", { method: "POST", body: JSON.stringify(payload) });
        showToast(t("toast.missing_added"));
      }
      closeModal();
      await loadAll();
    } catch (err) {
      showToast(err.message, true);
    }
  });
}

function renderSourceDetailSection(item, title) {
  const canViewPrices = can("view_prices_invoices");
  const hasPrice =
    canViewPrices &&
    item.purchase_price !== null &&
    item.purchase_price !== undefined &&
    item.purchase_price !== "";
  const hasReceipt = canViewPrices && Boolean(item.receipt_photo_url);
  const hasSource =
    item.source_type ||
    item.source_date ||
    item.source_person_place ||
    hasPrice ||
    hasReceipt ||
    item.source_note ||
    item.trade_given_description ||
    item.trade_removal_id;
  if (!hasSource) {
    return `<div class="detail-section"><h4>${esc(t("modals.section_source"))}</h4><p class="muted">${esc(t("source.no_source_info"))}</p></div>`;
  }
  const receiptHtml = hasReceipt
    ? `<div class="detail-receipt-wrap">
         <button type="button" class="photo-modal-preview-btn" data-action="preview-photo" data-src="${esc(item.receipt_photo_url)}" data-title="${esc(t("photos.receipt_title", { title }))}" title="${esc(t("photos.click_to_zoom"))}">
           <img src="${esc(item.receipt_photo_url)}" alt="${esc(t("common.receipt_badge"))}" class="photo-modal-preview" loading="lazy" />
         </button>
         <span class="muted">${esc(t("source.receipt_zoom_hint"))}</span>
       </div>`
    : "";
  const tradeRow = item.trade_given_description || item.trade_removal_id
    ? `<div class="full"><span class="muted">${esc(t("trade.givenInTrade"))}:</span> <strong>${esc(item.trade_given_description || "-")}</strong>${item.trade_removal_id ? ` <span class="pill pill-info">${esc(t("trade.linkedBadge", { id: `#${item.trade_removal_id}` }))}</span>` : ""}</div>`
    : "";

  const baseCurr = getActiveBaseCurrency();
  const itemCurr = String(item.currency || baseCurr).trim().toUpperCase();
  const recBase = String(item.purchase_rate_base || baseCurr).trim().toUpperCase();
  const priceNum = Number(item.purchase_price);
  const rateNum = Number(item.purchase_exchange_rate);
  let dualValueHtml = "";
  if (canViewPrices && item.source_type === "Purchase" && priceNum > 0 && rateNum > 0 && recBase !== itemCurr) {
    const recBaseVal = priceNum * rateNum;
    dualValueHtml += `<div class="cell-sub">${esc(t("source.recorded_base_value", { value: formatPrice(recBaseVal, recBase) }))}</div>`;
    const curRate = Number(state.portfolio?.rates_meta?.rates?.[itemCurr]);
    if (recBase === baseCurr && Number.isFinite(curRate) && curRate > 0) {
      const curBaseVal = priceNum / curRate;
      dualValueHtml += `<div class="cell-sub">${esc(t("source.current_base_value", { value: formatPrice(curBaseVal, baseCurr) }))}</div>`;
    }
  }

  return `
    <div class="detail-section">
      <h4>${esc(t("modals.section_source"))}</h4>
      <div class="detail-grid">
        <div><span class="muted">${esc(t("source.field_type"))}:</span> <strong>${esc(item.source_type ? tVal(item.source_type) : "-")}</strong></div>
        <div><span class="muted">${esc(t("source.field_date"))}:</span> ${esc(item.source_date || "-")}</div>
        <div><span class="muted">${esc(sourcePersonLabel(item.source_type))}:</span> ${esc(item.source_person_place || "-")}</div>
        ${canViewPrices && item.source_type === "Purchase" ? `<div><span class="muted">${esc(t("source.field_price"))}:</span> <strong>${esc(formatPrice(item.purchase_price, item.currency))}</strong>${dualValueHtml}</div>` : ""}
        ${tradeRow}
        ${item.source_note ? `<div class="full"><span class="muted">${esc(t("source.field_note"))}:</span> ${esc(item.source_note)}</div>` : ""}
      </div>
      ${receiptHtml}
    </div>`;
}

function renderLoansDetailSection(loans) {
  const activeLoans = (loans || []).filter((l) => l.status === "On Loan");
  if (!activeLoans.length) {
    return `<div class="detail-section"><h4>${esc(t("modals.section_loans_count", { count: 0 }))}</h4><p class="muted">${esc(t("loans.no_active_loans"))}</p></div>`;
  }
  const canManageLoans = can("manage_loans");
  const itemsHtml = activeLoans
    .map(
      (l) => `
      <li class="detail-list-row">
        <div>
          <strong>${esc(l.recipient_or_location)}</strong> (${esc(tVal(l.loan_type))}) · <strong>${esc(l.quantity)}</strong> ${esc(t("common.pcs_suffix"))}
          <div class="cell-sub">${esc(t("loans.given_prefix"))}: ${esc(l.loan_date || "-")}${l.expected_return_date ? ` · ${esc(t("loans.expected_prefix"))}: ${esc(l.expected_return_date)}` : ""}${l.contact ? ` · ${esc(l.contact)}` : ""}</div>
        </div>
        <div class="actions-cell">
          ${
            l.expected_return_date
              ? `<button type="button" class="btn btn-secondary btn-sm" data-action="download-loan-ics" data-id="${esc(l.id)}" title="${esc(t("calendar.downloadIcsTitle"))}">${esc(t("calendar.downloadIcsBtn"))}</button>`
              : ""
          }
          ${canManageLoans ? `<button type="button" class="btn btn-primary btn-sm" data-action="return-loan" data-id="${esc(l.id)}">${esc(t("actions.return_loan"))}</button>` : ""}
        </div>
      </li>`
    )
    .join("");
  return `<div class="detail-section"><h4>${esc(t("modals.section_loans_count", { count: activeLoans.length }))}</h4><ul class="detail-list">${itemsHtml}</ul></div>`;
}

function renderRemovalsDetailSection(removals) {
  if (!removals || !removals.length) return "";
  const canViewPrices = can("view_prices_invoices");
  const itemsHtml = removals
    .map((r) => {
      const hasSalePrice = canViewPrices && r.reason === "Sold" && r.sale_price !== null && r.sale_price !== undefined && r.sale_price !== "";
      const saleBadge = hasSalePrice
        ? ` <span class="pill pill-success">${esc(formatPrice(r.sale_price, r.currency))}</span>`
        : "";
      const tradeHtml = r.reason === "Traded" && (r.trade_received_description || r.linked_item_id)
        ? ` <span class="pill pill-info">${esc(t("trade.summaryArrow", { out: r.item_name || r.item_id, in: r.trade_received_description || r.linked_item_id }))}</span>${
            r.linked_item_type && r.linked_item_id
              ? ` <button type="button" class="btn btn-secondary btn-sm" data-action="${r.linked_item_type === "set" ? "detail-set" : "detail-part"}" data-id="${esc(r.linked_item_id)}">${esc(t("actions.view_linked_item"))} (${esc(r.linked_item_id)})</button>`
              : ""
          }`
        : "";
      return `
      <li>
        <strong>${esc(tVal(r.reason))}</strong>${saleBadge}${tradeHtml} · ${esc(r.quantity)} ${esc(t("common.pcs_suffix"))} · ${esc(r.removal_date || "-")}
        ${r.related_person_place ? ` (${esc(r.related_person_place)})` : ""}
        ${r.is_restored ? ` <span class="pill pill-success">${esc(t("common.restored_badge"))}</span>` : ""}
        ${r.notes ? `<div class="cell-sub">${esc(r.notes)}</div>` : ""}
      </li>`;
    })
    .join("");
  return `<div class="detail-section"><h4>${esc(t("modals.section_removals", { count: removals.length }))}</h4><ul>${itemsHtml}</ul></div>`;
}

export async function openPartDetail(partId) {
  try {
    const data = await api(`/api/parts/${encodeURIComponent(partId)}`);
    const p = data.part;
    uiState.activeDetailContext = { type: "part", id: partId };

    const photoHtml = p.photo_url
      ? `<div class="set-detail-photo-wrap">
           <button type="button" class="photo-detail-btn" data-action="preview-photo" data-src="${esc(p.photo_url)}" data-title="${esc(`${p.part_id} — ${p.part_name}`)}" title="${esc(t("photos.view_full_size"))}">
             <img src="${esc(p.photo_url)}" alt="${esc(p.part_name)}" class="set-detail-photo" loading="lazy" />
           </button>
         </div>`
      : "";

    const onHand = p.on_hand_quantity ?? Math.max(0, Number(p.quantity || 0) - Number(p.loaned_quantity || 0));
    const onLoanInline = p.loaned_quantity > 0
      ? ` <span class="muted">(${esc(t("parts.on_loan_inline", { qty: p.loaned_quantity }))})</span>`
      : "";
    const hasDistinctTarget =
      p.target_quantity !== null &&
      p.target_quantity !== undefined &&
      Number(p.target_quantity) !== Number(p.quantity);
    const totalCellHtml = hasDistinctTarget
      ? `<div><span class="muted">${esc(t("parts.field_total_target"))}:</span> <strong>${esc(p.quantity)}</strong> / ${esc(p.target_quantity)}</div>`
      : `<div><span class="muted">${esc(t("parts.field_total_qty"))}:</span> <strong>${esc(p.quantity)}</strong></div>`;

    openModal(
      t("modals.part_detail", { id: `${p.part_id} (${p.part_name})` }),
      `${photoHtml}
       <div class="detail-grid">
         <div><span class="muted">${esc(t("parts.field_brand"))}:</span> <strong>${esc(tVal(p.brand))}</strong></div>
         <div><span class="muted">${esc(t("parts.field_compatibility"))}:</span> ${esc(tVal(p.compatibility_system || COMPAT_DEFAULT))}</div>
         <div><span class="muted">${esc(t("parts.field_part_code"))}:</span> <code>${esc(p.part_code || "-")}</code></div>
         <div><span class="muted">${esc(t("parts.field_barcode"))}:</span> <code>${esc(p.barcode || "-")}</code></div>
         <div><span class="muted">${esc(t("parts.field_color"))}:</span> ${colorDisplay(p.color_family, p.color)}</div>
         <div><span class="muted">${esc(t("parts.field_category"))}:</span> ${esc(p.category ? tVal(p.category) : "-")}</div>
         <div><span class="muted">${esc(t("parts.field_set_connection"))}:</span> ${statusPill(p.set_connection)}</div>
         <div><span class="muted">${esc(t("parts.field_linked_set"))}:</span> ${esc(p.linked_set_code || "-")}${p.linked_set_name ? ` (${esc(p.linked_set_name)})` : ""}</div>
         <div><span class="muted">${esc(t("parts.field_on_hand"))}:</span> <strong>${esc(onHand)}</strong>${onLoanInline}</div>
         ${totalCellHtml}
         <div><span class="muted">${esc(t("parts.field_storage"))}:</span> ${esc(p.storage_location || "-")}</div>
         <div><span class="muted">${esc(t("parts.field_condition"))}:</span> ${statusPill(p.condition)}</div>
         ${p.notes ? `<div class="full"><span class="muted">${esc(t("parts.field_notes"))}:</span> ${esc(p.notes)}</div>` : ""}
       </div>
       ${renderSourceDetailSection(p, `${p.part_id} — ${p.part_name}`)}
       ${renderLoansDetailSection(data.loans)}
       ${renderRemovalsDetailSection(data.removals)}
       ${renderDeepLinksSection("part", p.part_code, p.part_name)}
       <div class="form-actions">
         ${
           can("print_labels") && state.settings?.print_labels_enabled
             ? `<button type="button" class="btn btn-secondary" data-action="print-single-label" data-type="part" data-id="${esc(p.part_id)}">${esc(t("integrations.printLabel"))}</button>`
             : ""
         }
         ${can("manage_inventory") ? `<button type="button" class="btn btn-secondary" data-action="edit-part" data-id="${esc(p.part_id)}">${esc(t("actions.edit"))}</button>` : ""}
         ${can("manage_loans") ? `<button type="button" class="btn btn-secondary" data-action="loan-part" data-id="${esc(p.part_id)}">${esc(t("modals.tab_loan"))}</button>` : ""}
         ${can("manage_inventory") || can("manage_loans") ? `<button type="button" class="btn btn-danger" data-action="open-action-part" data-id="${esc(p.part_id)}">${esc(t("actions.remove_or_loan"))}</button>` : ""}
         <button type="button" class="btn btn-secondary" data-action="close-modal">${esc(t("actions.close"))}</button>
       </div>`
    );
  } catch (err) {
    showToast(err.message, true);
  }
}

export async function openSetDetail(setCode) {
  try {
    const data = await api(`/api/sets/${encodeURIComponent(setCode)}`);
    const s = data.set;
    uiState.activeDetailContext = { type: "set", id: setCode };

    const setPhotoHtml = s.photo_url
      ? `<div class="set-detail-photo-wrap">
           <button type="button" class="photo-detail-btn" data-action="preview-photo" data-src="${esc(s.photo_url)}" data-title="${esc(`${s.set_code} — ${s.set_name}`)}" title="${esc(t("photos.view_full_size"))}">
             <img src="${esc(s.photo_url)}" alt="${esc(s.set_name)}" class="set-detail-photo" loading="lazy" />
           </button>
         </div>`
      : "";
    const partsHtml = data.parts.length
      ? data.parts
          .map(
            (p) =>
              `<li><strong>${esc(p.part_id)}</strong> — ${esc(p.part_name)} (${colorDisplay(p.color_family, p.color)}) · <strong>${esc(p.quantity)}</strong> ${esc(t("common.pcs_suffix"))} [${esc(p.storage_location || "-")}]</li>`
          )
          .join("")
      : `<li class="muted">${esc(t("modals.no_linked_parts"))}</li>`;
    const missingHtml = data.missing_parts.length
      ? data.missing_parts
          .map(
            (m) =>
              `<li><strong>${esc(m.missing_id)}</strong> — ${esc(m.part_name)} (${colorDisplay(m.color_family, m.color)}) · <strong>${esc(m.missing_quantity)}</strong> ${esc(t("common.pcs_suffix"))} · ${statusPill(m.procurement_status)}</li>`
          )
          .join("")
      : `<li class="muted">${esc(t("modals.no_linked_missing"))}</li>`;

    openModal(
      t("modals.set_detail", { code: `${s.set_code} (${s.set_name})` }),
      `${setPhotoHtml}
       <div class="detail-grid">
         <div><span class="muted">${esc(t("sets.field_brand"))}:</span> <strong>${esc(tVal(s.brand))}</strong></div>
         <div><span class="muted">${esc(t("sets.field_compatibility"))}:</span> ${esc(tVal(s.compatibility_system || COMPAT_DEFAULT))}</div>
         <div><span class="muted">${esc(t("sets.field_barcode"))}:</span> <code>${esc(s.barcode || "-")}</code></div>
         <div><span class="muted">${esc(t("sets.field_theme"))}:</span> ${esc(s.theme_series || "-")} ${s.year ? `(${esc(s.year)})` : ""}</div>
         <div><span class="muted">${esc(t("sets.field_completeness"))}:</span> ${statusPill(s.completeness_status)}</div>
         <div><span class="muted">${esc(t("sets.eolStatus"))}:</span> ${formatEolBadge(s.eol_status, { showNone: true })}</div>
         <div><span class="muted">${esc(t("sets.field_box_manual"))}:</span> ${esc(s.box_manual ? tVal(s.box_manual) : "-")}</div>
         <div><span class="muted">${esc(t("sets.field_recorded_parts"))}:</span> <strong>${esc(s.recorded_part_count)}</strong> / ${esc(s.catalog_part_count ?? "-")}</div>
         <div><span class="muted">${esc(t("sets.field_open_missing"))}:</span> <strong>${esc(s.open_missing_quantity)}</strong></div>
         <div><span class="muted">${esc(t("sets.field_storage"))}:</span> ${esc(s.storage_location || "-")}</div>
         ${
           can("view_prices_invoices")
             ? `<div><span class="muted">${esc(t("sets.currentValue"))}:</span> <strong>${esc(formatPrice(s.current_value, s.currency || "USD"))}</strong></div>
                <div><span class="muted">${esc(t("sets.pricePerPiece"))}:</span> <strong>${esc(formatPrice(s.cost_per_piece, s.currency || "USD"))}</strong></div>
                <div><span class="muted">${esc(t("sets.profitLoss"))}:</span> ${
                  s.profit_loss !== null && s.profit_loss !== undefined && !Number.isNaN(Number(s.profit_loss))
                    ? `<strong class="${Number(s.profit_loss) > 0 ? "pnl-pos" : Number(s.profit_loss) < 0 ? "pnl-neg" : ""}">${esc(`${Number(s.profit_loss) > 0 ? "+" : ""}${formatPrice(s.profit_loss, s.currency || "USD")}${s.profit_loss_pct !== null && s.profit_loss_pct !== undefined && !Number.isNaN(Number(s.profit_loss_pct)) ? ` (${Number(s.profit_loss_pct) > 0 ? "+" : ""}${Number(s.profit_loss_pct).toFixed(1)}%)` : ""}`)}</strong>`
                    : `<span class="muted">-</span>`
                }</div>`
             : ""
         }
         ${s.notes ? `<div class="full"><span class="muted">${esc(t("sets.field_notes"))}:</span> ${esc(s.notes)}</div>` : ""}
       </div>
       ${(() => {
         const safePdfUrl = sanitizeManualUrl(s.manual_pdf_url);
         const safeExtUrl = /^https?:\/\//i.test(String(s.manual_url || "").trim())
           ? String(s.manual_url).trim()
           : "";
         if (!safePdfUrl && !safeExtUrl) return "";
         return `<div class="detail-section">
                <h4>${esc(t("manuals.sectionTitle"))}</h4>
                <div class="deep-links-grid">
                  ${
                    safePdfUrl
                      ? `<a class="btn btn-primary btn-sm" href="${esc(safePdfUrl)}" target="_blank" rel="noopener noreferrer">${esc(t("manuals.openPdfBtn"))}</a>`
                      : ""
                  }
                  ${
                    safeExtUrl
                      ? `<a class="btn btn-secondary btn-sm" href="${esc(safeExtUrl)}" target="_blank" rel="noopener noreferrer">${esc(t("manuals.openExternalUrlBtn"))}</a>`
                      : ""
                  }
                </div>
              </div>`;
       })()}
       ${renderSourceDetailSection(s, `${s.set_code} — ${s.set_name}`)}
       ${renderLoansDetailSection(data.loans)}
       <div class="detail-section">
         <h4>${esc(t("modals.section_linked_parts", { count: data.parts.length }))}</h4>
         <ul>${partsHtml}</ul>
       </div>
       <div class="detail-section">
         <h4>${esc(t("modals.section_linked_missing", { count: data.missing_parts.length }))}</h4>
         <ul>${missingHtml}</ul>
       </div>
       ${renderRemovalsDetailSection(data.removals)}
       ${renderDeepLinksSection("set", s.set_code, s.set_name)}
       <div class="form-actions">
         ${
           can("print_labels") && state.settings?.print_labels_enabled
             ? `<button type="button" class="btn btn-secondary" data-action="print-single-label" data-type="set" data-id="${esc(s.set_code)}">${esc(t("integrations.printLabel"))}</button>`
             : ""
         }
         ${can("manage_inventory") ? `<button type="button" class="btn btn-secondary" data-action="edit-set" data-id="${esc(s.set_code)}">${esc(t("actions.edit"))}</button>` : ""}
         ${can("manage_loans") ? `<button type="button" class="btn btn-secondary" data-action="loan-set" data-id="${esc(s.set_code)}">${esc(t("modals.tab_loan"))}</button>` : ""}
         ${can("manage_inventory") || can("manage_loans") ? `<button type="button" class="btn btn-danger" data-action="open-action-set" data-id="${esc(s.set_code)}">${esc(t("actions.remove_or_loan"))}</button>` : ""}
         <button type="button" class="btn btn-secondary" data-action="close-modal">${esc(t("actions.close"))}</button>
       </div>`
    );
  } catch (err) {
    showToast(err.message, true);
  }
}
