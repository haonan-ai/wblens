"""Zero-CDN, strict-CSP interactive Web Dashboard & standalone HTML renderer for wblens.

Features:
  - Dual-layer EMA smoothing (faint raw curve behind crisp smoothed curve)
  - Drag-to-zoom on X axis, double-click to reset, optional Sync Zoom across all charts
  - Live vertical crosshair guide line + glowing point markers + floating tooltip
  - One-click high-DPI PNG chart export (with title & legend) and fullscreen modal zoom
  - Custom X-axis selector (step / runtime / timestamp / any scalar metric)
  - Group Mean +/- Std shaded bands, Log Y toggle, grid columns toggle, keyboard shortcuts
  - Config Diff highlighter + Summary Table with automatic best-value highlighting
  - Media Gallery grouped by key with step selector & caption support
"""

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
    version: str = "0.2.0",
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
  --bg: #0c0f16;
  --panel: #141923;
  --panel2: #1b2230;
  --border: #283244;
  --text: #e6ecf7;
  --muted: #8b97ad;
  --accent: #f59e0b;
  --accent2: #38bdf8;
  --ok: #22c55e;
  --err: #ef4444;
  --warn: #eab308;
  --best-bg: rgba(34, 197, 94, 0.14);
  --font: ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}}
body.light {{
  --bg: #f4f6fb;
  --panel: #ffffff;
  --panel2: #eef2f7;
  --border: #d5dde8;
  --text: #0f172a;
  --muted: #5a667a;
  --accent: #d97706;
  --accent2: #0284c7;
  --best-bg: rgba(22, 163, 74, 0.12);
}}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; padding: 0; height: 100%; background: var(--bg); color: var(--text); font-family: var(--font); font-size: 13px; }}
.app {{ display: grid; grid-template-columns: 290px 1fr; grid-template-rows: 50px 1fr; height: 100vh; }}
header {{
  grid-column: 1 / -1; display: flex; align-items: center; justify-content: space-between;
  padding: 0 16px; background: var(--panel); border-bottom: 1px solid var(--border); gap: 12px;
}}
.brand {{ display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 15px; letter-spacing: -0.01em; }}
.logo-dot {{ width: 10px; height: 10px; border-radius: 50%; background: var(--accent); box-shadow: 0 0 10px var(--accent); }}
.badge {{ font-size: 11px; padding: 2px 8px; border-radius: 999px; background: var(--panel2); color: var(--accent); border: 1px solid var(--border); font-weight: 600; }}
.tabs {{ display: flex; gap: 4px; }}
.tab-btn {{
  background: transparent; border: 1px solid transparent; color: var(--muted); padding: 6px 12px;
  border-radius: 6px; cursor: pointer; font-weight: 600; font-size: 12px; transition: all 0.12s;
}}
.tab-btn:hover {{ color: var(--text); }}
.tab-btn.active {{ background: var(--panel2); color: var(--text); border-color: var(--border); }}
.hdr-actions {{ display: flex; align-items: center; gap: 7px; }}
button, select, input {{
  background: var(--panel2); color: var(--text); border: 1px solid var(--border);
  border-radius: 6px; padding: 5px 8px; font-size: 12px; font-family: var(--font);
}}
button {{ cursor: pointer; }}
button:hover {{ border-color: var(--accent2); }}
.icon-btn {{ padding: 2px 6px; font-size: 11px; color: var(--muted); border-color: transparent; background: transparent; }}
.icon-btn:hover {{ color: var(--text); background: var(--panel2); border-color: var(--border); }}
aside {{
  background: var(--panel); border-right: 1px solid var(--border);
  display: flex; flex-direction: column; overflow: hidden;
}}
.side-ctrl {{ padding: 10px; border-bottom: 1px solid var(--border); display: flex; flex-direction: column; gap: 7px; }}
.side-row {{ display: flex; gap: 6px; align-items: center; }}
.side-row input, .side-row select {{ flex: 1; min-width: 0; }}
.run-list {{ flex: 1; overflow-y: auto; padding: 6px; }}
.run-item {{
  display: flex; align-items: flex-start; gap: 8px; padding: 7px 8px; border-radius: 7px;
  cursor: pointer; border: 1px solid transparent; margin-bottom: 4px; transition: background 0.1s;
}}
.run-item:hover {{ background: var(--panel2); }}
.run-item.hidden {{ opacity: 0.42; }}
.dot {{ width: 10px; height: 10px; border-radius: 50%; margin-top: 3px; flex-shrink: 0; }}
.run-meta {{ min-width: 0; flex: 1; }}
.run-name {{ font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.run-sub {{ font-size: 11px; color: var(--muted); display: flex; gap: 6px; flex-wrap: wrap; margin-top: 2px; }}
.tag-chip {{ font-size: 10px; padding: 0 5px; border-radius: 4px; background: var(--bg); border: 1px solid var(--border); color: var(--muted); }}
.st-finished {{ color: var(--ok); }}
.st-running {{ color: var(--accent2); font-weight: 600; }}
.st-crashed {{ color: var(--err); }}
.st-offline {{ color: var(--warn); }}
main {{ display: flex; flex-direction: column; overflow: hidden; }}
.toolbar {{
  display: flex; flex-wrap: wrap; align-items: center; gap: 9px; padding: 8px 14px;
  background: var(--panel); border-bottom: 1px solid var(--border);
}}
.toolbar label {{ display: inline-flex; align-items: center; gap: 5px; color: var(--muted); font-size: 12px; }}
.content {{ flex: 1; overflow-y: auto; padding: 14px; }}
.section-hdr {{
  font-size: 13px; font-weight: 700; margin: 12px 0 8px; color: var(--accent);
  display: flex; align-items: center; justify-content: space-between; border-bottom: 1px solid var(--border); padding-bottom: 4px;
}}
.chart-grid {{ display: grid; grid-template-columns: repeat(var(--cols, 2), minmax(0, 1fr)); gap: 12px; }}
.card {{
  background: var(--panel); border: 1px solid var(--border); border-radius: 9px;
  padding: 10px 12px; display: flex; flex-direction: column; gap: 6px;
}}
.card-hdr {{ display: flex; justify-content: space-between; align-items: center; gap: 6px; }}
.card-title {{ font-weight: 600; font-family: var(--mono); font-size: 12px; word-break: break-all; }}
.card-actions {{ display: flex; align-items: center; gap: 4px; flex-shrink: 0; }}
.card-stat {{ font-size: 11px; color: var(--muted); font-family: var(--mono); }}
.canvas-wrap {{ position: relative; width: 100%; height: 235px; user-select: none; }}
canvas {{ width: 100%; height: 100%; display: block; cursor: crosshair; }}
.zoom-pill {{
  position: absolute; right: 8px; top: 6px; font-size: 10px; padding: 2px 6px; border-radius: 4px;
  background: rgba(56, 189, 248, 0.16); color: var(--accent2); border: 1px solid var(--accent2);
  cursor: pointer; display: none;
}}
.tooltip {{
  position: fixed; pointer-events: none; z-index: 1200; background: rgba(12, 15, 22, 0.95);
  color: #f8fafc; border: 1px solid #334155; border-radius: 7px; padding: 8px 10px;
  font-family: var(--mono); font-size: 11px; display: none; max-width: 360px; box-shadow: 0 10px 28px rgba(0,0,0,0.45);
}}
.modal-bg {{
  position: fixed; inset: 0; background: rgba(0,0,0,0.72); z-index: 1100;
  display: none; align-items: center; justify-content: center; padding: 24px;
}}
.modal-bg.open {{ display: flex; }}
.modal-card {{
  width: min(1100px, 95vw); height: min(680px, 88vh); background: var(--panel);
  border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px;
  display: flex; flex-direction: column; gap: 10px;
}}
.modal-card .canvas-wrap {{ flex: 1; height: auto; }}
table {{ width: 100%; border-collapse: collapse; font-size: 12px; }}
th, td {{ border: 1px solid var(--border); padding: 6px 8px; text-align: left; font-family: var(--mono); vertical-align: top; }}
th {{ background: var(--panel2); position: sticky; top: 0; z-index: 1; }}
tr.diff-row td {{ background: rgba(245, 158, 11, 0.11); }}
td.best-cell {{ background: var(--best-bg); color: var(--ok); font-weight: 700; }}
.media-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 12px; }}
.media-card img, .media-card video {{ width: 100%; max-height: 220px; object-fit: contain; background: #000; border-radius: 5px; image-rendering: pixelated; }}
.log-box {{
  background: #080a0f; color: #d1d5db; font-family: var(--mono); font-size: 12px;
  padding: 12px; border-radius: 7px; border: 1px solid var(--border);
  white-space: pre-wrap; max-height: 72vh; overflow-y: auto; line-height: 1.48;
}}
.empty {{ color: var(--muted); text-align: center; padding: 48px 16px; font-size: 14px; }}
.hint {{ font-size: 11px; color: var(--muted); margin-left: auto; }}
@media (max-width: 900px) {{
  .app {{ grid-template-columns: 1fr; grid-template-rows: auto auto 1fr; }}
  aside {{ max-height: 220px; border-right: none; border-bottom: 1px solid var(--border); }}
  .chart-grid {{ grid-template-columns: 1fr !important; }}
}}
</style>
</head>
<body>
<div class="app">
  <header>
    <div class="brand">
      <span class="logo-dot"></span>
      <span>wblens</span>
      <span class="badge" id="modeBadge">OFFLINE</span>
      <span style="font-size:12px;color:var(--muted);font-weight:400" id="headerStats">Loading...</span>
    </div>
    <div class="tabs" role="tablist">
      <button class="tab-btn active" data-tab="charts">Charts</button>
      <button class="tab-btn" data-tab="system">System</button>
      <button class="tab-btn" data-tab="media">Media</button>
      <button class="tab-btn" data-tab="config">Config &amp; Diff</button>
      <button class="tab-btn" data-tab="sweep">Sweep</button>
      <button class="tab-btn" data-tab="health" id="healthTabBtn">Health</button>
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
      <input id="metricSearch" type="search" placeholder="Filter metrics regex (press /)" style="width:200px" />
      <label>X
        <select id="xAxisSel">
          <option value="step">step</option>
          <option value="runtime">runtime (s)</option>
          <option value="timestamp">timestamp</option>
        </select>
      </label>
      <label>Smooth <input id="smoothRange" type="range" min="0" max="0.98" step="0.02" value="0.60" style="width:86px" /><span id="smoothVal">0.60</span></label>
      <label><input id="logScaleChk" type="checkbox" /> Log Y</label>
      <label><input id="groupMeanChk" type="checkbox" /> Group Mean&plusmn;Std</label>
      <label><input id="syncZoomChk" type="checkbox" checked /> Sync Zoom</label>
      <label>Cols
        <select id="colsSel">
          <option value="1">1</option>
          <option value="2" selected>2</option>
          <option value="3">3</option>
        </select>
      </label>
      <span class="hint">Drag to zoom · Dbl-click reset</span>
    </div>
    <div class="content" id="content"></div>
  </main>
</div>

<div class="tooltip" id="tooltip"></div>
<div class="modal-bg" id="chartModal">
  <div class="modal-card">
    <div class="card-hdr">
      <span class="card-title" id="modalTitle" style="font-size:14px"></span>
      <div class="card-actions">
        <button id="modalPngBtn">↓ PNG</button>
        <button id="modalCloseBtn">Close (Esc)</button>
      </div>
    </div>
    <div class="canvas-wrap"><canvas id="modalCanvas"></canvas><span class="zoom-pill" id="modalZoomPill">Reset Zoom</span></div>
  </div>
</div>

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
    stats: null,
    hidden: new Set(),
    colorMap: new Map(),
    metrics: [],
    sysMetrics: [],
    series: {{}},
    sysSeries: {{}},
    media: [],
    mediaKeyFilter: "",
    health: null,
    sweep: null,
    sweepMetric: "",
    sweepAgg: "last",
    logsCache: {{}},
    selectedLogRun: "",
    diffOnly: true,
    xAxis: "step",
    smooth: 0.60,
    logY: false,
    groupMean: false,
    syncZoom: true,
    globalZoom: null,   // [xmin, xmax] or null
    chartZooms: new Map(),
    cols: 2,
    runFilter: "",
    projectFilter: "",
    metricFilter: "",
    modalMetric: null,
  }};

  const $ = (id) => document.getElementById(id);
  const tooltip = $("tooltip");
  const LOWER_IS_BETTER = /(loss|err|error|ppl|perplexity|mse|mae|rmse|nll|kl|regret|cost|latency)/i;
  const HIGHER_IS_BETTER = /(acc|accuracy|f1|auc|reward|score|bleu|rouge|iou|map|precision|recall|success|pass)/i;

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
    let last = 0;
    for (let i = 0; i < pts.length; i++) {{
      const [x, y] = pts[i];
      last = alpha * last + (1 - alpha) * y;
      const debias = 1 - Math.pow(alpha, i + 1);
      out.push([x, last / debias]);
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

  function updateXAxisSelect() {{
    const sel = $("xAxisSel");
    const cur = state.xAxis;
    const builtins = [
      ["step", "step"],
      ["runtime", "runtime (s)"],
      ["timestamp", "timestamp"],
    ];
    let opts = builtins.map(([v, lbl]) => `<option value="${{v}}">${{lbl}}</option>`).join("");
    if (!BOOT.static && state.metrics.length) {{
      opts += `<optgroup label="Custom metric">` +
        state.metrics.slice(0, 60).map((m) => `<option value="${{esc(m)}}">${{esc(m)}}</option>`).join("") +
        `</optgroup>`;
    }}
    sel.innerHTML = opts;
    sel.value = [...sel.options].some((o) => o.value === cur) ? cur : "step";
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
      state.health = d.health || null;
      state.sweep = d.sweep || null;
      state.logsCache = d.logs || {{}};
      $("modeBadge").textContent = "STATIC REPORT";
      $("refreshBtn").style.display = "none";
      $("exportBtn").style.display = "none";
    }} else {{
      if (forceRescan) await fetch("/api/refresh", {{ method: "POST" }});
      const [runsRes, mRes, smRes, hRes] = await Promise.all([
        apiGet("/api/runs"),
        apiGet("/api/metrics"),
        apiGet("/api/system_metrics"),
        apiGet("/api/check"),
      ]);
      state.runs = runsRes.runs || [];
      state.stats = runsRes.stats || null;
      state.metrics = mRes.metrics || [];
      state.sysMetrics = smRes.metrics || [];
      state.health = hRes || null;
      $("modeBadge").textContent = `LIVE · v${{BOOT.version}}`;
      await loadCurrentTabData();
    }}
    updateHealthBadge();
    state.runs.forEach((r, i) => colorFor(r.uid, i));
    if (!state.selectedLogRun && state.runs.length) state.selectedLogRun = state.runs[0].uid;
    updateProjectSelect();
    updateXAxisSelect();
    renderSidebar();
    renderMain();
  }}

  async function loadCurrentTabData() {{
    if (BOOT.static) return;
    if (state.tab === "charts" && state.metrics.length) {{
      const q = new URLSearchParams({{ x_axis: state.xAxis, max_points: "750" }});
      const res = await apiGet(`/api/series?${{q}}`);
      state.series = res.series || {{}};
    }} else if (state.tab === "system" && state.sysMetrics.length) {{
      const res = await apiGet("/api/system_series?max_points=500");
      state.sysSeries = res.series || {{}};
    }} else if (state.tab === "media") {{
      const res = await apiGet("/api/media");
      state.media = res.media || [];
    }} else if (state.tab === "sweep") {{
      const q = new URLSearchParams();
      if (state.sweepMetric) q.set("metric", state.sweepMetric);
      if (state.sweepAgg) q.set("agg", state.sweepAgg);
      state.sweep = await apiGet(`/api/sweep?${{q}}`);
      if (!state.sweepMetric && state.sweep && state.sweep.metric) state.sweepMetric = state.sweep.metric;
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
    const ptsStr = state.stats ? ` · ${{state.stats.scalar_points.toLocaleString()}} pts` : "";
    $("headerStats").textContent = `${{state.runs.length}} runs · ${{state.metrics.length}} metrics${{ptsStr}}`;
    const box = $("runList");
    if (!list.length) {{
      box.innerHTML = `<div class="empty">No matching runs</div>`;
      return;
    }}
    box.innerHTML = list.map((r, i) => {{
      const c = colorFor(r.uid, i);
      const isHidden = state.hidden.has(r.uid);
      const tagsHtml = (r.tags || []).slice(0, 3).map((t) => `<span class="tag-chip">${{esc(t)}}</span>`).join("");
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
          ${{tagsHtml ? `<div class="run-sub">${{tagsHtml}}</div>` : ""}}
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

  function getZoomFor(metric) {{
    return state.syncZoom ? state.globalZoom : (state.chartZooms.get(metric) || null);
  }}

  function setZoomFor(metric, range) {{
    if (state.syncZoom) {{
      state.globalZoom = range;
      renderMain();
      if (state.modalMetric) renderModalChart();
    }} else {{
      if (range) state.chartZooms.set(metric, range);
      else state.chartZooms.delete(metric);
      renderMain();
      if (state.modalMetric === metric) renderModalChart();
    }}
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
    _renderPlotToCtx(ctx, W, H, lines, opts, false);
    canvas._chartMeta = canvas._lastPlotMeta;
  }}

  function _renderPlotToCtx(ctx, W, H, lines, opts, exportMode) {{
    const pad = exportMode
      ? {{ l: 64, r: 22, t: 48, b: 44 }}
      : {{ l: 54, r: 14, t: 12, b: 26 }};
    const pw = W - pad.l - pad.r;
    const ph = H - pad.t - pad.b;

    const isLight = document.body.classList.contains("light");
    const bgColor = isLight ? "#ffffff" : "#141923";
    const gridColor = isLight ? "#e5e7eb" : "#242d3e";
    const axisColor = isLight ? "#64748b" : "#8b97ad";
    const textColor = isLight ? "#0f172a" : "#e6ecf7";
    const zoom = opts.zoom || null;

    if (exportMode) {{
      ctx.fillStyle = bgColor;
      ctx.fillRect(0, 0, W, H);
      ctx.fillStyle = textColor;
      ctx.font = "bold 14px monospace";
      ctx.textAlign = "left";
      ctx.fillText(opts.title, pad.l, 22);
      // Legend row
      let lx = pad.l;
      ctx.font = "11px sans-serif";
      for (const ln of lines.slice(0, 8)) {{
        ctx.fillStyle = ln.color;
        ctx.fillRect(lx, 30, 10, 3);
        ctx.fillStyle = axisColor;
        ctx.fillText(ln.label.slice(0, 22), lx + 14, 35);
        lx += Math.min(170, ctx.measureText(ln.label.slice(0, 22)).width + 26);
        if (lx > W - 80) break;
      }}
    }} else {{
      ctx.clearRect(0, 0, W, H);
    }}

    let xmin = Infinity, xmax = -Infinity, ymin = Infinity, ymax = -Infinity;
    const transformPts = (rawPts) => {{
      const out = [];
      for (const p of rawPts) {{
        const x = p[0];
        if (zoom && (x < zoom[0] || x > zoom[1])) continue;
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
        out.push([x, y, std, p[1]]);
      }}
      return out;
    }};

    const transformed = lines.map((ln) => ({{
      ...ln,
      pts: transformPts(ln.points),
      rawPts: ln.rawPoints ? transformPts(ln.rawPoints) : null,
    }})).filter((l) => l.pts.length > 0);

    if (!transformed.length) {{
      ctx.fillStyle = axisColor;
      ctx.font = "12px sans-serif";
      ctx.fillText("No plottable points in range", pad.l + 10, pad.t + ph / 2);
      if (ctx.canvas) ctx.canvas._lastPlotMeta = null;
      return;
    }}
    if (zoom) {{ xmin = zoom[0]; xmax = zoom[1]; }}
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

    // Clip plot area
    ctx.save();
    ctx.beginPath();
    ctx.rect(pad.l, pad.t, pw, ph);
    ctx.clip();

    // 1. Group shaded bands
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

    // 2. Dual-layer faint raw curves behind smoothed curves (authentic W&B look)
    for (const ln of transformed) {{
      if (ln.rawPts && ln.rawPts.length > 1) {{
        ctx.strokeStyle = ln.color + "38";
        ctx.lineWidth = 1.1;
        ctx.beginPath();
        ln.rawPts.forEach((p, idx) => {{
          const px = sx(p[0]), py = sy(p[1]);
          if (idx === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
        }});
        ctx.stroke();
      }}
    }}

    // 3. Main crisp curves
    for (const ln of transformed) {{
      ctx.strokeStyle = ln.color;
      ctx.lineWidth = exportMode ? 2.2 : 1.85;
      ctx.beginPath();
      ln.pts.forEach((p, idx) => {{
        const px = sx(p[0]), py = sy(p[1]);
        if (idx === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      }});
      ctx.stroke();
    }}

    // 4. Optional active drag selection highlight
    if (opts.dragRange) {{
      const [dx0, dx1] = opts.dragRange;
      ctx.fillStyle = "rgba(56, 189, 248, 0.16)";
      ctx.fillRect(Math.min(dx0, dx1), pad.t, Math.abs(dx1 - dx0), ph);
      ctx.strokeStyle = "#38bdf8";
      ctx.lineWidth = 1;
      ctx.strokeRect(Math.min(dx0, dx1), pad.t, Math.abs(dx1 - dx0), ph);
    }}

    // 5. Optional hover vertical crosshair + glowing point dots
    if (opts.hoverX !== undefined && opts.hoverX !== null) {{
      const hx = sx(opts.hoverX);
      ctx.strokeStyle = isLight ? "rgba(15,23,42,0.35)" : "rgba(226,232,240,0.38)";
      ctx.lineWidth = 1;
      ctx.setLineDash([4, 3]);
      ctx.beginPath(); ctx.moveTo(hx, pad.t); ctx.lineTo(hx, pad.t + ph); ctx.stroke();
      ctx.setLineDash([]);
      for (const ln of transformed) {{
        let best = null, bestDist = Infinity;
        for (const p of ln.pts) {{
          const d = Math.abs(p[0] - opts.hoverX);
          if (d < bestDist) {{ bestDist = d; best = p; }}
        }}
        if (best) {{
          ctx.fillStyle = ln.color;
          ctx.beginPath();
          ctx.arc(sx(best[0]), sy(best[1]), 3.8, 0, Math.PI * 2);
          ctx.fill();
          ctx.strokeStyle = bgColor;
          ctx.lineWidth = 1.4;
          ctx.stroke();
        }}
      }}
    }}
    ctx.restore();

    if (ctx.canvas) {{
      ctx.canvas._lastPlotMeta = {{ transformed, xmin, xmax, pad, pw, ph, sx, sy, title: opts.title, lines, opts }};
    }}
  }}

  function exportChartPng(metric, lines, logY) {{
    const c = document.createElement("canvas");
    const W = 960, H = 540, scale = 2;
    c.width = W * scale;
    c.height = H * scale;
    const ctx = c.getContext("2d");
    ctx.scale(scale, scale);
    _renderPlotToCtx(ctx, W, H, lines, {{ logY, title: `${{metric}} (x=${{state.xAxis}})`, zoom: getZoomFor(metric) }}, true);
    const a = document.createElement("a");
    a.download = metric.replace(/[^a-zA-Z0-9._-]+/g, "_") + ".png";
    a.href = c.toDataURL("image/png");
    a.click();
  }}

  function attachChartInteractions(canvas, metric, lines, logY, zoomPill) {{
    let dragging = false;
    let dragStartPx = 0;

    const redraw = (extra = {{}}) => {{
      drawChart(canvas, lines, {{ logY, title: metric, zoom: getZoomFor(metric), ...extra }});
    }};

    canvas.addEventListener("mousedown", (ev) => {{
      const m = canvas._chartMeta;
      if (!m || ev.button !== 0) return;
      const rect = canvas.getBoundingClientRect();
      const mx = ev.clientX - rect.left;
      if (mx >= m.pad.l && mx <= m.pad.l + m.pw) {{
        dragging = true;
        dragStartPx = mx;
      }}
    }});

    canvas.addEventListener("mousemove", (ev) => {{
      const m = canvas._chartMeta;
      if (!m) return;
      const rect = canvas.getBoundingClientRect();
      const mx = ev.clientX - rect.left;
      if (dragging) {{
        const clamped = Math.max(m.pad.l, Math.min(m.pad.l + m.pw, mx));
        redraw({{ dragRange: [dragStartPx, clamped] }});
        tooltip.style.display = "none";
        return;
      }}
      if (mx < m.pad.l || mx > m.pad.l + m.pw) {{
        tooltip.style.display = "none";
        redraw();
        return;
      }}
      const targetX = m.xmin + ((mx - m.pad.l) / m.pw) * (m.xmax - m.xmin);
      redraw({{ hoverX: targetX }});
      const rows = [];
      for (const ln of m.transformed) {{
        let best = null, bestDist = Infinity;
        for (const p of ln.pts) {{
          const d = Math.abs(p[0] - targetX);
          if (d < bestDist) {{ bestDist = d; best = p; }}
        }}
        if (best) {{
          const stdStr = best[2] > 0 ? ` ± ${{fmtNum(best[2])}}` : "";
          rows.push(`<div style="display:flex;gap:10px;justify-content:space-between"><span style="color:${{ln.color}}">● ${{esc(ln.label)}}</span><span>${{fmtNum(best[3])}}${{stdStr}} @ ${{fmtNum(best[0])}}</span></div>`);
        }}
      }}
      if (rows.length) {{
        tooltip.innerHTML = `<div style="font-weight:700;margin-bottom:4px">${{esc(metric)}}</div>` + rows.join("");
        tooltip.style.display = "block";
        tooltip.style.left = Math.min(window.innerWidth - 380, ev.clientX + 14) + "px";
        tooltip.style.top = Math.min(window.innerHeight - 190, ev.clientY + 14) + "px";
      }}
    }});

    const finishDrag = (ev) => {{
      if (!dragging) return;
      dragging = false;
      const m = canvas._chartMeta;
      if (!m) return;
      const rect = canvas.getBoundingClientRect();
      const endPx = Math.max(m.pad.l, Math.min(m.pad.l + m.pw, ev.clientX - rect.left));
      if (Math.abs(endPx - dragStartPx) > 10) {{
        const x0 = m.xmin + ((Math.min(dragStartPx, endPx) - m.pad.l) / m.pw) * (m.xmax - m.xmin);
        const x1 = m.xmin + ((Math.max(dragStartPx, endPx) - m.pad.l) / m.pw) * (m.xmax - m.xmin);
        setZoomFor(metric, [x0, x1]);
      }} else {{
        redraw();
      }}
    }};

    canvas.addEventListener("mouseup", finishDrag);
    canvas.addEventListener("mouseleave", () => {{
      if (dragging) {{ dragging = false; }}
      tooltip.style.display = "none";
      redraw();
    }});
    canvas.addEventListener("dblclick", () => setZoomFor(metric, null));
    if (zoomPill) {{
      zoomPill.style.display = getZoomFor(metric) ? "block" : "none";
      zoomPill.onclick = () => setZoomFor(metric, null);
    }}
  }}

  function buildLinesForMetric(metric, seriesMap, runs) {{
    const perRun = seriesMap[metric] || {{}};
    if (!state.groupMean) {{
      return runs
        .filter((r) => perRun[r.uid] && perRun[r.uid].length)
        .map((r) => {{
          const raw = perRun[r.uid];
          const smoothed = state.smooth > 0 ? emaSmooth(raw, state.smooth) : raw;
          return {{
            label: r.name,
            color: state.colorMap.get(r.uid) || PALETTE[0],
            points: smoothed,
            rawPoints: state.smooth > 0 ? raw : null,
            band: false,
          }};
        }});
    }}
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
      lines.push({{ label: `${{gname}} (n=${{gobj.runs.length}})`, color: gobj.color, points: agg, rawPoints: null, band: true }});
    }}
    return lines;
  }}

  function openModal(metric) {{
    state.modalMetric = metric;
    $("chartModal").classList.add("open");
    renderModalChart();
  }}

  function renderModalChart() {{
    const m = state.modalMetric;
    if (!m) return;
    const seriesMap = state.tab === "system" ? state.sysSeries : state.series;
    const lines = buildLinesForMetric(m, seriesMap, visibleRuns());
    $("modalTitle").textContent = `${{m}}  (x=${{state.xAxis}})`;
    const canvas = $("modalCanvas");
    const clone = canvas.cloneNode(true);
    canvas.parentNode.replaceChild(clone, canvas);
    const pill = $("modalZoomPill");
    attachChartInteractions(clone, m, lines, state.logY, pill);
    requestAnimationFrame(() => drawChart(clone, lines, {{ logY: state.logY, title: m, zoom: getZoomFor(m) }}));
    $("modalPngBtn").onclick = () => exportChartPng(m, lines, state.logY);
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
      hdr.innerHTML = `<span>${{esc(sec)}} (${{ms.length}})</span>`;
      content.appendChild(hdr);

      const grid = document.createElement("div");
      grid.className = "chart-grid";
      grid.style.setProperty("--cols", String(state.cols));
      content.appendChild(grid);

      for (const m of ms) {{
        const lines = buildLinesForMetric(m, seriesMap, runs);
        if (!lines.length) continue;
        const card = document.createElement("div");
        card.className = "card";
        const latest = lines.map((l) => l.points[l.points.length - 1][1]);
        const statTxt = `${{fmtNum(Math.min(...latest))}} .. ${{fmtNum(Math.max(...latest))}}`;
        card.innerHTML = `
          <div class="card-hdr">
            <span class="card-title">${{esc(m)}}</span>
            <div class="card-actions">
              <span class="card-stat">${{esc(statTxt)}}</span>
              <button class="icon-btn png-btn" title="Export chart PNG">↓PNG</button>
              <button class="icon-btn exp-btn" title="Expand fullscreen">⤢</button>
            </div>
          </div>
          <div class="canvas-wrap"><canvas></canvas><span class="zoom-pill">Reset Zoom</span></div>`;
        grid.appendChild(card);
        const canvas = card.querySelector("canvas");
        const pill = card.querySelector(".zoom-pill");
        card.querySelector(".png-btn").addEventListener("click", () => exportChartPng(m, lines, state.logY));
        card.querySelector(".exp-btn").addEventListener("click", () => openModal(m));
        attachChartInteractions(canvas, m, lines, state.logY, pill);
        requestAnimationFrame(() => drawChart(canvas, lines, {{ logY: state.logY, title: m, zoom: getZoomFor(m) }}));
      }}
    }}
  }}

  function renderMedia() {{
    const runs = new Map(visibleRuns().map((r) => [r.uid, r]));
    const allItems = state.media.filter((m) => runs.has(m.run_uid));
    const content = $("content");
    if (!allItems.length) {{
      content.innerHTML = `<div class="empty">No images, videos, audio, or tables found in visible runs.</div>`;
      return;
    }}
    const keys = [...new Set(allItems.map((m) => m.key))].sort();
    const items = state.mediaKeyFilter ? allItems.filter((m) => m.key === state.mediaKeyFilter) : allItems;

    const filterBar = `<div style="margin-bottom:12px;display:flex;gap:10px;align-items:center">
      <label>Media key: <select id="mediaKeySel">
        <option value="">All keys (${{keys.length}})</option>
        ${{keys.map((k) => `<option value="${{esc(k)}}" ${{k === state.mediaKeyFilter ? "selected" : ""}}>${{esc(k)}}</option>`).join("")}}
      </select></label>
      <span style="color:var(--muted);font-size:12px">${{items.length}} items</span>
    </div>`;

    content.innerHTML = filterBar + `<div class="media-grid">` + items.map((m) => {{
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
        const rows = (m.table_data.data || []).slice(0, 10);
        body = `<div style="overflow:auto;max-height:210px"><table><thead><tr>${{cols.map((c) => `<th>${{esc(c)}}</th>`).join("")}}</tr></thead><tbody>${{rows.map((rw) => `<tr>${{rw.map((v) => `<td>${{esc(v)}}</td>`).join("")}}</tr>`).join("")}}</tbody></table></div>`;
      }} else {{
        body = `<a href="${{src}}" target="_blank" style="color:var(--accent2)">Open ${{esc(m.rel_path)}}</a>`;
      }}
      const dim = m.width && m.height ? ` · ${{m.width}}×${{m.height}}` : "";
      return `<div class="card media-card">
        <div class="card-hdr"><span class="card-title">${{esc(m.key)}}</span><span class="card-stat">step ${{m.step}}${{dim}}</span></div>
        <div style="font-size:11px;color:var(--muted)">${{esc(r.name)}}${{m.caption ? " · " + esc(m.caption) : ""}}</div>
        ${{body}}
      </div>`;
    }}).join("") + `</div>`;

    $("mediaKeySel").addEventListener("change", (e) => {{
      state.mediaKeyFilter = e.target.value;
      renderMedia();
    }});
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

    const sumRows = sumKeys.map((k) => {{
      const nums = runs.map((r) => (typeof (r.summary || {{}})[k] === "number" ? (r.summary || {{}})[k] : null));
      const finite = nums.filter((v) => v !== null && Number.isFinite(v));
      let bestVal = null;
      if (finite.length > 1) {{
        if (LOWER_IS_BETTER.test(k)) bestVal = Math.min(...finite);
        else if (HIGHER_IS_BETTER.test(k)) bestVal = Math.max(...finite);
      }}
      return `<tr><td>${{esc(k)}}</td>${{runs.map((r, idx) => {{
        const v = (r.summary || {{}})[k];
        const isBest = bestVal !== null && nums[idx] === bestVal;
        return `<td class="${{isBest ? "best-cell" : ""}}">${{esc(fmtNum(v))}}</td>`;
      }}).join("")}}</tr>`;
    }}).join("");

    content.innerHTML = `
      <div style="margin-bottom:10px;display:flex;align-items:center;gap:14px">
        <label style="display:inline-flex;align-items:center;gap:6px"><input type="checkbox" id="diffOnlyChk" ${{state.diffOnly ? "checked" : ""}} /> Show differing config keys only</label>
        <span style="color:var(--muted);font-size:11px">Green cells highlight best loss (min) / acc-score (max) across selected runs.</span>
      </div>
      <div class="section-hdr"><span>Hyperparameters / Config (${{cfgKeys.length}} keys)</span></div>
      <div style="overflow:auto;margin-bottom:18px"><table>
        <thead><tr><th>Key</th>${{runs.map((r) => `<th><span style="color:${{state.colorMap.get(r.uid)}}">●</span> ${{esc(r.name)}}</th>`).join("")}}</tr></thead>
        <tbody>${{cfgRows || '<tr><td colspan="99" style="color:var(--muted)">All config keys are identical across selected runs.</td></tr>'}}</tbody>
      </table></div>
      <div class="section-hdr"><span>Summary Metrics (${{sumKeys.length}} keys)</span></div>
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

  function updateHealthBadge() {{
    const btn = $("healthTabBtn");
    if (!btn) return;
    const h = state.health;
    if (!h) {{ btn.textContent = "Health"; btn.style.color = ""; return; }}
    const total = (h.errors || 0) + (h.warnings || 0);
    if (total === 0) {{
      btn.textContent = "Health ✓";
      btn.style.color = "";
    }} else {{
      btn.textContent = `Health (${{total}})`;
      btn.style.color = (h.errors || 0) > 0 ? "var(--err)" : "var(--warn)";
    }}
  }}

  function renderHealth() {{
    const el = $("content");
    const h = state.health;
    if (!h) {{ el.innerHTML = `<div class="empty">Health check data not loaded yet.</div>`; return; }}
    const findings = h.findings || [];
    if (!findings.length) {{
      el.innerHTML = `<div class="card" style="padding:18px"><div style="color:var(--ok);font-weight:700;font-size:14px">All ${{h.runs_checked || 0}} run(s) look healthy</div><div style="color:var(--muted);margin-top:6px">No NaN/Inf non-finite metrics, non-zero exit crashes, zero-step stalls, loss spikes, or .wandb parse warnings detected.</div></div>`;
      return;
    }}
    const rows = findings.map((f) => {{
      const col = f.severity === "ERROR" ? "var(--err)" : "var(--warn)";
      return `<tr><td style="color:${{col}};font-weight:700">${{esc(f.severity)}}</td><td><code>${{esc(f.code)}}</code></td><td>${{esc(f.run_name)}} <span style="color:var(--muted)">(${{esc(f.run_id)}})</span></td><td><code>${{esc(f.metric || "-")}}</code></td><td>${{esc(String(f.step))}}</td><td>${{esc(f.message)}}</td></tr>`;
    }}).join("");
    el.innerHTML = `<div class="card" style="padding:14px"><div style="margin-bottom:10px;font-weight:600">${{h.runs_checked || 0}} run(s) checked · <span style="color:var(--err)">${{h.errors || 0}} error(s)</span> · <span style="color:var(--warn)">${{h.warnings || 0}} warning(s)</span></div><div style="overflow:auto"><table class="tbl"><thead><tr><th>Severity</th><th>Code</th><th>Run</th><th>Metric</th><th>Step</th><th>Detail</th></tr></thead><tbody>${{rows}}</tbody></table></div></div>`;
  }}

  function renderSweep() {{
    const el = $("content");
    const sw = state.sweep;
    if (!sw) {{ el.innerHTML = `<div class="empty">Sweep importance data not loaded yet.</div>`; return; }}
    const avail = sw.available_metrics || state.metrics || [];
    const curMetric = state.sweepMetric || sw.metric || "";
    const controls = BOOT.static ? `<div style="margin-bottom:10px;color:var(--muted);font-size:12px">Target: <code>${{esc(sw.metric)}}</code> (goal=${{esc(sw.goal)}}, agg=${{esc(sw.agg)}}, n=${{sw.matched_runs}})</div>` : `
      <div style="margin-bottom:12px;display:flex;gap:10px;align-items:center;flex-wrap:wrap">
        <label>Target metric: <select id="sweepMetricSel">
          ${{avail.map((m) => `<option value="${{esc(m)}}" ${{m === curMetric ? "selected" : ""}}>${{esc(m)}}</option>`).join("")}}
        </select></label>
        <label>Agg: <select id="sweepAggSel">
          ${{["last", "best", "min", "max"].map((a) => `<option value="${{a}}" ${{a === state.sweepAgg ? "selected" : ""}}>${{a}}</option>`).join("")}}
        </select></label>
        <span style="color:var(--muted);font-size:12px">goal=${{esc(sw.goal)}} · ${{sw.matched_runs}}/${{sw.total_runs}} runs</span>
      </div>`;
    const params = sw.parameters || [];
    const paramRows = params.map((p) => {{
      const pct = Math.max(2, Math.min(100, Math.round((p.importance || 0) * 100)));
      const stat = p.kind === "numeric" && p.spearman !== null
        ? `ρ=${{p.spearman >= 0 ? "+" : ""}}${{p.spearman.toFixed(3)}} · r=${{p.pearson !== null ? (p.pearson >= 0 ? "+" : "") + p.pearson.toFixed(3) : "-"}}`
        : (p.eta_sq !== null ? `η²=${{p.eta_sq.toFixed(3)}} (${{p.distinct_values}} grp)` : "-");
      return `<tr>
        <td><code>${{esc(p.key)}}</code></td>
        <td>${{esc(p.kind)}}</td>
        <td style="min-width:150px"><div style="display:flex;align-items:center;gap:8px"><div style="flex:1;height:8px;background:var(--panel2);border-radius:4px;overflow:hidden"><div style="width:${{pct}}%;height:100%;background:var(--accent)"></div></div><span>${{(p.importance || 0).toFixed(3)}}</span></div></td>
        <td><code>${{esc(stat)}}</code></td>
        <td>${{esc(p.direction)}}</td>
        <td><code>${{esc(fmtNum(p.best_value))}}</code></td>
      </tr>`;
    }}).join("");
    const topRows = (sw.best_runs || []).slice(0, 8).map((r, i) => `<tr><td>#${{i+1}}</td><td>${{esc(r.name)}}</td><td><code>${{esc(fmtNum(r.value))}}</code></td><td>${{r.steps}}</td><td>${{esc(r.state)}}</td></tr>`).join("");
    el.innerHTML = controls + `
      <div class="section-hdr"><span>Hyperparameter Importance (${{params.length}} varying keys)</span></div>
      <div style="overflow:auto;margin-bottom:18px"><table>
        <thead><tr><th>Parameter</th><th>Kind</th><th>Importance</th><th>Statistic</th><th>Direction</th><th>Best Observed</th></tr></thead>
        <tbody>${{paramRows || '<tr><td colspan="6" style="color:var(--muted)">Need ≥2 runs with varying hyperparameters to compute importance.</td></tr>'}}</tbody>
      </table></div>
      <div class="section-hdr"><span>Top Runs by ${{esc(sw.metric || "metric")}} (${{esc(sw.agg)}})</span></div>
      <div style="overflow:auto"><table>
        <thead><tr><th>Rank</th><th>Run</th><th>${{esc(sw.metric || "Value")}}</th><th>Steps</th><th>State</th></tr></thead>
        <tbody>${{topRows || '<tr><td colspan="5" style="color:var(--muted)">No scored runs.</td></tr>'}}</tbody>
      </table></div>`;
    const mSel = $("sweepMetricSel");
    if (mSel) mSel.addEventListener("change", async (e) => {{ state.sweepMetric = e.target.value; await loadCurrentTabData(); renderSweep(); }});
    const aSel = $("sweepAggSel");
    if (aSel) aSel.addEventListener("change", async (e) => {{ state.sweepAgg = e.target.value; await loadCurrentTabData(); renderSweep(); }});
  }}

  function renderMain() {{
    $("chartToolbar").style.display = (state.tab === "charts" || state.tab === "system") ? "flex" : "none";
    if (state.tab === "charts") renderChartsPanel(state.metrics, state.series);
    else if (state.tab === "system") renderChartsPanel(state.sysMetrics, state.sysSeries);
    else if (state.tab === "media") renderMedia();
    else if (state.tab === "config") renderConfigAndSummary();
    else if (state.tab === "sweep") renderSweep();
    else if (state.tab === "health") renderHealth();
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
  $("xAxisSel").addEventListener("change", async (e) => {{
    state.xAxis = e.target.value;
    state.globalZoom = null;
    state.chartZooms.clear();
    await loadCurrentTabData();
    renderMain();
  }});
  $("smoothRange").addEventListener("input", (e) => {{ state.smooth = parseFloat(e.target.value); $("smoothVal").textContent = state.smooth.toFixed(2); renderMain(); }});
  $("logScaleChk").addEventListener("change", (e) => {{ state.logY = e.target.checked; renderMain(); }});
  $("groupMeanChk").addEventListener("change", (e) => {{ state.groupMean = e.target.checked; renderMain(); }});
  $("syncZoomChk").addEventListener("change", (e) => {{ state.syncZoom = e.target.checked; renderMain(); }});
  $("colsSel").addEventListener("change", (e) => {{ state.cols = parseInt(e.target.value, 10) || 2; renderMain(); }});
  $("themeBtn").addEventListener("click", () => {{ document.body.classList.toggle("light"); renderMain(); }});
  $("refreshBtn").addEventListener("click", () => loadAll(true));
  $("exportBtn").addEventListener("click", () => {{ window.location.href = "/api/export.html"; }});
  $("modalCloseBtn").addEventListener("click", () => {{ $("chartModal").classList.remove("open"); state.modalMetric = null; }});
  $("chartModal").addEventListener("click", (e) => {{ if (e.target === $("chartModal")) {{ $("chartModal").classList.remove("open"); state.modalMetric = null; }} }});
  window.addEventListener("resize", () => {{
    if (state.tab === "charts" || state.tab === "system") renderMain();
    if (state.modalMetric) renderModalChart();
  }});
  window.addEventListener("keydown", (e) => {{
    if (e.key === "/" && document.activeElement.tagName !== "INPUT") {{
      e.preventDefault();
      $("metricSearch").focus();
    }} else if (e.key === "Escape") {{
      if (state.modalMetric) {{
        $("chartModal").classList.remove("open");
        state.modalMetric = null;
      }} else if (state.globalZoom || state.chartZooms.size) {{
        state.globalZoom = null;
        state.chartZooms.clear();
        renderMain();
      }}
    }}
  }});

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
