const tabButtons = document.querySelectorAll("[data-tab-target]");
const tabPanels = document.querySelectorAll(".tab-panel");

const trimmerState = {
  durationSeconds: 0,
  start: 0,
  end: 0,
  enabledUnits: { hours: false, minutes: false, seconds: false },
  repeatTimeout: null,
  repeatInterval: null,
  repeatListenersBound: false,
};

const TIME_UNITS = [
  { key: "hours", label: "HH", seconds: 3600 },
  { key: "minutes", label: "MM", seconds: 60 },
  { key: "seconds", label: "SS", seconds: 1 },
];

const pixelState = {
  analysisId: null,
  selectedFrame: "start",
  frames: [],
  region: null,
  drag: null,
};

tabButtons.forEach((button) => {
  button.addEventListener("click", () => {
    const targetId = button.dataset.tabTarget;
    tabButtons.forEach((item) => item.classList.remove("active"));
    tabPanels.forEach((panel) => panel.classList.remove("active"));
    button.classList.add("active");
    document.getElementById(targetId)?.classList.add("active");
  });
});

setupTrimmerDurationProbe();
setupPixelRoiEditor();
setupSearchPercentControl();

setupMultipartJob({
  formId: "converter-form",
  key: "convertidor",
  apiBase: "/api/converter",
  busyText: "Procesando...",
  doneText: "Conversión completada",
  retryText: "Reintentar conversión",
  beforeSend(form, formData) {
    formData.set("convert_to_avi", form.querySelector("[name='convert_to_avi']").checked ? "true" : "false");
    formData.set("extract_audio", form.querySelector("[name='extract_audio']").checked ? "true" : "false");
  },
});

setupMultipartJob({
  formId: "trimmer-form",
  key: "recorte",
  apiBase: "/api/trimmer",
  busyText: "Recortando...",
  doneText: "Recorte completado",
  retryText: "Reintentar recorte",
  validate() {
    return validateTrimmerTimes();
  },
});

setupMultipartJob({
  formId: "transcription-form",
  key: "audio",
  apiBase: "/api/transcription",
  busyText: "Transcribiendo...",
  doneText: "Transcripción completada",
  retryText: "Reintentar transcripción",
});

function setupMultipartJob(config) {
  const form = document.getElementById(config.formId);
  if (!form) return;

  form.addEventListener("submit", async (event) => {
    event.preventDefault();

    const submitButton = form.querySelector("button[type='submit']");
    const formData = new FormData(form);
    if (config.beforeSend) config.beforeSend(form, formData);
    if (config.validate && !config.validate(form)) return;

    clearOutputs(config.key);
    setProgress(config.key, 0, "Enviando archivo...");
    setButtonState(submitButton, true, config.busyText);
    showWaitModal("Unidad de Análisis de Video", "Enviando archivo al servidor...");

    try {
      const response = await fetch(`${config.apiBase}/jobs`, {
        method: "POST",
        body: formData,
      });
      const payload = await readJsonResponse(response, "No se pudo iniciar el proceso.");
      if (!response.ok) {
        console.error("Backend job error", payload);
        throw new Error(friendlyErrorMessage(payload.detail, config.key));
      }

      pollJob({
        key: config.key,
        apiBase: config.apiBase,
        jobId: payload.job_id,
        submitButton,
        doneText: config.doneText,
        retryText: config.retryText,
      });
    } catch (error) {
      console.error(error);
      setProgress(config.key, 0, friendlyErrorMessage(error.message, config.key));
      setButtonState(submitButton, false, config.retryText);
      hideWaitModal();
    }
  });
}

async function readJsonResponse(response, fallbackMessage) {
  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    return response.json();
  }

  const text = await response.text();
  console.error("Non JSON backend response", {
    status: response.status,
    statusText: response.statusText,
    body: text,
  });

  const cleanText = String(text || "").trim();
  const rawServerError = cleanText.toLowerCase().includes("internal server error");
  return {
    detail: !rawServerError && cleanText ? cleanText : fallbackMessage,
  };
}

