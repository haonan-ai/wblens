"""Command-line interface for wblens."""

from __future__ import annotations

import argparse
import json
import socket
import sys
import webbrowser
from pathlib import Path
from typing import Any

from . import __version__
from .export import (
    build_static_report_html,
    export_csv,
    export_jsonl,
    export_tensorboard,
    export_tracker_bridge,
)
from .index import RunStore, generate_demo_runs
from .server import create_server


def _fmt_runtime(sec: float) -> str:
    if sec < 60:
        return f"{sec:.1f}s"
    if sec < 3600:
        return f"{int(sec // 60)}m{int(sec % 60):02d}s"
    return f"{sec / 3600:.1f}h"


def _fmt_val(v: Any) -> str:
    if v is None:
        return "-"
    if isinstance(v, float):
        a = abs(v)
        if a == 0:
            return "0"
        if a >= 1e5 or a < 1e-3:
            return f"{v:.3e}"
        return f"{v:.5g}"
    return str(v)


def _resolve_cache_db(root: Path, cache_arg: str | None) -> str:
    if not cache_arg:
        return ":memory:"
    if cache_arg == "auto":
        base = root if root.is_dir() else root.parent
        return str((base / ".wblens_cache.sqlite").resolve())
    return str(Path(cache_arg).expanduser().resolve())


def _cmd_ls(args: argparse.Namespace) -> int:
    root = Path(args.path).expanduser()
    store = RunStore(root)
    try:
        store.scan()
        runs = store.list_runs(project=args.project, run_group=args.group)
    finally:
        store.close()

    if args.json:
        print(json.dumps({"root": str(root.resolve()), "runs": runs}, ensure_ascii=False, indent=2))
        return 0

    if not runs:
        print(f"No .wandb runs found under {root}")
        return 0

    header = f"{'RUN_ID':<12} {'PROJECT':<18} {'NAME':<24} {'STATE':<9} {'STEPS':>6} {'METRICS':>7} {'TIME':>8} {'GROUP'}"
    print(header)
    print("-" * len(header))
    for r in runs:
        print(
            f"{r['run_id'][:12]:<12} "
            f"{r['project'][:18]:<18} "
            f"{r['name'][:24]:<24} "
            f"{r['state']:<9} "
            f"{r['num_steps']:>6} "
            f"{r['num_metrics']:>7} "
            f"{_fmt_runtime(r['runtime']):>8} "
            f"{r['group']}"
        )
    return 0


