"use strict";

// US Letter, inches. The PDF is rendered server-side at this exact geometry;
// this canvas mirrors the same math so the preview matches the print output.
const PAGE_W_IN = 8.5;
const PAGE_H_IN = 11.0;
const PX_PER_IN = 78;            // preview scale
const DPR = window.devicePixelRatio || 1;

// Map reportlab's built-in font names onto canvas font strings.
const FONT_MAP = {
  "Helvetica":         "normal normal {s}px Helvetica, Arial, sans-serif",
  "Helvetica-Bold":    "bold normal {s}px Helvetica, Arial, sans-serif",
  "Helvetica-Oblique": "normal italic {s}px Helvetica, Arial, sans-serif",
  "Times-Roman":       "normal normal {s}px 'Times New Roman', Times, serif",
  "Times-Bold":        "bold normal {s}px 'Times New Roman', Times, serif",
  "Times-Italic":      "normal italic {s}px 'Times New Roman', Times, serif",
  "Courier":           "normal normal {s}px 'Courier New', Courier, monospace",
  "Courier-Bold":      "bold normal {s}px 'Courier New', Courier, monospace",
};

// Numeric / boolean field ids that map straight onto the config object.
const NUM_FIELDS  = ["label_w_in", "label_h_in", "label_cols", "top_margin_in",
                     "zero_pad", "start_at", "font_size"];
const TEXT_FIELDS = ["id_prefix", "separator", "font", "text_color", "border_color"];
const BOOL_FIELDS = ["border", "crop_marks"];

const qrCache = new Map();       // data string -> HTMLImageElement
let lastDraw = null;             // { cfg, ids } of the most recent sheet
let debounceTimer = null;

const $ = (id) => document.getElementById(id);

// ---------------------------------------------------------------------------
// Boot
// ---------------------------------------------------------------------------
async function boot() {
  const res = await fetch("/api/defaults");
  const { config, fonts } = await res.json();

  const fontSel = $("font");
  fonts.forEach((f) => {
    const o = document.createElement("option");
    o.value = f; o.textContent = f;
    fontSel.appendChild(o);
  });

  // populate controls from defaults
  NUM_FIELDS.concat(TEXT_FIELDS).forEach((k) => { if (k in config) $(k).value = config[k]; });
  BOOL_FIELDS.forEach((k) => { $(k).checked = !!config[k]; });
  $("count").value = config.labels_per_page;

  // wire change events on every control
  document.querySelectorAll("#controls input, #controls select").forEach((el) => {
    const evt = (el.type === "checkbox" || el.tagName === "SELECT") ? "change" : "input";
    el.addEventListener(evt, scheduleRefresh);
  });

  $("btn-generate").addEventListener("click", onGenerate);
  $("btn-reprint").addEventListener("click", onReprint);
  $("btn-show-registry").addEventListener("click", openRegistry);
  $("btn-close-registry").addEventListener("click", () => $("registry-modal").classList.add("hidden"));

  refresh();
}

// ---------------------------------------------------------------------------
// Read controls -> config object
// ---------------------------------------------------------------------------
function readConfig() {
  const cfg = {};
  NUM_FIELDS.forEach((k) => { cfg[k] = parseFloat($(k).value); });
  TEXT_FIELDS.forEach((k) => { cfg[k] = $(k).value; });
  BOOL_FIELDS.forEach((k) => { cfg[k] = $(k).checked; });
  return cfg;
}

function scheduleRefresh() {
  clearTimeout(debounceTimer);
  debounceTimer = setTimeout(refresh, 180);
}

async function refresh() {
  const config = readConfig();
  const count = parseInt($("count").value, 10) || 1;
  let data;
  try {
    const res = await fetch("/api/preview-info", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ config, count }),
    });
    data = await res.json();
  } catch (e) {
    return; // network blip; leave current preview in place
  }

  // reflect server-clamped / derived values back into the UI
  $("next_id").textContent = data.next_id;
  const c = data.config;
  $("layout_summary").textContent =
    `${c.label_cols} cols × ${c.rows_per_page} rows = ${c.labels_per_page} labels/sheet`;
  $("count").max = c.labels_per_page;

  drawSheet(c, data.ids);
}

