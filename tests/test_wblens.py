"""Unit, integration, and adversarial security tests for wblens."""

from __future__ import annotations

import io
import json
import os
import py_compile
import struct
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path

from wblens.cli import main as cli_main
from wblens.datastore import (
    LEVELDB_BLOCK_SIZE,
    WandbWriter,
    crc32c,
    mask_crc32c,
    read_wandb_records,
)
from wblens.export import (
    build_static_report_html,
    export_csv,
    export_jsonl,
    export_tensorboard,
    export_tracker_bridge,
)
from wblens.index import RunStore, discover_wandb_files, generate_demo_runs, lttb_downsample
from wblens.proto import (
    ProtoDecodeError,
    encode_field_double,
    encode_field_string,
    encode_field_varint,
    iter_fields,
    zigzag_decode,
)
from wblens.server import create_server


class TestProtoAndDatastore(unittest.TestCase):
    def test_protobuf_wire_roundtrip_and_errors(self) -> None:
        raw = encode_field_varint(1, 42) + encode_field_string(2, "hello") + encode_field_double(3, 3.14159)
        fields = iter_fields(raw)
        self.assertEqual(len(fields), 3)
        self.assertEqual(fields[0], (1, 0, 42))
        self.assertEqual(fields[1], (2, 2, b"hello"))
        self.assertAlmostEqual(struct.unpack("<d", fields[2][2])[0], 3.14159, places=5)
        self.assertEqual(zigzag_decode(0), 0)
        self.assertEqual(zigzag_decode(1), -1)
        self.assertEqual(zigzag_decode(2), 1)

        with self.assertRaises(ProtoDecodeError):
            iter_fields(b"\x08\x80\x80")  # truncated varint
        with self.assertRaises(ProtoDecodeError):
            iter_fields(b"\x12\x10short")  # truncated length-delimited

    def test_fragmented_multi_block_record_and_incremental_tail(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            wpath = Path(td) / "run-big.wandb"
            writer = WandbWriter(wpath)
            big_notes = "A" * (LEVELDB_BLOCK_SIZE + 5000)  # forces FIRST + MIDDLE/LAST fragmentation
            writer.write_run(run_id="big1", project="p1", display_name="big-run", notes=big_notes)
            writer.write_history({"_step": 0, "loss": 1.5}, step=0)
            writer.flush()

            recs, off1, warns = read_wandb_records(wpath)
            self.assertEqual(warns, [])
            self.assertEqual(len(recs), 2)
            self.assertEqual(recs[0].kind, "run")
            self.assertEqual(len(recs[0].payload["notes"]), len(big_notes))
            self.assertEqual(recs[1].payload["items"]["loss"], 1.5)

            # Simulate live training appending new record + partial trailing bytes
            writer.write_history({"_step": 1, "loss": 0.9}, step=1)
            writer.flush()
            with wpath.open("ab") as fh:
                fh.write(b"\x01\x02\x03")  # incomplete chunk header at EOF

            recs2, off2, warns2 = read_wandb_records(wpath, start_offset=off1)
            self.assertEqual(warns2, [])
            self.assertEqual(len(recs2), 1)
            self.assertEqual(recs2[0].payload["items"]["loss"], 0.9)
            self.assertGreater(off2, off1)

    def test_corrupted_crc_and_bad_magic_handled_gracefully(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "bad.wandb"
            bad.write_bytes(b"NOTWANDB123456")
            recs, off, warns = read_wandb_records(bad)
            self.assertEqual(recs, [])
            self.assertTrue(any("magic" in w for w in warns))

            # Valid file with one flipped byte in second record
            wpath = Path(td) / "corrupt.wandb"
            w = WandbWriter(wpath)
            w.write_run(run_id="c1", project="p1")
            w.write_history({"loss": 1.0}, step=0)
            w.flush()
            raw = bytearray(wpath.read_bytes())
            raw[-2] ^= 0xFF
            wpath.write_bytes(bytes(raw))
            recs, _, warns = read_wandb_records(wpath, verify_crc=True)
            self.assertEqual(len(recs), 1)  # first record intact
            self.assertTrue(any("CRC mismatch" in w for w in warns))


class TestIndexDownsampleAndServer(unittest.TestCase):
    def test_lttb_preserves_endpoints_and_peak(self) -> None:
        pts = [(float(i), 0.0 if i != 500 else 100.0) for i in range(1000)]
        reduced = lttb_downsample(pts, 50)
        self.assertEqual(len(reduced), 50)
        self.assertEqual(reduced[0], pts[0])
        self.assertEqual(reduced[-1], pts[-1])
        self.assertTrue(any(y == 100.0 for _, y in reduced))

    def test_symlink_dedup_and_live_http_server(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            created = generate_demo_runs(root, num_steps=40)
            self.assertEqual(len(created), 4)
            # Create wandb/latest-run symlink like real wandb does
            latest = root / "wandb" / "latest-run"
            os.symlink(created[0].parent.name, latest)

            discovered = discover_wandb_files(root)
            self.assertEqual(len(discovered), 4)

            store = RunStore(root)
            stats = store.scan()
            self.assertEqual(stats["total_runs"], 4)
            self.assertEqual(stats["updated_runs"], 4)
            # Second scan with no changes should update 0 runs
            stats2 = store.scan()
            self.assertEqual(stats2["updated_runs"], 0)

            server = create_server(store, host="127.0.0.1", port=0, poll_interval_s=0)
            port = server.server_address[1]
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                base = f"http://127.0.0.1:{port}"
                with urllib.request.urlopen(f"{base}/") as r:
                    body = r.read().decode("utf-8")
                    self.assertEqual(r.status, 200)
                    self.assertIn("Content-Security-Policy", r.headers)
                    self.assertIn("wblens", body)

                runs_data = json.loads(urllib.request.urlopen(f"{base}/api/runs").read().decode("utf-8"))
                self.assertEqual(len(runs_data["runs"]), 4)
                uid = runs_data["runs"][0]["uid"]

                series_data = json.loads(
                    urllib.request.urlopen(f"{base}/api/series?max_points=60").read().decode("utf-8")
                )
                self.assertIn("train/loss", series_data["series"])

                media_data = json.loads(urllib.request.urlopen(f"{base}/api/media").read().decode("utf-8"))
                self.assertGreater(len(media_data["media"]), 0)
                img_item = next(m for m in media_data["media"] if m["kind"] == "image")
                with urllib.request.urlopen(f"{base}/api/media/{img_item['run_uid']}/{img_item['rel_path']}") as r:
                    self.assertEqual(r.status, 200)
                    self.assertTrue(r.read().startswith(b"\x89PNG"))

                # Path traversal must be rejected (404)
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(f"{base}/api/media/{uid}/../../etc/passwd")
                self.assertEqual(ctx.exception.code, 404)
                ctx.exception.close()

                # POST /api/refresh
                req = urllib.request.Request(f"{base}/api/refresh", method="POST")
                ref = json.loads(urllib.request.urlopen(req).read().decode("utf-8"))
                self.assertTrue(ref["ok"])

                # Static report download endpoint
                rep_html = urllib.request.urlopen(f"{base}/api/export.html").read().decode("utf-8")
                self.assertIn('"static":true', rep_html)
            finally:
                server.shutdown()
                server.server_close()
                store.close()


class TestExportersAndSecurity(unittest.TestCase):
    def test_html_xss_script_breakout_escaped(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            rdir = root / "wandb" / "offline-run-xss"
            w = WandbWriter(rdir / "run-xss1.wandb")
            evil = '</script><img src=x onerror="alert(1)">'
            w.write_run(
                run_id="xss1",
                project=evil,
                display_name=evil,
                notes=evil,
                config={"prompt": evil},
            )
            w.write_history({"loss": 0.42}, step=0)
            w.write_output(evil + "\n", timestamp=1700000000.0)
            w.write_exit(exit_code=0, runtime=1)
            w.flush()

            store = RunStore(root)
            store.scan()
            doc = build_static_report_html(store, title=evil)
            store.close()

            # Verify no raw </script> breakout exists inside bootstrap JSON
            self.assertNotIn('</script><img', doc)
            self.assertIn("\\u003c/script\\u003e", doc)
            self.assertIn("Content-Security-Policy", doc)

    def test_tensorboard_csv_jsonl_trackio_swanlab_exports(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "demo"
            generate_demo_runs(root, num_steps=20)
            store = RunStore(root)
            store.scan()

            # TensorBoard TFRecord binary verification
            tb_dir = Path(td) / "tb"
            tb_res = export_tensorboard(store, tb_dir)
            self.assertEqual(tb_res["runs"], 4)
            self.assertGreater(tb_res["events"], 100)
            ev_file = Path(tb_res["files"][0])
            raw = ev_file.read_bytes()
            # Decode TFRecords and verify both length & data masked CRC32C checksums
            pos = 0
            rec_count = 0
            while pos < len(raw):
                length = struct.unpack_from("<Q", raw, pos)[0]
                len_crc = struct.unpack_from("<I", raw, pos + 8)[0]
                self.assertEqual(len_crc, mask_crc32c(crc32c(raw[pos : pos + 8])))
                payload = raw[pos + 12 : pos + 12 + length]
                data_crc = struct.unpack_from("<I", raw, pos + 12 + length)[0]
                self.assertEqual(data_crc, mask_crc32c(crc32c(payload)))
                fields = iter_fields(payload)
                self.assertTrue(any(f[0] == 1 for f in fields))  # wall_time present
                pos += 16 + length
                rec_count += 1
            self.assertGreater(rec_count, 10)

            # CSV & JSONL
            csv_res = export_csv(store, Path(td) / "csv")
            self.assertGreater(csv_res["rows"], 100)
            self.assertTrue((Path(td) / "csv" / "metrics.csv").is_file())

            jsonl_res = export_jsonl(store, Path(td) / "jsonl")
            self.assertGreater(jsonl_res["rows"], 50)

            # Trackio & SwanLab migration bundles (verify generated Python scripts compile cleanly)
            for target in ("trackio", "swanlab"):
                out = Path(td) / target
                res = export_tracker_bridge(store, out, target=target)
                self.assertEqual(res["runs"], 4)
                script = Path(res["files"][1])
                py_compile.compile(str(script), doraise=True)

            store.close()

    def test_cli_stateful_sequence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            demo_dir = Path(td) / "d"
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(cli_main(["demo", "-o", str(demo_dir), "--steps", "15"]), 0)
                self.assertEqual(cli_main(["ls", str(demo_dir), "--json"]), 0)
                self.assertEqual(cli_main(["inspect", str(demo_dir / "wandb"), "--json"]), 0)
                self.assertEqual(
                    cli_main(["diff", "baseline-lr3e4", "cosine-warmup-s1", "--path", str(demo_dir), "--json"]), 0
                )
                rep = Path(td) / "rep.html"
                self.assertEqual(cli_main(["export", str(demo_dir), "-o", str(rep)]), 0)
                self.assertEqual(
                    cli_main(["convert", str(demo_dir), "--to", "tensorboard", "-o", str(Path(td) / "tb")]), 0
                )
            self.assertTrue(rep.is_file())
            self.assertGreater(rep.stat().st_size, 5000)

    def test_v020_media_reassembly_persistent_cache_prune_and_custom_xaxis(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "runs"
            r1 = root / "wandb" / "offline-run-1"
            (r1 / "files" / "media" / "images").mkdir(parents=True)
            (r1 / "files" / "media" / "images" / "sample_0_aa.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            (r1 / "files" / "config.yaml").write_text("lr:\n  desc: null\n  value: 0.0005\n", encoding="utf-8")

            w1 = WandbWriter(r1 / "run-m1.wandb")
            w1.write_run(run_id="m1", project="p", display_name="run-one")
            # Simulate wandb 0.32+ flattened media keys + scalar metric
            w1.write_history(
                {
                    "_step": 0,
                    "train/loss": 1.2,
                    "optim/tokens_M": 1.5,
                    "media/preview._type": "image-file",
                    "media/preview.path": "media/images/sample_0_aa.png",
                    "media/preview.caption": "red-box",
                    "media/preview.width": 64,
                    "media/preview.height": 48,
                    "media/preview.size": 128,
                },
                step=0,
            )
            w1.write_history({"_step": 1, "train/loss": 0.6, "optim/tokens_M": 3.0}, step=1)
            w1.write_exit(exit_code=0, runtime=5)
            w1.flush()

            cache_db = str(Path(td) / "cache.sqlite")
            store1 = RunStore(root, db_path=cache_db)
            s1 = store1.scan()
            self.assertEqual(s1["total_runs"], 1)
            # Flattened media metadata must NOT pollute scalar metrics
            metrics = store1.list_metrics()
            self.assertEqual(metrics, ["optim/tokens_M", "train/loss"])
            # Media must preserve key, caption, width, height
            media = store1.query_media()
            self.assertEqual(len(media), 1)
            self.assertEqual(media[0]["key"], "media/preview")
            self.assertEqual(media[0]["caption"], "red-box")
            self.assertEqual(media[0]["width"], 64)
            # Legacy config.yaml fallback loaded
            runs = store1.list_runs()
            self.assertAlmostEqual(runs[0]["config"]["lr"], 0.0005)
            # Custom X-axis query
            custom = store1.query_series(["train/loss"], x_axis="optim/tokens_M")
            pts = custom["train/loss"][runs[0]["uid"]]
            self.assertEqual(pts, [[1.5, 1.2], [3.0, 0.6]])
            store1.close()

            # Warm reload from persistent cache: 0 updated runs
            store2 = RunStore(root, db_path=cache_db)
            s2 = store2.scan()
            self.assertEqual(s2["total_runs"], 1)
            self.assertEqual(s2["updated_runs"], 0)

            # Delete run on disk -> scan() must prune it
            (r1 / "run-m1.wandb").unlink()
            s3 = store2.scan()
            self.assertEqual(s3["total_runs"], 0)
            self.assertEqual(s3["pruned_runs"], 1)
            store2.close()


if __name__ == "__main__":
    unittest.main()