def _cmd_inspect(args: argparse.Namespace) -> int:
    target = Path(args.path).expanduser()
    store = RunStore(target if target.exists() else Path("."))
    try:
        store.scan()
        runs = store.list_runs(uids=None if target.exists() else [args.path])
        if not runs:
            print(f"Run not found: {args.path}", file=sys.stderr)
            return 2
        run = runs[0]
        uid = run["uid"]
        metrics = store.list_metrics(run_uids=[uid])
        sys_metrics = store.list_system_metrics(run_uids=[uid])
        media = store.query_media(run_uids=[uid])
        logs = store.query_logs(uid, tail=args.tail) if args.tail > 0 else []
    finally:
        store.close()

    payload: dict[str, Any] = {
        "run": run,
        "metrics": metrics,
        "system_metrics": sys_metrics,
        "media_count": len(media),
        "logs_tail": [entry["line"] for entry in logs],
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(f"Run:      {run['name']} (id={run['run_id']}, state={run['state']})")
    print(f"Project:  {run['project']}  Group: {run['group'] or '-'}  Host: {run['host'] or '-'}")
    print(f"Steps:    {run['num_steps']}  Metrics: {len(metrics)}  System: {len(sys_metrics)}  Media: {len(media)}")
    print(f"File:     {run['wandb_path']}")
    if run["config"]:
        print("\nConfig:")
        for k in sorted(run["config"]):
            print(f"  {k}: {run['config'][k]}")
    if run["summary"]:
        print("\nSummary:")
        for k in sorted(run["summary"]):
            if not k.startswith("_"):
                print(f"  {k}: {run['summary'][k]}")
    if metrics:
        print(f"\nScalar metrics ({len(metrics)}): {', '.join(metrics[:25])}")
    if logs:
        print(f"\nLogs (last {len(logs)} chunks):")
        print("".join(entry["line"] for entry in logs).rstrip())
    return 0


def _cmd_diff(args: argparse.Namespace) -> int:
    root = Path(args.path).expanduser()
    store = RunStore(root)
    try:
        store.scan()
        try:
            diff = store.diff_runs(args.run_a, args.run_b)
        except KeyError as exc:
            print(str(exc), file=sys.stderr)
            return 2
    finally:
        store.close()

    if args.json:
        print(json.dumps(diff, ensure_ascii=False, indent=2))
        return 0

    ra, rb = diff["run_a"], diff["run_b"]
    print(f"A: {ra['name']} ({ra['run_id']}, {ra['steps']} steps, {ra['state']})")
    print(f"B: {rb['name']} ({rb['run_id']}, {rb['steps']} steps, {rb['state']})")

    print(f"\nConfig Differences ({len(diff['config_diff'])}):")
    if diff["config_diff"]:
        print(f"  {'KEY':<28} {'A':<22} {'B':<22}")
        print("  " + "-" * 72)
        for row in diff["config_diff"]:
            print(f"  {row['key'][:28]:<28} {_fmt_val(row['a'])[:22]:<22} {_fmt_val(row['b'])[:22]:<22}")
    else:
        print("  (identical configs)")

    print(f"\nScalar Metrics ({len(diff['metrics_diff'])}):")
    if diff["metrics_diff"]:
        print(f"  {'METRIC':<26} {'A (last)':>12} {'B (last)':>12} {'DELTA':>12} {'CHANGE':>10}")
        print("  " + "-" * 76)
        for row in diff["metrics_diff"]:
            delta_s = _fmt_val(row["delta"]) if row["delta"] is not None else "-"
            pct_s = f"{row['pct_change']:+.1f}%" if row["pct_change"] is not None else "-"
            print(
                f"  {row['metric'][:26]:<26} "
                f"{_fmt_val(row['a_last']):>12} "
                f"{_fmt_val(row['b_last']):>12} "
                f"{delta_s:>12} "
                f"{pct_s:>10}"
            )
    return 0


def _cmd_watch(args: argparse.Namespace) -> int:
    root = Path(args.path).expanduser()
    host = "0.0.0.0" if args.allow_lan else args.host
    db_path = _resolve_cache_db(root, args.cache)
    store = RunStore(root, db_path=db_path)
    stats = store.scan()
    server = create_server(
        store,
        host=host,
        port=args.port,
        poll_interval_s=args.interval,
    )
    actual_port = server.server_address[1]
    local_url = f"http://127.0.0.1:{actual_port}"
    print(
        f"wblens v{__version__} serving {stats['total_runs']} run(s) "
        f"from {root.resolve()} (scanned in {stats['scan_ms']:.1f} ms)"
    )
    if db_path != ":memory:":
        print(f"SQLite cache: {db_path}")
    print(f"Local URL: {local_url}  (press Ctrl+C to stop)")
    if host == "0.0.0.0":
        try:
            lan_ip = socket.gethostbyname(socket.gethostname())
            print(f"LAN URL:   http://{lan_ip}:{actual_port}")
        except OSError:
            pass
    if args.open:
        webbrowser.open(local_url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped wblens server.")
    finally:
        server.server_close()
        store.close()
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    root = Path(args.path).expanduser()
    out_path = Path(args.output).expanduser()
    store = RunStore(root)
    try:
        store.scan()
        run_uids = [u for u in args.runs.split(",") if u] if args.runs else None
        html_doc = build_static_report_html(
            store,
            title=args.title or f"wblens Report — {root.resolve().name}",
            run_uids=run_uids,
            metric_pattern=args.metrics,
            max_points=args.max_points,
            embed_media=not args.no_media,
        )
    finally:
        store.close()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html_doc, encoding="utf-8")
    size_kb = out_path.stat().st_size / 1024.0
    print(f"Wrote self-contained HTML report: {out_path} ({size_kb:.1f} KiB)")
    return 0


def _cmd_convert(args: argparse.Namespace) -> int:
    root = Path(args.path).expanduser()
    out_dir = Path(args.output).expanduser()
    store = RunStore(root)
    try:
        store.scan()
        run_uids = [u for u in args.runs.split(",") if u] if args.runs else None
        if args.to == "tensorboard":
            res = export_tensorboard(store, out_dir, run_uids=run_uids, metric_pattern=args.metrics)
        elif args.to == "csv":
            res = export_csv(store, out_dir, run_uids=run_uids, metric_pattern=args.metrics)
        elif args.to == "jsonl":
            res = export_jsonl(store, out_dir, run_uids=run_uids, metric_pattern=args.metrics)
        elif args.to in {"trackio", "swanlab"}:
            res = export_tracker_bridge(
                store, out_dir, target=args.to, run_uids=run_uids, metric_pattern=args.metrics
            )
        else:
            print(f"Unknown format: {args.to}", file=sys.stderr)
            return 2
    finally:
        store.close()

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"Converted {res['runs']} run(s) to {res['format']} -> {res['out_dir']}")
        if res.get("next_cmd"):
            print(f"Next step: {res['next_cmd']}")
    return 0


