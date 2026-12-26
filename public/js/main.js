import {
  api,
  applyAuthState,
  applyBrandingUI,
  clearApiCache,
  hydrateFromBootstrap,
  loadAll,
  registerRefreshHandlers,
} from "./api.js";
import { parseScanPayload } from "./barcode.js";
import { downloadLoanIcs } from "./calendar.js";
import { openActionModal } from "./modals/actions.js";
import { openLabelStudio } from "./modals/labels.js";
import { destroyLDrawView, openLdrawModal, renderLDrawView } from "./modals/ldraw.js";
import {
  applyBrickognizeCandidate,
  clearManualUploader,
  generateFormBarcode,
  openMissingModal,
  openPartDetail,
  openPartModal,
  openSetDetail,
  openSetModal,
  openSubstitutesModal,
  performCatalogLookup,
  runBrickognizeRecognition,
} from "./modals/records.js";
import { clearUploaderState, closePhotoPreview, compressImageFile, openPhotoPreview } from "./photos.js";
import {
  can,
  restoreTabFromHash,
  setActiveTab,
  setReportSubtab,
  setSettingsSection,
  setTakipSubtab,
  state,
  t,
  uiState,
} from "./state.js";
import {
  closeModal,
  showToast,
  syncLangSwitcherUI,
  syncOfflineBanner,
  trLower,
  updateExportLinks,
} from "./utils.js";
import { isAuthGateActive, renderAuthGate } from "./views/auth.js";
import {
  exportActiveReportCsv,
  loadAndRenderReports,
  markReportsDirty,
  renderReportsView,
  resetActiveReportFilters,
} from "./views/reports.js";
import {
  deleteLookup,
  deleteMissing,
  getVisiblePartIds,
  getVisibleSetIds,
  markMissingFound,
  markMissingSubstituted,
  openEditLookupModal,
  openSetCompareModal,
  populateFilterDropdowns,
  renderLookups,
  renderMissing,
  renderParts,
  renderSets,
  syncBulkSelectionUI,
} from "./views/inventory.js";
import {
  addActiveCurrency,
  addStorageLocation,
  clearWebhookSecret,
  commitExternalImport,
  deleteStorageLocation,
  enableRssQuick,
  handleSettingsKeyAction,
  handleSettingsLabelTemplateAction,
  handleSettingsProviderAction,
  handleSettingsRssAction,
  markBrandingDirty,
  openEditLocationModal,
  openLegalDocModal,
  openSettingsPage,
  pickExternalImportFile,
  previewExternalImport,
  removeActiveCurrency,
  renderSettingsView,
  resetBrandingToDefaults,
  saveManualExchangeRates,
  saveWebhookSettings,
  sendOverdueWebhookDigest,
  sendTestWebhook,
  syncBrandingSwatches,
} from "./views/settings.js";
import { loadRssNews, renderPortfolioCard, renderRssCard, renderSummary } from "./views/summary.js";
import {
  deleteLoan,
  renderLoans,
  renderRemovals,
  resetCalendarToday,
  restoreRemoval,
  returnLoan,
  shiftCalendarMonth,
} from "./views/tracking.js";

let swReloading = false;
let wedgeBuf = "";
let wedgeLastAt = 0;
let wedgeTimer = null;

function activateTab(tabId) {
  const prevTab = state.activeTab;
  if (prevTab === "ldraw" && tabId !== "ldraw") {
    destroyLDrawView();
  }
  setActiveTab(tabId);
  if (state.activeTab === "ldraw") {
    renderLDrawView();
  }
}

function navigateSettings(section) {
  if (state.activeTab === "ldraw") {
    destroyLDrawView();
  }
  openSettingsPage(section);
}

