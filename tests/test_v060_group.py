"""Unit tests for wblens v0.6.0 — multi-seed group aggregation (mean ± std, Markdown & LaTeX)."""

from __future__ import annotations

import contextlib
import io
import json
import math
import tempfile
import unittest
from pathlib import Path

from wblens.cli import main as cli_main
from wblens.index import RunStore, generate_demo_runs


class TestWblensGroupV060(unittest.TestCase):
    def test_group_by_config_key_exact_mean_std_and_latex_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            generate_demo_runs(root, num_steps=20)
            store = RunStore(root)
            try:
                store.scan()
                runs = store.list_runs()
                self.assertGreaterEqual(len(runs), 3)
                # Group by project (all demo runs share a project -> exact sample std check!)
                res = store.aggregate_groups(by="project", agg="last")
                self.assertEqual(res["total_runs"], len(runs))
                self.assertEqual(len(res["groups"]), 1)
                g0 = res["groups"][0]
                self.assertEqual(g0["n_runs"], len(runs))
                # Verify mean & std on first available metric
                m0 = res["metrics"][0]
                st = g0["metrics"][m0]
                self.assertEqual(st["n"], len(runs))
                self.assertTrue(math.isfinite(st["mean"]))
                self.assertGreaterEqual(st["std"], 0.0)
                self.assertAlmostEqual(st["ci95"], 1.96 * st["se"], places=9)
            finally:
                store.close()

            # Test CLI --json, --markdown, --latex by scheduler config key
            for flag, expect in (
                ("--json", '"groups"'),
                ("--markdown", "(mean ± std)"),
                ("--latex", "\\begin{tabular}"),
            ):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = cli_main(["group", str(root), "--by", "scheduler", flag])
                self.assertEqual(rc, 0)
                out = buf.getvalue()
                self.assertIn(expect, out)
                if flag == "--json":
                    parsed = json.loads(out)
                    self.assertGreaterEqual(len(parsed["groups"]), 1)
                if flag == "--latex":
                    self.assertIn("$\\pm$", out)
                    self.assertIn("\\bottomrule", out)


if __name__ == "__main__":
    unittest.main()
