const { invoke } = window.__TAURI__.core;
const { listen } = window.__TAURI__.event;

const pill = document.getElementById("pill");
const fallbackHit = document.getElementById("fallback-hit");
const canvas = document.getElementById("wave");
const ctx = canvas.getContext("2d");

const LOGICAL_W = 104;
const LOGICAL_H = 24;
const bars = new Array(13).fill(0.14);

let targetLevel = 0.0;
let smoothLevel = 0.0;
let mode = "recording";
let phase = 0.0;
let fallbackText = "";
let copiedTimer = null;

function syncCanvasDpr() {
  const dpr = Math.min(window.devicePixelRatio || 1, 3);
  const w = Math.round(LOGICAL_W * dpr);
  const h = Math.round(LOGICAL_H * dpr);
  if (canvas.width !== w || canvas.height !== h) {
    canvas.width = w;
    canvas.height = h;
  }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
}

function drawWave() {
  syncCanvasDpr();
  phase += mode === "finalizing" ? 0.19 : 0.16;
  const levelStep = targetLevel > smoothLevel ? 0.42 : 0.16;
  smoothLevel += (targetLevel - smoothLevel) * levelStep;
  const reactive = Math.min(1.0, Math.pow(smoothLevel, 0.72) * 1.35);

  const mid = (bars.length - 1) / 2.0;

  for (let i = 0; i < bars.length; i++) {
    const dist = (i - mid) / mid;
    const gauss = Math.exp(-2.4 * dist * dist);
    const h1 = 0.5 + 0.5 * Math.sin(phase * 1.15 + i * 0.58);
    const h2 = 0.5 + 0.5 * Math.cos(phase * 1.85 - i * 0.42);
    let goal = 0.14;

    if (mode === "finalizing") {
      const scan = 0.5 + 0.5 * Math.sin(phase * 2.2 - i * 0.65);
      goal = 0.18 + 0.58 * scan * (0.55 + 0.45 * gauss);
    } else if (mode === "fallback") {
      goal = 0.14;
    } else {
      const idleBreath = 0.13 + 0.04 * Math.sin(phase * 0.55 + i * 0.35);
      goal = idleBreath + reactive * gauss * (0.35 + 0.65 * (0.6 * h1 + 0.4 * h2));
    }
    const barStep = goal > bars[i] ? 0.42 : 0.16;
    bars[i] += (goal - bars[i]) * barStep;
  }

  ctx.clearRect(0, 0, LOGICAL_W, LOGICAL_H);
  const grad = ctx.createLinearGradient(0, 0, LOGICAL_W, 0);
  if (mode === "finalizing") {
    grad.addColorStop(0, "#f59e0b");
    grad.addColorStop(0.5, "#fbbf24");
    grad.addColorStop(1, "#fde047");
    ctx.shadowColor = "rgba(245, 158, 11, 0.6)";
    ctx.shadowBlur = 10;
  } else if (mode === "fallback") {
    grad.addColorStop(0, "#f43f5e");
    grad.addColorStop(1, "#fb7185");
    ctx.shadowColor = "rgba(244, 63, 94, 0.5)";
    ctx.shadowBlur = 8;
  } else {
    grad.addColorStop(0, "#38bdf8");
    grad.addColorStop(0.5, "#22d3ee");
    grad.addColorStop(1, "#34d399");
    ctx.shadowColor = "rgba(56, 189, 248, 0.55)";
    ctx.shadowBlur = 9;
  }
  ctx.fillStyle = grad;

  const barW = 3.2;
  const gap = 4.2;
  const totalW = bars.length * barW + (bars.length - 1) * gap;
  const startX = (LOGICAL_W - totalW) / 2.0;
  const cy = LOGICAL_H / 2.0;

  for (let i = 0; i < bars.length; i++) {
    const h = Math.max(3.4, Math.min(LOGICAL_H - 4, bars[i] * (LOGICAL_H - 4)));
    const x = startX + i * (barW + gap);
    const y = cy - h / 2.0;
    ctx.beginPath();
    ctx.roundRect(x, y, barW, h, 1.6);
    ctx.fill();
  }
  ctx.shadowBlur = 0;

  requestAnimationFrame(drawWave);
}

requestAnimationFrame(drawWave);

listen("overlay:level", (ev) => {
  targetLevel = Math.max(0, Math.min(1, Number(ev.payload || 0)));
});

listen("overlay:state", (ev) => {
  const payload = ev.payload || {};
  if (copiedTimer) {
    clearTimeout(copiedTimer);
    copiedTimer = null;
  }
  mode = payload.mode || "recording";
  pill.className = "pill" + (mode !== "recording" && mode !== "idle" ? ` ${mode}` : "");

  if (mode === "fallback") {
    fallbackText = payload.text || "";
    fallbackHit.textContent = fallbackText
      ? "Не вставилось — нажмите, чтобы скопировать"
      : payload.reason || "Ошибка распознавания";
    pill.title = payload.reason || "";
  } else {
    fallbackText = "";
    pill.title = "";
    if (mode === "idle") {
      targetLevel = 0;
      smoothLevel = 0;
    }
  }
});

pill.addEventListener("click", async () => {
  if (mode !== "fallback" || !fallbackText) return;
  if (copiedTimer) return;
  await invoke("copy_text", { text: fallbackText });
  pill.classList.add("copied");
  fallbackHit.textContent = "Скопировано!";
  copiedTimer = setTimeout(() => {
    copiedTimer = null;
    pill.classList.remove("copied");
    invoke("hide_overlay");
  }, 550);
});

document.getElementById("btn-close").addEventListener("click", (ev) => {
  ev.stopPropagation();
  if (copiedTimer) {
    clearTimeout(copiedTimer);
    copiedTimer = null;
  }
  pill.classList.remove("copied");
  invoke("hide_overlay");
});