async function pollJob({ key, apiBase, jobId, submitButton, doneText, retryText }) {
  const timer = window.setInterval(async () => {
    try {
      const response = await fetch(`${apiBase}/jobs/${jobId}`);
      const job = await readJsonResponse(response, "No se pudo consultar el estado del proceso.");

      if (!response.ok) {
        console.error("Backend polling error", job);
        throw new Error(friendlyErrorMessage(job.detail, key));
      }

      const message = job.status === "failed" ? friendlyErrorMessage(job.message, key) : job.message;
      setProgress(key, job.progress, message);
      updateWaitModal(message || "Procesando información...");

      if (job.status === "completed" || job.status === "failed") {
        window.clearInterval(timer);
        hideWaitModal();
        if (job.status === "completed") {
          renderOutputs(key, apiBase, job);
          setButtonState(submitButton, false, doneText);
        } else {
          console.error("Job failed", job);
          setButtonState(submitButton, false, retryText);
        }
      }
    } catch (error) {
      console.error(error);
      window.clearInterval(timer);
      setProgress(key, 0, friendlyErrorMessage(error.message, key));
      setButtonState(submitButton, false, retryText);
      hideWaitModal();
    }
  }, 1000);
}

function setupTrimmerDurationProbe() {
  const form = document.getElementById("trimmer-form");
  if (!form) return;

  const fileInput = form.querySelector("input[name='video']");
  const readout = document.querySelector("[data-video-duration-readout='recorte']");
  buildTimeEditors();
  setTimeEditorsEnabled(false);
  if (!fileInput || !readout) return;

  fileInput.addEventListener("change", async () => {
    trimmerState.durationSeconds = 0;
    trimmerState.start = 0;
    trimmerState.end = 0;
    form.dataset.durationSeconds = "";
    buildTimeEditors();
    setTimeEditorsEnabled(false);
    readout.textContent = "Duración: leyendo video...";
    const file = fileInput.files?.[0];
    if (!file) {
      readout.textContent = "Duración: pendiente de cargar video.";
      return;
    }

    const formData = new FormData();
    formData.append("video", file);
    showWaitModal("Unidad de Análisis de Video", "Detectando duración, FPS y resolución...");

    try {
      const response = await fetch("/api/trimmer/duration", {
        method: "POST",
        body: formData,
      });
      const payload = await readJsonResponse(response, "No se pudo leer la duracion del video.");
      if (!response.ok) {
        console.error("Duration probe error", payload);
        throw new Error(payload.detail || "No se pudo leer la duración del video.");
      }
      trimmerState.durationSeconds = Math.max(0, Math.floor(Number(payload.duration_seconds) || 0));
      trimmerState.enabledUnits = getEnabledTimeUnits(trimmerState.durationSeconds);
      trimmerState.start = 0;
      trimmerState.end = Math.max(1, trimmerState.durationSeconds);
      form.dataset.durationSeconds = String(trimmerState.durationSeconds);
      buildTimeEditors();
      setTimeEditorsEnabled(true);
      readout.textContent = [
        `Duración: ${payload.duration_timecode || formatTimecode(trimmerState.durationSeconds)}`,
        `FPS: ${Number(payload.fps || 0).toFixed(3)}`,
        `Resolución: ${payload.resolution || "No disponible"}`,
      ].join(" | ");
    } catch (error) {
      console.error(error);
      readout.textContent = "Duración: no se pudo leer el video.";
      buildTimeEditors();
      setTimeEditorsEnabled(false);
    } finally {
      hideWaitModal();
    }
  });
}

function buildTimeEditors() {
  buildOneTimeEditor("start", trimmerState.start);
  buildOneTimeEditor("end", trimmerState.end);
  syncTimeHiddenFields();
}

function buildOneTimeEditor(kind, seconds) {
  const container = document.querySelector(`[data-time-segments="${kind}"]`);
  if (!container) return;

  container.classList.add("has-hours");
  const parts = secondsToParts(seconds);
  const editorEnabled = Number.isFinite(trimmerState.durationSeconds) && trimmerState.durationSeconds > 0;

  container.innerHTML = TIME_UNITS
    .map(({ key, label }) => {
      const unitEnabled = editorEnabled && isTimeUnitEnabled(key);
      return `
      <div class="time-part${unitEnabled ? "" : " is-unit-disabled"}">
        <label>${label}</label>
        <div class="time-stepper">
          <button type="button" data-time-action="increment" data-time-kind="${kind}" data-time-unit="${key}" ${unitEnabled ? "" : "disabled"}>+</button>
          <input type="text" inputmode="numeric" autocomplete="off" maxlength="2" value="${unitEnabled ? pad2(parts[key]) : "00"}" data-time-kind="${kind}" data-time-unit="${key}" ${unitEnabled ? "" : "disabled"}>
          <button type="button" data-time-action="decrement" data-time-kind="${kind}" data-time-unit="${key}" ${unitEnabled ? "" : "disabled"}>-</button>
        </div>
      </div>
    `;
    })
    .join("");

  bindTimeControlEvents(container, kind);
  updateTimeLabel(kind);
}

