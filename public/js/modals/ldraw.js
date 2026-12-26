import { api, loadAll } from "../api.js";
import { createLDraw3DViewer } from "../ldraw_3d.js";
import { currentLang, setActiveTab, t } from "../state.js";
import { esc, showToast } from "../utils.js";

const MAX_LDRAW_BYTES = 5 * 1024 * 1024;

let lastReport = null;
let selectedFile = null;
let selectedMatchMode = "exact";
let filterMissingOnly = false;
let isBusy = false;
let activeViewer = null;
let boundRoot = null;

function destroyViewer() {
  if (activeViewer) {
    activeViewer.destroy();
    activeViewer = null;
  }
}

function readFileAsBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result || "");
      const idx = result.indexOf(",");
      resolve(idx >= 0 ? result.slice(idx + 1) : result);
    };
    reader.onerror = () => reject(new Error(t("errors.ldraw_read_failed")));
    reader.readAsDataURL(file);
  });
}

function formatStatusPill(status) {
  if (status === "ok") {
    return `<span class="ldraw-status-pill ldraw-status-ok">${esc(t("ldraw.statusOk"))}</span>`;
  }
  if (status === "partial") {
    return `<span class="ldraw-status-pill ldraw-status-partial">${esc(t("ldraw.statusPartial"))}</span>`;
  }
  return `<span class="ldraw-status-pill ldraw-status-missing">${esc(t("ldraw.statusMissing"))}</span>`;
}

