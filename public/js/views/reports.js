import { api } from "../api.js";
import {
  can,
  currentLang,
  lookupValues,
  setReportSubtab,
  state,
  t,
  tVal,
} from "../state.js";
import { esc, formatPrice, showToast, todayISO } from "../utils.js";

const VALID_SUBTABS = ["purchases", "valuation", "inventory", "loans"];
const FINANCIAL_SUBTABS = new Set(["purchases", "valuation"]);
const EOL_STATUS_OPTIONS = ["active", "retiring_soon", "retired", "rumored", "unknown"];
const DEFAULT_CURRENCIES = ["USD", "EUR", "GBP", "TRY"];

const filterState = {
  purchases: {
    date_from: "",
    date_to: "",
    brand: "",
    item_type: "",
    currency: "",
  },
  valuation: {
    brand: "",
    eol_status: "",
  },
  inventory: {
    brand: "",
    location_id: "",
  },
  loans: {
    status: "",
    date_from: "",
    date_to: "",
  },
};

const reportCache = {
  purchases: null,
  valuation: null,
  inventory: null,
  loans: null,
};

const dirtyFlags = {
  purchases: true,
  valuation: true,
  inventory: true,
  loans: true,
};

const loadingFlags = {
  purchases: false,
  valuation: false,
  inventory: false,
  loans: false,
};

const errorMessages = {
  purchases: "",
  valuation: "",
  inventory: "",
  loans: "",
};

let activeRequestSeq = 0;

function getSubtab() {
  const raw = state.activeReportSubtab;
  const sub = VALID_SUBTABS.includes(raw) ? raw : "purchases";
  if (FINANCIAL_SUBTABS.has(sub) && !can("view_prices_invoices")) {
    return "inventory";
  }
  return sub;
}

function resolveAllowedSubtab() {
  const raw = state.activeReportSubtab;
  const sub = VALID_SUBTABS.includes(raw) ? raw : "purchases";
  if (FINANCIAL_SUBTABS.has(sub) && !can("view_prices_invoices")) {
    if (typeof setReportSubtab === "function") {
      setReportSubtab("inventory", { updateHash: false });
    } else {
      state.activeReportSubtab = "inventory";
    }
    return "inventory";
  }
  return sub;
}

function getLocale() {
  return currentLang() === "en" ? "en-US" : "tr-TR";
}

function formatNumber(val) {
  if (val === null || val === undefined || val === "") return "-";
  const num = Number(val);
  if (Number.isNaN(num)) return "-";
  return num.toLocaleString(getLocale());
}

function formatRate(val) {
  if (val === null || val === undefined || val === "") return "-";
  const num = Number(val);
  if (Number.isNaN(num)) return "-";
  return num.toLocaleString(getLocale(), { minimumFractionDigits: 2, maximumFractionDigits: 4 });
}

function formatPct(val) {
  if (val === null || val === undefined || val === "") return "-";
  const num = Number(val);
  if (Number.isNaN(num)) return "-";
  const sign = num > 0 ? "+" : "";
  return `${sign}${num.toLocaleString(getLocale(), { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%`;
}

function formatSignedPrice(amount, currency) {
  if (amount === null || amount === undefined || amount === "") return "-";
  const num = Number(amount);
  if (Number.isNaN(num)) return "-";
  const sign = num > 0 ? "+" : "";
  return `${sign}${formatPrice(num, currency)}`;
}

function pnlClass(val) {
  if (val === null || val === undefined || val === "") return "";
  const num = Number(val);
  if (Number.isNaN(num) || num === 0) return "";
  return num > 0 ? "reports-positive" : "reports-negative";
}

function buildQueryParams(subtab, { csv = false } = {}) {
  const params = new URLSearchParams();
  const f = filterState[subtab] || {};
  Object.entries(f).forEach(([key, value]) => {
    const clean = String(value ?? "").trim();
    if (clean) params.set(key, clean);
  });
  if (csv) {
    params.set("format", "csv");
    params.set("lang", currentLang());
  }
  return params;
}

function getBrandOptions() {
  const vals = lookupValues("Brands") || [];
  return Array.from(new Set(vals.map((v) => String(v || "").trim()).filter(Boolean)));
}

function getCurrencyOptions() {
  const fromSettings = Array.isArray(state.settings?.active_currencies)
    ? state.settings.active_currencies
    : [];
  const merged = [...fromSettings, ...DEFAULT_CURRENCIES]
    .map((c) => String(c || "").trim().toUpperCase())
    .filter(Boolean);
  return Array.from(new Set(merged));
}

function getLocationOptions() {
  return Array.isArray(state.locations) ? state.locations : [];
}

function formatLocationLabel(row) {
  if (!row || (!row.location_id && !row.location_code && !row.location_name)) {
    return t("reports.unassignedLocation");
  }
  const code = String(row.location_code || "").trim();
  const name = String(row.location_name || "").trim();
  if (code && name) return `${code} - ${name}`;
  return name || code || t("reports.unassignedLocation");
}

function formatItemType(itemType) {
  const raw = String(itemType || "").trim().toLowerCase();
  if (raw === "set") return t("reports.typeSet");
  if (raw === "part") return t("reports.typePart");
  return raw || t("reports.none");
}

