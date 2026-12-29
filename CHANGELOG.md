# Changelog

All notable changes to `wblens` will be documented in this file.

## [0.1.0] - 2026-12-29

### Added
- Pure-Python zero-dependency `.wandb` binary LevelDB + Protobuf parser (`proto.py`, `datastore.py`) with IEEE CRC32 verification, >32 KiB multi-block fragment reassembly, and incremental byte-offset tailing for live training runs.
- SQLite incremental run indexer (`index.py`) with `latest-run` symlink deduplication, server-side LTTB downsampling, system telemetry (`StatsRecord`), logs (`OutputRecord`/`OutputRawRecord`), and media/table scanning.
- Strict-CSP, zero-CDN interactive local Web dashboard (`wblens watch`) with multi-run Canvas charts, EMA smoothing, linear/log Y-axis, step/runtime/timestamp X-axis, group mean±std bands, media gallery, config diff highlighter, and live logs.
- Self-contained single-file interactive HTML report exporter (`wblens export`) with safe JSON script escaping and optional base64 media embedding.
- Zero-dependency exporters (`wblens convert`) to native TensorBoard `tfevents` (TFRecord + protobuf), CSV, JSONL, Trackio, and SwanLab migration bundles.
- Built-in `wblens demo`, `wblens ls`, and `wblens inspect` commands.
