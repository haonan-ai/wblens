# Changelog

All notable changes to `wblens` will be documented in this file.

## [0.6.0] - 2026-12-31

### Added
- **`wblens group [path] --by <group|project|config_key>` multi-seed ablation aggregator**: Computes per-group seed counts (`n`), mean, sample standard deviation (`std`), standard error (`se`), 95% confidence interval (`ci95`), min, and max across `run_group` or any flattened nested config key (e.g., `--by model.arch`, `--by lr`), with terminal table, `--markdown`, paper-ready `--latex` (`booktabs` with auto-bolded best group per metric), and `--json` outputs.

## [0.5.0] - 2026-12-31

### Added
- **`wblens sweep [path]` zero-dependency hyperparameter importance & correlation analyzer**: Ranks every varying config key (including flattened nested configs like `model.dropout`) against any target metric (`--metric`, auto-inferred `--goal min|max`, `--agg last|best|min|max`) using pure-Python Spearman rank correlation ($\rho$, with average-rank tie handling) + Pearson $r$ for numeric hyperparams and $\eta^2$ variance-explained for categorical/boolean hyperparams, with SSH terminal bar charts, `--markdown`, and `--json`.
- **Web UI `Sweep` tab & `/api/sweep` HTTP endpoint**: Interactive hyperparameter importance bars, target metric & aggregation selectors, and Top-Runs leaderboard in both live `wblens watch` and single-file `wblens export` offline HTML reports.
- **Repeatable `--filter` expressions across `ls`, `summary`, `check`, and `sweep`**: Filter offline runs by nested config keys or metadata using `=`, `!=`, `>=`, `<=`, `>`, `<` (e.g. `--filter scheduler=cosine --filter lr>=3e-4 --filter tag=demo`).

## [0.4.0] - 2026-12-30

### Added
- **Live Web UI Health Diagnostics tab + `/api/check` & `/api/summary` HTTP endpoints**: Surfaces `NON_FINITE` (NaN/Inf), `CRASHED`, `LOSS_SPIKE`, `ZERO_STEPS`, and `PARSE_WARNING` anomalies directly inside both the live `wblens watch` dashboard (with dynamic header badge) and single-file `wblens export` offline HTML reports.
- **Verified against live `wandb 0.32.0` NaN/Inf/Spike/Crash offline runs**: Confirmed 100% end-to-end capture of `float("nan")`, `float("inf")`, 12× loss spikes, and `exit_code=1` from native `wandb.init(mode="offline")` binary `.wandb` logs.

## [0.3.0] - 2026-12-30

### Added
- **`wblens summary [path]` leaderboard with Unicode sparklines & Markdown export**: Ranks multi-run offline sweeps by any metric (`--sort-by`, smart ascending for loss / descending for accuracy, `--asc`/`--desc`), automatically surfaces differing hyperparameters, draws inline 8-level Unicode sparklines (`▁▂▃▄▅▆▇█`), and exports copy-pasteable GFM Markdown tables (`--markdown` / `--md`) or `--json`.
- **`wblens check [path]` training anomaly & health detector**: Captures `NaN`/`Infinity`/`-Infinity` (both IEEE floats and W&B JSON string tokens) into a dedicated SQLite `non_finite` table (`SCHEMA_VERSION = 3`) and flags `NON_FINITE`, `CRASHED` (non-zero exit code), `ZERO_STEPS`, `LOSS_SPIKE` (configurable `--spike-factor` over trailing median), and `PARSE_WARNING`, with CI-ready `--strict` / `--fail-on-warn` exit codes.
- **`wblens diff --markdown` & `--cache` on CLI read commands**: Emit GitHub-Flavored Markdown tables from `wblens diff` and reuse persistent SQLite caches (`--cache auto`) across `ls`, `summary`, `check`, and `diff`.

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