function bindTimeControlEvents(container, kind) {
  container.querySelectorAll("input").forEach((input) => {
    input.addEventListener("input", () => {
      input.value = input.value.replace(/\D/g, "").slice(0, 2);
      updateTimeFromInputs(kind, false);
    });
    input.addEventListener("blur", () => normalizeTimeInputs(kind));
    input.addEventListener("keydown", (event) => {
      if (event.key === "ArrowUp" || event.key === "ArrowDown") {
        event.preventDefault();
        const direction = event.key === "ArrowUp" ? 1 : -1;
        adjustTimeUnit(kind, input.dataset.timeUnit, direction, event.shiftKey ? 10 : 1);
      }
    });
    input.addEventListener("wheel", (event) => {
      if (input.disabled) return;
      event.preventDefault();
      const direction = event.deltaY < 0 ? 1 : -1;
      adjustTimeUnit(kind, input.dataset.timeUnit, direction, event.shiftKey || event.ctrlKey ? 10 : 1);
    }, { passive: false });
  });

  container.querySelectorAll("[data-time-action]").forEach((button) => {
    const run = () => {
      const direction = button.dataset.timeAction === "increment" ? 1 : -1;
      adjustTimeUnit(kind, button.dataset.timeUnit, direction, 1);
    };
    button.addEventListener("click", () => {
      if (button.dataset.skipClick === "true") {
        button.dataset.skipClick = "";
        return;
      }
      run();
    });
    button.addEventListener("pointerdown", (event) => {
      if (button.disabled) return;
      event.preventDefault();
      button.dataset.skipClick = "true";
      stopTimeRepeat();
      run();
      trimmerState.repeatTimeout = window.setTimeout(() => {
        trimmerState.repeatInterval = window.setInterval(run, 85);
      }, 320);
    });
  });

  if (!trimmerState.repeatListenersBound) {
    window.addEventListener("pointerup", stopTimeRepeat);
    window.addEventListener("pointercancel", stopTimeRepeat);
    trimmerState.repeatListenersBound = true;
  }
}

function updateTimeFromInputs(kind, normalize = true) {
  const container = document.querySelector(`[data-time-segments="${kind}"]`);
  if (!container) return;
  const values = { hours: 0, minutes: 0, seconds: 0 };
  container.querySelectorAll("input").forEach((input) => {
    const unit = input.dataset.timeUnit;
    if (!isTimeUnitEnabled(unit)) {
      values[unit] = 0;
      return;
    }
    values[unit] = clamp(Number(input.value) || 0, 0, getUnitMax(unit));
  });

  const seconds = clamp(
    (values.hours || 0) * 3600 + (values.minutes || 0) * 60 + (values.seconds || 0),
    0,
    trimmerState.durationSeconds,
  );
  trimmerState[kind] = seconds;
  if (normalize) renderTimeEditorValues(kind);
  syncTimeHiddenFields();
}

function setTimeEditorsEnabled(enabled) {
  document.querySelectorAll(".time-editor").forEach((editor) => editor.classList.toggle("is-disabled", !enabled));
  document.querySelectorAll("[data-time-segments] input").forEach((input) => {
    input.disabled = !enabled || !isTimeUnitEnabled(input.dataset.timeUnit);
  });
  document.querySelectorAll("[data-time-action]").forEach((button) => {
    button.disabled = !enabled || !isTimeUnitEnabled(button.dataset.timeUnit);
  });
}

function syncTimeHiddenFields() {
  const form = document.getElementById("trimmer-form");
  if (!form) return;
  form.querySelector("[name='start_time']").value = formatTimecode(trimmerState.start);
  form.querySelector("[name='end_time']").value = formatTimecode(trimmerState.end);
  updateTimeLabel("start");
  updateTimeLabel("end");
}

function validateTrimmerTimes() {
  if (!trimmerState.durationSeconds) {
    setProgress("recorte", 0, "Primero carga un video AVI para detectar su duración.");
    return false;
  }
  if (trimmerState.start < 0 || trimmerState.end > trimmerState.durationSeconds || trimmerState.start >= trimmerState.end) {
    setProgress("recorte", 0, "Selecciona un rango válido dentro de la duración del video.");
    return false;
  }
  syncTimeHiddenFields();
  return true;
}

function updateTimeLabel(kind) {
  const label = document.querySelector(`[data-time-label="${kind}"]`);
  if (label) label.textContent = formatTimecode(trimmerState[kind]);
}

function secondsToParts(totalSeconds) {
  const seconds = Math.max(0, Math.floor(totalSeconds || 0));
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  return { hours, minutes, seconds: seconds % 60 };
}

