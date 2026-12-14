const { invoke } = window.__TAURI__.core;
const { listen } = window.__TAURI__.event;

let currentConfig = null;
let capturingTarget = null;
let pendingSoloMod = null;

function setStatus(text, kind = "") {
  const el = document.getElementById("save-status");
  el.textContent = text;
  el.className = "status-msg" + (kind ? ` ${kind}` : "");
}

function mapToLines(obj) {
  return Object.entries(obj || {})
    .map(([k, v]) => `${k} = ${v}`)
    .join("\n");
}

function linesToMap(raw) {
  const out = {};
  for (const line of (raw || "").split(/\r?\n/)) {
    const idx = line.indexOf("=");
    if (idx <= 0) continue;
    const k = line.slice(0, idx).trim();
    const v = line.slice(idx + 1).trim();
    if (k) out[k] = v;
  }
  return out;
}

// Navigation tabs
document.querySelectorAll(".nav-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    const tab = btn.dataset.tab;
    document.querySelectorAll(".nav-btn").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`tab-${tab}`).classList.add("active");
    if (tab === "models") refreshModels();
    if (tab === "history") refreshHistory();
  });
});

// Interactive hotkey recorder
function modTokenFromEvent(ev) {
  const byCode = {
    AltLeft: "lalt",
    AltRight: "ralt",
    ControlLeft: "lctrl",
    ControlRight: "rctrl",
    ShiftLeft: "lshift",
    ShiftRight: "rshift",
    MetaLeft: "lwin",
    MetaRight: "rwin",
  };
  if (ev.code && byCode[ev.code]) return byCode[ev.code];
  const byKey = { Alt: "alt", Control: "ctrl", Shift: "shift", Meta: "win", OS: "win" };
  return byKey[ev.key] || "";
}

function bindHotkeyButton(btnEl) {
  btnEl.addEventListener("click", () => {
    if (capturingTarget === btnEl) {
      capturingTarget = null;
      pendingSoloMod = null;
      btnEl.classList.remove("recording");
      btnEl.textContent = btnEl.dataset.prevText || "";
      return;
    }
    capturingTarget = btnEl;
    pendingSoloMod = null;
    btnEl.dataset.prevText = btnEl.textContent;
    btnEl.classList.add("recording");
    btnEl.textContent = "Нажмите клавишу…";
  });
}

window.addEventListener(
  "keydown",
  async (ev) => {
    if (!capturingTarget) return;
    ev.preventDefault();
    ev.stopPropagation();

    const modKeys = new Set(["Control", "Shift", "Alt", "Meta", "OS"]);
    if (modKeys.has(ev.key)) {
      const modCount =
        Number(ev.ctrlKey) + Number(ev.shiftKey) + Number(ev.altKey) + Number(ev.metaKey);
      const token = modTokenFromEvent(ev);
      if (modCount === 1 && token && (pendingSoloMod === null || pendingSoloMod.code === ev.code)) {
        pendingSoloMod = { code: ev.code, token };
        capturingTarget.textContent = `${token}… (отпустите для 1 клавиши)`;
      } else {
        pendingSoloMod = null;
        const held = [];
        if (ev.ctrlKey) held.push("ctrl");
        if (ev.shiftKey) held.push("shift");
        if (ev.altKey) held.push("alt");
        if (ev.metaKey) held.push("win");
        capturingTarget.textContent = held.length ? `${held.join("+")}+…` : "Нажмите клавишу…";
      }
      return;
    }

    pendingSoloMod = null;

    if (ev.key === "Escape" && !ev.ctrlKey && !ev.shiftKey && !ev.altKey && !ev.metaKey) {
      capturingTarget.classList.remove("recording");
      capturingTarget.textContent = capturingTarget.dataset.prevText || "";
      capturingTarget = null;
      return;
    }

    const keyToken =
      ev.code === "CapsLock" || ev.key === "CapsLock"
        ? "caps"
        : ev.code && ev.code.startsWith("Key")
        ? ev.code.slice(3).toLowerCase()
        : ev.code && ev.code.startsWith("Digit")
        ? ev.code.slice(5)
        : ev.key;

    const target = capturingTarget;
    capturingTarget = null;
    try {
      const combo = await invoke("format_hotkey", {
        ctrl: ev.ctrlKey,
        shift: ev.shiftKey,
        alt: ev.altKey,
        meta: ev.metaKey,
        key: keyToken,
      });
      target.textContent = combo;
      if (target.id === "hotkey-main") {
        currentConfig.hotkey = combo;
      } else if (target.id === "hotkey-paste-last") {
        currentConfig.paste_last_hotkey = combo;
      }
      setStatus("Сочетание записано (нажмите «Сохранить настройки»)", "ok");
    } catch (err) {
      target.textContent = target.dataset.prevText || "";
      setStatus(String(err), "err");
    } finally {
      target.classList.remove("recording");
    }
  },
  true
);