function formatEolLabel(status) {
  const key = String(status || "").trim().toLowerCase();
  if (!key) return t("reports.none");
  if (EOL_STATUS_OPTIONS.includes(key)) {
    return t(`eol.${key}`);
  }
  return key;
}

function renderEolBadge(status) {
  const key = String(status || "").trim().toLowerCase();
  if (!key) {
    return `<span class="reports-badge reports-badge-neutral">${esc(t("reports.none"))}</span>`;
  }
  let cls = "reports-badge-neutral";
  if (key === "active") cls = "reports-badge-ok";
  else if (key === "retiring_soon" || key === "rumored") cls = "reports-badge-warn";
  else if (key === "retired") cls = "reports-badge-danger";
  return `<span class="reports-badge ${cls}">${esc(formatEolLabel(key))}</span>`;
}

function renderLoanStatusBadge(row) {
  const status = String(row?.status || "").trim().toLowerCase();
  if (row?.is_overdue || status === "overdue") {
    return `<span class="reports-badge reports-badge-danger">${esc(t("reports.overdueBadge"))}</span>`;
  }
  if (status === "returned") {
    return `<span class="reports-badge reports-badge-ok">${esc(t("reports.statusReturned"))}</span>`;
  }
  return `<span class="reports-badge reports-badge-info">${esc(t("reports.statusActive"))}</span>`;
}

function renderRatesMetaHtml(summary) {
  if (!summary) return "";
  const parts = [];
  const source = String(summary.rates_source || "").trim();
  const fetchedAt = String(summary.rates_fetched_at || "").trim();
  if (source || fetchedAt) {
    parts.push(
      `<div class="reports-meta-note">${esc(
        t("reports.ratesMeta", {
          source: source || "-",
          date: fetchedAt || "-",
        })
      )}</div>`
    );
  }
  const unconverted = Array.isArray(summary.unconverted_currencies)
    ? summary.unconverted_currencies.filter(Boolean)
    : [];
  if (unconverted.length > 0) {
    parts.push(
      `<div class="reports-meta-note"><span class="reports-badge reports-badge-warn">${esc(
        t("reports.unconvertedWarning", { currencies: unconverted.join(", ") })
      )}</span></div>`
    );
  }
  return parts.join("");
}

function renderKpiCard(label, value, sub = "", valueClass = "") {
  const cls = valueClass ? ` ${valueClass}` : "";
  const subHtml = sub ? `<div class="reports-kpi-sub">${esc(sub)}</div>` : "";
  return `
    <div class="reports-kpi-card">
      <div class="reports-kpi-label">${esc(label)}</div>
      <div class="reports-kpi-value${cls}">${esc(value)}</div>
      ${subHtml}
    </div>`;
}

function renderEmptyCard(title = t("reports.emptyTitle"), desc = t("reports.emptyDesc")) {
  return `
    <div class="reports-empty">
      <strong>${esc(title)}</strong>
      <p>${esc(desc)}</p>
    </div>`;
}

