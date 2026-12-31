"""Tests for wblens v0.5.0: hyperparameter sweep importance, config filters, and /api/sweep."""

from __future__ import annotations

import io
import json
import tempfile
import threading
import unittest
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path

from wblens.cli import main as cli_main
from wblens.export import build_static_report_html
from wblens.index import (
    RunStore,
    _average_ranks,
    _categorical_eta_sq,
    _spearman_corr,
    flatten_config,
    generate_demo_runs,
)
from wblens.server import create_server


class TestSweepAndFilter(unittest.TestCase):
    def test_math_helpers_ties_and_eta_sq(self) -> None:
        self.assertEqual(_average_ranks([10.0, 20.0, 20.0, 40.0]), [1.0, 2.5, 2.5, 4.0])
        rho = _spearman_corr([1.0, 2.0, 3.0, 4.0], [10.0, 8.0, 6.0, 4.0])
        self.assertIsNotNone(rho)
        assert rho is not None
        self.assertAlmostEqual(rho, -1.0, places=6)
        eta = _categorical_eta_sq({"adam": [0.1, 0.1], "sgd": [0.9, 0.9]})
        self.assertAlmostEqual(eta, 1.0, places=6)

    def test_flatten_config_nested(self) -> None:
        flat = flatten_config({"lr": 1e-4, "_wandb": {"v": 1}, "model": {"layers": 12, "dropout": 0.1}})
        self.assertEqual(flat["lr"], 1e-4)
        self.assertEqual(flat["model.layers"], 12)
        self.assertEqual(flat["model.dropout"], 0.1)
        self.assertNotIn("_wandb", flat)

    def test_sweep_and_filter_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            generate_demo_runs(root, num_steps=40)
            wandb_dir = root / "wandb"

            store = RunStore(wandb_dir)
            try:
                store.scan()
                # Filter by numeric operator & categorical equality
                cos_runs = store.list_runs(filters=["scheduler=cosine", "lr>=4e-4"])
                self.assertEqual(len(cos_runs), 2)
                self.assertTrue(all(r["config"]["scheduler"] == "cosine" for r in cos_runs))

                # Filter by tag and !=
                not_bs32 = store.list_runs(filters=["tag=demo", "batch_size!=32"])
                self.assertEqual(len(not_bs32), 2)

                # Analyze sweep on eval/loss (auto goal=min)
                sw = store.analyze_sweep(metric="eval/loss", agg="last")
                self.assertEqual(sw["metric"], "eval/loss")
                self.assertEqual(sw["goal"], "min")
                self.assertEqual(sw["matched_runs"], 4)
                keys = {p["key"] for p in sw["parameters"]}
                self.assertIn("lr", keys)
                self.assertIn("scheduler", keys)
                self.assertIn("batch_size", keys)

                sched_param = next(p for p in sw["parameters"] if p["key"] == "scheduler")
                self.assertEqual(sched_param["kind"], "categorical")
                self.assertEqual(sched_param["best_value"], "cosine")
                self.assertGreater(sched_param["importance"], 0.5)

                # Static HTML report includes sweep tab & data
                html_doc = build_static_report_html(store)
                self.assertIn('data-tab="sweep"', html_doc)
                self.assertIn('"sweep":', html_doc)

                # Live /api/sweep endpoint
                srv = create_server(store, host="127.0.0.1", port=0)
                t = threading.Thread(target=srv.serve_forever, daemon=True)
                t.start()
                try:
                    port = srv.server_address[1]
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/sweep?metric=eval/acc&agg=best", timeout=5) as resp:
                        api_data = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(api_data["metric"], "eval/acc")
                    self.assertEqual(api_data["goal"], "max")
                    self.assertEqual(api_data["agg"], "best")
                    self.assertEqual(api_data["matched_runs"], 4)
                finally:
                    srv.shutdown()
                    srv.server_close()
            finally:
                store.close()

            # CLI sweep JSON, Markdown, and filtered ls
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(["sweep", str(wandb_dir), "--metric", "eval/loss", "--json"])
            self.assertEqual(rc, 0)
            cli_sw = json.loads(buf.getvalue())
            self.assertEqual(cli_sw["matched_runs"], 4)

            buf_md = io.StringIO()
            with redirect_stdout(buf_md):
                rc = cli_main(["sweep", str(wandb_dir), "--metric", "eval/loss", "--markdown"])
            self.assertEqual(rc, 0)
            self.assertIn("| Parameter | Kind | Importance |", buf_md.getvalue())

            buf_ls = io.StringIO()
            with redirect_stdout(buf_ls):
                rc = cli_main(["ls", str(wandb_dir), "--filter", "scheduler=cosine", "--json"])
            self.assertEqual(rc, 0)
            ls_data = json.loads(buf_ls.getvalue())
            self.assertEqual(len(ls_data["runs"]), 2)


if __name__ == "__main__":
    unittest.main()
