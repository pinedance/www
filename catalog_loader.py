from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

import yaml

SUPPORTED_SCHEMA_VERSION = 1
VALID_VISIBILITY = "public"
VALID_STATUSES = frozenset({"active", "archive"})
SLUG_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
CATALOG_RELATIVE_PATH = Path("data/catalog.json")
SHOWCASE_RELATIVE_PATH = Path("data/showcase.yaml")
DOCS_RELATIVE_PATH = Path("docs")
CATALOG_FETCH_TIMEOUT_SECONDS = 10
CATALOG_USER_AGENT = "pinedance-www-catalog-loader/1.0"
CATALOG_SOURCE_ENV_VAR = "CATALOG_SOURCE"
DEFAULT_CATALOG_SOURCE_MODE = "remote"
VALID_CATALOG_SOURCE_MODES = frozenset({"remote", "local", "remote-strict"})


class CatalogFetchError(RuntimeError):
    """Raised when fetching the remote catalog fails at the transport/HTTP layer."""


@dataclass(frozen=True)
class CatalogCategory:
    """Category metadata from the link catalog SSoT."""

    id: str
    label: str


@dataclass(frozen=True)
class CatalogEntry:
    """Single public service entry in catalog.json."""

    name: str
    visibility: str
    category: str
    featured: bool
    status: str
    title: str
    description: str
    url: str
    short_url: str
    repo: str | None
    vendor: str


@dataclass(frozen=True)
class CatalogData:
    """Validated root payload parsed from catalog.json."""

    schema_version: int
    site_name: str
    base_url: str
    generated_at: str
    categories: tuple[CatalogCategory, ...]
    links: tuple[CatalogEntry, ...]


@dataclass(frozen=True)
class CategoryOverride:
    """Optional presentation overrides for a category section."""

    label: str | None = None
    description: str | None = None


@dataclass(frozen=True)
class ItemOverride:
    """Optional presentation overrides for a featured showcase item."""

    image: str | None = None
    description: str | None = None
    copyright: str | None = None
    tech_stack: tuple[str, ...] = ()


@dataclass(frozen=True)
class ShowcaseConfig:
    """Validated presentation-only config parsed from showcase.yaml."""

    catalog_source_url: str
    exclude_slugs: frozenset[str]
    category_overrides: dict[str, CategoryOverride]
    item_overrides: dict[str, ItemOverride]


@dataclass(frozen=True)
class ResolvedShowcaseItem:
    """Merged item passed to MkDocs templates and snapshot tooling."""

    name: str
    category: str
    status: str
    title: str
    description: str
    url: str
    short_url: str
    info_url: str
    repo: str | None
    vendor: str
    image: str | None
    copyright: str | None
    tech_stack: tuple[str, ...]


@dataclass(frozen=True)
class ResolvedShowcaseSection:
    """Non-empty category group containing featured showcase items."""

    id: str
    label: str
    description: str | None
    items: tuple[ResolvedShowcaseItem, ...]


@dataclass(frozen=True)
class CatalogMeta:
    """Catalog summary values exposed to MkDocs templates."""

    site_name: str
    base_url: str
    generated_at: str
    public_count: int
    featured_count: int
    source: str = "local"


@dataclass(frozen=True)
class ShowcaseContext:
    """Complete resolved context injected into MkDocs Macros."""

    sections: tuple[ResolvedShowcaseSection, ...]
    meta: CatalogMeta


