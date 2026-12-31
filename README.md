# `wblens` — Zero-Dependency Offline `.wandb` Dashboard & Migration Bridge

[中文文档](README_ZH.md)

**Keep `import wandb` untouched. Just set `WANDB_MODE=offline` — and view, zoom, diff, share, or migrate every run locally with zero Docker, zero cloud account, and zero third-party Python dependencies.**

![wblens Interactive Charts Dashboard](docs/dashboard-charts.png)

---

## Why `wblens`?

Whether you are on an air-gapped HPC cluster, behind regional API blocks (`api.wandb.ai` HTTP 403), or simply want fast local experiment inspection without spinning up Postgres + Redis + ClickHouse + MinIO:

- Upstream training repositories (`transformers`, `LLaMA-Factory`, `verl`, `lerobot`, etc.) already emit rich `.wandb` binary logs whenever `export WANDB_MODE=offline` is set — **zero code changes required**.
- Modern `wandb` (`0.20–0.32+`) stores configs, summaries, scalar histories, system telemetry, flattened media metadata, and stdout inside binary `.wandb` LevelDB/Protobuf files rather than plain JSON/YAML files.
- `wblens` parses `.wandb` files natively in **pure Python 3.10+ standard library** (`dependencies = []`), indexes them incrementally in SQLite with **LTTB server-side downsampling**, serves a fast W&B-inspired local dashboard, exports **single-file interactive HTML reports**, and converts runs to **native TensorBoard (`tfevents`), CSV, JSONL, Trackio, or SwanLab**.

---

## QuickStart (<= 3 steps)

### 1. Run your existing training script offline (zero code changes)
```bash
export WANDB_MODE=offline
python train.py
```

### 2. Launch the local live dashboard (or compare two runs over SSH)
```bash
# Live local dashboard with persistent SQLite cache for instant restarts
uvx wblens watch ./wandb --cache auto

# Or rank runs over SSH with Unicode sparklines / export a Markdown leaderboard
uvx wblens summary ./wandb --sort-by eval/loss
uvx wblens summary ./wandb --sort-by eval/loss --markdown

# Rank hyperparameter importance (Spearman/Pearson & categorical eta^2) across offline sweeps
uvx wblens sweep ./wandb --metric eval/loss --markdown

# Aggregate multi-seed ablations (mean ± std, 95% CI, Markdown or paper-ready LaTeX booktabs)
uvx wblens group ./wandb --by scheduler --sort-by eval/loss --latex

# Auto-detect NaN/Inf values, crashes, zero-step runs, and loss spikes (CI-ready)
uvx wblens check ./wandb --strict --filter scheduler=cosine

# Or compare two runs directly in the terminal (config diff + metric deltas, --markdown supported)
uvx wblens diff baseline-lr3e4 cosine-warmup-s1 --path ./wandb --markdown
```
Open `http://127.0.0.1:8765` (add `--allow-lan` to share over your lab LAN). Live runs auto-refresh incrementally as new records are appended to `.wandb`.

### 3. Share a single-file report or migrate to another tracker
```bash
# Single self-contained interactive HTML file (send to colleagues/advisors, zero server needed)
uvx wblens export ./wandb -o report.html

# Convert directly to native TensorBoard tfevents (verified with official TensorBoard, 0 TF install!)
uvx wblens convert ./wandb --to tensorboard -o ./tb_logs

# Or export to CSV / JSONL / Trackio / SwanLab migration bundles
uvx wblens convert ./wandb --to csv -o ./csv_out
uvx wblens convert ./wandb --to trackio -o ./trackio_migration
uvx wblens convert ./wandb --to swanlab -o ./swanlab_migration
```

No `.wandb` files handy? Generate 4 realistic offline runs in 1 second:
```bash
uvx wblens demo -o /tmp/wblens-demo
uvx wblens watch /tmp/wblens-demo/wandb
```

---

## Config Diff & Best-Metric Highlighting

![wblens Config Diff and Summary Table](docs/dashboard-diff.png)

---

## Verified Real-World Benchmarks (Tier-1 Empirical)

Measured on a standard workstation using pure Python stdlib (`dependencies = []`):

| Benchmark | Measured Result |
| :--- | :--- |
| **Live `wandb 0.32.0` compatibility** (2,500 steps + `wandb.Image` + `wandb.Table` + 37 system telemetry metrics + stdout) | **0 warnings**, `89.0 ms` scan+index, clean media reassembly (no `.ncols`/`.size` chart pollution) |
| **50,000-step scale test** (`6.2 MiB` `.wandb`, **200,000 scalar points**) | Cold parse+index **`878 ms`** · LTTB 200k→3k **`230.7 ms`** · Warm `--cache auto` restart **`14.5 ms`** |
| **Native TensorBoard `tfevents` export** (5,000 scalar events, 0 TF deps) | **`28.6 ms`**, verified loadable by official `tensorboard` `EventAccumulator` |
| **Single-file interactive HTML report** (`97.4 KiB`, strict CSP, 0 CDN) | **`6.2 ms`**, verified 0 console/page errors & 0 external requests in Chromium |
| **Live `wandb 0.32.0` anomaly check** (`float('nan')`, `float('inf')`, 12× loss spike, `exit_code=1`) | **100% detected** (`NON_FINITE`, `LOSS_SPIKE`, `CRASHED`) in `wblens check`, `/api/check`, and Web UI **Health** tab |
| **Hyperparameter Sweep Importance (`wblens sweep`)** (10 runs × 5k steps = 200k pts, + live `wandb 0.32.0` 6-run sweep) | Cold scan **`826 ms`** · Spearman/$\eta^2$ **`70.8 ms`** · Warm `--cache auto` **`83.9 ms`** · `92.4 MiB` MaxRSS · **0 warnings** |