function renderFiltersHtml(subtab) {
  const f = filterState[subtab] || {};
  const brands = getBrandOptions();
  const brandOptionsHtml =
    `<option value="">${esc(t("reports.allBrands"))}</option>` +
    brands
      .map(
        (b) =>
          `<option value="${esc(b)}"${f.brand === b ? " selected" : ""}>${esc(tVal(b))}</option>`
      )
      .join("");

  const fields = [];

  if (subtab === "purchases") {
    const currencies = getCurrencyOptions();
    fields.push(`
      <label class="reports-filter-field">
        <span>${esc(t("reports.filterDateFrom"))}</span>
        <input type="date" id="report-date-from" value="${esc(f.date_from)}" />
      </label>`);
    fields.push(`
      <label class="reports-filter-field">
        <span>${esc(t("reports.filterDateTo"))}</span>
        <input type="date" id="report-date-to" value="${esc(f.date_to)}" />
      </label>`);
    fields.push(`
      <label class="reports-filter-field">
        <span>${esc(t("reports.filterBrand"))}</span>
        <select id="report-brand">${brandOptionsHtml}</select>
      </label>`);
    fields.push(`
      <label class="reports-filter-field">
        <span>${esc(t("reports.filterItemType"))}</span>
        <select id="report-item-type">
          <option value="">${esc(t("reports.allTypes"))}</option>
          <option value="set"${f.item_type === "set" ? " selected" : ""}>${esc(t("reports.typeSet"))}</option>
          <option value="part"${f.item_type === "part" ? " selected" : ""}>${esc(t("reports.typePart"))}</option>
        </select>
      </label>`);
    fields.push(`
      <label class="reports-filter-field">
        <span>${esc(t("reports.filterCurrency"))}</span>
        <select id="report-currency">
          <option value="">${esc(t("reports.allCurrencies"))}</option>
          ${currencies
            .map(
              (c) =>
                `<option value="${esc(c)}"${f.currency === c ? " selected" : ""}>${esc(c)}</option>`
            )
            .join("")}
        </select>
      </label>`);
  } else if (subtab === "valuation") {
    fields.push(`
      <label class="reports-filter-field">
        <span>${esc(t("reports.filterBrand"))}</span>
        <select id="report-brand">${brandOptionsHtml}</select>
      </label>`);
    fields.push(`
      <label class="reports-filter-field">
        <span>${esc(t("reports.filterEolStatus"))}</span>
        <select id="report-eol-status">
          <option value="">${esc(t("reports.allEolStatuses"))}</option>
          ${EOL_STATUS_OPTIONS.map(
            (st) =>
              `<option value="${esc(st)}"${f.eol_status === st ? " selected" : ""}>${esc(formatEolLabel(st))}</option>`
          ).join("")}
        </select>
      </label>`);
  } else if (subtab === "inventory") {
    const locs = getLocationOptions();
    fields.push(`
      <label class="reports-filter-field">
        <span>${esc(t("reports.filterBrand"))}</span>
        <select id="report-brand">${brandOptionsHtml}</select>
      </label>`);
    fields.push(`
      <label class="reports-filter-field">
        <span>${esc(t("reports.filterLocation"))}</span>
        <select id="report-location-id">
          <option value="">${esc(t("reports.allLocations"))}</option>
          <option value="unassigned"${f.location_id === "unassigned" ? " selected" : ""}>${esc(t("reports.unassignedLocation"))}</option>
          ${locs
            .map((loc) => {
              const idStr = String(loc.id);
              const label = loc.code ? `${loc.code} - ${loc.name}` : loc.name;
              return `<option value="${esc(idStr)}"${String(f.location_id) === idStr ? " selected" : ""}>${esc(label)}</option>`;
            })
            .join("")}
        </select>
      </label>`);
  } else if (subtab === "loans") {
    fields.push(`
      <label class="reports-filter-field">
        <span>${esc(t("reports.filterStatus"))}</span>
        <select id="report-status">
          <option value="">${esc(t("reports.allStatuses"))}</option>
          <option value="active"${f.status === "active" ? " selected" : ""}>${esc(t("reports.statusActive"))}</option>
          <option value="overdue"${f.status === "overdue" ? " selected" : ""}>${esc(t("reports.statusOverdue"))}</option>
          <option value="returned"${f.status === "returned" ? " selected" : ""}>${esc(t("reports.statusReturned"))}</option>
        </select>
      </label>`);
    fields.push(`
      <label class="reports-filter-field">
        <span>${esc(t("reports.filterDateFrom"))}</span>
        <input type="date" id="report-date-from" value="${esc(f.date_from)}" />
      </label>`);
    fields.push(`
      <label class="reports-filter-field">
        <span>${esc(t("reports.filterDateTo"))}</span>
        <input type="date" id="report-date-to" value="${esc(f.date_to)}" />
      </label>`);
  }

  fields.push(`
    <div class="reports-filter-field">
      <span>&nbsp;</span>
      <button type="button" class="btn btn-secondary btn-sm" data-action="report-reset-filters">${esc(t("reports.resetFiltersBtn"))}</button>
    </div>`);

  return `<div class="reports-filters">${fields.join("")}</div>`;
}

