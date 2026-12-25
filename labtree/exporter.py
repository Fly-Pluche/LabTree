"""Web asset resolution, virtual bundle compatibility, and offline HTML export.

Zero-dependency, zero-build frontend packaging:
- Live HTTP mode serves ordered CSS/JS modules under ``labtree/web/{css,js}/``.
- Legacy requests for ``/static/styles.css`` or ``/static/app.js`` (including custom
  project overrides) continue to work seamlessly.
- Offline export inlines every ``/static/...`` stylesheet and script referenced by
  ``index.html`` into a self-contained ``file://``-safe HTML snapshot.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING

from .redact import redact_obj
from .schema import ID_CLEAN_RE, now_iso

if TYPE_CHECKING:
    from .store import CockpitStore

BUNDLED_WEB_DIR = Path(__file__).resolve().parent / "web"

WEB_CSS_FILES: tuple[str, ...] = (
    "css/tokens.css",
    "css/base.css",
    "css/tables.css",
    "css/tree.css",
    "css/views.css",
)

WEB_JS_FILES: tuple[str, ...] = (
    "js/state.js",
    "js/i18n.js",
    "js/format.js",
    "js/handoff.js",
    "js/svg-diagrams.js",
    "js/overlays.js",
    "js/views/overview.js",
    "js/views/decision.js",
    "js/views/tree.js",
    "js/views/compare.js",
    "js/views/ops.js",
    "js/drawers.js",
    "js/main.js",
)

_LINK_STATIC_RE = re.compile(
    r'<link[^>]+href=["\']/?static/([^"\'?#]+)(?:\?[^"\']*)?["\'][^>]*>',
    flags=re.IGNORECASE,
)
_SCRIPT_STATIC_RE = re.compile(
    r'<script[^>]+src=["\']/?static/([^"\'?#]+)(?:\?[^"\']*)?["\'][^>]*>\s*</script>',
    flags=re.IGNORECASE,
)

_MIME_TYPES: dict[str, str] = {
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
}


def resolve_html_path(base_dir: Path) -> Path:
    """Resolve index.html (preferring project-local override over bundled web UI)."""
    local = base_dir / "index.html"
    return local if local.is_file() else (BUNDLED_WEB_DIR / "index.html")


def resolve_static_roots(base_dir: Path) -> list[Path]:
    """Return ordered static asset search roots (project overrides first, bundled fallback last)."""
    roots: list[Path] = []
    local_static = base_dir / "static"
    if local_static.is_dir():
        roots.append(local_static)
    roots.append(BUNDLED_WEB_DIR)
    return roots


def find_static_file(base_dir: Path, rel_path: str) -> Path | None:
    """Safely resolve a relative static file path under static roots, blocking traversal."""
    clean = rel_path.lstrip("/")
    if not clean or ".." in Path(clean).parts:
        return None
    for root in resolve_static_roots(base_dir):
        root_res = root.resolve()
        cand = (root / clean).resolve()
        try:
            cand.relative_to(root_res)
        except ValueError:
            continue
        if cand.is_file():
            return cand
    return None


def _concat_manifest_text(base_dir: Path, rel_files: tuple[str, ...]) -> str | None:
    parts: list[str] = []
    for rel in rel_files:
        fp = find_static_file(base_dir, rel)
        if fp is None:
            return None
        parts.append(fp.read_text(encoding="utf-8"))
    return "\n".join(parts)


def read_static_asset(base_dir: Path, rel_path: str) -> tuple[bytes, str] | None:
    """Read a static asset by relative path, falling back to virtual bundles for styles.css/app.js."""
    clean = rel_path.lstrip("/")
    if not clean or ".." in Path(clean).parts:
        return None

    direct = find_static_file(base_dir, clean)
    if direct is not None:
        ctype = _MIME_TYPES.get(direct.suffix.lower(), "application/octet-stream")
        return direct.read_bytes(), ctype

    # Backwards-compatible virtual bundles when modular web assets replace monolithic files.
    if clean == "styles.css":
        merged = _concat_manifest_text(base_dir, WEB_CSS_FILES)
        if merged is not None:
            return merged.encode("utf-8"), _MIME_TYPES[".css"]
    elif clean == "app.js":
        merged = _concat_manifest_text(base_dir, WEB_JS_FILES)
        if merged is not None:
            return merged.encode("utf-8"), _MIME_TYPES[".js"]
    return None


def _read_static_text(base_dir: Path, rel_path: str) -> str | None:
    asset = read_static_asset(base_dir, rel_path)
    if asset is None:
        return None
    return asset[0].decode("utf-8")


def render_index_html(base_dir: Path) -> str:
    """Read index.html, honoring legacy project-local static/styles.css or static/app.js overrides."""
    html_file = resolve_html_path(base_dir)
    if not html_file.is_file():
        raise FileNotFoundError("index.html not found")
    raw_html = html_file.read_text(encoding="utf-8")

    # Project-provided custom index.html is always respected verbatim.
    if html_file.resolve() == (base_dir / "index.html").resolve():
        return raw_html

    local_static = base_dir / "static"
    if (local_static / "styles.css").is_file():
        css_links = "\n".join(f'  <link rel="stylesheet" href="/static/{rel}" />' for rel in WEB_CSS_FILES)
        if css_links in raw_html:
            raw_html = raw_html.replace(css_links, '  <link rel="stylesheet" href="/static/styles.css" />', 1)
    if (local_static / "app.js").is_file():
        js_scripts = "\n".join(f'<script src="/static/{rel}"></script>' for rel in WEB_JS_FILES)
        if js_scripts in raw_html:
            raw_html = raw_html.replace(js_scripts, '<script src="/static/app.js"></script>', 1)
    return raw_html


def export_static_html(store: CockpitStore, *, use_bundled_ui: bool = False) -> tuple[str, str]:
    """Bundle index.html, all referenced /static/ CSS/JS assets, and redacted snapshot into one HTML file."""
    web_base = BUNDLED_WEB_DIR if use_bundled_ui else store.base_dir
    raw_html = render_index_html(web_base)

    def _inline_css(match: re.Match[str]) -> str:
        rel = match.group(1)
        if not rel.lower().endswith(".css"):
            return match.group(0)
        css_text = _read_static_text(web_base, rel)
        if css_text is None:
            return match.group(0)
        safe_css = re.sub(r"</style", r"<\/style", css_text, flags=re.IGNORECASE)
        return f"<style>\n{safe_css}\n</style>"

    def _inline_js(match: re.Match[str]) -> str:
        rel = match.group(1)
        if not rel.lower().endswith(".js"):
            return match.group(0)
        js_text = _read_static_text(web_base, rel)
        if js_text is None:
            return match.group(0)
        safe_js = re.sub(r"</script", r"<\/script", js_text, flags=re.IGNORECASE)
        return f"<script>\n{safe_js}\n</script>"

    raw_html = _LINK_STATIC_RE.sub(_inline_css, raw_html)
    raw_html = _SCRIPT_STATIC_RE.sub(_inline_js, raw_html)

    snapshot = store.get_merged_payload(static_mode=True)
    snapshot["exported_at"] = now_iso()
    snapshot["brief_text"] = store.brief(max_chars=2400)
    snapshot, _ = redact_obj(snapshot)
    safe_json = (
        json.dumps(snapshot, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
    inject = f"<script>window.__STATIC_SNAPSHOT__ = {safe_json};</script>\n"
    if "</head>" in raw_html:
        out_html = raw_html.replace("</head>", inject + "</head>", 1)
    else:
        out_html = inject + raw_html

    stamp = time.strftime("%Y%m%d-%H%M")
    proj = ID_CLEAN_RE.sub("-", str(snapshot["state"].get("project") or "experiment")).strip("-") or "experiment"
    filename = f"{proj}-cockpit-{stamp}.html"
    return out_html, filename
