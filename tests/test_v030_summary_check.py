"""Tests for wblens v0.3.0: summary leaderboard, Unicode sparklines, check anomaly detector, and diff --markdown."""

from __future__ import annotations

import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from wblens.cli import main as cli_main
from wblens.datastore import WandbWriter
from wblens.index import RunStore, generate_demo_runs, is_lower_better_metric, render_sparkline


class TestV030SummaryAndCheck(unittest.TestCase):
    def test_sparkline_and_metric_direction(self) -> None:
        self.assertEqual(render_sparkline([]), "")
        self.assertEqual(render_sparkline([1.0, 1.0, 1.0]), "▄▄▄")
        sp = render_sparkline([0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0], width=8)
        self.assertEqual(sp, "▁▂▃▄▅▆▇█")
        self.assertEqual(len(render_sparkline(list(range(100)), width=10)), 10)
        self.assertTrue(is_lower_better_metric("val/loss"))
        self.assertTrue(is_lower_better_metric("eval_perplexity"))
        self.assertFalse(is_lower_better_metric("val/accuracy"))

    def test_summary_leaderboard_sorting_markdown_and_diff_md(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            generate_demo_runs(root, num_steps=30)

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(["summary", str(root), "--sort-by", "eval/loss", "--json"])
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(len(payload["runs"]), 4)
            self.assertTrue(payload["ascending"])
            losses = [r["metrics"]["eval/loss"]["last"] for r in payload["runs"]]
            self.assertEqual(losses, sorted(losses))
            self.assertIn("lr", payload["diff_config_keys"])
            self.assertTrue(len(payload["runs"][0]["metrics"]["eval/loss"]["sparkline"]) > 0)

            # Markdown table output
            md_buf = io.StringIO()
            with redirect_stdout(md_buf):
                rc2 = cli_main(["summary", str(root), "--sort-by", "eval/acc", "--markdown"])
            self.assertEqual(rc2, 0)
            md_out = md_buf.getvalue()
            self.assertIn("| Run | State | Steps |", md_out)
            self.assertIn("`eval/acc`", md_out)

            # Diff --markdown output
            r0 = payload["runs"][0]["run_id"]
            r1 = payload["runs"][1]["run_id"]
            diff_buf = io.StringIO()
            with redirect_stdout(diff_buf):
                rc3 = cli_main(["diff", r0, r1, "--path", str(root), "--markdown"])
            self.assertEqual(rc3, 0)
            diff_md = diff_buf.getvalue()
            self.assertIn("## wblens diff:", diff_md)
            self.assertIn("| Metric | A (last) | B (last) | Delta | Change |", diff_md)

    def test_check_detects_nan_inf_crash_zero_steps_and_loss_spike(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "wandb"
            # 1. Healthy run
            d_ok = root / "offline-run-20261230_100000-ok000001"
            d_ok.mkdir(parents=True)
            w_ok = WandbWriter(d_ok / "run-ok000001.wandb")
            w_ok.write_run(run_id="ok000001", project="p", display_name="healthy-run")
            for st in range(10):
                w_ok.write_history({"_step": st, "train/loss": 2.0 - st * 0.1}, step=st)
            w_ok.write_exit(exit_code=0)
            w_ok.flush()

            # 2. NaN + Inf + Crashed run
            d_nan = root / "offline-run-20261230_100100-nan00002"
            d_nan.mkdir(parents=True)
            w_nan = WandbWriter(d_nan / "run-nan00002.wandb")
            w_nan.write_run(run_id="nan00002", project="p", display_name="nan-crash-run")
            w_nan.write_history({"_step": 0, "train/loss": 1.2}, step=0)
            w_nan.write_history({"_step": 1, "train/loss": "NaN", "grad_norm": "Infinity"}, step=1)
            w_nan.write_history({"_step": 2, "train/loss": float("nan")}, step=2)
            w_nan.write_exit(exit_code=1)
            w_nan.flush()

            # 3. Loss spike run (10x jump after stable window)
            d_spk = root / "offline-run-20261230_100200-spk00003"
            d_spk.mkdir(parents=True)
            w_spk = WandbWriter(d_spk / "run-spk00003.wandb")
            w_spk.write_run(run_id="spk00003", project="p", display_name="spike-run")
            for st in range(8):
                val = 12.5 if st == 6 else 1.0
                w_spk.write_history({"_step": st, "train/loss": val}, step=st)
            w_spk.write_exit(exit_code=0)
            w_spk.flush()

            # 4. Zero-step run
            d_zero = root / "offline-run-20261230_100300-zer00004"
            d_zero.mkdir(parents=True)
            w_zero = WandbWriter(d_zero / "run-zer00004.wandb")
            w_zero.write_run(run_id="zer00004", project="p", display_name="zero-step-run")
            w_zero.flush()

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(["check", str(root), "--strict", "--json"])
            self.assertEqual(rc, 1)
            res = json.loads(buf.getvalue())
            self.assertFalse(res["ok"])
            self.assertEqual(res["runs_checked"], 4)
            codes = {(f["run_id"], f["code"]) for f in res["findings"]}
            self.assertIn(("nan00002", "NON_FINITE"), codes)
            self.assertIn(("nan00002", "CRASHED"), codes)
            self.assertIn(("spk00003", "LOSS_SPIKE"), codes)
            self.assertIn(("zer00004", "ZERO_STEPS"), codes)
            # Healthy run should have zero findings
            self.assertFalse(any(f["run_id"] == "ok000001" for f in res["findings"]))

    def test_schema_v2_cache_auto_upgrades_to_v3(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            generate_demo_runs(root, num_steps=10)
            db_path = root / "old_cache.sqlite"
            conn = sqlite3.connect(str(db_path))
            conn.execute("PRAGMA user_version=2")
            conn.execute("CREATE TABLE runs (uid TEXT PRIMARY KEY)")
            conn.commit()
            conn.close()

            store = RunStore(root, db_path=str(db_path))
            try:
                stats = store.scan()
                self.assertEqual(stats["total_runs"], 4)
                res = store.check_runs()
                self.assertTrue(res["ok"])
            finally:
                store.close()

    def test_v040_api_check_summary_and_health_tab_in_html(self) -> None:
        import threading
        import urllib.request

        from wblens.export import build_static_report_html
        from wblens.server import create_server

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            generate_demo_runs(root, num_steps=20)
            store = RunStore(root)
            store.scan()
            server = create_server(store, host="127.0.0.1", port=0, poll_interval_s=0)
            port = server.server_address[1]
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/check") as r:
                    chk = json.loads(r.read().decode("utf-8"))
                    self.assertTrue(chk["ok"])
                    self.assertEqual(chk["runs_checked"], 4)
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/summary?sort_by=eval/loss") as r:
                    sm = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(len(sm["runs"]), 4)
                    self.assertTrue(sm["ascending"])
                html_doc = build_static_report_html(store)
                self.assertIn("healthTabBtn", html_doc)
                self.assertIn('"runs_checked":4', html_doc)
            finally:
                server.shutdown()
                server.server_close()
                store.close()


if __name__ == "__main__":
    unittest.main()