function renderResults(container) {
  if (!container) return;
  destroyViewer();
  if (!lastReport) {
    container.innerHTML = "";
    return;
  }

  const pctRaw = Number(lastReport.buildability_pct);
  const pct = Number.isFinite(pctRaw) ? Math.max(0, Math.min(100, pctRaw)) : 0;
  const pctLabel = Number.isInteger(pct) ? String(pct) : pct.toFixed(1);
  const totalReq = Number(lastReport.total_required) || 0;
  const totalAvail = Number(lastReport.total_available) || 0;
  const totalMissing = Number(lastReport.total_missing) || 0;
  const warnings = Array.isArray(lastReport.warnings) ? lastReport.warnings : [];
  const allItems = Array.isArray(lastReport.items) ? lastReport.items : [];
  const missingItems = Array.isArray(lastReport.missing_items) ? lastReport.missing_items : [];
  const visibleItems = filterMissingOnly
    ? allItems.filter((it) => it && it.status !== "ok")
    : allItems;

  const warningsHtml = warnings.length
    ? `
      <div class="ldraw-warnings">
        <div class="ldraw-warnings-title">${esc(t("ldraw.warningsTitle"))}</div>
        <ul class="ldraw-warnings-list">
          ${warnings.map((w) => `<li>${esc(w)}</li>`).join("")}
        </ul>
      </div>`
    : "";

  const rowsHtml = visibleItems.length
    ? visibleItems
        .map((item) => {
          const colorText = item.color_name
            ? `${item.color_name}${item.ldraw_color !== undefined && item.ldraw_color !== null ? ` (#${item.ldraw_color})` : ""}`
            : `#${item.ldraw_color ?? ""}`;
          return `
            <tr>
              <td><code>${esc(item.part_code || "-")}</code></td>
              <td>${esc(colorText)}</td>
              <td class="num">${esc(item.required ?? 0)}</td>
              <td class="num">${esc(item.available ?? 0)}</td>
              <td class="num">${esc(item.missing ?? 0)}</td>
              <td>${formatStatusPill(item.status)}</td>
            </tr>`;
        })
        .join("")
    : `
      <tr>
        <td colspan="6" class="ldraw-empty-cell">${esc(t("ldraw.noRows"))}</td>
      </tr>`;

  const missingCount = missingItems.length;
  const addDisabled = missingCount === 0 || isBusy ? " disabled" : "";

  const scene = lastReport.scene || null;
  const sceneInstances = Number(scene?.instance_count ?? (Array.isArray(scene?.instances) ? scene.instances.length : 0)) || 0;
  const scenePrimitives = Number(scene?.primitive_count ?? (Array.isArray(scene?.primitives) ? scene.primitives.length : 0)) || 0;
  const sceneTotalCount = sceneInstances + scenePrimitives;
  const hasSceneGeometry = Boolean(scene && sceneTotalCount > 0);
  const hasEmptyScene = Boolean(scene && !hasSceneGeometry);

  const preview3dHtml = hasSceneGeometry
    ? `
      <div class="ldraw-3d-card">
        <div class="ldraw-3d-header">
          <div class="ldraw-3d-title-wrap">
            <h4 class="ldraw-3d-title">${esc(t("ldraw.preview3dTitle"))}</h4>
            <span class="ldraw-3d-hint">${esc(t("ldraw.preview3dHint"))}</span>
          </div>
          ${scene.truncated ? `<span class="ldraw-3d-truncated">${esc(t("ldraw.preview3dTruncated", { count: sceneTotalCount }))}</span>` : ""}
        </div>

        <div class="ldraw-3d-toolbar">
          <div class="ldraw-3d-controls">
            <button type="button" class="ldraw-3d-btn active" data-mode="original" aria-pressed="true">${esc(t("ldraw.preview3dColorsOriginal"))}</button>
            <button type="button" class="ldraw-3d-btn" data-mode="availability" aria-pressed="false">${esc(t("ldraw.preview3dColorsStock"))}</button>
          </div>
          <div class="ldraw-3d-layer-wrap">
            <label for="ldraw-3d-layer">${esc(t("ldraw.preview3dLayerLabel"))}</label>
            <input id="ldraw-3d-layer" type="range" min="1" max="1" value="1" />
            <span id="ldraw-3d-layer-val" class="ldraw-3d-layer-val">1 / 1</span>
          </div>
          <div class="ldraw-3d-controls">
            <button type="button" id="ldraw-3d-zoom-out" class="ldraw-3d-btn">${esc(t("ldraw.preview3dZoomOut"))}</button>
            <button type="button" id="ldraw-3d-zoom-in" class="ldraw-3d-btn">${esc(t("ldraw.preview3dZoomIn"))}</button>
            <button type="button" id="ldraw-3d-reset" class="ldraw-3d-btn">${esc(t("ldraw.preview3dReset"))}</button>
          </div>
        </div>

        <canvas id="ldraw-3d-canvas" class="ldraw-3d-canvas"></canvas>

        <div class="ldraw-3d-legend">
          <span class="ldraw-3d-legend-item"><span class="ldraw-3d-dot ok"></span>${esc(t("ldraw.statusOk"))}</span>
          <span class="ldraw-3d-legend-item"><span class="ldraw-3d-dot partial"></span>${esc(t("ldraw.statusPartial"))}</span>
          <span class="ldraw-3d-legend-item"><span class="ldraw-3d-dot missing"></span>${esc(t("ldraw.statusMissing"))}</span>
        </div>
      </div>`
    : hasEmptyScene
      ? `<div class="ldraw-3d-card ldraw-3d-empty">${esc(t("ldraw.preview3dEmpty"))}</div>`
      : "";

  container.innerHTML = `
    <div class="ldraw-workspace-grid">
      <div class="ldraw-workspace-left">
        ${preview3dHtml || `<div class="ldraw-3d-card ldraw-3d-empty">${esc(t("ldraw.preview3dEmpty"))}</div>`}
      </div>

      <div class="ldraw-workspace-right">
        <div class="ldraw-progress-card">
          <div class="ldraw-progress-header">
            <span>${esc(t("ldraw.buildabilityLabel"))}</span>
            <strong class="ldraw-progress-pct">${esc(pctLabel)}%</strong>
          </div>
          <div class="ldraw-progress-bar" role="progressbar" aria-valuenow="${esc(pct)}" aria-valuemin="0" aria-valuemax="100">
            <div class="ldraw-progress-fill" style="width:${esc(pct)}%"></div>
          </div>
        </div>

        <div class="ldraw-kpi-row">
          <div class="ldraw-kpi-card">
            <span class="ldraw-kpi-label">${esc(t("ldraw.kpiRequired"))}</span>
            <strong class="ldraw-kpi-value">${esc(totalReq)}</strong>
          </div>
          <div class="ldraw-kpi-card">
            <span class="ldraw-kpi-label">${esc(t("ldraw.kpiAvailable"))}</span>
            <strong class="ldraw-kpi-value ldraw-kpi-ok">${esc(totalAvail)}</strong>
          </div>
          <div class="ldraw-kpi-card">
            <span class="ldraw-kpi-label">${esc(t("ldraw.kpiMissing"))}</span>
            <strong class="ldraw-kpi-value ldraw-kpi-missing">${esc(totalMissing)}</strong>
          </div>
        </div>

        ${warningsHtml}

        <div class="ldraw-table-toolbar">
          <label class="ldraw-filter-check">
            <input type="checkbox" id="ldraw-filter-missing" ${filterMissingOnly ? "checked" : ""} />
            <span>${esc(t("ldraw.filterMissingOnly"))}</span>
          </label>
          <button type="button" id="ldraw-btn-add-missing" class="btn btn-primary btn-sm" data-action="ldraw-add-missing"${addDisabled}>
            ${esc(t("ldraw.addMissingBtn"))}
          </button>
        </div>

        <div class="ldraw-table-wrap">
          <table class="compact-table ldraw-bom-table">
            <thead>
              <tr>
                <th>${esc(t("ldraw.colPart"))}</th>
                <th>${esc(t("ldraw.colColor"))}</th>
                <th class="num">${esc(t("ldraw.colRequired"))}</th>
                <th class="num">${esc(t("ldraw.colAvailable"))}</th>
                <th class="num">${esc(t("ldraw.colMissing"))}</th>
                <th>${esc(t("ldraw.colStatus"))}</th>
              </tr>
            </thead>
            <tbody>${rowsHtml}</tbody>
          </table>
        </div>
      </div>
    </div>
  `;

  if (hasSceneGeometry) {
    initPreview3D(container, scene);
  }
}

function initPreview3D(container, scene) {
  const canvas = container.querySelector("#ldraw-3d-canvas");
  if (!canvas) return;

  activeViewer = createLDraw3DViewer(canvas, scene, {
    emptyLabel: t("ldraw.preview3dEmpty"),
  });

  const layerSlider = container.querySelector("#ldraw-3d-layer");
  const layerValEl = container.querySelector("#ldraw-3d-layer-val");
  const modeBtns = Array.from(container.querySelectorAll(".ldraw-3d-btn[data-mode]"));
  const zoomOutBtn = container.querySelector("#ldraw-3d-zoom-out");
  const zoomInBtn = container.querySelector("#ldraw-3d-zoom-in");
  const resetBtn = container.querySelector("#ldraw-3d-reset");

  const syncLayerDisplay = () => {
    const info = activeViewer?.getInfo();
    const maxLayers = Math.max(1, Number(info?.maxLayers) || 1);
    const currentLayer = Math.max(1, Math.min(maxLayers, Number(info?.currentLayer) || maxLayers));
    if (layerSlider) {
      layerSlider.min = "1";
      layerSlider.max = String(maxLayers);
      layerSlider.value = String(currentLayer);
      layerSlider.disabled = maxLayers <= 1;
    }
    if (layerValEl) {
      layerValEl.textContent = `${currentLayer} / ${maxLayers}`;
    }
  };

  syncLayerDisplay();

  modeBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      const mode = btn.dataset.mode || "original";
      activeViewer?.setColorMode(mode);
      modeBtns.forEach((b) => {
        const isActive = b === btn;
        b.classList.toggle("active", isActive);
        b.setAttribute("aria-pressed", isActive ? "true" : "false");
      });
    });
  });

  if (layerSlider) {
    layerSlider.addEventListener("input", () => {
      const val = Number(layerSlider.value) || 1;
      activeViewer?.setMaxStep(val);
      syncLayerDisplay();
    });
  }

  if (zoomOutBtn) {
    zoomOutBtn.addEventListener("click", () => {
      activeViewer?.zoomOut();
    });
  }
  if (zoomInBtn) {
    zoomInBtn.addEventListener("click", () => {
      activeViewer?.zoomIn();
    });
  }
  if (resetBtn) {
    resetBtn.addEventListener("click", () => {
      activeViewer?.resetView();
    });
  }

  activeViewer.resize();
  activeViewer.render();
  if (typeof requestAnimationFrame === "function") {
    requestAnimationFrame(() => {
      activeViewer?.resize();
    });
  }
}