---

## Core Features

- **Zero-Dependency `.wandb` Binary Parser**: Pure-Python IEEE CRC32 (`zlib.crc32`) verification, 32 KiB LevelDB multi-block (`FIRST/MIDDLE/LAST`) reassembly, fast-path protobuf decoding, modern `wandb 0.20–0.32+` flattened media reassembly (`<key>._type`/`path`/`caption`/`width`/`height`), `AlertRecord`, and legacy `files/config.yaml` fallback.
- **Incremental Live Tailing & Persistent Cache**: Tracks safe byte offsets per `.wandb` file so active runs stream cleanly without re-reading from byte 0; deduplicates `wandb/latest-run` symlinks; prunes deleted runs; optional `--cache auto` SQLite cache cuts restarts to `~15 ms`.
- **Interactive W&B-Inspired Web UI**:
  - **Dual-layer EMA smoothing** (faint raw curve behind crisp smoothed line)
  - **Drag-to-zoom**, double-click reset, and **Sync Zoom** across all charts
  - Live vertical **crosshair guide line + point markers** + floating tooltip
  - One-click high-DPI **`↓PNG`** chart export and **`⤢`** fullscreen modal
  - **Custom X-axis** (`step`, `runtime`, `timestamp`, or any logged scalar metric like `optim/tokens_M`)
  - **Group Mean ± Std** shaded bands, linear/log Y-axis, `1 / 2 / 3` column grid, keyboard shortcuts (`/` regex search, `Esc` reset/close)
  - **System Telemetry**, **Media Gallery** (grouped by key with captions & tables), **Config Diff + Best-Value Summary Table**, and **Logs** viewer
- **Strict Offline Security**: Strict Content-Security-Policy, zero external CDNs or telemetry, XSS-safe JSON `<script>` escaping, and path-traversal-proof media serving.

---

## Comparison

| Tool | Code Changes Needed? | Self-Host Footprint | Multi-Run Browser UI | Single-File HTML Report | Native `.wandb` Migration |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **`wblens`** | **None (`WANDB_MODE=offline`)** | **0 deps (1 CLI command)** | **Yes (Zoom + Smooth + PNG + Media + Diff)** | **Yes** | **TensorBoard / CSV / JSONL / Trackio / SwanLab** |
| `wandb leet` | None | Requires `wandb` | Terminal TUI only | No | No |
| `Trackio` | Yes (`import trackio as wandb`) | Python + Gradio + SQLite | Yes | Static HF Space | No `.wandb` reader |
| `SwanLab` | Yes (`swanlab` SDK / callback) | Docker (PG+Redis+CH+MinIO) for server | Yes (team features Enterprise-only) | No | Partial |
| `MLflow` | Yes (`mlflow` SDK) | Server + DB | Yes (utilitarian UI) | No | No |

---

## CLI Reference

```bash
wblens watch [PATH] [--host 127.0.0.1] [--allow-lan] [--port 8765] [--interval 3] [--cache auto] [--open]
wblens ls [PATH] [--project P] [--group G] [--filter K=V] [--cache auto] [--json]
wblens summary [PATH] [--sort-by METRIC] [--filter K=V] [--markdown] [--cache auto] [--json]
wblens sweep [PATH] [--metric M] [--goal min|max] [--agg last|best|min|max] [--filter K=V] [--markdown] [--json]
wblens group [PATH] [--by group|project|CONFIG_KEY] [--agg last|best|min|max] [--sort-by M] [--markdown] [--latex] [--json]
wblens check [PATH] [--spike-factor 5.0] [--filter K=V] [--strict] [--fail-on-warn] [--json]
wblens inspect <PATH_OR_RUN_ID> [--tail 40] [--json]
wblens diff <RUN_A> <RUN_B> [--path .] [--markdown] [--cache auto] [--json]
wblens export [PATH] -o report.html [--runs a,b] [--metrics REGEX] [--max-points 800] [--no-media]
wblens convert [PATH] --to {tensorboard,csv,jsonl,trackio,swanlab} -o OUT_DIR [--runs a,b] [--metrics REGEX]
wblens demo [-o ./wblens-demo] [--steps 200]
```

## License

MIT License — see [LICENSE](LICENSE).
