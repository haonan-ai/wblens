# `wblens` — Zero-Dependency Offline `.wandb` Dashboard & Migration Bridge

[中文文档](README_ZH.md)

**Keep `import wandb` untouched. Just set `WANDB_MODE=offline` — and view, compare, share, or migrate every run locally with zero Docker, zero cloud account, and zero third-party Python dependencies.**

---

## Why `wblens`?

Whether you are on an air-gapped HPC cluster, behind regional API blocks (`api.wandb.ai` HTTP 403), or simply want fast local experiment inspection without spinning up Postgres + Redis + ClickHouse + MinIO:

- Upstream training repositories (`transformers`, `LLaMA-Factory`, `verl`, `lerobot`, etc.) already emit rich `.wandb` binary logs whenever `export WANDB_MODE=offline` is set — **no code changes required**.
- Modern `wandb` stores configs, summaries, scalar histories, system telemetry, and stdout inside binary `.wandb` LevelDB/Protobuf transaction logs rather than plain JSON files.
- `wblens` parses `.wandb` files directly in **pure Python 3.10+ standard library** (`dependencies = []`), indexes them incrementally in SQLite with **LTTB server-side downsampling**, serves a sleek local browser dashboard, exports **single-file interactive HTML reports**, and converts runs to **TensorBoard (`tfevents`), CSV, JSONL, Trackio, or SwanLab**.

---

## QuickStart (<= 3 steps)

### 1. Run your existing training script offline (zero code changes)
```bash
export WANDB_MODE=offline
python train.py
```

### 2. Launch the local live dashboard
```bash
uvx wblens watch ./wandb
# or: pip install wblens && wblens watch ./wandb
```
Open `http://127.0.0.1:8765` — live runs auto-refresh incrementally as new records are appended to `.wandb`.

### 3. Share a single-file report or migrate to another tracker
```bash
# Single self-contained interactive HTML file (send to colleagues/advisors, zero server needed)
uvx wblens export ./wandb -o report.html

# Convert directly to native TensorBoard tfevents (zero TensorFlow install needed!)
uvx wblens convert ./wandb --to tensorboard -o ./tb_logs

# Or export to CSV / JSONL / Trackio / SwanLab migration bundles
uvx wblens convert ./wandb --to csv -o ./csv_out
uvx wblens convert ./wandb --to trackio -o ./trackio_migration
uvx wblens convert ./wandb --to swanlab -o ./swanlab_migration
```

Want to try it without any existing `.wandb` runs?
```bash
uvx wblens demo -o /tmp/wblens-demo
uvx wblens watch /tmp/wblens-demo/wandb
```

---

## Core Features

- **Zero-Dependency `.wandb` Binary Parser**: Pure-Python IEEE CRC32 (`zlib.crc32`) verification, 32 KiB LevelDB block framing (including multi-block `FIRST/MIDDLE/LAST` reassembly), and `wandb_internal.proto` wire decoding — verified against live `wandb 0.32.0` offline runs (`89 ms` for 2,500 steps / 5,000+ scalar points, 0 warnings).
- **Incremental Live Tailing**: Tracks safe byte offsets per `.wandb` file so active training runs update cleanly without re-reading from byte 0 or crashing on half-written EOF records. Automatically deduplicates `wandb/latest-run` symlinks.
- **Fast W&B-Inspired Local Web UI**:
  - Multi-run HTML5 Canvas charts with server-side **LTTB downsampling** (smooth even at 100k+ steps)
  - EMA smoothing slider, linear/log Y-axis, `step` / `runtime` / `timestamp` X-axis, regex metric filtering, and **Group Mean ± Std** shaded bands
  - **System Telemetry** tab (`system.gpu.*`, CPU, RAM from `StatsRecord`)
  - **Media Gallery** (images, video, audio, and `.table.json` tables)
  - **Config & Summary Diff** table (highlight differing hyperparameters only)
  - **Logs** viewer (`OutputRecord` / `OutputRawRecord` + `files/output.log` fallback)
- **Strict Offline Security**: Enforces strict Content-Security-Policy (`default-src 'self'`), zero external CDNs or telemetry, XSS-safe JSON `<script>` escaping, and path-traversal-proof media serving.
- **Zero-Dependency Migration Exporters**: Built-in TFRecord + TensorFlow `Event` protobuf writer produces native `events.out.tfevents.*` files without installing TensorFlow or TensorBoard.

---

## Comparison

| Tool | Code Changes Needed? | Self-Host Footprint | Multi-Run Browser UI | Single-File HTML Report | Native `.wandb` Migration |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **`wblens`** | **None (`WANDB_MODE=offline`)** | **0 deps (1 CLI command)** | **Yes (Canvas + Media + Diff)** | **Yes** | **TensorBoard / CSV / JSONL / Trackio / SwanLab** |
| `wandb leet` | None | Requires `wandb` | Terminal TUI only | No | No |
| `Trackio` | Yes (`import trackio as wandb`) | Python + Gradio + SQLite | Yes | Static HF Space | No `.wandb` reader |
| `SwanLab` | Yes (`swanlab` SDK / callback) | Docker (PG+Redis+CH+MinIO) for server | Yes (team features Enterprise-only) | No | Partial |
| `MLflow` | Yes (`mlflow` SDK) | Server + DB | Yes (utilitarian UI) | No | No |

---

## CLI Reference

```bash
wblens watch [PATH] [--host 127.0.0.1] [--port 8765] [--interval 3] [--open]
wblens ls [PATH] [--project P] [--group G] [--json]
wblens inspect <PATH_OR_RUN_ID> [--tail 40] [--json]
wblens export [PATH] -o report.html [--runs a,b] [--metrics REGEX] [--max-points 800] [--no-media]
wblens convert [PATH] --to {tensorboard,csv,jsonl,trackio,swanlab} -o OUT_DIR [--runs a,b] [--metrics REGEX]
wblens demo [-o ./wblens-demo] [--steps 200]
```

## License

MIT License — see [LICENSE](LICENSE).
