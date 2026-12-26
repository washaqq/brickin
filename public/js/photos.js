import { api } from "./api.js";
import { t } from "./state.js";
import { esc, formatBytes, renderCustomFilePickerHtml, showToast } from "./utils.js";

let cachedWebpSupport = null;

function dataUrlByteSize(dataUrl) {
  const idx = dataUrl.indexOf("base64,");
  if (idx === -1) return 0;
  const b64 = dataUrl.slice(idx + 7);
  let padding = 0;
  if (b64.endsWith("==")) padding = 2;
  else if (b64.endsWith("=")) padding = 1;
  return Math.max(0, Math.floor((b64.length * 3) / 4) - padding);
}

function supportsWebP() {
  if (cachedWebpSupport !== null) return cachedWebpSupport;
  try {
    const c = document.createElement("canvas");
    c.width = 1;
    c.height = 1;
    cachedWebpSupport = c.toDataURL("image/webp").startsWith("data:image/webp");
  } catch {
    cachedWebpSupport = false;
  }
  return cachedWebpSupport;
}

async function loadImageSource(file) {
  if (typeof createImageBitmap === "function") {
    try {
      const bitmap = await createImageBitmap(file);
      return {
        source: bitmap,
        width: bitmap.width,
        height: bitmap.height,
        cleanup: () => bitmap.close && bitmap.close(),
      };
    } catch {
      // Fall through to Image + ObjectURL fallback
    }
  }

  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      resolve({
        source: img,
        width: img.naturalWidth || img.width,
        height: img.naturalHeight || img.height,
        cleanup: () => URL.revokeObjectURL(url),
      });
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error(t("photos.error_read_image")));
    };
    img.src = url;
  });
}

function encodeCanvasImage(source, origW, origH, maxDim, mimeType, quality) {
  const longest = Math.max(origW, origH);
  let width = origW;
  let height = origH;
  if (longest > maxDim) {
    const scale = maxDim / longest;
    width = Math.max(1, Math.round(origW * scale));
    height = Math.max(1, Math.round(origH * scale));
  }

  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = "high";

  if (mimeType === "image/jpeg") {
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, width, height);
  }
  ctx.drawImage(source, 0, 0, width, height);

  const dataUrl = canvas.toDataURL(mimeType, quality);
  return {
    dataUrl,
    mimeType,
    compressedSize: dataUrlByteSize(dataUrl),
    width,
    height,
  };
}

export async function compressImageFile(file) {
  if (!file || !file.type.startsWith("image/")) {
    throw new Error(t("photos.error_invalid_image"));
  }

  const TARGET_MAX_BYTES = 220 * 1024;
  const HARD_MAX_BYTES = 480 * 1024;
  const mimeType = supportsWebP() ? "image/webp" : "image/jpeg";
  const loaded = await loadImageSource(file);

  try {
    const { source, width: origW, height: origH } = loaded;
    let best = null;

    for (const quality of [0.84, 0.78, 0.72]) {
      best = encodeCanvasImage(source, origW, origH, 1024, mimeType, quality);
      if (best.compressedSize <= TARGET_MAX_BYTES) break;
    }

    if (best.compressedSize > TARGET_MAX_BYTES) {
      best = encodeCanvasImage(source, origW, origH, 800, mimeType, 0.76);
    }

    if (best.compressedSize > HARD_MAX_BYTES) {
      best = encodeCanvasImage(source, origW, origH, 800, mimeType, 0.65);
    }

    return {
      dataUrl: best.dataUrl,
      mimeType: best.mimeType,
      originalSize: file.size,
      compressedSize: best.compressedSize,
      width: best.width,
      height: best.height,
    };
  } finally {
    loaded.cleanup();
  }
}

export function renderPhotoFieldHtml(
  existingPhotoUrl,
  labelText,
  prefix = "modal-photo",
  clearAction = "clear-photo",
  clearBtnKey = "actions.clear_photo",
  currentInfoKey = "photos.current_photo"
) {
  const hasPhoto = Boolean(existingPhotoUrl);
  const label = labelText || t("photos.label");
  return `
    <div class="form-field full photo-upload-field">
      <label for="${esc(prefix)}-input">${esc(label)}</label>
      <div class="photo-upload-controls">
        ${renderCustomFilePickerHtml(`${prefix}-input`, "image/*")}
        <button type="button" id="${esc(prefix)}-clear" class="btn btn-danger btn-sm ${hasPhoto ? "" : "hidden"}" data-action="${esc(clearAction)}">${esc(t(clearBtnKey))}</button>
      </div>
      <div id="${esc(prefix)}-preview-wrap" class="photo-preview-wrap ${hasPhoto ? "" : "hidden"}">
        <button type="button" id="${esc(prefix)}-preview-btn" class="photo-modal-preview-btn" data-action="preview-photo" data-src="${esc(existingPhotoUrl || "")}" data-title="${esc(label)}" title="${esc(t("photos.click_to_zoom"))}">
          <img id="${esc(prefix)}-preview-img" src="${esc(existingPhotoUrl || "")}" alt="${esc(label)}" class="photo-modal-preview" />
        </button>
        <div id="${esc(prefix)}-info" class="photo-info muted">${hasPhoto ? esc(t(currentInfoKey)) : ""}</div>
      </div>
    </div>`;
}