function formatTimecode(totalSeconds) {
  const parts = secondsToParts(totalSeconds);
  return `${pad2(parts.hours)}:${pad2(parts.minutes)}:${pad2(parts.seconds)}`;
}

function getEnabledTimeUnits(durationSeconds) {
  const seconds = Math.max(0, Math.floor(Number(durationSeconds) || 0));
  return {
    hours: seconds >= 3600,
    minutes: seconds >= 60,
    seconds: seconds > 0,
  };
}

function isTimeUnitEnabled(unit) {
  return Boolean(trimmerState.enabledUnits?.[unit]);
}

function getUnitMax(unit) {
  const duration = Math.max(0, Math.floor(trimmerState.durationSeconds || 0));
  if (unit === "hours") return Math.min(99, Math.floor(duration / 3600));
  if (unit === "minutes" && !isTimeUnitEnabled("hours")) return Math.floor(duration / 60);
  if (unit === "seconds" && !isTimeUnitEnabled("minutes")) return duration;
  return 59;
}

function adjustTimeUnit(kind, unit, direction, multiplier = 1) {
  if (!isTimeUnitEnabled(unit)) return;
  const unitInfo = TIME_UNITS.find((item) => item.key === unit);
  if (!unitInfo) return;
  const delta = unitInfo.seconds * direction * Math.max(1, Number(multiplier) || 1);
  trimmerState[kind] = clamp(trimmerState[kind] + delta, 0, trimmerState.durationSeconds);
  renderTimeEditorValues(kind);
  syncTimeHiddenFields();
}

function normalizeTimeInputs(kind) {
  updateTimeFromInputs(kind, true);
}

function renderTimeEditorValues(kind) {
  const container = document.querySelector(`[data-time-segments="${kind}"]`);
  if (!container) return;
  const parts = secondsToParts(trimmerState[kind]);
  container.querySelectorAll("input").forEach((input) => {
    const unit = input.dataset.timeUnit;
    input.value = isTimeUnitEnabled(unit) ? pad2(parts[unit]) : "00";
  });
}

function stopTimeRepeat() {
  if (trimmerState.repeatTimeout) {
    window.clearTimeout(trimmerState.repeatTimeout);
    trimmerState.repeatTimeout = null;
  }
  if (trimmerState.repeatInterval) {
    window.clearInterval(trimmerState.repeatInterval);
    trimmerState.repeatInterval = null;
  }
}

function setupPixelRoiEditor() {
  const referenceForm = document.getElementById("pixel-reference-form");
  const detectionForm = document.getElementById("pixel-detection-form");
  const stage = document.getElementById("pixel-frame-stage");
  if (!referenceForm || !detectionForm || !stage) return;

  referenceForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const submitButton = referenceForm.querySelector("button[type='submit']");
    const formData = new FormData(referenceForm);

    clearOutputs("pixeles");
    resetPixelView();
    setProgress("pixeles", 0, "Extrayendo frames visualmente distintos...");
    setButtonState(submitButton, true, "Cargando...");
    showWaitModal("Unidad de Análisis de Video", "Extrayendo frames de referencia...");

    try {
      const response = await fetch("/api/pixels/reference", {
        method: "POST",
        body: formData,
      });
      const payload = await readJsonResponse(response, "No se pudo cargar el video.");
      if (!response.ok) {
        console.error("Pixel reference error", payload);
        throw new Error(payload.detail || "No se pudo cargar el video.");
      }
      pixelState.analysisId = payload.analysis_id;
      pixelState.frames = payload.frames || [];
      pixelState.selectedFrame = pixelState.frames[0]?.key || "start";
      renderReferenceFrames(pixelState.frames);
      selectReferenceFrame(pixelState.selectedFrame);
      detectionForm.classList.remove("hidden");
      setProgress("pixeles", 0, `Duración: ${payload.duration_timecode} | Resolución: ${payload.width}x${payload.height}`);
      setButtonState(submitButton, false, "Actualizar referencias");
    } catch (error) {
      console.error(error);
      setProgress("pixeles", 0, friendlyErrorMessage(error.message, "pixeles"));
      hideWaitModal();
      setButtonState(submitButton, false, "Cargar video y referencias");
    } finally {
      hideWaitModal();
    }
  });

  detectionForm.addEventListener("submit", async (event) => {
    event.preventDefault();

    if (!pixelState.analysisId || !pixelState.region) {
      setProgress("pixeles", 0, "Selecciona una región válida sobre el frame.");
      return;
    }

    const submitButton = detectionForm.querySelector("button[type='submit']");
    const formData = new FormData(detectionForm);
    const payload = {
      analysis_id: pixelState.analysisId,
      reference_frame: pixelState.selectedFrame,
      region: pixelState.region,
      search_percent: Number(formData.get("search_percent")) || 100,
    };

    clearOutputs("pixeles");
    setProgress("pixeles", 0, "Enviando región...");
    setButtonState(submitButton, true, "Analizando...");
    showWaitModal("Unidad de Análisis de Video", "Procesando región seleccionada...");
    let keepWaitModal = false;

    try {
      const response = await fetch("/api/pixels/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const job = await readJsonResponse(response, "No se pudo iniciar el analisis.");
      if (!response.ok) {
        console.error("Pixel job error", job);
        throw new Error(job.detail || "No se pudo iniciar el análisis.");
      }
      keepWaitModal = true;
      pollJob({
        key: "pixeles",
        apiBase: "/api/pixels",
        jobId: job.job_id,
        submitButton,
        doneText: "Detección completada",
        retryText: "Reintentar detección",
      });
    } catch (error) {
      console.error(error);
      setProgress("pixeles", 0, friendlyErrorMessage(error.message, "pixeles"));
      setButtonState(submitButton, false, "Reintentar detección");
    } finally {
      if (!keepWaitModal) hideWaitModal();
    }
  });

  stage.addEventListener("pointerdown", startRoiDrag);
  stage.addEventListener("pointermove", moveRoiDrag);
  stage.addEventListener("pointerup", endRoiDrag);
  stage.addEventListener("pointercancel", endRoiDrag);
  window.addEventListener("resize", drawPixelSelectionFromRegion);
}

