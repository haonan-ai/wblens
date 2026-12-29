"""Zero-CDN, strict-CSP interactive Web Dashboard & standalone HTML renderer for wblens."""

from __future__ import annotations

import html
import json
from typing import Any

CSP_META_POLICY = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; "
    "media-src 'self' data: blob:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'none'"
)

CSP_POLICY = CSP_META_POLICY + "; frame-ancestors 'none'"


def safe_json_for_script(obj: Any) -> str:
    """Serialize JSON safely for inline `<script>` tags (prevents `</script>` & XSS breakouts)."""
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    return (
        raw.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def render_dashboard_html(
    *,
    title: str = "wblens — Offline W&B Dashboard",
    embedded_data: dict[str, Any] | None = None,
    poll_interval_s: int = 3,
    version: str = "0.1.0",
) -> str:
    """Render either the live local server dashboard or a self-contained static HTML report."""
    is_static = embedded_data is not None
    escaped_title = html.escape(title, quote=True)
    bootstrap_json = safe_json_for_script(
        {
            "static": is_static,
            "pollIntervalMs": max(0, poll_interval_s * 1000),
            "version": version,
            "data": embedded_data,
        }
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<meta http-equiv="Content-Security-Policy" content="{CSP_META_POLICY}" />
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='6' fill='%230f1117'/%3E%3Ccircle cx='16' cy='16' r='9' fill='none' stroke='%23f59e0b' stroke-width='3'/%3E%3C/svg%3E" />
<title>{escaped_title}</title>
<style>
:root {{
  --bg: #0f1117;
  --panel: #161a23;
  --panel2: #1d2330;
  --border: #2a3242;
  --text: #e6ebf5;
  --muted: #8b96ab;
  --accent: #f59e0b;
  --accent2: #38bdf8;
  --ok: #22c55e;
  --err: #ef4444;
  --warn: #eab308;
  --font: ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}}
body.light {{
  --bg: #f5f7fb;
  --panel: #ffffff;
  --panel2: #eef2f7;
  --border: #d5dce6;
  --text: #111827;
  --muted: #5a6578;
  --accent: #d97706;
  --accent2: #0284c7;
}}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; padding: 0; height: 100%; background: var(--bg); color: var(--text); font-family: var(--font); font-size: 13px; }}
.app {{ display: grid; grid-template-columns: 280px 1fr; grid-template-rows: 48px 1fr; height: 100vh; }}
header {{
  grid-column: 1 / -1; display: flex; align-items: center; justify-content: space-between;
  padding: 0 16px; background: var(--panel); border-bottom: 1px solid var(--border); gap: 12px;
}}
.brand {{ display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 15px; }}
.badge {{ font-size: 11px; padding: 2px 7px; border-radius: 999px; background: var(--panel2); color: var(--accent); border: 1px solid var(--border); font-weight: 600; }}
.tabs {{ display: flex; gap: 4px; }}
.tab-btn {{
  background: transparent; border: 1px solid transparent; color: var(--muted); padding: 6px 12px;
  border-radius: 6px; cursor: pointer; font-weight: 600; font-size: 12px;
}}
.tab-btn.active {{ background: var(--panel2); color: var(--text); border-color: var(--border); }}
.hdr-actions {{ display: flex; align-items: center; gap: 8px; }}
button, select, input {{
  background: var(--panel2); color: var(--text); border: 1px solid var(--border);
  border-radius: 6px; padding: 5px 8px; font-size: 12px; font-family: var(--font);
}}
button {{ cursor: pointer; }}
button:hover {{ border-color: var(--accent2); }}
aside {{
  background: var(--panel); border-right: 1px solid var(--border);
  display: flex; flex-direction: column; overflow: hidden;
}}
.side-ctrl {{ padding: 10px; border-bottom: 1px solid var(--border); display: flex; flex-direction: column; gap: 8px; }}
.side-row {{ display: flex; gap: 6px; align-items: center; }}
.side-row input, .side-row select {{ flex: 1; min-width: 0; }}
.run-list {{ flex: 1; overflow-y: auto; padding: 6px; }}
.run-item {{
  display: flex; align-items: flex-start; gap: 8px; padding: 7px 8px; border-radius: 6px;
  cursor: pointer; border: 1px solid transparent; margin-bottom: 4px;
}}
.run-item:hover {{ background: var(--panel2); }}
.run-item.hidden {{ opacity: 0.48; }}
.dot {{ width: 10px; height: 10px; border-radius: 50%; margin-top: 3px; flex-shrink: 0; }}
.run-meta {{ min-width: 0; flex: 1; }}
.run-name {{ font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.run-sub {{ font-size: 11px; color: var(--muted); display: flex; gap: 6px; flex-wrap: wrap; margin-top: 2px; }}
.st-finished {{ color: var(--ok); }}
.st-running {{ color: var(--accent2); }}
.st-crashed {{ color: var(--err); }}
.st-offline {{ color: var(--warn); }}
main {{ display: flex; flex-direction: column; overflow: hidden; }}
.toolbar {{
  display: flex; flex-wrap: wrap; align-items: center; gap: 10px; padding: 8px 14px;
  background: var(--panel); border-bottom: 1px solid var(--border);
}}
.toolbar label {{ display: inline-flex; align-items: center; gap: 5px; color: var(--muted); font-size: 12px; }}
.content {{ flex: 1; overflow-y: auto; padding: 14px; }}
.section-hdr {{
  font-size: 13px; font-weight: 700; margin: 10px 0 8px; color: var(--accent);
  display: flex; align-items: center; gap: 8px; border-bottom: 1px solid var(--border); padding-bottom: 4px;
}}
.chart-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(420px, 1fr)); gap: 12px; }}
.card {{
  background: var(--panel); border: 1px solid var(--border); border-radius: 8px;
  padding: 10px 12px; display: flex; flex-direction: column; gap: 6px;
}}
.card-hdr {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; }}
.card-title {{ font-weight: 600; font-family: var(--mono); font-size: 12px; word-break: break-all; }}
.card-stat {{ font-size: 11px; color: var(--muted); font-family: var(--mono); }}
.canvas-wrap {{ position: relative; width: 100%; height: 220px; }}
canvas {{ width: 100%; height: 100%; display: block; cursor: crosshair; }}
.tooltip {{
  position: fixed; pointer-events: none; z-index: 999; background: rgba(15, 17, 23, 0.94);
  color: #f8fafc; border: 1px solid #334155; border-radius: 6px; padding: 7px 9px;
  font-family: var(--mono); font-size: 11px; display: none; max-width: 340px; box-shadow: 0 8px 24px rgba(0,0,0,0.4);
}}
table {{ width: 100%; border-collapse: collapse; font-size: 12px; }}
th, td {{ border: 1px solid var(--border); padding: 6px 8px; text-align: left; font-family: var(--mono); vertical-align: top; }}
th {{ background: var(--panel2); position: sticky; top: 0; z-index: 1; }}
tr.diff-row td {{ background: rgba(245, 158, 11, 0.10); }}
.media-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 12px; }}
.media-card img, .media-card video {{ width: 100%; max-height: 220px; object-fit: contain; background: #000; border-radius: 4px; }}
.log-box {{
  background: #0a0c10; color: #d1d5db; font-family: var(--mono); font-size: 12px;
  padding: 12px; border-radius: 6px; border: 1px solid var(--border);
  white-space: pre-wrap; max-height: 70vh; overflow-y: auto; line-height: 1.45;
}}
.empty {{ color: var(--muted); text-align: center; padding: 48px 16px; font-size: 14px; }}
@media (max-width: 860px) {{
  .app {{ grid-template-columns: 1fr; grid-template-rows: auto auto 1fr; }}
  aside {{ max-height: 220px; border-right: none; border-bottom: 1px solid var(--border); }}
  .chart-grid {{ grid-template-columns: 1fr; }}
}}
</style>
</head>
<body>
<div class="app">
  <header>
    <div class="brand">
      <span>wblens</span>
      <span class="badge" id="modeBadge">OFFLINE</span>
      <span style="font-size:12px;color:var(--muted);font-weight:400" id="headerStats">Loading...</span>
    </div>
    <div class="tabs" role="tablist">
      <button class="tab-btn active" data-tab="charts">Charts</button>
      <button class="tab-btn" data-tab="system">System</button>
      <button class="tab-btn" data-tab="media">Media</button>
      <button class="tab-btn" data-tab="config">Config &amp; Diff</button>
      <button class="tab-btn" data-tab="logs">Logs</button>
    </div>
    <div class="hdr-actions">
      <button id="refreshBtn" title="Rescan .wandb files">Refresh</button>
      <button id="exportBtn" title="Download standalone interactive HTML report">Export HTML</button>
      <button id="themeBtn" title="Toggle dark/light theme">Theme</button>
    </div>
  </header>

  <aside>
    <div class="side-ctrl">
      <input id="runSearch" type="search" placeholder="Filter runs (name, group, tag)..." />
      <div class="side-row">
        <select id="projectFilter"><option value="">All projects</option></select>
        <button id="toggleAllBtn" title="Show/hide all filtered runs">All</button>
      </div>
    </div>
    <div class="run-list" id="runList"></div>
  </aside>

  <main>
    <div class="toolbar" id="chartToolbar">
      <input id="metricSearch" type="search" placeholder="Filter metrics (regex)..." style="width:210px" />
      <label>X-axis
        <select id="xAxisSel">
          <option value="step">step</option>
          <option value="runtime">runtime (s)</option>
          <option value="timestamp">timestamp</option>
        </select>
      </label>
      <label>Smooth <input id="smoothRange" type="range" min="0" max="0.98" step="0.02" value="0" style="width:90px" /><span id="smoothVal">0.00</span></label>
      <label><input id="logScaleChk" type="checkbox" /> Log Y</label>
      <label><input id="groupMeanChk" type="checkbox" /> Group Mean&plusmn;Std</label>
    </div>
    <div class="content" id="content"></div>
  </main>
</div>
<div class="tooltip" id="tooltip"></div>

<script id="wblens-bootstrap" type="application/json">{bootstrap_json}</script>
<script>
(() => {{
  "use strict";
  const BOOT = JSON.parse(document.getElementById("wblens-bootstrap").textContent);
  const PALETTE = [
    "#38bdf8","#f59e0b","#22c55e","#f43f5e","#a78bfa",
    "#14b8a6","#fb923c","#e879f9","#84cc16","#60a5fa",
    "#facc15","#2dd4bf","#fb7185","#c084fc","#4ade80"
  ];

  const state = {{
    tab: "charts",
    runs: [],
    hidden: new Set(),
    colorMap: new Map(),
    metrics: [],
    sysMetrics: [],
    series: {{}},
    sysSeries: {{}},
    media: [],
    logsCache: {{}},
    selectedLogRun: "",
    diffOnly: true,
    xAxis: "step",
    smooth: 0,
    logY: false,
    groupMean: false,
    runFilter: "",
    projectFilter: "",
    metricFilter: "",
  }};

  const $ = (id) => document.getElementById(id);
  const tooltip = $("tooltip");

  function colorFor(uid, idx) {{
    if (!state.colorMap.has(uid)) {{
      state.colorMap.set(uid, PALETTE[idx % PALETTE.length]);
    }}
    return state.colorMap.get(uid);
  }}

  function esc(s) {{
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}})[c]);
  }}

  function fmtNum(v) {{
    if (v === null || v === undefined || Number.isNaN(v)) return "-";
    if (typeof v !== "number") return String(v);
    const a = Math.abs(v);
    if (a === 0) return "0";
    if (a >= 1e5 || (a > 0 && a < 1e-3)) return v.toExponential(3);
    return Number(v.toPrecision(5)).toString();
  }}

  function fmtRuntime(sec) {{
    if (!sec || sec < 0) return "0s";
    if (sec < 60) return `${{sec.toFixed(1)}}s`;
    if (sec < 3600) return `${{Math.floor(sec/60)}}m${{Math.floor(sec%60)}}s`;
    return `${{(sec/3600).toFixed(1)}}h`;
  }}

  function emaSmooth(pts, alpha) {{
    if (!alpha || alpha <= 0 || pts.length < 2) return pts;
    const out = [];
    let last = pts[0][1];
    let debias = 1;
    for (let i = 0; i < pts.length; i++) {{
      const [x, y] = pts[i];
      if (i === 0) {{
        last = y;
        out.push([x, y]);
      }} else {{
        last = alpha * last + (1 - alpha) * y;
        debias = 1 - Math.pow(alpha, i + 1);
        out.push([x, last / debias]);
      }}
    }}
    return out;
  }}

  function filteredRuns() {{
    const q = state.runFilter.trim().toLowerCase();
    return state.runs.filter((r) => {{
      if (state.projectFilter && r.project !== state.projectFilter) return false;
      if (!q) return true;
      const hay = `${{r.name}} ${{r.run_id}} ${{r.group}} ${{r.project}} ${{(r.tags||[]).join(" ")}}`.toLowerCase();
      return hay.includes(q);
    }});
  }}

  function visibleRuns() {{
    return filteredRuns().filter((r) => !state.hidden.has(r.uid));
  }}

  async function apiGet(url) {{
    const resp = await fetch(url);
    if (!resp.ok) throw new Error(`HTTP ${{resp.status}}`);
    return resp.json();
  }}

  async function loadAll(forceRescan = false) {{
    if (BOOT.static) {{
      const d = BOOT.data;
      state.runs = d.runs || [];
      state.metrics = d.metrics || [];
      state.sysMetrics = d.sys_metrics || [];
      state.series = d.series || {{}};
      state.sysSeries = d.sys_series || {{}};
      state.media = d.media || [];
      state.logsCache = d.logs || {{}};
      $("modeBadge").textContent = "STATIC REPORT";
      $("refreshBtn").style.display = "none";
      $("exportBtn").style.display = "none";
    }} else {{
      if (forceRescan) await fetch("/api/refresh", {{ method: "POST" }});
      const [runsRes, mRes, smRes] = await Promise.all([
        apiGet("/api/runs"),
        apiGet("/api/metrics"),
        apiGet("/api/system_metrics"),
      ]);
      state.runs = runsRes.runs || [];
      state.metrics = mRes.metrics || [];
      state.sysMetrics = smRes.metrics || [];
      $("modeBadge").textContent = `LIVE · v${{BOOT.version}}`;
      await loadCurrentTabData();
    }}
    state.runs.forEach((r, i) => colorFor(r.uid, i));
    if (!state.selectedLogRun && state.runs.length) state.selectedLogRun = state.runs[0].uid;
    updateProjectSelect();
    renderSidebar();
    renderMain();
  }}

  async function loadCurrentTabData() {{
    if (BOOT.static) return;
    if (state.tab === "charts" && state.metrics.length) {{
      const q = new URLSearchParams({{ x_axis: state.xAxis, max_points: "700" }});
      const res = await apiGet(`/api/series?${{q}}`);
      state.series = res.series || {{}};
    }} else if (state.tab === "system" && state.sysMetrics.length) {{
      const res = await apiGet("/api/system_series?max_points=500");
      state.sysSeries = res.series || {{}};
    }} else if (state.tab === "media") {{
      const res = await apiGet("/api/media");
      state.media = res.media || [];
    }} else if (state.tab === "logs" && state.selectedLogRun) {{
      const res = await apiGet(`/api/logs?run_uid=${{encodeURIComponent(state.selectedLogRun)}}&tail=600`);
      state.logsCache[state.selectedLogRun] = res.logs || [];
    }}
  }}

  function updateProjectSelect() {{
    const sel = $("projectFilter");
    const projs = [...new Set(state.runs.map((r) => r.project))].sort();
    const cur = state.projectFilter;
    sel.innerHTML = `<option value="">All projects (${{projs.length}})</option>` +
      projs.map((p) => `<option value="${{esc(p)}}">${{esc(p)}}</option>`).join("");
    sel.value = projs.includes(cur) ? cur : "";
  }}

  function renderSidebar() {{
    const list = filteredRuns();
    $("headerStats").textContent = `${{state.runs.length}} runs · ${{state.metrics.length}} metrics`;
    const box = $("runList");
    if (!list.length) {{
      box.innerHTML = `<div class="empty">No matching runs</div>`;
      return;
    }}
    box.innerHTML = list.map((r, i) => {{
      const c = colorFor(r.uid, i);
      const isHidden = state.hidden.has(r.uid);
      return `<div class="run-item ${{isHidden ? "hidden" : ""}}" data-uid="${{esc(r.uid)}}">
        <span class="dot" style="background:${{c}}"></span>
        <div class="run-meta">
          <div class="run-name" title="${{esc(r.name)}}">${{esc(r.name)}}</div>
          <div class="run-sub">
            <span class="st-${{esc(r.state)}}">${{esc(r.state)}}</span>
            <span>${{r.num_steps}} steps</span>
            <span>${{fmtRuntime(r.runtime)}}</span>
            ${{r.group ? `<span>grp:${{esc(r.group)}}</span>` : ""}}
          </div>
        </div>
      </div>`;
    }}).join("");
    box.querySelectorAll(".run-item").forEach((el) => {{
      el.addEventListener("click", () => {{
        const uid = el.dataset.uid;
        if (state.hidden.has(uid)) state.hidden.delete(uid);
        else state.hidden.add(uid);
        renderSidebar();
        renderMain();
      }});
    }});
  }}

  function drawChart(canvas, lines, opts) {{
    const dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    const W = Math.max(260, Math.floor(rect.width));
    const H = Math.max(180, Math.floor(rect.height));
    canvas.width = W * dpr;
    canvas.height = H * dpr;
    const ctx = canvas.getContext("2d");
    ctx.scale(dpr, dpr);

    const pad = {{ l: 54, r: 14, t: 12, b: 26 }};
    const pw = W - pad.l - pad.r;
    const ph = H - pad.t - pad.b;

    const isLight = document.body.classList.contains("light");
    const gridColor = isLight ? "#e5e7eb" : "#252d3d";
    const axisColor = isLight ? "#6b7280" : "#8b96ab";

    let xmin = Infinity, xmax = -Infinity, ymin = Infinity, ymax = -Infinity;
    const transformed = lines.map((ln) => {{
      const pts = [];
      for (const p of ln.points) {{
        const x = p[0];
        let y = p[1];
        if (opts.logY) {{
          if (y <= 0) continue;
          y = Math.log10(y);
        }}
        if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
        if (x < xmin) xmin = x;
        if (x > xmax) xmax = x;
        if (y < ymin) ymin = y;
        if (y > ymax) ymax = y;
        const std = p.length > 2 ? p[2] : 0;
        if (std > 0 && !opts.logY) {{
          if (y - std < ymin) ymin = y - std;
          if (y + std > ymax) ymax = y + std;
        }}
        pts.push([x, y, std, p[1]]);
      }}
      return {{ ...ln, pts }};
    }}).filter((l) => l.pts.length > 0);

    ctx.clearRect(0, 0, W, H);
    if (!transformed.length) {{
      ctx.fillStyle = axisColor;
      ctx.font = "12px sans-serif";
      ctx.fillText("No plottable points", pad.l + 10, pad.t + ph / 2);
      return;
    }}
    if (xmin === xmax) {{ xmin -= 1; xmax += 1; }}
    if (ymin === ymax) {{ ymin -= 0.5; ymax += 0.5; }}
    const ypad = (ymax - ymin) * 0.06;
    ymin -= ypad; ymax += ypad;

    const sx = (x) => pad.l + ((x - xmin) / (xmax - xmin)) * pw;
    const sy = (y) => pad.t + ph - ((y - ymin) / (ymax - ymin)) * ph;

    // Grid + labels
    ctx.strokeStyle = gridColor;
    ctx.lineWidth = 1;
    ctx.fillStyle = axisColor;
    ctx.font = "10px monospace";
    for (let i = 0; i <= 4; i++) {{
      const gy = pad.t + (ph * i) / 4;
      ctx.beginPath(); ctx.moveTo(pad.l, gy); ctx.lineTo(pad.l + pw, gy); ctx.stroke();
      const val = ymax - ((ymax - ymin) * i) / 4;
      const lbl = opts.logY ? fmtNum(Math.pow(10, val)) : fmtNum(val);
      ctx.textAlign = "right";
      ctx.fillText(lbl, pad.l - 6, gy + 3);
    }}
    for (let i = 0; i <= 4; i++) {{
      const gx = pad.l + (pw * i) / 4;
      ctx.beginPath(); ctx.moveTo(gx, pad.t); ctx.lineTo(gx, pad.t + ph); ctx.stroke();
      const xv = xmin + ((xmax - xmin) * i) / 4;
      ctx.textAlign = "center";
      ctx.fillText(fmtNum(xv), gx, pad.t + ph + 16);
    }}

    // Draw bands first (group mean +/- std)
    for (const ln of transformed) {{
      if (ln.band && !opts.logY && ln.pts.length > 1) {{
        ctx.fillStyle = ln.color + "28";
        ctx.beginPath();
        ln.pts.forEach((p, idx) => {{
          const px = sx(p[0]), py = sy(p[1] + p[2]);
          if (idx === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
        }});
        for (let idx = ln.pts.length - 1; idx >= 0; idx--) {{
          const p = ln.pts[idx];
          ctx.lineTo(sx(p[0]), sy(p[1] - p[2]));
        }}
        ctx.closePath();
        ctx.fill();
      }}
    }}

    // Draw raw faint + smoothed main lines
    for (const ln of transformed) {{
      ctx.strokeStyle = ln.color;
      ctx.lineWidth = 1.75;
      ctx.beginPath();
      ln.pts.forEach((p, idx) => {{
        const px = sx(p[0]), py = sy(p[1]);
        if (idx === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      }});
      ctx.stroke();
    }}

    canvas._chartMeta = {{ transformed, xmin, xmax, pad, pw, ph, sx, sy, title: opts.title }};
  }}

  function attachHover(canvas) {{
    canvas.addEventListener("mousemove", (ev) => {{
      const m = canvas._chartMeta;
      if (!m) return;
      const rect = canvas.getBoundingClientRect();
      const mx = ev.clientX - rect.left;
      if (mx < m.pad.l || mx > m.pad.l + m.pw) {{
        tooltip.style.display = "none";
        return;
      }}
      const targetX = m.xmin + ((mx - m.pad.l) / m.pw) * (m.xmax - m.xmin);
      const rows = [];
      for (const ln of m.transformed) {{
        let best = null, bestDist = Infinity;
        for (const p of ln.pts) {{
          const d = Math.abs(p[0] - targetX);
          if (d < bestDist) {{ bestDist = d; best = p; }}
        }}
        if (best) {{
          const stdStr = best[2] > 0 ? ` ± ${{fmtNum(best[2])}}` : "";
          rows.push(`<div style="display:flex;gap:8px;justify-content:space-between"><span style="color:${{ln.color}}">● ${{esc(ln.label)}}</span><span>${{fmtNum(best[3])}}${{stdStr}} @ ${{fmtNum(best[0])}}</span></div>`);
        }}
      }}
      if (rows.length) {{
        tooltip.innerHTML = `<div style="font-weight:700;margin-bottom:4px">${{esc(m.title)}}</div>` + rows.join("");
        tooltip.style.display = "block";
        tooltip.style.left = Math.min(window.innerWidth - 360, ev.clientX + 14) + "px";
        tooltip.style.top = Math.min(window.innerHeight - 180, ev.clientY + 14) + "px";
      }}
    }});
    canvas.addEventListener("mouseleave", () => {{ tooltip.style.display = "none"; }});
  }}

  function buildLinesForMetric(metric, seriesMap, runs) {{
    const perRun = seriesMap[metric] || {{}};
    if (!state.groupMean) {{
      return runs
        .filter((r) => perRun[r.uid] && perRun[r.uid].length)
        .map((r) => ({{
          label: r.name,
          color: state.colorMap.get(r.uid) || PALETTE[0],
          points: emaSmooth(perRun[r.uid], state.smooth),
          band: false,
        }}));
    }}
    // Aggregate runs by group into mean +/- std
    const groups = new Map();
    for (const r of runs) {{
      const pts = perRun[r.uid];
      if (!pts || !pts.length) continue;
      const g = r.group || "(ungrouped)";
      if (!groups.has(g)) groups.set(g, {{ runs: [], color: state.colorMap.get(r.uid) || PALETTE[0] }});
      groups.get(g).runs.push(emaSmooth(pts, state.smooth));
    }}
    const lines = [];
    for (const [gname, gobj] of groups.entries()) {{
      const byX = new Map();
      for (const pts of gobj.runs) {{
        for (const [x, y] of pts) {{
          const kx = Math.round(x * 1000) / 1000;
          if (!byX.has(kx)) byX.set(kx, []);
          byX.get(kx).push(y);
        }}
      }}
      const agg = [...byX.entries()].sort((a, b) => a[0] - b[0]).map(([x, ys]) => {{
        const mean = ys.reduce((a, b) => a + b, 0) / ys.length;
        const std = ys.length > 1 ? Math.sqrt(ys.reduce((a, b) => a + (b - mean) ** 2, 0) / ys.length) : 0;
        return [x, mean, std];
      }});
      lines.push({{ label: `${{gname}} (n=${{gobj.runs.length}})`, color: gobj.color, points: agg, band: true }});
    }}
    return lines;
  }}

  function renderChartsPanel(metricList, seriesMap) {{
    const runs = visibleRuns();
    const content = $("content");
    if (!runs.length) {{
      content.innerHTML = `<div class="empty">Select at least one run from the sidebar.</div>`;
      return;
    }}
    let list = metricList;
    const pat = state.metricFilter.trim();
    if (pat) {{
      try {{
        const rx = new RegExp(pat, "i");
        list = list.filter((m) => rx.test(m));
      }} catch (_) {{
        const low = pat.toLowerCase();
        list = list.filter((m) => m.toLowerCase().includes(low));
      }}
    }}
    if (!list.length) {{
      content.innerHTML = `<div class="empty">No metrics match the current filter.</div>`;
      return;
    }}

    // Group metrics by prefix before `/` or `.`
    const sections = new Map();
    for (const m of list) {{
      const sep = m.includes("/") ? "/" : (m.includes(".") ? "." : "");
      const sec = sep ? m.split(sep)[0] : "metrics";
      if (!sections.has(sec)) sections.set(sec, []);
      sections.get(sec).push(m);
    }}

    content.innerHTML = "";
    for (const [sec, ms] of sections.entries()) {{
      const hdr = document.createElement("div");
      hdr.className = "section-hdr";
      hdr.textContent = `${{sec}} (${{ms.length}})`;
      content.appendChild(hdr);

      const grid = document.createElement("div");
      grid.className = "chart-grid";
      content.appendChild(grid);

      for (const m of ms) {{
        const lines = buildLinesForMetric(m, seriesMap, runs);
        if (!lines.length) continue;
        const card = document.createElement("div");
        card.className = "card";
        const latest = lines.map((l) => l.points[l.points.length - 1][1]);
        const statTxt = `latest: ${{fmtNum(Math.min(...latest))}} .. ${{fmtNum(Math.max(...latest))}}`;
        card.innerHTML = `<div class="card-hdr"><span class="card-title">${{esc(m)}}</span><span class="card-stat">${{esc(statTxt)}}</span></div><div class="canvas-wrap"><canvas></canvas></div>`;
        grid.appendChild(card);
        const canvas = card.querySelector("canvas");
        attachHover(canvas);
        requestAnimationFrame(() => drawChart(canvas, lines, {{ logY: state.logY, title: m }}));
      }}
    }}
  }}

  function renderMedia() {{
    const runs = new Map(visibleRuns().map((r) => [r.uid, r]));
    const items = state.media.filter((m) => runs.has(m.run_uid));
    const content = $("content");
    if (!items.length) {{
      content.innerHTML = `<div class="empty">No images, videos, audio, or tables found in visible runs.</div>`;
      return;
    }}
    content.innerHTML = `<div class="media-grid">` + items.map((m) => {{
      const r = runs.get(m.run_uid);
      const src = m.data_uri || `/api/media/${{encodeURIComponent(m.run_uid)}}/${{m.rel_path.split("/").map(encodeURIComponent).join("/")}}`;
      let body = "";
      if (m.kind === "image") {{
        body = `<img loading="lazy" src="${{src}}" alt="${{esc(m.key)}}" />`;
      }} else if (m.kind === "video") {{
        body = `<video controls src="${{src}}"></video>`;
      }} else if (m.kind === "audio") {{
        body = `<audio controls src="${{src}}" style="width:100%"></audio>`;
      }} else if (m.kind === "table" && m.table_data) {{
        const cols = m.table_data.columns || [];
        const rows = (m.table_data.data || []).slice(0, 8);
        body = `<div style="overflow:auto;max-height:200px"><table><thead><tr>${{cols.map((c) => `<th>${{esc(c)}}</th>`).join("")}}</tr></thead><tbody>${{rows.map((rw) => `<tr>${{rw.map((v) => `<td>${{esc(v)}}</td>`).join("")}}</tr>`).join("")}}</tbody></table></div>`;
      }} else {{
        body = `<a href="${{src}}" target="_blank" style="color:var(--accent2)">Open ${{esc(m.rel_path)}}</a>`;
      }}
      return `<div class="card media-card">
        <div class="card-hdr"><span class="card-title">${{esc(m.key)}}</span><span class="card-stat">step ${{m.step}}</span></div>
        <div style="font-size:11px;color:var(--muted)">${{esc(r.name)}}${{m.caption ? " · " + esc(m.caption) : ""}}</div>
        ${{body}}
      </div>`;
    }}).join("") + `</div>`;
  }}

  function renderConfigAndSummary() {{
    const runs = visibleRuns();
    const content = $("content");
    if (!runs.length) {{
      content.innerHTML = `<div class="empty">No runs selected.</div>`;
      return;
    }}
    const cfgKeys = [...new Set(runs.flatMap((r) => Object.keys(r.config || {{}})))].sort();
    const sumKeys = [...new Set(runs.flatMap((r) => Object.keys(r.summary || {{}})))].filter((k) => !k.startsWith("_")).sort();

    const cfgRows = cfgKeys.map((k) => {{
      const vals = runs.map((r) => JSON.stringify((r.config || {{}})[k]));
      const differs = new Set(vals).size > 1;
      if (state.diffOnly && runs.length > 1 && !differs) return "";
      return `<tr class="${{differs ? "diff-row" : ""}}"><td>${{esc(k)}}</td>${{runs.map((r) => `<td>${{esc(fmtNum((r.config||{{}})[k]))}}</td>`).join("")}}</tr>`;
    }}).join("");

    const sumRows = sumKeys.map((k) => `<tr><td>${{esc(k)}}</td>${{runs.map((r) => `<td>${{esc(fmtNum((r.summary||{{}})[k]))}}</td>`).join("")}}</tr>`).join("");

    content.innerHTML = `
      <div style="margin-bottom:10px;display:flex;align-items:center;gap:12px">
        <label style="display:inline-flex;align-items:center;gap:6px"><input type="checkbox" id="diffOnlyChk" ${{state.diffOnly ? "checked" : ""}} /> Highlight &amp; show differing config keys only</label>
      </div>
      <div class="section-hdr">Hyperparameters / Config (${{cfgKeys.length}} keys)</div>
      <div style="overflow:auto;margin-bottom:18px"><table>
        <thead><tr><th>Key</th>${{runs.map((r) => `<th><span style="color:${{state.colorMap.get(r.uid)}}">●</span> ${{esc(r.name)}}</th>`).join("")}}</tr></thead>
        <tbody>${{cfgRows || '<tr><td colspan="99" style="color:var(--muted)">All config keys are identical across selected runs.</td></tr>'}}</tbody>
      </table></div>
      <div class="section-hdr">Summary Metrics (${{sumKeys.length}} keys)</div>
      <div style="overflow:auto"><table>
        <thead><tr><th>Metric</th>${{runs.map((r) => `<th><span style="color:${{state.colorMap.get(r.uid)}}">●</span> ${{esc(r.name)}}</th>`).join("")}}</tr></thead>
        <tbody>${{sumRows || '<tr><td colspan="99" style="color:var(--muted)">No summary values.</td></tr>'}}</tbody>
      </table></div>`;

    $("diffOnlyChk").addEventListener("change", (e) => {{
      state.diffOnly = e.target.checked;
      renderConfigAndSummary();
    }});
  }}

  function renderLogs() {{
    const content = $("content");
    if (!state.runs.length) {{
      content.innerHTML = `<div class="empty">No runs found.</div>`;
      return;
    }}
    const opts = state.runs.map((r) => `<option value="${{esc(r.uid)}}" ${{r.uid === state.selectedLogRun ? "selected" : ""}}>${{esc(r.name)}} (${{esc(r.state)}})</option>`).join("");
    const entries = state.logsCache[state.selectedLogRun] || [];
    const text = entries.map((e) => e.line).join("") || "(No stdout/stderr captured for this run)";
    content.innerHTML = `
      <div style="margin-bottom:10px;display:flex;gap:10px;align-items:center">
        <label>Run: <select id="logRunSel">${{opts}}</select></label>
        <span style="color:var(--muted);font-size:12px">${{entries.length}} chunks</span>
      </div>
      <div class="log-box">${{esc(text)}}</div>`;
    $("logRunSel").addEventListener("change", async (e) => {{
      state.selectedLogRun = e.target.value;
      await loadCurrentTabData();
      renderLogs();
    }});
  }}

  function renderMain() {{
    $("chartToolbar").style.display = (state.tab === "charts" || state.tab === "system") ? "flex" : "none";
    if (state.tab === "charts") renderChartsPanel(state.metrics, state.series);
    else if (state.tab === "system") renderChartsPanel(state.sysMetrics, state.sysSeries);
    else if (state.tab === "media") renderMedia();
    else if (state.tab === "config") renderConfigAndSummary();
    else if (state.tab === "logs") renderLogs();
  }}

  // Event wiring
  document.querySelectorAll(".tab-btn").forEach((btn) => {{
    btn.addEventListener("click", async () => {{
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.tab = btn.dataset.tab;
      await loadCurrentTabData();
      renderMain();
    }});
  }});

  $("runSearch").addEventListener("input", (e) => {{ state.runFilter = e.target.value; renderSidebar(); renderMain(); }});
  $("projectFilter").addEventListener("change", (e) => {{ state.projectFilter = e.target.value; renderSidebar(); renderMain(); }});
  $("toggleAllBtn").addEventListener("click", () => {{
    const list = filteredRuns();
    const anyVisible = list.some((r) => !state.hidden.has(r.uid));
    list.forEach((r) => {{ if (anyVisible) state.hidden.add(r.uid); else state.hidden.delete(r.uid); }});
    renderSidebar();
    renderMain();
  }});
  $("metricSearch").addEventListener("input", (e) => {{ state.metricFilter = e.target.value; renderMain(); }});
  $("xAxisSel").addEventListener("change", async (e) => {{ state.xAxis = e.target.value; await loadCurrentTabData(); renderMain(); }});
  $("smoothRange").addEventListener("input", (e) => {{ state.smooth = parseFloat(e.target.value); $("smoothVal").textContent = state.smooth.toFixed(2); renderMain(); }});
  $("logScaleChk").addEventListener("change", (e) => {{ state.logY = e.target.checked; renderMain(); }});
  $("groupMeanChk").addEventListener("change", (e) => {{ state.groupMean = e.target.checked; renderMain(); }});
  $("themeBtn").addEventListener("click", () => {{ document.body.classList.toggle("light"); renderMain(); }});
  $("refreshBtn").addEventListener("click", () => loadAll(true));
  $("exportBtn").addEventListener("click", () => {{ window.location.href = "/api/export.html"; }});
  window.addEventListener("resize", () => {{ if (state.tab === "charts" || state.tab === "system") renderMain(); }});

  loadAll(false);
  if (!BOOT.static && BOOT.pollIntervalMs > 0) {{
    setInterval(() => {{
      if (!document.hidden) loadAll(true).catch(() => {{}});
    }}, BOOT.pollIntervalMs);
  }}
}})();
</script>
</body>
</html>
"""
