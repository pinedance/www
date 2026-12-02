from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from catalog_loader import (
    CATALOG_RELATIVE_PATH,
    DOCS_RELATIVE_PATH,
    SHOWCASE_RELATIVE_PATH,
    load_showcase_config_file,
    parse_catalog_payload,
    resolve_showcase_context,
)

DEFAULT_TIMEOUT_SECONDS = 15
USER_AGENT = "pinedance-www-catalog-sync/1.0"


def _fetch_json_url(url: str, timeout: int) -> object:
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError(f"Refusing non-HTTPS catalog URL: '{url}'.")
    request = Request(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
    try:
        with urlopen(request, timeout=timeout) as response:
            raw_bytes = response.read()
    except URLError as exc:
        raise RuntimeError(f"Failed to fetch catalog from '{url}': {exc}") from exc
    return json.loads(raw_bytes.decode("utf-8"))


def _read_json_file(file_path: Path) -> object:
    if not file_path.is_file():
        raise FileNotFoundError(f"Catalog file not found: '{file_path}'.")
    return json.loads(file_path.read_text(encoding="utf-8"))


def _atomic_write_json(output_path: Path, payload: object) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{output_path.name}.",
        suffix=".tmp",
        dir=output_path.parent,
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(serialized)
        os.replace(tmp_path, output_path)
    except BaseException:
        if tmp_path.exists():
            tmp_path.unlink()
        raise


def sync_catalog(
    project_root: Path,
    *,
    source_url: str | None = None,
    source_file: Path | None = None,
    output_path: Path | None = None,
    dry_run: bool = False,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> tuple[int, int]:
    """Fetch/read, validate against showcase.yaml, and atomically write catalog.json."""
    config = load_showcase_config_file(project_root / SHOWCASE_RELATIVE_PATH)
    if source_file is not None:
        raw_payload = _read_json_file(source_file)
    else:
        target_url = source_url or config.catalog_source_url
        raw_payload = _fetch_json_url(target_url, timeout=timeout)

    catalog = parse_catalog_payload(raw_payload)
    context = resolve_showcase_context(
        catalog,
        config,
        docs_dir=project_root / DOCS_RELATIVE_PATH,
    )

    if not dry_run:
        target_output = output_path or (project_root / CATALOG_RELATIVE_PATH)
        _atomic_write_json(target_output, raw_payload)

    return context.meta.public_count, context.meta.featured_count


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Sync and validate data/catalog.json from link.pinedance.click."
    )
    source_group = parser.add_mutually_exclusive_group()
    source_group.add_argument(
        "--url",
        help="Override catalog_source_url from data/showcase.yaml.",
    )
    source_group.add_argument(
        "--file",
        type=Path,
        help="Read catalog JSON from a local file instead of fetching over HTTPS.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / CATALOG_RELATIVE_PATH,
        help="Target output path (default: data/catalog.json).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate catalog and showcase compatibility without writing output.",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT_SECONDS,
        help=f"HTTP timeout in seconds (default: {DEFAULT_TIMEOUT_SECONDS}).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        public_count, featured_count = sync_catalog(
            PROJECT_ROOT,
            source_url=args.url,
            source_file=args.file,
            output_path=args.output,
            dry_run=args.dry_run,
            timeout=args.timeout,
        )
    except Exception as exc:
        print(f"[sync_catalog] ERROR: {exc}", file=sys.stderr)
        return 1

    mode = "dry-run validated" if args.dry_run else f"synced -> {args.output}"
    print(
        f"[sync_catalog] OK ({mode}): public={public_count}, featured={featured_count}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
