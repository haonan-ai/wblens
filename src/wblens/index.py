"""SQLite incremental run indexer, LTTB downsampler, media reassembler, run diff, and demo generator."""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import re
import sqlite3
import statistics
import struct
import threading
import time
import zlib
from pathlib import Path
from typing import Any

from .datastore import WandbWriter, read_wandb_records

SCHEMA_VERSION = 3

NON_FINITE_TOKENS = frozenset({"nan", "+nan", "-nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"})
SPARKLINE_CHARS = "▁▂▃▄▅▆▇█"
LOWER_BETTER_RE = re.compile(r"(?:^|[/._-])(loss|err|error|nll|ppl|perplexity|mse|mae|rmse|bpb|wer|cer|fid)(?:$|[/._-])", re.I)

MEDIA_EXTENSIONS: dict[str, str] = {
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".webp": "image",
    ".gif": "image",
    ".bmp": "image",
    ".mp4": "video",
    ".webm": "video",
    ".wav": "audio",
    ".mp3": "audio",
    ".ogg": "audio",
    ".json": "table",
}

MEDIA_TYPE_PREFIXES = frozenset({"image-file", "video-file", "audio-file", "table-file", "images/separated"})
MEDIA_META_SUFFIXES = frozenset(
    {"_type", "path", "caption", "width", "height", "size", "format", "sha256", "ncols", "nrows", "count", "fps", "filenames", "captions", "artifact_path"}
)


def _safe_is_file(p: Path) -> bool:
    try:
        return p.is_file()
    except OSError:
        return False


def _safe_is_dir(p: Path) -> bool:
    try:
        return p.is_dir()
    except OSError:
        return False


def _is_finite_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def _non_finite_label(val: Any) -> str | None:
    if isinstance(val, float) and not math.isfinite(val):
        if math.isnan(val):
            return "NaN"
        return "Infinity" if val > 0 else "-Infinity"
    if isinstance(val, str):
        tok = val.strip().lower()
        if tok in NON_FINITE_TOKENS:
            if "nan" in tok:
                return "NaN"
            return "-Infinity" if tok.startswith("-") else "Infinity"
    return None


def is_lower_better_metric(metric: str) -> bool:
    return bool(LOWER_BETTER_RE.search(metric))


def render_sparkline(values: list[float], width: int = 10) -> str:
    """Render a compact Unicode block sparkline for terminal/Markdown metric trends."""
    if not values or width <= 0:
        return ""
    if len(values) > width:
        sampled: list[float] = []
        n = len(values)
        for i in range(width):
            lo = int(i * n / width)
            hi = max(lo + 1, int((i + 1) * n / width))
            chunk = values[lo:hi]
            sampled.append(sum(chunk) / len(chunk))
    else:
        sampled = values
    mn = min(sampled)
    mx = max(sampled)
    span = mx - mn
    if span <= 0.0:
        return SPARKLINE_CHARS[3] * len(sampled)
    chars = []
    max_idx = len(SPARKLINE_CHARS) - 1
    for v in sampled:
        idx = int(round(((v - mn) / span) * max_idx))
        chars.append(SPARKLINE_CHARS[max(0, min(max_idx, idx))])
    return "".join(chars)


def lttb_downsample(
    points: list[tuple[float, float]],
    threshold: int,
) -> list[tuple[float, float]]:
    """Largest-Triangle-Three-Buckets (LTTB) downsampling preserving visual extrema."""
    n = len(points)
    if threshold <= 2 or n <= threshold:
        return points

    sampled: list[tuple[float, float]] = [points[0]]
    bucket_size = (n - 2) / (threshold - 2)
    a = 0

    for i in range(threshold - 2):
        avg_start = int(math.floor((i + 1) * bucket_size)) + 1
        avg_end = int(math.floor((i + 2) * bucket_size)) + 1
        if avg_end > n:
            avg_end = n
        avg_len = max(1, avg_end - avg_start)
        avg_x = 0.0
        avg_y = 0.0
        for j in range(avg_start, avg_end):
            avg_x += points[j][0]
            avg_y += points[j][1]
        avg_x /= avg_len
        avg_y /= avg_len

        range_offs = int(math.floor(i * bucket_size)) + 1
        range_to = int(math.floor((i + 1) * bucket_size)) + 1
        if range_to >= n:
            range_to = n - 1

        ax, ay = points[a]
        max_area = -1.0
        next_a = range_offs

        for j in range(range_offs, range_to):
            px, py = points[j]
            area = abs((ax - avg_x) * (py - ay) - (ax - px) * (avg_y - ay))
            if area > max_area:
                max_area = area
                next_a = j

        sampled.append(points[next_a])
        a = next_a

    sampled.append(points[-1])
    return sampled