function renderPurchasesBody(data) {
  const s = data.summary || {};
  const baseCur = s.base_currency || data.base_currency || "USD";
  const rows = Array.isArray(data.rows) ? data.rows : [];
  const byCurrency = Array.isArray(s.by_currency) ? s.by_currency : [];
  const byBrand = Array.isArray(s.by_brand) ? s.by_brand : [];

  const kpis = `
    <div class="reports-kpi-grid">
      ${renderKpiCard(t("reports.kpiRowCount"), formatNumber(s.row_count ?? rows.length))}
      ${renderKpiCard(t("reports.kpiTotalQty"), formatNumber(s.total_quantity ?? 0))}
      ${renderKpiCard(t("reports.kpiRecordedTotal"), formatPrice(s.recorded_total_base, baseCur))}
      ${renderKpiCard(t("reports.kpiCurrentTotal"), formatPrice(s.current_total_base, baseCur))}
    </div>`;

  const byCurrencyRows = byCurrency
    .map(
      (item) => `
      <tr>
        <td>${esc(item.currency || "-")}</td>
        <td>${esc(formatNumber(item.count))}</td>
        <td>${esc(formatPrice(item.original_total, item.currency || baseCur))}</td>
      </tr>`
    )
    .join("");

  const byBrandRows = byBrand
    .map(
      (item) => `
      <tr>
        <td>${esc(item.brand ? tVal(item.brand) : t("reports.none"))}</td>
        <td>${esc(formatNumber(item.count))}</td>
        <td>${esc(formatNumber(item.total_quantity))}</td>
        <td>${esc(formatPrice(item.recorded_total_base, baseCur))}</td>
        <td>${esc(formatPrice(item.current_total_base, baseCur))}</td>
      </tr>`
    )
    .join("");

  const breakdownHtml = `
    <div class="reports-breakdown-grid">
      <div class="reports-table-card">
        <div class="reports-card-header">
          <h3>${esc(t("reports.sectionByCurrency"))}</h3>
        </div>
        ${
          byCurrency.length
            ? `<div class="table-wrap"><table>
                <thead><tr>
                  <th>${esc(t("reports.colCurrency"))}</th>
                  <th>${esc(t("reports.colCount"))}</th>
                  <th>${esc(t("reports.colOriginalTotal"))}</th>
                </tr></thead>
                <tbody>${byCurrencyRows}</tbody>
              </table></div>`
            : renderEmptyCard()
        }
      </div>
      <div class="reports-table-card">
        <div class="reports-card-header">
          <h3>${esc(t("reports.sectionByBrand"))}</h3>
        </div>
        ${
          byBrand.length
            ? `<div class="table-wrap"><table>
                <thead><tr>
                  <th>${esc(t("reports.colBrand"))}</th>
                  <th>${esc(t("reports.colCount"))}</th>
                  <th>${esc(t("reports.colQty"))}</th>
                  <th>${esc(t("reports.colRecordedBase"))}</th>
                  <th>${esc(t("reports.colCurrentBase"))}</th>
                </tr></thead>
                <tbody>${byBrandRows}</tbody>
              </table></div>`
            : renderEmptyCard()
        }
      </div>
    </div>`;

  const mainRows = rows
    .map((r) => {
      const rateText = r.used_recorded_rate
        ? `${formatRate(r.purchase_rate)} <span class="reports-badge reports-badge-info">${esc(t("reports.recordedRateBadge"))}</span>`
        : esc(formatRate(r.purchase_rate));
      const invBadge = r.has_invoice
        ? `<span class="reports-badge reports-badge-ok">${esc(t("reports.invoicePresent"))}</span>`
        : `<span class="reports-badge reports-badge-neutral">${esc(t("reports.no"))}</span>`;
      return `
        <tr>
          <td>${esc(formatItemType(r.item_type))}</td>
          <td>${esc(r.code || "-")}</td>
          <td>${esc(r.name || "-")}</td>
          <td>${esc(r.brand ? tVal(r.brand) : t("reports.none"))}</td>
          <td>${esc(formatNumber(r.quantity))}</td>
          <td>${esc(r.purchase_date || "-")}</td>
          <td>${esc(r.seller || "-")}</td>
          <td>${esc(r.source_type ? tVal(r.source_type) : t("reports.none"))}</td>
          <td>${invBadge}</td>
          <td>${esc(formatPrice(r.price, r.currency || baseCur))}</td>
          <td>${esc(r.currency || "-")}</td>
          <td>${rateText}</td>
          <td>${esc(formatPrice(r.recorded_base_total, baseCur))}</td>
          <td>${esc(formatPrice(r.current_base_total, baseCur))}</td>
        </tr>`;
    })
    .join("");

  const listHtml = `
    <div class="reports-table-card">
      <div class="reports-card-header">
        <h3>${esc(t("reports.sectionPurchasesList"))}</h3>
        <span class="reports-badge reports-badge-neutral">${esc(formatNumber(rows.length))}</span>
      </div>
      ${
        rows.length
          ? `<div class="table-wrap"><table>
              <thead><tr>
                <th>${esc(t("reports.colType"))}</th>
                <th>${esc(t("reports.colCode"))}</th>
                <th>${esc(t("reports.colName"))}</th>
                <th>${esc(t("reports.colBrand"))}</th>
                <th>${esc(t("reports.colQty"))}</th>
                <th>${esc(t("reports.colDate"))}</th>
                <th>${esc(t("reports.colSeller"))}</th>
                <th>${esc(t("reports.colSource"))}</th>
                <th>${esc(t("reports.colInvoice"))}</th>
                <th>${esc(t("reports.colPrice"))}</th>
                <th>${esc(t("reports.colCurrency"))}</th>
                <th>${esc(t("reports.colRecordedRate"))}</th>
                <th>${esc(t("reports.colRecordedBase"))}</th>
                <th>${esc(t("reports.colCurrentBase"))}</th>
              </tr></thead>
              <tbody>${mainRows}</tbody>
            </table></div>`
          : renderEmptyCard()
      }
    </div>`;

  return `${kpis}${renderRatesMetaHtml(s)}${breakdownHtml}${listHtml}`;
}