function setupSearchPercentControl() {
  const input = document.querySelector("[data-search-percent]");
  const label = document.querySelector("[data-search-percent-label]");
  if (!input || !label) return;
  const update = () => {
    const value = clamp(Number(input.value) || 100, 1, 100);
    input.value = String(value);
    label.textContent = `${value}%`;
  };
  input.addEventListener("input", update);
  update();
}

function renderReferenceFrames(frames) {
  const container = document.getElementById("pixel-reference-options");
  container.innerHTML = "";
  frames.forEach((frame) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "reference-frame-button";
    button.dataset.referenceFrame = frame.key;
    button.innerHTML = `
      <img src="${frame.url}?t=${Date.now()}" alt="${escapeHtml(frame.label)}">
      <span><strong>${escapeHtml(frame.label)}</strong><small>${escapeHtml(frame.time)}</small></span>
    `;
    button.addEventListener("click", () => selectReferenceFrame(frame.key));
    container.appendChild(button);
  });
  container.hidden = frames.length === 0;
}

function selectReferenceFrame(frameKey) {
  const frame = pixelState.frames.find((item) => item.key === frameKey);
  if (!frame) return;

  pixelState.selectedFrame = frameKey;
  document.querySelectorAll("[data-reference-frame]").forEach((button) => {
    button.classList.toggle("active", button.dataset.referenceFrame === frameKey);
  });

  const image = document.getElementById("pixel-reference-image");
  const empty = document.getElementById("pixel-frame-empty");
  image.onload = () => {
    image.hidden = false;
    empty.hidden = true;
    setDefaultPixelRegion();
  };
  image.src = `${frame.url}?t=${Date.now()}`;
}

function resetPixelView() {
  pixelState.analysisId = null;
  pixelState.frames = [];
  pixelState.region = null;
  document.getElementById("pixel-reference-options").hidden = true;
  document.getElementById("pixel-reference-options").innerHTML = "";
  document.getElementById("pixel-detection-form")?.classList.add("hidden");
  document.getElementById("pixel-reference-image").hidden = true;
  document.getElementById("pixel-selection").hidden = true;
  document.getElementById("pixel-frame-empty").hidden = false;
  updatePixelReadout();
}

function ensureRoiHandles() {
  const selection = document.getElementById("pixel-selection");
  if (selection.querySelector(".roi-handle")) return;
  selection.innerHTML = ["nw", "n", "ne", "e", "se", "s", "sw", "w"]
    .map((handle) => `<span class="roi-handle" data-handle="${handle}"></span>`)
    .join("");
}

function startRoiDrag(event) {
  const image = document.getElementById("pixel-reference-image");
  if (!image || image.hidden) return;
  const point = getImagePoint(event, true);
  if (!point) return;

  const handle = event.target?.dataset?.handle;
  const selection = document.getElementById("pixel-selection");
  const isSelection = event.target === selection;

  pixelState.drag = {
    mode: handle ? "resize" : isSelection ? "move" : "draw",
    handle: handle || "",
    startPoint: point,
    startRegion: pixelState.region ? { ...pixelState.region } : null,
  };
  event.currentTarget.setPointerCapture(event.pointerId);
  if (pixelState.drag.mode === "draw") {
    pixelState.region = { x: Math.round(point.x), y: Math.round(point.y), width: 1, height: 1 };
  }
}

