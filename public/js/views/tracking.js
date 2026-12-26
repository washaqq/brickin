import { api, loadAll } from "../api.js";
import { can, currentLang, state, t, tVal, uiState } from "../state.js";
import { esc, formatPrice, photoThumbCell, showToast, todayISO } from "../utils.js";

function isoDateFromParts(year, month, day) {
  return `${String(year).padStart(4, "0")}-${String(month + 1).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

export function shiftCalendarMonth(delta) {
  const dt = new Date(uiState.calendarYear, uiState.calendarMonth + delta, 1);
  uiState.calendarYear = dt.getFullYear();
  uiState.calendarMonth = dt.getMonth();
  renderLoanCalendar();
}

export function resetCalendarToday() {
  const now = new Date();
  uiState.calendarYear = now.getFullYear();
  uiState.calendarMonth = now.getMonth();
  renderLoanCalendar();
}

export function renderLoanCalendar() {
  const root = document.getElementById("loan-calendar-root");
  const datedLoans = state.loans.filter((l) => Boolean(l.expected_return_date));
  const activeDatedLoans = datedLoans.filter((l) => l.status !== "Returned");
  const activeUndatedCount = state.loans.filter(
    (l) => l.status !== "Returned" && !l.expected_return_date
  ).length;

  const calBadge = document.getElementById("subbadge-calendar");
  if (calBadge) calBadge.textContent = String(activeDatedLoans.length);
  if (!root) return;

  const loansByDate = new Map();
  datedLoans.forEach((l) => {
    const key = String(l.expected_return_date).slice(0, 10);
    if (!loansByDate.has(key)) loansByDate.set(key, []);
    loansByDate.get(key).push(l);
  });

  const year = uiState.calendarYear;
  const month = uiState.calendarMonth;
  const locale = currentLang() === "en" ? "en-US" : "tr-TR";
  const monthLabel = new Intl.DateTimeFormat(locale, { month: "long", year: "numeric" }).format(
    new Date(year, month, 1)
  );

  // Monday-first 7 weekday labels
  const weekdayFmt = new Intl.DateTimeFormat(locale, { weekday: "short" });
  const weekdayLabels = Array.from({ length: 7 }, (_, i) =>
    weekdayFmt.format(new Date(Date.UTC(2024, 0, 1 + i))) // 2024-01-01 is Monday
  );

  const firstDayDow = (new Date(year, month, 1).getDay() + 6) % 7; // 0 = Mon .. 6 = Sun
  const daysInMonth = new Date(year, month + 1, 0).getDate();
  const totalCells = Math.ceil((firstDayDow + daysInMonth) / 7) * 7;
  const nowLocal = new Date();
  const todayStr = isoDateFromParts(
    nowLocal.getFullYear(),
    nowLocal.getMonth(),
    nowLocal.getDate()
  );

  const cellsHtml = [];
  for (let i = 0; i < totalCells; i++) {
    const cellDate = new Date(year, month, 1 - firstDayDow + i);
    const cYear = cellDate.getFullYear();
    const cMonth = cellDate.getMonth();
    const cDay = cellDate.getDate();
    const iso = isoDateFromParts(cYear, cMonth, cDay);
    const inMonth = cMonth === month;
    const isToday = iso === todayStr;
    const dayLoans = loansByDate.get(iso) || [];

    const eventsHtml = dayLoans
      .map((l) => {
        const isReturned = l.status === "Returned";
        const cls = isReturned ? "is-returned" : l.is_overdue ? "is-overdue" : "is-due";
        const detailAction = l.item_type === "set" ? "detail-set" : "detail-part";
        const titleText = `${l.item_name || l.item_id} · ${l.recipient_or_location} (${l.quantity})`;
        return `<button type="button" class="loan-cal-event ${cls}" data-action="${detailAction}" data-id="${esc(l.item_id)}" title="${esc(titleText)}">${esc(l.item_name || l.item_id)} · ${esc(l.recipient_or_location)}</button>`;
      })
      .join("");

    cellsHtml.push(`
      <div class="loan-cal-cell ${inMonth ? "" : "is-other-month"} ${isToday ? "is-today" : ""}">
        <div class="loan-cal-day">${cDay}</div>
        <div class="loan-cal-events">${eventsHtml}</div>
      </div>`);
  }

  const sortedAgenda = [...activeDatedLoans].sort((a, b) =>
    String(a.expected_return_date).localeCompare(String(b.expected_return_date))
  );

  const canManageLoans = can("manage_loans");
  const agendaHtml = sortedAgenda.length
    ? `<ul class="loan-agenda-list">
        ${sortedAgenda
          .map((l) => {
            const detailAction = l.item_type === "set" ? "detail-set" : "detail-part";
            const statusBadge = l.is_overdue
              ? `<span class="pill pill-danger">${esc(t("common.overdue_badge"))}</span>`
              : `<span class="pill pill-warn">${esc(t("common.on_loan_badge"))}</span>`;
            return `
            <li class="loan-agenda-item ${l.is_overdue ? "is-overdue" : ""}">
              <div class="loan-agenda-main">
                <div class="loan-agenda-top">
                  <strong>${esc(l.expected_return_date)}</strong>
                  ${statusBadge}
                </div>
                <div class="cell-primary">${esc(l.item_name || l.item_id)}</div>
                <div class="cell-sub">${esc(tVal(l.loan_type))} · ${esc(l.recipient_or_location)} · ${esc(l.quantity)} ${esc(t("common.pcs_suffix"))}</div>
              </div>
              <div class="actions-cell">
                <button type="button" class="btn btn-secondary btn-sm" data-action="${detailAction}" data-id="${esc(l.item_id)}">${esc(t("calendar.viewDetailsBtn"))}</button>
                ${canManageLoans ? `<button type="button" class="btn btn-primary btn-sm" data-action="return-loan" data-id="${esc(l.id)}">${esc(t("actions.return_loan"))}</button>` : ""}
                <button type="button" class="btn btn-ghost btn-sm" data-action="download-loan-ics" data-id="${esc(l.id)}" title="${esc(t("calendar.downloadIcsTitle"))}">.ics</button>
              </div>
            </li>`;
          })
          .join("")}
      </ul>`
    : `<p class="empty-state">${esc(t("calendar.agendaEmpty"))}</p>`;

  const undatedHintHtml = activeUndatedCount > 0
    ? `<div class="loan-agenda-hint muted">${esc(t("calendar.undatedActiveHint", { count: activeUndatedCount }))}</div>`
    : "";

  root.innerHTML = `
    <div class="card loan-cal-card">
      <div class="loan-cal-header">
        <h3>${esc(monthLabel)}</h3>
        <div class="loan-cal-nav">
          <button type="button" class="btn btn-secondary btn-sm" data-action="calendar-prev-month">${esc(t("calendar.prevMonth"))}</button>
          <button type="button" class="btn btn-secondary btn-sm" data-action="calendar-today">${esc(t("calendar.todayBtn"))}</button>
          <button type="button" class="btn btn-secondary btn-sm" data-action="calendar-next-month">${esc(t("calendar.nextMonth"))}</button>
        </div>
      </div>
      <div class="loan-cal-legend">
        <span class="loan-cal-legend-item"><span class="loan-cal-dot is-overdue"></span>${esc(t("calendar.legendOverdue"))}</span>
        <span class="loan-cal-legend-item"><span class="loan-cal-dot is-due"></span>${esc(t("calendar.legendDue"))}</span>
        <span class="loan-cal-legend-item"><span class="loan-cal-dot is-returned"></span>${esc(t("calendar.legendReturned"))}</span>
      </div>
      <div class="loan-cal-weekdays">
        ${weekdayLabels.map((lbl) => `<div>${esc(lbl)}</div>`).join("")}
      </div>
      <div class="loan-cal-grid">${cellsHtml.join("")}</div>
    </div>

    <div class="card loan-agenda-card">
      <div class="card-header">
        <h3>${esc(t("calendar.agendaTitle"))}</h3>
        <span class="pill pill-neutral">${esc(activeDatedLoans.length)}</span>
      </div>
      ${agendaHtml}
      ${undatedHintHtml}
    </div>`;
}

export function renderLoans() {
  const tbody = document.querySelector("#loans-table tbody");
  if (!state.loans.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="empty-state">${esc(t("loans.empty_state"))}</td></tr>`;
    renderLoanCalendar();
    return;
  }

  const canManageLoans = can("manage_loans");
  tbody.innerHTML = state.loans
    .map((l) => {
      const typeLabel = l.item_type === "set" ? t("common.set") : t("common.part");
      const isReturned = l.status === "Returned";
      const statusHtml = isReturned
        ? `<span class="pill pill-success">${esc(t("common.returned_badge"))}</span>`
        : (l.is_overdue
            ? `<span class="pill pill-danger">${esc(t("common.overdue_badge"))}</span>`
            : `<span class="pill pill-warn">${esc(t("common.on_loan_badge"))}</span>`);
      const dateLines = [
        `${t("loans.given_prefix")}: ${l.loan_date || "-"}`,
        l.expected_return_date ? `${t("loans.expected_prefix")}: ${l.expected_return_date}` : "",
        l.return_date ? `${t("loans.returned_prefix")}: ${l.return_date}` : "",
      ].filter(Boolean);

      return `
      <tr class="${l.is_overdue ? "row-overdue" : ""}">
        <td data-label="${esc(t("loans.col_record"))}">
          <div class="entity-cell">
            ${photoThumbCell(l.photo_url, `${l.item_id} — ${l.item_name || l.item_id}`)}
            <div class="entity-info">
              <div class="cell-primary">${esc(l.item_name || l.item_id)}</div>
              <div class="cell-sub">${esc(typeLabel)} · ${esc(l.item_id)}${l.brand ? ` · ${esc(tVal(l.brand))}` : ""}</div>
            </div>
          </div>
        </td>
        <td data-label="${esc(t("loans.col_type_target"))}">
          <div class="cell-stack">
            <div><strong>${esc(l.recipient_or_location)}</strong></div>
            <div class="cell-sub">${esc(tVal(l.loan_type))}${l.contact ? ` · ${esc(l.contact)}` : ""}</div>
            ${l.notes ? `<div class="cell-sub">${esc(l.notes)}</div>` : ""}
          </div>
        </td>
        <td data-label="${esc(t("loans.col_qty"))}" class="num"><strong>${esc(l.quantity)}</strong></td>
        <td data-label="${esc(t("loans.col_dates"))}">
          <div class="cell-stack">
            ${dateLines.map((line) => `<div class="cell-sub">${esc(line)}</div>`).join("")}
          </div>
        </td>
        <td data-label="${esc(t("loans.col_status"))}">${statusHtml}</td>
        <td data-label="${esc(t("loans.col_actions"))}" class="actions-td">
          <div class="actions-cell">
            ${
              !isReturned && l.expected_return_date
                ? `<button type="button" class="btn btn-secondary btn-sm" data-action="download-loan-ics" data-id="${esc(l.id)}" title="${esc(t("calendar.downloadIcsTitle"))}">${esc(t("calendar.downloadIcsBtn"))}</button>`
                : ""
            }
            ${
              canManageLoans && !isReturned
                ? `<button class="btn btn-primary btn-sm" data-action="return-loan" data-id="${esc(l.id)}">${esc(t("actions.return_loan"))}</button>`
                : ""
            }
            ${canManageLoans ? `<button class="btn btn-danger btn-sm" data-action="delete-loan" data-id="${esc(l.id)}">${esc(t("actions.delete"))}</button>` : ""}
          </div>
        </td>
      </tr>`;
    })
    .join("");
  renderLoanCalendar();
}

