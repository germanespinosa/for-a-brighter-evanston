#!/usr/bin/env python3
"""Check the open sandbox update before a preview push or publication.

Run from the repository root, on the sandbox branch:

  python3 scripts/sandbox_check.py [--base origin/main] [--url https://forabrighterevanston.org/sandbox/<id>/]

It compares the sandbox with the live site (main) and reports:

  BLOCKING     real problems: the news list changed, a secret was added,
               a page's settings are broken, a file is too big, or (with
               --url) a changed page or one of its links doesn't load
  OWNER OK     changes that need a yes from German or Kerstin (styles,
               scripts, site settings, deleting pages, code in pages,
               pledge settings, ...). A sandbox commit with the trailer
               "Owner-approval: <German|Kerstin> ..." records that yes.
  WARNINGS     things that will probably look or work wrong
  SPANISH      which changed content has, or lacks, a Spanish counterpart
  CHANGES      a plain list of what changed

There are no exact-commit pins and no private approval files: the same rules
apply to every update, and an owner's yes is recorded in the sandbox history.

Exit code: 0 = ready, 3 = ready except for missing owner approval (the
preview may still be pushed), 1 = blocking problems, 2 = usage error.
Uses only the Python standard library (PyYAML is used for YAML if present).
"""
import argparse
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

def _repo_root():
    """The repository being checked: the current directory's git checkout.

    Fabian runs the latest checker from main (copied to a temporary file), so the
    root comes from the working directory, not from where this file lives.
    """
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], check=True,
                             capture_output=True, text=True).stdout.strip()
        if top:
            return Path(top)
    except (OSError, subprocess.CalledProcessError):
        pass
    return Path(__file__).resolve().parent.parent


ROOT = _repo_root()

# ---------------------------------------------------------------- policy ---
OWNERS = ("German", "Kerstin")
APPROVAL_TRAILER = re.compile(r"^Owner-approval:\s*(German|Kerstin)\b.*$", re.M | re.I)

TEXT_DATA_FILES = {
    "_data/i18n/en.yml", "_data/i18n/es.yml", "_data/new_homes.yml", "_data/news_page.yml",
    "_data/event.yml", "_data/hero.yml", "_data/pledge.yml", "_data/pledge_page.yml",
    "_data/pledge_embed.yml",
}
# Settings inside text files: changing them needs an owner's yes.
LOCKED_DATA_KEYS = {
    "_data/pledge.yml": re.compile(r"(endpoint|turnstile_sitekey|mailchimp(\..+)?|(en|es)\.(page_url|embed_url|privacy_url))"),
    "_data/pledge_page.yml": re.compile(r"(sources\[\d+\]\.url|(en|es)\.ways\[\d+\]\.url)"),
}
NEWS_FILE = "data/news.json"
MEDIA_DIRS = ("assets/img/", "assets/files/", "assets/redesign-static/assets/")
MEDIA_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".pdf", ".svg", ".ics", ".mp4", ".webm", ".mov", ".m4v",
             ".mp3", ".m4a", ".vtt", ".docx", ".xlsx", ".pptx", ".csv", ".txt"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
PAGE_EXT = {".html", ".md"}
TEMPLATE_DIRS = ("_includes/", "_layouts/")
TEMPLATE_EXT = {".html", ".liquid", ".md", ".markdown"}
# Changing these needs an owner's yes (not a blocker).
OWNER_PREFIXES = ("assets/css/", "assets/js/", ".github/", "scripts/", "docs/", "apps-script/",
                  "_plugins/", "_sass/", "data/")
OWNER_FILES = {"_config.yml", "CNAME", "Gemfile", "Gemfile.lock", "robots.txt", "sitemap.xml",
               "favicon.svg", "favicon.ico", "404.html", "README.md", "AGENTS.md", ".gitignore"}
MEDIA_WARN_BYTES = 500 * 1024
MEDIA_MAX_BYTES = 95 * 1024 * 1024   # GitHub rejects files over 100 MB
MEDIA_BIG_BYTES = 5 * 1024 * 1024