window.addEventListener(
  "keyup",
  async (ev) => {
    if (!capturingTarget || !pendingSoloMod) return;
    if (ev.code !== pendingSoloMod.code) return;
    ev.preventDefault();
    ev.stopPropagation();

    const token = pendingSoloMod.token;
    pendingSoloMod = null;
    const target = capturingTarget;
    capturingTarget = null;

    try {
      const combo = await invoke("format_hotkey", {
        ctrl: false,
        shift: false,
        alt: false,
        meta: false,
        key: token,
      });
      target.textContent = combo;
      if (target.id === "hotkey-main") {
        currentConfig.hotkey = combo;
      } else if (target.id === "hotkey-paste-last") {
        currentConfig.paste_last_hotkey = combo;
      }
      setStatus("Сочетание записано (нажмите «Сохранить настройки»)", "ok");
    } catch (err) {
      target.textContent = target.dataset.prevText || "";
      setStatus(String(err), "err");
    } finally {
      target.classList.remove("recording");
    }
  },
  true
);

bindHotkeyButton(document.getElementById("hotkey-main"));
bindHotkeyButton(document.getElementById("hotkey-paste-last"));

// Segmented groups
document.querySelectorAll("#shortcut-mode-group .seg-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("#shortcut-mode-group .seg-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    currentConfig.shortcut_mode = btn.dataset.mode;
  });
});

document.querySelectorAll("#processing-mode-group .seg-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("#processing-mode-group .seg-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    currentConfig.processing_mode = btn.dataset.proc;
    document.getElementById("server-fields").classList.toggle("hidden", currentConfig.processing_mode !== "server");
  });
});

// Sound volume slider + preset preview
const volSlider = document.getElementById("sound-volume");
const volLabel = document.getElementById("sound-volume-label");
const soundPresetSelect = document.getElementById("sound-preset");
const overlayPositionSelect = document.getElementById("overlay-position");
const sensSlider = document.getElementById("overlay-sensitivity");
const sensLabel = document.getElementById("overlay-sensitivity-label");

sensSlider.addEventListener("input", () => {
  sensLabel.textContent = `${sensSlider.value}%`;
});

volSlider.addEventListener("input", () => {
  volLabel.textContent = `${volSlider.value}%`;
});
volSlider.addEventListener("change", () => {
  const vol = Number(volSlider.value);
  if (document.getElementById("sounds-enabled").checked && vol > 0) {
    invoke("preview_sound", { volume: vol, preset: soundPresetSelect.value });
  }
});
soundPresetSelect.addEventListener("change", () => {
  const vol = Number(volSlider.value) || 50;
  invoke("preview_sound", { volume: vol, preset: soundPresetSelect.value });
});

// Server check
document.getElementById("btn-check-server").addEventListener("click", async () => {
  const url = document.getElementById("server-url").value.trim();
  const token = document.getElementById("api-token").value.trim();
  const lbl = document.getElementById("server-health-label");
  lbl.textContent = "Проверяю…";
  try {
    const info = await invoke("check_remote_server", { url, token });
    lbl.textContent = `OK · gigaam=${Boolean(info.gigaam_configured)} · tinyasr=${Boolean(info.tinyasr_configured)}`;
  } catch (err) {
    lbl.textContent = `Ошибка: ${err}`;
  }
});

