import { api } from "../api.js";
import {
  can,
  currentLang,
  resetMissingFilters,
  resetPartsFilters,
  resetSetsFilters,
  setActiveTab,
  setTakipSubtab,
  state,
  t,
  tVal,
} from "../state.js";
import { esc, formatPrice, trLower } from "../utils.js";

function formatNewsDate(isoStr, fallbackRaw) {
  if (isoStr) {
    const dt = new Date(isoStr);
    if (!Number.isNaN(dt.getTime())) {
      const locale = currentLang() === "en" ? "en-US" : "tr-TR";
      return new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeStyle: "short" }).format(dt);
    }
  }
  return fallbackRaw || "";
}

function renderRssFiltersAndStatus() {
  const selectEl = document.getElementById("rss-filter-source");
  if (selectEl) {
    const prev = selectEl.value;
    const sourcesMap = new Map();
    (state.rssSourcesStatus || []).forEach((s) => sourcesMap.set(s.id, s.name));
    (state.rssItems || []).forEach((i) => {
      if (i.source_id && !sourcesMap.has(i.source_id)) {
        sourcesMap.set(i.source_id, i.source_name || i.source_id);
      }
    });
    selectEl.innerHTML =
      `<option value="" data-i18n="rss.allSources">${esc(t("rss.allSources"))}</option>` +
      Array.from(sourcesMap.entries())
        .map(([sid, sname]) => `<option value="${esc(sid)}">${esc(sname)}</option>`)
        .join("");
    if (prev && sourcesMap.has(prev)) selectEl.value = prev;
  }

  const statusEl = document.getElementById("rss-source-status");
  if (statusEl) {
    const statuses = state.rssSourcesStatus || [];
    if (!statuses.length) {
      statusEl.classList.add("hidden");
      statusEl.innerHTML = "";
    } else {
      statusEl.classList.remove("hidden");
      statusEl.innerHTML = statuses
        .map((s) =>
          s.ok
            ? `<span class="news-status-pill ok">${esc(t("rss.sourceOkCount", { name: s.name, count: s.count ?? 0 }))}</span>`
            : `<span class="news-status-pill err" title="${esc(s.error || "")}">${esc(t("rss.sourceErrorBadge", { name: s.name }))}</span>`
        )
        .join("");
    }
  }
}