def _flatten_dict(d: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in d.items():
        if k == "_wandb" and isinstance(v, dict):
            continue
        full = f"{prefix}.{k}" if prefix else str(k)
        if isinstance(v, dict) and v and "value" in v and len(v) <= 2 and "desc" in v:
            out[full] = v["value"]
        elif isinstance(v, dict) and v and not any(x in v for x in ("_type", "path", "sha256")):
            out.update(_flatten_dict(v, full))
        else:
            out[full] = v
    return out


def _parse_simple_config_yaml(text: str) -> dict[str, Any]:
    """Minimal zero-dependency parser for legacy `files/config.yaml` (`key:\\n  value: ...`)."""
    out: dict[str, Any] = {}
    cur_key: str | None = None
    for raw_line in text.splitlines():
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        stripped = raw_line.strip()
        if indent == 0 and ":" in stripped:
            k, rest = stripped.split(":", 1)
            k = k.strip().strip("\"'")
            rest = rest.strip()
            if k in {"wandb_version", "_wandb"}:
                cur_key = None
                continue
            if rest:
                out[k] = _coerce_yaml_scalar(rest)
                cur_key = None
            else:
                cur_key = k
        elif indent >= 2 and cur_key and stripped.startswith("value:"):
            val_s = stripped.split(":", 1)[1].strip()
            if val_s:
                out[cur_key] = _coerce_yaml_scalar(val_s)
    return out


def _coerce_yaml_scalar(val_s: str) -> Any:
    low = val_s.lower()
    if low in {"null", "~", "none"}:
        return None
    if low == "true":
        return True
    if low == "false":
        return False
    if (val_s.startswith('"') and val_s.endswith('"')) or (val_s.startswith("'") and val_s.endswith("'")):
        return val_s[1:-1]
    try:
        return int(val_s) if ("." not in val_s and "e" not in low) else float(val_s)
    except ValueError:
        return val_s


def discover_wandb_files(root: Path, *, max_depth: int = 4) -> list[Path]:
    """Find unique `.wandb` run files under `root`, deduplicating `latest-run` symlinks."""
    if _safe_is_file(root) and root.suffix == ".wandb":
        return [root.resolve()]

    if not _safe_is_dir(root):
        return []

    found_by_real: dict[str, Path] = {}

    def _register(candidate: Path) -> None:
        try:
            real = os.path.realpath(str(candidate))
        except OSError:
            return
        prev = found_by_real.get(real)
        if prev is None:
            found_by_real[real] = Path(real)
        elif "latest-run" in prev.parts and "latest-run" not in candidate.parts:
            found_by_real[real] = Path(real)

    def _walk(cur: Path, depth: int) -> None:
        if depth > max_depth:
            return
        try:
            entries = list(cur.iterdir())
        except OSError:
            return
        for entry in entries:
            name = entry.name
            if name in {".git", "__pycache__", "node_modules", ".venv", "venv"}:
                continue
            if name == "latest-run" and entry.is_symlink():
                continue
            if _safe_is_file(entry) and name.endswith(".wandb"):
                _register(entry)
            elif _safe_is_dir(entry) and not entry.is_symlink():
                _walk(entry, depth + 1)

    _walk(root, 0)
    return sorted(found_by_real.values(), key=lambda p: p.parent.name, reverse=True)


def _uid_for_path(wandb_path: Path) -> str:
    h = hashlib.sha1(str(wandb_path.resolve()).encode("utf-8")).hexdigest()[:10]
    stem = wandb_path.stem.replace("run-", "")
    safe_stem = re.sub(r"[^A-Za-z0-9_-]", "", stem)[:16] or "run"
    return f"{safe_stem}-{h}"


class RunStore:
    """Thread-safe SQLite store incrementally indexing `.wandb` runs from a root directory."""

    def __init__(self, root: Path, *, db_path: str = ":memory:") -> None:
        self.root = root.resolve()
        self.db_path = db_path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._auto_steps: dict[str, int] = {}
        self._sys_idx: dict[str, int] = {}
        self._log_seq: dict[str, int] = {}
        self._last_scan_ms: float = 0.0
        self._last_scan_ts: float = 0.0
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            ver = self._conn.execute("PRAGMA user_version").fetchone()[0]
            if ver != SCHEMA_VERSION:
                self._conn.executescript(
                    """
                    DROP TABLE IF EXISTS runs;
                    DROP TABLE IF EXISTS scalars;
                    DROP TABLE IF EXISTS sys_metrics;
                    DROP TABLE IF EXISTS logs;
                    DROP TABLE IF EXISTS media;
                    DROP TABLE IF EXISTS non_finite;
                    """
                )
            self._conn.executescript(
                f"""
                PRAGMA journal_mode=WAL;
                PRAGMA synchronous=NORMAL;
                PRAGMA temp_store=MEMORY;
                PRAGMA cache_size=-32000;
                PRAGMA user_version={SCHEMA_VERSION};

                CREATE TABLE IF NOT EXISTS runs (
                    uid TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    project TEXT NOT NULL,
                    name TEXT NOT NULL,
                    run_group TEXT NOT NULL,
                    job_type TEXT NOT NULL,
                    notes TEXT NOT NULL,
                    tags_json TEXT NOT NULL,
                    host TEXT NOT NULL,
                    state TEXT NOT NULL,
                    exit_code INTEGER,
                    start_time REAL NOT NULL,
                    runtime REAL NOT NULL,
                    dir_path TEXT NOT NULL,
                    wandb_path TEXT NOT NULL,
                    byte_offset INTEGER NOT NULL,
                    mtime REAL NOT NULL,
                    size INTEGER NOT NULL,
                    config_json TEXT NOT NULL,
                    summary_json TEXT NOT NULL,
                    warnings_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS scalars (
                    run_uid TEXT NOT NULL,
                    metric TEXT NOT NULL,
                    step INTEGER NOT NULL,
                    runtime REAL NOT NULL,
                    ts REAL NOT NULL,
                    value REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_scalars_rm ON scalars(run_uid, metric, step);
                CREATE INDEX IF NOT EXISTS idx_scalars_rs ON scalars(run_uid, step);
                CREATE INDEX IF NOT EXISTS idx_scalars_m ON scalars(metric);

                CREATE TABLE IF NOT EXISTS sys_metrics (
                    run_uid TEXT NOT NULL,
                    metric TEXT NOT NULL,
                    idx INTEGER NOT NULL,
                    ts REAL NOT NULL,
                    value REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_sys_rm ON sys_metrics(run_uid, metric, idx);

                CREATE TABLE IF NOT EXISTS logs (
                    run_uid TEXT NOT NULL,
                    seq INTEGER NOT NULL,
                    ts REAL NOT NULL,
                    stream TEXT NOT NULL,
                    line TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_logs_rs ON logs(run_uid, seq);

                CREATE TABLE IF NOT EXISTS media (
                    run_uid TEXT NOT NULL,
                    key TEXT NOT NULL,
                    step INTEGER NOT NULL,
                    kind TEXT NOT NULL,
                    rel_path TEXT NOT NULL,
                    caption TEXT NOT NULL,
                    width INTEGER NOT NULL,
                    height INTEGER NOT NULL,
                    UNIQUE(run_uid, rel_path)
                );

                CREATE TABLE IF NOT EXISTS non_finite (
                    run_uid TEXT NOT NULL,
                    metric TEXT NOT NULL,
                    step INTEGER NOT NULL,
                    raw_value TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_non_finite_rm ON non_finite(run_uid, metric, step);
                """
            )
            self._conn.commit()
            # Hydrate incremental counters when resuming from a persistent cache DB
            for r in self._conn.execute(
                "SELECT run_uid, COALESCE(MAX(step), -1) AS mx FROM scalars GROUP BY run_uid"
            ).fetchall():
                self._auto_steps[r["run_uid"]] = int(r["mx"]) + 1
            for r in self._conn.execute(
                "SELECT run_uid, COALESCE(MAX(idx), -1) AS mx FROM sys_metrics GROUP BY run_uid"
            ).fetchall():
                self._sys_idx[r["run_uid"]] = int(r["mx"]) + 1
            for r in self._conn.execute(
                "SELECT run_uid, COALESCE(MAX(seq), -1) AS mx FROM logs GROUP BY run_uid"
            ).fetchall():
                self._log_seq[r["run_uid"]] = int(r["mx"]) + 1

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def scan(self) -> dict[str, Any]:
        """Discover, prune deleted runs, and incrementally index all `.wandb` runs under `self.root`."""
        t0 = time.perf_counter()
        files = discover_wandb_files(self.root)
        indexed = 0
        updated = 0
        pruned = 0
        now = time.time()
        discovered_uids = {_uid_for_path(f) for f in files}

        with self._lock:
            # Prune runs whose .wandb files were deleted from disk
            existing_uids = {r["uid"] for r in self._conn.execute("SELECT uid FROM runs").fetchall()}
            for gone_uid in existing_uids - discovered_uids:
                self._clear_run_data(gone_uid)
                self._conn.execute("DELETE FROM runs WHERE uid = ?", (gone_uid,))
                self._auto_steps.pop(gone_uid, None)
                self._sys_idx.pop(gone_uid, None)
                self._log_seq.pop(gone_uid, None)
                pruned += 1

            for wandb_file in files:
                try:
                    st = wandb_file.stat()
                except OSError:
                    continue

                uid = _uid_for_path(wandb_file)
                row = self._conn.execute(
                    "SELECT byte_offset, mtime, size, config_json, summary_json, warnings_json, "
                    "run_id, project, name, run_group, job_type, notes, tags_json, host, state, "
                    "exit_code, start_time, runtime FROM runs WHERE uid = ?",
                    (uid,),
                ).fetchone()

                if row is not None and row["size"] == st.st_size and abs(row["mtime"] - st.st_mtime) < 1e-6:
                    indexed += 1
                    continue

                if row is None or st.st_size < row["size"]:
                    self._clear_run_data(uid)
                    start_offset = 0
                    meta: dict[str, Any] = {
                        "run_id": wandb_file.stem.replace("run-", ""),
                        "project": "default",
                        "name": wandb_file.parent.name,
                        "run_group": "",
                        "job_type": "",
                        "notes": "",
                        "tags": [],
                        "host": "",
                        "state": "running" if (now - st.st_mtime) < 120 else "offline",
                        "exit_code": None,
                        "start_time": st.st_mtime,
                        "runtime": 0.0,
                    }
                    config: dict[str, Any] = {}
                    summary: dict[str, Any] = {}
                    warnings: list[str] = []
                    self._auto_steps[uid] = 0
                    self._sys_idx[uid] = 0
                    self._log_seq[uid] = 0
                else:
                    start_offset = int(row["byte_offset"])
                    meta = {
                        "run_id": row["run_id"],
                        "project": row["project"],
                        "name": row["name"],
                        "run_group": row["run_group"],
                        "job_type": row["job_type"],
                        "notes": row["notes"],
                        "tags": json.loads(row["tags_json"]),
                        "host": row["host"],
                        "state": row["state"],
                        "exit_code": row["exit_code"],
                        "start_time": float(row["start_time"]),
                        "runtime": float(row["runtime"]),
                    }
                    config = json.loads(row["config_json"])
                    summary = json.loads(row["summary_json"])
                    warnings = json.loads(row["warnings_json"])

                records, next_offset, rec_warnings = read_wandb_records(
                    wandb_file,
                    start_offset=start_offset,
                    verify_crc=True,
                )
                if rec_warnings:
                    warnings.extend(rec_warnings)
                    warnings = warnings[-30:]

                scalar_batch: list[tuple[Any, ...]] = []
                non_finite_batch: list[tuple[Any, ...]] = []
                sys_batch: list[tuple[Any, ...]] = []
                log_batch: list[tuple[Any, ...]] = []
                media_batch: list[tuple[Any, ...]] = []
                media_prefixes_seen: set[str] = set()

                for rec in records:
                    p = rec.payload
                    if rec.kind == "run":
                        if p.get("run_id"):
                            meta["run_id"] = p["run_id"]
                        if p.get("project"):
                            meta["project"] = p["project"]
                        if p.get("display_name"):
                            meta["name"] = p["display_name"]
                        elif p.get("run_id") and meta["name"] == wandb_file.parent.name:
                            meta["name"] = p["run_id"]
                        if p.get("run_group"):
                            meta["run_group"] = p["run_group"]
                        if p.get("job_type"):
                            meta["job_type"] = p["job_type"]
                        if p.get("notes"):
                            meta["notes"] = p["notes"]
                        if p.get("tags"):
                            meta["tags"] = list(dict.fromkeys(meta["tags"] + p["tags"]))
                        if p.get("host"):
                            meta["host"] = p["host"]
                        if p.get("start_time"):
                            meta["start_time"] = float(p["start_time"])
                        if p.get("config"):
                            config.update(_flatten_dict(p["config"]))
                        if p.get("summary"):
                            summary.update(p["summary"])
                    elif rec.kind == "config":
                        config.update(_flatten_dict(p.get("update", {})))
                        for rem in p.get("remove", []):
                            config.pop(rem, None)
                    elif rec.kind == "summary":
                        for k, v in p.get("update", {}).items():
                            if k.startswith("_wandb"):
                                continue
                            if "." in k and k.rsplit(".", 1)[0] in media_prefixes_seen:
                                continue
                            summary[k] = v
                        for rem in p.get("remove", []):
                            summary.pop(rem, None)
                    elif rec.kind == "history":
                        items = p.get("items", {})
                        explicit_step = p.get("step")
                        raw_step = items.get("_step", explicit_step)
                        if isinstance(raw_step, (int, float)) and not isinstance(raw_step, bool):
                            step_val = int(raw_step)
                            self._auto_steps[uid] = max(self._auto_steps.get(uid, 0), step_val + 1)
                        else:
                            step_val = self._auto_steps.get(uid, 0)
                            self._auto_steps[uid] = step_val + 1

                        rt_raw = items.get("_runtime")
                        if _is_finite_number(rt_raw):
                            rt_val = float(rt_raw)
                        elif p.get("relative_time_ms") is not None:
                            rt_val = float(p["relative_time_ms"]) / 1000.0
                        else:
                            rt_val = float(step_val)
                        meta["runtime"] = max(float(meta["runtime"]), rt_val)

                        ts_raw = items.get("_timestamp")
                        ts_val = float(ts_raw) if _is_finite_number(ts_raw) else (float(meta["start_time"]) + rt_val)

                        # Reassemble flattened media items from modern wandb 0.20–0.32+ (e.g. `media/img._type`)
                        flat_media_prefixes: set[str] = set()
                        for k, v in items.items():
                            if k.endswith("._type") and str(v) in MEDIA_TYPE_PREFIXES:
                                pref = k[: -len("._type")]
                                flat_media_prefixes.add(pref)
                                media_prefixes_seen.add(pref)
                        for pref in flat_media_prefixes:
                            rebuilt: dict[str, Any] = {}
                            dot_pref = pref + "."
                            for k, v in items.items():
                                if k.startswith(dot_pref):
                                    rebuilt[k[len(dot_pref) :]] = v
                            self._extract_media_from_item(uid, pref, step_val, rebuilt, media_batch)

                        for k, v in items.items():
                            if k in {"_step", "_runtime", "_timestamp"} or k.startswith("_wandb"):
                                continue
                            if flat_media_prefixes and "." in k:
                                pref, sub = k.rsplit(".", 1)
                                if pref in flat_media_prefixes and sub in MEDIA_META_SUFFIXES:
                                    continue
                            if _is_finite_number(v):
                                scalar_batch.append((uid, k, step_val, rt_val, ts_val, float(v)))
                                summary[k] = float(v)
                            elif (nf_lbl := _non_finite_label(v)) is not None:
                                non_finite_batch.append((uid, k, step_val, nf_lbl))
                            elif isinstance(v, dict):
                                self._extract_media_from_item(uid, k, step_val, v, media_batch)
                    elif rec.kind == "stats":
                        ts_val = float(p.get("timestamp") or now)
                        idx = self._sys_idx.get(uid, 0)
                        self._sys_idx[uid] = idx + 1
                        for k, v in p.get("items", {}).items():
                            if _is_finite_number(v):
                                metric_name = k if k.startswith("system.") else f"system.{k}"
                                sys_batch.append((uid, metric_name, idx, ts_val, float(v)))
                    elif rec.kind == "output":
                        seq = self._log_seq.get(uid, 0)
                        self._log_seq[uid] = seq + 1
                        log_batch.append(
                            (uid, seq, float(p.get("timestamp") or 0.0), p.get("stream", "stdout"), p.get("line", ""))
                        )
                    elif rec.kind == "exit":
                        code = int(p.get("exit_code", 0))
                        meta["exit_code"] = code
                        meta["state"] = "finished" if code == 0 else "crashed"
                        if p.get("runtime"):
                            meta["runtime"] = max(float(meta["runtime"]), float(p["runtime"]))
                        elif p.get("relative_time_ms"):
                            meta["runtime"] = max(float(meta["runtime"]), float(p["relative_time_ms"]) / 1000.0)

                # Strip noisy media metadata keys from summary if present
                for pref in media_prefixes_seen:
                    for suf in MEDIA_META_SUFFIXES:
                        summary.pop(f"{pref}.{suf}", None)

                files_dir = wandb_file.parent / "files"
                if _safe_is_dir(files_dir):
                    self._enrich_from_files_dir(uid, files_dir, meta, config, summary, log_batch, media_batch)

                if scalar_batch:
                    self._conn.executemany(
                        "INSERT INTO scalars(run_uid, metric, step, runtime, ts, value) VALUES (?, ?, ?, ?, ?, ?)",
                        scalar_batch,
                    )
                if non_finite_batch:
                    self._conn.executemany(
                        "INSERT INTO non_finite(run_uid, metric, step, raw_value) VALUES (?, ?, ?, ?)",
                        non_finite_batch,
                    )
                if sys_batch:
                    self._conn.executemany(
                        "INSERT INTO sys_metrics(run_uid, metric, idx, ts, value) VALUES (?, ?, ?, ?, ?)",
                        sys_batch,
                    )
                if log_batch:
                    self._conn.executemany(
                        "INSERT INTO logs(run_uid, seq, ts, stream, line) VALUES (?, ?, ?, ?, ?)",
                        log_batch,
                    )
                if media_batch:
                    self._conn.executemany(
                        "INSERT OR REPLACE INTO media(run_uid, key, step, kind, rel_path, caption, width, height) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        media_batch,
                    )

                self._conn.execute(
                    """
                    INSERT INTO runs(
                        uid, run_id, project, name, run_group, job_type, notes, tags_json,
                        host, state, exit_code, start_time, runtime, dir_path, wandb_path,
                        byte_offset, mtime, size, config_json, summary_json, warnings_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(uid) DO UPDATE SET
                        run_id=excluded.run_id,
                        project=excluded.project,
                        name=excluded.name,
                        run_group=excluded.run_group,
                        job_type=excluded.job_type,
                        notes=excluded.notes,
                        tags_json=excluded.tags_json,
                        host=excluded.host,
                        state=excluded.state,
                        exit_code=excluded.exit_code,
                        start_time=excluded.start_time,
                        runtime=excluded.runtime,
                        byte_offset=excluded.byte_offset,
                        mtime=excluded.mtime,
                        size=excluded.size,
                        config_json=excluded.config_json,
                        summary_json=excluded.summary_json,
                        warnings_json=excluded.warnings_json
                    """,
                    (
                        uid,
                        meta["run_id"],
                        meta["project"],
                        meta["name"],
                        meta["run_group"],
                        meta["job_type"],
                        meta["notes"],
                        json.dumps(meta["tags"], ensure_ascii=False),
                        meta["host"],
                        meta["state"],
                        meta["exit_code"],
                        meta["start_time"],
                        meta["runtime"],
                        str(wandb_file.parent),
                        str(wandb_file),
                        next_offset,
                        st.st_mtime,
                        st.st_size,
                        json.dumps(config, ensure_ascii=False),
                        json.dumps(summary, ensure_ascii=False),
                        json.dumps(warnings, ensure_ascii=False),
                    ),
                )
                indexed += 1
                updated += 1

            self._conn.commit()
            self._last_scan_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            self._last_scan_ts = time.time()

        return {
            "total_runs": indexed,
            "updated_runs": updated,
            "pruned_runs": pruned,
            "scan_ms": self._last_scan_ms,
        }

    def _clear_run_data(self, uid: str) -> None:
        self._conn.execute("DELETE FROM scalars WHERE run_uid = ?", (uid,))
        self._conn.execute("DELETE FROM non_finite WHERE run_uid = ?", (uid,))
        self._conn.execute("DELETE FROM sys_metrics WHERE run_uid = ?", (uid,))
        self._conn.execute("DELETE FROM logs WHERE run_uid = ?", (uid,))
        self._conn.execute("DELETE FROM media WHERE run_uid = ?", (uid,))

    @staticmethod
    def _extract_media_from_item(
        uid: str,
        key: str,
        step: int,
        item: dict[str, Any],
        media_batch: list[tuple[Any, ...]],
    ) -> None:
        mtype = str(item.get("_type", ""))
        if mtype in {"image-file", "video-file", "audio-file", "table-file"} and item.get("path"):
            kind = mtype.split("-", 1)[0]
            media_batch.append(
                (
                    uid,
                    key,
                    step,
                    kind,
                    str(item["path"]),
                    str(item.get("caption") or ""),
                    int(item.get("width") or 0),
                    int(item.get("height") or 0),
                )
            )
        elif mtype == "images/separated" and isinstance(item.get("filenames"), list):
            captions = item.get("captions") or []
            for idx, rel in enumerate(item["filenames"]):
                cap = str(captions[idx]) if idx < len(captions) and captions[idx] else ""
                media_batch.append(
                    (
                        uid,
                        key,
                        step,
                        "image",
                        str(rel),
                        cap,
                        int(item.get("width") or 0),
                        int(item.get("height") or 0),
                    )
                )

    def _enrich_from_files_dir(
        self,
        uid: str,
        files_dir: Path,
        meta: dict[str, Any],
        config: dict[str, Any],
        summary: dict[str, Any],
        log_batch: list[tuple[Any, ...]],
        media_batch: list[tuple[Any, ...]],
    ) -> None:
        meta_file = files_dir / "wandb-metadata.json"
        if _safe_is_file(meta_file) and not meta["host"]:
            try:
                mdata = json.loads(meta_file.read_text(encoding="utf-8", errors="replace"))
                if isinstance(mdata, dict) and mdata.get("host"):
                    meta["host"] = str(mdata["host"])
            except (OSError, json.JSONDecodeError):
                pass

        cfg_yaml = files_dir / "config.yaml"
        if _safe_is_file(cfg_yaml) and not config:
            try:
                config.update(_parse_simple_config_yaml(cfg_yaml.read_text(encoding="utf-8", errors="replace")))
            except OSError:
                pass

        sum_file = files_dir / "wandb-summary.json"
        if _safe_is_file(sum_file) and not summary:
            try:
                sdata = json.loads(sum_file.read_text(encoding="utf-8", errors="replace"))
                if isinstance(sdata, dict):
                    for k, v in sdata.items():
                        if not k.startswith("_wandb"):
                            summary[k] = v
            except (OSError, json.JSONDecodeError):
                pass

        out_log = files_dir / "output.log"
        if not log_batch and self._log_seq.get(uid, 0) == 0 and _safe_is_file(out_log):
            try:
                text = out_log.read_text(encoding="utf-8", errors="replace")
                for line in text.splitlines(keepends=True)[:2000]:
                    seq = self._log_seq.get(uid, 0)
                    self._log_seq[uid] = seq + 1
                    log_batch.append((uid, seq, meta["start_time"], "stdout", line))
            except OSError:
                pass

        known_rels = {entry[4] for entry in media_batch}
        media_dir = files_dir / "media"
        if _safe_is_dir(media_dir):
            try:
                for root_s, _, fnames in os.walk(media_dir):
                    for fname in sorted(fnames):
                        fpath = Path(root_s) / fname
                        ext = fpath.suffix.lower()
                        if ext == ".json" and not fname.endswith(".table.json"):
                            continue
                        kind = MEDIA_EXTENSIONS.get(ext)
                        if not kind:
                            continue
                        rel = fpath.relative_to(files_dir).as_posix()
                        if rel in known_rels:
                            continue
                        stem = fname[:-11] if fname.endswith(".table.json") else fpath.stem
                        m = re.match(r"^(.+?)_(\d+)_[0-9a-fA-F]+$", stem)
                        if m:
                            key_name = m.group(1)
                            step_num = int(m.group(2))
                        else:
                            key_name = stem
                            step_num = 0
                        media_batch.append((uid, key_name, step_num, kind, rel, "", 0, 0))
            except OSError:
                pass

    # --- Query APIs ---

    def stats(self) -> dict[str, Any]:
        with self._lock:
            n_runs = int(self._conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0])
            n_pts = int(self._conn.execute("SELECT COUNT(*) FROM scalars").fetchone()[0])
            n_sys = int(self._conn.execute("SELECT COUNT(*) FROM sys_metrics").fetchone()[0])
            n_media = int(self._conn.execute("SELECT COUNT(*) FROM media").fetchone()[0])
        return {
            "runs": n_runs,
            "scalar_points": n_pts,
            "system_points": n_sys,
            "media_items": n_media,
            "last_scan_ms": self._last_scan_ms,
            "last_scan_ts": self._last_scan_ts,
            "cache_db": self.db_path,
        }

    def list_runs(
        self,
        *,
        project: str | None = None,
        run_group: str | None = None,
        uids: list[str] | None = None,
        filters: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        with self._lock:
            clauses: list[str] = []
            params: list[Any] = []
            if project:
                clauses.append("r.project = ?")
                params.append(project)
            if run_group:
                clauses.append("r.run_group = ?")
                params.append(run_group)
            if uids:
                placeholders = ",".join("?" for _ in uids)
                clauses.append(
                    f"(r.uid IN ({placeholders}) OR r.run_id IN ({placeholders}) OR r.name IN ({placeholders}))"
                )
                params.extend(uids)
                params.extend(uids)
                params.extend(uids)

            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = self._conn.execute(
                f"""
                SELECT r.*,
                    (SELECT COUNT(DISTINCT step) FROM scalars s WHERE s.run_uid = r.uid) AS num_steps,
                    (SELECT COUNT(DISTINCT metric) FROM scalars s WHERE s.run_uid = r.uid) AS num_metrics,
                    (SELECT COUNT(*) FROM media m WHERE m.run_uid = r.uid) AS num_media
                FROM runs r
                {where}
                ORDER BY r.start_time DESC, r.name ASC
                """,
                params,
            ).fetchall()

            result: list[dict[str, Any]] = []
            for row in rows:
                result.append(
                    {
                        "uid": row["uid"],
                        "run_id": row["run_id"],
                        "project": row["project"],
                        "name": row["name"],
                        "group": row["run_group"],
                        "job_type": row["job_type"],
                        "notes": row["notes"],
                        "tags": json.loads(row["tags_json"]),
                        "host": row["host"],
                        "state": row["state"],
                        "exit_code": row["exit_code"],
                        "start_time": row["start_time"],
                        "runtime": row["runtime"],
                        "dir_path": row["dir_path"],
                        "wandb_path": row["wandb_path"],
                        "config": json.loads(row["config_json"]),
                        "summary": json.loads(row["summary_json"]),
                        "warnings": json.loads(row["warnings_json"]),
                        "num_steps": int(row["num_steps"]),
                        "num_metrics": int(row["num_metrics"]),
                        "num_media": int(row["num_media"]),
                    }
                )
            if filters:
                result = [r for r in result if match_config_filters(r, filters)]
            return result

    def list_metrics(self, *, run_uids: list[str] | None = None, pattern: str | None = None) -> list[str]:
        with self._lock:
            if run_uids:
                ph = ",".join("?" for _ in run_uids)
                rows = self._conn.execute(
                    f"SELECT DISTINCT metric FROM scalars WHERE run_uid IN ({ph}) ORDER BY metric",
                    run_uids,
                ).fetchall()
            else:
                rows = self._conn.execute("SELECT DISTINCT metric FROM scalars ORDER BY metric").fetchall()
            names = [r["metric"] for r in rows]
        if pattern:
            try:
                rx = re.compile(pattern, re.IGNORECASE)
                names = [m for m in names if rx.search(m)]
            except re.error:
                low = pattern.lower()
                names = [m for m in names if low in m.lower()]
        return names

    def list_system_metrics(self, *, run_uids: list[str] | None = None) -> list[str]:
        with self._lock:
            if run_uids:
                ph = ",".join("?" for _ in run_uids)
                rows = self._conn.execute(
                    f"SELECT DISTINCT metric FROM sys_metrics WHERE run_uid IN ({ph}) ORDER BY metric",
                    run_uids,
                ).fetchall()
            else:
                rows = self._conn.execute("SELECT DISTINCT metric FROM sys_metrics ORDER BY metric").fetchall()
            return [r["metric"] for r in rows]

    def query_series(
        self,
        metrics: list[str],
        *,
        run_uids: list[str] | None = None,
        x_axis: str = "step",
        max_points: int = 800,
    ) -> dict[str, dict[str, list[list[float]]]]:
        """Return `{metric: {run_uid: [[x, y], ...]}}` with LTTB server-side downsampling.

        `x_axis` may be `"step"`, `"runtime"`, `"timestamp"`, or any custom logged metric name.
        """
        if not metrics:
            return {}
        out: dict[str, dict[str, list[list[float]]]] = {m: {} for m in metrics}
        builtin_x = {"step": "step", "runtime": "runtime", "timestamp": "ts"}

        with self._lock:
            mph = ",".join("?" for _ in metrics)
            params: list[Any] = list(metrics)
            run_clause = ""
            if run_uids:
                rph = ",".join("?" for _ in run_uids)
                run_clause = f"AND s.run_uid IN ({rph})"
                params.extend(run_uids)

            if x_axis in builtin_x:
                x_col = builtin_x[x_axis]
                rows = self._conn.execute(
                    f"SELECT s.run_uid, s.metric, s.{x_col} AS x, s.value FROM scalars s "
                    f"WHERE s.metric IN ({mph}) {run_clause} ORDER BY s.run_uid, s.metric, s.step ASC",
                    params,
                ).fetchall()
            else:
                # Join against a custom logged X-axis metric by (run_uid, step)
                rows = self._conn.execute(
                    f"SELECT s.run_uid, s.metric, x.value AS x, s.value "
                    f"FROM scalars s "
                    f"JOIN scalars x ON x.run_uid = s.run_uid AND x.step = s.step AND x.metric = ? "
                    f"WHERE s.metric IN ({mph}) {run_clause} ORDER BY s.run_uid, s.metric, x.value ASC",
                    [x_axis, *params],
                ).fetchall()

        grouped: dict[tuple[str, str], list[tuple[float, float]]] = {}
        for r in rows:
            grouped.setdefault((r["metric"], r["run_uid"]), []).append((float(r["x"]), float(r["value"])))

        for (m, uid), pts in grouped.items():
            reduced = lttb_downsample(pts, max_points) if max_points > 0 else pts
            out[m][uid] = [[x, y] for x, y in reduced]
        return out

    def query_system_series(
        self,
        metrics: list[str],
        *,
        run_uids: list[str] | None = None,
        max_points: int = 600,
    ) -> dict[str, dict[str, list[list[float]]]]:
        if not metrics:
            return {}
        out: dict[str, dict[str, list[list[float]]]] = {m: {} for m in metrics}
        with self._lock:
            mph = ",".join("?" for _ in metrics)
            params: list[Any] = list(metrics)
            run_clause = ""
            if run_uids:
                rph = ",".join("?" for _ in run_uids)
                run_clause = f"AND run_uid IN ({rph})"
                params.extend(run_uids)
            rows = self._conn.execute(
                f"SELECT run_uid, metric, idx, ts, value FROM sys_metrics "
                f"WHERE metric IN ({mph}) {run_clause} ORDER BY run_uid, metric, idx ASC",
                params,
            ).fetchall()

        grouped: dict[tuple[str, str], list[tuple[float, float]]] = {}
        t0_map: dict[str, float] = {}
        for r in rows:
            uid = r["run_uid"]
            ts = float(r["ts"])
            if uid not in t0_map:
                t0_map[uid] = ts
            rel_s = max(0.0, ts - t0_map[uid]) if ts > 1e8 else float(r["idx"])
            grouped.setdefault((r["metric"], uid), []).append((rel_s, float(r["value"])))

        for (m, uid), pts in grouped.items():
            reduced = lttb_downsample(pts, max_points) if max_points > 0 else pts
            out[m][uid] = [[x, y] for x, y in reduced]
        return out

    def query_media(self, *, run_uids: list[str] | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if run_uids:
                ph = ",".join("?" for _ in run_uids)
                rows = self._conn.execute(
                    f"SELECT * FROM media WHERE run_uid IN ({ph}) ORDER BY key, step, run_uid",
                    run_uids,
                ).fetchall()
            else:
                rows = self._conn.execute("SELECT * FROM media ORDER BY key, step, run_uid").fetchall()
            return [dict(r) for r in rows]

    def query_logs(self, run_uid: str, *, tail: int = 500) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT seq, ts, stream, line FROM logs WHERE run_uid = ? ORDER BY seq DESC LIMIT ?",
                (run_uid, tail),
            ).fetchall()
            return [dict(r) for r in reversed(rows)]

    def diff_runs(self, ref_a: str, ref_b: str) -> dict[str, Any]:
        """Compute config differences and side-by-side scalar stats between two runs."""
        ra_list = self.list_runs(uids=[ref_a])
        rb_list = self.list_runs(uids=[ref_b])
        if not ra_list:
            raise KeyError(f"Run not found: {ref_a}")
        if not rb_list:
            raise KeyError(f"Run not found: {ref_b}")
        ra, rb = ra_list[0], rb_list[0]

        cfg_keys = sorted(set(ra["config"]) | set(rb["config"]))
        config_diff = []
        for k in cfg_keys:
            va = ra["config"].get(k)
            vb = rb["config"].get(k)
            if va != vb:
                config_diff.append({"key": k, "a": va, "b": vb})

        with self._lock:
            agg_rows = self._conn.execute(
                """
                SELECT run_uid, metric, MIN(value) AS mn, MAX(value) AS mx, COUNT(*) AS cnt
                FROM scalars
                WHERE run_uid IN (?, ?)
                GROUP BY run_uid, metric
                """,
                (ra["uid"], rb["uid"]),
            ).fetchall()
            last_rows = self._conn.execute(
                """
                SELECT s.run_uid, s.metric, s.value
                FROM scalars s
                JOIN (
                    SELECT run_uid, metric, MAX(step) AS max_step
                    FROM scalars
                    WHERE run_uid IN (?, ?)
                    GROUP BY run_uid, metric
                ) m ON s.run_uid = m.run_uid AND s.metric = m.metric AND s.step = m.max_step
                """,
                (ra["uid"], rb["uid"]),
            ).fetchall()

        agg: dict[tuple[str, str], dict[str, float]] = {}
        for r in agg_rows:
            agg[(r["run_uid"], r["metric"])] = {"min": float(r["mn"]), "max": float(r["mx"]), "count": int(r["cnt"])}
        for r in last_rows:
            agg.setdefault((r["run_uid"], r["metric"]), {})["last"] = float(r["value"])

        all_metrics = sorted({m for _, m in agg})
        metrics_diff = []
        for m in all_metrics:
            sa = agg.get((ra["uid"], m))
            sb = agg.get((rb["uid"], m))
            la = sa.get("last") if sa else None
            lb = sb.get("last") if sb else None
            delta = (lb - la) if (la is not None and lb is not None) else None
            pct = ((delta / abs(la)) * 100.0) if (delta is not None and la not in (None, 0.0)) else None
            metrics_diff.append(
                {
                    "metric": m,
                    "a_last": la,
                    "b_last": lb,
                    "delta": delta,
                    "pct_change": pct,
                    "a_min": sa.get("min") if sa else None,
                    "b_min": sb.get("min") if sb else None,
                    "a_max": sa.get("max") if sa else None,
                    "b_max": sb.get("max") if sb else None,
                }
            )

        return {
            "run_a": {"uid": ra["uid"], "run_id": ra["run_id"], "name": ra["name"], "state": ra["state"], "steps": ra["num_steps"]},
            "run_b": {"uid": rb["uid"], "run_id": rb["run_id"], "name": rb["name"], "state": rb["state"], "steps": rb["num_steps"]},
            "config_diff": config_diff,
            "metrics_diff": metrics_diff,
        }

    def summarize_runs(
        self,
        *,
        project: str | None = None,
        run_group: str | None = None,
        metric_pattern: str | None = None,
        sort_by: str | None = None,
        ascending: bool | None = None,
        sparkline_width: int = 10,
        filters: list[str] | None = None,
    ) -> dict[str, Any]:
        """Build a multi-run leaderboard with differing config keys, metric stats, and Unicode sparklines."""
        runs = self.list_runs(project=project, run_group=run_group, filters=filters)
        uids = [r["uid"] for r in runs]
        metrics = self.list_metrics(run_uids=uids, pattern=metric_pattern)

        # Find hyperparameters that differ across runs
        all_cfg_keys = sorted({k for r in runs for k in r["config"]})
        diff_config_keys: list[str] = []
        if len(runs) > 1:
            for k in all_cfg_keys:
                vals = {json.dumps(r["config"].get(k), sort_keys=True, ensure_ascii=False) for r in runs}
                if len(vals) > 1:
                    diff_config_keys.append(k)

        series = self.query_series(metrics, run_uids=uids, x_axis="step", max_points=max(80, sparkline_width * 8))
        nf_counts: dict[str, int] = {}
        if uids:
            ph = ",".join("?" for _ in uids)
            with self._lock:
                for row in self._conn.execute(
                    f"SELECT run_uid, COUNT(*) AS cnt FROM non_finite WHERE run_uid IN ({ph}) GROUP BY run_uid",
                    uids,
                ).fetchall():
                    nf_counts[row["run_uid"]] = int(row["cnt"])

        rows_out: list[dict[str, Any]] = []
        for r in runs:
            uid = r["uid"]
            m_stats: dict[str, dict[str, Any]] = {}
            for m in metrics:
                pts = series.get(m, {}).get(uid, [])
                if not pts:
                    continue
                ys = [pt[1] for pt in pts]
                m_stats[m] = {
                    "last": ys[-1],
                    "min": min(ys),
                    "max": max(ys),
                    "sparkline": render_sparkline(ys, width=sparkline_width),
                }
            rows_out.append(
                {
                    "uid": uid,
                    "run_id": r["run_id"],
                    "project": r["project"],
                    "name": r["name"],
                    "group": r["group"],
                    "state": r["state"],
                    "steps": r["num_steps"],
                    "runtime": r["runtime"],
                    "non_finite_count": nf_counts.get(uid, 0),
                    "diff_config": {k: r["config"].get(k) for k in diff_config_keys},
                    "metrics": m_stats,
                }
            )

        effective_asc = ascending
        if sort_by:
            if effective_asc is None:
                effective_asc = is_lower_better_metric(sort_by)

            def _sort_key(row: dict[str, Any]) -> tuple[int, float]:
                ms = row["metrics"].get(sort_by)
                if ms is None or ms.get("last") is None:
                    return (1, 0.0)
                val = float(ms["last"])
                return (0, val if effective_asc else -val)

            rows_out.sort(key=_sort_key)

        return {
            "runs": rows_out,
            "diff_config_keys": diff_config_keys,
            "metrics": metrics,
            "sort_by": sort_by,
            "ascending": effective_asc,
        }

    def check_runs(
        self,
        *,
        project: str | None = None,
        run_group: str | None = None,
        spike_factor: float = 5.0,
        min_steps: int = 1,
        filters: list[str] | None = None,
    ) -> dict[str, Any]:
        """Run deterministic health diagnostics (NaN/Inf, crashes, zero-step runs, loss spikes, parse warnings)."""
        runs = self.list_runs(project=project, run_group=run_group, filters=filters)
        uids = [r["uid"] for r in runs]
        findings: list[dict[str, Any]] = []

        nf_by_run: dict[str, list[dict[str, Any]]] = {}
        if uids:
            ph = ",".join("?" for _ in uids)
            with self._lock:
                for row in self._conn.execute(
                    f"""
                    SELECT run_uid, metric, COUNT(*) AS cnt, MIN(step) AS first_step, MAX(step) AS last_step,
                           GROUP_CONCAT(DISTINCT raw_value) AS kinds
                    FROM non_finite
                    WHERE run_uid IN ({ph})
                    GROUP BY run_uid, metric
                    ORDER BY first_step ASC
                    """,
                    uids,
                ).fetchall():
                    nf_by_run.setdefault(row["run_uid"], []).append(dict(row))

        for r in runs:
            uid = r["uid"]
            label = f"{r['name']} ({r['run_id']})"

            for nf in nf_by_run.get(uid, []):
                findings.append(
                    {
                        "code": "NON_FINITE",
                        "severity": "ERROR",
                        "run_id": r["run_id"],
                        "run_name": r["name"],
                        "metric": nf["metric"],
                        "step": int(nf["first_step"]),
                        "message": (
                            f"{label}: metric `{nf['metric']}` logged {nf['cnt']} non-finite value(s) "
                            f"({nf['kinds']}) starting at step {nf['first_step']}."
                        ),
                    }
                )

            if r["state"] == "crashed":
                findings.append(
                    {
                        "code": "CRASHED",
                        "severity": "ERROR",
                        "run_id": r["run_id"],
                        "run_name": r["name"],
                        "metric": "",
                        "step": r["num_steps"],
                        "message": f"{label}: exited with non-zero code {r['exit_code']}.",
                    }
                )

            if r["num_steps"] < min_steps:
                findings.append(
                    {
                        "code": "ZERO_STEPS",
                        "severity": "WARN",
                        "run_id": r["run_id"],
                        "run_name": r["name"],
                        "metric": "",
                        "step": r["num_steps"],
                        "message": f"{label}: logged only {r['num_steps']} step(s) (expected >= {min_steps}).",
                    }
                )

            if r["warnings"]:
                findings.append(
                    {
                        "code": "PARSE_WARNING",
                        "severity": "WARN",
                        "run_id": r["run_id"],
                        "run_name": r["name"],
                        "metric": "",
                        "step": r["num_steps"],
                        "message": f"{label}: {len(r['warnings'])} .wandb read warning(s) (e.g. {r['warnings'][0]}).",
                    }
                )

            # Loss spike detector on lower-is-better metrics
            loss_metrics = [m for m in self.list_metrics(run_uids=[uid]) if is_lower_better_metric(m)]
            if loss_metrics and spike_factor > 1.0:
                series = self.query_series(loss_metrics, run_uids=[uid], x_axis="step", max_points=0)
                for m in loss_metrics:
                    pts = series.get(m, {}).get(uid, [])
                    if len(pts) < 6:
                        continue
                    window: list[float] = []
                    for step_f, val in pts:
                        if len(window) >= 5:
                            med = statistics.median(window[-20:])
                            if med > 0.0 and val > med * spike_factor and (val - med) > 0.1:
                                findings.append(
                                    {
                                        "code": "LOSS_SPIKE",
                                        "severity": "WARN",
                                        "run_id": r["run_id"],
                                        "run_name": r["name"],
                                        "metric": m,
                                        "step": int(step_f),
                                        "message": (
                                            f"{label}: `{m}` spiked to {val:.4g} at step {int(step_f)} "
                                            f"({val / med:.1f}x trailing median {med:.4g})."
                                        ),
                                    }
                                )
                                break
                        window.append(val)

        errors = sum(1 for f in findings if f["severity"] == "ERROR")
        warnings = sum(1 for f in findings if f["severity"] == "WARN")
        return {
            "ok": errors == 0,
            "runs_checked": len(runs),
            "errors": errors,
            "warnings": warnings,
            "findings": findings,
        }

    def analyze_sweep(
        self,
        metric: str | None = None,
        *,
        goal: str | None = None,
        agg: str = "last",
        project: str | None = None,
        run_group: str | None = None,
        filters: list[str] | None = None,
        uids: list[str] | None = None,
    ) -> dict[str, Any]:
        """Compute zero-dependency hyperparameter importance (Spearman/Pearson & categorical eta^2)."""
        runs = self.list_runs(project=project, run_group=run_group, uids=uids, filters=filters)
        run_uids = [r["uid"] for r in runs]
        available_metrics = self.list_metrics(run_uids=run_uids)

        target_metric = metric
        if not target_metric:
            for cand in ("eval/loss", "val/loss", "eval/acc", "val/acc", "train/loss", "loss"):
                if cand in available_metrics:
                    target_metric = cand
                    break
            if not target_metric and available_metrics:
                target_metric = available_metrics[0]

        if not target_metric or not runs:
            return {
                "metric": target_metric or "",
                "goal": goal or "min",
                "agg": agg,
                "available_metrics": available_metrics,
                "total_runs": len(runs),
                "matched_runs": 0,
                "best_runs": [],
                "parameters": [],
            }

        eff_goal = goal if goal in {"min", "max"} else ("min" if is_lower_better_metric(target_metric) else "max")
        eff_agg = agg if agg in {"last", "best", "min", "max"} else "last"

        series = self.query_series([target_metric], run_uids=run_uids, x_axis="step", max_points=0).get(target_metric, {})
        scored_runs: list[dict[str, Any]] = []
        for r in runs:
            pts = series.get(r["uid"], [])
            if not pts:
                continue
            ys = [p[1] for p in pts if math.isfinite(p[1])]
            if not ys:
                continue
            if eff_agg == "min" or (eff_agg == "best" and eff_goal == "min"):
                y_val = min(ys)
            elif eff_agg == "max" or (eff_agg == "best" and eff_goal == "max"):
                y_val = max(ys)
            else:
                y_val = ys[-1]
            flat_cfg = flatten_config(r["config"])
            scored_runs.append(
                {
                    "uid": r["uid"],
                    "run_id": r["run_id"],
                    "name": r["name"],
                    "state": r["state"],
                    "steps": r["num_steps"],
                    "value": y_val,
                    "flat_config": flat_cfg,
                }
            )

        scored_runs.sort(key=lambda x: x["value"] if eff_goal == "min" else -x["value"])

        all_keys = sorted({k for sr in scored_runs for k in sr["flat_config"]})
        parameters: list[dict[str, Any]] = []

        for key in all_keys:
            pairs = [(sr["flat_config"][key], sr["value"]) for sr in scored_runs if key in sr["flat_config"] and sr["flat_config"][key] is not None]
            if len(pairs) < 2:
                continue
            distinct_raw = {json.dumps(x, sort_keys=True, ensure_ascii=False) for x, _ in pairs}
            if len(distinct_raw) < 2:
                continue

            all_numeric = all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(float(x)) for x, _ in pairs)
            if all_numeric:
                xs = [float(x) for x, _ in pairs]
                ys = [float(y) for _, y in pairs]
                spearman = _spearman_corr(xs, ys)
                pearson = _pearson_corr(xs, ys)
                imp = abs(spearman) if spearman is not None else (abs(pearson) if pearson is not None else 0.0)
                corr_sign = spearman if spearman is not None else (pearson or 0.0)
                if imp < 0.05:
                    direction = "neutral"
                elif eff_goal == "min":
                    direction = "lower helps" if corr_sign > 0 else "higher helps"
                else:
                    direction = "higher helps" if corr_sign > 0 else "lower helps"

                # Group by value to report best observed value
                by_val: dict[float, list[float]] = {}
                for xv, yv in zip(xs, ys, strict=False):
                    by_val.setdefault(xv, []).append(yv)
                best_x = min(by_val, key=lambda v: statistics.fmean(by_val[v])) if eff_goal == "min" else max(by_val, key=lambda v: statistics.fmean(by_val[v]))
                parameters.append(
                    {
                        "key": key,
                        "kind": "numeric",
                        "importance": round(imp, 4),
                        "spearman": round(spearman, 4) if spearman is not None else None,
                        "pearson": round(pearson, 4) if pearson is not None else None,
                        "eta_sq": None,
                        "direction": direction,
                        "best_value": best_x,
                        "n_runs": len(pairs),
                        "distinct_values": len(by_val),
                    }
                )
            else:
                groups: dict[str, list[float]] = {}
                for xv, yv in pairs:
                    lbl = str(xv)
                    groups.setdefault(lbl, []).append(float(yv))
                eta_sq = _categorical_eta_sq(groups)
                means = {k: statistics.fmean(vs) for k, vs in groups.items()}
                best_cat = min(means, key=lambda k: means[k]) if eff_goal == "min" else max(means, key=lambda k: means[k])
                parameters.append(
                    {
                        "key": key,
                        "kind": "categorical",
                        "importance": round(eta_sq, 4),
                        "spearman": None,
                        "pearson": None,
                        "eta_sq": round(eta_sq, 4),
                        "direction": f"best: {best_cat}",
                        "best_value": best_cat,
                        "n_runs": len(pairs),
                        "distinct_values": len(groups),
                        "groups": [
                            {"label": k, "mean": round(means[k], 6), "count": len(groups[k])}
                            for k in sorted(means, key=lambda g: means[g] if eff_goal == "min" else -means[g])
                        ],
                    }
                )

        parameters.sort(key=lambda p: (-p["importance"], p["key"]))
        best_runs = [
            {
                "uid": sr["uid"],
                "run_id": sr["run_id"],
                "name": sr["name"],
                "state": sr["state"],
                "steps": sr["steps"],
                "value": sr["value"],
                "config": {p["key"]: sr["flat_config"].get(p["key"]) for p in parameters[:6]},
            }
            for sr in scored_runs[:10]
        ]

        return {
            "metric": target_metric,
            "goal": eff_goal,
            "agg": eff_agg,
            "available_metrics": available_metrics,
            "total_runs": len(runs),
            "matched_runs": len(scored_runs),
            "best_runs": best_runs,
            "parameters": parameters,
        }

    def aggregate_groups(
        self,
        *,
        by: str = "group",
        agg: str = "last",
        metric_pattern: str | None = None,
        sort_by: str | None = None,
        ascending: bool | None = None,
        project: str | None = None,
        run_group: str | None = None,
        filters: list[str] | None = None,
        uids: list[str] | None = None,
    ) -> dict[str, Any]:
        """Aggregate multi-seed runs by run group or config key (mean, sample std, min, max, 95% CI)."""
        runs = self.list_runs(project=project, run_group=run_group, uids=uids, filters=filters)
        run_uids = [r["uid"] for r in runs]
        all_metrics = self.list_metrics(run_uids=run_uids)
        if metric_pattern:
            try:
                rx = re.compile(metric_pattern)
                metrics = [m for m in all_metrics if rx.search(m)]
            except re.error:
                metrics = [m for m in all_metrics if metric_pattern in m]
        else:
            metrics = all_metrics

        if not runs:
            return {"by": by, "agg": agg, "metrics": metrics, "total_runs": 0, "groups": []}

        eff_agg = agg if agg in {"last", "best", "min", "max"} else "last"
        series_map = self.query_series(metrics, run_uids=run_uids, x_axis="step", max_points=0) if metrics else {}

        buckets: dict[str, list[dict[str, Any]]] = {}
        for r in runs:
            if by == "group":
                gkey = r.get("group") or "(ungrouped)"
            elif by == "project":
                gkey = r.get("project") or "(default)"
            elif by == "job_type":
                gkey = r.get("job_type") or "(none)"
            else:
                flat_cfg = flatten_config(r["config"])
                raw_v = flat_cfg.get(by)
                gkey = "(missing)" if raw_v is None else str(raw_v)
            buckets.setdefault(str(gkey), []).append(r)

        group_rows: list[dict[str, Any]] = []
        for gkey, gruns in buckets.items():
            m_stats: dict[str, dict[str, Any]] = {}
            for m in metrics:
                lower_better = is_lower_better_metric(m)
                vals: list[float] = []
                for r in gruns:
                    pts = series_map.get(m, {}).get(r["uid"], [])
                    ys = [p[1] for p in pts if math.isfinite(p[1])]
                    if not ys:
                        continue
                    if eff_agg == "min" or (eff_agg == "best" and lower_better):
                        vals.append(min(ys))
                    elif eff_agg == "max" or (eff_agg == "best" and not lower_better):
                        vals.append(max(ys))
                    else:
                        vals.append(ys[-1])
                if not vals:
                    continue
                n = len(vals)
                mean = sum(vals) / n
                std = math.sqrt(sum((x - mean) ** 2 for x in vals) / (n - 1)) if n > 1 else 0.0
                se = std / math.sqrt(n) if n > 1 else 0.0
                m_stats[m] = {
                    "n": n,
                    "mean": mean,
                    "std": std,
                    "se": se,
                    "ci95": 1.96 * se,
                    "min": min(vals),
                    "max": max(vals),
                }
            group_rows.append(
                {
                    "group": gkey,
                    "n_runs": len(gruns),
                    "run_ids": [r["run_id"] for r in gruns],
                    "avg_steps": round(sum(r["num_steps"] for r in gruns) / len(gruns), 1),
                    "metrics": m_stats,
                }
            )

        if sort_by and sort_by in metrics:
            asc = ascending if ascending is not None else is_lower_better_metric(sort_by)
            group_rows.sort(
                key=lambda g: (
                    g["metrics"].get(sort_by) is None,
                    (g["metrics"][sort_by]["mean"] if asc else -g["metrics"][sort_by]["mean"])
                    if sort_by in g["metrics"]
                    else 0.0,
                )
            )
        else:
            group_rows.sort(key=lambda g: (-g["n_runs"], g["group"]))

        return {
            "by": by,
            "agg": eff_agg,
            "metrics": metrics,
            "total_runs": len(runs),
            "groups": group_rows,
        }

    def resolve_media_path(self, run_uid: str, rel_path: str) -> Path | None:
        """Safely resolve a media file inside a run's `files/` directory (blocks path traversal)."""
        with self._lock:
            row = self._conn.execute("SELECT dir_path FROM runs WHERE uid = ?", (run_uid,)).fetchone()
        if row is None:
            return None
        files_root = (Path(row["dir_path"]) / "files").resolve()
        candidate = (files_root / rel_path).resolve()
        try:
            candidate.relative_to(files_root)
        except ValueError:
            return None
        if not _safe_is_file(candidate):
            return None
        return candidate


