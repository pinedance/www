from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from catalog_loader import (
    ResolvedShowcaseItem,
    load_showcase_context,
    resolve_catalog_source_mode,
)

DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "docs" / "images"
DEFAULT_WIDTH = 1280
DEFAULT_HEIGHT = 768
DEFAULT_TIMEOUT_MS = 15000
DEFAULT_SETTLE_MS = 800
NETWORKIDLE_WAIT_MS = 5000


def _select_targets(
    items: tuple[ResolvedShowcaseItem, ...],
    requested_slugs: list[str] | None,
) -> list[ResolvedShowcaseItem]:
    if not requested_slugs:
        return list(items)
    by_slug = {item.name: item for item in items}
    selected: list[ResolvedShowcaseItem] = []
    for slug in requested_slugs:
        item = by_slug.get(slug)
        if item is None:
            available = ", ".join(sorted(by_slug))
            raise ValueError(f"Unknown featured slug '{slug}'. Available: {available}")
        selected.append(item)
    return selected


def _warn_if_missing_korean_font() -> None:
    if not sys.platform.startswith("linux") or shutil.which("fc-list") is None:
        return
    result = subprocess.run(
        ["fc-list", ":lang=ko"],
        capture_output=True,
        text=True,
        check=False,
    )
    if not result.stdout.strip():
        print(
            "[capture_snapshots] WARNING: No Korean system font found (fc-list :lang=ko is empty). "
            "Install fonts-noto-cjk or user fonts in ~/.local/share/fonts to avoid Hangul tofu.",
            file=sys.stderr,
        )


def _capture_targets(
    targets: list[ResolvedShowcaseItem],
    output_dir: Path,
    width: int,
    height: int,
    timeout_ms: int,
    settle_ms: int,
    missing_only: bool,
) -> None:
    try:
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "Playwright is not installed. Run: uvx --from playwright playwright install chromium"
        ) from exc

    _warn_if_missing_korean_font()
    output_dir.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": width, "height": height})
            for item in targets:
                dest_path = output_dir / f"{item.name}.png"
                if missing_only and dest_path.is_file():
                    print(f"[capture_snapshots] SKIP {item.name} (already exists: {dest_path})")
                    continue
                fd, tmp_name = tempfile.mkstemp(
                    prefix=f".{item.name}.",
                    suffix=".png",
                    dir=output_dir,
                )
                os.close(fd)
                tmp_path = Path(tmp_name)
                try:
                    page.goto(item.url, wait_until="load", timeout=timeout_ms)
                    try:
                        page.wait_for_load_state(
                            "networkidle",
                            timeout=min(timeout_ms, NETWORKIDLE_WAIT_MS),
                        )
                    except PlaywrightTimeoutError:
                        # Embedded maps or third-party widgets may keep requests open.
                        pass
                    page.evaluate(
                        "() => document.fonts ? document.fonts.ready.then(() => true) : true"
                    )
                    if settle_ms > 0:
                        page.wait_for_timeout(settle_ms)
                    page.screenshot(path=str(tmp_path))
                    os.replace(tmp_path, dest_path)
                    print(f"[capture_snapshots] {item.name}: {item.url} -> {dest_path}")
                except BaseException:
                    if tmp_path.exists():
                        tmp_path.unlink()
                    raise
        finally:
            browser.close()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Capture showcase screenshots using canonical URLs from catalog_loader."
    )
    parser.add_argument(
        "--slug",
        action="append",
        help="Capture only the specified featured slug (repeatable).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=f"Screenshot output directory (default: {DEFAULT_OUTPUT_DIR}).",
    )
    parser.add_argument("--width", type=int, default=DEFAULT_WIDTH)
    parser.add_argument("--height", type=int, default=DEFAULT_HEIGHT)
    parser.add_argument("--timeout-ms", type=int, default=DEFAULT_TIMEOUT_MS)
    parser.add_argument(
        "--settle-ms",
        type=int,
        default=DEFAULT_SETTLE_MS,
        help=f"Extra settle delay in ms after load/fonts (default: {DEFAULT_SETTLE_MS}).",
    )
    parser.add_argument(
        "--missing-only",
        action="store_true",
        help="Skip slugs whose target PNG file already exists.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        context = load_showcase_context(
            PROJECT_ROOT,
            validate_images=False,
            source_mode=resolve_catalog_source_mode(),
        )
        all_items = tuple(item for section in context.sections for item in section.items)
        targets = _select_targets(all_items, args.slug)
        _capture_targets(
            targets,
            output_dir=args.output_dir,
            width=args.width,
            height=args.height,
            timeout_ms=args.timeout_ms,
            settle_ms=args.settle_ms,
            missing_only=args.missing_only,
        )
    except Exception as exc:
        print(f"[capture_snapshots] ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
