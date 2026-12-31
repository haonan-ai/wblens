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
    store = RunStore(root, db_path=_resolve_cache_db(root, args.cache))
    try:
        store.scan()
        runs = store.list_runs(project=args.project, run_group=args.group, filters=args.filter)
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
    store = RunStore(root, db_path=_resolve_cache_db(root, args.cache))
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
    if args.markdown:
        print(f"## wblens diff: `{ra['name']}` vs `{rb['name']}`\n")
        print(f"- **A**: `{ra['name']}` (`{ra['run_id']}`, {ra['steps']} steps, `{ra['state']}`)")
        print(f"- **B**: `{rb['name']}` (`{rb['run_id']}`, {rb['steps']} steps, `{rb['state']}`)\n")
        print(f"### Config Differences ({len(diff['config_diff'])})\n")
        if diff["config_diff"]:
            print("| Key | A | B |")
            print("| :--- | :--- | :--- |")
            for row in diff["config_diff"]:
                print(f"| `{row['key']}` | `{_fmt_val(row['a'])}` | `{_fmt_val(row['b'])}` |")
        else:
            print("*(identical configs)*")
        print(f"\n### Scalar Metrics ({len(diff['metrics_diff'])})\n")
        if diff["metrics_diff"]:
            print("| Metric | A (last) | B (last) | Delta | Change |")
            print("| :--- | ---: | ---: | ---: | ---: |")
            for row in diff["metrics_diff"]:
                delta_s = _fmt_val(row["delta"]) if row["delta"] is not None else "-"
                pct_s = f"{row['pct_change']:+.1f}%" if row["pct_change"] is not None else "-"
                print(
                    f"| `{row['metric']}` | {_fmt_val(row['a_last'])} | {_fmt_val(row['b_last'])} | {delta_s} | {pct_s} |"
                )
        return 0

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


def _latex_escape(s: str) -> str:
    return s.replace("\\", "\\textbackslash{}").replace("_", "\\_").replace("%", "\\%").replace("&", "\\&")


def _cmd_group(args: argparse.Namespace) -> int:
    from .index import is_lower_better_metric

    root = Path(args.path).expanduser()
    store = RunStore(root, db_path=_resolve_cache_db(root, args.cache))
    asc: bool | None = True if args.asc else (False if args.desc else None)
    try:
        store.scan()
        data = store.aggregate_groups(
            by=args.by,
            agg=args.agg,
            metric_pattern=args.metrics,
            sort_by=args.sort_by,
            ascending=asc,
            project=args.project,
            run_group=args.group,
            filters=args.filter,
        )
    finally:
        store.close()

    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    groups = data["groups"]
    if not groups:
        print(f"No .wandb runs found under {root}")
        return 0

    metric_cols = data["metrics"][: args.max_metrics]
    if args.sort_by and args.sort_by in data["metrics"] and args.sort_by not in metric_cols:
        metric_cols = [args.sort_by] + metric_cols[:-1]

    # Identify best group per metric for optional bolding in LaTeX
    best_by_metric: dict[str, str] = {}
    for m in metric_cols:
        cands = [(g["group"], g["metrics"][m]["mean"]) for g in groups if m in g["metrics"]]
        if cands:
            lb = is_lower_better_metric(m)
            best_by_metric[m] = (min(cands, key=lambda x: x[1]) if lb else max(cands, key=lambda x: x[1]))[0]

    if args.latex:
        cols_spec = "l r " + " ".join(["r"] * len(metric_cols))
        print("\\begin{tabular}{" + cols_spec + "}")
        print("\\toprule")
        hdr = [_latex_escape(args.by), "Seeds"] + [_latex_escape(m) for m in metric_cols]
        print(" & ".join(hdr) + " \\\\")
        print("\\midrule")
        for g in groups:
            cells = [_latex_escape(g["group"]), str(g["n_runs"])]
            for m in metric_cols:
                st = g["metrics"].get(m)
                if not st:
                    cells.append("--")
                else:
                    s_val = f"{_fmt_val(st['mean'])} $\\pm$ {_fmt_val(st['std'])}"
                    if best_by_metric.get(m) == g["group"] and len(groups) > 1:
                        s_val = f"\\textbf{{{s_val}}}"
                    cells.append(s_val)
            print(" & ".join(cells) + " \\\\")
        print("\\bottomrule")
        print("\\end{tabular}")
        return 0

    if args.markdown:
        headers = [f"`{args.by}`", "Seeds"] + [f"`{m}` (mean ± std)" for m in metric_cols]
        print("| " + " | ".join(headers) + " |")
        print("| " + " | ".join([":---", "---:"] + ["---:"] * len(metric_cols)) + " |")
        for g in groups:
            cells = [f"`{g['group']}`", str(g["n_runs"])]
            for m in metric_cols:
                st = g["metrics"].get(m)
                cells.append(f"{_fmt_val(st['mean'])} ± {_fmt_val(st['std'])}" if st else "-")
            print("| " + " | ".join(cells) + " |")
        return 0

    print(f"wblens group — by={data['by']} (agg={data['agg']}, {data['total_runs']} runs -> {len(groups)} groups)")
    hdr = f"{data['by'].upper()[:20]:<22} {'SEEDS':>5}" + "".join(f" {m[:20]:>22}" for m in metric_cols)
    print(hdr)
    print("-" * len(hdr))
    for g in groups:
        line = f"{g['group'][:22]:<22} {g['n_runs']:>5}"
        for m in metric_cols:
            st = g["metrics"].get(m)
            cell = f"{_fmt_val(st['mean'])} ± {_fmt_val(st['std'])}" if st else "-"
            line += f" {cell:>22}"
        print(line)
    return 0