# --- Zero-dependency config flattening, filtering, and sweep statistics ---


def flatten_config(cfg: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """Flatten nested config dicts into dotted keys (skipping private `_` keys)."""
    out: dict[str, Any] = {}
    for k, v in cfg.items():
        if str(k).startswith("_"):
            continue
        full = f"{prefix}.{k}" if prefix else str(k)
        if isinstance(v, dict):
            out.update(flatten_config(v, full))
        elif isinstance(v, (list, tuple)):
            out[full] = json.dumps(v, ensure_ascii=False)
        else:
            out[full] = v
    return out


_FILTER_RE = re.compile(r"^\s*([A-Za-z0-9_.\-/]+)\s*(>=|<=|!=|==|=|>|<)\s*(.+?)\s*$")


def _parse_filter_num(val: Any) -> float | None:
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val) if math.isfinite(float(val)) else None
    try:
        f = float(str(val))
        return f if math.isfinite(f) else None
    except ValueError:
        return None


def match_config_filters(run: dict[str, Any], filters: list[str]) -> bool:
    """Return True if a run satisfies all `key<op>value` filter expressions."""
    if not filters:
        return True
    flat = flatten_config(run.get("config") or {})
    for expr in filters:
        m = _FILTER_RE.match(expr)
        if not m:
            continue
        key, op, raw_rhs = m.groups()
        if key == "tag":
            tags = [str(t).lower() for t in (run.get("tags") or [])]
            has_tag = raw_rhs.lower() in tags
            if op in {"=", "=="} and not has_tag:
                return False
            if op == "!=" and has_tag:
                return False
            continue
        if key in {"state", "group", "project", "name", "run_id"}:
            lhs: Any = run.get(key)
        else:
            lhs = flat.get(key)
        if lhs is None:
            if op == "!=":
                continue
            return False

        if op in {">=", "<=", ">", "<"}:
            lf = _parse_filter_num(lhs)
            rf = _parse_filter_num(raw_rhs)
            if lf is None or rf is None:
                return False
            if op == ">=" and not (lf >= rf):
                return False
            if op == "<=" and not (lf <= rf):
                return False
            if op == ">" and not (lf > rf):
                return False
            if op == "<" and not (lf < rf):
                return False
        else:
            lf = _parse_filter_num(lhs)
            rf = _parse_filter_num(raw_rhs)
            if lf is not None and rf is not None:
                eq = math.isclose(lf, rf, rel_tol=1e-9, abs_tol=1e-12)
            else:
                eq = str(lhs).strip().lower() == raw_rhs.strip().lower()
            if op in {"=", "=="} and not eq:
                return False
            if op == "!=" and eq:
                return False
    return True