export function renderRemovals() {
  const tbody = document.querySelector("#removals-table tbody");
  if (!state.removals.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="empty-state">${esc(t("removals.empty_state"))}</td></tr>`;
    return;
  }

  const canViewPrices = can("view_prices_invoices");
  const canManageInv = can("manage_inventory");

  tbody.innerHTML = state.removals
    .map((r) => {
      const typeLabel = r.item_type === "set" ? t("common.set") : t("common.part");
      const subMeta = [typeLabel, r.item_id, r.brand ? tVal(r.brand) : "", r.color].filter(Boolean).join(" · ");
      const hasSalePrice = canViewPrices && r.reason === "Sold" && r.sale_price !== null && r.sale_price !== undefined && r.sale_price !== "";
      const saleBadge = hasSalePrice
        ? `<div class="cell-badges"><span class="pill pill-success">${esc(formatPrice(r.sale_price, r.currency))}</span></div>`
        : "";
      const hasTradeInfo = r.reason === "Traded" && (r.trade_received_description || r.linked_item_id);
      const tradeBadge = hasTradeInfo
        ? `<div class="cell-badges trade-arrow-badge">
             <span class="pill pill-info">${esc(t("trade.summaryArrow", { out: r.item_name || r.item_id, in: r.trade_received_description || r.linked_item_id }))}</span>
             ${
               r.linked_item_type && r.linked_item_id
                 ? `<button type="button" class="btn btn-secondary btn-sm" data-action="${r.linked_item_type === "set" ? "detail-set" : "detail-part"}" data-id="${esc(r.linked_item_id)}">${esc(t("actions.view_linked_item"))} (${esc(r.linked_item_id)})</button>`
                 : ""
             }
           </div>`
        : "";
      return `
      <tr>
        <td data-label="${esc(t("removals.col_record"))}">
          <div class="cell-stack">
            <div class="cell-primary">${esc(r.item_name || r.item_id)}</div>
            <div class="cell-sub">${esc(subMeta)}</div>
          </div>
        </td>
        <td data-label="${esc(t("removals.col_reason"))}">
          <div class="cell-stack">
            <div><span class="pill pill-neutral">${esc(tVal(r.reason))}</span></div>
            ${saleBadge}
            ${tradeBadge}
          </div>
        </td>
        <td data-label="${esc(t("removals.col_qty"))}" class="num"><strong>${esc(r.quantity)}</strong></td>
        <td data-label="${esc(t("removals.col_target"))}">${esc(r.related_person_place || "-")}</td>
        <td data-label="${esc(t("removals.col_date_notes"))}">
          <div class="cell-stack">
            <div>${esc(r.removal_date || "-")}</div>
            ${r.notes ? `<div class="cell-sub">${esc(r.notes)}</div>` : ""}
          </div>
        </td>
        <td data-label="${esc(t("removals.col_actions"))}" class="actions-td">
          <div class="actions-cell">
            ${
              r.is_restored
                ? `<span class="pill pill-success">${esc(t("common.restored_badge"))}</span>`
                : canManageInv
                ? `<button class="btn btn-secondary btn-sm" data-action="restore-removal" data-id="${esc(r.id)}">${esc(t("actions.restore"))}</button>`
                : ""
            }
          </div>
        </td>
      </tr>`;
    })
    .join("");
}

export async function returnLoan(loanId, detailOpeners = {}) {
  try {
    await api(`/api/loans/${encodeURIComponent(loanId)}/return`, {
      method: "POST",
      body: JSON.stringify({ return_date: todayISO() }),
    });
    showToast(t("toast.loan_returned"));
    await loadAll();
    if (uiState.activeDetailContext) {
      const ctx = uiState.activeDetailContext;
      if (ctx.type === "part" && detailOpeners.openPartDetail) {
        await detailOpeners.openPartDetail(ctx.id);
      } else if (ctx.type === "set" && detailOpeners.openSetDetail) {
        await detailOpeners.openSetDetail(ctx.id);
      }
    }
  } catch (err) {
    showToast(err.message, true);
  }
}

export async function deleteLoan(loanId) {
  if (!confirm(t("confirm.delete_loan"))) return;
  try {
    await api(`/api/loans/${encodeURIComponent(loanId)}`, { method: "DELETE" });
    showToast(t("toast.loan_deleted"));
    await loadAll();
  } catch (err) {
    showToast(err.message, true);
  }
}

export async function restoreRemoval(removalId) {
  if (!confirm(t("confirm.restore_removal"))) return;
  try {
    await api(`/api/removals/${encodeURIComponent(removalId)}/restore`, {
      method: "POST",
      body: JSON.stringify({}),
    });
    showToast(t("toast.removal_restored"));
    await loadAll();
  } catch (err) {
    showToast(err.message, true);
  }
}