function renderValuationBody(data) {
  const s = data.summary || {};
  const baseCur = s.base_currency || data.base_currency || "USD";
  const rows = Array.isArray(data.rows) ? data.rows : [];
  const eolBreakdown = Array.isArray(s.eol_breakdown) ? s.eol_breakdown : [];
  const totalPnlClass = pnlClass(s.total_profit_loss_base);

  const kpis = `
    <div class="reports-kpi-grid">
      ${renderKpiCard(t("reports.kpiSetCount"), formatNumber(s.set_count ?? 0))}
      ${renderKpiCard(t("reports.kpiValuedCount"), formatNumber(s.valued_count ?? 0))}
      ${renderKpiCard(t("reports.kpiPurchaseTotal"), formatPrice(s.total_purchase_base, baseCur))}
      ${renderKpiCard(t("reports.kpiCurrentValueTotal"), formatPrice(s.total_current_base, baseCur))}
      ${renderKpiCard(
        t("reports.kpiProfitLoss"),
        formatSignedPrice(s.total_profit_loss_base, baseCur),
        s.total_profit_loss_pct !== null && s.total_profit_loss_pct !== undefined
          ? formatPct(s.total_profit_loss_pct)
          : "",
        totalPnlClass
      )}
      ${renderKpiCard(t("reports.kpiAvgCostPerPiece"), formatPrice(s.avg_cost_per_piece_base, baseCur))}
    </div>`;

  const eolRows = eolBreakdown
    .map(
      (item) => `
      <tr>
        <td>${renderEolBadge(item.eol_status)}</td>
        <td>${esc(formatNumber(item.set_count))}</td>
        <td>${esc(formatNumber(item.valued_count))}</td>
        <td>${esc(formatPrice(item.total_purchase_base, baseCur))}</td>
        <td>${esc(formatPrice(item.total_current_base, baseCur))}</td>
      </tr>`
    )
    .join("");

  const eolHtml = `
    <div class="reports-table-card">
      <div class="reports-card-header">
        <h3>${esc(t("reports.sectionEolBreakdown"))}</h3>
      </div>
      ${
        eolBreakdown.length
          ? `<div class="table-wrap"><table>
              <thead><tr>
                <th>${esc(t("reports.colEolStatus"))}</th>
                <th>${esc(t("reports.colSetCount"))}</th>
                <th>${esc(t("reports.kpiValuedCount"))}</th>
                <th>${esc(t("reports.colPurchaseBase"))}</th>
                <th>${esc(t("reports.colCurrentValueBase"))}</th>
              </tr></thead>
              <tbody>${eolRows}</tbody>
            </table></div>`
          : renderEmptyCard()
      }
    </div>`;

  const valRows = rows
    .map((r) => {
      const rowPnlCls = pnlClass(r.profit_loss_base);
      const rowPctCls = pnlClass(r.profit_loss_pct);
      return `
        <tr>
          <td>${esc(r.set_code || "-")}</td>
          <td>${esc(r.set_name || "-")}</td>
          <td>${esc(r.brand ? tVal(r.brand) : t("reports.none"))}</td>
          <td>${esc(formatNumber(r.part_count))}</td>
          <td>${renderEolBadge(r.eol_status)}</td>
          <td>${esc(formatPrice(r.purchase_price, r.currency || baseCur))}</td>
          <td>${esc(formatPrice(r.purchase_base, baseCur))}</td>
          <td>${esc(formatPrice(r.current_value, r.currency || baseCur))}</td>
          <td>${esc(formatPrice(r.current_value_base, baseCur))}</td>
          <td class="${rowPnlCls}">${esc(formatSignedPrice(r.profit_loss_base, baseCur))}</td>
          <td class="${rowPctCls}">${esc(formatPct(r.profit_loss_pct))}</td>
          <td>${esc(formatPrice(r.cost_per_piece_base, baseCur))}</td>
        </tr>`;
    })
    .join("");

  const listHtml = `
    <div class="reports-table-card">
      <div class="reports-card-header">
        <h3>${esc(t("reports.sectionValuationList"))}</h3>
        <span class="reports-badge reports-badge-neutral">${esc(formatNumber(rows.length))}</span>
      </div>
      ${
        rows.length
          ? `<div class="table-wrap"><table>
              <thead><tr>
                <th>${esc(t("reports.colCode"))}</th>
                <th>${esc(t("reports.colName"))}</th>
                <th>${esc(t("reports.colBrand"))}</th>
                <th>${esc(t("reports.colPieceCount"))}</th>
                <th>${esc(t("reports.colEolStatus"))}</th>
                <th>${esc(t("reports.colPurchasePrice"))}</th>
                <th>${esc(t("reports.colPurchaseBase"))}</th>
                <th>${esc(t("reports.colCurrentValue"))}</th>
                <th>${esc(t("reports.colCurrentValueBase"))}</th>
                <th>${esc(t("reports.colProfitLoss"))}</th>
                <th>${esc(t("reports.colProfitLossPct"))}</th>
                <th>${esc(t("reports.colCostPerPiece"))}</th>
              </tr></thead>
              <tbody>${valRows}</tbody>
            </table></div>`
          : renderEmptyCard()
      }
    </div>`;

  return `${kpis}${renderRatesMetaHtml(s)}${eolHtml}${listHtml}`;
}

