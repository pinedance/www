from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from catalog_loader import (
    load_showcase_context,
    parse_catalog_payload,
    parse_showcase_config,
    resolve_showcase_context,
)
from scripts.sync_catalog import main as sync_catalog_main, sync_catalog

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class CatalogLoaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.raw_catalog = json.loads(
            (PROJECT_ROOT / "data" / "catalog.json").read_text(encoding="utf-8")
        )
        self.catalog = parse_catalog_payload(self.raw_catalog)

    def test_project_context_resolves_five_categories_and_eight_featured_items(self) -> None:
        ctx = load_showcase_context(PROJECT_ROOT)
        self.assertEqual(
            [section.id for section in ctx.sections],
            ["writing", "research", "education", "apps", "collaborations"],
        )
        featured_names = [item.name for section in ctx.sections for item in section.items]
        self.assertEqual(
            featured_names,
            [
                "blog",
                "wordsview",
                "research",
                "shanghanlun",
                "demo-reactive-note",
                "datalink",
                "every-formula",
                "khfamilyclinic",
            ],
        )
        self.assertEqual(ctx.meta.site_name, "Pinedance Links")
        self.assertEqual(ctx.meta.public_count, 12)
        self.assertEqual(ctx.meta.featured_count, 8)

        by_name = {
            item.name: item for section in ctx.sections for item in section.items
        }
        self.assertEqual(by_name["every-formula"].category, "collaborations")
        self.assertEqual(by_name["every-formula"].copyright, "KIOM")
        self.assertEqual(
            by_name["every-formula"].info_url,
            "https://link.pinedance.click/i/every-formula",
        )
        self.assertEqual(by_name["khfamilyclinic"].category, "collaborations")
        self.assertEqual(by_name["khfamilyclinic"].copyright, "경희가족한의원")
        self.assertEqual(
            by_name["shanghanlun"].tech_stack,
            ("Astro", "Vue", "Tailwind CSS"),
        )
        for item in by_name.values():
            self.assertEqual(item.image, f"images/{item.name}.png")

    def test_rejects_missing_site_name(self) -> None:
        payload = copy.deepcopy(self.raw_catalog)
        del payload["site_name"]
        with self.assertRaisesRegex(ValueError, "site_name"):
            parse_catalog_payload(payload)

    def test_load_showcase_context_allows_skipping_image_validation(self) -> None:
        ctx = load_showcase_context(PROJECT_ROOT, validate_images=False)
        self.assertEqual(ctx.meta.featured_count, 8)

    def test_rejects_private_visibility_entry(self) -> None:
        payload = copy.deepcopy(self.raw_catalog)
        payload["links"][0]["visibility"] = "private"
        with self.assertRaisesRegex(ValueError, "visibility"):
            parse_catalog_payload(payload)

    def test_rejects_unknown_category(self) -> None:
        payload = copy.deepcopy(self.raw_catalog)
        payload["links"][0]["category"] = "nonexistent"
        with self.assertRaisesRegex(ValueError, "Unknown category"):
            parse_catalog_payload(payload)

    def test_rejects_duplicate_link_name_case_insensitive(self) -> None:
        payload = copy.deepcopy(self.raw_catalog)
        dup = copy.deepcopy(payload["links"][0])
        payload["links"].append(dup)
        with self.assertRaisesRegex(ValueError, "Duplicate link name"):
            parse_catalog_payload(payload)

    def test_rejects_non_https_url(self) -> None:
        payload = copy.deepcopy(self.raw_catalog)
        payload["links"][0]["url"] = "http://blog.pinedance.click"
        with self.assertRaisesRegex(ValueError, "https://"):
            parse_catalog_payload(payload)

    def test_rejects_unknown_item_override_slug(self) -> None:
        config = parse_showcase_config(
            {
                "catalog_source_url": "https://link.pinedance.click/catalog.json",
                "exclude_slugs": ["www"],
                "item_overrides": {"missing-slug": {"tech_stack": ["Jekyll"]}},
            }
        )
        with self.assertRaisesRegex(ValueError, "Unknown slug"):
            resolve_showcase_context(self.catalog, config)

    def test_rejects_missing_image_file(self) -> None:
        config = parse_showcase_config(
            {
                "catalog_source_url": "https://link.pinedance.click/catalog.json",
                "exclude_slugs": ["www"],
                "item_overrides": {"blog": {"image": "images/does-not-exist.png"}},
            }
        )
        with self.assertRaisesRegex(ValueError, "Missing image"):
            resolve_showcase_context(
                self.catalog,
                config,
                docs_dir=PROJECT_ROOT / "docs",
            )


class SyncCatalogTests(unittest.TestCase):
    def test_sync_dry_run_and_atomic_write(self) -> None:
        source_file = PROJECT_ROOT / "data" / "catalog.json"
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            out_path = tmp_path / "catalog.json"

            pub_dry, feat_dry = sync_catalog(
                PROJECT_ROOT,
                source_file=source_file,
                output_path=out_path,
                dry_run=True,
            )
            self.assertEqual((pub_dry, feat_dry), (12, 8))
            self.assertFalse(out_path.exists())

            pub_write, feat_write = sync_catalog(
                PROJECT_ROOT,
                source_file=source_file,
                output_path=out_path,
                dry_run=False,
            )
            self.assertEqual((pub_write, feat_write), (12, 8))
            self.assertTrue(out_path.is_file())
            written = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(len(written["links"]), 13)

    def test_sync_rejects_private_entry_without_touching_existing_output(self) -> None:
        raw_catalog = json.loads(
            (PROJECT_ROOT / "data" / "catalog.json").read_text(encoding="utf-8")
        )
        raw_catalog["links"][0]["visibility"] = "private"

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            bad_source = tmp_path / "bad.json"
            bad_source.write_text(json.dumps(raw_catalog), encoding="utf-8")
            existing_out = tmp_path / "catalog.json"
            existing_out.write_text('{"sentinel": true}\n', encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "visibility"):
                sync_catalog(
                    PROJECT_ROOT,
                    source_file=bad_source,
                    output_path=existing_out,
                    dry_run=False,
                )

            self.assertEqual(existing_out.read_text(encoding="utf-8"), '{"sentinel": true}\n')

            exit_code = sync_catalog_main(
                [
                    "--file",
                    str(bad_source),
                    "--output",
                    str(existing_out),
                ]
            )
            self.assertEqual(exit_code, 1)
            self.assertEqual(existing_out.read_text(encoding="utf-8"), '{"sentinel": true}\n')


if __name__ == "__main__":
    unittest.main()
