(function () {
  "use strict";

  const photos = window.MWM_PHOTOS || [];
  let settingsData = window.MWM_SETTINGS || { global: {}, photos: {} };
  const photoUrlBase = window.MWM_PHOTO_URL_BASE;

  const stage = document.getElementById("previewStage");
  const previewPhoto = document.getElementById("previewPhoto");
  const vignetteOverlay = document.getElementById("vignetteOverlay");
  const wmHandle = document.getElementById("wmHandle");
  const wmImage = document.getElementById("wmImage");
  const resizeHandle = document.getElementById("resizeHandle");
  const activeFilenameEl = document.getElementById("activeFilename");
  const customBadge = document.getElementById("customBadge");

  const sizeRange = document.getElementById("sizeRange");
  const xRange = document.getElementById("xRange");
  const yRange = document.getElementById("yRange");
  const opacityRange = document.getElementById("opacityRange");
  const vignetteRange = document.getElementById("vignetteRange");
  const sizeVal = document.getElementById("sizeVal");
  const xVal = document.getElementById("xVal");
  const yVal = document.getElementById("yVal");
  const opacityVal = document.getElementById("opacityVal");
  const vignetteVal = document.getElementById("vignetteVal");

  const applyAllBtn = document.getElementById("applyAllBtn");
  const resetPhotoBtn = document.getElementById("resetPhotoBtn");
  const exportForm = document.getElementById("exportForm");
  const exportBtn = document.getElementById("exportBtn");

  let activeFilename = photos[0];
  let wmNaturalRatio = 1; // height / width
  let saveTimer = null;

  // ---------------------------------------------------------------
  // Settings helpers
  // ---------------------------------------------------------------

  function getEffectiveSettings(filename) {
    const g = settingsData.global || {};
    const o = (settingsData.photos && settingsData.photos[filename]) || {};
    return Object.assign({ x: 50, y: 90, size: 20, opacity: 100, vignette: 0 }, g, o);
  }

  function hasOverride(filename) {
    const o = settingsData.photos && settingsData.photos[filename];
    return !!(o && Object.keys(o).length > 0);
  }

  function refreshBadges() {
    document.querySelectorAll(".thumb-item").forEach((el) => {
      const fname = el.dataset.filename;
      const badge = el.querySelector(".badge-custom");
      if (hasOverride(fname)) {
        badge.classList.remove("d-none");
      } else {
        badge.classList.add("d-none");
      }
    });
    if (hasOverride(activeFilename)) {
      customBadge.classList.remove("d-none");
    } else {
      customBadge.classList.add("d-none");
    }
  }

  // ---------------------------------------------------------------
  // Rendering the handle from settings
  // ---------------------------------------------------------------

  function renderHandleFromSettings(s) {
    const stageW = stage.clientWidth;
    const stageH = stage.clientHeight;
    if (!stageW || !stageH) return;

    const widthPx = Math.max(4, (s.size / 100) * stageW);
    const heightPx = Math.max(4, widthPx * wmNaturalRatio);
    const leftPx = (s.x / 100) * stageW - widthPx / 2;
    const topPx = (s.y / 100) * stageH - heightPx / 2;

    wmHandle.style.width = widthPx + "px";
    wmHandle.style.height = heightPx + "px";
    wmHandle.style.left = leftPx + "px";
    wmHandle.style.top = topPx + "px";
    wmImage.style.opacity = s.opacity / 100;

    renderVignetteOverlay(s.vignette || 0, stageW, stageH);
  }

  function renderVignetteOverlay(amount, stageW, stageH) {
    const strength = clamp(amount, 0, 100) / 100;
    if (strength <= 0) {
      vignetteOverlay.style.boxShadow = "none";
      return;
    }
    const span = Math.max(stageW, stageH);
    const blur = span * 0.35 * strength;
    const spread = span * 0.12 * strength;
    const darkness = Math.min(0.85, strength);
    vignetteOverlay.style.boxShadow =
      `inset 0 0 ${blur}px ${spread}px rgba(0,0,0,${darkness})`;
  }

  function updateSliders(s) {
    sizeRange.value = s.size;
    xRange.value = s.x;
    yRange.value = s.y;
    opacityRange.value = s.opacity;
    vignetteRange.value = s.vignette || 0;
    sizeVal.textContent = Math.round(s.size) + "%";
    xVal.textContent = Math.round(s.x) + "%";
    yVal.textContent = Math.round(s.y) + "%";
    opacityVal.textContent = Math.round(s.opacity) + "%";
    vignetteVal.textContent = Math.round(s.vignette || 0) + "%";
  }

  function handleToSettings() {
    const stageW = stage.clientWidth;
    const stageH = stage.clientHeight;
    const widthPx = parseFloat(wmHandle.style.width) || 1;
    const heightPx = parseFloat(wmHandle.style.height) || 1;
    const leftPx = parseFloat(wmHandle.style.left) || 0;
    const topPx = parseFloat(wmHandle.style.top) || 0;

    const cx = leftPx + widthPx / 2;
    const cy = topPx + heightPx / 2;

    return {
      x: clamp((cx / stageW) * 100, 0, 100),
      y: clamp((cy / stageH) * 100, 0, 100),
      size: clamp((widthPx / stageW) * 100, 2, 100),
      opacity: parseFloat(opacityRange.value),
      vignette: parseFloat(vignetteRange.value),
    };
  }

  function clamp(v, min, max) {
    return Math.min(max, Math.max(min, v));
  }

  // ---------------------------------------------------------------
  // Saving (debounced network call)
  // ---------------------------------------------------------------

  function saveActivePhoto(s, immediate) {
    // update local cache optimistically
    settingsData.photos = settingsData.photos || {};
    settingsData.photos[activeFilename] = {
      x: s.x, y: s.y, size: s.size, opacity: s.opacity, vignette: s.vignette,
    };
    refreshBadges();

    const doSave = () => {
      fetch(`/api/settings/photo/${encodeURIComponent(activeFilename)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(s),
      }).catch(() => {});
    };

    if (immediate) {
      doSave();
    } else {
      clearTimeout(saveTimer);
      saveTimer = setTimeout(doSave, 250);
    }
  }

  // ---------------------------------------------------------------
  // Loading a photo into the preview
  // ---------------------------------------------------------------

  function loadPhoto(filename) {
    activeFilename = filename;
    activeFilenameEl.textContent = filename;
    previewPhoto.src = photoUrlBase + encodeURIComponent(filename);

    document.querySelectorAll(".thumb-item").forEach((el) => {
      el.classList.toggle("active", el.dataset.filename === filename);
    });

    const applyOnce = () => {
      const eff = getEffectiveSettings(filename);
      updateSliders(eff);
      renderHandleFromSettings(eff);
      refreshBadges();
    };

    if (previewPhoto.complete) {
      applyOnce();
    } else {
      previewPhoto.onload = applyOnce;
    }
  }

  // ---------------------------------------------------------------
  // Thumbnail click
  // ---------------------------------------------------------------

  document.querySelectorAll(".thumb-item").forEach((el) => {
    el.addEventListener("click", () => loadPhoto(el.dataset.filename));
  });

  // ---------------------------------------------------------------
  // Drag to move
  // ---------------------------------------------------------------

  let dragging = false;
  let dragStartX = 0, dragStartY = 0;
  let handleStartLeft = 0, handleStartTop = 0;

  function pointerPos(e) {
    if (e.touches && e.touches.length) {
      return { x: e.touches[0].clientX, y: e.touches[0].clientY };
    }
    return { x: e.clientX, y: e.clientY };
  }

  function startDrag(e) {
    if (e.target === resizeHandle) return;
    dragging = true;
    wmHandle.classList.add("dragging");
    const p = pointerPos(e);
    dragStartX = p.x;
    dragStartY = p.y;
    handleStartLeft = parseFloat(wmHandle.style.left) || 0;
    handleStartTop = parseFloat(wmHandle.style.top) || 0;
    e.preventDefault();
  }

  function onDrag(e) {
    if (!dragging) return;
    const p = pointerPos(e);
    const dx = p.x - dragStartX;
    const dy = p.y - dragStartY;
    wmHandle.style.left = handleStartLeft + dx + "px";
    wmHandle.style.top = handleStartTop + dy + "px";
    e.preventDefault();
  }

  function endDrag() {
    if (!dragging) return;
    dragging = false;
    wmHandle.classList.remove("dragging");
    const s = handleToSettings();
    updateSliders(s);
    saveActivePhoto(s, true);
  }

  wmHandle.addEventListener("mousedown", startDrag);
  wmHandle.addEventListener("touchstart", startDrag, { passive: false });
  window.addEventListener("mousemove", onDrag);
  window.addEventListener("touchmove", onDrag, { passive: false });
  window.addEventListener("mouseup", endDrag);
  window.addEventListener("touchend", endDrag);

  // ---------------------------------------------------------------
  // Resize handle
  // ---------------------------------------------------------------

  let resizing = false;
  let resizeStartX = 0;
  let resizeStartWidth = 0, resizeStartHeight = 0;
  let resizeStartLeft = 0, resizeStartTop = 0;

  function startResize(e) {
    resizing = true;
    const p = pointerPos(e);
    resizeStartX = p.x;
    resizeStartWidth = parseFloat(wmHandle.style.width) || 1;
    resizeStartHeight = parseFloat(wmHandle.style.height) || 1;
    resizeStartLeft = parseFloat(wmHandle.style.left) || 0;
    resizeStartTop = parseFloat(wmHandle.style.top) || 0;
    e.stopPropagation();
    e.preventDefault();
  }

  function onResize(e) {
    if (!resizing) return;
    const p = pointerPos(e);
    const dx = p.x - resizeStartX;
    const newWidth = Math.max(10, resizeStartWidth + dx);
    const newHeight = newWidth * wmNaturalRatio;

    // keep center fixed while resizing
    const cx = resizeStartLeft + resizeStartWidth / 2;
    const cy = resizeStartTop + resizeStartHeight / 2;
    wmHandle.style.width = newWidth + "px";
    wmHandle.style.height = newHeight + "px";
    wmHandle.style.left = cx - newWidth / 2 + "px";
    wmHandle.style.top = cy - newHeight / 2 + "px";
    e.preventDefault();
  }

  function endResize() {
    if (!resizing) return;
    resizing = false;
    const s = handleToSettings();
    updateSliders(s);
    saveActivePhoto(s, true);
  }

  resizeHandle.addEventListener("mousedown", startResize);
  resizeHandle.addEventListener("touchstart", startResize, { passive: false });
  window.addEventListener("mousemove", onResize);
  window.addEventListener("touchmove", onResize, { passive: false });
  window.addEventListener("mouseup", endResize);
  window.addEventListener("touchend", endResize);

  // ---------------------------------------------------------------
  // Sliders
  // ---------------------------------------------------------------

  function sliderSettings() {
    return {
      size: parseFloat(sizeRange.value),
      x: parseFloat(xRange.value),
      y: parseFloat(yRange.value),
      opacity: parseFloat(opacityRange.value),
      vignette: parseFloat(vignetteRange.value),
    };
  }

  [sizeRange, xRange, yRange, opacityRange, vignetteRange].forEach((el) => {
    el.addEventListener("input", () => {
      const s = sliderSettings();
      sizeVal.textContent = Math.round(s.size) + "%";
      xVal.textContent = Math.round(s.x) + "%";
      yVal.textContent = Math.round(s.y) + "%";
      opacityVal.textContent = Math.round(s.opacity) + "%";
      vignetteVal.textContent = Math.round(s.vignette) + "%";
      renderHandleFromSettings(s);
      saveActivePhoto(s, false);
    });
    el.addEventListener("change", () => {
      const s = sliderSettings();
      saveActivePhoto(s, true);
    });
  });

  // ---------------------------------------------------------------
  // Apply to all / Reset
  // ---------------------------------------------------------------

  applyAllBtn.addEventListener("click", () => {
    const s = handleToSettings();
    applyAllBtn.disabled = true;
    fetch("/api/settings/global", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.assign({}, s, { apply_to_all: true })),
    })
      .then((r) => r.json())
      .then((data) => {
        settingsData = data.settings;
        refreshBadges();
      })
      .finally(() => {
        applyAllBtn.disabled = false;
      });
  });

  resetPhotoBtn.addEventListener("click", () => {
    fetch(`/api/settings/photo/${encodeURIComponent(activeFilename)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reset: true }),
    })
      .then((r) => r.json())
      .then(() => {
        if (settingsData.photos) delete settingsData.photos[activeFilename];
        const eff = getEffectiveSettings(activeFilename);
        updateSliders(eff);
        renderHandleFromSettings(eff);
        refreshBadges();
      });
  });

  // ---------------------------------------------------------------
  // Export
  // ---------------------------------------------------------------

  exportForm.addEventListener("submit", () => {
    exportBtn.disabled = true;
    exportBtn.textContent = "Preparing export...";
    setTimeout(() => {
      exportBtn.disabled = false;
      exportBtn.textContent = "Export all as ZIP";
    }, 4000);
  });

  // ---------------------------------------------------------------
  // Init
  // ---------------------------------------------------------------

  function init() {
    const onWmReady = () => {
      wmNaturalRatio = wmImage.naturalHeight / wmImage.naturalWidth || 1;
      loadPhoto(activeFilename);
    };
    if (wmImage.complete && wmImage.naturalWidth) {
      onWmReady();
    } else {
      wmImage.onload = onWmReady;
    }
    window.addEventListener("resize", () => {
      const eff = getEffectiveSettings(activeFilename);
      renderHandleFromSettings(eff);
    });
  }

  init();
})();