def _require_mapping(value: object, field_path: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValueError(f"Invalid config: '{field_path}' must be a mapping.")
    result: dict[str, object] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            raise ValueError(f"Invalid config: '{field_path}' keys must be strings.")
        result[key] = item
    return result


def _require_list(value: object, field_path: str) -> list[object]:
    if not isinstance(value, list) or len(value) == 0:
        raise ValueError(f"Invalid config: '{field_path}' must be a non-empty list.")
    return value


def _require_non_empty_str(value: object, field_path: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"Invalid config: '{field_path}' must be a string.")
    trimmed = value.strip()
    if not trimmed:
        raise ValueError(f"Invalid config: '{field_path}' must not be empty.")
    return trimmed


def _require_bool(value: object, field_path: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"Invalid config: '{field_path}' must be a boolean.")
    return value


def _validate_https_url(value: object, field_path: str) -> str:
    raw_url = _require_non_empty_str(value, field_path)
    if any(ch.isspace() for ch in raw_url):
        raise ValueError(f"Invalid URL at '{field_path}': whitespace is not allowed.")
    parsed = urlparse(raw_url)
    if parsed.scheme != "https" or not parsed.netloc or "." not in parsed.netloc:
        raise ValueError(f"Invalid URL at '{field_path}': must use https:// with a valid host.")
    return raw_url.rstrip("/")


def _validate_slug(value: object, field_path: str) -> str:
    slug = _require_non_empty_str(value, field_path)
    if not SLUG_PATTERN.fullmatch(slug):
        raise ValueError(f"Invalid slug '{slug}' at '{field_path}'.")
    return slug


def _parse_categories(raw_categories: object) -> tuple[CatalogCategory, ...]:
    items = _require_list(raw_categories, "categories")
    seen_ids: set[str] = set()
    categories: list[CatalogCategory] = []
    for idx, raw_item in enumerate(items):
        mapping = _require_mapping(raw_item, f"categories[{idx}]")
        cat_id = _validate_slug(mapping.get("id"), f"categories[{idx}].id")
        if cat_id in seen_ids:
            raise ValueError(f"Duplicate category id '{cat_id}' at categories[{idx}].id.")
        seen_ids.add(cat_id)
        label = _require_non_empty_str(mapping.get("label"), f"categories[{idx}].label")
        categories.append(CatalogCategory(id=cat_id, label=label))
    return tuple(categories)


def _parse_catalog_entry(
    raw_entry: object,
    idx: int,
    valid_categories: frozenset[str],
    seen_names: set[str],
) -> CatalogEntry:
    prefix = f"links[{idx}]"
    mapping = _require_mapping(raw_entry, prefix)
    name = _validate_slug(mapping.get("name"), f"{prefix}.name")
    normalized_name = name.lower()
    if normalized_name in seen_names:
        raise ValueError(f"Duplicate link name '{name}' at {prefix}.name.")
    seen_names.add(normalized_name)

    visibility = _require_non_empty_str(mapping.get("visibility"), f"{prefix}.visibility")
    if visibility != VALID_VISIBILITY:
        raise ValueError(
            f"Unsupported visibility '{visibility}' at {prefix}.visibility; only '{VALID_VISIBILITY}' is allowed."
        )

    category = _require_non_empty_str(mapping.get("category"), f"{prefix}.category")
    if category not in valid_categories:
        raise ValueError(f"Unknown category '{category}' at {prefix}.category.")

    featured = _require_bool(mapping.get("featured"), f"{prefix}.featured")
    status = _require_non_empty_str(mapping.get("status"), f"{prefix}.status")
    if status not in VALID_STATUSES:
        raise ValueError(f"Invalid status '{status}' at {prefix}.status.")

    title = _require_non_empty_str(mapping.get("title"), f"{prefix}.title")
    description = _require_non_empty_str(mapping.get("description"), f"{prefix}.description")
    url = _validate_https_url(mapping.get("url"), f"{prefix}.url")
    short_url = _validate_https_url(mapping.get("short_url"), f"{prefix}.short_url")
    raw_repo = mapping.get("repo")
    repo = _validate_https_url(raw_repo, f"{prefix}.repo") if raw_repo is not None else None
    vendor = _require_non_empty_str(mapping.get("vendor"), f"{prefix}.vendor")

    return CatalogEntry(
        name=name,
        visibility=visibility,
        category=category,
        featured=featured,
        status=status,
        title=title,
        description=description,
        url=url,
        short_url=short_url,
        repo=repo,
        vendor=vendor,
    )


def parse_catalog_payload(payload: object) -> CatalogData:
    """Validate and parse a raw catalog.json object."""
    root = _require_mapping(payload, "catalog")
    schema_version = root.get("schema_version")
    if isinstance(schema_version, bool) or schema_version != SUPPORTED_SCHEMA_VERSION:
        raise ValueError(
            f"Unsupported schema_version '{schema_version}'; expected {SUPPORTED_SCHEMA_VERSION}."
        )

    site_name = _require_non_empty_str(root.get("site_name"), "site_name")
    base_url = _validate_https_url(root.get("base_url"), "base_url")
    generated_at = _require_non_empty_str(root.get("generated_at"), "generated_at")
    categories = _parse_categories(root.get("categories"))
    valid_category_ids = frozenset(cat.id for cat in categories)

    raw_links = _require_list(root.get("links"), "links")
    seen_names: set[str] = set()
    entries = tuple(
        _parse_catalog_entry(raw_entry, idx, valid_category_ids, seen_names)
        for idx, raw_entry in enumerate(raw_links)
    )
    return CatalogData(
        schema_version=SUPPORTED_SCHEMA_VERSION,
        site_name=site_name,
        base_url=base_url,
        generated_at=generated_at,
        categories=categories,
        links=entries,
    )


def _parse_category_overrides(raw_overrides: object) -> dict[str, CategoryOverride]:
    if raw_overrides is None:
        return {}
    mapping = _require_mapping(raw_overrides, "category_overrides")
    overrides: dict[str, CategoryOverride] = {}
    for cat_id, raw_override in mapping.items():
        entry = _require_mapping(raw_override, f"category_overrides.{cat_id}")
        raw_label = entry.get("label")
        raw_desc = entry.get("description")
        label = _require_non_empty_str(raw_label, f"category_overrides.{cat_id}.label") if raw_label is not None else None
        desc = _require_non_empty_str(raw_desc, f"category_overrides.{cat_id}.description") if raw_desc is not None else None
        overrides[cat_id] = CategoryOverride(label=label, description=desc)
    return overrides


def _parse_item_overrides(raw_overrides: object) -> dict[str, ItemOverride]:
    if raw_overrides is None:
        return {}
    mapping = _require_mapping(raw_overrides, "item_overrides")
    overrides: dict[str, ItemOverride] = {}
    for slug, raw_override in mapping.items():
        validated_slug = _validate_slug(slug, f"item_overrides.{slug}")
        entry = _require_mapping(raw_override, f"item_overrides.{validated_slug}")
        raw_image = entry.get("image")
        raw_desc = entry.get("description")
        raw_copy = entry.get("copyright")
        raw_stack = entry.get("tech_stack")

        image = _require_non_empty_str(raw_image, f"item_overrides.{validated_slug}.image") if raw_image is not None else None
        desc = _require_non_empty_str(raw_desc, f"item_overrides.{validated_slug}.description") if raw_desc is not None else None
        copyright_text = _require_non_empty_str(raw_copy, f"item_overrides.{validated_slug}.copyright") if raw_copy is not None else None

        tech_stack: tuple[str, ...] = ()
        if raw_stack is not None:
            if not isinstance(raw_stack, list):
                raise ValueError(f"Invalid config: 'item_overrides.{validated_slug}.tech_stack' must be a list.")
            tech_stack = tuple(
                _require_non_empty_str(item, f"item_overrides.{validated_slug}.tech_stack[{idx}]")
                for idx, item in enumerate(raw_stack)
            )
        overrides[validated_slug] = ItemOverride(
            image=image,
            description=desc,
            copyright=copyright_text,
            tech_stack=tech_stack,
        )
    return overrides


def parse_showcase_config(payload: object) -> ShowcaseConfig:
    """Validate and parse presentation overrides from showcase.yaml."""
    root = _require_mapping(payload, "showcase")
    catalog_source_url = _validate_https_url(root.get("catalog_source_url"), "catalog_source_url")

    raw_excludes = root.get("exclude_slugs")
    exclude_slugs: list[str] = []
    if raw_excludes is not None:
        if not isinstance(raw_excludes, list):
            raise ValueError("Invalid config: 'exclude_slugs' must be a list.")
        for idx, raw_slug in enumerate(raw_excludes):
            exclude_slugs.append(_validate_slug(raw_slug, f"exclude_slugs[{idx}]"))

    category_overrides = _parse_category_overrides(root.get("category_overrides"))
    item_overrides = _parse_item_overrides(root.get("item_overrides"))
    return ShowcaseConfig(
        catalog_source_url=catalog_source_url,
        exclude_slugs=frozenset(exclude_slugs),
        category_overrides=category_overrides,
        item_overrides=item_overrides,
    )


def resolve_catalog_source_mode(raw_mode: str | None = None) -> str:
    """Resolve and validate the catalog loading mode from env or explicit argument."""
    candidate = os.environ.get(CATALOG_SOURCE_ENV_VAR) if raw_mode is None else raw_mode
    if candidate is None or not candidate.strip():
        return DEFAULT_CATALOG_SOURCE_MODE
    normalized = candidate.strip().lower()
    if normalized not in VALID_CATALOG_SOURCE_MODES:
        allowed = ", ".join(sorted(VALID_CATALOG_SOURCE_MODES))
        raise ValueError(
            f"Invalid {CATALOG_SOURCE_ENV_VAR} '{candidate}': expected one of {allowed}."
        )
    return normalized


def fetch_catalog_payload(
    url: str,
    *,
    timeout: int = CATALOG_FETCH_TIMEOUT_SECONDS,
) -> object:
    """Fetch and decode catalog JSON over HTTPS, raising CatalogFetchError on transport failure."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError(f"Refusing non-HTTPS catalog URL: '{url}'.")
    request = Request(
        url,
        headers={"Accept": "application/json", "User-Agent": CATALOG_USER_AGENT},
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            raw_bytes = response.read()
    except (URLError, TimeoutError, OSError) as exc:
        raise CatalogFetchError(f"Failed to fetch catalog from '{url}': {exc}") from exc
    return json.loads(raw_bytes.decode("utf-8"))


def resolve_showcase_context(
    catalog: CatalogData,
    config: ShowcaseConfig,
    docs_dir: Path | None = None,
    *,
    catalog_source: str = "local",
) -> ShowcaseContext:
    """Merge catalog entries with presentation overrides and validate referenced assets."""
    category_ids = frozenset(cat.id for cat in catalog.categories)
    for cat_id in config.category_overrides:
        if cat_id not in category_ids:
            raise ValueError(f"Unknown category '{cat_id}' in showcase.yaml category_overrides.")

    link_names = frozenset(entry.name for entry in catalog.links)
    for slug in config.item_overrides:
        if slug not in link_names:
            raise ValueError(f"Unknown slug '{slug}' in showcase.yaml item_overrides.")

    items_by_category: dict[str, list[ResolvedShowcaseItem]] = {cat.id: [] for cat in catalog.categories}
    public_count = 0
    featured_count = 0

    for entry in catalog.links:
        if entry.name in config.exclude_slugs:
            continue
        public_count += 1
        if not entry.featured:
            continue

        override = config.item_overrides.get(entry.name, ItemOverride())
        if docs_dir is not None and override.image is not None:
            image_path = docs_dir / override.image
            if not image_path.is_file():
                raise ValueError(
                    f"Missing image '{override.image}' for '{entry.name}' at '{image_path}'."
                )

        resolved_item = ResolvedShowcaseItem(
            name=entry.name,
            category=entry.category,
            status=entry.status,
            title=entry.title,
            description=override.description or entry.description,
            url=entry.url,
            short_url=entry.short_url,
            info_url=f"{catalog.base_url}/i/{entry.name}",
            repo=entry.repo,
            vendor=entry.vendor,
            image=override.image,
            copyright=override.copyright,
            tech_stack=override.tech_stack,
        )
        items_by_category[entry.category].append(resolved_item)
        featured_count += 1

    sections: list[ResolvedShowcaseSection] = []
    for cat in catalog.categories:
        cat_items = items_by_category[cat.id]
        if not cat_items:
            continue
        cat_override = config.category_overrides.get(cat.id, CategoryOverride())
        sections.append(
            ResolvedShowcaseSection(
                id=cat.id,
                label=cat_override.label or cat.label,
                description=cat_override.description,
                items=tuple(cat_items),
            )
        )

    meta = CatalogMeta(
        site_name=catalog.site_name,
        base_url=catalog.base_url,
        generated_at=catalog.generated_at,
        public_count=public_count,
        featured_count=featured_count,
        source=catalog_source,
    )
    return ShowcaseContext(sections=tuple(sections), meta=meta)


def load_showcase_config_file(config_path: Path) -> ShowcaseConfig:
    """Read and parse showcase.yaml from disk."""
    raw_yaml = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    return parse_showcase_config(raw_yaml)


def _read_local_catalog_payload(catalog_path: Path) -> object:
    return json.loads(catalog_path.read_text(encoding="utf-8"))


def load_showcase_context(
    project_root: Path,
    *,
    validate_images: bool = True,
    source_mode: str = "local",
    fetcher: Callable[[str, int], object] | None = None,
    timeout: int = CATALOG_FETCH_TIMEOUT_SECONDS,
) -> ShowcaseContext:
    """Load, validate, and resolve showcase context for MkDocs and scripts."""
    if source_mode not in VALID_CATALOG_SOURCE_MODES:
        allowed = ", ".join(sorted(VALID_CATALOG_SOURCE_MODES))
        raise ValueError(
            f"Invalid source_mode '{source_mode}': expected one of {allowed}."
        )

    catalog_path = project_root / CATALOG_RELATIVE_PATH
    showcase_path = project_root / SHOWCASE_RELATIVE_PATH
    docs_dir = (project_root / DOCS_RELATIVE_PATH) if validate_images else None
    config = load_showcase_config_file(showcase_path)

    if source_mode == "local":
        raw_catalog = _read_local_catalog_payload(catalog_path)
        resolved_source = "local"
    else:
        fetch_fn = fetcher or (lambda url, t: fetch_catalog_payload(url, timeout=t))
        try:
            raw_catalog = fetch_fn(config.catalog_source_url, timeout)
            resolved_source = "remote"
        except CatalogFetchError as exc:
            if source_mode == "remote-strict":
                raise
            print(
                f"[catalog_loader] NOTICE: Live catalog unavailable ({config.catalog_source_url}: {exc}); "
                f"falling back to local snapshot '{catalog_path}'.",
                file=sys.stderr,
            )
            raw_catalog = _read_local_catalog_payload(catalog_path)
            resolved_source = "local-fallback"

    catalog = parse_catalog_payload(raw_catalog)
    return resolve_showcase_context(
        catalog,
        config,
        docs_dir=docs_dir,
        catalog_source=resolved_source,
    )
