import { api, loadAll } from "../api.js";
import {
  COLOR_FAMILY_META,
  COLOR_FAMILY_ORDER,
  COLOR_SHADES_CATEGORY,
  can,
  currentLang,
  lookupValues,
  state,
  t,
  tCat,
  tColorFamily,
  tColorShade,
  tVal,
  uiState,
} from "../state.js";
import {
  closeModal,
  colorDisplay,
  esc,
  formatPrice,
  openModal,
  photoThumbCell,
  showToast,
  sourceCellHtml,
  statusPill,
  trLower,
} from "../utils.js";

export const EOL_STATUS_OPTIONS = ["", "active", "retiring_soon", "retired", "rumored", "unknown"];

export function formatEolBadge(eolStatus, { showNone = false } = {}) {
  const key = String(eolStatus || "").trim();
  if (!key) {
    return showNone ? `<span class="eol-pill eol-pill-none">${esc(t("eol.none"))}</span>` : "";
  }
  const safeKey = EOL_STATUS_OPTIONS.includes(key) ? key : "unknown";
  return `<span class="eol-pill eol-pill-${esc(safeKey)}">${esc(t(`eol.${safeKey}`))}</span>`;
}

function formatComparePnl(amount, pct, currency) {
  if (amount === null || amount === undefined || Number.isNaN(Number(amount))) return "-";
  const num = Number(amount);
  const sign = num > 0 ? "+" : "";
  const cls = num > 0 ? "pnl-pos" : num < 0 ? "pnl-neg" : "";
  const pctStr = pct !== null && pct !== undefined && !Number.isNaN(Number(pct))
    ? ` (${Number(pct) > 0 ? "+" : ""}${Number(pct).toFixed(1)}%)`
    : "";
  return `<span class="${cls}">${esc(`${sign}${formatPrice(num, currency)}${pctStr}`)}</span>`;
}

export function openSetCompareModal() {
  const selectedIds = Array.from(uiState.selectedSetIds);
  const selectedSets = selectedIds
    .map((code) => state.sets.find((s) => s.set_code === code))
    .filter(Boolean);

  if (selectedSets.length < 2 || selectedSets.length > 4) {
    showToast(t("sets.compareHint"), true);
    return;
  }

  const showFinancials = can("view_prices_invoices");
  const headCols = selectedSets
    .map((s) => `<th>${esc(s.set_code)}<div class="cell-sub">${esc(s.set_name)}</div></th>`)
    .join("");

  const row = (label, cellsHtml) =>
    `<tr><th scope="row">${esc(label)}</th>${cellsHtml.map((c) => `<td>${c}</td>`).join("")}</tr>`;

  const rows = [
    row(
      t("sets.comparePhoto"),
      selectedSets.map((s) => photoThumbCell(s.photo_url, `${s.set_code} - ${s.set_name}`))
    ),
    row(
      t("sets.compareBrand"),
      selectedSets.map((s) => esc(s.brand ? tVal(s.brand) : "-"))
    ),
    row(
      t("sets.compareTheme"),
      selectedSets.map((s) => esc(s.theme_series ? `${s.theme_series}${s.year ? ` (${s.year})` : ""}` : (s.year ? String(s.year) : "-")))
    ),
    row(
      t("sets.comparePieces"),
      selectedSets.map((s) => esc(s.catalog_part_count ?? "-"))
    ),
    row(
      t("sets.compareCompleteness"),
      selectedSets.map((s) => statusPill(s.completeness_status))
    ),
    row(
      t("sets.compareEol"),
      selectedSets.map((s) => formatEolBadge(s.eol_status, { showNone: true }))
    ),
  ];

  if (showFinancials) {
    rows.push(
      row(
        t("sets.comparePurchasePrice"),
        selectedSets.map((s) => esc(formatPrice(s.purchase_price, s.currency || "USD")))
      ),
      row(
        t("sets.compareCurrentValue"),
        selectedSets.map((s) => esc(formatPrice(s.current_value, s.currency || "USD")))
      ),
      row(
        t("sets.compareProfitLoss"),
        selectedSets.map((s) => formatComparePnl(s.profit_loss, s.profit_loss_pct, s.currency || "USD"))
      ),
      row(
        t("sets.comparePricePerPiece"),
        selectedSets.map((s) => esc(formatPrice(s.cost_per_piece, s.currency || "USD")))
      )
    );
  }

  openModal(
    t("sets.compareTitle"),
    `<div class="compare-table-wrap">
       <table class="compare-table">
         <thead>
           <tr>
             <th>${esc(t("sets.compareField"))}</th>
             ${headCols}
           </tr>
         </thead>
         <tbody>${rows.join("")}</tbody>
       </table>
     </div>
     <div class="form-actions">
       <button type="button" class="btn btn-secondary" data-action="close-modal">${esc(t("actions.close"))}</button>
     </div>`
  );
}

