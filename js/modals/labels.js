import { api, loadAll } from "../api.js";
import { buildHybridQrUrl, isValidEan13Input, renderBarcodeSvg, VALID_BARCODE_TYPES } from "../barcode.js";
import { state, t, tVal, uiState } from "../state.js";
import { colorDisplay, esc, openModal, showToast } from "../utils.js";

const FALLBACK_TEMPLATE = {
  id: "tanex_tw2024",
  name: "Tanex TW-2024 (A4 3x8 · 70x37 mm)",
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
  show_border: true,
  barcode_type: "qr",
  show_qr: true,
  qr_size_mm: 16,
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
  custom_text: "",
  is_default: true,
};

function getAvailableTemplates() {
  const list = state.settings?.label_templates;
  return Array.isArray(list) && list.length ? list : [FALLBACK_TEMPLATE];
}

function itemIdOf(scope, item) {
  return scope === "sets" ? item.set_code : item.part_id;
}

function itemNameOf(scope, item) {
  return scope === "sets" ? item.set_name : item.part_name;
}

function itemCodeOf(scope, item) {
  return scope === "sets" ? item.set_code : (item.part_code || item.part_id);
}

function resolveCustomText(rawTemplate, ctx) {
  const txt = String(rawTemplate ?? "").trim();
  if (!txt) return "";
  return txt
    .replaceAll("{code}", ctx.code || "")
    .replaceAll("{id}", ctx.id || "")
    .replaceAll("{name}", ctx.name || "")
    .replaceAll("{brand}", ctx.brand || "")
    .replaceAll("{storage}", ctx.storage || "")
    .replaceAll("{qty}", String(ctx.qty ?? ""));
}

function updateDynamicPrintPageStyle(tpl) {
  let styleEl = document.getElementById("dynamic-label-print-style");
  if (!styleEl) {
    styleEl = document.createElement("style");
    styleEl.id = "dynamic-label-print-style";
    document.head.appendChild(styleEl);
  }
  const pw = tpl.paper_mode === "roll" ? tpl.label_width_mm : tpl.page_width_mm;
  const ph = tpl.paper_mode === "roll" ? tpl.label_height_mm : tpl.page_height_mm;
  styleEl.textContent = `@media print { @page { size: ${Number(pw) || 210}mm ${Number(ph) || 297}mm; margin: 0; } }`;
}

export function resolveTemplateBarcodeType(tpl) {
  const raw = String(tpl?.barcode_type || "").trim().toLowerCase();
  if (VALID_BARCODE_TYPES.includes(raw)) return raw;
  return tpl?.show_qr === false ? "none" : "qr";
}

function buildBarcodeData(barcodeType, { qrPayload, shortCode, storedBarcode }) {
  if (barcodeType === "none") return "";
  if (barcodeType === "qr") return qrPayload;
  if (barcodeType === "ean13") {
    return isValidEan13Input(storedBarcode) ? String(storedBarcode).trim() : "";
  }
  return shortCode || qrPayload;
}

function renderCardMarkup({ topRow, headerRow, photoHtml, title, subLines, barcodeHtml, barcodeType, showBorder }) {
  const borderCls = showBorder ? "" : " no-border";
  const isQr = barcodeType === "qr";
  const is1d = Boolean(barcodeHtml) && !isQr;
  return `
    <div class="print-label-card${borderCls}">
      ${headerRow}
      ${topRow}
      <div class="print-label-main">
        ${photoHtml}
        <div class="print-label-body">
          <div class="print-label-title">${esc(title)}</div>
          ${subLines}
        </div>
        ${barcodeHtml && isQr ? `<div class="print-label-qr">${barcodeHtml}</div>` : ""}
      </div>
      ${is1d ? `<div class="print-label-barcode-1d">${barcodeHtml}</div>` : ""}
    </div>`;
}

function buildBrandHeaderHtml(showHeader) {
  if (!showHeader) return "";
  const brandTitle = (state.branding?.brand_name || "").trim() || t("app.title");
  const logoUrl = (state.branding?.logo_url || "").trim();
  const logoImg = logoUrl ? `<img src="${esc(logoUrl)}" alt="" class="print-label-brand-logo" />` : "";
  return `<div class="print-label-brand-hdr">${logoImg}<span>${esc(brandTitle)}</span></div>`;
}

