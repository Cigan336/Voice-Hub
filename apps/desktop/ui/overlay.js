const { invoke } = window.__TAURI__.core;
const { listen } = window.__TAURI__.event;

const pill = document.getElementById("pill");
const label = document.getElementById("label");
const canvas = document.getElementById("wave");
const ctx = canvas.getContext("2d");

const bars = new Array(13).fill(0.14);
let targetLevel = 0.0;
let mode = "recording";
let phase = 0.0;
let fallbackText = "";

function drawWave() {
  phase += 0.22;
  const mid = (bars.length - 1) / 2.0;

  for (let i = 0; i < bars.length; i++) {
    const dist = Math.abs(i - mid) / mid;
    const wave = 0.5 + 0.5 * Math.abs(((i * 0.7 + phase) % 2.0) - 1.0);
    let goal = 0.14;
    if (mode === "finalizing") {
      goal = 0.22 + 0.45 * ((i + Math.floor(phase * 3)) % 3 === 0 ? 1 : 0.2);
    } else if (mode === "fallback") {
      goal = 0.15;
    } else {
      goal = 0.14 + targetLevel * (1.0 - 0.45 * dist) * (0.55 + 0.45 * wave);
    }
    bars[i] = bars[i] * 0.68 + goal * 0.32;
  }

  ctx.clearRect(0, 0, canvas.width, canvas.height);
  const grad = ctx.createLinearGradient(0, 0, canvas.width, 0);
  if (mode === "finalizing") {
    grad.addColorStop(0, "#f59e0b");
    grad.addColorStop(1, "#fbbf24");
  } else if (mode === "fallback") {
    grad.addColorStop(0, "#f43f5e");
    grad.addColorStop(1, "#fb7185");
  } else {
    grad.addColorStop(0, "#38bdf8");
    grad.addColorStop(1, "#34d399");
  }
  ctx.fillStyle = grad;

  const barW = 3.2;
  const gap = 2.8;
  const totalW = bars.length * barW + (bars.length - 1) * gap;
  const startX = (canvas.width - totalW) / 2.0;
  const cy = canvas.height / 2.0;

  for (let i = 0; i < bars.length; i++) {
    const h = Math.max(4, Math.min(canvas.height - 4, bars[i] * (canvas.height - 4)));
    const x = startX + i * (barW + gap);
    const y = cy - h / 2.0;
    ctx.beginPath();
    ctx.roundRect(x, y, barW, h, 1.6);
    ctx.fill();
  }

  requestAnimationFrame(drawWave);
}

requestAnimationFrame(drawWave);

listen("overlay:level", (ev) => {
  targetLevel = Math.max(0, Math.min(1, Number(ev.payload || 0)));
});

listen("overlay:state", (ev) => {
  const payload = ev.payload || {};
  mode = payload.mode || "recording";
  pill.className = "pill" + (mode !== "recording" ? ` ${mode}` : "");

  if (mode === "fallback") {
    fallbackText = payload.text || "";
    label.textContent = fallbackText
      ? payload.reason || "Нажмите «Копировать»"
      : payload.reason || "Ошибка распознавания";
  } else {
    fallbackText = "";
    const txt = payload.text || "Слушаю…";
    label.textContent = txt.length > 52 ? "…" + txt.slice(-51) : txt;
  }
});

document.getElementById("btn-copy").addEventListener("click", async () => {
  if (fallbackText) {
    await invoke("copy_text", { text: fallbackText });
  }
  await invoke("hide_overlay");
});

document.getElementById("btn-close").addEventListener("click", () => {
  invoke("hide_overlay");
});
