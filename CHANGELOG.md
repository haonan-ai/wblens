# Changelog

All notable changes to `wblens` will be documented in this file.

## [0.2.0] - 2026-12-29

### Added
- **Modern `wandb 0.20–0.32+` Flattened Media Reassembly**: Automatically reconstructs `<key>._type` / `path` / `caption` / `width` / `height` media records from `nested_key` HistoryItems (`wandb.Image`, `wandb.Table`, video, audio) and strips internal `.size`/`.ncols`/`.nrows`/`.width`/`.height` metadata so scalar charts stay clean.
- **`wblens diff <runA> <runB>` CLI & `/api/diff` endpoint**: Instant SSH-friendly terminal diff of hyperparameters and final scalar metrics with delta and `%` change.
- **Persistent SQLite Index Cache (`--cache auto|PATH`)**: Instant warm restarts on multi-GB `wandb/` directories with automatic schema versioning and deleted-run pruning.
- **Custom X-Axis Metric Plotting**: Plot any scalar metric against `step`, `runtime`, `timestamp`, or any other logged metric (e.g., `optim/tokens_M`, `epoch`).
- **Interactive Dashboard Upgrades**:
  - Dual-layer W&B-style EMA smoothing (faint raw curve behind crisp smoothed line)
  - Horizontal drag-to-zoom, double-click reset, and Sync Zoom across all charts
  - Live vertical crosshair guide line + glowing point dots on Canvas hover
  - One-click high-DPI `↓PNG` chart export and `⤢` fullscreen expand modal
  - Summary table automatic best-value green highlighting (min loss / max acc)
  - Grid column selector (`1 / 2 / 3 cols`), keyboard shortcuts (`/` search, `Esc` reset/close), `--allow-lan` LAN sharing, and legacy `files/config.yaml` + `AlertRecord` support.

### Improved
- Fast-path 1-byte varint & numeric JSON parsing in `proto.py` plus SQLite memory pragmas for high-throughput indexing.

## [0.1.0] - 2026-12-29

### Added
- Pure-Python zero-dependency `.wandb` binary LevelDB + Protobuf parser (`proto.py`, `datastore.py`) with IEEE CRC32 verification, >32 KiB multi-block fragment reassembly, and incremental byte-offset tailing for live training runs.
- SQLite incremental run indexer (`index.py`) with `latest-run` symlink deduplication, server-side LTTB downsampling, system telemetry (`StatsRecord`), logs (`OutputRecord`/`OutputRawRecord`), and media/table scanning.
- Strict-CSP, zero-CDN interactive local Web dashboard (`wblens watch`) with multi-run Canvas charts, EMA smoothing, linear/log Y-axis, step/runtime/timestamp X-axis, group mean±std bands, media gallery, config diff highlighter, and live logs.
- Self-contained single-file interactive HTML report exporter (`wblens export`) with safe JSON script escaping and optional base64 media embedding.
- Zero-dependency exporters (`wblens convert`) to native TensorBoard `tfevents` (TFRecord + protobuf), CSV, JSONL, Trackio, and SwanLab migration bundles.
- Built-in `wblens demo`, `wblens ls`, and `wblens inspect` commands.