function moveRoiDrag(event) {
  if (!pixelState.drag) return;
  const point = getImagePoint(event, true);
  if (!point) return;

  const start = pixelState.drag.startPoint;
  const startRegion = pixelState.drag.startRegion;
  if (pixelState.drag.mode === "draw") {
    pixelState.region = normalizeRegion({
      x: Math.min(start.x, point.x),
      y: Math.min(start.y, point.y),
      width: Math.abs(point.x - start.x),
      height: Math.abs(point.y - start.y),
    });
  } else if (pixelState.drag.mode === "move" && startRegion) {
    pixelState.region = normalizeRegion({
      ...startRegion,
      x: startRegion.x + (point.x - start.x),
      y: startRegion.y + (point.y - start.y),
    });
  } else if (pixelState.drag.mode === "resize" && startRegion) {
    pixelState.region = resizeRegion(startRegion, pixelState.drag.handle, point.x - start.x, point.y - start.y);
  }
  drawPixelSelectionFromRegion();
  updatePixelReadout();
}

function endRoiDrag(event) {
  if (event.currentTarget.hasPointerCapture?.(event.pointerId)) {
    event.currentTarget.releasePointerCapture(event.pointerId);
  }
  pixelState.drag = null;
}

function resizeRegion(region, handle, dx, dy) {
  const next = { ...region };
  if (handle.includes("w")) {
    next.x = region.x + dx;
    next.width = region.width - dx;
  }
  if (handle.includes("e")) {
    next.width = region.width + dx;
  }
  if (handle.includes("n")) {
    next.y = region.y + dy;
    next.height = region.height - dy;
  }
  if (handle.includes("s")) {
    next.height = region.height + dy;
  }
  return normalizeRegion(next);
}

function normalizeRegion(region) {
  const image = document.getElementById("pixel-reference-image");
  const maxWidth = image.naturalWidth || 1;
  const maxHeight = image.naturalHeight || 1;
  let x = Math.round(region.x);
  let y = Math.round(region.y);
  let width = Math.round(region.width);
  let height = Math.round(region.height);

  if (width < 1) {
    x += width;
    width = Math.abs(width) || 1;
  }
  if (height < 1) {
    y += height;
    height = Math.abs(height) || 1;
  }

  width = clamp(width, 1, maxWidth);
  height = clamp(height, 1, maxHeight);
  x = clamp(x, 0, maxWidth - width);
  y = clamp(y, 0, maxHeight - height);
  return { x, y, width, height };
}

function getImagePoint(event, allowOutside = false) {
  const image = document.getElementById("pixel-reference-image");
  if (!image || image.hidden) return null;
  const rect = image.getBoundingClientRect();
  const outside = event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom;
  if (outside && !allowOutside) return null;
  const renderedX = clamp(event.clientX - rect.left, 0, rect.width);
  const renderedY = clamp(event.clientY - rect.top, 0, rect.height);
  return {
    x: renderedX * (image.naturalWidth / rect.width),
    y: renderedY * (image.naturalHeight / rect.height),
  };
}

function drawPixelSelectionFromRegion() {
  const image = document.getElementById("pixel-reference-image");
  const selection = document.getElementById("pixel-selection");
  const stage = document.getElementById("pixel-frame-stage");
  if (!pixelState.region || !image || image.hidden || !selection || !stage) return;
  ensureRoiHandles();

  const imageRect = image.getBoundingClientRect();
  const stageRect = stage.getBoundingClientRect();
  const scaleX = imageRect.width / image.naturalWidth;
  const scaleY = imageRect.height / image.naturalHeight;
  selection.hidden = false;
  selection.style.left = `${imageRect.left - stageRect.left + pixelState.region.x * scaleX}px`;
  selection.style.top = `${imageRect.top - stageRect.top + pixelState.region.y * scaleY}px`;
  selection.style.width = `${pixelState.region.width * scaleX}px`;
  selection.style.height = `${pixelState.region.height * scaleY}px`;
}

function setDefaultPixelRegion() {
  const image = document.getElementById("pixel-reference-image");
  if (!image || !image.naturalWidth || !image.naturalHeight) return;
  pixelState.region = normalizeRegion({
    x: image.naturalWidth * 0.25,
    y: image.naturalHeight * 0.25,
    width: image.naturalWidth * 0.5,
    height: image.naturalHeight * 0.5,
  });
  drawPixelSelectionFromRegion();
  updatePixelReadout();
}