// ---------------------------------------------------------------------------
// Canvas preview
// ---------------------------------------------------------------------------
function drawSheet(cfg, ids) {
  lastDraw = { cfg, ids };
  const canvas = $("sheet");
  const ctx = canvas.getContext("2d");

  const wPx = PAGE_W_IN * PX_PER_IN;
  const hPx = PAGE_H_IN * PX_PER_IN;
  canvas.width = wPx * DPR;
  canvas.height = hPx * DPR;
  canvas.style.width = wPx + "px";
  canvas.style.height = hPx + "px";
  ctx.setTransform(DPR, 0, 0, DPR, 0, 0);

  ctx.clearRect(0, 0, wPx, hPx);
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, wPx, hPx);

  const S = PX_PER_IN;
  const LW = cfg.label_w_in, LH = cfg.label_h_in;
  const ox = (PAGE_W_IN - cfg.label_cols * LW) / 2;
  const qrSize = Math.min(LH * 0.70, LW * 0.45);
  const qrPadR = 0.04;

  ids.forEach((vid, idx) => {
    const col = Math.floor(idx / cfg.rows_per_page);
    const row = idx % cfg.rows_per_page;
    const left = ox + col * LW;
    const top = cfg.top_margin_in + row * LH;
    drawLabel(ctx, S, cfg, vid, left, top, LW, LH, qrSize, qrPadR);
  });
}

// Redraw the current sheet without a server round-trip (used when async QR
// images finish loading).
function redrawSheet() {
  if (lastDraw) drawSheet(lastDraw.cfg, lastDraw.ids);
}

function drawLabel(ctx, S, cfg, vid, left, top, LW, LH, qrSize, qrPadR) {
  const x = left * S, y = top * S, w = LW * S, h = LH * S;

  if (cfg.border) {
    ctx.strokeStyle = cfg.border_color;
    ctx.lineWidth = 0.6;
    ctx.strokeRect(x, y, w, h);
  }

  // QR (right, vertically centered)
  const qrX = (left + LW - qrSize - qrPadR) * S;
  const qrY = (top + (LH - qrSize) / 2) * S;
  const qrPx = qrSize * S;
  drawQr(ctx, vid, qrX, qrY, qrPx);

  // vertical rule between text and QR
  const ruleX = qrX - 0.07 * S;
  ctx.strokeStyle = cfg.border_color;
  ctx.lineWidth = 0.5;
  ctx.beginPath();
  ctx.moveTo(ruleX, y + 0.12 * S);
  ctx.lineTo(ruleX, y + h - 0.12 * S);
  ctx.stroke();

  // ID text (baseline at 0.38*H from the label bottom)
  const sizePx = (cfg.font_size / 72) * S;
  ctx.font = (FONT_MAP[cfg.font] || FONT_MAP["Helvetica-Bold"]).replace("{s}", sizePx.toFixed(1));
  ctx.fillStyle = cfg.text_color;
  ctx.textBaseline = "alphabetic";
  ctx.fillText(vid, x + 0.1 * S, y + h - LH * 0.38 * S);

  if (cfg.crop_marks) drawCrops(ctx, x, y, w, h, S);
}