// Models
function providerForModelId(id) {
  if (id === "gigaam-dev") return "gigaam";
  if (id === "gigaam-dev-10k") return "gigaam-10k";
  if (id === "custom-gguf") return "custom";
  return "tinyasr";
}

function isModelSelected(id) {
  return providerForModelId(id) === (currentConfig?.provider || "tinyasr");
}

async function refreshModels() {
  const models = await invoke("list_available_models");
  const container = document.getElementById("models-list");
  container.innerHTML = "";

  for (const m of models) {
    const selected = isModelSelected(m.id);
    const card = document.createElement("div");
    card.className = "model-card" + (selected ? " selected" : "");
    card.innerHTML = `
      <div class="model-head">
        <div class="row-col">
          <span class="label">${m.name}</span>
          <span class="hint">${m.description} · ~${m.size_mb} МБ</span>
        </div>
        <div class="model-actions">
          <span class="badge ${m.installed ? "ok" : ""}">${m.installed ? "Скачана" : "Не скачана"}</span>
          ${!m.installed && m.id !== "custom-gguf" ? `<button class="btn" data-dl="${m.id}">Скачать</button>` : ""}
          <button class="btn ${selected ? "btn-primary" : ""}" data-select="${m.id}">${selected ? "Активна" : "Выбрать"}</button>
        </div>
      </div>
      <div class="progress-bar" id="prog-${m.id}"><div class="progress-fill" id="fill-${m.id}"></div></div>
    `;
    container.appendChild(card);
  }

  container.querySelectorAll("[data-select]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      currentConfig.provider = providerForModelId(btn.dataset.select);
      await saveCurrentConfig();
      refreshModels();
    });
  });

  container.querySelectorAll("[data-dl]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.dataset.dl;
      btn.disabled = true;
      btn.textContent = "Загрузка…";
      document.getElementById(`prog-${id}`)?.classList.add("visible");
      try {
        await invoke("download_model", { modelId: id });
      } catch (err) {
        setStatus(String(err), "err");
        refreshModels();
      }
    });
  });
}

document.getElementById("btn-use-custom").addEventListener("click", async () => {
  const p = document.getElementById("custom-model-path").value.trim();
  if (!p) {
    setStatus("Укажите путь к .gguf файлу", "err");
    return;
  }
  currentConfig.local_model_path = p;
  currentConfig.provider = "custom";
  await saveCurrentConfig();
  refreshModels();
});

listen("model:progress", (ev) => {
  const { id, downloaded, total } = ev.payload;
  const bar = document.getElementById(`prog-${id}`);
  const fill = document.getElementById(`fill-${id}`);
  if (bar && fill && total > 0) {
    bar.classList.add("visible");
    fill.style.width = `${Math.min(100, Math.round((downloaded / total) * 100))}%`;
  }
});

listen("model:done", () => {
  setStatus("Модель скачана и готова к работе", "ok");
  refreshModels();
});

listen("model:error", (ev) => {
  setStatus(`Ошибка загрузки модели: ${ev.payload}`, "err");
  refreshModels();
});

// History
async function refreshHistory() {
  const query = document.getElementById("history-search").value || "";
  const items = await invoke("list_history", { query, limit: 100 });
  const list = document.getElementById("history-list");
  list.innerHTML = "";
  if (items.length === 0) {
    list.innerHTML = `<span class="hint">Записей пока нет.</span>`;
    return;
  }
  for (const item of items) {
    const card = document.createElement("div");
    card.className = "history-item";
    card.innerHTML = `
      <div class="history-meta">
        <span>${item.provider} · ${item.created_at.replace("T", " ").slice(0, 19)}</span>
        <div style="display:flex;gap:6px;">
          <button class="btn" data-copy="${item.id}">Копировать</button>
          <button class="btn btn-danger" data-del="${item.id}">Удалить</button>
        </div>
      </div>
      <div class="history-text"></div>
    `;
    card.querySelector(".history-text").textContent = item.text;
    card.querySelector("[data-copy]").addEventListener("click", async () => {
      await invoke("copy_text", { text: item.text });
      setStatus("Скопировано в буфер", "ok");
    });
    card.querySelector("[data-del]").addEventListener("click", async () => {
      await invoke("delete_history_item", { id: item.id });
      refreshHistory();
    });
    list.appendChild(card);
  }
}