export function renderSampleLabelPreview(tpl) {
  const fields = tpl?.fields || {};
  const sampleId = "P-001";
  const sampleCode = "3001";
  const sampleBrand = "LEGO";
  const sampleName = t("template.sample_part_name");
  const sampleStorage = t("template.sample_part_storage");
  const sampleQty = 12;

  const headerRow = buildBrandHeaderHtml(Boolean(fields.brand_header));
  const topRow = fields.brand_code
    ? `<div class="print-label-top"><span>${esc(sampleId)} · ${esc(sampleCode)}</span><span>${esc(sampleBrand)}</span></div>`
    : "";
  const photoHtml = fields.photo
    ? `<span class="print-label-thumb print-label-thumb-placeholder" aria-hidden="true">🧱</span>`
    : "";
  const rawCustom = String(tpl?.custom_text || "").trim() || t("labels.sampleCustomText");
  const customResolved = fields.custom_text
    ? resolveCustomText(rawCustom, {
        id: sampleId,
        code: sampleCode,
        name: sampleName,
        brand: sampleBrand,
        storage: sampleStorage,
        qty: sampleQty,
      })
    : "";
  const subLines = [
    fields.color ? `<div class="print-label-meta">${colorDisplay("red", "bright_red")}</div>` : "",
    fields.qty ? `<div class="print-label-meta">${esc(t("common.qty"))}: <strong>${esc(sampleQty)} ${esc(t("common.pcs_suffix"))}</strong></div>` : "",
    fields.storage ? `<div class="print-label-meta">${esc(t("labels.fieldStorage"))}: <strong>${esc(sampleStorage)}</strong></div>` : "",
    fields.category ? `<div class="print-label-meta">Brick</div>` : "",
    customResolved ? `<div class="print-label-custom-text">${esc(customResolved)}</div>` : "",
  ].join("");

  const barcodeType = resolveTemplateBarcodeType(tpl);
  const barcodeData = buildBarcodeData(barcodeType, {
    qrPayload: buildHybridQrUrl("part", sampleId),
    shortCode: sampleId,
    storedBarcode: isValidEan13Input(tpl?.custom_text) ? String(tpl.custom_text).trim() : "2010000000018",
  });
  const barcodeHtml = barcodeType !== "none" ? renderBarcodeSvg(barcodeData, { type: barcodeType }) : "";
  const titleText = fields.name ? sampleName : (fields.brand_code ? sampleId : sampleName);
  const cardMarkup = renderCardMarkup({
    headerRow,
    topRow,
    photoHtml,
    title: titleText,
    subLines,
    barcodeHtml,
    barcodeType,
    showBorder: Boolean(tpl?.show_border),
  });

  const lblW = Math.min(300, Math.max(15, Number(tpl?.label_width_mm) || 70));
  const lblH = Math.min(300, Math.max(10, Number(tpl?.label_height_mm) || 37));
  const padT = Math.min(100, Math.max(0, Number(tpl?.margin_top_mm) || 0));
  const padL = Math.min(100, Math.max(0, Number(tpl?.margin_left_mm) || 0));
  const fontPt = Math.min(24, Math.max(5, Number(tpl?.font_size_pt) || 8.5));
  const qrMm = Math.min(60, Math.max(8, Number(tpl?.qr_size_mm) || 16));
  const isRoll = tpl?.paper_mode === "roll";

  const cardWrapHtml = isRoll
    ? `<div class="print-roll-page" style="--page-w:${lblW}mm;--page-h:${lblH}mm;--pad-t:${padT}mm;--pad-l:${padL}mm;--lbl-w:${lblW}mm;--lbl-h:${lblH}mm;--lbl-font:${fontPt}pt;--qr-mm:${qrMm}mm;">${cardMarkup}</div>`
    : `<div class="lt-preview-card-wrap" style="--lbl-w:${lblW}mm;--lbl-h:${lblH}mm;--lbl-font:${fontPt}pt;--qr-mm:${qrMm}mm;">${cardMarkup}</div>`;

  let miniHtml = "";
  if (isRoll) {
    miniHtml = `<div class="lt-mini-sheet-wrap"><div class="pill pill-neutral">${esc(t("labels.rollMeta", { dims: `${lblW}×${lblH} mm` }))}</div></div>`;
  } else {
    const pageW = Math.min(500, Math.max(15, Number(tpl?.page_width_mm) || 210));
    const pageH = Math.min(600, Math.max(10, Number(tpl?.page_height_mm) || 297));
    const cols = Math.min(12, Math.max(1, Math.round(Number(tpl?.columns) || 3)));
    const rows = Math.min(30, Math.max(1, Math.round(Number(tpl?.rows) || 8)));
    const cells = Array.from({ length: cols * rows }, (_, idx) => `<div class="lt-mini-sheet-cell${idx === 0 ? " active" : ""}"></div>`).join("");
    miniHtml = `
      <div class="lt-mini-sheet-wrap">
        <div class="lt-mini-sheet-page" style="aspect-ratio:${pageW} / ${pageH};grid-template-columns:repeat(${cols},1fr);grid-template-rows:repeat(${rows},1fr);">${cells}</div>
        <div class="cell-sub">${esc(t("labels.perSheetMeta", { cols, rows, total: cols * rows }))}</div>
      </div>`;
  }

  return `<div class="lt-preview-stage">${cardWrapHtml}${miniHtml}</div>`;
}

