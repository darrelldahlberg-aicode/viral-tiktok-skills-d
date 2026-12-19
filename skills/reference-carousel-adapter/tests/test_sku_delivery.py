"""Offline publishing workflow using an original illustrated bench and a synthetic grant."""

import concurrent.futures
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from test_render_overlay import FONT

SKILL = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL / "scripts"
sys.path.insert(0, str(SCRIPTS))
import sku_delivery as delivery

POST_ID = "7400000000000000001"
URL = f"https://www.tiktok.com/@demo_studio/photo/{POST_ID}"


@unittest.skipUnless(FONT, "A local TrueType font is required")
class SkuDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.example = self.root / "bench"
        shutil.copytree(SKILL / "assets" / "demo-bench", self.example)
        self.config = self.example / "carousel.json"
        self.approval = self.example / "approval.json"
        config = delivery.read_json(self.config)
        config["font_files"] = {"regular": str(FONT)}
        self.config.write_text(json.dumps(config))
        self.grant(**delivery.prepare(self.config)[2])
        self.batch = self.root / "publish"
        self.receipts = self.root / "private-receipts"

    def render(self, target=None):
        return delivery.deliver(self.config, self.approval, target or self.batch, str(FONT))

    def test_override_requires_approved_bytes(self):
        with self.assertRaisesRegex(ValueError, "Font override"):
            delivery.deliver(self.config, self.approval, self.batch, str(self.example / "bench.png"))
        self.assertFalse(self.batch.exists())

    def test_render_only_reads_frozen_media(self):
        from unittest.mock import patch
        source = self.example / "bench.png"
        original = source.read_bytes()
        expected = self.render(self.root / "control")[0].read_bytes()
        renderer = delivery.render_config
        def changed(*args):
            try:
                source.write_bytes(b"replacement")
                return renderer(*args)
            finally:
                source.write_bytes(original)
        with patch.object(delivery, "render_config", changed):
            self.assertEqual(self.render()[0].read_bytes(), expected)

    def grant(self, **changes):
        grant = delivery.read_json(self.approval)
        grant.update(changes)
        self.approval.write_text(json.dumps(grant), encoding="utf-8")

    def record(self, handoff, post_id=POST_ID, url=URL, verified=True):
        return delivery.record(self.config, self.approval, handoff, self.receipts, post_id, url, verified)

    def test_normal_entrypoint_renders_three_hooks_and_returns_minimal_receipt(self):
        result = subprocess.run([sys.executable, SCRIPTS / "render_overlay.py", self.config,
                                 "--approval", self.approval, "--delivery-dir", self.batch,
                                 "--font-regular", str(FONT)], capture_output=True, check=True, text=True)
        handoffs = [Path(line) for line in result.stdout.splitlines()]
        self.assertEqual([p.parent.name for p in handoffs], ["entryway", "fit-check", "morning"])
        records = [delivery.read_json(p) for p in handoffs]
        self.assertEqual(len({r["creative_id"] for r in records}), 3)
        self.assertEqual(len({r["slides"][0]["sha256"] for r in records}), 3)
        for handoff in records:
            self.assertEqual(handoff["sku"], "BENCH-01")
            self.assertEqual(handoff["usage"], "tiktok-organic")
            self.assertEqual(handoff["approval_id"], "demo-grant-01")
            self.assertEqual(len(handoff["slides"]), 2)
        with Image.open(self.example / "bench.png") as original, Image.open(handoffs[0].parent / "01.png") as slide:
            self.assertEqual(slide.getpixel((250, 490)), original.getpixel((250, 490)))
        result = subprocess.run([sys.executable, SCRIPTS / "sku_delivery.py", "receipt", self.config,
                                 "--approval", self.approval, "--handoff", handoffs[0],
                                 "--post-url", URL, "--post-id", POST_ID, "--receipts-dir", self.receipts,
                                 "--verified"], capture_output=True, check=True, text=True)
        receipt = delivery.read_json(Path(result.stdout.strip()))
        self.assertEqual(set(receipt), {"schema_version", "owner_id", "sku", "asset_id", "creative_id",
                                        "variant_id", "platform", "post_id", "post_url", "verified_at"})
        self.assertEqual(receipt["schema_version"], "creative-post-receipt/v1")
        self.assertEqual(receipt["post_id"], POST_ID)
        self.assertEqual(receipt["creative_id"], records[0]["creative_id"])
        self.assertIsNotNone(delivery.utc(receipt["verified_at"]))

    def test_delivery_requires_grant_at_normal_entrypoint(self):
        result = subprocess.run([sys.executable, SCRIPTS / "render_overlay.py", self.config],
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("requires --approval", result.stderr)
        self.assertFalse(self.batch.exists())

    def test_outputs_and_ids_survive_rebuild_in_fresh_directory(self):
        a = self.render()
        b = self.render(self.root / "second")
        self.assertEqual([p.read_bytes() for p in a], [p.read_bytes() for p in b])

    def test_rejects_wrong_owner_product_account_or_usage(self):
        original = self.approval.read_bytes()
        for key, value in {"owner_id": "other", "sku": "BENCH-02", "asset_id": "another-photo",
                           "tiktok_handle": "elsewhere", "usage": "paid-ads",
                           "asset_sha256": "0" * 64, "brief_sha256": "0" * 64,
                           "status": "pending", "valid_until": "2020-01-01T00:00:00Z"}.items():
            with self.subTest(key=key):
                self.approval.write_bytes(original)
                self.grant(**{key: value})
                with self.assertRaises(ValueError):
                    self.render()
                self.assertFalse(self.batch.exists())

    def test_requires_actual_approval_evidence_and_unchanged_media(self):
        evidence = self.example / "usage-evidence.txt"
        original = evidence.read_bytes()
        evidence.write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "evidence"):
            self.render()
        evidence.write_bytes(original + b"edited")
        with self.assertRaisesRegex(ValueError, "evidence"):
            self.render()
        evidence.write_bytes(original)
        Image.new("RGB", (600, 800)).save(self.example / "bench.png")
        with self.assertRaisesRegex(ValueError, "asset_sha256"):
            self.render()
        self.assertFalse(self.batch.exists())

    def test_approved_product_must_be_in_the_render(self):
        brief = delivery.read_json(self.config)
        Image.new("RGB", (600, 800)).save(self.example / "other.png")
        for slide in brief["slides"]:
            slide["background"] = "other.png"
        self.config.write_text(json.dumps(brief))
        with self.assertRaisesRegex(ValueError, "must appear"):
            self.render()

    def test_rejects_unapproved_copy_duplicate_ids_and_path_traversal(self):
        template = self.config.read_text()
        for field, value, expected in (("caption", "A changed offer", "brief_sha256"),
                                       ("variant_id", "morning", "Duplicate"),
                                       ("variant_id", "../outside", "Invalid")):
            with self.subTest(field=field, value=value):
                config = json.loads(template)
                config["delivery"]["variants"][0][field] = value
                self.config.write_text(json.dumps(config))
                with self.assertRaisesRegex(ValueError, expected):
                    self.render()
                self.assertFalse(self.batch.exists())

    def test_late_render_failure_leaves_no_partial_handoff(self):
        config = delivery.read_json(self.config)
        config["delivery"]["variants"][-1]["hook"] = ["W" * 200]
        self.config.write_text(json.dumps(config))
        self.grant(**delivery.prepare(self.config)[2])
        with self.assertRaisesRegex(ValueError, "exceeds max_width"):
            self.render()
        self.assertFalse(self.batch.exists())

    def test_requires_operator_attestation_owned_url_and_exact_decimal_id(self):
        path = self.render()[0]
        for post_id, url, verified in [(POST_ID, URL, False), (POST_ID, URL.replace("demo_studio", "other"), True),
                                       (POST_ID, URL + "?x=1", True), (POST_ID, URL.replace(".com", ".com.evil"), True),
                                       ("01", URL, True), ("7400000000000000002", URL, True),
                                       (int(POST_ID), URL, True)]:
            with self.subTest(post_id=post_id, url=url):
                with self.assertRaises(ValueError):
                    self.record(path, post_id, url, verified)
        self.assertFalse(self.receipts.exists())

    def test_altered_output_or_handoff_and_revoked_grant_fail_at_receipt(self):
        handoff = self.render()[0]
        original = handoff.read_bytes()
        data = json.loads(original)
        data["sku"] = "BENCH-02"
        handoff.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "matches"):
            self.record(handoff)
        handoff.write_bytes(original)
        self.grant(status="revoked")
        with self.assertRaisesRegex(ValueError, "not active"):
            self.record(handoff)
        self.grant(status="approved")
        (handoff.parent / "01.png").write_bytes(b"wrong image")
        with self.assertRaisesRegex(ValueError, "matches"):
            self.record(handoff)
        self.assertFalse(self.receipts.exists())

    def test_concurrent_receipts_keep_one_timestamp_and_reject_conflicting_reuse(self):
        a, b, _ = self.render()
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            files = list(pool.map(self.record, [a] * 4))
        self.assertEqual(len(set(files)), 1)
        before = files[0].read_bytes()
        with self.assertRaisesRegex(ValueError, "already recorded"):
            self.record(b)
        self.assertEqual(self.record(a).read_bytes(), before)
        self.assertEqual(list(self.receipts.iterdir()), [files[0]])