function resolveScannedInput(raw, { preferredScope = null, silent = false } = {}) {
  const parsed = parseScanPayload(raw);
  if (parsed.kind === "empty") return false;

  if (parsed.kind === "box") {
    const useSets = preferredScope === "set" || (!preferredScope && state.activeTab === "setler");
    const targetTab = useSets ? "setler" : "parcalar";
    const inp = document.getElementById(useSets ? "sets-search" : "parts-search");
    if (state.activeTab !== targetTab) activateTab(targetTab);
    if (inp) inp.value = parsed.value;
    (useSets ? renderSets : renderParts)();
    if (!silent) showToast(t("toast.scan_box_filtered", { box: parsed.value }));
    return true;
  }

  const needle = trLower(parsed.value);
  const cleanSetNeedle = needle.endsWith("-1") ? needle.slice(0, -2) : needle;
  const findPart = () =>
    state.parts.find(
      (p) =>
        (p.barcode && trLower(p.barcode) === needle) ||
        trLower(p.part_id) === needle ||
        (p.part_code && trLower(p.part_code) === needle)
    );
  const findSet = () =>
    state.sets.find(
      (s) =>
        (s.barcode && trLower(s.barcode) === needle) ||
        trLower(s.set_code) === needle ||
        trLower(s.set_code) === cleanSetNeedle
    );

  let hitPart = null;
  let hitSet = null;
  if (parsed.kind === "part") {
    hitPart = findPart();
    if (!hitPart) hitSet = findSet();
  } else if (parsed.kind === "set") {
    hitSet = findSet();
    if (!hitSet) hitPart = findPart();
  } else if (preferredScope === "set") {
    hitSet = findSet();
    if (!hitSet) hitPart = findPart();
  } else {
    hitPart = state.parts.find((p) => p.barcode && trLower(p.barcode) === needle) || null;
    if (!hitPart) hitSet = state.sets.find((s) => s.barcode && trLower(s.barcode) === needle) || null;
    if (!hitPart && !hitSet) {
      hitPart = findPart();
      if (!hitPart) hitSet = findSet();
    }
  }

  if (hitPart) {
    if (state.activeTab !== "parcalar") activateTab("parcalar");
    openPartDetail(hitPart.part_id);
    return true;
  }
  if (hitSet) {
    if (state.activeTab !== "setler") activateTab("setler");
    openSetDetail(hitSet.set_code);
    return true;
  }

  if (!silent) {
    showToast(t("toast.scan_not_found", { code: parsed.value }), true);
  }
  return false;
}

registerRefreshHandlers({
  populateFilterDropdowns,
  renderSummary: () => renderSummary({ renderParts, renderSets, renderMissing }),
  renderParts,
  renderSets,
  renderMissing,
  renderLoans,
  renderRemovals,
  renderLookups: () => {
    if (document.getElementById("lookups-grid")) renderLookups();
  },
  renderSettings: renderSettingsView,
  loadRssNews,
  syncBulkSelectionUI,
});

async function switchLanguage(lang) {
  try {
    await window.I18n.setLanguage(lang);
    syncLangSwitcherUI();
    closePhotoPreview();
    closeModal();
    destroyLDrawView({ resetState: true });
    updateExportLinks();
    if (isAuthGateActive()) {
      renderAuthGate();
    }
    markReportsDirty();
    await loadAll();
    if (state.activeTab === "raporlar") {
      await loadAndRenderReports(true);
    } else if (state.activeTab === "ldraw") {
      renderLDrawView();
    }
    if (state.rssLoaded) {
      renderRssCard();
    }
    if (isAuthGateActive()) {
      renderAuthGate();
    }
  } catch (err) {
    showToast(err.message, true);
  }
}

async function handleLogout() {
  try {
    const res = await api("/api/auth/logout", {
      method: "POST",
      body: JSON.stringify({}),
      skipAuthRedirect: true,
    });
    await clearApiCache();
    closePhotoPreview();
    closeModal();
    destroyLDrawView({ resetState: true });
    uiState.selectedPartIds.clear();
    uiState.selectedSetIds.clear();
    state.parts = [];
    state.sets = [];
    state.locations = [];
    state.missing = [];
    state.loans = [];
    state.removals = [];
    state.summary = null;
    state.portfolio = null;
    state.rssLoaded = false;
    state.rssItems = [];
    state.rssSourcesStatus = [];
    markReportsDirty();
    applyAuthState(res);
    renderAuthGate();
    showToast(t("auth.logoutSuccessToast"));
  } catch (err) {
    showToast(err.message, true);
  }
}

window.compressImageFile = compressImageFile;
window.switchLanguage = switchLanguage;

window.addEventListener("load", () => {
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.addEventListener("controllerchange", () => {
      if (swReloading) return;
      swReloading = true;
      window.location.reload();
    });
    navigator.serviceWorker.register("/sw.js").catch((err) => {
      console.warn("Service worker registration failed:", err);
    });
  }
});

