import csv
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from tools import plan_batch as batch


class PlanningTest(unittest.TestCase):
    def setUp(self):
        self.products = batch.load_items(batch.ROOT / "examples/products.csv")
        self.profiles = batch.get_profiles()
        self.images = dict.fromkeys(batch.KINDS, 1)

    def test_reference_case(self):
        items = batch.load_items(demo=100)
        data = batch.plan(items, self.profiles, self.images,
                          prices=tuple(map(Decimal, ("0.20", "0.50", "0.10"))))
        self.assertEqual([data[k] for k in ("master_images", "timelines", "voice_tracks",
                         "generated_backgrounds", "generated_seconds", "images", "videos",
                         "total_files", "partial_cost_cny")],
                         [600, 100, 200, 100, 500, 3600, 600, 4200, "290.00"])
        rows = list(batch.expand(items, self.profiles, self.images, 1))
        for col in ("id", "path"):
            self.assertEqual(len({r[col] for r in rows}), 4200)

    def test_manifest_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "manifest.csv"
            summary = batch.plan(self.products, self.profiles, self.images)
            rows = list(batch.expand(self.products, self.profiles, self.images, 1))
            batch.write_manifest(path, rows, summary)
            with path.open(encoding="utf-8-sig") as f:
                self.assertEqual(len(list(csv.DictReader(f))), 84)
            with self.assertRaises(FileExistsError):
                batch.write_manifest(path, rows, summary)

    def test_profile_subset_and_language_counts(self):
        self.products[1]["targets"] = "JP/ja-JP"
        pics = batch.get_profiles("ig_carousel,fb_feed")
        data = batch.plan(self.products, pics, batch.parse_images("white=1,scene=2"))
        self.assertEqual((data["images"], data["voice_tracks"], data["generated_backgrounds"]), (18, 0, 4))
        self.assertIsNone(data["partial_cost_cny"])
        films = batch.get_profiles("tt_video")
        self.products[1]["dimensions"] = ""
        data = batch.plan(self.products, films, self.images, 2, 0)
        self.assertEqual((data["videos"], data["master_images"], data["generated_seconds"]), (6, 0, 0))

    def test_invalid_input(self):
        for key, value in [("sku", "../danger"), ("sku", "AUX"), ("sku", "cup-001"),
                           ("targets", "US/en-US|US/en-US"), ("dimensions", ""), ("facts", ""),
                           ("assets", "a|a"), ("assets", "|".join(map(str, range(10))))]:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                batch.plan([self.products[0], {**self.products[1], key: value}], self.profiles, self.images)
        for value in ("bad", "scene=0", "white=1,white=3", "scene=5"):
            with self.assertRaises(ValueError):
                batch.parse_images(value)
        for value in ("fb_reels,fb_reels", "bad"):
            with self.assertRaises(ValueError):
                batch.get_profiles(value)
        with self.assertRaises(ValueError):
            batch.plan(self.products, self.profiles, self.images, 1, 16)

    def test_input_order_does_not_change_keys(self):
        def keys(data):
            return {r["id"] for r in batch.expand(data, self.profiles, self.images, 1)}
        self.assertEqual(keys(self.products), keys(self.products[::-1]))
