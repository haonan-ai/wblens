"""Exporters and migration bridges for wblens:
  - Self-contained interactive HTML report (strict CSP, zero CDN, optional base64 media)
  - Zero-dependency native TensorBoard `tfevents` binary writer (TFRecord + protobuf)
  - Tidy CSV and JSONL exporters
  - Trackio & SwanLab migration bundle + replay script generator
"""

from __future__ import annotations

import base64
import csv
import json
import mimetypes
import re
import struct
import time
from pathlib import Path
from typing import Any

from . import __version__
from .datastore import crc32c, mask_crc32c
from .index import RunStore
from .proto import (
    encode_field_bytes,
    encode_field_double,
    encode_field_float,
    encode_field_string,
    encode_field_varint,
)
from .ui import render_dashboard_html


def _safe_dirname(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", name.strip()).strip("._-")
    return cleaned[:80] or "run"


def build_static_report_html(
    store: RunStore,
    *,
    title: str = "wblens Offline Experiment Report",
    run_uids: list[str] | None = None,
    metric_pattern: str | None = None,
    max_points: int = 800,
    embed_media: bool = True,
    max_media_bytes: int = 256 * 1024,
    max_media_items: int = 40,
) -> str:
    """Build a standalone, zero-CDN interactive HTML report from indexed `.wandb` runs."""
    runs = store.list_runs(uids=run_uids)
    uids = [r["uid"] for r in runs]
    metrics = store.list_metrics(run_uids=uids, pattern=metric_pattern)
    sys_metrics = store.list_system_metrics(run_uids=uids)
    series = store.query_series(metrics, run_uids=uids, x_axis="step", max_points=max_points)
    sys_series = store.query_system_series(sys_metrics, run_uids=uids, max_points=min(max_points, 500))

    media_out: list[dict[str, Any]] = []
    if embed_media and uids:
        raw_media = store.query_media(run_uids=uids)[:max_media_items]
        for item in raw_media:
            entry = dict(item)
            fpath = store.resolve_media_path(entry["run_uid"], entry["rel_path"])
            if fpath is None:
                continue
            try:
                sz = fpath.stat().st_size
            except OSError:
                continue
            if entry["kind"] == "table" and sz <= max_media_bytes:
                try:
                    entry["table_data"] = json.loads(fpath.read_text(encoding="utf-8", errors="replace"))
                    media_out.append(entry)
                except (OSError, json.JSONDecodeError):
                    pass
            elif entry["kind"] == "image" and sz <= max_media_bytes:
                ctype, _ = mimetypes.guess_type(fpath.name)
                b64 = base64.b64encode(fpath.read_bytes()).decode("ascii")
                entry["data_uri"] = f"data:{ctype or 'image/png'};base64,{b64}"
                media_out.append(entry)

    logs_out: dict[str, list[dict[str, Any]]] = {}
    for uid in uids[:12]:
        logs_out[uid] = store.query_logs(uid, tail=200)

    payload = {
        "runs": runs,
        "metrics": metrics,
        "sys_metrics": sys_metrics,
        "series": series,
        "sys_series": sys_series,
        "media": media_out,
        "logs": logs_out,
        "health": store.check_runs(),
        "sweep": store.analyze_sweep(uids=uids if uids else None),
    }
    return render_dashboard_html(
        title=title,
        embedded_data=payload,
        poll_interval_s=0,
        version=__version__,
    )


# --- Zero-dependency TensorBoard TFRecord + Event protobuf writer ---


def _pack_tfrecord(payload: bytes) -> bytes:
    len_bytes = struct.pack("<Q", len(payload))
    len_crc = struct.pack("<I", mask_crc32c(crc32c(len_bytes)))
    data_crc = struct.pack("<I", mask_crc32c(crc32c(payload)))
    return len_bytes + len_crc + payload + data_crc


def _encode_tf_event_header(wall_time: float) -> bytes:
    # Event { double wall_time = 1; string file_version = 3; }
    return encode_field_double(1, wall_time) + encode_field_string(3, "brain.Event:2")


def _encode_tf_scalar_event(wall_time: float, step: int, tag: str, value: float) -> bytes:
    # Summary.Value { string tag = 1; float simple_value = 2; }
    val_msg = encode_field_string(1, tag) + encode_field_float(2, value)
    # Summary { repeated Value value = 1; }
    sum_msg = encode_field_bytes(1, val_msg)
    # Event { double wall_time = 1; int64 step = 2; Summary summary = 5; }
    return (
        encode_field_double(1, wall_time)
        + encode_field_varint(2, step)
        + encode_field_bytes(5, sum_msg)
    )


def export_tensorboard(
    store: RunStore,
    out_dir: Path,
    *,
    run_uids: list[str] | None = None,
    metric_pattern: str | None = None,
) -> dict[str, Any]:
    """Export runs to native TensorBoard `events.out.tfevents.*` files (zero dependencies)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    runs = store.list_runs(uids=run_uids)
    written_files: list[str] = []
    total_events = 0

    for run in runs:
        uid = run["uid"]
        run_dir = out_dir / _safe_dirname(f"{run['project']}_{run['name']}_{run['run_id']}")
        run_dir.mkdir(parents=True, exist_ok=True)
        ts_int = int(run["start_time"] or time.time())
        ev_path = run_dir / f"events.out.tfevents.{ts_int}.wblens.0.0"

        metrics = store.list_metrics(run_uids=[uid], pattern=metric_pattern)
        series = store.query_series(metrics, run_uids=[uid], x_axis="step", max_points=0)
        ts_series = store.query_series(metrics, run_uids=[uid], x_axis="timestamp", max_points=0)

        buf = bytearray()
        buf.extend(_pack_tfrecord(_encode_tf_event_header(float(ts_int))))
        count = 0

        for m in metrics:
            pts = series.get(m, {}).get(uid, [])
            tpts = ts_series.get(m, {}).get(uid, [])
            for idx, (step_f, val) in enumerate(pts):
                wt = tpts[idx][0] if idx < len(tpts) else float(ts_int) + idx
                buf.extend(_pack_tfrecord(_encode_tf_scalar_event(wt, int(step_f), m, float(val))))
                count += 1

        ev_path.write_bytes(bytes(buf))
        written_files.append(str(ev_path))
        total_events += count

    return {
        "format": "tensorboard",
        "runs": len(runs),
        "events": total_events,
        "files": written_files,
        "out_dir": str(out_dir),
    }


def export_csv(
    store: RunStore,
    out_dir: Path,
    *,
    run_uids: list[str] | None = None,
    metric_pattern: str | None = None,
) -> dict[str, Any]:
    """Export runs to tidy CSV (`metrics.csv` + `runs.json`)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    runs = store.list_runs(uids=run_uids)
    uids = [r["uid"] for r in runs]
    metrics = store.list_metrics(run_uids=uids, pattern=metric_pattern)
    step_series = store.query_series(metrics, run_uids=uids, x_axis="step", max_points=0)
    rt_series = store.query_series(metrics, run_uids=uids, x_axis="runtime", max_points=0)

    run_by_uid = {r["uid"]: r for r in runs}
    csv_path = out_dir / "metrics.csv"
    rows_written = 0

    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["project", "run_id", "run_name", "group", "metric", "step", "runtime_s", "value"])
        for m in metrics:
            for uid, pts in step_series.get(m, {}).items():
                r = run_by_uid[uid]
                rpts = rt_series.get(m, {}).get(uid, [])
                for idx, (step_f, val) in enumerate(pts):
                    rt = rpts[idx][0] if idx < len(rpts) else 0.0
                    writer.writerow([r["project"], r["run_id"], r["name"], r["group"], m, int(step_f), rt, val])
                    rows_written += 1

    meta_path = out_dir / "runs.json"
    meta_path.write_text(json.dumps(runs, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "format": "csv",
        "runs": len(runs),
        "rows": rows_written,
        "files": [str(csv_path), str(meta_path)],
        "out_dir": str(out_dir),
    }


def export_jsonl(
    store: RunStore,
    out_dir: Path,
    *,
    run_uids: list[str] | None = None,
    metric_pattern: str | None = None,
) -> dict[str, Any]:
    """Export one normalized JSONL file per run plus `runs.json`."""
    out_dir.mkdir(parents=True, exist_ok=True)
    runs = store.list_runs(uids=run_uids)
    written_files: list[str] = []
    total_rows = 0

    for run in runs:
        uid = run["uid"]
        metrics = store.list_metrics(run_uids=[uid], pattern=metric_pattern)
        step_series = store.query_series(metrics, run_uids=[uid], x_axis="step", max_points=0)

        by_step: dict[int, dict[str, Any]] = {}
        for m in metrics:
            for step_f, val in step_series.get(m, {}).get(uid, []):
                st = int(step_f)
                by_step.setdefault(st, {"_step": st})[m] = val

        jpath = out_dir / f"{_safe_dirname(run['name'] + '_' + run['run_id'])}.jsonl"
        with jpath.open("w", encoding="utf-8") as fh:
            for st in sorted(by_step):
                fh.write(json.dumps(by_step[st], ensure_ascii=False) + "\n")
                total_rows += 1
        written_files.append(str(jpath))

    meta_path = out_dir / "runs.json"
    meta_path.write_text(json.dumps(runs, ensure_ascii=False, indent=2), encoding="utf-8")
    written_files.append(str(meta_path))
    return {
        "format": "jsonl",
        "runs": len(runs),
        "rows": total_rows,
        "files": written_files,
        "out_dir": str(out_dir),
    }


def export_tracker_bridge(
    store: RunStore,
    out_dir: Path,
    *,
    target: str,
    run_uids: list[str] | None = None,
    metric_pattern: str | None = None,
) -> dict[str, Any]:
    """Generate a self-contained Trackio or SwanLab migration bundle (`bundle.json` + replay script)."""
    if target not in {"trackio", "swanlab"}:
        raise ValueError(f"Unsupported migration target: {target}")

    out_dir.mkdir(parents=True, exist_ok=True)
    runs = store.list_runs(uids=run_uids)
    bundle_runs: list[dict[str, Any]] = []

    for run in runs:
        uid = run["uid"]
        metrics = store.list_metrics(run_uids=[uid], pattern=metric_pattern)
        step_series = store.query_series(metrics, run_uids=[uid], x_axis="step", max_points=0)
        steps_map: dict[int, dict[str, float]] = {}
        for m in metrics:
            for step_f, val in step_series.get(m, {}).get(uid, []):
                steps_map.setdefault(int(step_f), {})[m] = val
        bundle_runs.append(
            {
                "run_id": run["run_id"],
                "project": run["project"],
                "name": run["name"],
                "group": run["group"],
                "tags": run["tags"],
                "notes": run["notes"],
                "config": run["config"],
                "summary": run["summary"],
                "steps": [{"step": s, "metrics": steps_map[s]} for s in sorted(steps_map)],
            }
        )

    bundle_path = out_dir / "wblens_bundle.json"
    bundle_path.write_text(json.dumps({"runs": bundle_runs}, ensure_ascii=False, indent=2), encoding="utf-8")

    if target == "trackio":
        script_name = "import_to_trackio.py"
        script_src = '''#!/usr/bin/env python3
"""Replay exported offline .wandb runs into local Trackio (Hugging Face)."""
import json
from pathlib import Path
import trackio

bundle = json.loads((Path(__file__).parent / "wblens_bundle.json").read_text(encoding="utf-8"))
for run in bundle["runs"]:
    trackio.init(
        project=run["project"] or "migrated-wandb",
        name=run["name"],
        group=run["group"] or None,
        config=run["config"] or {},
    )
    for row in run["steps"]:
        trackio.log(row["metrics"], step=row["step"])
    trackio.finish()
print(f"Imported {len(bundle['runs'])} run(s) into Trackio. Run `trackio show` to view.")
'''
    else:
        script_name = "import_to_swanlab.py"
        script_src = '''#!/usr/bin/env python3
"""Replay exported offline .wandb runs into SwanLab (local or cloud)."""
import json
import os
from pathlib import Path
import swanlab

mode = os.environ.get("SWANLAB_MODE", "local")
bundle = json.loads((Path(__file__).parent / "wblens_bundle.json").read_text(encoding="utf-8"))
for run in bundle["runs"]:
    swanlab.init(
        project=run["project"] or "migrated-wandb",
        experiment_name=run["name"],
        description=run["notes"] or "",
        tags=run["tags"] or None,
        config=run["config"] or {},
        mode=mode,
    )
    for row in run["steps"]:
        swanlab.log(row["metrics"], step=row["step"])
    swanlab.finish()
print(f"Imported {len(bundle['runs'])} run(s) into SwanLab (mode={mode}). Run `swanlab watch` to view.")
'''

    script_path = out_dir / script_name
    script_path.write_text(script_src, encoding="utf-8")
    try:
        script_path.chmod(0o755)
    except OSError:
        pass

    return {
        "format": target,
        "runs": len(bundle_runs),
        "files": [str(bundle_path), str(script_path)],
        "out_dir": str(out_dir),
        "next_cmd": f"uv run --with {target} python3 {script_path}",
    }