def _cmd_summary(args: argparse.Namespace) -> int:
    root = Path(args.path).expanduser()
    store = RunStore(root, db_path=_resolve_cache_db(root, args.cache))
    asc: bool | None = True if args.asc else (False if args.desc else None)
    try:
        store.scan()
        data = store.summarize_runs(
            project=args.project,
            run_group=args.group,
            metric_pattern=args.metrics,
            sort_by=args.sort_by,
            ascending=asc,
            sparkline_width=args.sparkline_width,
            filters=args.filter,
        )
    finally:
        store.close()

    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    runs = data["runs"]
    if not runs:
        print(f"No .wandb runs found under {root}")
        return 0

    cfg_cols = data["diff_config_keys"][: args.max_config_cols]
    metric_cols = data["metrics"][: args.max_metrics]
    if args.sort_by and args.sort_by in data["metrics"] and args.sort_by not in metric_cols:
        metric_cols = [args.sort_by] + metric_cols[:-1]

    if args.markdown:
        headers = ["Run", "State", "Steps"] + [f"`{k}`" for k in cfg_cols]
        for m in metric_cols:
            headers.append(f"`{m}`")
        print("| " + " | ".join(headers) + " |")
        print("| " + " | ".join([":---", ":---:", "---:"] + [":---"] * len(cfg_cols) + ["---:"] * len(metric_cols)) + " |")
        for r in runs:
            cells = [f"`{r['name']}`", r["state"], str(r["steps"])]
            for k in cfg_cols:
                cells.append(_fmt_val(r["diff_config"].get(k)))
            for m in metric_cols:
                ms = r["metrics"].get(m)
                if not ms:
                    cells.append("-")
                elif args.sparklines:
                    cells.append(f"{_fmt_val(ms['last'])} `{ms['sparkline']}`")
                else:
                    cells.append(_fmt_val(ms["last"]))
            print("| " + " | ".join(cells) + " |")
        return 0

    # Compact SSH-friendly terminal leaderboard with Unicode sparklines
    cols: list[tuple[str, int, bool]] = [("RUN", 22, False), ("STATE", 8, False), ("STEPS", 6, True)]
    for k in cfg_cols:
        cols.append((k[:14], 14, False))
    m_width = 10 + (args.sparkline_width + 1 if args.sparklines else 0)
    for m in metric_cols:
        cols.append((m[:m_width], max(len(m[:m_width]), m_width), True))

    hdr_line = "  ".join(f"{name:>{w}}" if right else f"{name:<{w}}" for name, w, right in cols)
    print(hdr_line)
    print("-" * len(hdr_line))
    for r in runs:
        row_cells = [
            f"{r['name'][:22]:<22}",
            f"{r['state'][:8]:<8}",
            f"{r['steps']:>6}",
        ]
        for k in cfg_cols:
            row_cells.append(f"{_fmt_val(r['diff_config'].get(k))[:14]:<14}")
        for idx_m, m in enumerate(metric_cols):
            w = cols[3 + len(cfg_cols) + idx_m][1]
            ms = r["metrics"].get(m)
            if not ms:
                txt = "-"
            elif args.sparklines:
                txt = f"{_fmt_val(ms['last'])} {ms['sparkline']}"
            else:
                txt = _fmt_val(ms["last"])
            row_cells.append(f"{txt:>{w}}")
        print("  ".join(row_cells))
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    root = Path(args.path).expanduser()
    store = RunStore(root, db_path=_resolve_cache_db(root, args.cache))
    try:
        store.scan()
        res = store.check_runs(
            project=args.project,
            run_group=args.group,
            spike_factor=args.spike_factor,
            min_steps=args.min_steps,
            filters=args.filter,
        )
    finally:
        store.close()

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(
            f"wblens check: {res['runs_checked']} run(s) checked — "
            f"{res['errors']} error(s), {res['warnings']} warning(s)"
        )
        for f in res["findings"]:
            print(f"  [{f['severity']:<5}] {f['code']:<13} {f['message']}")
        if not res["findings"]:
            print("  All runs look healthy (no NaN/Inf, crashes, zero-step runs, or loss spikes).")

    if args.fail_on_warn and (res["errors"] > 0 or res["warnings"] > 0):
        return 1
    if args.strict and res["errors"] > 0:
        return 1
    return 0


