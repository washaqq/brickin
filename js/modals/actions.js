import { api, loadAll } from "../api.js";
import { can, lookupValues, state, t, tVal } from "../state.js";
import {
  closeModal,
  esc,
  openModal,
  removePersonLabel,
  selectOptions,
  showToast,
  todayISO,
  trLower,
} from "../utils.js";

export function openActionModal(itemType, itemId, initialTab = "remove") {
  const isPart = itemType === "part";
  const item = isPart
    ? state.parts.find((p) => p.part_id === itemId)
    : state.sets.find((s) => s.set_code === itemId);
  if (!item) return;

  const canRemove = can("manage_inventory");
  const canLoan = can("manage_loans");
  const canViewPrices = can("view_prices_invoices");
  if (!canRemove && !canLoan) return;

  const titleName = isPart ? `${item.part_id} — ${item.part_name}` : `${item.set_code} — ${item.set_name}`;
  const activeLoanQty = item.loaned_quantity || 0;
  const availableQty = isPart ? Math.max(0, (item.quantity || 0) - activeLoanQty) : (activeLoanQty > 0 ? 0 : 1);
  const reasons = lookupValues("Removal Reason");
  const defaultReason = reasons[0] || "Broken / Discarded";
  const loanTypes = lookupValues("Loan Type");
  const defaultLoanType = loanTypes[0] || "Loaned to Person";
  const permKeyword = t("remove.permanentConfirmKeyword");
  const brands = lookupValues("Brands");

  const linkedWarning = !isPart
    ? (() => {
        const linkedParts = state.parts.filter((p) => p.linked_set_code === itemId).length;
        const linkedMissing = state.missing.filter((m) => m.related_set_code === itemId).length;
        if (linkedParts > 0 || linkedMissing > 0) {
          return `<div class="info-box">${esc(t("sets.linked_warning", { parts: linkedParts, missing: linkedMissing }))}</div>`;
        }
        return "";
      })()
    : "";

  const loanBlockNotice = availableQty <= 0
    ? `<div class="danger-alert">${esc(t("removals.all_on_loan_block"))}</div>`
    : "";

  const activeTab = !canRemove
    ? "loan"
    : !canLoan
    ? "remove"
    : initialTab === "loan"
    ? "loan"
    : "remove";

  const saleFieldsHtml = canViewPrices
    ? `<div id="remove-sale-fields" class="form-grid full ${defaultReason === "Sold" ? "" : "hidden"}">
         <div class="form-field">
           <label for="remove-sale-price">${esc(t("removals.field_sale_price_optional"))}</label>
           <input type="number" id="remove-sale-price" name="sale_price" min="0" step="0.01" placeholder="${esc(t("removals.placeholder_sale_price"))}" />
         </div>
         <div class="form-field">
           <label for="remove-sale-currency">${esc(t("removals.field_currency"))}</label>
           <select id="remove-sale-currency" name="currency">
             ${selectOptions(["USD", "EUR", "TRY"], "USD", false)}
           </select>
         </div>
       </div>`
    : "";

  const removePanelHtml = canRemove
    ? `<div id="action-panel-remove" class="modal-tab-panel ${activeTab === "remove" ? "active" : ""}">
         ${loanBlockNotice}${linkedWarning}
         <form id="remove-form">
          <div class="form-grid">
            <div class="form-field full">
              <label for="remove-reason">${esc(t("removals.field_reason"))} *</label>
              <select name="reason" id="remove-reason" required>
                ${reasons.map((r) => `<option value="${esc(r)}" ${r === defaultReason ? "selected" : ""}>${esc(tVal(r))}</option>`).join("")}
                <option value="__PERMANENT_DELETE__">${esc(tVal("Erroneous Entry (Delete Permanently)"))}</option>
              </select>
            </div>

            <div id="remove-permanent-warning" class="danger-alert danger-confirm-box full hidden">
              <div class="danger-confirm-summary">${esc(t("removals.permanent_delete_warning"))}</div>
              <label class="checkbox-option danger-checkbox">
                <input type="checkbox" id="remove-perm-ack" />
                <span>${esc(t("remove.permanentConfirmLabel"))}</span>
              </label>
              <div class="form-field danger-confirm-field">
                <label for="remove-perm-confirm">${esc(t("remove.permanentConfirmPrompt", { keyword: permKeyword }))}</label>
                <input type="text" id="remove-perm-confirm" class="danger-confirm-input" autocomplete="off" placeholder="${esc(permKeyword)}" />
              </div>
            </div>

            <div id="remove-normal-fields" class="form-grid full">
              ${
                isPart
                  ? `<div class="form-field">
                       <label for="remove-qty">${esc(t("removals.field_qty", { max: availableQty }))} *</label>
                       <input type="number" id="remove-qty" name="quantity" min="1" max="${esc(Math.max(1, availableQty))}" value="${esc(Math.max(1, availableQty))}" required />
                     </div>`
                  : ""
              }
              <div class="form-field ${isPart ? "" : "full"}">
                <label for="remove-date">${esc(t("removals.field_date"))}</label>
                <input type="date" id="remove-date" name="removal_date" value="${esc(todayISO())}" />
              </div>
              <div class="form-field full">
                <label for="remove-person" id="remove-person-label">${esc(removePersonLabel(defaultReason))}</label>
                <input id="remove-person" name="related_person_place" placeholder="${esc(t("removals.placeholder_target"))}" />
              </div>
              ${saleFieldsHtml}
              <div id="remove-trade-fields" class="trade-box full ${defaultReason === "Traded" ? "" : "hidden"}">
                <div class="form-section-title">${esc(t("trade.sectionTitle"))}</div>
                <div class="form-field">
                  <label for="remove-trade-counterpart">${esc(t("trade.counterpartLabel"))}</label>
                  <input id="remove-trade-counterpart" name="trade_received_description" placeholder="${esc(t("trade.counterpartPlaceholder"))}" />
                </div>
                <label class="checkbox-option">
                  <input type="checkbox" id="remove-trade-auto-add" />
                  <span>${esc(t("trade.autoAddCheckbox"))}</span>
                </label>
                <div id="remove-trade-incoming-fields" class="form-grid hidden">
                  <div class="form-field">
                    <label for="trade-in-type">${esc(t("trade.incomingItemType"))}</label>
                    <select id="trade-in-type">
                      <option value="part">${esc(t("common.part"))}</option>
                      <option value="set">${esc(t("common.set"))}</option>
                    </select>
                  </div>
                  <div class="form-field">
                    <label for="trade-in-brand">${esc(t("common.brand"))}</label>
                    <select id="trade-in-brand">${selectOptions(brands, item.brand || "LEGO")}</select>
                  </div>
                  <div class="form-field hidden" id="trade-in-set-code-wrap">
                    <label for="trade-in-set-code">${esc(t("trade.incomingSetCodeLabel"))}</label>
                    <input id="trade-in-set-code" placeholder="${esc(t("sets.placeholder_set_code"))}" />
                  </div>
                  <div class="form-field" id="trade-in-qty-wrap">
                    <label for="trade-in-qty">${esc(t("trade.incomingQtyLabel"))}</label>
                    <input type="number" id="trade-in-qty" min="1" value="1" />
                  </div>
                  <div class="form-field full">
                    <label for="trade-in-name">${esc(t("trade.incomingNameLabel"))}</label>
                    <input id="trade-in-name" placeholder="${esc(t("parts.placeholder_part_name"))}" />
                  </div>
                </div>
              </div>
              ${
                isPart
                  ? `<div class="form-field full hidden" id="remove-add-missing-wrap">
                       <label class="checkbox-option">
                         <input type="checkbox" name="add_to_missing" id="remove-add-missing" checked />
                         <span>${esc(t("removals.field_add_to_missing"))}</span>
                       </label>
                     </div>`
                  : ""
              }
              <div class="form-field full">
                <label for="remove-notes">${esc(t("removals.field_notes"))}</label>
                <textarea id="remove-notes" name="notes" rows="2"></textarea>
              </div>
            </div>
          </div>
          <div class="form-actions">
            <button type="button" class="btn btn-secondary" data-action="close-modal">${esc(t("actions.cancel"))}</button>
            <button type="submit" id="remove-submit-btn" class="btn btn-danger" ${availableQty <= 0 ? "disabled" : ""}>${esc(t("actions.confirm"))}</button>
          </div>
         </form>
       </div>`
    : "";

  const loanPanelHtml = canLoan
    ? `<div id="action-panel-loan" class="modal-tab-panel ${activeTab === "loan" ? "active" : ""}">
         ${
           availableQty <= 0
             ? `<div class="danger-alert">${esc(isPart ? t("loans.all_parts_on_loan") : t("loans.set_already_on_loan"))}</div>`
             : ""
         }
         <form id="loan-form">
          <div class="form-grid">
            <div class="form-field">
              <label for="loan-type">${esc(t("loans.field_loan_type"))}</label>
              <select name="loan_type" id="loan-type">
                ${selectOptions(loanTypes.length ? loanTypes : ["Loaned to Person", "Temporary Location"], defaultLoanType)}
              </select>
            </div>
            <div class="form-field">
              <label for="loan-target" id="loan-target-label">${esc(t("loans.field_person"))} *</label>
              <input id="loan-target" name="recipient_or_location" required placeholder="${esc(t("loans.placeholder_person"))}" />
            </div>
            <div class="form-field">
              <label for="loan-contact">${esc(t("loans.field_contact"))}</label>
              <input id="loan-contact" name="contact" placeholder="${esc(t("loans.placeholder_contact"))}" />
            </div>
            ${
              isPart
                ? `<div class="form-field">
                     <label for="loan-qty">${esc(t("loans.field_qty", { max: availableQty }))} *</label>
                     <input type="number" id="loan-qty" name="quantity" min="1" max="${esc(Math.max(1, availableQty))}" value="1" required />
                   </div>`
                : `<input type="hidden" name="quantity" value="1" />`
            }
            <div class="form-field">
              <label for="loan-given-date">${esc(t("loans.field_given_date"))}</label>
              <input type="date" id="loan-given-date" name="loan_date" value="${esc(todayISO())}" />
            </div>
            <div class="form-field">
              <label for="loan-due-date">${esc(t("loans.field_expected_return"))}</label>
              <input type="date" id="loan-due-date" name="expected_return_date" />
            </div>
            <div class="form-field full">
              <label for="loan-notes">${esc(t("loans.field_notes"))}</label>
              <textarea id="loan-notes" name="notes" rows="2"></textarea>
            </div>
          </div>
          <div class="form-actions">
            <button type="button" class="btn btn-secondary" data-action="close-modal">${esc(t("actions.cancel"))}</button>
            <button type="submit" class="btn btn-primary" ${availableQty <= 0 ? "disabled" : ""}>${esc(t("actions.save_loan"))}</button>
          </div>
         </form>
       </div>`
    : "";

  openModal(
    t("modals.action_modal_title", { name: titleName }),
    `<div class="modal-tabs" role="tablist">
       ${canRemove ? `<button type="button" class="modal-tab ${activeTab === "remove" ? "active" : ""}" data-action="action-modal-tab" data-tab="remove">${esc(t("modals.tab_remove"))}</button>` : ""}
       ${canLoan ? `<button type="button" class="modal-tab ${activeTab === "loan" ? "active" : ""}" data-action="action-modal-tab" data-tab="loan">${esc(t("modals.tab_loan"))}</button>` : ""}
     </div>
     ${removePanelHtml}
     ${loanPanelHtml}`
  );

  if (canRemove) {
    const reasonSel = document.getElementById("remove-reason");
    const permWarn = document.getElementById("remove-permanent-warning");
    const permAck = document.getElementById("remove-perm-ack");
    const permInput = document.getElementById("remove-perm-confirm");
    const normalFields = document.getElementById("remove-normal-fields");
    const personLbl = document.getElementById("remove-person-label");
    const saleFields = document.getElementById("remove-sale-fields");
    const tradeFields = document.getElementById("remove-trade-fields");
    const tradeAutoAdd = document.getElementById("remove-trade-auto-add");
    const tradeIncomingWrap = document.getElementById("remove-trade-incoming-fields");
    const tradeInType = document.getElementById("trade-in-type");
    const tradeInSetCodeWrap = document.getElementById("trade-in-set-code-wrap");
    const tradeInQtyWrap = document.getElementById("trade-in-qty-wrap");
    const missingWrap = document.getElementById("remove-add-missing-wrap");
    const removeSubmitBtn = document.getElementById("remove-submit-btn");

    const isPermWordValid = (val) => {
      const trimmed = String(val ?? "").trim();
      if (!trimmed) return false;
      return (
        trLower(trimmed) === trLower(permKeyword) ||
        trimmed.toUpperCase() === permKeyword.toUpperCase() ||
        trLower(trimmed) === "sil" ||
        trimmed.toUpperCase() === "DELETE" ||
        trLower(trimmed) === trLower(itemId)
      );
    };

    const syncTradeIncomingUI = () => {
      const show = Boolean(tradeAutoAdd?.checked);
      if (tradeIncomingWrap) tradeIncomingWrap.classList.toggle("hidden", !show);
      const isIncomingSet = tradeInType?.value === "set";
      if (tradeInSetCodeWrap) tradeInSetCodeWrap.classList.toggle("hidden", !isIncomingSet);
      if (tradeInQtyWrap) tradeInQtyWrap.classList.toggle("hidden", isIncomingSet);
    };

    const syncRemoveUI = () => {
      const val = reasonSel.value;
      const isPerm = val === "__PERMANENT_DELETE__";
      permWarn.classList.toggle("hidden", !isPerm);
      normalFields.classList.toggle("hidden", isPerm);
      if (isPerm) {
        removeSubmitBtn.classList.remove("btn-danger");
        removeSubmitBtn.classList.add("btn-danger-solid");
        removeSubmitBtn.textContent = t("actions.delete_permanently");
        removeSubmitBtn.disabled =
          availableQty <= 0 || !(permAck.checked && isPermWordValid(permInput.value));
      } else {
        permAck.checked = false;
        permInput.value = "";
        removeSubmitBtn.classList.remove("btn-danger-solid");
        removeSubmitBtn.classList.add("btn-danger");
        removeSubmitBtn.textContent = t("actions.confirm");
        removeSubmitBtn.disabled = availableQty <= 0;
        personLbl.textContent = removePersonLabel(val);
        if (saleFields) saleFields.classList.toggle("hidden", !canViewPrices || val !== "Sold");
        if (tradeFields) tradeFields.classList.toggle("hidden", val !== "Traded");
        if (missingWrap) missingWrap.classList.toggle("hidden", val !== "Lost / Missing");
      }
    };

    reasonSel.addEventListener("change", syncRemoveUI);
    permAck.addEventListener("change", syncRemoveUI);
    permInput.addEventListener("input", syncRemoveUI);
    if (tradeAutoAdd) tradeAutoAdd.addEventListener("change", syncTradeIncomingUI);
    if (tradeInType) tradeInType.addEventListener("change", syncTradeIncomingUI);
    syncTradeIncomingUI();
    syncRemoveUI();

    document.getElementById("remove-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const isPerm = reasonSel.value === "__PERMANENT_DELETE__";
      if (isPerm) {
        if (!(permAck.checked && isPermWordValid(permInput.value))) {
          syncRemoveUI();
          return;
        }
        if (!confirm(t("remove.permanentConfirmFinal", { name: titleName }))) return;
      }

      const endpoint = isPart
        ? `/api/parts/${encodeURIComponent(itemId)}/remove`
        : `/api/sets/${encodeURIComponent(itemId)}/remove`;

      const fd = new FormData(e.target);
      const isSold = canViewPrices && reasonSel.value === "Sold";
      const isTrade = reasonSel.value === "Traded";
      let incomingRecord = null;
      if (isTrade && tradeAutoAdd?.checked) {
        const gType = tradeInType.value;
        const gName = (document.getElementById("trade-in-name")?.value || "").trim();
        const gBrand = document.getElementById("trade-in-brand")?.value || "LEGO";
        if (gType === "set") {
          const gCode = (document.getElementById("trade-in-set-code")?.value || "").trim();
          incomingRecord = { item_type: "set", set_code: gCode, set_name: gName, brand: gBrand };
        } else {
          const gQty = Number(document.getElementById("trade-in-qty")?.value || 1);
          incomingRecord = { item_type: "part", part_name: gName, brand: gBrand, quantity: gQty };
        }
      }

      const body = isPerm
        ? { permanent_delete: true }
        : {
            reason: fd.get("reason"),
            related_person_place: fd.get("related_person_place") || "",
            removal_date: fd.get("removal_date") || todayISO(),
            notes: fd.get("notes") || "",
            permanent_delete: false,
            ...(isSold ? { sale_price: fd.get("sale_price") || "", currency: fd.get("currency") || "USD" } : {}),
            ...(isTrade ? { trade_received_description: fd.get("trade_received_description") || "", ...(incomingRecord ? { incoming_record: incomingRecord } : {}) } : {}),
            ...(isPart
              ? {
                  quantity: Number(fd.get("quantity") || 1),
                  add_to_missing: reasonSel.value === "Lost / Missing" && Boolean(document.getElementById("remove-add-missing")?.checked),
                }
              : {}),
          };

      try {
        const res = await api(endpoint, { method: "POST", body: JSON.stringify(body) });
        if (isPerm) showToast(isPart ? t("toast.part_deleted") : t("toast.set_deleted"));
        else if (res.created_missing) showToast(t("toast.removed_and_missing_added"));
        else showToast(t("toast.removed_to_archive"));
        closeModal();
        await loadAll();
      } catch (err) {
        showToast(err.message, true);
      }
    });
  }

  if (canLoan) {
    const typeSel = document.getElementById("loan-type");
    const targetLbl = document.getElementById("loan-target-label");
    const targetInp = document.getElementById("loan-target");
    const syncLoanUI = () => {
      const isPlace = typeSel.value === "Temporary Location";
      targetLbl.textContent = `${isPlace ? t("loans.field_location") : t("loans.field_person")} *`;
      targetInp.placeholder = isPlace ? t("loans.placeholder_location") : t("loans.placeholder_person");
    };
    typeSel.addEventListener("change", syncLoanUI);
    syncLoanUI();

    document.getElementById("loan-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const payload = Object.fromEntries(new FormData(e.target).entries());
      payload.item_type = itemType;
      payload.item_id = itemId;
      payload.quantity = Number(payload.quantity || 1);
      try {
        await api("/api/loans", { method: "POST", body: JSON.stringify(payload) });
        showToast(t("toast.loan_created"));
        closeModal();
        await loadAll();
      } catch (err) {
        showToast(err.message, true);
      }
    });
  }
}