function updatePixelReadout() {
  const readout = document.getElementById("pixel-region-readout");
  if (!readout) return;
  if (!pixelState.region) {
    readout.textContent = "Selecciona una región sobre el frame.";
    return;
  }
  const region = pixelState.region;
  readout.textContent = `X ${region.x} | Y ${region.y} | Width ${region.width} | Height ${region.height}`;
}

function renderOutputs(key, apiBase, job) {
  clearOutputs(key);
  openResultsModal(key, apiBase, job);
}

function clearOutputs(key) {
  const list = document.querySelector(`[data-output-list="${key}"]`);
  if (!list) return;
  list.innerHTML = "";
  list.hidden = true;
}

function openResultsModal(key, apiBase, job) {
  const modal = ensureResultsModal();
  const title = modal.querySelector("[data-results-title]");
  const body = modal.querySelector("[data-results-body]");
  title.textContent = getResultTitle(key);
  body.innerHTML = key === "pixeles" ? renderPixelResults(apiBase, job) : renderGenericResults(apiBase, job, key);
  modal.hidden = false;
}

function ensureResultsModal() {
  let modal = document.getElementById("results-modal");
  if (modal) return modal;

  modal = document.createElement("div");
  modal.id = "results-modal";
  modal.className = "results-modal";
  modal.hidden = true;
  modal.innerHTML = `
    <div class="results-dialog" role="dialog" aria-modal="true">
      <div class="results-header">
        <div>
          <p class="eyebrow">Resultados</p>
          <h3 data-results-title>Proceso completado</h3>
        </div>
        <button class="secondary-action" type="button" data-results-close>Cerrar</button>
      </div>
      <div class="results-body" data-results-body></div>
    </div>
  `;
  document.body.appendChild(modal);
  modal.querySelector("[data-results-close]").addEventListener("click", () => {
    modal.hidden = true;
  });
  modal.addEventListener("click", (event) => {
    if (event.target === modal) modal.hidden = true;
  });
  return modal;
}

function renderGenericResults(apiBase, job, key) {
  const outputs = Array.isArray(job.outputs) ? job.outputs : [];
  const rows = outputs.map((output, index) => {
    const downloadUrl = `${apiBase}/jobs/${job.job_id}/outputs/${index}/download`;
    return `
      <div class="result-file-row">
        <div>
          <strong>${escapeHtml(output.name || `Salida ${index + 1}`)}</strong>
          <small>${formatBytes(output.size || 0)} | ${escapeHtml(output.path || "")}</small>
        </div>
        <a class="primary-action" href="${downloadUrl}">Descargar</a>
      </div>
    `;
  }).join("");

  return `
    <section class="result-section">
      <h4>Resumen del proceso</h4>
      <p>${escapeHtml(job.message || "Proceso completado.")}</p>
    </section>
    <section class="result-section">
      <h4>Archivos generados</h4>
      ${rows || "<p>No se reportaron archivos de salida.</p>"}
    </section>
  `;
}

function renderPixelResults(apiBase, job) {
  const result = job.result || {};
  const summary = result.summary || {};
  const events = Array.isArray(result.events) ? result.events : [];
  const zipUrl = `${apiBase}/jobs/${job.job_id}/outputs/0/download`;
  const fullPreview = `${apiBase}/jobs/${job.job_id}/preview/full?t=${Date.now()}`;
  const roiPreview = `${apiBase}/jobs/${job.job_id}/preview/roi?t=${Date.now()}`;
  const rows = events.slice(0, 60).map((event) => `
    <tr>
      <td>${escapeHtml(event.frame)}</td>
      <td>${escapeHtml(event.tiempo)}</td>
      <td>${escapeHtml(event.prioridad)}</td>
      <td>${escapeHtml(event.porcentaje_cambiado)}%</td>
      <td>${escapeHtml(event.captura_general || "-")}</td>
      <td>${escapeHtml(event.acercamiento || "-")}</td>
    </tr>
  `).join("");

  return `
    <section class="result-section">
      <h4>Resumen del proceso</h4>
      <div class="result-summary-grid">
        <span>Frames procesados <strong>${escapeHtml(summary.frames_procesados ?? "-")}</strong></span>
        <span>Eventos <strong>${escapeHtml(summary.eventos ?? "0")}</strong></span>
        <span>Frame relevante <strong>${escapeHtml(summary.frame_relevante ?? "-")}</strong></span>
        <span>YOLO <strong>${escapeHtml(summary.yolo_local || "sin modelo local")}</strong></span>
      </div>
    </section>
    <section class="result-section">
      <h4>Vista previa de imágenes</h4>
      <div class="result-preview-grid">
        <figure>
          <img src="${fullPreview}" alt="Frame completo">
          <figcaption>Frame completo</figcaption>
        </figure>
        <figure>
          <img src="${roiPreview}" alt="ROI ampliada">
          <figcaption>ROI ampliada</figcaption>
        </figure>
      </div>
    </section>
    <section class="result-section">
      <h4>Tabla de eventos</h4>
      <div class="result-table-wrap">
        <table class="result-table">
          <thead><tr><th>Frame</th><th>Tiempo</th><th>Tipo</th><th>Diferencia</th><th>General</th><th>Acercamiento</th></tr></thead>
          <tbody>${rows || "<tr><td colspan=\"6\">No se detectaron eventos con los parametros automaticos.</td></tr>"}</tbody>
        </table>
      </div>
    </section>
    <div class="result-actions">
      <a class="primary-action" href="${zipUrl}">Descargar ZIP</a>
    </div>
  `;
}