window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault();
  uiState.deferredInstallPrompt = e;
  const installBtn = document.getElementById("btn-install-pwa");
  if (installBtn) installBtn.classList.remove("hidden");
});

window.addEventListener("appinstalled", () => {
  uiState.deferredInstallPrompt = null;
  const installBtn = document.getElementById("btn-install-pwa");
  if (installBtn) installBtn.classList.add("hidden");
  showToast(t("toast.pwa_installed"));
});

window.addEventListener("online", () => {
  syncOfflineBanner();
  showToast(t("toast.connection_restored"));
});

window.addEventListener("offline", syncOfflineBanner);
window.addEventListener("hashchange", () => {
  const prevTab = state.activeTab;
  restoreTabFromHash();
  if (prevTab === "ldraw" && state.activeTab !== "ldraw") {
    destroyLDrawView();
  }
  if (state.activeTab === "ayarlar") {
    renderSettingsView();
    if (typeof window !== "undefined" && typeof window.scrollTo === "function") {
      window.scrollTo({ top: 0, behavior: "instant" });
    }
  } else if (state.activeTab === "raporlar") {
    loadAndRenderReports();
  } else if (state.activeTab === "ldraw") {
    renderLDrawView();
  }
});

document.addEventListener("keydown", (e) => {
  if ((e.key === "Enter" || e.key === " ") && document.activeElement?.dataset?.action === "go-home") {
    if (!isAuthGateActive()) {
      e.preventDefault();
      activateTab("ozet");
    }
    return;
  }
  if (e.key === "Escape") {
    wedgeBuf = "";
    const photoBackdrop = document.getElementById("photo-preview-backdrop");
    if (photoBackdrop && !photoBackdrop.classList.contains("hidden")) {
      closePhotoPreview();
      return;
    }
    const modalBackdrop = document.getElementById("modal-backdrop");
    if (modalBackdrop && !modalBackdrop.classList.contains("hidden")) {
      closeModal();
    }
    return;
  }

  const activeTag = document.activeElement?.tagName || "";
  const isEditable = ["INPUT", "TEXTAREA", "SELECT"].includes(activeTag) || Boolean(document.activeElement?.isContentEditable);
  const modalOpen = !document.getElementById("modal-backdrop")?.classList.contains("hidden");
  if (isAuthGateActive() || isEditable || modalOpen || e.ctrlKey || e.metaKey || e.altKey) {
    return;
  }

  const now = Date.now();
  if (e.key === "/" && wedgeBuf.length === 0 && (now - wedgeLastAt) > 120) {
    const searchMap = {
      parcalar: "parts-search",
      setler: "sets-search",
      eksikler: "missing-search",
    };
    const targetEl = document.getElementById(searchMap[state.activeTab] || "");
    if (targetEl) {
      e.preventDefault();
      targetEl.focus();
      targetEl.select();
    }
    return;
  }

  if (e.key === "Enter") {
    if (wedgeBuf.length >= 4 && (now - wedgeLastAt) <= 120) {
      e.preventDefault();
      const scanned = wedgeBuf;
      wedgeBuf = "";
      wedgeLastAt = 0;
      resolveScannedInput(scanned);
    } else {
      wedgeBuf = "";
    }
    return;
  }

  if (e.key.length === 1) {
    if ((now - wedgeLastAt) > 80) {
      wedgeBuf = "";
    }
    wedgeBuf += e.key;
    wedgeLastAt = now;
    if (wedgeTimer) clearTimeout(wedgeTimer);
    wedgeTimer = setTimeout(() => {
      wedgeBuf = "";
    }, 180);
  }
});

function readSsrBootstrap() {
  const el = document.getElementById("ssr-initial-data");
  if (!el) return null;
  try {
    const parsed = JSON.parse(el.textContent || "");
    el.remove();
    return parsed && typeof parsed === "object" ? parsed : null;
  } catch (_err) {
    el.remove();
    return null;
  }
}

function initCollapsibleCards() {
  document.querySelectorAll("details.collapsible-card[data-collapsible-key]").forEach((el) => {
    const key = el.dataset.collapsibleKey;
    if (!key) return;
    let stored = null;
    try {
      stored = localStorage.getItem("app_card_open_" + key);
    } catch {
      stored = null;
    }
    if (stored === "1") {
      el.open = true;
    } else if (stored === "0") {
      el.open = false;
    } else {
      el.open = window.innerWidth > 768;
    }
    el.addEventListener("toggle", () => {
      try {
        localStorage.setItem("app_card_open_" + key, el.open ? "1" : "0");
      } catch {
        // ignore storage errors
      }
    });
  });
}