def _cmd_demo(args: argparse.Namespace) -> int:
    out_dir = Path(args.output).expanduser()
    files = generate_demo_runs(out_dir, num_steps=args.steps)
    print(f"Generated {len(files)} synthetic offline .wandb run(s) in {out_dir / 'wandb'}")
    print(f"Launch dashboard: wblens watch {out_dir / 'wandb'}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="wblens",
        description="Zero-dependency local-first dashboard, HTML report builder & migration bridge for offline .wandb runs.",
    )
    parser.add_argument("--version", action="version", version=f"wblens {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_watch = sub.add_parser("watch", help="Start live local Web dashboard for offline .wandb runs")
    p_watch.add_argument("path", nargs="?", default=".", help="Directory containing wandb/ or offline-run-* (default: .)")
    p_watch.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    p_watch.add_argument("--allow-lan", action="store_true", help="Bind 0.0.0.0 so teammates on LAN can view")
    p_watch.add_argument("--port", type=int, default=8765, help="Port to listen on (default: 8765)")
    p_watch.add_argument("--interval", type=int, default=3, help="Auto-refresh interval in seconds, 0 to disable (default: 3)")
    p_watch.add_argument("--cache", default=None, help="Persistent SQLite cache path, or 'auto' for <root>/.wblens_cache.sqlite")
    p_watch.add_argument("--open", action="store_true", help="Open dashboard in default browser")
    p_watch.set_defaults(func=_cmd_watch)

    p_ls = sub.add_parser("ls", help="List discovered offline .wandb runs")
    p_ls.add_argument("path", nargs="?", default=".", help="Root path to scan (default: .)")
    p_ls.add_argument("--project", default=None, help="Filter by project name")
    p_ls.add_argument("--group", default=None, help="Filter by run group")
    p_ls.add_argument("--json", action="store_true", help="Emit JSON output")
    p_ls.set_defaults(func=_cmd_ls)

    p_ins = sub.add_parser("inspect", help="Inspect a single .wandb run's config, summary, metrics, and logs")
    p_ins.add_argument("path", help="Path to run directory / .wandb file, or run_id / name in cwd")
    p_ins.add_argument("--tail", type=int, default=40, help="Show last N log chunks (default: 40)")
    p_ins.add_argument("--json", action="store_true", help="Emit JSON output")
    p_ins.set_defaults(func=_cmd_inspect)

    p_diff = sub.add_parser("diff", help="Compare hyperparameters and metrics between two offline runs in terminal")
    p_diff.add_argument("run_a", help="Run A id, name, or uid")
    p_diff.add_argument("run_b", help="Run B id, name, or uid")
    p_diff.add_argument("--path", default=".", help="Root path to scan (default: .)")
    p_diff.add_argument("--json", action="store_true", help="Emit JSON output")
    p_diff.set_defaults(func=_cmd_diff)

    p_exp = sub.add_parser("export", help="Export a single-file self-contained interactive HTML report")
    p_exp.add_argument("path", nargs="?", default=".", help="Root path to scan (default: .)")
    p_exp.add_argument("-o", "--output", default="wblens-report.html", help="Output HTML file path")
    p_exp.add_argument("--runs", default=None, help="Comma-separated run IDs/names/UIDs to include")
    p_exp.add_argument("--metrics", default=None, help="Regex filter for scalar metric names")
    p_exp.add_argument("--max-points", type=int, default=800, help="Max LTTB points per curve (default: 800)")
    p_exp.add_argument("--title", default=None, help="Custom HTML report title")
    p_exp.add_argument("--no-media", action="store_true", help="Skip embedding image/table media")
    p_exp.set_defaults(func=_cmd_export)

    p_conv = sub.add_parser("convert", help="Convert offline .wandb runs to TensorBoard, CSV, JSONL, Trackio, or SwanLab")
    p_conv.add_argument("path", nargs="?", default=".", help="Root path to scan (default: .)")
    p_conv.add_argument("--to", required=True, choices=["tensorboard", "csv", "jsonl", "trackio", "swanlab"], help="Target format")
    p_conv.add_argument("-o", "--output", required=True, help="Output directory")
    p_conv.add_argument("--runs", default=None, help="Comma-separated run IDs/names/UIDs to include")
    p_conv.add_argument("--metrics", default=None, help="Regex filter for scalar metric names")
    p_conv.add_argument("--json", action="store_true", help="Emit JSON summary")
    p_conv.set_defaults(func=_cmd_convert)

    p_demo = sub.add_parser("demo", help="Generate realistic synthetic offline .wandb runs for testing")
    p_demo.add_argument("-o", "--output", default="./wblens-demo", help="Output directory (default: ./wblens-demo)")
    p_demo.add_argument("--steps", type=int, default=200, help="Number of training steps per run (default: 200)")
    p_demo.set_defaults(func=_cmd_demo)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