function setBusyState(root, busy) {
  isBusy = busy;
  if (!root) return;
  const analyzeBtn = root.querySelector("#ldraw-btn-analyze");
  const exportBtn = root.querySelector("#ldraw-btn-export-tray");
  const addBtn = root.querySelector("#ldraw-btn-add-missing");
  if (analyzeBtn) analyzeBtn.disabled = busy;
  if (exportBtn) exportBtn.disabled = busy;
  if (addBtn) {
    const hasMissing = Array.isArray(lastReport?.missing_items) && lastReport.missing_items.length > 0;
    addBtn.disabled = busy || !hasMissing;
  }
}

async function handleAnalyze(root) {
  if (isBusy) return;
  if (!selectedFile) {
    showToast(t("ldraw.noFileSelected"), true);
    return;
  }
  if (selectedFile.size > MAX_LDRAW_BYTES) {
    showToast(t("errors.ldraw_file_too_large"), true);
    return;
  }

  const modeSelect = root.querySelector("#ldraw-match-mode");
  const matchMode = modeSelect ? modeSelect.value : "exact";
  const resultsEl = root.querySelector("#ldraw-results-area");

  setBusyState(root, true);
  try {
    const base64Data = await readFileAsBase64(selectedFile);
    const report = await api("/api/ldraw/analyze", {
      method: "POST",
      body: JSON.stringify({
        data: base64Data,
        filename: selectedFile.name,
        match_mode: matchMode,
      }),
    });
    lastReport = report;
    filterMissingOnly = false;
    renderResults(resultsEl);
  } catch (err) {
    showToast(err.message, true);
  } finally {
    setBusyState(root, false);
  }
}