function drawCrops(ctx, x, y, w, h, S) {
  const len = 0.10 * S, gap = 0.03 * S;
  ctx.strokeStyle = "#8c8c8c";
  ctx.lineWidth = 0.4;
  ctx.beginPath();
  const seg = (x1, y1, x2, y2) => { ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); };
  // four corners, two ticks each
  seg(x - gap - len, y, x - gap, y);            seg(x, y - gap - len, x, y - gap);
  seg(x + w + gap, y, x + w + gap + len, y);    seg(x + w, y - gap - len, x + w, y - gap);
  seg(x - gap - len, y + h, x - gap, y + h);    seg(x, y + h + gap, x, y + h + gap + len);
  seg(x + w + gap, y + h, x + w + gap + len, y + h);
  seg(x + w, y + h + gap, x + w, y + h + gap + len);
  ctx.stroke();
}

function drawQr(ctx, vid, x, y, size) {
  const cached = qrCache.get(vid);
  if (cached && cached.complete && cached.naturalWidth) {
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(cached, x, y, size, size);
    return;
  }
  // placeholder while loading
  ctx.fillStyle = "#f0f0f0";
  ctx.fillRect(x, y, size, size);
  if (!cached) {
    const img = new Image();
    img.onload = redrawSheet;       // repaint with the real QR once it arrives
    img.src = "/api/qr?data=" + encodeURIComponent(vid);
    qrCache.set(vid, img);
  }
}

// ---------------------------------------------------------------------------
// Generate / reprint
// ---------------------------------------------------------------------------
async function onGenerate() {
  const btn = $("btn-generate");
  const status = $("gen-status");
  btn.disabled = true;
  status.className = "hint";
  status.textContent = "Generating…";

  const body = {
    config: readConfig(),
    count: parseInt($("count").value, 10) || 1,
  };
  try {
    const res = await fetch("/api/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.error || `Server error (${res.status})`);
    }
    const fname = await downloadBlob(res);
    status.className = "hint ok";
    status.textContent = `Saved ${fname} — vouchers registered.`;
    refresh();             // next_id advances
  } catch (e) {
    status.className = "hint err";
    status.textContent = e.message;
  } finally {
    btn.disabled = false;
  }
}

async function onReprint() {
  const status = $("gen-status");
  const ids = $("reprint_ids").value.split(/[\s,]+/).map((s) => s.trim()).filter(Boolean);
  if (!ids.length) {
    status.className = "hint err";
    status.textContent = "Enter one or more voucher IDs to reprint.";
    return;
  }
  try {
    const res = await fetch("/api/reprint", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ config: readConfig(), ids }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.error || `Server error (${res.status})`);
    }
    const fname = await downloadBlob(res);
    status.className = "hint ok";
    status.textContent = `Saved ${fname}.`;
  } catch (e) {
    status.className = "hint err";
    status.textContent = e.message;
  }
}

async function downloadBlob(res) {
  const blob = await res.blob();
  const disp = res.headers.get("Content-Disposition") || "";
  const m = disp.match(/filename="?([^"]+)"?/);
  const fname = m ? m[1] : "labels.pdf";
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = fname;
  document.body.appendChild(a); a.click(); a.remove();
  URL.revokeObjectURL(url);
  return fname;
}

// ---------------------------------------------------------------------------
// Registry
// ---------------------------------------------------------------------------
async function openRegistry() {
  const modal = $("registry-modal");
  const body = $("registry-body");
  modal.classList.remove("hidden");
  body.innerHTML = '<p class="empty">Loading…</p>';

  const res = await fetch("/api/vouchers");
  const { vouchers } = await res.json();
  if (!vouchers.length) {
    body.innerHTML = '<p class="empty">No vouchers registered yet.</p>';
    return;
  }
  // show the most useful columns first
  const cols = ["Voucher_ID", "Collection_Date", "Status", "Taxon_Preliminary",
                "Location_General", "iNat_Obs_URL", "Notes"];
  const head = cols.map((c) => `<th>${c}</th>`).join("");
  const rows = vouchers.map((v) =>
    "<tr>" + cols.map((c) => `<td>${escapeHtml(v[c] || "")}</td>`).join("") + "</tr>"
  ).join("");
  body.innerHTML = `<table><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table>`;
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (ch) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]
  ));
}

boot();
