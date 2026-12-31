"""Zero-dependency local HTTP dashboard server for wblens."""

from __future__ import annotations

import json
import mimetypes
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from . import __version__
from .export import build_static_report_html
from .index import RunStore
from .ui import CSP_POLICY, render_dashboard_html


def create_server(
    store: RunStore,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    poll_interval_s: int = 3,
) -> ThreadingHTTPServer:
    """Create a configured `ThreadingHTTPServer` bound to `host:port`."""

    class WbLensHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_bytes(
            self,
            body: bytes,
            *,
            content_type: str,
            status: int = HTTPStatus.OK,
            extra_headers: dict[str, str] | None = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", CSP_POLICY)
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, obj: Any, *, status: int = HTTPStatus.OK) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self._send_bytes(
                body,
                content_type="application/json; charset=utf-8",
                status=status,
                extra_headers={"Cache-Control": "no-store"},
            )

        def do_POST(self) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            if parsed.path == "/api/refresh":
                stats = store.scan()
                self._send_json({"ok": True, **stats})
                return
            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

        def do_GET(self) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            if path in {"/", "/index.html"}:
                html_doc = render_dashboard_html(
                    title=f"wblens — {store.root.name}",
                    poll_interval_s=poll_interval_s,
                    version=__version__,
                )
                self._send_bytes(html_doc.encode("utf-8"), content_type="text/html; charset=utf-8")
                return

            if path == "/favicon.ico":
                self._send_bytes(b"", content_type="image/x-icon", status=HTTPStatus.NO_CONTENT)
                return

            if path == "/api/health":
                self._send_json({"ok": True, "version": __version__, "root": str(store.root), **store.stats()})
                return

            if path == "/api/stats":
                self._send_json(store.stats())
                return

            if path == "/api/runs":
                self._send_json({"runs": store.list_runs(), "stats": store.stats()})
                return

            if path == "/api/metrics":
                pat = qs.get("pattern", [None])[0]
                self._send_json({"metrics": store.list_metrics(pattern=pat)})
                return

            if path == "/api/system_metrics":
                self._send_json({"metrics": store.list_system_metrics()})
                return

            if path == "/api/series":
                x_axis = qs.get("x_axis", ["step"])[0]
                max_pts = int(qs.get("max_points", ["800"])[0])
                max_pts = max(50, min(5000, max_pts))
                metrics_q = qs.get("metrics", [""])[0]
                metrics = [m for m in metrics_q.split(",") if m] if metrics_q else store.list_metrics()
                runs_q = qs.get("runs", [""])[0]
                run_uids = [u for u in runs_q.split(",") if u] if runs_q else None
                series = store.query_series(metrics, run_uids=run_uids, x_axis=x_axis, max_points=max_pts)
                self._send_json({"series": series, "x_axis": x_axis})
                return

            if path == "/api/system_series":
                max_pts = int(qs.get("max_points", ["600"])[0])
                max_pts = max(50, min(3000, max_pts))
                metrics = store.list_system_metrics()
                series = store.query_system_series(metrics, max_points=max_pts)
                self._send_json({"series": series})
                return

            if path == "/api/diff":
                a = qs.get("a", [""])[0]
                b = qs.get("b", [""])[0]
                if not a or not b:
                    self._send_json({"error": "Parameters 'a' and 'b' are required"}, status=HTTPStatus.BAD_REQUEST)
                    return
                try:
                    self._send_json(store.diff_runs(a, b))
                except KeyError as exc:
                    self._send_json({"error": str(exc)}, status=HTTPStatus.NOT_FOUND)
                return

            if path == "/api/check":
                try:
                    spike = float(qs.get("spike_factor", ["5.0"])[0])
                    min_st = int(qs.get("min_steps", ["1"])[0])
                except ValueError:
                    self._send_json({"error": "Invalid numeric parameter"}, status=HTTPStatus.BAD_REQUEST)
                    return
                self._send_json(
                    store.check_runs(
                        project=qs.get("project", [None])[0],
                        run_group=qs.get("group", [None])[0],
                        spike_factor=spike,
                        min_steps=min_st,
                    )
                )
                return

            if path == "/api/summary":
                asc_raw = qs.get("asc", [None])[0]
                asc_val: bool | None = None
                if asc_raw in {"1", "true", "yes"}:
                    asc_val = True
                elif asc_raw in {"0", "false", "no"}:
                    asc_val = False
                self._send_json(
                    store.summarize_runs(
                        project=qs.get("project", [None])[0],
                        run_group=qs.get("group", [None])[0],
                        metric_pattern=qs.get("metrics", [None])[0],
                        sort_by=qs.get("sort_by", [None])[0],
                        ascending=asc_val,
                        filters=qs.get("filter") or None,
                    )
                )
                return

            if path == "/api/sweep":
                runs_q = qs.get("runs", [""])[0]
                run_uids = [u for u in runs_q.split(",") if u] if runs_q else None
                self._send_json(
                    store.analyze_sweep(
                        metric=qs.get("metric", [None])[0],
                        goal=qs.get("goal", [None])[0],
                        agg=qs.get("agg", ["last"])[0],
                        project=qs.get("project", [None])[0],
                        run_group=qs.get("group", [None])[0],
                        filters=qs.get("filter") or None,
                        uids=run_uids,
                    )
                )
                return

            if path == "/api/media":
                items = store.query_media()
                enriched = []
                for item in items:
                    entry = dict(item)
                    if entry["kind"] == "table":
                        fpath = store.resolve_media_path(entry["run_uid"], entry["rel_path"])
                        if fpath is not None:
                            try:
                                entry["table_data"] = json.loads(fpath.read_text(encoding="utf-8", errors="replace"))
                            except (OSError, json.JSONDecodeError):
                                pass
                    enriched.append(entry)
                self._send_json({"media": enriched})
                return

            if path == "/api/logs":
                run_uid = qs.get("run_uid", [""])[0]
                tail = max(1, min(5000, int(qs.get("tail", ["500"])[0])))
                if not run_uid:
                    self._send_json({"logs": []})
                    return
                self._send_json({"logs": store.query_logs(run_uid, tail=tail)})
                return

            if path == "/api/export.html":
                html_doc = build_static_report_html(store, title=f"wblens Report — {store.root.name}")
                self._send_bytes(
                    html_doc.encode("utf-8"),
                    content_type="text/html; charset=utf-8",
                    extra_headers={"Content-Disposition": 'attachment; filename="wblens-report.html"'},
                )
                return

            if path.startswith("/api/media/"):
                rest = path[len("/api/media/") :]
                parts = rest.split("/", 1)
                if len(parts) != 2:
                    self._send_json({"error": "Invalid media path"}, status=HTTPStatus.BAD_REQUEST)
                    return
                run_uid = urllib.parse.unquote(parts[0])
                rel_path = urllib.parse.unquote(parts[1])
                fpath = store.resolve_media_path(run_uid, rel_path)
                if fpath is None:
                    self._send_json({"error": "Media not found"}, status=HTTPStatus.NOT_FOUND)
                    return
                ctype, _ = mimetypes.guess_type(fpath.name)
                try:
                    data = fpath.read_bytes()
                except OSError:
                    self._send_json({"error": "Read error"}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
                    return
                self._send_bytes(data, content_type=ctype or "application/octet-stream")
                return

            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

    server = ThreadingHTTPServer((host, port), WbLensHandler)
    server.daemon_threads = True
    return server