def _cmd_sweep(args: argparse.Namespace) -> int:
    root = Path(args.path).expanduser()
    store = RunStore(root, db_path=_resolve_cache_db(root, args.cache))
    try:
        store.scan()
        res = store.analyze_sweep(
            metric=args.metric,
            goal=args.goal,
            agg=args.agg,
            project=args.project,
            run_group=args.group,
            filters=args.filter,
        )
    finally:
        store.close()

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if not res["metric"] or res["matched_runs"] == 0:
        print(f"No runs with scalar metric `{args.metric or '(auto)'}` found under {root}")
        return 0

    params = res["parameters"][: args.top]
    if args.markdown:
        print(f"## wblens sweep: `{res['metric']}` ({res['goal']}, agg=`{res['agg']}`, n={res['matched_runs']})\n")
        if params:
            print("| Parameter | Kind | Importance | Stat | Direction | Best Value |")
            print("| :--- | :---: | ---: | :--- | :--- | :--- |")
            for p in params:
                stat = (
                    f"rho={p['spearman']:+.3f} (r={p['pearson']:+.3f})"
                    if p["kind"] == "numeric" and p["spearman"] is not None and p["pearson"] is not None
                    else (f"eta²={p['eta_sq']:.3f}" if p["eta_sq"] is not None else "-")
                )
                print(
                    f"| `{p['key']}` | {p['kind']} | {p['importance']:.3f} | {stat} | {p['direction']} | `{_fmt_val(p['best_value'])}` |"
                )
        else:
            print("*(no varying hyperparameters across matched runs)*")
        if res["best_runs"]:
            print("\n### Top Runs\n")
            print(f"| Rank | Run | `{res['metric']}` ({res['agg']}) | Steps |")
            print("| :---: | :--- | ---: | ---: |")
            for idx, r in enumerate(res["best_runs"][:5], 1):
                print(f"| #{idx} | `{r['name']}` | {_fmt_val(r['value'])} | {r['steps']} |")
        return 0

    print(
        f"wblens sweep: target={res['metric']} (goal={res['goal']}, agg={res['agg']}, "
        f"runs={res['matched_runs']}/{res['total_runs']})"
    )
    if not params:
        print("  No varying hyperparameters found across matched runs.")
    else:
        print(f"\n  {'PARAMETER':<24} {'KIND':<11} {'IMPORTANCE':<20} {'STAT':<22} {'DIRECTION':<18} {'BEST'}")
        print("  " + "-" * 106)
        for p in params:
            bar_n = max(0, min(12, int(round(p["importance"] * 12))))
            bar = "█" * bar_n + "░" * (12 - bar_n)
            imp_str = f"{bar} {p['importance']:.2f}"
            if p["kind"] == "numeric" and p["spearman"] is not None:
                stat_str = f"rho={p['spearman']:+.2f} r={p['pearson']:+.2f}" if p["pearson"] is not None else f"rho={p['spearman']:+.2f}"
            elif p["eta_sq"] is not None:
                stat_str = f"eta2={p['eta_sq']:.2f} ({p['distinct_values']} grp)"
            else:
                stat_str = "-"
            print(
                f"  {p['key'][:24]:<24} {p['kind'][:11]:<11} {imp_str:<20} "
                f"{stat_str:<22} {p['direction'][:18]:<18} {_fmt_val(p['best_value'])}"
            )
    if res["best_runs"]:
        print(f"\n  Top runs by {res['metric']} ({res['agg']}):")
        for idx, r in enumerate(res["best_runs"][:5], 1):
            print(f"    #{idx}  {r['name']:<24}  {res['metric']}={_fmt_val(r['value']):<12}  steps={r['steps']}")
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
    p_ls.add_argument("--filter", action="append", default=None, help="Filter runs by config/meta (e.g. lr>=1e-4, scheduler=cosine, tag=demo)")
    p_ls.add_argument("--cache", default=None, help="Persistent SQLite cache path, or 'auto'")
    p_ls.add_argument("--json", action="store_true", help="Emit JSON output")
    p_ls.set_defaults(func=_cmd_ls)

    p_sum = sub.add_parser("summary", help="Print a multi-run leaderboard with sparklines or Markdown table")
    p_sum.add_argument("path", nargs="?", default=".", help="Root path to scan (default: .)")
    p_sum.add_argument("--project", default=None, help="Filter by project name")
    p_sum.add_argument("--group", default=None, help="Filter by run group")
    p_sum.add_argument("--filter", action="append", default=None, help="Filter runs by config/meta (repeatable)")
    p_sum.add_argument("--metrics", default=None, help="Regex filter for scalar metric names")
    p_sum.add_argument("--sort-by", default=None, help="Sort leaderboard by this metric's last value")
    p_sum.add_argument("--asc", action="store_true", help="Force ascending sort order")
    p_sum.add_argument("--desc", action="store_true", help="Force descending sort order")
    p_sum.add_argument("--max-metrics", type=int, default=4, help="Max metric columns to display (default: 4)")
    p_sum.add_argument("--max-config-cols", type=int, default=4, help="Max differing config columns (default: 4)")
    p_sum.add_argument("--sparkline-width", type=int, default=8, help="Sparkline character width (default: 8)")
    p_sum.add_argument("--no-sparklines", dest="sparklines", action="store_false", default=True, help="Hide Unicode sparklines")
    p_sum.add_argument("--markdown", "--md", action="store_true", help="Emit GitHub-Flavored Markdown table")
    p_sum.add_argument("--cache", default=None, help="Persistent SQLite cache path, or 'auto'")
    p_sum.add_argument("--json", action="store_true", help="Emit JSON output")
    p_sum.set_defaults(func=_cmd_summary)

    p_swp = sub.add_parser("sweep", help="Rank hyperparameter importance (Spearman/Pearson & eta^2) for a target metric")
    p_swp.add_argument("path", nargs="?", default=".", help="Root path to scan (default: .)")
    p_swp.add_argument("--metric", "-m", default=None, help="Target scalar metric (default: auto-select eval/loss or train/loss)")
    p_swp.add_argument("--goal", choices=["min", "max"], default=None, help="Optimization direction (default: inferred from metric name)")
    p_swp.add_argument("--agg", choices=["last", "best", "min", "max"], default="last", help="Per-run scalar aggregation (default: last)")
    p_swp.add_argument("--project", default=None, help="Filter by project name")
    p_swp.add_argument("--group", default=None, help="Filter by run group")
    p_swp.add_argument("--filter", action="append", default=None, help="Filter runs by config/meta (repeatable)")
    p_swp.add_argument("--top", type=int, default=12, help="Max parameters to display (default: 12)")
    p_swp.add_argument("--markdown", "--md", action="store_true", help="Emit GitHub-Flavored Markdown table")
    p_swp.add_argument("--cache", default=None, help="Persistent SQLite cache path, or 'auto'")
    p_swp.add_argument("--json", action="store_true", help="Emit JSON output")
    p_swp.set_defaults(func=_cmd_sweep)

    p_grp = sub.add_parser("group", help="Aggregate multi-seed runs by group or config key (mean ± std, Markdown/LaTeX)")
    p_grp.add_argument("path", nargs="?", default=".", help="Root path to scan (default: .)")
    p_grp.add_argument("--by", default="group", help="Group runs by 'group', 'project', 'job_type', or any config key (default: group)")
    p_grp.add_argument("--agg", choices=["last", "best", "min", "max"], default="last", help="Per-run scalar aggregation (default: last)")
    p_grp.add_argument("--project", default=None, help="Filter by project name")
    p_grp.add_argument("--group", default=None, help="Filter by run group")
    p_grp.add_argument("--filter", action="append", default=None, help="Filter runs by config/meta (repeatable)")
    p_grp.add_argument("--metrics", default=None, help="Regex filter for scalar metric names")
    p_grp.add_argument("--sort-by", default=None, help="Sort groups by this metric's mean")
    p_grp.add_argument("--asc", action="store_true", help="Force ascending sort order")
    p_grp.add_argument("--desc", action="store_true", help="Force descending sort order")
    p_grp.add_argument("--max-metrics", type=int, default=4, help="Max metric columns to display (default: 4)")
    p_grp.add_argument("--markdown", "--md", action="store_true", help="Emit GitHub-Flavored Markdown table")
    p_grp.add_argument("--latex", action="store_true", help="Emit paper-ready LaTeX booktabs tabular")
    p_grp.add_argument("--cache", default=None, help="Persistent SQLite cache path, or 'auto'")
    p_grp.add_argument("--json", action="store_true", help="Emit JSON output")
    p_grp.set_defaults(func=_cmd_group)

    p_chk = sub.add_parser("check", help="Detect NaN/Inf values, crashes, zero-step runs, and loss spikes")
    p_chk.add_argument("path", nargs="?", default=".", help="Root path to scan (default: .)")
    p_chk.add_argument("--project", default=None, help="Filter by project name")
    p_chk.add_argument("--group", default=None, help="Filter by run group")
    p_chk.add_argument("--filter", action="append", default=None, help="Filter runs by config/meta (repeatable)")
    p_chk.add_argument("--spike-factor", type=float, default=5.0, help="Loss spike multiplier over trailing median (default: 5.0)")
    p_chk.add_argument("--min-steps", type=int, default=1, help="Minimum expected logged steps (default: 1)")
    p_chk.add_argument("--strict", action="store_true", help="Exit 1 if any ERROR finding is detected")
    p_chk.add_argument("--fail-on-warn", action="store_true", help="Exit 1 if any ERROR or WARN finding is detected")
    p_chk.add_argument("--cache", default=None, help="Persistent SQLite cache path, or 'auto'")
    p_chk.add_argument("--json", action="store_true", help="Emit JSON output")
    p_chk.set_defaults(func=_cmd_check)

    p_ins = sub.add_parser("inspect", help="Inspect a single .wandb run's config, summary, metrics, and logs")
    p_ins.add_argument("path", help="Path to run directory / .wandb file, or run_id / name in cwd")
    p_ins.add_argument("--tail", type=int, default=40, help="Show last N log chunks (default: 40)")
    p_ins.add_argument("--json", action="store_true", help="Emit JSON output")
    p_ins.set_defaults(func=_cmd_inspect)

    p_diff = sub.add_parser("diff", help="Compare hyperparameters and metrics between two offline runs in terminal")
    p_diff.add_argument("run_a", help="Run A id, name, or uid")
    p_diff.add_argument("run_b", help="Run B id, name, or uid")
    p_diff.add_argument("--path", default=".", help="Root path to scan (default: .)")
    p_diff.add_argument("--markdown", "--md", action="store_true", help="Emit GitHub-Flavored Markdown tables")
    p_diff.add_argument("--cache", default=None, help="Persistent SQLite cache path, or 'auto'")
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