document.getElementById("history-search").addEventListener("input", () => refreshHistory());
document.getElementById("btn-clear-history").addEventListener("click", async () => {
  await invoke("clear_history");
  refreshHistory();
});
listen("history:updated", () => refreshHistory());

// Save / Load
async function loadAll() {
  const [cfg, mics] = await Promise.all([
    invoke("get_config"),
    invoke("list_microphones").catch(() => []),
  ]);
  currentConfig = cfg;

  const micSelect = document.getElementById("mic-select");
  micSelect.innerHTML = `<option value="">По умолчанию</option>`;
  for (const m of mics) {
    const opt = document.createElement("option");
    opt.value = String(m.index);
    opt.textContent = m.is_default ? `${m.name} (по умолчанию)` : m.name;
    micSelect.appendChild(opt);
  }
  micSelect.value = cfg.microphone_index === null || cfg.microphone_index === undefined ? "" : String(cfg.microphone_index);

  document.getElementById("hotkey-main").textContent = cfg.hotkey;
  document.getElementById("hotkey-paste-last").textContent = cfg.paste_last_hotkey || "ctrl+alt+v";

  document.querySelectorAll("#shortcut-mode-group .seg-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.mode === (cfg.shortcut_mode || "toggle"));
  });
  document.querySelectorAll("#processing-mode-group .seg-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.proc === (cfg.processing_mode || "local"));
  });
  document.getElementById("server-fields").classList.toggle("hidden", cfg.processing_mode !== "server");

  document.getElementById("sounds-enabled").checked = Boolean(cfg.sounds_enabled);
  volSlider.value = String(cfg.sound_volume ?? 50);
  volLabel.textContent = `${volSlider.value}%`;
  soundPresetSelect.value = cfg.sound_preset || "soft";
  overlayPositionSelect.value = cfg.overlay_position || "bottom_center";
  sensSlider.value = String(cfg.overlay_sensitivity ?? 200);
  sensLabel.textContent = `${sensSlider.value}%`;
  document.getElementById("launch-at-login").checked = Boolean(cfg.launch_at_login);

  document.getElementById("server-url").value = cfg.server_url || "";
  document.getElementById("api-token").value = cfg.api_token || "";
  document.getElementById("custom-model-path").value = cfg.local_model_path || "";

  document.getElementById("language-input").value = cfg.language || "ru";
  document.getElementById("prompt-input").value = cfg.prompt || "";
  document.getElementById("dict-input").value = mapToLines(cfg.dictionary);
  document.getElementById("snippets-input").value = mapToLines(cfg.snippets);

  refreshModels();
  refreshHistory();
}

async function saveCurrentConfig() {
  const micVal = document.getElementById("mic-select").value;
  const payload = {
    ...currentConfig,
    microphone_index: micVal === "" ? null : Number(micVal),
    sounds_enabled: document.getElementById("sounds-enabled").checked,
    sound_volume: Number(volSlider.value),
    sound_preset: soundPresetSelect.value || "soft",
    overlay_position: overlayPositionSelect.value || "bottom_center",
    overlay_sensitivity: Number(sensSlider.value),
    launch_at_login: document.getElementById("launch-at-login").checked,
    server_url: document.getElementById("server-url").value.trim(),
    api_token: document.getElementById("api-token").value.trim(),
    local_model_path: document.getElementById("custom-model-path").value.trim(),
    language: document.getElementById("language-input").value.trim() || "ru",
    prompt: document.getElementById("prompt-input").value.trim(),
    dictionary: linesToMap(document.getElementById("dict-input").value),
    snippets: linesToMap(document.getElementById("snippets-input").value),
  };

  try {
    currentConfig = await invoke("save_config", { newConfig: payload });
    setStatus("Настройки сохранены", "ok");
  } catch (err) {
    setStatus(`Ошибка сохранения: ${err}`, "err");
  }
}

document.getElementById("btn-save").addEventListener("click", saveCurrentConfig);
document.getElementById("btn-test-dictate").addEventListener("click", () => invoke("trigger_toggle"));

loadAll();