CODE_IN_CONTENT = [
    (re.compile(r"<\s*script\b", re.I), "a <script> tag"),
    (re.compile(r"<\s*style\b", re.I), "a <style> block"),
    (re.compile(r"<\s*(iframe|object|embed|frame|frameset|applet)\b", re.I), "an embedded frame or object"),
    (re.compile(r"<\s*form\b", re.I), "a <form>"),
    (re.compile(r"<\s*(link|meta|base)\b", re.I), "a <link>, <meta> or <base> tag"),
    (re.compile(r"\son[a-z]+\s*=", re.I), "an inline event handler (onclick=…)"),
    (re.compile(r"javascript\s*:", re.I), "a javascript: link"),
]
WARN_PATTERNS = [
    (re.compile(r"\sstyle\s*=", re.I), "inline style=\"…\" (prefer the site's existing styles)"),
    (re.compile(r"""\s(?:href|src)\s*=\s*["']/(?!/)""", re.I),
     "a link or image starting with \"/\" without | relative_url (it leaves the sandbox; write {{ '/path/' | relative_url }})"),
    (re.compile(r"""<img\b[^>]*\ssrc\s*=\s*["']https?://""", re.I), "an image loaded from another website (upload it to assets/img/)"),
    (re.compile(r"<img\b(?![^>]*\salt\s*=)[^>]*>", re.I), "an image without alt text"),
]
SECRETS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),                          # AWS access key
    re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),                     # Google API key
    re.compile(r"\b(?:ghp|gho|ghs|github_pat)_[0-9A-Za-z_]{20,}"),  # GitHub token
    re.compile(r"\bxox[abpors]-[0-9A-Za-z-]{10,}"),               # Slack token
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),                       # API secret keys
    re.compile(r"\b[0-9a-f]{32}-us\d{1,2}\b"),                    # Mailchimp API key
]
FRONT_MATTER_KEYS = {"layout", "lang", "title", "seo_title", "description", "alt_url", "share_title",
                     "share_description", "share_image", "nav", "css", "scripts", "body_class",
                     "permalink", "is_home", "sitemap", "redirect_to", "canonical_url"}
BEHAVIOR_KEYS = ("css", "scripts", "nav", "is_home", "permalink")


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True, text=True).stdout


def git_show(rev, path):
    try:
        return git("show", f"{rev}:{path}")
    except subprocess.CalledProcessError:
        return None


def load_yaml(text):
    try:
        import yaml  # type: ignore
    except ImportError:
        return None
    try:
        return yaml.safe_load(text)
    except Exception:
        return None


def split_front_matter(text):
    if not text.startswith("---"):
        return None, text
    end = text.find("\n---", 3)
    if end < 0:
        return None, text
    return text[3:end].strip("\n"), text[end + 4:]


def parse_front_matter(fm):
    if fm is None:
        return {}
    data = load_yaml(fm)
    if data is None:  # small fallback parser: key: value lines
        data = {}
        for line in fm.splitlines():
            m = re.match(r"^([A-Za-z_]+):\s*(.*)$", line)
            if not m:
                continue
            value = re.split(r"\s+#", m.group(2).strip(), maxsplit=1)[0].strip()
            try:
                value = json.loads(value)
            except (ValueError, TypeError):
                if len(value) > 1 and value[0] == value[-1] == "'":
                    value = value[1:-1].replace("''", "'")
                elif re.fullmatch(r"\[\s*[^\[\]]*\]", value):
                    value = [v.strip().strip("'\"") for v in value[1:-1].split(",") if v.strip()]
                elif value.lower() in {"", "null", "~", "true", "false", "yes", "no"}:
                    value = None if value.lower() in {"", "null", "~"} else value.lower() in {"true", "yes"}
            data[m.group(1)] = value
    return data if isinstance(data, dict) else {}


def key_paths(obj, prefix=""):
    out = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{prefix}.{k}" if prefix else str(k)
            out.add(p)
            out |= key_paths(v, p)
    elif isinstance(obj, list):
        for v in obj:
            out |= key_paths(v, prefix + "[]")
    return out


