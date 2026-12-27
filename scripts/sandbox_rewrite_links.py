#!/usr/bin/env python3
"""Make a built sandbox preview self-contained.

Run by .github/workflows/pages.yml on the built sandbox only (never the live
site). Prebuilt pages (already-rendered HTML with `layout: null`) hard-code
root-relative links such as /assets/... and /in-court/, which would load the
live site's CSS, JS and pages from inside the preview. This rewrites them to
/sandbox/<id>/..., adds the preview banner to pages that lack it, and points
"/assets/" strings in the sandbox's JavaScript at the sandbox copy.

Usage: sandbox_rewrite_links.py <built sandbox dir> <id> <live url>
"""
import re
import sys
from pathlib import Path

root, sid, live = Path(sys.argv[1]), sys.argv[2], sys.argv[3].rstrip("/") or "/"
prefix = f"/sandbox/{sid}"

ATTR = re.compile(r'(\b(?:href|src|action|poster|data-src|data-href)\s*=\s*)(["\'])/(?!/|sandbox/)', re.I)
SRCSET = re.compile(r'(\bsrcset\s*=\s*)(["\'])([^"\']*)\2', re.I)
CSS_URL = re.compile(r'url\(\s*(["\']?)/(?!/|sandbox/)')
JS_ASSET = re.compile(r'(["\'`])/assets/')
BANNER = (
    '<div class="sandbox-banner" role="note" style="background:repeating-linear-gradient(-45deg,#FFF3C4,#FFF3C4 12px,#FFE89A 12px,#FFE89A 24px);'
    'color:#1F4F78;border-bottom:2px solid #1F4F78;font:600 14px/1.4 system-ui,sans-serif;padding:8px 16px;position:relative;z-index:1000">'
    f'<strong>Preview</strong> of update “{sid}”. This is not the live site. · <span lang="es">Vista previa: no es el sitio publicado.</span> '
    f'<a href="{live}" style="color:#1F4F78;text-decoration:underline">Visit the live website</a></div>'
)


def fix_srcset(m):
    parts = []
    for item in m.group(3).split(","):
        s = item.strip()
        if s.startswith("/") and not s.startswith("//") and not s.startswith("/sandbox/"):
            s = prefix + s
        parts.append(s)
    return f"{m.group(1)}{m.group(2)}{', '.join(parts)}{m.group(2)}"


changed = 0
for path in root.rglob("*"):
    if not path.is_file():
        continue
    suffix = path.suffix.lower()
    if suffix not in (".html", ".css", ".js"):
        continue
    text = path.read_text(encoding="utf-8", errors="surrogateescape")
    new = text
    if suffix == ".html":
        new = ATTR.sub(lambda m: f"{m.group(1)}{m.group(2)}{prefix}/", new)
        new = SRCSET.sub(fix_srcset, new)
        new = CSS_URL.sub(lambda m: f"url({m.group(1)}{prefix}/", new)
        if "sandbox-banner" not in new:
            new, n = re.subn(r"(<body\b[^>]*>)", r"\1" + BANNER.replace("\\", "\\\\"), new, count=1, flags=re.I)
    elif suffix == ".css":
        new = CSS_URL.sub(lambda m: f"url({m.group(1)}{prefix}/", new)
    else:
        new = JS_ASSET.sub(lambda m: f"{m.group(1)}{prefix}/assets/", new)
    if new != text:
        path.write_text(new, encoding="utf-8", errors="surrogateescape")
        changed += 1
print(f"Sandbox links rewritten in {changed} files under {prefix}/")