function renderInventoryBody(data) {
  const s = data.summary || {};
  const byLocation = Array.isArray(data.by_location) ? data.by_location : [];
  const byBrand = Array.isArray(data.by_brand) ? data.by_brand : [];
  const missingSets = Array.isArray(data.missing_sets) ? data.missing_sets : [];

  const kpis = `
    <div class="reports-kpi-grid">
      ${renderKpiCard(t("reports.kpiPartLots"), formatNumber(s.total_part_lots ?? 0))}
      ${renderKpiCard(t("reports.kpiPartQty"), formatNumber(s.total_part_qty ?? 0))}
      ${renderKpiCard(t("reports.kpiSetCount"), formatNumber(s.total_sets ?? 0))}
      ${renderKpiCard(
        t("reports.kpiOpenMissing"),
        formatNumber(s.open_missing_count ?? 0),
        s.open_missing_rows ? formatNumber(s.open_missing_rows) : "",
        Number(s.open_missing_count) > 0 ? "reports-negative" : ""
      )}
      ${renderKpiCard(t("reports.kpiLocationsCount"), formatNumber(s.defined_locations_count ?? 0))}
    </div>`;

  const locRows = byLocation
    .map(
      (item) => `
      <tr>
        <td>${esc(formatLocationLabel(item))}</td>
        <td>${esc(formatNumber(item.part_lots))}</td>
        <td>${esc(formatNumber(item.part_qty))}</td>
        <td>${esc(formatNumber(item.set_count))}</td>
      </tr>`
    )
    .join("");

  const brandRows = byBrand
    .map(
      (item) => `
      <tr>
        <td>${esc(item.brand ? tVal(item.brand) : t("reports.none"))}</td>
        <td>${esc(formatNumber(item.part_lots))}</td>
        <td>${esc(formatNumber(item.part_qty))}</td>
        <td>${esc(formatNumber(item.set_count))}</td>
        <td>${esc(formatNumber(item.open_missing))}</td>
      </tr>`
    )
    .join("");

  const breakdownHtml = `
    <div class="reports-breakdown-grid">
      <div class="reports-table-card">
        <div class="reports-card-header">
          <h3>${esc(t("reports.sectionByLocation"))}</h3>
        </div>
        ${
          byLocation.length
            ? `<div class="table-wrap"><table>
                <thead><tr>
                  <th>${esc(t("reports.colLocation"))}</th>
                  <th>${esc(t("reports.colPartLots"))}</th>
                  <th>${esc(t("reports.colPartQty"))}</th>
                  <th>${esc(t("reports.colSetCount"))}</th>
                </tr></thead>
                <tbody>${locRows}</tbody>
              </table></div>`
            : renderEmptyCard()
        }
      </div>
      <div class="reports-table-card">
        <div class="reports-card-header">
          <h3>${esc(t("reports.sectionByBrand"))}</h3>
        </div>
        ${
          byBrand.length
            ? `<div class="table-wrap"><table>
                <thead><tr>
                  <th>${esc(t("reports.colBrand"))}</th>
                  <th>${esc(t("reports.colPartLots"))}</th>
                  <th>${esc(t("reports.colPartQty"))}</th>
                  <th>${esc(t("reports.colSetCount"))}</th>
                  <th>${esc(t("reports.colOpenMissing"))}</th>
                </tr></thead>
                <tbody>${brandRows}</tbody>
              </table></div>`
            : renderEmptyCard()
        }
      </div>
    </div>`;

  const missingRows = missingSets
    .map(
      (item) => `
      <tr>
        <td>${esc(item.set_code || "-")}</td>
        <td>${esc(item.set_name || "-")}</td>
        <td>${esc(item.brand ? tVal(item.brand) : t("reports.none"))}</td>
        <td>${esc(formatNumber(item.open_missing_rows))}</td>
        <td class="${Number(item.open_missing_count) > 0 ? "reports-negative" : ""}">${esc(formatNumber(item.open_missing_count))}</td>
      </tr>`
    )
    .join("");

  const missingHtml = `
    <div class="reports-table-card">
      <div class="reports-card-header">
        <h3>${esc(t("reports.sectionMissingSets"))}</h3>
        <span class="reports-badge reports-badge-neutral">${esc(formatNumber(missingSets.length))}</span>
      </div>
      ${
        missingSets.length
          ? `<div class="table-wrap"><table>
              <thead><tr>
                <th>${esc(t("reports.colCode"))}</th>
                <th>${esc(t("reports.colName"))}</th>
                <th>${esc(t("reports.colBrand"))}</th>
                <th>${esc(t("reports.colCount"))}</th>
                <th>${esc(t("reports.colOpenMissing"))}</th>
              </tr></thead>
              <tbody>${missingRows}</tbody>
            </table></div>`
          : renderEmptyCard()
      }
    </div>`;

  return `${kpis}${breakdownHtml}${missingHtml}`;
}