async function handleAddMissing(root) {
  if (isBusy) return;
  const items = Array.isArray(lastReport?.missing_items) ? lastReport.missing_items : [];
  if (!items.length) {
    showToast(t("ldraw.noMissingToAdd"), true);
    return;
  }

  setBusyState(root, true);
  try {
    const res = await api("/api/ldraw/add-missing", {
      method: "POST",
      body: JSON.stringify({ items }),
    });
    showToast(t("ldraw.missingAddedToast", { count: Number(res?.added) || items.length }));
    await loadAll();
  } catch (err) {
    showToast(err.message, true);
  } finally {
    setBusyState(root, false);
  }
}

async function handleExportTray(root) {
  if (isBusy) return;
  setBusyState(root, true);
  try {
    const res = await fetch("/api/ldraw/export-tray", {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "Accept-Language": currentLang(),
      },
      body: JSON.stringify({}),
    });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new Error(data.error || t("toast.request_failed", { status: res.status }));
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "parts_tray.ldr";
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    showToast(t("ldraw.trayDownloadedToast"));
  } catch (err) {
    showToast(err.message, true);
  } finally {
    setBusyState(root, false);
  }
}

function handleRootClick(e) {
  const root = document.getElementById("ldraw-root");
  if (!root) return;
  const btn = e.target.closest("[data-action]");
  if (!btn || !root.contains(btn)) return;
  const action = btn.dataset.action;
  if (action === "ldraw-pick-file") {
    const fileInput = root.querySelector("#ldraw-file-input");
    if (fileInput) fileInput.click();
  } else if (action === "ldraw-analyze") {
    handleAnalyze(root);
  } else if (action === "ldraw-export-tray") {
    handleExportTray(root);
  } else if (action === "ldraw-add-missing") {
    handleAddMissing(root);
  }
}