export function populateFilterDropdowns() {
  const fill = (id, defaultLabel, values, labelFn = tVal) => {
    const sel = document.getElementById(id);
    if (!sel) return;
    const prev = sel.value;
    sel.innerHTML = `<option value="">${esc(defaultLabel)}</option>` +
      values.map((v) => `<option value="${esc(v)}">${esc(labelFn(v))}</option>`).join("");
    if (values.includes(prev)) sel.value = prev;
  };

  const brands = lookupValues("Brands");
  fill("parts-filter-brand", t("common.all_brands"), brands);
  fill("parts-filter-color-family", t("parts.filterAllColorFamilies"), COLOR_FAMILY_ORDER, tColorFamily);
  fill("parts-filter-category", t("common.all_categories"), lookupValues("Categories"));
  fill("parts-filter-connection", t("common.all_connections"), lookupValues("Set Connection"));
  fill("sets-filter-brand", t("common.all_brands"), brands);
  fill("sets-filter-completeness", t("common.all_completeness"), lookupValues("Set Completeness"));
  fill("missing-filter-brand", t("common.all_brands"), brands);
  fill("missing-filter-color-family", t("missing.filterAllColorFamilies"), COLOR_FAMILY_ORDER, tColorFamily);
  fill("missing-filter-status", t("common.all_statuses"), lookupValues("Procurement Status"));
  fill("missing-filter-priority", t("common.all_priorities"), lookupValues("Priority"));
}