document.addEventListener("DOMContentLoaded", async () => {
  restoreTabFromHash();
  syncOfflineBanner();
  initCollapsibleCards();

  const installBtn = document.getElementById("btn-install-pwa");
  if (installBtn) {
    installBtn.addEventListener("click", async () => {
      if (!uiState.deferredInstallPrompt) return;
      uiState.deferredInstallPrompt.prompt();
      const choice = await uiState.deferredInstallPrompt.userChoice;
      uiState.deferredInstallPrompt = null;
      installBtn.classList.add("hidden");
      if (choice?.outcome === "accepted") {
        showToast(t("toast.pwa_install_started"));
      }
    });
  }

  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      activateTab(btn.dataset.tab);
      if (btn.dataset.tab === "raporlar") {
        loadAndRenderReports();
      }
    });
  });

  [
    ["parts-search", renderParts],
    ["parts-filter-brand", renderParts],
    ["parts-filter-color-family", renderParts],
    ["parts-filter-category", renderParts],
    ["parts-filter-connection", renderParts],
    ["sets-search", renderSets],
    ["sets-filter-brand", renderSets],
    ["sets-filter-completeness", renderSets],
    ["missing-search", renderMissing],
    ["missing-filter-brand", renderMissing],
    ["missing-filter-color-family", renderMissing],
    ["missing-filter-status", renderMissing],
    ["missing-filter-priority", renderMissing],
    ["rss-search", renderRssCard],
    ["rss-filter-source", renderRssCard],
  ].forEach(([id, fn]) => {
    const el = document.getElementById(id);
    if (el) el.addEventListener(el.tagName === "INPUT" ? "input" : "change", fn);
  });

  // USB / Bluetooth barcode scanner Enter shortcut on Parts & Sets search bars
  [
    ["parts-search", "part"],
    ["sets-search", "set"],
  ].forEach(([inputId, scope]) => {
    const inp = document.getElementById(inputId);
    if (!inp) return;
    inp.addEventListener("keydown", (e) => {
      if (e.key !== "Enter") return;
      if (!inp.value.trim()) return;
      e.preventDefault();
      resolveScannedInput(inp.value, { preferredScope: scope });
    });
  });

  document.getElementById("btn-add-part").addEventListener("click", () => openPartModal(null));
  document.getElementById("btn-add-set").addEventListener("click", () => openSetModal(null));
  document.getElementById("btn-add-missing").addEventListener("click", () => openMissingModal(null));

  const whSwitcher = document.getElementById("warehouse-switcher");
  if (whSwitcher) {
    whSwitcher.addEventListener("change", async () => {
      const wid = whSwitcher.value;
      if (!wid) return;
      try {
        const res = await api(`/api/warehouses/${encodeURIComponent(wid)}/switch`, {
          method: "POST",
          body: JSON.stringify({}),
        });
        await clearApiCache();
        uiState.selectedPartIds.clear();
        uiState.selectedSetIds.clear();
        state.locations = [];
        state.rssLoaded = false;
        state.portfolio = null;
        state.rssItems = [];
        state.rssSourcesStatus = [];
        markReportsDirty();
        applyAuthState(res);
        showToast(t("warehouses.switchedToast", { name: res.warehouse?.name || "" }));
        await loadAll();
        if (state.activeTab === "raporlar") {
          await loadAndRenderReports(true);
        } else if (state.activeTab === "ldraw") {
          renderLDrawView();
        }
      } catch (err) {
        if (state.auth?.warehouse_id) {
          whSwitcher.value = String(state.auth.warehouse_id);
        }
        showToast(err.message, true);
      }
    });
  }

  document.getElementById("modal-backdrop").addEventListener("click", (e) => {
    if (e.target.id === "modal-backdrop") closeModal();
  });
  document.getElementById("photo-preview-backdrop").addEventListener("click", (e) => {
    if (e.target.id === "photo-preview-backdrop") closePhotoPreview();
  });

  // Single clean delegated router for all data-action buttons
  document.addEventListener("click", (e) => {
    document.querySelectorAll("details.toolbar-menu[open]").forEach((menu) => {
      if (!menu.contains(e.target) || e.target.closest(".toolbar-menu-item")) {
        menu.removeAttribute("open");
      }
    });
    const btn = e.target.closest("[data-action]");
    if (!btn) return;
    const action = btn.dataset.action;
    const id = btn.dataset.id;

    if (action === "go-home") {
      if (!isAuthGateActive()) {
        activateTab("ozet");
      }
    } else if (action === "set-lang") {
      switchLanguage(btn.dataset.lang);
    } else if (action === "kpi-click") {
      const fn = state.kpiActions[Number(btn.dataset.kpiIdx)];
      if (fn) fn();
    } else if (action === "open-import-modal") {
      navigateSettings("data");
    } else if (action === "open-settings-modal") {
      navigateSettings();
    } else if (action === "open-account-settings") {
      navigateSettings("account");
    } else if (action === "logout") {
      handleLogout();
    } else if (action === "open-action-part") {
      openActionModal("part", id, "remove");
    } else if (action === "open-action-set") {
      openActionModal("set", id, "remove");
    } else if (action === "action-modal-tab") {
      const tab = btn.dataset.tab;
      document.querySelectorAll(".modal-tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
      const remP = document.getElementById("action-panel-remove");
      const loanP = document.getElementById("action-panel-loan");
      if (remP) remP.classList.toggle("active", tab === "remove");
      if (loanP) loanP.classList.toggle("active", tab === "loan");
    } else if (action === "detail-part") {
      openPartDetail(id);
    } else if (action === "loan-part") {
      openActionModal("part", id, "loan");
    } else if (action === "edit-part") {
      openPartModal(id);
    } else if (action === "detail-set") {
      openSetDetail(id);
    } else if (action === "loan-set") {
      openActionModal("set", id, "loan");
    } else if (action === "edit-set") {
      openSetModal(id);
    } else if (action === "mark-found-missing") {
      markMissingFound(id);
    } else if (action === "edit-missing") {
      openMissingModal(id);
    } else if (action === "delete-missing") {
      deleteMissing(id);
    } else if (action === "edit-lookup") {
      openEditLookupModal(Number(id));
    } else if (action === "delete-lookup") {
      deleteLookup(Number(id));
    } else if (action === "return-loan") {
      returnLoan(id, { openPartDetail, openSetDetail });
    } else if (action === "download-loan-ics") {
      downloadLoanIcs(id);
    } else if (action === "delete-loan") {
      deleteLoan(id);
    } else if (action === "restore-removal") {
      restoreRemoval(id);
    } else if (action === "takip-subtab") {
      setTakipSubtab(btn.dataset.subtab);
    } else if (action === "report-subtab") {
      setReportSubtab(btn.dataset.subtab);
      loadAndRenderReports(true);
    } else if (action === "report-refresh") {
      loadAndRenderReports(true);
    } else if (action === "report-print") {
      window.print();
    } else if (action === "report-export-csv") {
      exportActiveReportCsv();
    } else if (action === "report-reset-filters") {
      resetActiveReportFilters();
    } else if (action === "calendar-prev-month") {
      shiftCalendarMonth(-1);
    } else if (action === "calendar-next-month") {
      shiftCalendarMonth(1);
    } else if (action === "calendar-today") {
      resetCalendarToday();
    } else if (action === "close-modal") {
      closeModal();
    } else if (action === "clear-photo") {
      clearUploaderState("modal-photo", uiState.activePhotoState);
    } else if (action === "clear-receipt-photo") {
      clearUploaderState("modal-receipt", uiState.activeReceiptPhotoState);
    } else if (action === "clear-brand-logo") {
      clearUploaderState("modal-brand-logo", uiState.activeBrandLogoState);
      markBrandingDirty();
    } else if (action === "clear-manual") {
      clearManualUploader();
    } else if (action === "brickognize-recognize") {
      runBrickognizeRecognition(btn.dataset.scope || "part", btn);
    } else if (action === "apply-brickognize-result") {
      applyBrickognizeCandidate(btn.dataset.scope || "part", btn.dataset.code || "", btn.dataset.name || "");
    } else if (action === "show-substitutes") {
      openSubstitutesModal(id);
    } else if (action === "mark-substituted-missing") {
      markMissingSubstituted(id);
    } else if (action === "settings-nav") {
      setSettingsSection(btn.dataset.section);
      renderSettingsView();
      if (typeof window !== "undefined" && typeof window.scrollTo === "function") {
        window.scrollTo({ top: 0, behavior: "instant" });
      }
    } else if (action === "settings-back") {
      activateTab(state.lastNonSettingsTab || "ozet");
    } else if (action === "view-legal-doc") {
      openLegalDocModal(btn.dataset.doc);
    } else if (action === "revert-branding") {
      renderSettingsView();
    } else if (action === "pick-brand-color") {
      const hex = (btn.dataset.color || "").toLowerCase();
      const picker = document.getElementById("brand-theme-color-picker");
      const hexInp = document.getElementById("brand-theme-color-hex");
      if (hex && picker && hexInp) {
        picker.value = hex;
        hexInp.value = hex;
        syncBrandingSwatches(hex);
        markBrandingDirty();
      }
    } else if (action === "reset-branding") {
      resetBrandingToDefaults();
    } else if (action === "enable-rss-quick") {
      enableRssQuick();
    } else if (action === "preview-photo") {
      openPhotoPreview(btn.dataset.src, btn.dataset.title);
    } else if (action === "close-photo-preview") {
      closePhotoPreview();
    } else if (action === "pick-color-shade") {
      const detailInp = document.getElementById("modal-color-detail");
      if (detailInp) {
        detailInp.value = btn.dataset.shade || "";
        detailInp.dispatchEvent(new Event("input", { bubbles: true }));
      }
    } else if (action === "catalog-lookup") {
      performCatalogLookup(btn.dataset.type, btn);
    } else if (action === "generate-form-barcode") {
      generateFormBarcode(btn.dataset.scope || "parts");
    } else if (action === "refresh-rss") {
      loadRssNews(true);
    } else if (action === "compare-sets") {
      openSetCompareModal();
    } else if (action === "open-ldraw-modal") {
      openLdrawModal();
    } else if (action === "save-manual-rates") {
      saveManualExchangeRates();
    } else if (action === "add-active-currency") {
      addActiveCurrency();
    } else if (action === "remove-active-currency") {
      removeActiveCurrency(btn.dataset.code || id);
    } else if (action === "refresh-rates") {
      if (btn.disabled) return;
      btn.disabled = true;
      btn.textContent = t("portfolio.ratesRefreshing");
      api("/api/portfolio?refresh=1")
        .then((data) => {
          state.portfolio = data;
          renderSummary({ renderParts, renderSets, renderMissing });
          if (state.activeTab === "ayarlar") renderSettingsView();
          showToast(t("portfolio.ratesUpdated"));
        })
        .catch(() => {
          showToast(t("portfolio.ratesError"), true);
          btn.disabled = false;
          btn.textContent = t("portfolio.refreshRates");
        });
    } else if (action === "open-rss-settings") {
      navigateSettings("feeds");
    } else if (
      action === "edit-rss-feed" ||
      action === "delete-rss-feed" ||
      action === "save-rss-feed" ||
      action === "cancel-rss-edit"
    ) {
      handleSettingsRssAction(action, id);
    } else if (
      action === "edit-search-provider" ||
      action === "delete-search-provider" ||
      action === "save-search-provider" ||
      action === "cancel-sp-edit"
    ) {
      handleSettingsProviderAction(action, id);
    } else if (action === "open-label-templates-settings") {
      navigateSettings("labels");
    } else if (
      action === "new-label-template" ||
      action === "preview-label-template" ||
      action === "edit-label-template" ||
      action === "duplicate-label-template" ||
      action === "set-default-label-template" ||
      action === "delete-label-template" ||
      action === "cancel-label-template-edit" ||
      action === "reset-label-templates"
    ) {
      handleSettingsLabelTemplateAction(action, id);
    } else if (action === "clear-table-selection") {
      const scope = btn.dataset.scope === "sets" ? "sets" : "parts";
      if (scope === "sets") {
        uiState.selectedSetIds.clear();
        renderSets();
      } else {
        uiState.selectedPartIds.clear();
        renderParts();
      }
    } else if (action === "print-labels") {
      openLabelStudio({ scope: btn.dataset.scope || "parts" });
    } else if (action === "print-single-label") {
      const scope = btn.dataset.type === "set" ? "sets" : "parts";
      openLabelStudio({ scope, preselectId: id });
    } else if (action === "trigger-print") {
      if (btn.disabled) return;
      window.print();
    } else if (action === "save-setting-key" || action === "clear-setting-key") {
      handleSettingsKeyAction(action, btn.dataset.target);
    } else if (action === "save-webhook-settings") {
      saveWebhookSettings();
    } else if (action === "clear-discord-webhook") {
      clearWebhookSecret("discord_webhook_url");
    } else if (action === "clear-telegram-token") {
      clearWebhookSecret("telegram_bot_token");
    } else if (action === "test-webhook") {
      sendTestWebhook();
    } else if (action === "send-overdue-webhook") {
      sendOverdueWebhookDigest();
    } else if (action === "ext-import-pick") {
      pickExternalImportFile();
    } else if (action === "ext-import-preview") {
      previewExternalImport();
    } else if (action === "ext-import-commit") {
      commitExternalImport();
    } else if (action === "add-location") {
      addStorageLocation();
    } else if (action === "edit-location") {
      openEditLocationModal(Number(id));
    } else if (action === "delete-location") {
      deleteStorageLocation(Number(id));
    }
  });

  document.addEventListener("change", (e) => {
    const target = e.target;
    if (!target) return;
    if (target.id === "parts-select-all" || target.id === "sets-select-all") {
      const scope = target.id === "sets-select-all" ? "sets" : "parts";
      const visibleIds = scope === "sets" ? getVisibleSetIds() : getVisiblePartIds();
      const sel = scope === "sets" ? uiState.selectedSetIds : uiState.selectedPartIds;
      if (target.checked) {
        visibleIds.forEach((id) => sel.add(id));
      } else {
        visibleIds.forEach((id) => sel.delete(id));
      }
      document.querySelectorAll(`.row-select-cb[data-scope="${scope}"]`).forEach((cb) => {
        cb.checked = target.checked;
      });
      syncBulkSelectionUI(scope);
      return;
    }
    if (target.classList.contains("row-select-cb")) {
      const scope = target.dataset.scope === "sets" ? "sets" : "parts";
      const id = target.dataset.id;
      const sel = scope === "sets" ? uiState.selectedSetIds : uiState.selectedPartIds;
      if (id) {
        if (target.checked) sel.add(id);
        else sel.delete(id);
      }
      syncBulkSelectionUI(scope);
    }
  });

  try {
    const boot = readSsrBootstrap();
    const serverDefaultLang = boot?.settings?.default_language;
    const targetLang = window.I18n ? window.I18n.detectInitialLang(serverDefaultLang) : "en";
    if (
      boot &&
      window.I18n &&
      boot.lang === targetLang &&
      boot.locale &&
      boot.summary &&
      window.I18n.hydrateFromBootstrap(boot.lang, boot.locale)
    ) {
      syncLangSwitcherUI();
      updateExportLinks();
      if (boot.auth?.auth_mode === "auth" && (!boot.auth?.authenticated || Number(boot.auth?.warehouse_id || 0) <= 0)) {
        if (boot.settings) state.settings = boot.settings;
        if (boot.branding) state.branding = boot.branding;
        applyAuthState(boot.auth);
        applyBrandingUI();
        renderAuthGate();
        if (boot.auth?.authenticated) {
          openSettingsPage("warehouse");
        }
      } else {
        hydrateFromBootstrap(boot);
        if (can("view_prices_invoices") && !state.portfolio) {
          api("/api/portfolio")
            .then((p) => {
              state.portfolio = p;
              renderPortfolioCard();
              if (state.activeTab === "ayarlar") renderSettingsView();
            })
            .catch(() => {});
        }
        renderAuthGate();
      }
    } else {
      if (window.I18n) {
        await window.I18n.initI18n();
      }
      syncLangSwitcherUI();
      updateExportLinks();
      await loadAll();
    }

    if (state.activeTab === "raporlar" && !isAuthGateActive()) {
      loadAndRenderReports();
    } else if (state.activeTab === "ldraw" && !isAuthGateActive()) {
      renderLDrawView();
    }

    const urlParams = new URLSearchParams(window.location.search);
    const scanParam = urlParams.get("scan");
    if (scanParam && scanParam.trim() && !isAuthGateActive()) {
      resolveScannedInput(scanParam);
      urlParams.delete("scan");
      const remaining = urlParams.toString();
      const nextUrl = window.location.pathname + (remaining ? `?${remaining}` : "") + window.location.hash;
      window.history.replaceState(null, "", nextUrl);
    }
  } catch (err) {
    showToast(err.message, true);
  }
});