def flat_values(obj, prefix=""):
    out = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.update(flat_values(v, f"{prefix}.{k}" if prefix else str(k)))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.update(flat_values(v, f"{prefix}[{i}]"))
    else:
        out[prefix] = obj
    return out


def page_url(path, fm):
    if isinstance(fm.get("permalink"), str) and fm["permalink"]:
        return fm["permalink"]
    p = path[:-len(Path(path).suffix)]
    p = p[:-5] if p.endswith("index") else p + "/"
    return "/" + p.lstrip("/")


def home_share_images():
    images = set()
    for lang in ("en", "es"):
        target = ROOT / f"_data/i18n/{lang}.yml"
        if target.is_file():
            for value in re.findall(r"^\s*share_image:\s*['\"]?([^'\"\s#]+)", target.read_text(encoding="utf-8"), re.M):
                images.add(value)
    return images


CODE_SOURCE = re.compile(
    r"""<\s*(script|iframe|embed|object|form|link|base)\b[^>]*?\b(?:src|href|action|data)\s*=\s*["']([^"']+)["']""", re.I)


def code_hosts(text):
    """Outside websites a page loads scripts, frames, stylesheets or form posts from."""
    hosts = set()
    for _tag, url in CODE_SOURCE.findall(text or ""):
        url = url.strip()
        if url.startswith("//"):
            url = "https:" + url
        parts = urlsplit(url)
        if parts.scheme in ("http", "https") and parts.netloc:
            hosts.add(parts.netloc.lower())
    return hosts


_SITE_INDEX = {}


def site_index(base):
    """What the site already uses at `base`: outside code hosts, page settings, permalinks."""
    if base in _SITE_INDEX:
        return _SITE_INDEX[base]
    hosts, settings, permalinks = set(), {k: set() for k in BEHAVIOR_KEYS}, {}
    for path in git("ls-tree", "-r", "--name-only", base).splitlines():
        if Path(path).suffix.lower() not in PAGE_EXT | TEMPLATE_EXT:
            continue
        text = git_show(base, path) or ""
        hosts |= code_hosts(text)
        fm_text, _ = split_front_matter(text)
        fm = parse_front_matter(fm_text) if fm_text is not None else {}
        for k in BEHAVIOR_KEYS:
            if k in fm:
                settings[k].add(repr(fm[k]))
        if fm.get("permalink"):
            permalinks[str(fm["permalink"]).strip("/")] = path
    _SITE_INDEX[base] = (hosts, settings, permalinks)
    return _SITE_INDEX[base]


def unclosed_liquid(text):
    """Return the first Liquid tag that is opened and never closed, else None.

    Jekyll only fails on an opener ({{ or {%) with no closer after it. Extra closers
    (CSS or JavaScript ending in }} or %}) are plain text to Liquid and are harmless.
    """
    pos = 0
    while True:
        i, j = text.find("{{", pos), text.find("{%", pos)
        starts = [x for x in (i, j) if x != -1]
        if not starts:
            return None
        start = min(starts)
        opener = text[start:start + 2]
        closer = "}}" if opener == "{{" else "%}"
        end = text.find(closer, start + 2)
        if end == -1:
            line = text.count("\n", 0, start) + 1
            return f"{opener} on line {line} is never closed with {closer}"
        pos = end + 2


def share_image_problem(image, added_files, generic):
    if not isinstance(image, str) or not image.strip():
        return "is missing: new pages should have their own sharing image"
    if not re.fullmatch(r"/assets/img/[A-Za-z0-9_./-]+", image) or ".." in image \
            or Path(image).suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}:
        return "must be a local /assets/img/ JPG, PNG or WebP path"
    if image in generic:
        return "is the generic home sharing card; a page-specific image is better"
    target = ROOT / image[1:]
    if target.is_symlink() or not target.is_file():
        return "points to a file that doesn't exist"
    return None


class LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.metadata, self.in_head = [], {}, False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "head":
            self.in_head = True
        if tag == "meta" and self.in_head:
            key = a.get("property") or a.get("name")
            if key:
                self.metadata.setdefault(key, []).append(a.get("content", ""))
        for attr in ("href", "src"):
            if a.get(attr) and tag in ("a", "img", "link", "script", "source"):
                self.links.append((tag, a[attr]))

    def handle_endtag(self, tag):
        if tag == "head":
            self.in_head = False

    handle_startendtag = handle_starttag


def fetch(url, method="GET", timeout=20):
    req = urllib.request.Request(url, method=method, headers={"User-Agent": "fabian-sandbox-check"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, (r.read().decode("utf-8", "replace") if method == "GET" else ""), r.headers.get_content_type()
    except urllib.error.HTTPError as e:
        return e.code, "", ""
    except Exception as e:
        return 0, str(e), ""


def link_status(url):
    code, _, _ = fetch(url, method="HEAD", timeout=10)
    if code in (0, 403, 405):
        code, _, _ = fetch(url, timeout=10)
    return code


def owner_approvals(base):
    """Owner approvals recorded as commit trailers in the sandbox history."""
    try:
        log = git("log", "--format=%B%x00", f"{base}..HEAD")
    except subprocess.CalledProcessError:
        return []
    return [m.group(0).strip() for m in APPROVAL_TRAILER.finditer(log)]


def check(base, url=None):
    blocking, owner, warnings, spanish, changes = [], [], [], [], []

    def needs_owner(what):
        owner.append(what)

    try:
        git("rev-parse", "--verify", base)
    except subprocess.CalledProcessError:
        return {"blocking": [f"Can't find {base}. Run git fetch origin first."], "owner": [], "warnings": [],
                "spanish": [], "changes": [], "approvals": []}
    entries = []
    for line in git("diff", "--name-status", "--no-renames", f"{base}...HEAD").splitlines():
        status, path = line.split("\t", 1)
        entries.append((status[0], path))
    if git("status", "--porcelain", "--untracked-files=no").strip():
        warnings.append("There are uncommitted changes; only committed changes are checked.")

    added_files = {p for s, p in entries if s == "A"}
    all_files = set(git("ls-files").splitlines())
    changed_pages, changed_data = [], []

    for status, path in entries:
        verb = {"A": "added", "M": "changed", "D": "deleted"}.get(status, "changed")
        ext = Path(path).suffix.lower()
        target = ROOT / path

        if status != "D":
            if target.is_symlink():
                blocking.append(f"{path} is a symlink; symlinks aren't allowed.")
                continue
            try:
                text = target.read_text(encoding="utf-8") if target.stat().st_size < MEDIA_BIG_BYTES else ""
            except (UnicodeDecodeError, OSError):
                text = ""
            for rx in SECRETS:
                if rx.search(text):
                    blocking.append(f"{path} contains what looks like a password, key or token. Remove it; secrets never go in this public repository.")
                    break

        if path == NEWS_FILE:
            blocking.append("The news list (data/news.json) was changed. News is handled only in #news; undo this change.")
            continue

        if path.startswith(TEMPLATE_DIRS) and ext in TEMPLATE_EXT:
            if status == "D":
                needs_owner(f"{path} (template) deleted")
            else:
                old = git_show(base, path) or ""
                for rx, what in CODE_IN_CONTENT:
                    if len(rx.findall(text)) > len(rx.findall(old)) and what not in ("a <link>, <meta> or <base> tag",):
                        needs_owner(f"{path}: adds {what} to a shared template")
                warnings.append(f"{path}: a shared template; check every page that uses it, in both languages.")
            changes.append(f"Template {verb}: {path}")
            continue

        if path in TEXT_DATA_FILES:
            if status == "D":
                needs_owner(f"{path} (page text file) deleted")
            else:
                changed_data.append(path)
            changes.append(f"Text {verb}: {path}")
            continue

        if path.startswith(MEDIA_DIRS):
            if status == "D":
                changes.append(f"File deleted: {path}")
                warnings.append(f"{path} was deleted; check nothing still uses it.")
                continue
            if ext not in MEDIA_EXT:
                needs_owner(f"{path}: {ext or 'this'} file type in {path.split('/')[1]}/")
            size = target.stat().st_size
            if size > MEDIA_MAX_BYTES:
                blocking.append(f"{path} is {size/1048576:.1f} MB; GitHub can't store files over 100 MB. Compress it or host it elsewhere (for example YouTube).")
            elif size > MEDIA_BIG_BYTES:
                warnings.append(f"{path} is {size/1048576:.1f} MB; large files load slowly on phones.")
            elif size > MEDIA_WARN_BYTES and ext in IMAGE_EXT:
                warnings.append(f"{path} is {size//1024} KB; resize images to about 1600 px wide (under 500 KB).")
            changes.append(f"File {verb}: {path} ({size//1024} KB)")
            continue

        if path in OWNER_FILES or path.startswith(OWNER_PREFIXES) or path.startswith("."):
            needs_owner(f"{path} {verb} (site structure, styles, scripts or settings)")
            changes.append(f"Structure {verb}: {path}")
            continue

        if ext in PAGE_EXT and not path.startswith("_"):
            if status == "D":
                needs_owner(f"published page {path} deleted (add a redirect or link if it was shared)")
                changes.append(f"Page deleted: {path}")
                continue
            fm_text, body = split_front_matter(text)
            fm = parse_front_matter(fm_text)
            changed_pages.append((path, fm_text is not None, fm, body, status))
            changes.append(f"Page {verb}: {path} → {page_url(path, fm)}")
            continue

        needs_owner(f"{path} {verb} (outside pages, page text and media)")
        changes.append(f"Other {verb}: {path}")

    # ---- pages
    generic = home_share_images()
    for path, has_fm, fm, body, status in changed_pages:
        layout = fm.get("layout") if has_fm else None
        # Prebuilt pages (already-rendered HTML: no settings block, or `layout: null`) and
        # redirect stubs carry their own <head>; the layout/title/description/sharing-card
        # rules don't apply to them. Every other check still does.
        prebuilt = (not has_fm and path.endswith(".html")) or (has_fm and layout in (None, "null", "none", ""))
        redirect = layout == "redirect"
        if not has_fm and not prebuilt:
            blocking.append(f"{path}: missing the page settings block (front matter between --- lines).")
            continue
        if not prebuilt:
            if not isinstance(layout, str) or not any(f"_layouts/{layout}{e}" in all_files for e in TEMPLATE_EXT):
                blocking.append(f"{path}: layout {layout!r} doesn't exist in _layouts/.")
        if has_fm and fm.get("lang") not in ("en", "es") and not prebuilt:
            warnings.append(f"{path}: lang should be \"en\" or \"es\" (found {fm.get('lang')!r}).")
        if not prebuilt and not redirect:
            for k in ("title", "description"):
                if not isinstance(fm.get(k), str) or not fm[k].strip():
                    warnings.append(f"{path}: {k} is missing or empty (used for the browser tab and search results).")
        extra = set(fm) - FRONT_MATTER_KEYS
        if extra:
            warnings.append(f"{path}: unusual settings {sorted(extra)}.")
        base_text = git_show(base, path)
        base_fm = parse_front_matter(split_front_matter(base_text)[0]) if base_text is not None else {}
        known_hosts, known_settings, permalinks = site_index(base)
        for k in BEHAVIOR_KEYS:
            if fm.get(k) == base_fm.get(k):
                continue
            if k == "permalink":
                owner_of = permalinks.get(str(fm.get(k) or "").strip("/"))
                if fm.get(k) and owner_of and owner_of != path:
                    blocking.append(f"{path}: permalink {fm[k]} is already used by {owner_of}; one page would replace the other.")
                elif base_text is not None:
                    needs_owner(f"{path}: page address (permalink) changed")
                continue
            # A new page may reuse settings other pages already use; only new values need a yes.
            if base_text is None and (k not in fm or repr(fm[k]) in known_settings[k]):
                continue
            needs_owner(f"{path}: page setting {k!r} {'set' if base_text is None else 'changed'}")
        if status == "A" and not prebuilt and not redirect:
            problem = share_image_problem(fm.get("share_image"), added_files, generic)
            if problem == "points to a file that doesn't exist":
                blocking.append(f"{path}: share_image {problem}.")
            elif problem:
                warnings.append(f"{path}: share_image {problem}.")
        base_body = split_front_matter(base_text)[1] if base_text is not None else ""
        new_hosts = sorted(code_hosts(body) - code_hosts(base_body) - known_hosts)
        if new_hosts:
            needs_owner(f"{path}: loads scripts, frames, styles or forms from a website the site doesn't use yet: {', '.join(new_hosts)}")
        if not prebuilt and base_text is not None:
            # Editing an existing page: new code in its content still needs a yes.
            for rx, what in CODE_IN_CONTENT:
                if len(rx.findall(body)) > len(rx.findall(base_body)):
                    needs_owner(f"{path}: adds {what} to page content")
        for rx, what in WARN_PATTERNS:
            if len(rx.findall(body)) > len(rx.findall(base_body)):
                warnings.append(f"{path}: contains {what}.")
        problem = unclosed_liquid(body) if has_fm else None
        if problem:
            blocking.append(f"{path}: template tag {problem}; the site build would fail.")
        alt = fm.get("alt_url")
        if redirect:
            continue
        if not alt and prebuilt:
            continue
        if not alt:
            spanish.append(f"{page_url(path, fm)} has no {'Spanish' if fm.get('lang') == 'en' else 'English'} version linked (no alt_url).")
        else:
            t = str(alt).strip("/")
            options = {f"{t}/index.html", f"{t}/index.md", f"{t}.html", f"{t}.md"} if t else {"index.html"}
            if not options & all_files:
                warnings.append(f"{path}: alt_url {alt} points to a page that doesn't exist yet (the language switch would lead nowhere).")
            elif not any(p in options for p, *_ in changed_pages):
                spanish.append(f"{page_url(path, fm)} changed, but its other-language version ({alt}) did not.")
            else:
                spanish.append(f"{page_url(path, fm)} ↔ {alt}: both versions are in this update.")

    # ---- page text files
    for path in changed_data:
        head = load_yaml((ROOT / path).read_text(encoding="utf-8"))
        base_data = load_yaml(git_show(base, path) or "")
        if head is None:
            try:
                import yaml  # noqa: F401
                blocking.append(f"{path}: not valid YAML after the change.")
            except ImportError:
                warnings.append(f"{path}: couldn't validate YAML (PyYAML not installed); check the sandbox build.")
            continue
        added = key_paths(head) - key_paths(base_data)
        removed = key_paths(base_data) - key_paths(head)
        if added or removed:
            needs_owner(f"{path}: settings added or removed ({', '.join(sorted(added | removed)[:6])})")
        hv, bv = flat_values(head), flat_values(base_data or {})
        changed_keys = sorted(k for k in hv if bv.get(k) != hv[k])
        for k in changed_keys:
            v = hv[k]
            if isinstance(v, str) and any(rx.search(v) for rx, _ in CODE_IN_CONTENT):
                needs_owner(f"{path} → {k}: contains code")
        locked = LOCKED_DATA_KEYS.get(path)
        if locked:
            for k in sorted(set(changed_keys) | (set(bv) - set(hv))):
                if locked.fullmatch(k):
                    needs_owner(f"{path} → {k}: a pledge setting (where pledges go, the signup form or a pledge link)")
        if changed_keys:
            changes.append(f"  {path}: {len(changed_keys)} value(s) changed: {', '.join(changed_keys[:8])}{' …' if len(changed_keys) > 8 else ''}")
        en = {k[3:] for k in changed_keys if k.startswith("en.")}
        es = {k[3:] for k in changed_keys if k.startswith("es.")}
        if path in ("_data/i18n/en.yml", "_data/i18n/es.yml"):
            other = "_data/i18n/es.yml" if path.endswith("en.yml") else "_data/i18n/en.yml"
            if other not in changed_data:
                spanish.append(f"{path} changed but {other} did not.")
        elif en ^ es:
            spanish.append(f"{path}: changed in one language only: {', '.join(sorted(en ^ es)[:6])}.")

    # ---- deployed sandbox
    if url:
        base_url = url if url.endswith("/") else url + "/"
        code, _, _ = fetch(base_url)
        if code != 200:
            blocking.append(f"The sandbox {base_url} doesn't load (HTTP {code}). Wait for the build to finish.")
        pages = [(p, fm, st, urljoin(base_url, page_url(p, fm).lstrip("/"))) for p, ok, fm, _, st in changed_pages if ok]
        with ThreadPoolExecutor(max_workers=16) as pool:
            fetched = list(pool.map(lambda item: fetch(item[3]), pages))
        to_check = {}
        for (path, fm, st, page), (code, html, _) in zip(pages, fetched):
            if code != 200:
                blocking.append(f"{page} doesn't load (HTTP {code}).")
                continue
            parser = LinkParser()
            parser.feed(html)
            if st == "A":
                expected = {"og:title": fm.get("share_title") or fm.get("title"),
                            "og:description": fm.get("share_description") or fm.get("description"),
                            "og:image": urljoin(base_url, str(fm.get("share_image", "")).lstrip("/"))}
                for key, value in expected.items():
                    if not value or parser.metadata.get(key) != [value]:
                        warnings.append(f"{page}: sharing tag {key} is missing or doesn't match the page settings.")
                img_code, _, mime = fetch(expected["og:image"])
                if img_code != 200 or not mime.startswith("image/"):
                    blocking.append(f"{page}: the sharing image doesn't load (HTTP {img_code}).")
            for tag, link in parser.links:
                full = urljoin(page, link).split("#")[0]
                parts = urlsplit(full)
                if parts.scheme in ("http", "https") and parts.netloc == urlsplit(base_url).netloc:
                    to_check.setdefault(full, (page, tag, link))
        with ThreadPoolExecutor(max_workers=16) as pool:
            statuses = dict(zip(to_check, pool.map(link_status, list(to_check))))
        for full, (page, tag, link) in to_check.items():
            code = statuses[full]
            if code >= 400 or code == 0:
                blocking.append(f"{page}: broken {'image' if tag == 'img' else 'link'} → {link} (HTTP {code}).")
            elif "/sandbox/" in base_url and "/sandbox/" not in urlsplit(full).path and tag in ("a", "img"):
                warnings.append(f"{page}: {tag} {link} points to the live site instead of the sandbox.")

    return {"blocking": blocking, "owner": owner, "warnings": warnings, "spanish": spanish,
            "changes": changes, "approvals": owner_approvals(base)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="origin/main", help="what the sandbox is compared to (default origin/main)")
    ap.add_argument("--url", help="deployed sandbox address, e.g. https://forabrighterevanston.org/sandbox/faq-page/")
    ap.add_argument("--json", action="store_true", help="print the report as JSON")
    args, unknown = ap.parse_known_args()
    report = check(args.base, args.url)
    if unknown:
        report["warnings"].insert(0, f"Ignored old options {unknown}: approval files and pins no longer exist; record an owner's yes with an Owner-approval: commit trailer.")
    approved = bool(report["approvals"])
    if report["blocking"]:
        result, code = "NOT READY: fix the blocking problems", 1
    elif report["owner"] and not approved:
        result, code = "NEEDS OWNER OK from German or Kerstin before publication (the preview may be pushed)", 3
    else:
        result, code = "OK TO PUBLISH (review warnings)", 0
    report["result"] = result
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for title, key in (("BLOCKING", "blocking"), ("OWNER OK", "owner"), ("WARNINGS", "warnings"),
                           ("SPANISH", "spanish"), ("CHANGES", "changes"), ("APPROVALS", "approvals")):
            print(f"{title} ({len(report[key])})")
            for item in report[key]:
                print(f"  - {item}")
        if report["owner"] and approved:
            print("  (owner approval recorded in the sandbox history covers the OWNER OK items)")
        print("RESULT:", result)
    return code


if __name__ == "__main__":
    sys.exit(main())