function renderLoansBody(data) {
  const s = data.summary || {};
  const loans = Array.isArray(data.loans) ? data.loans : [];
  const removals = Array.isArray(data.removals) ? data.removals : [];

  const kpis = `
    <div class="reports-kpi-grid">
      ${renderKpiCard(t("reports.kpiActiveLoans"), formatNumber(s.active_loans ?? 0))}
      ${renderKpiCard(
        t("reports.kpiOverdueLoans"),
        formatNumber(s.overdue_loans ?? 0),
        "",
        Number(s.overdue_loans) > 0 ? "reports-negative" : ""
      )}
      ${renderKpiCard(t("reports.kpiReturnedLoans"), formatNumber(s.returned_loans ?? 0))}
      ${renderKpiCard(t("reports.kpiTotalRemovals"), formatNumber(s.total_removals ?? 0))}
      ${renderKpiCard(t("reports.kpiTradeCount"), formatNumber(s.trade_count ?? 0))}
    </div>`;

  const loanRows = loans
    .map(
      (r) => `
      <tr>
        <td>${esc(formatItemType(r.item_type))}</td>
        <td>${esc(r.item_name || "-")}</td>
        <td>${esc(r.brand ? tVal(r.brand) : t("reports.none"))}</td>
        <td>${esc(r.borrower || "-")}</td>
        <td>${esc(formatNumber(r.quantity))}</td>
        <td>${esc(r.loan_date || "-")}</td>
        <td>${esc(r.due_date || "-")}</td>
        <td>${esc(r.return_date || "-")}</td>
        <td>${renderLoanStatusBadge(r)}</td>
        <td>${esc(r.notes || "-")}</td>
      </tr>`
    )
    .join("");

  const loansHtml = `
    <div class="reports-table-card">
      <div class="reports-card-header">
        <h3>${esc(t("reports.sectionLoansList"))}</h3>
        <span class="reports-badge reports-badge-neutral">${esc(formatNumber(loans.length))}</span>
      </div>
      ${
        loans.length
          ? `<div class="table-wrap"><table>
              <thead><tr>
                <th>${esc(t("reports.colType"))}</th>
                <th>${esc(t("reports.colName"))}</th>
                <th>${esc(t("reports.colBrand"))}</th>
                <th>${esc(t("reports.colBorrower"))}</th>
                <th>${esc(t("reports.colQty"))}</th>
                <th>${esc(t("reports.colDate"))}</th>
                <th>${esc(t("reports.colDueDate"))}</th>
                <th>${esc(t("reports.colReturnDate"))}</th>
                <th>${esc(t("reports.colStatus"))}</th>
                <th>${esc(t("reports.colNotes"))}</th>
              </tr></thead>
              <tbody>${loanRows}</tbody>
            </table></div>`
          : renderEmptyCard()
      }
    </div>`;

  const removalRows = removals
    .map((r) => {
      const badges = [];
      if (r.is_trade) {
        badges.push(`<span class="reports-badge reports-badge-info">${esc(t("reports.tradeBadge"))}</span>`);
      }
      if (r.is_restored) {
        badges.push(`<span class="reports-badge reports-badge-ok">${esc(t("reports.restoredBadge"))}</span>`);
      }
      const tradeCell = r.is_trade
        ? `${badges.join(" ")}${r.trade_counterpart ? ` ${esc(r.trade_counterpart)}` : ""}`
        : badges.length
          ? badges.join(" ")
          : `<span class="reports-badge reports-badge-neutral">${esc(t("reports.no"))}</span>`;
      return `
        <tr>
          <td>${esc(formatItemType(r.item_type))}</td>
          <td>${esc(r.item_name || "-")}</td>
          <td>${esc(r.brand ? tVal(r.brand) : t("reports.none"))}</td>
          <td>${esc(formatNumber(r.quantity))}</td>
          <td>${esc(r.reason ? tVal(r.reason) : t("reports.none"))}</td>
          <td>${esc(r.person || "-")}</td>
          <td>${esc(r.date || "-")}</td>
          <td>${tradeCell}</td>
          <td>${esc(r.notes || "-")}</td>
        </tr>`;
    })
    .join("");

  const removalsHtml = `
    <div class="reports-table-card">
      <div class="reports-card-header">
        <h3>${esc(t("reports.sectionRemovalsList"))}</h3>
        <span class="reports-badge reports-badge-neutral">${esc(formatNumber(removals.length))}</span>
      </div>
      ${
        removals.length
          ? `<div class="table-wrap"><table>
              <thead><tr>
                <th>${esc(t("reports.colType"))}</th>
                <th>${esc(t("reports.colName"))}</th>
                <th>${esc(t("reports.colBrand"))}</th>
                <th>${esc(t("reports.colQty"))}</th>
                <th>${esc(t("reports.colReason"))}</th>
                <th>${esc(t("reports.colPerson"))}</th>
                <th>${esc(t("reports.colDate"))}</th>
                <th>${esc(t("reports.colTrade"))}</th>
                <th>${esc(t("reports.colNotes"))}</th>
              </tr></thead>
              <tbody>${removalRows}</tbody>
            </table></div>`
          : renderEmptyCard()
      }
    </div>`;

  return `${kpis}${loansHtml}${removalsHtml}`;
}

function bindFilterEvents(root) {
  if (!root || root.dataset.reportsBound === "1") return;
  root.dataset.reportsBound = "1";
  root.addEventListener("change", (ev) => {
    const target = ev.target;
    if (!target || !target.id) return;
    const subtab = getSubtab();
    const f = filterState[subtab];
    if (!f) return;

    const fieldMap = {
      "report-date-from": "date_from",
      "report-date-to": "date_to",
      "report-brand": "brand",
      "report-item-type": "item_type",
      "report-currency": "currency",
      "report-eol-status": "eol_status",
      "report-location-id": "location_id",
      "report-status": "status",
    };

    const key = fieldMap[target.id];
    if (!key) return;
    f[key] = target.value || "";
    dirtyFlags[subtab] = true;
    loadAndRenderReports(true);
  });
}

export function markReportsDirty() {
  VALID_SUBTABS.forEach((sub) => {
    dirtyFlags[sub] = true;
    reportCache[sub] = null;
    errorMessages[sub] = "";
  });
}