function getFilteredParts() {
  const q = trLower(document.getElementById("parts-search").value.trim());
  const brand = document.getElementById("parts-filter-brand").value;
  const colorFam = document.getElementById("parts-filter-color-family").value;
  const cat = document.getElementById("parts-filter-category").value;
  const conn = document.getElementById("parts-filter-connection").value;

  return state.parts.filter((p) => {
    if (brand && p.brand !== brand) return false;
    if (colorFam && (p.color_family || "") !== colorFam) return false;
    if (cat && p.category !== cat) return false;
    if (conn && p.set_connection !== conn) return false;
    if (q) {
      const hay = trLower(
        `${p.part_id} ${p.part_code} ${p.barcode || ""} ${p.part_name} ${p.compatibility_system || ""} ${tVal(p.compatibility_system || "")} ${p.color_family || ""} ${tColorFamily(p.color_family)} ${p.color} ${tColorShade(p.color)} ${p.linked_set_code} ${p.linked_set_name} ${p.storage_location} ${p.source_type} ${tVal(p.source_type)} ${p.source_person_place} ${p.notes}`
      );
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

function getFilteredSets() {
  const q = trLower(document.getElementById("sets-search").value.trim());
  const brand = document.getElementById("sets-filter-brand").value;
  const comp = document.getElementById("sets-filter-completeness").value;

  return state.sets.filter((s) => {
    if (brand && s.brand !== brand) return false;
    if (comp && s.completeness_status !== comp) return false;
    if (q) {
      const hay = trLower(
        `${s.set_code} ${s.barcode || ""} ${s.set_name} ${s.compatibility_system || ""} ${tVal(s.compatibility_system || "")} ${s.theme_series} ${s.storage_location} ${s.source_type} ${tVal(s.source_type)} ${s.source_person_place} ${s.notes}`
      );
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

export function getVisiblePartIds() {
  return getFilteredParts().map((p) => p.part_id);
}

export function getVisibleSetIds() {
  return getFilteredSets().map((s) => s.set_code);
}

export function syncBulkSelectionUI(scope) {
  const isSets = scope === "sets";
  const selectedSet = isSets ? uiState.selectedSetIds : uiState.selectedPartIds;
  const visibleIds = isSets ? getVisibleSetIds() : getVisiblePartIds();
  const selectAllEl = document.getElementById(isSets ? "sets-select-all" : "parts-select-all");
  const printBtn = document.getElementById(isSets ? "btn-print-sets-labels" : "btn-print-parts-labels");
  const clearBtn = document.getElementById(isSets ? "btn-clear-sets-selection" : "btn-clear-parts-selection");
  const labelsEnabled = can("print_labels") && Boolean(state.settings?.print_labels_enabled);

  if (selectAllEl) {
    const selectedVisible = visibleIds.filter((id) => selectedSet.has(id)).length;
    selectAllEl.checked = visibleIds.length > 0 && selectedVisible === visibleIds.length;
    selectAllEl.indeterminate = selectedVisible > 0 && selectedVisible < visibleIds.length;
  }

  const count = selectedSet.size;
  if (printBtn) {
    printBtn.textContent = count > 0 ? t("labels.printSelectedBtn", { count }) : t("integrations.printLabel");
    printBtn.classList.toggle("btn-selection-active", count > 0);
  }
  if (clearBtn) {
    clearBtn.classList.toggle("hidden", !labelsEnabled || count === 0);
  }
  if (isSets) {
    const compareBtn = document.getElementById("btn-compare-sets");
    if (compareBtn) {
      compareBtn.classList.toggle("hidden", count < 2 || count > 4);
    }
  }
}

export function renderParts() {
  const filtered = getFilteredParts();
  const canEdit = can("manage_inventory");
  const canAction = can("manage_inventory") || can("manage_loans");
  const labelsEnabled = can("print_labels") && Boolean(state.settings?.print_labels_enabled);

  const tbody = document.querySelector("#parts-table tbody");
  if (!filtered.length) {
    tbody.innerHTML = `<tr><td colspan="8" class="empty-state">${esc(t("parts.empty_state"))}</td></tr>`;
    syncBulkSelectionUI("parts");
    return;
  }

  tbody.innerHTML = filtered
    .map((p) => {
      const metaSub = [p.part_id, tVal(p.brand), p.part_code].filter(Boolean).join(" · ");
      const setSub = p.linked_set_code && p.linked_set_code !== "-"
        ? `<div class="cell-sub">${esc(p.linked_set_code)}${p.linked_set_name ? ` — ${esc(p.linked_set_name)}` : ""}</div>`
        : "";
      const hasDistinctTarget =
        p.target_quantity !== null &&
        p.target_quantity !== undefined &&
        Number(p.target_quantity) !== Number(p.quantity);
      const targetTxt = hasDistinctTarget ? ` / ${esc(p.target_quantity)}` : "";
      const badges = [];
      if (p.missing_quantity > 0) {
        badges.push(`<span class="pill pill-danger">${esc(t("parts.missing_short", { qty: p.missing_quantity }))}</span>`);
      }
      if (p.loaned_quantity > 0) {
        const loanCls = p.has_overdue_loan ? "pill-danger" : "pill-warn";
        const loanSummary = p.loan_summary || String(p.loaned_quantity);
        badges.push(`<span class="pill ${loanCls}">${esc(t("parts.loan_badge_fmt", { summary: loanSummary }))}</span>`);
      }
      const stockBadges = badges.length ? `<div class="cell-badges">${badges.join("")}</div>` : "";
      const onHand = p.on_hand_quantity ?? Math.max(0, Number(p.quantity || 0) - Number(p.loaned_quantity || 0));
      const stockMainHtml = p.loaned_quantity > 0
        ? `<div><strong>${esc(onHand)}</strong> <span class="stock-onhand-tag">${esc(t("parts.on_hand_short"))}</span></div>
           <div class="cell-sub">${esc(t("parts.total_owned_short", { qty: p.quantity }))}${targetTxt}</div>`
        : `<div><strong>${esc(p.quantity)}</strong><span class="muted">${targetTxt}</span></div>`;
      const isChecked = uiState.selectedPartIds.has(p.part_id);

      return `
      <tr class="${p.is_unknown_set ? "row-unknown-set" : ""}">
        <td data-label="${esc(t("labels.colSelect"))}" class="select-td">
          ${
            labelsEnabled
              ? `<input type="checkbox" class="row-select-cb" data-scope="parts" data-id="${esc(p.part_id)}" ${isChecked ? "checked" : ""} aria-label="${esc(p.part_name)}" />`
              : ""
          }
        </td>
        <td data-label="${esc(t("parts.col_part"))}">
          <div class="entity-cell">
            ${photoThumbCell(p.photo_url, `${p.part_id} — ${p.part_name}`)}
            <div class="entity-info">
              <div class="cell-primary">${esc(p.part_name)}</div>
              <div class="cell-sub">${esc(metaSub)}</div>
            </div>
          </div>
        </td>
        <td data-label="${esc(t("parts.col_color_type"))}">
          <div class="cell-stack">
            <div>${colorDisplay(p.color_family, p.color)}</div>
            <div class="cell-sub">${esc(p.category ? tVal(p.category) : "-")}</div>
            ${
              p.compatibility_system && p.compatibility_system !== "Standard / System"
                ? `<div><span class="pill pill-info">${esc(tVal(p.compatibility_system))}</span></div>`
                : ""
            }
          </div>
        </td>
        <td data-label="${esc(t("parts.col_connection"))}">
          <div class="cell-stack">
            <div>${statusPill(p.set_connection)}</div>
            ${setSub}
          </div>
        </td>
        <td data-label="${esc(t("parts.col_stock"))}">
          <div class="cell-stack">
            ${stockMainHtml}
            ${stockBadges}
          </div>
        </td>
        <td data-label="${esc(t("parts.col_location_condition"))}">
          <div class="cell-stack">
            <div>${esc(p.storage_location || "-")}</div>
            <div>${statusPill(p.condition)}</div>
          </div>
        </td>
        <td data-label="${esc(t("parts.col_source"))}">${sourceCellHtml(p, `${p.part_id} — ${p.part_name}`)}</td>
        <td data-label="${esc(t("parts.col_actions"))}" class="actions-td">
          <div class="actions-cell">
            <button class="btn btn-secondary btn-sm" data-action="detail-part" data-id="${esc(p.part_id)}">${esc(t("actions.detail"))}</button>
            ${canEdit ? `<button class="btn btn-secondary btn-sm" data-action="edit-part" data-id="${esc(p.part_id)}">${esc(t("actions.edit"))}</button>` : ""}
            ${canAction ? `<button class="btn btn-danger btn-sm" data-action="open-action-part" data-id="${esc(p.part_id)}">${esc(t("actions.remove_or_loan"))}</button>` : ""}
          </div>
        </td>
      </tr>`;
    })
    .join("");
  syncBulkSelectionUI("parts");
}

function sanitizeManualUrl(url) {
  const raw = String(url || "").trim();
  if (!raw) return "";
  if (/^https?:\/\//i.test(raw)) return raw;
  if (/^\/api\/manuals\/[^\s"'<>]+$/i.test(raw)) return raw;
  return "";
}

export function renderSets() {
  const filtered = getFilteredSets();
  const canEdit = can("manage_inventory");
  const canAction = can("manage_inventory") || can("manage_loans");
  const labelsEnabled = can("print_labels") && Boolean(state.settings?.print_labels_enabled);
  const canViewPrices = can("view_prices_invoices");

  const tbody = document.querySelector("#sets-table tbody");
  if (!filtered.length) {
    tbody.innerHTML = `<tr><td colspan="7" class="empty-state">${esc(t("sets.empty_state"))}</td></tr>`;
    syncBulkSelectionUI("sets");
    return;
  }

  tbody.innerHTML = filtered
    .map((s) => {
      const themeYear = s.theme_series ? `${s.theme_series}${s.year ? ` (${s.year})` : ""}` : (s.year ? String(s.year) : "");
      const metaSub = [s.set_code, tVal(s.brand), themeYear].filter(Boolean).join(" · ");
      const missingBadge = s.open_missing_quantity > 0
        ? `<div class="cell-badges"><span class="pill pill-danger">${esc(t("sets.open_missing_short", { qty: s.open_missing_quantity }))}</span></div>`
        : "";
      const loanBadge = s.loaned_quantity > 0
        ? `<div class="cell-badges"><span class="pill ${s.has_overdue_loan ? "pill-danger" : "pill-warn"}">${esc(t("parts.loan_badge_fmt", { summary: s.loan_summary || t("common.on_loan_badge") }))}</span></div>`
        : "";
      const compatPill = s.compatibility_system && s.compatibility_system !== "Standard / System"
        ? `<span class="pill pill-info">${esc(tVal(s.compatibility_system))}</span>`
        : "";
      const safePdfUrl = sanitizeManualUrl(s.manual_pdf_url);
      const safeExtUrl = /^https?:\/\//i.test(String(s.manual_url || "").trim())
        ? String(s.manual_url).trim()
        : "";
      const manualHref = safePdfUrl || safeExtUrl;
      const manualPill = manualHref
        ? `<a href="${esc(manualHref)}" target="_blank" rel="noopener noreferrer" class="pill pill-info" title="${esc(t("manuals.openPdfBtn"))}">${esc(t("manuals.shortBadge"))}</a>`
        : "";
      const eolPill = formatEolBadge(s.eol_status);
      const pricePerPieceHtml =
        canViewPrices && s.cost_per_piece !== null && s.cost_per_piece !== undefined && s.cost_per_piece !== ""
          ? `<div class="cell-sub">${esc(t("sets.pricePerPiece"))}: ${esc(formatPrice(s.cost_per_piece, s.currency || "USD"))}</div>`
          : "";
      const statusExtras = (eolPill || compatPill || manualPill) ? `<div class="cell-badges">${eolPill}${compatPill}${manualPill}</div>` : "";
      const isChecked = uiState.selectedSetIds.has(s.set_code);

      return `
      <tr>
        <td data-label="${esc(t("labels.colSelect"))}" class="select-td">
          ${
            labelsEnabled
              ? `<input type="checkbox" class="row-select-cb" data-scope="sets" data-id="${esc(s.set_code)}" ${isChecked ? "checked" : ""} aria-label="${esc(s.set_name)}" />`
              : ""
          }
        </td>
        <td data-label="${esc(t("sets.col_set"))}">
          <div class="entity-cell">
            ${photoThumbCell(s.photo_url, `${s.set_code} — ${s.set_name}`)}
            <div class="entity-info">
              <div class="cell-primary">${esc(s.set_name)}</div>
              <div class="cell-sub">${esc(metaSub)}</div>
            </div>
          </div>
        </td>
        <td data-label="${esc(t("sets.col_parts"))}">
          <div class="cell-stack">
            <div><strong>${esc(s.recorded_part_count)}</strong> <span class="muted">/ ${esc(s.catalog_part_count ?? "-")}</span></div>
            ${pricePerPieceHtml}
            ${missingBadge}
          </div>
        </td>
        <td data-label="${esc(t("sets.col_status"))}">
          <div class="cell-stack">
            <div>${statusPill(s.completeness_status)}</div>
            <div class="cell-sub">${esc(t("sets.box_manual_short", { val: s.box_manual ? tVal(s.box_manual) : "-" }))}</div>
            ${statusExtras}
            ${loanBadge}
          </div>
        </td>
        <td data-label="${esc(t("sets.col_location"))}">${esc(s.storage_location || "-")}</td>
        <td data-label="${esc(t("sets.col_source"))}">${sourceCellHtml(s, `${s.set_code} — ${s.set_name}`)}</td>
        <td data-label="${esc(t("sets.col_actions"))}" class="actions-td">
          <div class="actions-cell">
            <button class="btn btn-secondary btn-sm" data-action="detail-set" data-id="${esc(s.set_code)}">${esc(t("actions.detail"))}</button>
            ${canEdit ? `<button class="btn btn-secondary btn-sm" data-action="edit-set" data-id="${esc(s.set_code)}">${esc(t("actions.edit"))}</button>` : ""}
            ${canAction ? `<button class="btn btn-danger btn-sm" data-action="open-action-set" data-id="${esc(s.set_code)}">${esc(t("actions.remove_or_loan"))}</button>` : ""}
          </div>
        </td>
      </tr>`;
    })
    .join("");
  syncBulkSelectionUI("sets");
}

export function renderMissing() {
  const q = trLower(document.getElementById("missing-search").value.trim());
  const brand = document.getElementById("missing-filter-brand").value;
  const colorFam = document.getElementById("missing-filter-color-family").value;
  const status = document.getElementById("missing-filter-status").value;
  const prio = document.getElementById("missing-filter-priority").value;

  const filtered = state.missing.filter((m) => {
    if (brand && m.brand !== brand) return false;
    if (colorFam && (m.color_family || "") !== colorFam) return false;
    if (status && m.procurement_status !== status) return false;
    if (prio && m.priority !== prio) return false;
    if (q) {
      const hay = trLower(
        `${m.missing_id} ${m.related_set_code} ${m.related_set_name} ${m.part_code} ${m.part_name} ${m.compatibility_system || ""} ${tVal(m.compatibility_system || "")} ${m.color_family || ""} ${tColorFamily(m.color_family)} ${m.color} ${tColorShade(m.color)} ${m.notes}`
      );
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const canEdit = can("manage_inventory");
  const tbody = document.querySelector("#missing-table tbody");
  if (!filtered.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="empty-state">${esc(t("missing.empty_state"))}</td></tr>`;
    return;
  }

  tbody.innerHTML = filtered
    .map((m) => {
      const metaSub = [m.missing_id, tVal(m.brand), m.part_code].filter(Boolean).join(" · ");
      const noteSub = m.notes ? `<div class="cell-sub">${esc(m.notes)}</div>` : "";
      const relSetLow = trLower(m.related_set_code);
      const setCodeDisp = !m.related_set_code || relSetLow === "unknown" || relSetLow === "bilinmiyor"
        ? t("computed.unknown_set")
        : m.related_set_code;
      const subCount = Array.isArray(m.substitute_suggestions) ? m.substitute_suggestions.length : 0;
      const subBadge = subCount > 0
        ? `<div><button type="button" class="pill pill-info substitute-trigger-btn" data-action="show-substitutes" data-id="${esc(m.missing_id)}">${esc(t("missing.substituteBadge", { count: subCount }))}</button></div>`
        : "";
      const compatTag = m.compatibility_system && m.compatibility_system !== "Standard / System"
        ? ` · <span class="muted">${esc(tVal(m.compatibility_system))}</span>`
        : "";

      return `
      <tr>
        <td data-label="${esc(t("missing.col_part"))}">
          <div class="cell-stack">
            <div class="cell-primary">${esc(m.part_name)}</div>
            <div class="cell-sub">${esc(metaSub)}${compatTag}</div>
            <div>${colorDisplay(m.color_family, m.color)}</div>
          </div>
        </td>
        <td data-label="${esc(t("missing.col_related_set"))}">
          <div class="cell-stack">
            <div><strong>${esc(setCodeDisp)}</strong></div>
            <div class="cell-sub">${esc(m.related_set_name || "")}</div>
          </div>
        </td>
        <td data-label="${esc(t("missing.col_qty"))}" class="num"><strong>${esc(m.missing_quantity)}</strong></td>
        <td data-label="${esc(t("missing.col_status_priority"))}">
          <div class="cell-stack">
            <div>${statusPill(m.procurement_status)}</div>
            <div>${statusPill(m.priority)}</div>
            ${subBadge}
          </div>
        </td>
        <td data-label="${esc(t("missing.col_date_notes"))}">
          <div class="cell-stack">
            <div>${esc(m.detected_date || "-")}</div>
            ${noteSub}
          </div>
        </td>
        <td data-label="${esc(t("missing.col_actions"))}" class="actions-td">
          <div class="actions-cell">
            ${
              canEdit && m.procurement_status !== "Found / Completed"
                ? `<button class="btn btn-secondary btn-sm" data-action="mark-found-missing" data-id="${esc(m.missing_id)}">${esc(t("actions.mark_found"))}</button>`
                : ""
            }
            ${canEdit ? `<button class="btn btn-secondary btn-sm" data-action="edit-missing" data-id="${esc(m.missing_id)}">${esc(t("actions.edit"))}</button>` : ""}
            ${canEdit ? `<button class="btn btn-danger btn-sm" data-action="delete-missing" data-id="${esc(m.missing_id)}">${esc(t("actions.delete"))}</button>` : ""}
          </div>
        </td>
      </tr>`;
    })
    .join("");
}

export async function markMissingFound(missingId) {
  try {
    await api(`/api/missing/${encodeURIComponent(missingId)}`, {
      method: "PUT",
      body: JSON.stringify({ procurement_status: "Found / Completed" }),
    });
    showToast(t("toast.missing_marked_found", { id: missingId }));
    await loadAll();
  } catch (err) {
    showToast(err.message, true);
  }
}

export async function markMissingSubstituted(missingId) {
  try {
    await api(`/api/missing/${encodeURIComponent(missingId)}`, {
      method: "PUT",
      body: JSON.stringify({ procurement_status: "Substituted with Spare" }),
    });
    showToast(t("toast.missing_marked_substituted", { id: missingId }));
    closeModal();
    await loadAll();
  } catch (err) {
    showToast(err.message, true);
  }
}

export async function deleteMissing(eksikId) {
  if (!confirm(t("confirm.delete_missing_id", { id: eksikId }))) return;
  try {
    await api(`/api/missing/${encodeURIComponent(eksikId)}`, { method: "DELETE" });
    showToast(t("toast.missing_deleted"));
    await loadAll();
  } catch (err) {
    showToast(err.message, true);
  }
}

export async function deleteLookup(id) {
  let foundVal = "";
  for (const cat of Object.keys(state.lookups)) {
    const item = state.lookups[cat]?.find((x) => x.id === id);
    if (item) {
      if (item.protected) {
        showToast(t("errors.protected_option"), true);
        return;
      }
      foundVal = tVal(item.value);
      break;
    }
  }

  const promptText = foundVal
    ? t("confirm.delete_lookup", { value: foundVal })
    : t("confirm.delete_lookup_generic");

  if (!confirm(promptText)) return;

  try {
    await api(`/api/lookups/${id}`, { method: "DELETE" });
    showToast(t("toast.lookup_deleted"));
    await loadAll();
  } catch (err) {
    showToast(err.message, true);
  }
}

function supportedLookupLangs() {
  const langs = window.I18n?.SUPPORTED_LANGS;
  return Array.isArray(langs) && langs.length ? langs : ["tr", "en"];
}

function lookupLangDisplayName(code) {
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

function lookupLabelsOf(item) {
  const out = {};
  if (item?.labels && typeof item.labels === "object") {
    Object.keys(item.labels).forEach((lk) => {
      const lv = String(item.labels[lk] || "").trim();
      if (lv) out[lk.toLowerCase()] = lv;
    });
  }
  if (item?.label_tr && !out.tr) out.tr = String(item.label_tr).trim();
  if (item?.label_en && !out.en) out.en = String(item.label_en).trim();
  return out;
}

function lookupAltHintHtml(item, mainLabel) {
  const labels = lookupLabelsOf(item);
  const active = currentLang();
  const mainNorm = trLower(mainLabel);
  const seen = new Set();
  const distinctAlts = [];
  const order = [...supportedLookupLangs(), ...Object.keys(labels)];
  for (const code of order) {
    if (code === active) continue;
    const candidate = labels[code];
    if (!candidate) continue;
    const norm = trLower(candidate);
    if (norm === mainNorm || seen.has(norm)) continue;
    seen.add(norm);
    distinctAlts.push(candidate);
  }
  if (!distinctAlts.length) return "";
  const badgeSuffix = distinctAlts.length > 1 ? ` +${distinctAlts.length - 1}` : "";
  return `<span class="lookup-alt-hint">(${esc(distinctAlts[0])}${esc(badgeSuffix)})</span>`;
}

export function openEditLookupModal(id) {
  let foundCat = "";
  let foundItem = null;
  for (const cat of Object.keys(state.lookups)) {
    const match = (state.lookups[cat] || []).find((x) => x.id === id);
    if (match) {
      foundCat = cat;
      foundItem = match;
      break;
    }
  }
  if (!foundItem) return;
  if (foundItem.protected) {
    showToast(t("errors.protected_option"), true);
    return;
  }

  const isColorShade = foundCat === COLOR_SHADES_CATEGORY;
  const activeLang = currentLang();
  const workingLabels = {
    ...(foundItem.builtin_labels && typeof foundItem.builtin_labels === "object" ? foundItem.builtin_labels : {}),
    ...lookupLabelsOf(foundItem),
  };
  const translatedActive = isColorShade ? tColorShade(foundItem.value) : tVal(foundItem.value);
  const primaryVal = workingLabels[activeLang] || translatedActive || foundItem.value || "";
  if (!workingLabels[activeLang] && primaryVal) {
    workingLabels[activeLang] = primaryVal;
  }

  const otherLangs = supportedLookupLangs().filter((c) => c !== activeLang);
  const defaultTargetLang = otherLangs[0] || "en";
  const famOpts = COLOR_FAMILY_ORDER.map(
    (fid) => `<option value="${esc(fid)}" ${fid === (foundItem.parent_key || "") ? "selected" : ""}>${esc(tColorFamily(fid))}</option>`
  ).join("");
  const targetLangOpts = otherLangs
    .map((code) => `<option value="${esc(code)}">${esc(lookupLangDisplayName(code))}</option>`)
    .join("");

  openModal(
    t("lookups.editOptionTitle"),
    `<form id="edit-lookup-form">
      <div class="form-grid">
        <div class="form-field full">
          <label for="edit-lookup-primary">${esc(t("lookups.primaryLabel", { lang: activeLang.toUpperCase() }))}</label>
          <input id="edit-lookup-primary" name="primary_label" value="${esc(primaryVal)}" required maxlength="120" />
        </div>
        ${
          isColorShade
            ? `<div class="form-field full">
                 <label for="edit-lookup-parent">${esc(t("lookups.parentColorFamily"))}</label>
                 <select id="edit-lookup-parent" name="parent_key">${famOpts}</select>
               </div>`
            : ""
        }
        <div class="form-field full lookup-translations-box">
          <div class="form-section-title">${esc(t("lookups.translationsSectionTitle"))}</div>
          <div class="muted">${esc(t("lookups.translationsHint"))}</div>
          <div id="edit-lookup-trans-chips" class="lookup-trans-chips"></div>
          <div class="lookup-trans-add-row">
            <select id="edit-lookup-lang-select" aria-label="${esc(t("lookups.targetLangLabel"))}">${targetLangOpts}</select>
            <input id="edit-lookup-lang-text" maxlength="120" value="${esc(workingLabels[defaultTargetLang] || "")}" placeholder="${esc(t("lookups.translationInputPlaceholder"))}" />
            <button type="button" id="btn-add-lookup-translation" class="btn btn-secondary btn-sm">${esc(t("lookups.addTranslationBtn"))}</button>
          </div>
        </div>
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-secondary" data-action="close-modal">${esc(t("actions.cancel"))}</button>
        <button type="submit" class="btn btn-primary">${esc(t("actions.save"))}</button>
      </div>
    </form>`
  );

  const chipsEl = document.getElementById("edit-lookup-trans-chips");
  const langSelect = document.getElementById("edit-lookup-lang-select");
  const langInput = document.getElementById("edit-lookup-lang-text");
  const addTransBtn = document.getElementById("btn-add-lookup-translation");

  const renderTransChips = () => {
    const entries = Object.entries(workingLabels).filter(
      ([code, val]) => code !== activeLang && String(val || "").trim()
    );
    if (!entries.length) {
      chipsEl.innerHTML = `<span class="muted">${esc(t("lookups.noTranslationsYet"))}</span>`;
      return;
    }
    chipsEl.innerHTML = entries
      .map(
        ([code, val]) => `
        <span class="lookup-trans-chip">
          <strong>${esc(code.toUpperCase())}:</strong> ${esc(val)}
          <button type="button" class="lookup-del-btn" data-remove-lang="${esc(code)}" title="${esc(t("lookups.removeTranslationTitle"))}">&times;</button>
        </span>`
      )
      .join("");
  };
  renderTransChips();

  langSelect.addEventListener("change", () => {
    langInput.value = workingLabels[langSelect.value] || "";
  });

  const commitDraftTranslation = () => {
    const targetCode = langSelect.value;
    const targetText = langInput.value.trim();
    if (!targetCode) return;
    if (targetText) {
      workingLabels[targetCode] = targetText;
    } else {
      delete workingLabels[targetCode];
    }
    renderTransChips();
  };

  addTransBtn.addEventListener("click", commitDraftTranslation);

  chipsEl.addEventListener("click", (e) => {
    const rmBtn = e.target.closest("[data-remove-lang]");
    if (!rmBtn) return;
    const code = rmBtn.dataset.removeLang;
    delete workingLabels[code];
    if (langSelect.value === code) {
      langInput.value = "";
    }
    renderTransChips();
  });

  document.getElementById("edit-lookup-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const primaryText = (document.getElementById("edit-lookup-primary")?.value || "").trim();
    if (!primaryText) return;
    workingLabels[activeLang] = primaryText;
    if (langInput.value.trim()) {
      workingLabels[langSelect.value] = langInput.value.trim();
    }
    const payload = {
      labels: workingLabels,
      label_tr: workingLabels.tr || "",
      label_en: workingLabels.en || "",
    };
    if (isColorShade) {
      payload.parent_key = String(document.getElementById("edit-lookup-parent")?.value || "").trim();
    }
    try {
      await api(`/api/lookups/${id}`, {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      showToast(t("toast.lookup_updated"));
      closeModal();
      await loadAll();
    } catch (err) {
      showToast(err.message, true);
    }
  });
}

let activeLookupCategory = null;
let lookupSearchQuery = "";

export function renderLookups() {
  const container = document.getElementById("lookups-grid");
  if (!container) return;

  const activeLang = currentLang();
  const isEn = activeLang === "en";
  const canManageLookups = can("manage_lookups");
  const categories = Object.keys(state.lookups).filter((c) => c !== COLOR_SHADES_CATEGORY);
  const allCategories = [...categories, COLOR_SHADES_CATEGORY];

  if (!activeLookupCategory || !allCategories.includes(activeLookupCategory)) {
    activeLookupCategory = categories[0] || COLOR_SHADES_CATEGORY;
  }

  const isColorShades = activeLookupCategory === COLOR_SHADES_CATEGORY;
  const famId = COLOR_FAMILY_ORDER.includes(state.selectedShadeFamily) ? state.selectedShadeFamily : "gray";
  const famMeta = COLOR_FAMILY_META[famId];
  const customShadesTotal = (state.lookups[COLOR_SHADES_CATEGORY] || []).length;

  const categoryOptionsHtml = `${categories
    .map((cat) => {
      const isActive = cat === activeLookupCategory;
      const items = state.lookups[cat] || [];
      return `<option value="${esc(cat)}"${isActive ? " selected" : ""}>${esc(tCat(cat))} (${items.length})</option>`;
    })
    .join("")}<option value="${esc(COLOR_SHADES_CATEGORY)}"${isColorShades ? " selected" : ""}>${esc(t("lookups.colorShadesCardTitle"))} (${customShadesTotal})</option>`;

  const renderRowActions = (id) =>
    canManageLookups
      ? `<div class="lookup-row-actions">
           <button type="button" class="lookup-edit-btn" title="${esc(t("lookups.editOptionTitle"))}" data-action="edit-lookup" data-id="${id}">&#9998;</button>
           <button type="button" class="lookup-del-btn" title="${esc(t("lookups.delete_title"))}" data-action="delete-lookup" data-id="${id}">&times;</button>
         </div>`
      : "";

  const systemBadgeHtml = `
    <span class="lookup-system-badge" title="${esc(t("lookups.protected_tooltip"))}">
      <span class="lookup-lock-icon" aria-label="${esc(t("lookups.protected_aria"))}">🔒</span> ${esc(t("lookups.systemLockedBadge"))}
    </span>`;

  const renderLookupRows = () => {
    const q = trLower(lookupSearchQuery.trim());
    const matchesQuery = (mainLabel, item = null) => {
      if (!q) return true;
      if (trLower(mainLabel).includes(q)) return true;
      if (item) {
        const labels = lookupLabelsOf(item);
        return Object.values(labels).some((lbl) => trLower(lbl).includes(q));
      }
      return false;
    };

    if (isColorShades) {
      const builtinShades = (famMeta ? famMeta.shades : []).filter((sk) => matchesQuery(tColorShade(sk)));
      const customShades = (state.lookups[COLOR_SHADES_CATEGORY] || []).filter(
        (x) => x.parent_key === famId && matchesQuery(tColorShade(x.value), x)
      );

      if (q && !builtinShades.length && !customShades.length) {
        return `<div class="lookup-empty-row muted">${esc(t("lookups.noMatchingValues"))}</div>`;
      }

      const builtinSection =
        !q || builtinShades.length
          ? `<div class="lookup-subsection-label">${esc(t("lookups.builtinShadesLabel"))}</div>
             ${builtinShades
               .map(
                 (sk) => `
                   <div class="lookup-row">
                     <div class="lookup-row-main"><span class="lookup-row-label">${esc(tColorShade(sk))}</span></div>
                     ${systemBadgeHtml}
                   </div>`
               )
               .join("")}`
          : "";

      const customSection =
        !q || customShades.length
          ? `<div class="lookup-subsection-label">${esc(t("lookups.customShadesLabel"))}</div>
             ${
               customShades.length
                 ? customShades
                     .map((item) => {
                       const mainLabel = tColorShade(item.value);
                       const altHtml = lookupAltHintHtml(item, mainLabel);
                       return `
                         <div class="lookup-row">
                           <div class="lookup-row-main"><span class="lookup-row-label">${esc(mainLabel)}</span>${altHtml}</div>
                           ${renderRowActions(item.id)}
                         </div>`;
                     })
                     .join("")
                 : `<div class="lookup-empty-row muted">${esc(t("lookups.noCustomShades"))}</div>`
             }`
          : "";

      return builtinSection + customSection;
    }

    const items = (state.lookups[activeLookupCategory] || []).filter((item) => matchesQuery(tVal(item.value), item));
    if (!items.length) {
      return `<div class="lookup-empty-row muted">${esc(q ? t("lookups.noMatchingValues") : t("lookups.empty_category"))}</div>`;
    }

    return items
      .map((item) => {
        if (item.protected) {
          return `
            <div class="lookup-row">
              <div class="lookup-row-main"><span class="lookup-row-label">${esc(tVal(item.value))}</span></div>
              ${systemBadgeHtml}
            </div>`;
        }
        const mainLabel = tVal(item.value);
        const altHtml = lookupAltHintHtml(item, mainLabel);
        return `
          <div class="lookup-row">
            <div class="lookup-row-main"><span class="lookup-row-label">${esc(mainLabel)}</span>${altHtml}</div>
            ${renderRowActions(item.id)}
          </div>`;
      })
      .join("");
  };

  const famOpts = COLOR_FAMILY_ORDER.map(
    (fid) => `<option value="${esc(fid)}" ${fid === famId ? "selected" : ""}>${esc(tColorFamily(fid))}</option>`
  ).join("");

  const colorFamilyHeaderHtml = isColorShades
    ? `<p class="muted lookup-detail-hint">${esc(t("lookups.customShadesHint"))}</p>
       <div class="color-family-row">
         <span id="lookup-shade-family-swatch" class="color-dot color-dot-lg ${esc(famMeta ? famMeta.cls : "")}" style="background:${esc(famMeta ? famMeta.swatch : "#94a3b8")}" aria-hidden="true"></span>
         <select id="lookup-shade-family-select">${famOpts}</select>
       </div>`
    : "";

  const addFormHtml = canManageLookups
    ? `<form class="lookup-add-form" data-category="${esc(activeLookupCategory)}"${isColorShades ? ` data-parent-key="${esc(famId)}"` : ""}>
         <input type="text" name="primary" placeholder="${esc(t("lookups.addInActiveLangPlaceholder"))}" required />
         <button type="submit" class="btn btn-primary btn-sm">${esc(t("actions.add"))}</button>
       </form>`
    : "";

  container.innerHTML = `
    <div class="lookup-master-detail">
      <div class="lookup-detail-card">
        <div class="lookup-detail-header">
          <select id="lookup-category-select" class="lookup-category-select" aria-label="${esc(t("nav.lookups"))}">
            ${categoryOptionsHtml}
          </select>
          <input type="search" id="lookup-search-input" class="lookup-search-input" value="${esc(lookupSearchQuery)}" placeholder="${esc(t("lookups.searchPlaceholder"))}" />
        </div>
        ${colorFamilyHeaderHtml}
        ${addFormHtml}
        <div class="lookup-rows">
          ${renderLookupRows()}
        </div>
      </div>
    </div>`;

  const categorySelect = document.getElementById("lookup-category-select");
  if (categorySelect) {
    categorySelect.addEventListener("change", () => {
      activeLookupCategory = categorySelect.value;
      lookupSearchQuery = "";
      renderLookups();
    });
  }

  const searchInput = document.getElementById("lookup-search-input");
  const rowsContainer = container.querySelector(".lookup-rows");
  if (searchInput && rowsContainer) {
    searchInput.addEventListener("input", () => {
      lookupSearchQuery = searchInput.value;
      rowsContainer.innerHTML = renderLookupRows();
    });
  }

  const shadeFamSel = document.getElementById("lookup-shade-family-select");
  if (shadeFamSel) {
    shadeFamSel.addEventListener("change", () => {
      state.selectedShadeFamily = shadeFamSel.value;
      renderLookups();
    });
  }

  container.querySelectorAll(".lookup-add-form").forEach((form) => {
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const primary = (form.querySelector('input[name="primary"]')?.value || "").trim();
      if (!primary) return;
      const body = {
        category: form.dataset.category,
        value: primary,
        labels: { [activeLang]: primary },
        label_tr: isEn ? "" : primary,
        label_en: isEn ? primary : "",
      };
      if (form.dataset.parentKey) {
        body.parent_key = form.dataset.parentKey;
      }
      try {
        await api("/api/lookups", {
          method: "POST",
          body: JSON.stringify(body),
        });
        showToast(t("toast.lookup_added_value", { value: primary }));
        await loadAll();
      } catch (err) {
        showToast(err.message, true);
      }
    });
  });
}