export function openLabelStudio({ scope = "parts", itemIds = null, preselectId = null, mode = "item" } = {}) {
  const normScope = scope === "sets" ? "sets" : "parts";
  const getItemsMap = () => {
    const allItems = normScope === "sets" ? state.sets : state.parts;
    return new Map(allItems.map((it) => [itemIdOf(normScope, it), it]));
  };

  let targetIds = [];
  if (preselectId) {
    targetIds = [String(preselectId)];
  } else if (Array.isArray(itemIds) && itemIds.length) {
    targetIds = itemIds.map((x) => String(x));
  } else {
    const sel = normScope === "sets" ? uiState.selectedSetIds : uiState.selectedPartIds;
    targetIds = Array.from(sel);
  }

  let selectedItems = targetIds.map((id) => getItemsMap().get(id)).filter(Boolean);
  if (!selectedItems.length) {
    showToast(t("labels.selectRowsHint"), true);
    return;
  }

  const templates = getAvailableTemplates();
  const defaultTpl = templates.find((tpl) => tpl.is_default) || templates[0];

  const job = {
    templateId: defaultTpl.id,
    mode: mode === "box" ? "box" : "item",
    copies: 1,
    startOffset: 0,
    customText: defaultTpl.custom_text || "",
    barcodeType: resolveTemplateBarcodeType(defaultTpl),
    showBorder: Boolean(defaultTpl.show_border),
    fields: { ...(defaultTpl.fields || {}) },
  };

  const barcodeOptionsHtml = [
    ["qr", "labels.barcodeQr"],
    ["code128", "labels.barcodeCode128"],
    ["code39", "labels.barcodeCode39"],
    ["ean13", "labels.barcodeEan13"],
    ["none", "labels.barcodeNone"],
  ]
    .map(
      ([val, key]) =>
        `<option value="${val}" ${job.barcodeType === val ? "selected" : ""}>${esc(t(key))}</option>`
    )
    .join("");

  const quickToggleMeta = [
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

  openModal(
    t("labels.studioTitle"),
    `<div class="label-print-controls no-print">
       <div class="label-controls-row">
         <div class="form-field label-ctrl-template">
           <label for="lbl-template-select">${esc(t("labels.templateLabel"))}</label>
           <div class="input-with-btn">
             <select id="lbl-template-select">
               ${templates.map((tpl) => `<option value="${esc(tpl.id)}" ${tpl.id === job.templateId ? "selected" : ""}>${esc(tpl.name)}</option>`).join("")}
             </select>
             <button type="button" class="btn btn-secondary btn-sm" data-action="open-label-templates-settings" title="${esc(t("labels.manageTemplatesBtn"))}">⚙</button>
           </div>
         </div>
         <div class="form-field">
           <label for="lbl-mode-select">${esc(t("labels.modeLabel"))}</label>
           <select id="lbl-mode-select">
             <option value="item" ${job.mode === "item" ? "selected" : ""}>${esc(t("labels.modeItem"))}</option>
             <option value="box" ${job.mode === "box" ? "selected" : ""}>${esc(t("labels.modeBox"))}</option>
           </select>
         </div>
         <div class="form-field">
           <label for="lbl-barcode-type">${esc(t("labels.barcodeTypeLabel"))}</label>
           <select id="lbl-barcode-type">${barcodeOptionsHtml}</select>
         </div>
         <div class="form-field">
           <label for="lbl-copies">${esc(t("labels.copiesLabel"))}</label>
           <input type="number" id="lbl-copies" min="1" max="50" value="1" />
         </div>
         <div class="form-field" id="lbl-offset-wrap">
           <label for="lbl-start-offset" title="${esc(t("labels.startOffsetHint"))}">${esc(t("labels.startOffsetLabel"))}</label>
           <input type="number" id="lbl-start-offset" min="0" max="60" value="0" />
         </div>
       </div>

       <div class="label-controls-row">
         <div id="lbl-custom-text-wrap" class="form-field label-ctrl-custom-text${job.fields.custom_text ? "" : " hidden"}">
           <label for="lbl-custom-text">${esc(t("labels.customTextLabel"))}</label>
           <input id="lbl-custom-text" maxlength="120" value="${esc(job.customText)}" placeholder="${esc(t("labels.customTextOverridePlaceholder"))}" />
         </div>
         <div class="label-ctrl-summary">
           <span id="lbl-preview-counter" class="pill pill-info"></span>
         </div>
       </div>

       <div class="label-quick-fields">
         <label class="checkbox-option"><input type="checkbox" id="lbl-opt-border" ${job.showBorder ? "checked" : ""} /><span>${esc(t("labels.fieldBorder"))}</span></label>
         ${quickToggleMeta
           .map(
             ([key, i18nKey]) => `<label class="checkbox-option"><input type="checkbox" class="lbl-field-toggle" data-field="${esc(key)}" ${job.fields[key] ? "checked" : ""} /><span>${esc(t(i18nKey))}</span></label>`
           )
           .join("")}
       </div>
     </div>

     <div id="lbl-barcode-warning" class="label-barcode-warning hidden no-print"></div>

     <div id="lbl-print-stage" class="label-print-stage"></div>

     <div class="form-actions no-print">
       <button type="button" class="btn btn-secondary" data-action="close-modal">${esc(t("actions.close"))}</button>
       <button type="button" id="lbl-print-btn" class="btn btn-primary" data-action="trigger-print">${esc(t("actions.print_now"))}</button>
     </div>`
  );

  const modalEl = document.querySelector("#modal-backdrop .modal");
  if (modalEl) modalEl.classList.add("modal-wide");

  const tplSel = document.getElementById("lbl-template-select");
  const modeSel = document.getElementById("lbl-mode-select");
  const copiesInp = document.getElementById("lbl-copies");
  const offsetInp = document.getElementById("lbl-start-offset");
  const offsetWrap = document.getElementById("lbl-offset-wrap");
  const customTxtInp = document.getElementById("lbl-custom-text");
  const barcodeSel = document.getElementById("lbl-barcode-type");
  const borderChk = document.getElementById("lbl-opt-border");
  const counterEl = document.getElementById("lbl-preview-counter");
  const warningEl = document.getElementById("lbl-barcode-warning");
  const printBtn = document.getElementById("lbl-print-btn");
  const stageEl = document.getElementById("lbl-print-stage");

  const syncCustomTextVisibility = () => {
    document.getElementById("lbl-custom-text-wrap")?.classList.toggle("hidden", !job.fields.custom_text);
  };

  const syncControlsFromTemplate = (tpl) => {
    job.barcodeType = resolveTemplateBarcodeType(tpl);
    job.showBorder = Boolean(tpl.show_border);
    job.fields = { ...(tpl.fields || {}) };
    job.customText = tpl.custom_text || "";
    if (barcodeSel) barcodeSel.value = job.barcodeType;
    borderChk.checked = job.showBorder;
    customTxtInp.value = job.customText;
    document.querySelectorAll(".lbl-field-toggle").forEach((cb) => {
      cb.checked = Boolean(job.fields[cb.dataset.field]);
    });
    syncCustomTextVisibility();
  };

  const renderPreview = () => {
    selectedItems = targetIds.map((id) => getItemsMap().get(id)).filter(Boolean);
    const tpl = templates.find((x) => x.id === job.templateId) || templates[0];
    updateDynamicPrintPageStyle(tpl);
    if (offsetWrap) offsetWrap.classList.toggle("hidden", tpl.paper_mode === "roll");

    const copies = Math.min(50, Math.max(1, Number(job.copies) || 1));
    const cards = [];
    const headerRow = buildBrandHeaderHtml(Boolean(job.fields.brand_header));
    const missingEanItems = [];
    let boxEanBlocked = false;

    if (job.mode === "box") {
      const groups = new Map();
      selectedItems.forEach((item) => {
        const boxKey = (item.storage_location || "").trim() || t("labels.unassignedBox");
        if (!groups.has(boxKey)) groups.set(boxKey, []);
        groups.get(boxKey).push(item);
      });
      groups.forEach((grpItems, boxName) => {
        const totalQty = grpItems.reduce(
          (acc, it) => acc + (normScope === "sets" ? (it.recorded_part_count || 0) : (it.quantity || 0)),
          0
        );
        const namesPreview = grpItems.slice(0, 4).map((it) => itemNameOf(normScope, it)).join(", ");
        const more = grpItems.length > 4 ? ` +${grpItems.length - 4}` : "";
        const customResolved = (job.fields.custom_text && job.customText.trim())
          ? resolveCustomText(job.customText, {
              id: boxName,
              code: boxName,
              name: boxName,
              brand: state.branding?.brand_name || "",
              storage: boxName,
              qty: totalQty,
            })
          : "";
        const subLines = [
          job.fields.qty ? `<div class="print-label-meta">${esc(t("labels.boxSummaryMeta", { records: grpItems.length, qty: totalQty }))}</div>` : "",
          namesPreview ? `<div class="print-label-meta">${esc(namesPreview)}${esc(more)}</div>` : "",
          customResolved ? `<div class="print-label-custom-text">${esc(customResolved)}</div>` : "",
        ].join("");
        const topRow = job.fields.brand_code
          ? `<div class="print-label-top"><span>${esc(t("labels.modeBox"))}</span><span>${esc(t("labels.boxSummaryMeta", { records: grpItems.length, qty: totalQty }))}</span></div>`
          : "";
        const boxEanSource = customResolved || job.customText;
        if (job.barcodeType === "ean13" && !isValidEan13Input(boxEanSource)) {
          boxEanBlocked = true;
        }
        const barcodeData = buildBarcodeData(job.barcodeType, {
          qrPayload: buildHybridQrUrl("box", boxName),
          shortCode: boxName,
          storedBarcode: boxEanSource,
        });
        const barcodeHtml = job.barcodeType !== "none" && barcodeData
          ? renderBarcodeSvg(barcodeData, { type: job.barcodeType })
          : "";
        const markup = renderCardMarkup({
          headerRow,
          topRow,
          photoHtml: "",
          title: job.fields.name || job.fields.storage ? boxName : t("labels.modeBox"),
          subLines,
          barcodeHtml,
          barcodeType: job.barcodeType,
          showBorder: job.showBorder,
        });
        for (let i = 0; i < copies; i += 1) cards.push(markup);
      });
    } else {
      selectedItems.forEach((item) => {
        const id = itemIdOf(normScope, item);
        const name = itemNameOf(normScope, item);
        const code = itemCodeOf(normScope, item);
        const qtyVal = normScope === "sets" ? (item.recorded_part_count ?? 0) : (item.quantity ?? 0);
        const customResolved = (job.fields.custom_text && job.customText.trim())
          ? resolveCustomText(job.customText, {
              id,
              code,
              name,
              brand: tVal(item.brand),
              storage: item.storage_location || "",
              qty: qtyVal,
            })
          : "";

        const topRow = job.fields.brand_code
          ? `<div class="print-label-top"><span>${esc(id)}${code !== id ? ` · ${esc(code)}` : ""}</span><span>${esc(tVal(item.brand))}</span></div>`
          : "";
        const photoHtml = job.fields.photo && item.photo_url
          ? `<img src="${esc(item.photo_url)}" alt="${esc(name)}" class="print-label-thumb" />`
          : "";
        const catText = normScope === "sets"
          ? [item.theme_series, item.year].filter(Boolean).join(" ")
          : (item.category ? tVal(item.category) : "");
        const qtyHtml = job.fields.qty
          ? (normScope === "sets"
              ? `<div class="print-label-meta">${esc(t("sets.field_recorded_parts"))}: <strong>${esc(item.recorded_part_count)} / ${esc(item.catalog_part_count ?? "-")}</strong></div>`
              : `<div class="print-label-meta">${esc(t("common.qty"))}: <strong>${esc(item.quantity)} ${esc(t("common.pcs_suffix"))}</strong></div>`)
          : "";
        const subLines = [
          normScope === "parts" && job.fields.color ? `<div class="print-label-meta">${colorDisplay(item.color_family, item.color)}</div>` : "",
          qtyHtml,
          job.fields.storage ? `<div class="print-label-meta">${esc(t("labels.fieldStorage"))}: <strong>${esc(item.storage_location || "-")}</strong></div>` : "",
          job.fields.category && catText ? `<div class="print-label-meta">${esc(catText)}</div>` : "",
          customResolved ? `<div class="print-label-custom-text">${esc(customResolved)}</div>` : "",
        ].join("");
        const hasValidEan = isValidEan13Input(item.barcode);
        if (job.barcodeType === "ean13" && !hasValidEan) {
          missingEanItems.push(item);
        }
        const barcodeData = buildBarcodeData(job.barcodeType, {
          qrPayload: buildHybridQrUrl(normScope === "sets" ? "set" : "part", id),
          shortCode: id,
          storedBarcode: item.barcode || "",
        });
        const barcodeHtml = job.barcodeType !== "none" && barcodeData
          ? renderBarcodeSvg(barcodeData, { type: job.barcodeType })
          : "";
        const titleText = job.fields.name ? name : (job.fields.brand_code ? id : name);
        const markup = renderCardMarkup({
          headerRow,
          topRow,
          photoHtml,
          title: titleText,
          subLines,
          barcodeHtml,
          barcodeType: job.barcodeType,
          showBorder: job.showBorder,
        });
        for (let i = 0; i < copies; i += 1) cards.push(markup);
      });
    }

    let pagesCount = cards.length;
    if (tpl.paper_mode === "roll") {
      const rollStyle = `--page-w:${Number(tpl.label_width_mm) || 0}mm;--page-h:${Number(tpl.label_height_mm) || 0}mm;--pad-t:${Number(tpl.margin_top_mm) || 0}mm;--pad-l:${Number(tpl.margin_left_mm) || 0}mm;--lbl-w:${Number(tpl.label_width_mm) || 0}mm;--lbl-h:${Number(tpl.label_height_mm) || 0}mm;--lbl-font:${Number(tpl.font_size_pt) || 0}pt;--qr-mm:${Number(tpl.qr_size_mm) || 0}mm;`;
      stageEl.innerHTML = cards.map((card) => `<div class="print-roll-page" style="${rollStyle}">${card}</div>`).join("");
    } else {
      const cols = Math.max(1, Number(tpl.columns) || 3);
      const rows = Math.max(1, Number(tpl.rows) || 8);
      const perPage = cols * rows;
      const offset = Math.min(60, Math.max(0, Number(job.startOffset) || 0));
      const allCells = [];
      for (let i = 0; i < offset; i += 1) {
        allCells.push(`<div class="print-label-spacer" aria-hidden="true"></div>`);
      }
      cards.forEach((c) => allCells.push(c));
      const pages = [];
      for (let i = 0; i < allCells.length; i += perPage) {
        pages.push(allCells.slice(i, i + perPage));
      }
      pagesCount = pages.length;
      const sheetStyle = `--page-w:${Number(tpl.page_width_mm) || 0}mm;--page-h:${Number(tpl.page_height_mm) || 0}mm;--pad-t:${Number(tpl.margin_top_mm) || 0}mm;--pad-l:${Number(tpl.margin_left_mm) || 0}mm;--cols:${cols};--lbl-w:${Number(tpl.label_width_mm) || 0}mm;--lbl-h:${Number(tpl.label_height_mm) || 0}mm;--gap-x:${Number(tpl.gap_x_mm) || 0}mm;--gap-y:${Number(tpl.gap_y_mm) || 0}mm;--lbl-font:${Number(tpl.font_size_pt) || 0}pt;--qr-mm:${Number(tpl.qr_size_mm) || 0}mm;`;
      stageEl.innerHTML = pages
        .map((cells) => `<div class="print-sheet-page" style="${sheetStyle}">${cells.join("")}</div>`)
        .join("");
    }

    counterEl.textContent = t("labels.pagesSummary", {
      items: selectedItems.length,
      labels: cards.length,
      pages: pagesCount,
    });

    if (warningEl && printBtn) {
      if (job.mode === "item" && missingEanItems.length > 0) {
        const missingIds = missingEanItems.map((it) => itemIdOf(normScope, it));
        const codesPreview = missingIds.slice(0, 5).join(", ") + (missingIds.length > 5 ? ` (+${missingIds.length - 5})` : "");
        const blankIds = missingEanItems.filter((it) => !String(it.barcode || "").trim()).map((it) => itemIdOf(normScope, it));
        const hasInvalidNonEmpty = blankIds.length < missingIds.length;
        warningEl.classList.remove("hidden");
        warningEl.innerHTML = `
          <div class="label-barcode-warning-text">
            <div>${esc(t("labels.missingEanWarning", { count: missingIds.length, codes: codesPreview }))}</div>
            ${hasInvalidNonEmpty ? `<div class="cell-sub">${esc(t("labels.invalidEanHint"))}</div>` : ""}
          </div>
          ${blankIds.length > 0 ? `<button type="button" id="lbl-gen-missing-barcodes" class="btn btn-primary btn-sm">${esc(t("labels.generateMissingBarcodesBtn"))}</button>` : ""}`;
        printBtn.disabled = true;
        document.getElementById("lbl-gen-missing-barcodes")?.addEventListener("click", async (ev) => {
          const btnEl = ev.currentTarget;
          btnEl.disabled = true;
          try {
            const res = await api("/api/barcodes/generate", {
              method: "POST",
              body: JSON.stringify({ scope: normScope, ids: blankIds }),
            });
            await loadAll();
            showToast(t("toast.barcodes_generated", { count: res.count }));
            renderPreview();
          } catch (err) {
            showToast(err.message, true);
            btnEl.disabled = false;
          }
        });
      } else if (boxEanBlocked) {
        warningEl.classList.remove("hidden");
        warningEl.innerHTML = `<div class="label-barcode-warning-text">${esc(t("labels.boxEanRequiresCustom"))}</div>`;
        printBtn.disabled = true;
      } else {
        warningEl.classList.add("hidden");
        warningEl.innerHTML = "";
        printBtn.disabled = false;
      }
    }
  };

  tplSel.addEventListener("change", () => {
    job.templateId = tplSel.value;
    const tpl = templates.find((x) => x.id === job.templateId) || templates[0];
    syncControlsFromTemplate(tpl);
    renderPreview();
  });
  modeSel.addEventListener("change", () => {
    job.mode = modeSel.value === "box" ? "box" : "item";
    renderPreview();
  });
  copiesInp.addEventListener("input", () => {
    job.copies = Math.min(50, Math.max(1, Number(copiesInp.value) || 1));
    renderPreview();
  });
  offsetInp.addEventListener("input", () => {
    job.startOffset = Math.min(60, Math.max(0, Number(offsetInp.value) || 0));
    renderPreview();
  });
  customTxtInp.addEventListener("input", () => {
    job.customText = customTxtInp.value;
    if (job.customText.trim() && !job.fields.custom_text) {
      job.fields.custom_text = true;
      const customCb = document.querySelector('.lbl-field-toggle[data-field="custom_text"]');
      if (customCb) customCb.checked = true;
    }
    renderPreview();
  });
  barcodeSel?.addEventListener("change", () => {
    job.barcodeType = barcodeSel.value;
    renderPreview();
  });
  borderChk.addEventListener("change", () => {
    job.showBorder = borderChk.checked;
    renderPreview();
  });
  document.querySelectorAll(".lbl-field-toggle").forEach((cb) => {
    cb.addEventListener("change", () => {
      job.fields[cb.dataset.field] = cb.checked;
      if (cb.dataset.field === "custom_text") {
        syncCustomTextVisibility();
        if (cb.checked) customTxtInp.focus();
      }
      renderPreview();
    });
  });

  renderPreview();
}