def _average_ranks(values: list[float]) -> list[float]:
    indexed = sorted(enumerate(values), key=lambda kv: kv[1])
    ranks = [0.0] * len(values)
    i = 0
    n = len(indexed)
    while i < n:
        j = i + 1
        while j < n and indexed[j][1] == indexed[i][1]:
            j += 1
        avg_rank = (i + j - 1) / 2.0 + 1.0
        for k in range(i, j):
            ranks[indexed[k][0]] = avg_rank
        i = j
    return ranks


def _pearson_corr(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 2 or len(ys) != n:
        return None
    mx = statistics.fmean(xs)
    my = statistics.fmean(ys)
    dx = [x - mx for x in xs]
    dy = [y - my for y in ys]
    vx = sum(a * a for a in dx)
    vy = sum(b * b for b in dy)
    if vx <= 0.0 or vy <= 0.0:
        return None
    return max(-1.0, min(1.0, sum(a * b for a, b in zip(dx, dy, strict=False)) / math.sqrt(vx * vy)))


def _spearman_corr(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 2 or len(xs) != len(ys):
        return None
    return _pearson_corr(_average_ranks(xs), _average_ranks(ys))


def _categorical_eta_sq(groups: dict[str, list[float]]) -> float:
    all_vals = [v for vs in groups.values() for v in vs]
    if len(all_vals) < 2:
        return 0.0
    grand = statistics.fmean(all_vals)
    ss_total = sum((v - grand) ** 2 for v in all_vals)
    if ss_total <= 0.0:
        return 0.0
    ss_between = sum(len(vs) * (statistics.fmean(vs) - grand) ** 2 for vs in groups.values() if vs)
    return max(0.0, min(1.0, ss_between / ss_total))


# --- Minimal zero-dependency PNG generator + realistic `.wandb` demo builder ---


def _make_demo_png(width: int, height: int, seed: int) -> bytes:
    """Create a valid RGB PNG gradient + pattern image using only Python stdlib `zlib`."""
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        for x in range(width):
            r = (x * 4 + seed * 37) % 256
            g = (y * 4 + seed * 61) % 256
            b = ((x ^ y) * 3 + seed * 89) % 256
            raw.extend((r, g, b))

    def _chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw), level=6)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def generate_demo_runs(out_dir: Path, *, num_steps: int = 200) -> list[Path]:
    """Generate 4 realistic offline `.wandb` runs with curves, system stats, images, tables & logs."""
    wandb_dir = out_dir / "wandb"
    wandb_dir.mkdir(parents=True, exist_ok=True)
    specs = [
        ("a1b2c3d4", "baseline-lr3e4", "baseline", 3e-4, 32, 1.00, 0.11, 11, 0),
        ("e5f6a7b8", "baseline-lr1e4", "baseline", 1e-4, 32, 1.12, 0.09, 22, 0),
        ("c9d0e1f2", "cosine-warmup-s1", "cosine-warmup", 5e-4, 64, 0.80, 0.07, 33, 0),
        ("f3a4b5c6", "cosine-warmup-s2", "cosine-warmup", 5e-4, 64, 0.76, 0.06, 44, 0),
    ]
    created: list[Path] = []
    base_ts = time.time() - 3600.0

    for idx, (rid, name, group, lr, bs, loss_scale, noise_amp, seed, exit_code) in enumerate(specs):
        rng = random.Random(seed)
        rdir = wandb_dir / f"offline-run-20261229_220{idx}00-{rid}"
        files_dir = rdir / "files"
        img_dir = files_dir / "media" / "images"
        tbl_dir = files_dir / "media" / "table"
        img_dir.mkdir(parents=True, exist_ok=True)
        tbl_dir.mkdir(parents=True, exist_ok=True)

        wpath = rdir / f"run-{rid}.wandb"
        writer = WandbWriter(wpath)
        t0 = base_ts + idx * 420.0
        writer.write_run(
            run_id=rid,
            project="vla-pretrain-demo",
            display_name=name,
            run_group=group,
            job_type="train",
            notes=f"Synthetic offline demo run ({group}, lr={lr}, bs={bs})",
            tags=["demo", group, f"bs{bs}"],
            host="workstation-01",
            start_time=t0,
            config={
                "lr": lr,
                "batch_size": bs,
                "scheduler": "cosine" if "cosine" in group else "constant",
                "warmup_steps": 25 if "cosine" in group else 0,
                "seed": seed,
                "model": {"arch": "vit-base", "layers": 12, "dropout": 0.1},
            },
        )
        writer.write_output(f"[init] starting {name} (lr={lr}, bs={bs})\n", timestamp=t0)

        best_eval = 0.0
        train_loss = 2.0
        for step in range(num_steps):
            frac = step / max(1, num_steps - 1)
            cur_lr = (
                lr * (0.5 * (1.0 + math.cos(math.pi * frac)))
                if "cosine" in group
                else lr
            )
            cur_noise = noise_amp * (1.0 - 0.65 * frac)
            train_loss = loss_scale * (2.2 * math.exp(-3.4 * frac) + 0.18) + rng.gauss(0, cur_noise)
            train_loss = max(0.05, train_loss)
            train_acc = min(0.99, 0.25 + 0.70 * (1.0 - math.exp(-3.2 * frac)) / loss_scale + rng.gauss(0, 0.012))
            grad_norm = max(0.05, 1.8 * math.exp(-2.0 * frac) + abs(rng.gauss(0, 0.10)))
            rt = step * 1.45
            row: dict[str, Any] = {
                "_step": step,
                "_runtime": rt,
                "_timestamp": t0 + rt,
                "train/loss": round(train_loss, 5),
                "train/acc": round(train_acc, 5),
                "train/grad_norm": round(grad_norm, 5),
                "optim/lr": round(cur_lr, 8),
                "optim/tokens_M": round((step + 1) * bs * 512 / 1e6, 4),
            }
            if step % 10 == 0 or step == num_steps - 1:
                eval_loss = train_loss * (1.08 if "cosine" in group else 1.18) + rng.gauss(0, 0.02)
                eval_acc = min(0.98, train_acc - (0.02 if "cosine" in group else 0.05) + rng.gauss(0, 0.008))
                best_eval = max(best_eval, eval_acc)
                row["eval/loss"] = round(max(0.05, eval_loss), 5)
                row["eval/acc"] = round(eval_acc, 5)

            if step in {0, num_steps // 2, num_steps - 1}:
                img_name = f"samples_{step}_{seed:02x}a1.png"
                (img_dir / img_name).write_bytes(_make_demo_png(80, 60, seed + step))
                row["media/samples"] = {
                    "_type": "image-file",
                    "path": f"media/images/{img_name}",
                    "caption": f"{name} @ step {step}",
                    "width": 80,
                    "height": 60,
                }

            writer.write_history(row, step=step)

            if step % 8 == 0:
                writer.write_stats(
                    {
                        "gpu.0.gpu": round(84.0 + rng.uniform(-6, 10), 1),
                        "gpu.0.memory": round(68.0 + idx * 3 + rng.uniform(-2, 2), 1),
                        "cpu": round(32.0 + rng.uniform(-5, 8), 1),
                        "memory": round(41.0 + rng.uniform(-1, 2), 1),
                    },
                    timestamp=t0 + rt,
                )

            if step % 50 == 0:
                writer.write_output(
                    f"[step {step:04d}] loss={train_loss:.4f} acc={train_acc:.4f} lr={cur_lr:.2e}\n",
                    timestamp=t0 + rt,
                )

        tbl_name = f"eval_preds_{num_steps - 1}_{seed:02x}b2.table.json"
        (tbl_dir / tbl_name).write_text(
            json.dumps(
                {
                    "columns": ["sample_id", "task", "pred_score", "passed"],
                    "data": [
                        [1, "pick_cube", round(best_eval, 3), True],
                        [2, "scan_barcode", round(best_eval - 0.04, 3), True],
                        [3, "place_bag", round(best_eval - 0.11, 3), best_eval > 0.85],
                    ],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        writer.write_summary({"best_eval_acc": round(best_eval, 5), "final_loss": round(train_loss, 5)})
        writer.write_exit(exit_code=exit_code, runtime=int(num_steps * 1.45))
        writer.flush()
        created.append(wpath)

    return created