export function bindPhotoUploader(prefix, existingId, existingUrl, stateSetter, stateGetter) {
  stateSetter({
    existingPhotoId: existingId || "",
    existingPhotoUrl: existingUrl || "",
    pendingPhoto: null,
    removed: false,
  });

  const input = document.getElementById(`${prefix}-input`);
  const filenameEl = document.getElementById(`${prefix}-input-filename`);
  const previewWrap = document.getElementById(`${prefix}-preview-wrap`);
  const previewImg = document.getElementById(`${prefix}-preview-img`);
  const previewBtn = document.getElementById(`${prefix}-preview-btn`);
  const infoEl = document.getElementById(`${prefix}-info`);
  const clearBtn = document.getElementById(`${prefix}-clear`);
  if (!input) return;

  input.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) {
      if (filenameEl) filenameEl.textContent = t("common.noFileSelected");
      return;
    }
    if (filenameEl) filenameEl.textContent = file.name;
    infoEl.textContent = t("photos.compressing");
    previewWrap.classList.remove("hidden");
    try {
      const compressed = await compressImageFile(file);
      const st = stateGetter();
      st.pendingPhoto = compressed;
      st.removed = false;

      previewImg.src = compressed.dataUrl;
      previewBtn.dataset.src = compressed.dataUrl;
      previewBtn.dataset.title = file.name || t("photos.selected_image");
      const fmtLabel = compressed.mimeType === "image/webp" ? "WebP" : "JPEG";
      infoEl.textContent = t("photos.compressed_info", {
        original: formatBytes(compressed.originalSize),
        compressed: formatBytes(compressed.compressedSize),
        format: fmtLabel,
        width: compressed.width,
        height: compressed.height,
      });
      clearBtn.classList.remove("hidden");
    } catch (err) {
      showToast(err.message || t("photos.error_process_image"), true);
      e.target.value = "";
      if (filenameEl) filenameEl.textContent = t("common.noFileSelected");
      const st = stateGetter();
      if (!st.existingPhotoUrl || st.removed) {
        previewWrap.classList.add("hidden");
      }
    }
  });
}

export function clearUploaderState(prefix, photoState) {
  if (!photoState) return;
  photoState.pendingPhoto = null;
  photoState.removed = true;

  const input = document.getElementById(`${prefix}-input`);
  const filenameEl = document.getElementById(`${prefix}-input-filename`);
  const previewWrap = document.getElementById(`${prefix}-preview-wrap`);
  const previewImg = document.getElementById(`${prefix}-preview-img`);
  const previewBtn = document.getElementById(`${prefix}-preview-btn`);
  const infoEl = document.getElementById(`${prefix}-info`);
  const clearBtn = document.getElementById(`${prefix}-clear`);

  if (input) input.value = "";
  if (filenameEl) filenameEl.textContent = t("common.noFileSelected");
  if (previewImg) previewImg.src = "";
  if (previewBtn) previewBtn.dataset.src = "";
  if (infoEl) infoEl.textContent = "";
  if (previewWrap) previewWrap.classList.add("hidden");
  if (clearBtn) clearBtn.classList.add("hidden");
}

export async function resolveUploadedPhotoId(photoState, fallbackId) {
  if (!photoState) return fallbackId || "";
  if (photoState.pendingPhoto) {
    const p = photoState.pendingPhoto;
    const uploaded = await api("/api/photos", {
      method: "POST",
      body: JSON.stringify({
        data: p.dataUrl,
        width: p.width,
        height: p.height,
      }),
    });
    return uploaded.photo_id;
  }
  if (photoState.removed) return "";
  return fallbackId || "";
}

export function openPhotoPreview(src, title) {
  if (!src) return;
  const backdrop = document.getElementById("photo-preview-backdrop");
  const img = document.getElementById("photo-preview-img");
  const titleEl = document.getElementById("photo-preview-title");
  const fallbackTitle = t("modals.photo_preview");
  img.src = src;
  img.alt = title || fallbackTitle;
  titleEl.textContent = title || fallbackTitle;
  backdrop.classList.remove("hidden");
}

export function closePhotoPreview() {
  const backdrop = document.getElementById("photo-preview-backdrop");
  const img = document.getElementById("photo-preview-img");
  if (!backdrop) return;
  backdrop.classList.add("hidden");
  if (img) img.src = "";
}