export function renderReportsView() {
  const root = document.getElementById("reports-root");
  if (!root) return;
  bindFilterEvents(root);

  const subtab = resolveAllowedSubtab();
  const canViewPrices = can("view_prices_invoices");
  const canExport = can("export_data");

  const subtabItems = [];
  if (canViewPrices) {
    subtabItems.push({ id: "purchases", label: t("reports.subtabPurchases") });
    subtabItems.push({ id: "valuation", label: t("reports.subtabValuation") });
  }
  subtabItems.push({ id: "inventory", label: t("reports.subtabInventory") });
  subtabItems.push({ id: "loans", label: t("reports.subtabLoans") });

  const subtabsHtml = subtabItems
    .map(
      (item) =>
        `<button type="button" class="reports-subtab${item.id === subtab ? " active" : ""}" data-action="report-subtab" data-subtab="${esc(item.id)}">${esc(item.label)}</button>`
    )
    .join("");

  const activeSubtabLabel =
    subtabItems.find((i) => i.id === subtab)?.label || t("reports.title");

  let bodyHtml = "";
  if (FINANCIAL_SUBTABS.has(subtab) && !canViewPrices) {
    bodyHtml = `<div class="reports-error">${esc(t("reports.noPermission"))}</div>`;
  } else if (loadingFlags[subtab]) {
    bodyHtml = `<div class="reports-loading">${esc(t("reports.loading"))}</div>`;
  } else if (errorMessages[subtab]) {
    bodyHtml = `<div class="reports-error">${esc(
      t("reports.errorPrefix", { error: errorMessages[subtab] })
    )}</div>`;
  } else if (!reportCache[subtab]) {
    bodyHtml = renderEmptyCard();
  } else if (subtab === "purchases") {
    bodyHtml = renderPurchasesBody(reportCache.purchases);
  } else if (subtab === "valuation") {
    bodyHtml = renderValuationBody(reportCache.valuation);
  } else if (subtab === "inventory") {
    bodyHtml = renderInventoryBody(reportCache.inventory);
  } else if (subtab === "loans") {
    bodyHtml = renderLoansBody(reportCache.loans);
  }

  root.innerHTML = `
    <div class="reports-shell">
      <div class="reports-print-title">
        <strong>${esc(t("reports.printTitle"))} — ${esc(activeSubtabLabel)}</strong>
        <div>${esc(t("reports.printSubtitleDate", { date: todayISO() }))}</div>
      </div>
      <div class="reports-header">
        <div class="reports-header-copy">
          <h2>${esc(t("reports.title"))}</h2>
          <p>${esc(t("reports.subtitle"))}</p>
        </div>
        <div class="reports-actions">
          <button type="button" class="btn btn-secondary btn-sm" data-action="report-refresh">${esc(t("reports.refreshBtn"))}</button>
          <button type="button" class="btn btn-secondary btn-sm" data-action="report-print">${esc(t("reports.printBtn"))}</button>
          ${
            canExport
              ? `<button type="button" class="btn btn-primary btn-sm" data-action="report-export-csv">${esc(t("reports.exportCsvBtn"))}</button>`
              : ""
          }
        </div>
      </div>
      <div class="reports-subtabs">${subtabsHtml}</div>
      ${renderFiltersHtml(subtab)}
      ${bodyHtml}
    </div>`;

  const activeSubtab = root.querySelector(".reports-subtab.active");
  if (typeof activeSubtab?.scrollIntoView === "function") activeSubtab.scrollIntoView({ inline: "center", block: "nearest", behavior: "instant" });
}

export async function loadAndRenderReports(force = false) {
  const subtab = resolveAllowedSubtab();
  if (!force && !dirtyFlags[subtab] && reportCache[subtab]) {
    renderReportsView();
    return;
  }

  const reqSeq = ++activeRequestSeq;
  loadingFlags[subtab] = true;
  errorMessages[subtab] = "";
  renderReportsView();

  try {
    const qs = buildQueryParams(subtab).toString();
    const url = qs ? `/api/reports/${subtab}?${qs}` : `/api/reports/${subtab}`;
    const data = await api(url);
    if (reqSeq !== activeRequestSeq) return;
    reportCache[subtab] = data;
    dirtyFlags[subtab] = false;
    errorMessages[subtab] = "";
  } catch (err) {
    if (reqSeq !== activeRequestSeq) return;
    errorMessages[subtab] = err?.message || t("reports.emptyDesc");
  } finally {
    if (reqSeq === activeRequestSeq) {
      loadingFlags[subtab] = false;
      renderReportsView();
    }
  }
}

export function exportActiveReportCsv() {
  if (!can("export_data")) {
    showToast(t("reports.noPermission"), true);
    return;
  }
  const subtab = resolveAllowedSubtab();
  const qs = buildQueryParams(subtab, { csv: true }).toString();
  const url = `/api/reports/${subtab}?${qs}`;

  fetch(url, {
    headers: {
      "Accept-Language": currentLang(),
    },
  })
    .then(async (res) => {
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        const msg = errData.error || t("reports.exportError");
        throw new Error(msg);
      }
      const blob = await res.blob();
      const stamp = todayISO().replace(/-/g, "");
      const objUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = objUrl;
      a.download = `report_${subtab}_${stamp}.csv`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(objUrl), 1000);
    })
    .catch((err) => {
      showToast(err?.message || t("reports.exportError"), true);
    });
}

export function resetActiveReportFilters() {
  const subtab = resolveAllowedSubtab();
  const f = filterState[subtab];
  if (f) {
    Object.keys(f).forEach((k) => {
      f[k] = "";
    });
  }
  dirtyFlags[subtab] = true;
  loadAndRenderReports(true);
}
