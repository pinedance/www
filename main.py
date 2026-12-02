from __future__ import annotations

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
# mkdocs-macros-plugin loads main.py by file path without adding project root to sys.path.
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from catalog_loader import load_showcase_context


def define_env(env) -> None:
    """Inject validated catalog sections and metadata into MkDocs Macros."""
    ctx = load_showcase_context(Path(env.project_dir))
    env.variables["showcase_sections"] = ctx.sections
    env.variables["catalog_meta"] = ctx.meta