function getResultTitle(key) {
  if (key === "pixeles") return "Variación de píxeles";
  if (key === "audio") return "Transcripción local";
  if (key === "recorte") return "Recorte de video";
  return "Conversión de video";
}

function setButtonState(button, disabled, text) {
  if (!button) return;
  button.disabled = disabled;
  button.textContent = text;
}

function setProgress(key, value, message) {
  const progress = Math.max(0, Math.min(Number(value) || 0, 100));
  const bar = document.querySelector(`[data-progress-bar="${key}"]`);
  const label = document.querySelector(`[data-progress-label="${key}"]`);
  const messageBox = document.querySelector(`[data-progress-message="${key}"]`);

  if (bar) bar.style.width = `${progress}%`;
  if (label) label.textContent = `${progress}%`;
  if (messageBox) messageBox.textContent = message || "";
}

function showWaitModal(title, message) {
  const modal = ensureWaitModal();
  modal.querySelector("[data-wait-title]").textContent = title || "Unidad de Análisis de Video";
  modal.querySelector("[data-wait-message]").textContent = message || "Procesando información...";
  modal.hidden = false;
}

function updateWaitModal(message) {
  const modal = document.getElementById("wait-modal");
  if (!modal || modal.hidden) return;
  modal.querySelector("[data-wait-message]").textContent = message || "Procesando información...";
}

function hideWaitModal() {
  const modal = document.getElementById("wait-modal");
  if (modal) modal.hidden = true;
}

function ensureWaitModal() {
  let modal = document.getElementById("wait-modal");
  if (modal) return modal;

  modal = document.createElement("div");
  modal.id = "wait-modal";
  modal.className = "wait-modal";
  modal.hidden = true;
  modal.innerHTML = `
    <div class="wait-dialog" role="alertdialog" aria-live="polite" aria-modal="true">
      <div class="wait-spinner" aria-hidden="true"></div>
      <div>
        <h3 data-wait-title>Unidad de Análisis de Video</h3>
        <p data-wait-message>Procesando información...</p>
      </div>
    </div>
  `;
  document.body.appendChild(modal);
  return modal;
}

function friendlyErrorMessage(message, key) {
  const value = String(message || "");
  const lower = value.toLowerCase();

  if (lower.includes("carpeta") || lower.includes("ruta") || lower.includes("path") || lower.includes("directory")) {
    return "Selecciona una carpeta válida para guardar el archivo.";
  }
  if (key === "recorte" && (lower.includes("rango") || lower.includes("inicio") || lower.includes("fin") || lower.includes("duración") || lower.includes("duracion"))) {
    return "Selecciona un rango válido dentro de la duración del video.";
  }
  if (lower.includes("ffmpeg") || lower.includes("ffprobe") || lower.includes("traceback") || lower.includes("codigo")) {
    return "No se pudo completar el procesamiento. Revisa el archivo de entrada e intenta nuevamente.";
  }
  return value || "No se pudo completar la operación.";
}

function formatBytes(bytes) {
  const value = Number(bytes) || 0;
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  if (value < 1024 * 1024 * 1024) return `${(value / (1024 * 1024)).toFixed(1)} MB`;
  return `${(value / (1024 * 1024 * 1024)).toFixed(1)} GB`;
}

function escapeHtml(value) {
  const element = document.createElement("div");
  element.textContent = value == null ? "" : String(value);
  return element.innerHTML;
}

function pad2(value) {
  return String(Math.max(0, Number(value) || 0)).padStart(2, "0");
}

function clamp(value, min, max) {
  return Math.max(min, Math.min(Number(value) || 0, max));
}