export function renderRssCard() {
  const manageBtn = document.querySelector('#rss-news-card [data-action="open-rss-settings"]');
  if (manageBtn) manageBtn.classList.toggle("hidden", !can("manage_integrations"));

  const body = document.getElementById("rss-news-body");
  if (!body) return;
  if (!state.rssItems.length) {
    body.innerHTML = `<p class="muted">${esc(t("integrations.newsEmpty"))}</p>`;
    return;
  }
  const q = trLower((document.getElementById("rss-search")?.value || "").trim());
  const srcFilter = document.getElementById("rss-filter-source")?.value || "";
  const filtered = state.rssItems.filter((item) => {
    if (srcFilter && item.source_id !== srcFilter) return false;
    if (q) {
      const hay = trLower(`${item.title || ""} ${item.summary || ""} ${item.source_name || ""}`);
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  if (!filtered.length) {
    body.innerHTML = `<p class="muted">${esc(t("rss.noFilterResults"))}</p>`;
    return;
  }

  body.innerHTML = filtered
    .map((item) => {
      const safeLink = /^https?:\/\//i.test(item.link || "") ? item.link : "#";
      const dateText = formatNewsDate(item.published_iso, item.published);
      return `
      <article class="news-item">
        <a href="${esc(safeLink)}" target="_blank" rel="noopener noreferrer">${esc(item.title)}</a>
        <div class="news-meta">${esc(item.source_name)}${dateText ? ` · ${esc(dateText)}` : ""}</div>
        ${item.summary ? `<div class="cell-sub">${esc(item.summary)}</div>` : ""}
      </article>`;
    })
    .join("");
}

export async function loadRssNews(forceRefresh = false) {
  const body = document.getElementById("rss-news-body");
  if (!body) return;
  body.innerHTML = `<p class="muted">${esc(t("common.loading"))}</p>`;
  try {
    const url = forceRefresh ? "/api/integrations/rss?refresh=1" : "/api/integrations/rss";
    const res = await api(url);
    state.rssItems = res.items || [];
    state.rssSourcesStatus = res.sources || [];
    state.rssLoaded = true;
    renderRssFiltersAndStatus();
    renderRssCard();
  } catch (err) {
    body.innerHTML = `<p class="muted">${esc(err.message)}</p>`;
  }
}

const EOL_ORDER = ["active", "retiring_soon", "retired", "rumored", "unknown", "none"];
const SUPPORTED_CURRENCIES = ["USD", "EUR", "GBP", "TRY"];

function resolveRateProviderLabel(meta) {
  if (!meta || typeof meta !== "object") return "-";
  const raw = String(meta.provider || meta.source || "").trim().toLowerCase();
  if (meta.offline_fallback && (!raw || raw === "offline" || raw === "offline_fallback" || raw === "none")) {
    return t("portfolio.provider_offline");
  }
  if (raw === "frankfurter") return t("portfolio.provider_frankfurter");
  if (raw === "tcmb") return t("portfolio.provider_tcmb");
  if (raw === "manual") return t("portfolio.provider_manual");
  if (raw === "offline" || raw === "offline_fallback") return t("portfolio.provider_offline");
  if (meta.offline_fallback) return `${t("portfolio.provider_offline")}${meta.source ? ` (${meta.source})` : ""}`;
  return meta.source || meta.provider || "-";
}

function buildActiveRatesChipsHtml(rates, baseCurr) {
  if (!rates || typeof rates !== "object") return "";
  const normBase = String(baseCurr || "USD").toUpperCase();
  const activeCurrencies =
    Array.isArray(state.settings?.active_currencies) && state.settings.active_currencies.length
      ? state.settings.active_currencies
      : SUPPORTED_CURRENCIES;
  const chips = [];
  for (const raw of activeCurrencies) {
    const cur = String(raw || "").trim().toUpperCase();
    if (!cur || cur === normBase) continue;
    const r = Number(rates[cur]);
    if (!Number.isFinite(r) || r <= 0) continue;
    const inverse = 1 / r;
    const decimals = inverse < 0.1 ? 4 : 2;
    chips.push(`<span class="settings-rate-chip">${esc(`1 ${cur} = ${inverse.toFixed(decimals)} ${normBase}`)}</span>`);
  }
  return chips.join("");
}

function formatSignedPnl(amount, pct, currency) {
  if (amount === null || amount === undefined || Number.isNaN(Number(amount))) {
    return `<span class="muted">-</span>`;
  }
  const num = Number(amount);
  const sign = num > 0 ? "+" : "";
  const cls = num > 0 ? "pnl-pos" : num < 0 ? "pnl-neg" : "";
  const pctStr = pct !== null && pct !== undefined && !Number.isNaN(Number(pct))
    ? ` (${Number(pct) > 0 ? "+" : ""}${Number(pct).toFixed(1)}%)`
    : "";
  return `<span class="${cls}">${esc(`${sign}${formatPrice(num, currency)}${pctStr}`)}</span>`;
}

export function renderPortfolioCard() {
  const card = document.getElementById("portfolio-card");
  if (!card) return;
  const p = state.portfolio;
  if (!can("view_prices_invoices") || !p) {
    card.classList.add("hidden");
    card.innerHTML = "";
    return;
  }

  const baseCurr = p.base_currency || state.settings?.base_currency || "USD";
  const meta = p.rates_meta || {};
  const statusBadges = [];
  if (meta.stale) {
    statusBadges.push(`<span class="pill pill-warn">${esc(t("portfolio.ratesStale"))}</span>`);
  }
  if (meta.offline_fallback) {
    statusBadges.push(`<span class="pill pill-warn">${esc(t("portfolio.ratesOffline"))}</span>`);
  }

  const eolCounts = p.eol_counts && typeof p.eol_counts === "object" ? p.eol_counts : {};
  const eolPillsHtml = EOL_ORDER
    .map((key) => {
      const count = Number(eolCounts[key] ?? (key === "none" ? eolCounts[""] : 0) ?? 0);
      if (count <= 0) return "";
      return `<span class="eol-pill eol-pill-${esc(key)}">${esc(t(`eol.${key}`))}: <strong>${esc(count)}</strong></span>`;
    })
    .filter(Boolean)
    .join("");

  const unconverted = Array.isArray(p.unconverted_currencies) ? p.unconverted_currencies.filter(Boolean) : [];
  const unconvertedHtml = unconverted.length > 0
    ? `<div class="portfolio-warning">${esc(t("portfolio.unconvertedWarning", { currencies: unconverted.join(", ") }))}</div>`
    : "";

  const rateChipsHtml = buildActiveRatesChipsHtml(meta.rates, baseCurr);
  const activeRatesHtml = rateChipsHtml
    ? `<div class="portfolio-rates-strip"><span class="muted">${esc(t("portfolio.activeRatesLabel"))}:</span> ${rateChipsHtml}</div>`
    : "";

  const sourceLabel = resolveRateProviderLabel(meta);
  const sourceStr = meta.source || meta.provider || meta.date || meta.offline_fallback
    ? `<div class="portfolio-footer muted">${esc(t("portfolio.ratesSource", { source: sourceLabel, date: meta.date || (meta.fetched_at ? String(meta.fetched_at).slice(0, 10) : "-") }))}</div>`
    : "";

  const isEmpty = !p.sets_total_count && !p.total_purchase_cost && !p.parts_cost_total;
  const pnlVal = p.total_profit_loss;
  const pnlCls = Number(pnlVal) > 0 ? "pnl-pos" : Number(pnlVal) < 0 ? "pnl-neg" : "";
  const hasRecordedRates = Number(p.recorded_rates_used_count || 0) > 0;
  const recordedCostHtml = hasRecordedRates && p.recorded_purchase_cost != null
    ? `<div class="portfolio-stat-recorded">${esc(t("portfolio.recordedCostSub", { value: formatPrice(p.recorded_purchase_cost, baseCurr) }))}</div>`
    : "";
  const recordedPnlNum = p.recorded_profit_loss != null ? Number(p.recorded_profit_loss) : NaN;
  const recordedPnlHtml = hasRecordedRates && Number.isFinite(recordedPnlNum)
    ? `<div class="portfolio-stat-recorded">${esc(t("portfolio.recordedPnlSub", { value: `${recordedPnlNum >= 0 ? "+" : ""}${formatPrice(recordedPnlNum, baseCurr)}` }))}</div>`
    : "";

  card.classList.remove("hidden");
  card.innerHTML = `
    <div class="portfolio-card-head">
      <div class="portfolio-title-wrap">
        <h2>${esc(t("portfolio.title"))}</h2>
        <span class="pill pill-info">${esc(t("portfolio.baseCurrency"))}: ${esc(baseCurr)}</span>
        ${statusBadges.join("")}
      </div>
      <button type="button" id="btn-refresh-rates" class="btn btn-secondary btn-sm" data-action="refresh-rates">${esc(t("portfolio.refreshRates"))}</button>
    </div>
    ${
      isEmpty
        ? `<p class="muted">${esc(t("portfolio.empty"))}</p>`
        : `<div class="portfolio-grid">
             <div class="portfolio-stat">
               <div class="portfolio-stat-label">${esc(t("portfolio.totalPurchaseCost"))}</div>
               <div class="portfolio-stat-value">${esc(formatPrice(p.total_purchase_cost, baseCurr))}</div>
               ${recordedCostHtml}
             </div>
             <div class="portfolio-stat">
               <div class="portfolio-stat-label">${esc(t("portfolio.totalCurrentValue"))}</div>
               <div class="portfolio-stat-value">${esc(formatPrice(p.total_current_value, baseCurr))}</div>
             </div>
             <div class="portfolio-stat">
               <div class="portfolio-stat-label">${esc(t("portfolio.profitLoss"))}</div>
               <div class="portfolio-stat-value ${pnlCls}">${formatSignedPnl(pnlVal, p.total_profit_loss_pct, baseCurr)}</div>
               ${recordedPnlHtml}
             </div>
             <div class="portfolio-stat">
               <div class="portfolio-stat-label">${esc(t("portfolio.avgPricePerPiece"))}</div>
               <div class="portfolio-stat-value">${esc(formatPrice(p.avg_price_per_piece, baseCurr))}</div>
             </div>
             <div class="portfolio-stat">
               <div class="portfolio-stat-label">${esc(t("portfolio.partsCostTotal"))}</div>
               <div class="portfolio-stat-value">${esc(formatPrice(p.parts_cost_total, baseCurr))}</div>
             </div>
             <div class="portfolio-stat">
               <div class="portfolio-stat-label">${esc(t("portfolio.eolBreakdown"))}</div>
               <div class="portfolio-stat-sub">${esc(t("portfolio.valuedSets", { valued: p.sets_valued_count ?? 0, total: p.sets_total_count ?? 0 }))}</div>
             </div>
           </div>
           ${eolPillsHtml ? `<div class="eol-pills">${eolPillsHtml}</div>` : ""}`
    }
    ${unconvertedHtml}
    ${activeRatesHtml}
    ${sourceStr}`;
}

export function renderSummary({ renderParts, renderSets, renderMissing } = {}) {
  const manageBtn = document.querySelector('#rss-news-card [data-action="open-rss-settings"]');
  if (manageBtn) manageBtn.classList.toggle("hidden", !can("manage_integrations"));

  const k = state.summary.kpis;
  const activeLoans = k.active_loans ?? 0;
  const overdueLoans = k.overdue_loans ?? 0;

  const cards = [
    {
      label: t("summary.kpi_part_rows"),
      value: k.part_entries,
      desc: t("summary.kpi_part_rows_desc"),
      action: () => {
        resetPartsFilters();
        if (renderParts) renderParts();
        setActiveTab("parcalar");
      },
    },
    {
      label: t("summary.kpi_total_parts"),
      value: k.total_parts_in_stock,
      desc: k.loaned_parts > 0
        ? t("summary.kpi_total_parts_split", { onHand: k.on_hand_parts, onLoan: k.loaned_parts })
        : t("summary.kpi_total_parts_desc"),
      action: () => {
        resetPartsFilters();
        if (renderParts) renderParts();
        setActiveTab("parcalar");
      },
    },
    {
      label: t("summary.kpi_total_sets"),
      value: k.total_sets,
      desc: t("summary.kpi_total_sets_desc"),
      action: () => {
        resetSetsFilters();
        if (renderSets) renderSets();
        setActiveTab("setler");
      },
    },
    {
      label: t("summary.kpi_complete_sets"),
      value: k.complete_sets,
      desc: t("summary.kpi_complete_sets_desc"),
      action: () => {
        resetSetsFilters();
        document.getElementById("sets-filter-completeness").value = "Complete";
        if (renderSets) renderSets();
        setActiveTab("setler");
      },
    },
    {
      label: t("summary.kpi_incomplete_sets"),
      value: k.incomplete_sets,
      desc: t("summary.kpi_incomplete_sets_desc"),
      warn: k.incomplete_sets > 0,
      action: () => {
        resetSetsFilters();
        document.getElementById("sets-filter-completeness").value = "Missing Parts";
        if (renderSets) renderSets();
        setActiveTab("setler");
      },
    },
    {
      label: t("summary.kpi_unknown_rows"),
      value: k.unknown_set_entries,
      desc: t("summary.kpi_unknown_rows_desc"),
      warn: k.unknown_set_entries > 0,
      action: () => {
        resetPartsFilters();
        document.getElementById("parts-filter-connection").value = "Unknown (Unspecified Set)";
        if (renderParts) renderParts();
        setActiveTab("parcalar");
      },
    },
    {
      label: t("summary.kpi_unknown_qty"),
      value: k.unknown_set_part_qty,
      desc: t("summary.kpi_unknown_qty_desc"),
      warn: k.unknown_set_part_qty > 0,
      action: () => {
        resetPartsFilters();
        document.getElementById("parts-filter-connection").value = "Unknown (Unspecified Set)";
        if (renderParts) renderParts();
        setActiveTab("parcalar");
      },
    },
    {
      label: t("summary.kpi_open_missing"),
      value: k.open_missing_parts,
      desc: t("summary.kpi_open_missing_desc"),
      warn: k.open_missing_parts > 0,
      action: () => {
        resetMissingFilters();
        if (renderMissing) renderMissing();
        setActiveTab("eksikler");
      },
    },
    {
      label: t("summary.kpi_active_loans"),
      value: activeLoans,
      desc: overdueLoans > 0
        ? t("summary.kpi_active_loans_overdue_desc", { count: overdueLoans })
        : t("summary.kpi_active_loans_desc"),
      warn: activeLoans > 0,
      action: () => {
        setTakipSubtab("loans");
        setActiveTab("takip");
      },
    },
  ];

  state.kpiActions = cards.map((c) => c.action);

  const kpiGrid = document.getElementById("kpi-grid");
  kpiGrid.innerHTML = cards
    .map(
      (c, i) => `
      <div class="kpi-card ${c.warn ? "kpi-warn" : ""}" data-action="kpi-click" data-kpi-idx="${i}">
        <div class="kpi-label">${esc(c.label)}</div>
        <div class="kpi-value">${esc(c.value)}</div>
        <div class="kpi-desc">${esc(c.desc)}</div>
      </div>`
    )
    .join("");

  renderPortfolioCard();

  const allBrands = Array.isArray(state.summary.brand_breakdown) ? state.summary.brand_breakdown : [];
  const activeBrands = allBrands.filter((b) => b.part_quantity > 0 || b.set_count > 0 || b.open_missing_count > 0);
  const visibleBrands = activeBrands.length ? activeBrands : allBrands;

  const tbody = document.querySelector("#brand-summary-table tbody");
  const tfoot = document.querySelector("#brand-summary-table tfoot");
  tbody.innerHTML = visibleBrands
    .map(
      (b) => `
      <tr>
        <td><strong>${esc(tVal(b.brand))}</strong></td>
        <td class="num">${esc(b.part_quantity)}</td>
        <td class="num">${esc(b.set_count)}</td>
        <td class="num">${esc(b.open_missing_count)}</td>
      </tr>`
    )
    .join("");
  const totals = state.summary.brand_totals;
  tfoot.innerHTML = `
    <tr>
      <td>${esc(t("common.total"))}</td>
      <td class="num">${esc(totals.part_quantity)}</td>
      <td class="num">${esc(totals.set_count)}</td>
      <td class="num">${esc(totals.open_missing_count)}</td>
    </tr>`;

  const maxQty = Math.max(1, ...visibleBrands.map((b) => b.part_quantity));
  document.getElementById("brand-chart").innerHTML = visibleBrands
    .map((b) => {
      const pct = Math.round((b.part_quantity / maxQty) * 100);
      return `
        <div class="bar-row">
          <span>${esc(tVal(b.brand))}</span>
          <div class="bar-track"><div class="bar-fill" style="width:${pct}%"></div></div>
          <span class="bar-val">${esc(b.part_quantity)}</span>
        </div>`;
    })
    .join("");
}