function handleRootChange(e) {
  const root = document.getElementById("ldraw-root");
  if (!root) return;
  const target = e.target;
  if (!target) return;

  if (target.id === "ldraw-file-input") {
    const fileNameEl = root.querySelector("#ldraw-file-name");
    const file = target.files && target.files[0] ? target.files[0] : null;
    if (file && file.size > MAX_LDRAW_BYTES) {
      selectedFile = null;
      target.value = "";
      if (fileNameEl) fileNameEl.textContent = t("ldraw.noFileSelected");
      showToast(t("errors.ldraw_file_too_large"), true);
      return;
    }
    selectedFile = file;
    if (fileNameEl) {
      fileNameEl.textContent = file ? file.name : t("ldraw.noFileSelected");
    }
  } else if (target.id === "ldraw-match-mode") {
    selectedMatchMode = target.value || "exact";
  } else if (target.id === "ldraw-filter-missing") {
    const resultsEl = root.querySelector("#ldraw-results-area");
    filterMissingOnly = Boolean(target.checked);
    renderResults(resultsEl);
  }
}

export function destroyLDrawView({ resetState = false } = {}) {
  destroyViewer();
  if (resetState) {
    lastReport = null;
    selectedFile = null;
    selectedMatchMode = "exact";
    filterMissingOnly = false;
    isBusy = false;
  }
}

export function renderLDrawView() {
  const root = document.getElementById("ldraw-root");
  if (!root) return;

  destroyViewer();

  root.innerHTML = `
    <div class="ldraw-page-shell">
      <div class="ldraw-page-header">
        <div>
          <h2>${esc(t("ldraw.modalTitle"))}</h2>
          <p class="ldraw-subtitle">${esc(t("ldraw.subtitle"))}</p>
        </div>
      </div>

      <div class="ldraw-top-card">
        <div class="ldraw-top-row">
          <div class="ldraw-field ldraw-file-field">
            <input id="ldraw-file-input" type="file" accept=".ldr,.mpd,.io" class="hidden" />
            <button type="button" class="btn btn-secondary btn-sm" data-action="ldraw-pick-file">
              ${esc(t("ldraw.pickFileBtn"))}
            </button>
            <span id="ldraw-file-name" class="ldraw-file-name">${esc(selectedFile ? selectedFile.name : t("ldraw.noFileSelected"))}</span>
          </div>

          <div class="ldraw-field">
            <label for="ldraw-match-mode">${esc(t("ldraw.matchModeLabel"))}</label>
            <select id="ldraw-match-mode">
              <option value="exact"${selectedMatchMode === "exact" ? " selected" : ""}>${esc(t("ldraw.matchExact"))}</option>
              <option value="color_family"${selectedMatchMode === "color_family" ? " selected" : ""}>${esc(t("ldraw.matchFamily"))}</option>
              <option value="any_color"${selectedMatchMode === "any_color" ? " selected" : ""}>${esc(t("ldraw.matchAny"))}</option>
            </select>
          </div>

          <div class="ldraw-actions-row">
            <button type="button" id="ldraw-btn-analyze" class="btn btn-primary btn-sm" data-action="ldraw-analyze"${isBusy ? " disabled" : ""}>
              ${esc(t("ldraw.analyzeBtn"))}
            </button>
            <button type="button" id="ldraw-btn-export-tray" class="btn btn-secondary btn-sm" data-action="ldraw-export-tray"${isBusy ? " disabled" : ""}>
              ${esc(t("ldraw.exportTrayBtn"))}
            </button>
          </div>
        </div>
      </div>

      <div id="ldraw-results-area" class="ldraw-results-area"></div>
    </div>
  `;

  if (boundRoot !== root) {
    root.addEventListener("click", handleRootClick);
    root.addEventListener("change", handleRootChange);
    boundRoot = root;
  }

  if (lastReport) {
    const resultsEl = root.querySelector("#ldraw-results-area");
    renderResults(resultsEl);
  }
}

export function openLdrawModal() {
  setActiveTab("ldraw");
  renderLDrawView();
  if (typeof window !== "undefined" && typeof window.scrollTo === "function") {
    window.scrollTo({ top: 0, behavior: "instant" });
  }
}

export const openLDrawModal = openLdrawModal;
