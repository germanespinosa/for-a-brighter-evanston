#!/usr/bin/env python3
"""Validate the open sandbox update before a publish vote.

Run from the repository root, on the sandbox branch:

  python3 scripts/sandbox_check.py [--base origin/main] [--url https://forabrighterevanston.org/sandbox/<id>/]

It compares the sandbox branch with the live site (main) and reports:

  BLOCKING   problems that must be fixed before a vote can start
             (changes outside what #website may change, unsafe HTML,
             broken page settings, news changes, broken pages or links)
  WARNINGS   things that will probably look or work wrong
  SPANISH    which changed content has, or lacks, a Spanish counterpart
  CHANGES    a plain list of what changed, for the summary to the group

With --url it also opens every changed page on the deployed sandbox and
checks that it loads and that its links and images work.

Exit code: 0 = no blocking problems, 1 = blocking problems, 2 = usage error.
Uses only the Python standard library (PyYAML is used for YAML if present).
"""
import argparse
import difflib
import hashlib
import json
import os
import posixpath
import stat
import zipfile
import xml.etree.ElementTree as ET
import re
import subprocess
import sys
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

ROOT = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------- policy ---
# What #website users may change. Everything else is structural.
TEXT_DATA_FILES = {
    "_data/i18n/en.yml", "_data/i18n/es.yml",       # home page, header/footer labels
    "_data/new_homes.yml", "_data/news_page.yml",   # page text and tables
    "_data/event.yml", "_data/hero.yml",            # next meeting, hero photo list
    "_data/pledge.yml", "_data/pledge_page.yml",    # referendum pledge card and page text
    "_data/pledge_embed.yml",                       # "Put the pledge on your site" guide text
}
# Settings inside text files that #website updates may not change: where pledges
# are stored, the Mailchimp signup form, and the pledge pages' own links. Wording
# around them stays editable. Changing these needs German.
LOCKED_DATA_KEYS = {
    "_data/pledge.yml": re.compile(r"(endpoint|turnstile_sitekey|mailchimp(\..+)?|(en|es)\.(page_url|embed_url|privacy_url))"),
    "_data/pledge_page.yml": re.compile(r"(sources\[\d+\]\.url|(en|es)\.ways\[\d+\]\.url)"),
}
# Owner-approved site update (German, Nov. 24, 2026): Kerstin's "Home,
# Hearings, Resources" layout in sandbox/home-hearings-resources only. It may
# add and edit the shared stylesheet (every selector under a .cx class, no
# escapes, imports or external resources) and the three hearing calendar files
# (plain iCalendar text). Everything else follows the normal rules, and the
# sandbox review and the team vote still apply.
SITE_UPDATE_SANDBOX = "home-hearings-resources"
SITE_UPDATE_CSS = "assets/css/campaign.css"
SITE_UPDATE_ICS = {
    "assets/files/d65-closure-hearing-2026-12-01.ics",
    "assets/files/d65-closure-hearing-2026-12-03.ics",
    "assets/files/d65-closure-hearing-2026-12-08.ics",
}
ICS_PROPERTIES = {"BEGIN", "END", "VERSION", "PRODID", "CALSCALE", "METHOD", "UID", "DTSTAMP",
                  "DTSTART", "DTEND", "SUMMARY", "LOCATION", "DESCRIPTION", "URL"}
MEDIA_DIRS = ("assets/img/", "assets/files/")
MEDIA_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".pdf"}
PAGE_EXT = {".html", ".md"}
TEMPLATE_DIRS = ("_includes/", "_layouts/")
TEMPLATE_EXT = {".html", ".liquid", ".md", ".markdown"}
STRUCTURAL_PREFIXES = (
    "_layouts/", "_includes/", "_plugins/", "_sass/", "assets/css/", "assets/js/",
    ".github/", "scripts/", "docs/", "data/", "sandbox/",
)
STRUCTURAL_FILES = {
    "_config.yml", "CNAME", "Gemfile", "Gemfile.lock", "robots.txt", "sitemap.xml",
    "favicon.svg", "404.html", "d65-board-meeting.ics", "README.md", ".gitignore",
}
MEDIA_WARN_BYTES = 500 * 1024
MEDIA_MAX_BYTES = 5 * 1024 * 1024

UNSAFE = [
    (re.compile(r"<\s*script\b", re.I), "a <script> tag"),
    (re.compile(r"<\s*style\b", re.I), "a <style> block"),
    (re.compile(r"<\s*(iframe|object|embed|frame|frameset|applet)\b", re.I), "an embedded frame or object"),
    (re.compile(r"<\s*form\b", re.I), "a <form>"),
    (re.compile(r"<\s*link\b", re.I), "a <link> tag"),
    (re.compile(r"<\s*meta\b", re.I), "a <meta> tag"),
    (re.compile(r"<\s*base\b", re.I), "a <base> tag"),
    (re.compile(r"\son[a-z]+\s*=", re.I), "an inline event handler (onclick=…)"),
    (re.compile(r"javascript\s*:", re.I), "a javascript: link"),
    (re.compile(r"{%-?\s*(include|include_relative|capture|assign\s+site|raw)\b", re.I), "Liquid template code other than links"),
]
WARN_PATTERNS = [
    (re.compile(r"\sstyle\s*=", re.I), "inline style=\"…\" (use the site's existing styles instead)"),
    (re.compile(r"""\s(?:href|src)\s*=\s*["']/(?!/)""", re.I),
     "a link or image starting with \"/\" without | relative_url (it breaks in the sandbox; write {{ '/path/' | relative_url }})"),
    (re.compile(r"""\s(?:href|src)\s*=\s*["']https?://(www\.)?forabrighterevanston\.org""", re.I),
     "a full link to forabrighterevanston.org (use {{ '/path/' | relative_url }} so it works in the sandbox too)"),
    (re.compile(r"""<img\b[^>]*\ssrc\s*=\s*["']https?://""", re.I), "an image loaded from another website (upload it to assets/img/ instead)"),
    (re.compile(r"<img\b(?![^>]*\salt\s*=)[^>]*>", re.I), "an image without alt text"),
]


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
        return yaml.safe_load(text)
    except ImportError:
        return None


def split_front_matter(text):
    if not text.startswith("---"):
        return None, text
    end = text.find("\n---", 3)
    if end < 0:
        return None, text
    return text[3:end].strip("\n"), text[end + 4:]


def parse_front_matter(fm):
    data = load_yaml(fm) if fm is not None else None
    if data is None and fm is not None:  # tiny fallback parser: key: value lines
        data = {}
        for line in fm.splitlines():
            m = re.match(r"^([A-Za-z_]+):\s*(.*)$", line)
            if m:
                value = m.group(2).strip()
                quoted = re.fullmatch(r'''('(?:[^']|'')*'|"(?:[^"\\]|\\.)*")(?:\s+#.*)?''', value)
                if quoted:
                    value = quoted.group(1)
                try:
                    value = json.loads(value)
                except (ValueError, TypeError):
                    if value.startswith("'") and value.endswith("'"):
                        value = value[1:-1].replace("''", "'")
                    elif (m.group(1) == "scripts" and re.fullmatch(
                            r"\[\s*(?:[A-Za-z0-9_.-]+\s*(?:,\s*[A-Za-z0-9_.-]+\s*)*)?\]", value)):
                        value = [item.strip() for item in value[1:-1].split(",") if item.strip()]
                    else:
                        value = re.split(r"\s+#", value, maxsplit=1)[0].strip()
                        # Do not turn YAML booleans, collections or complex
                        # values into apparently valid metadata strings.
                        if (not value or value.lower() in {"null", "~", "true", "false", "yes", "no", "on", "off"}
                                or value.startswith(('"', "'", "[", "{", "|", ">", "&", "*", "!"))
                                or re.fullmatch(r"[-+]?\d[\d.eExXa-fA-F_:+-]*", value)):
                            value = None
                data[m.group(1)] = value
    return data if isinstance(data, dict) else {}


def generic_share_images(base):
    """Reject both previous and current configured home fallbacks."""
    images = set()
    for lang in ("en", "es"):
        path = f"_data/i18n/{lang}.yml"
        current = ROOT / path
        for text in (git_show(base, path), current.read_text(encoding="utf-8") if current.is_file() else None):
            if text:
                # This also works without PyYAML; only the scalar is needed.
                for value in re.findall(r"^\s*share_image:\s*(.+)$", text, re.M):
                    image = parse_front_matter("share_image: " + value).get("share_image")
                    if isinstance(image, str):
                        images.add(image)
    return images


def share_image_problem(image, added_files, generic_images):
    if not isinstance(image, str) or not image.strip():
        return "must be a nonempty local image path for this page"
    if (not re.fullmatch(r"/assets/img/[A-Za-z0-9_./-]+", image)
            or any(part in ("", ".", "..") for part in image[1:].split("/"))
            or Path(image).suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}):
        return "must be a safe /assets/img/ JPG, JPEG, PNG or WebP path (no external URLs or traversal)"
    if image in generic_images:
        return "must be page-specific, not the generic home sharing card"
    path = image[1:]
    target = ROOT / path
    if any(p.is_symlink() for p in (target, *target.parents)) or not target.is_file():
        return "must refer to a regular local image file, not a missing file, directory or symlink"
    if path not in added_files or not git("ls-tree", "HEAD", "--", path).startswith(("100644 ", "100755 ")):
        return "must refer to an image tracked and added with this update, not a pre-existing asset"
    return None


def key_paths(obj, prefix=""):
    """Dict keys only (list items are content and may change length)."""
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
    if fm.get("permalink"):
        return str(fm["permalink"])
    p = path[:-len(Path(path).suffix)]
    if p.endswith("index"):
        p = p[:-5]
    else:
        p += "/"
    return "/" + p.lstrip("/")


class LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.metadata = {}
        self.in_head = False
        self.iframes = []

    def handle_starttag(self, tag, attrs):
        if tag == "iframe":
            self.iframes.append(attrs)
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


class DiscoveryParser(HTMLParser):
    """Collect approved sections as normalized HTML events and reject inert ancestors."""

    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self, marker=("aria-labelledby", "video-title")):
        super().__init__()
        self.marker = marker
        self.sections = []
        self.depth = 0
        self.ancestors = []
        self.inert = False

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        style = re.sub(r"\s+", "", values.get("style") or "").lower()
        hidden = (tag in {"template", "head", "noscript"} or "hidden" in values or "inert" in values
                  or (tag == "details" and "open" not in values)
                  or (values.get("aria-hidden") or "").lower() == "true"
                  or "display:none" in style or "visibility:hidden" in style)
        if not self.depth and tag == "section" and self.marker in attrs:
            self.sections.append([])
            self.depth = 1
            self.inert |= hidden or any(flag for _, flag in self.ancestors)
        elif self.depth and tag == "section":
            self.depth += 1
        if self.depth:
            self.sections[-1].append(("start", tag, tuple(sorted(attrs, key=repr))))
        if tag not in self.VOID:
            self.ancestors.append((tag, hidden))

    def handle_endtag(self, tag):
        if self.depth:
            self.sections[-1].append(("end", tag))
            if tag == "section":
                self.depth -= 1
        for index in range(len(self.ancestors) - 1, -1, -1):
            if self.ancestors[index][0] == tag:
                del self.ancestors[index:]
                break

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_data(self, data):
        text = " ".join(data.split())
        if self.depth and text:
            self.sections[-1].append(("text", text))


def expected_discovery(lang, base_url):
    template = (ROOT / "_includes/pages/home.html").read_text(encoding="utf-8")
    start, end = template.index(VIDEO_START.decode()), template.index(VIDEO_END.decode())
    section = template[start:end]
    conditional = re.search(r"{% if page.lang == 'es' %}(.*?){% else %}(.*?){% endif %}", section, re.S)
    arrow = re.search(r"{%- capture arrow -%}(.*?){%- endcapture -%}", template, re.S)
    if not conditional or not arrow:
        raise ValueError("approved video discovery template cannot be rendered")
    section = section[:conditional.start()] + conditional.group(1 if lang == "es" else 2) + section[conditional.end():]
    section = re.sub(r"{{ '(.*?)' \| relative_url }}",
                     lambda m: urlsplit(base_url).path + m.group(1).lstrip("/"), section)
    section = section.replace("{{ arrow }}", arrow.group(1))
    parser = DiscoveryParser()
    parser.feed(section)
    return parser.sections


class TemplateSafetyParser(HTMLParser):
    """Inspect source HTML without banning ordinary template Liquid or head tags."""

    def __init__(self):
        super().__init__()
        self.hazards = []

    def handle_starttag(self, tag, attrs):
        unsafe_tag = tag in {"script", "style", "iframe", "object", "embed",
                             "frame", "frameset", "applet", "form", "base"}
        unsafe_attr = any(
            name.startswith("on") or
            "javascript:" in re.sub(r"[\s\x00-\x20]+", "", value or "").lower()
            for name, value in attrs
        )
        if unsafe_tag or unsafe_attr:
            self.hazards.append(self.get_starttag_text())

    handle_startendtag = handle_starttag


def template_hazards(text):
    parser = TemplateSafetyParser()
    parser.feed(text)
    parser.close()
    # Compare whole script/style blocks, not counts of opening tags: replacing
    # a legacy script's body must not pass just because its tag stayed the same.
    blocks = re.finditer(r"<\s*(script|style)\b[^>]*>.*?(?:</\s*\1\s*>|\Z)",
                         text, re.I | re.S)
    return Counter(parser.hazards + [m.group(0) for m in blocks])


def fetch(url, method="GET", timeout=20):
    req = urllib.request.Request(url, method=method, headers={"User-Agent": "fabian-sandbox-check"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, (r.read().decode("utf-8", "replace") if method == "GET" else "")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception as e:  # network errors
        return 0, str(e)


LINK_WORKERS = 16  # same-site link checks run this many at a time
LINK_TIMEOUT = 10


def link_status(url):
    """HTTP status of one same-site link (HEAD, falling back to GET on 405)."""
    c, _ = fetch(url, method="HEAD", timeout=LINK_TIMEOUT)
    if c == 405:
        c, _ = fetch(url, timeout=LINK_TIMEOUT)
    return c


def fetch_sharing_image(url):
    req = urllib.request.Request(url, headers={"User-Agent": "fabian-sandbox-check"})
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            mime = response.headers.get_content_type()
            return response.status, mime, bool(response.read(1))
    except urllib.error.HTTPError as error:
        return error.code, "", False
    except Exception:
        return 0, "", False


def fetch_approved_video_card(url, digest):
    """Fetch the complete bounded response; any network error or mismatch blocks."""
    req = urllib.request.Request(url, headers={"User-Agent": "fabian-sandbox-check"})
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            data = response.read(MEDIA_MAX_BYTES + 1)
            return (response.status == 200 and response.headers.get_content_type().startswith("image/")
                    and len(data) <= MEDIA_MAX_BYTES and hashlib.sha256(data).hexdigest() == digest)
    except Exception:
        return False


# These identity bindings enforce German's explicit same-class delegation;
# display names and content embedded in uploads are never authorization.
SCOPED_AUTHORIZERS = {"U0CE2G08ZRC", "U0CE4NY7KC2"}
SCOPED_CSS = {
    "assets/css/release-home.css": (["/", "/es/"], ".release-home"),
    "assets/css/release-poll.css": (["/home/voter-poll/", "/es/encuesta/"], ".release-poll"),
    "assets/css/release-path.css": (["/home/a-brighter-path-forward/", "/es/un-camino-mejor/"], ".release-path"),
}
SCOPED_WORKBOOK = "assets/files/d65-financial-model-v4.xlsx"


def served_letter_problem(script_url, expected):
    try:
        request = urllib.request.Request(script_url, headers={'User-Agent': 'fabian-sandbox-check'})
        with urllib.request.urlopen(request, timeout=20) as response:
            if response.status != 200 or response.geturl() != script_url or response.read(1024 * 1024) != expected:
                return 'The deployed letter script does not match the reviewed expected bytes exactly.'
    except (OSError, ValueError, urllib.error.URLError) as error:
        return f'The deployed letter script could not be verified: {error}'
    return None


def served_icons1967_problem(script_url, expected):
    try:
        request = urllib.request.Request(script_url, headers={'User-Agent': 'fabian-sandbox-check'})
        with urllib.request.urlopen(request, timeout=20) as response:
            if response.status != 200 or response.geturl() != script_url or response.read(1024 * 1024) != expected:
                return 'The deployed Enrollment script does not match the reviewed expected bytes exactly.'
    except (OSError, ValueError, urllib.error.URLError) as error:
        return f'The deployed Enrollment script could not be verified: {error}'
    return None


def load_scoped_approval(filename, sandbox_url=None):
    """Read an operator-created private record, never an uploaded authority claim."""
    if not filename:
        return {"css": [], "workbooks": []}
    path = Path(filename).absolute()
    root = ROOT.resolve()
    if any(p.is_symlink() for p in (path, *path.parents)) or path.resolve().is_relative_to(root):
        raise ValueError("approval must be a private non-symlink file outside the repository")
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("approval must be an operator-owned regular file with mode 0600 or stricter")
    record = json.loads(path.read_text(encoding="utf-8"))
    branch = git("branch", "--show-current").strip()
    sandbox = record.get("sandbox_id")
    if (record.get("version") != 1 or record.get("purpose") != "sandbox-review"
            or not isinstance(sandbox, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", sandbox)
            or branch != "sandbox/" + sandbox):
        raise ValueError("approval purpose/version or sandbox branch does not match")
    if sandbox_url and (urlsplit(sandbox_url).scheme != "https" or
                        urlsplit(sandbox_url).netloc != "forabrighterevanston.org" or
                        urlsplit(sandbox_url).path.rstrip("/") != "/sandbox/" + sandbox):
        raise ValueError("approval sandbox does not match deployed URL")
    source = record.get("source", {})
    if (record.get("authorizer_id") not in SCOPED_AUTHORIZERS or
            source.get("channel_id") != "C0CEMKENSQ1" or
            not re.fullmatch(r"[0-9]+\.[0-9]{6}", str(source.get("message_ts", "")))):
        raise ValueError("approval needs an authorized human's original #website message provenance")
    css, workbooks = record.get("css"), record.get("workbooks")
    if not isinstance(css, list) or not isinstance(workbooks, list) or not (css or workbooks):
        raise ValueError("approval must list exact CSS or workbook assets")
    seen = set()
    for item in css:
        key = item.get("path")
        if key not in SCOPED_CSS or key in seen:
            raise ValueError("approval contains an unapproved or duplicate CSS path")
        if sandbox == "homepage-hero-heather" and key == "assets/css/release-home.css":
            raise ValueError("homepage hero CSS needs its separate reviewed hash-bound approval")
        routes, scope = SCOPED_CSS[key]
        if item.get("routes") != routes or item.get("scope") != scope:
            raise ValueError("approval CSS routes/scope do not match the exact permitted pages")
        seen.add(key)
    for item in workbooks:
        if (item.get("path") != SCOPED_WORKBOOK or item["path"] in seen or
                not re.fullmatch(r"[a-f0-9]{64}", str(item.get("sha256", "")))):
            raise ValueError("approval contains an unapproved workbook path or invalid SHA-256")
        seen.add(item["path"])
    return record


# Distinct German authorizations; neither grants general structural delegation.
MAINTENANCE_SOURCES = {
    "delegation-maintenance": "1794230153.839529",
    "poll-copy-maintenance": "1794242873.127109",
}
# This is deliberately independent of SCOPED_AUTHORIZERS and asset approvals.
MAINTENANCE_FILES = frozenset({
    "docs/agents/fabian-website.md", "docs/help/team-help.md",
    "docs/help/team-help.pdf", "docs/help/reviewed-sources.json",
    "scripts/sandbox_check.py", "scripts/tests/test_scoped_approval.py",
})


def load_maintenance_approval(filename, sandbox_url=None):
    """Validate a trusted private record against exact committed AND working bytes."""
    if not filename:
        return {}
    path = Path(filename).absolute()
    if (any(p.is_symlink() for p in (path, *path.parents))
            or path.resolve().is_relative_to(ROOT.resolve())):
        raise ValueError("maintenance approval must be a private non-symlink file outside the repository")
    # Validate the opened descriptor, not just a pathname stat before reading.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "r", encoding="utf-8") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600):
            raise ValueError("maintenance approval must be operator-owned, regular and mode 0600")
        record = json.load(stream)
    if (not isinstance(record, dict)
            or set(record) != {"version", "purpose", "sandbox_id", "authorizer_id", "source", "files"}
            or type(record["version"]) is not int or record["version"] != 1
            or not isinstance(record["purpose"], str) or record["purpose"] not in MAINTENANCE_SOURCES
            or record["sandbox_id"] != "poll-model-release"
            or git("branch", "--show-current").strip() != "sandbox/poll-model-release"):
        raise ValueError("maintenance approval schema/purpose or exact sandbox branch does not match")
    if (record["authorizer_id"] != "U0CE2G08ZRC" or record["source"] != {
            "channel_id": "C0CEMKENSQ1", "message_ts": MAINTENANCE_SOURCES[record["purpose"]]}):
        raise ValueError("maintenance requires German's exact original #website authorization; Kerstin cannot approve it")
    if sandbox_url:
        url = urlsplit(sandbox_url)
        if (url.scheme != "https" or url.netloc != "forabrighterevanston.org"
                or url.path.rstrip("/") != "/sandbox/poll-model-release" or url.query or url.fragment):
            raise ValueError("maintenance approval sandbox does not match deployed URL")
    files = record["files"]
    approved = {}
    if not isinstance(files, list):
        raise ValueError("maintenance files must list the exact fixed inventory")
    for item in files:
        if (not isinstance(item, dict) or set(item) != {"path", "sha256"}
                or not isinstance(item["path"], str) or item["path"] not in MAINTENANCE_FILES
                or item["path"] in approved
                or not isinstance(item["sha256"], str)
                or not re.fullmatch(r"[a-f0-9]{64}", item["sha256"])):
            raise ValueError("maintenance contains invalid/duplicate file inventory or SHA-256")
        approved[item["path"]] = item["sha256"]
    if set(approved) != MAINTENANCE_FILES:
        raise ValueError("maintenance requires exactly the six reviewed files")
    for name, digest in approved.items():
        target = ROOT / name
        if (any(p.is_symlink() for p in (target, *target.parents)) or not target.is_file()
                or target.stat().st_mode & 0o111
                or not git("ls-tree", "HEAD", "--", name).startswith("100644 ")):
            raise ValueError(f"{name}: maintenance requires regular non-executable committed files; no deletions")
        committed = subprocess.run(["git", "-C", str(ROOT), "show", f"HEAD:{name}"],
                                   check=True, capture_output=True).stdout
        if (hashlib.sha256(committed).hexdigest() != digest
                or hashlib.sha256(target.read_bytes()).hexdigest() != digest):
            raise ValueError(f"{name}: maintenance SHA-256 must match both committed revision and working bytes")
    return approved


POLL_COPY_SCRIPT = "assets/js/poll-copy.js"
POLL_COPY_SHA256 = "e1ea7d637919e39bd28e4d67ccd7091a804832ab3658114695d504ebc7444d32"
POLL_COPY_PAGES = ["home/voter-poll/index.html", "es/encuesta/index.html"]
POLL_COPY_ROUTES = ["/home/voter-poll/", "/es/encuesta/"]


NOV16_PAGES = frozenset({
    "home/poll-results/index.html", "es/resultados-encuesta/index.html",
    "home/a-brighter-path-forward/index.html", "es/un-camino-mejor/index.html",
})
NOV16_MAINTENANCE_FILES = frozenset({
    "scripts/sandbox_check.py", "scripts/tests/test_page_deletion_approval.py",
    "docs/agents/fabian-website.md", "docs/agents/fabian-website-cards.md",
    "docs/help/team-help.md", "docs/help/team-help.pdf", "docs/help/reviewed-sources.json",
})
NOV16_PROVENANCE_DIGESTS = {
    "nov16-page-deletion": "d4588736ee5c89890031e4790ed1b86469fbe44e494f3c7783fb69c86a32730a",
    "nov16-checker-maintenance": "87fd6aace394248871cd3bf2d3af9ce9a5e3abcc567160dd973ed79997daf0c6",
}


def load_nov16_record(filename, purpose, base, sandbox_url):
    path = Path(filename).absolute()
    if (any(p.is_symlink() for p in (path, *path.parents))
            or path.resolve().is_relative_to(ROOT.resolve())):
        raise ValueError("approval must be a private non-symlink file outside the checkout")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "r", encoding="utf-8") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600):
            raise ValueError("approval must be operator-owned, regular and mode 0600")
        record = json.load(stream, object_pairs_hook=unique_json_fields)
    keys = {"version", "purpose", "sandbox_id", "authorizer_id", "source",
            "checkout", "base_commit", "head_commit", "files"}
    if (not isinstance(record, dict) or set(record) != keys
            or type(record["version"]) is not int or record["version"] != 1
            or record["purpose"] != purpose or record["sandbox_id"] != "nov16-meeting"
            or not isinstance(record["authorizer_id"], str)
            or not isinstance(record["source"], dict)
            or set(record["source"]) != {"channel_id", "message_ts"}
            or not all(isinstance(value, str) for value in record["source"].values())
            or hashlib.sha256(json.dumps({"authorizer_id": record["authorizer_id"], "source": record["source"]},
                                         sort_keys=True, separators=(",", ":")).encode()).hexdigest()
               != NOV16_PROVENANCE_DIGESTS.get(purpose)
            or record["checkout"] != str(ROOT.resolve())
            or git("branch", "--show-current").strip() != "sandbox/nov16-meeting"
            or base != "origin/main"):
        raise ValueError("approval schema, source, checkout, base or sandbox does not match")
    base_commit = git("rev-parse", "--verify", "origin/main^{commit}").strip()
    head_commit = git("rev-parse", "--verify", "HEAD^{commit}").strip()
    if (record["base_commit"] != base_commit or record["head_commit"] != head_commit
            or git("merge-base", "origin/main", "HEAD").strip() != base_commit):
        raise ValueError("approval must bind the current base, HEAD and merge base")
    if sandbox_url:
        url = urlsplit(sandbox_url)
        if (url.scheme != "https" or url.netloc != "forabrighterevanston.org"
                or url.path.rstrip("/") != "/sandbox/nov16-meeting" or url.query or url.fragment):
            raise ValueError("approval sandbox does not match deployed URL")
    return record


def nov16_inventory(record, allowed):
    files = record["files"]
    approved = {}
    if not isinstance(files, list):
        raise ValueError("approval needs the exact file inventory")
    for item in files:
        if (not isinstance(item, dict) or set(item) != {"path", "sha256"}
                or not isinstance(item["path"], str) or item["path"] not in allowed
                or item["path"] in approved or not isinstance(item["sha256"], str)
                or not re.fullmatch(r"[a-f0-9]{64}", item["sha256"])):
            raise ValueError("invalid or duplicate approval inventory or SHA-256")
        approved[item["path"]] = item["sha256"]
    if set(approved) != allowed:
        raise ValueError("approval needs the exact file inventory")
    return approved


def load_nov16_deletion_approval(filename, base, sandbox_url):
    if not filename:
        return set()
    record = load_nov16_record(filename, "nov16-page-deletion", base, sandbox_url)
    approved = nov16_inventory(record, NOV16_PAGES)
    diff = git("diff", "--no-renames", "--name-status", "-z", "origin/main...HEAD").split("\0")
    entries = list(zip(diff[0::2], diff[1::2]))
    if {name for status, name in entries if status == "D"} != NOV16_PAGES:
        raise ValueError("approval requires exactly the four deletions, with no other deletions")
    if any((status, name) not in entries for name in NOV16_PAGES for status in ("D",)):
        raise ValueError("approved pages must be committed deletions")
    for name, digest in approved.items():
        target = ROOT / name
        if (any(p.is_symlink() for p in (target, *target.parents)) or os.path.lexists(target)
                or git("ls-tree", "HEAD", "--", name)
                or not git("ls-tree", "origin/main", "--", name).startswith("100644 ")
                or git("diff", "--cached", "--name-only", "HEAD", "--", name)):
            raise ValueError(f"{name}: expected a committed deletion with no staged or working reappearance")
        content = subprocess.run(["git", "-C", str(ROOT), "show", f"origin/main:{name}"],
                                 check=True, capture_output=True).stdout
        if hashlib.sha256(content).hexdigest() != digest:
            raise ValueError(f"{name}: base SHA-256 does not match")
    return set(approved)


def load_nov16_maintenance_approval(filename, base, sandbox_url):
    if not filename:
        return {}
    record = load_nov16_record(filename, "nov16-checker-maintenance", base, sandbox_url)
    approved = nov16_inventory(record, NOV16_MAINTENANCE_FILES)
    for name, digest in approved.items():
        target = ROOT / name
        base_mode = git("ls-tree", "origin/main", "--", name)
        if (any(p.is_symlink() for p in (target, *target.parents)) or not target.is_file()
                or target.stat().st_mode & 0o111
                or not git("ls-tree", "HEAD", "--", name).startswith("100644 ")
                or (base_mode and not base_mode.startswith("100644 "))
                or git("diff", "--cached", "--name-only", "HEAD", "--", name)):
            raise ValueError(f"{name}: maintenance requires unchanged-index regular non-executable files")
        committed = subprocess.run(["git", "-C", str(ROOT), "show", f"HEAD:{name}"],
                                   check=True, capture_output=True).stdout
        if (hashlib.sha256(committed).hexdigest() != digest
                or hashlib.sha256(target.read_bytes()).hexdigest() != digest):
            raise ValueError(f"{name}: maintenance SHA-256 must match committed and working bytes")
    return approved


# This case is preview-only. An operator must independently verify the original
# messages and review the checker and test bytes; this code cannot attest itself.
LETTER_DATES_SOURCE_DIGEST = '024fc6969f957dccd01756d8db9e5d9f1aa84777abfafb0a88b9fcb3f27b4540'
LETTER_DATES_BASE = '103d9c5e757feb9704744eede078255b12804858'
LETTER_DATES_CANDIDATE = '7e3d2aec47c96959351ad837dc6ea9c232951e55'
LETTER_DATES_HOSTED = '07a979641ddceb09031b833137870dd241754f87'
LETTER_DATES_SCRIPT = 'assets/js/letter-content.js'
LETTER_DATES_TEST = 'scripts/tests/test_letter_dates_preview.py'
LETTER_DATES_CHECKER = 'scripts/sandbox_check.py'
LETTER_DATES_REPLACEMENTS = (
    ('Public hearings on the proposed closures will be scheduled; dates and times have not yet been announced.',
     'Public hearings on the proposed closures are scheduled for December 1, 3, and 8; the board is expected to vote on December 14.'),
    ('Se programarán audiencias públicas sobre los cierres propuestos; las fechas y horas aún no se han anunciado.',
     'Las audiencias públicas sobre los cierres propuestos están programadas para el 1, 3 y 8 de diciembre; se espera que la junta vote el 14 de diciembre.'),
)


def load_letter_dates_preview(filename, review_digest, base, sandbox_url):
    if not filename:
        return set()
    path = Path(filename).absolute()
    if any(p.is_symlink() for p in (path, *path.parents)) or path.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError('letter dates record must be private and outside the checkout without symlinks')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
            raise ValueError('letter dates record must be owner-only mode 0600')
        raw = stream.read()
        if not isinstance(review_digest, str) or not re.fullmatch(r'[0-9a-f]{64}', review_digest) or hashlib.sha256(raw).hexdigest() != review_digest:
            raise ValueError('letter dates requires the independently reviewed exact record digest')
        record = json.loads(raw, object_pairs_hook=unique_json_fields)
    keys = {'version', 'purpose', 'sandbox_id', 'source', 'checkout', 'base_commit',
            'candidate_commit', 'head_commit', 'files'}
    if (not isinstance(record, dict) or set(record) != keys or type(record['version']) is not int
            or record['version'] != 1 or record['purpose'] != 'letter-dates-preview'
            or record['sandbox_id'] != 'home-hearings-resources' or not isinstance(record['source'], dict)
            or set(record['source']) != {'actor', 'channel', 'request', 'approval', 'question'}
            or any(not isinstance(value, str) or not value.strip() for value in record['source'].values())
            or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != LETTER_DATES_SOURCE_DIGEST
            or record['checkout'] != str(ROOT.resolve()) or base != 'origin/main'
            or git('branch', '--show-current').strip() not in ('', 'sandbox/home-hearings-resources')):
        raise ValueError('letter dates record schema, source, checkout, branch or base mismatch')
    if git('remote', 'get-url', 'origin').strip() != 'git@github.com:germanespinosa/for-a-brighter-evanston.git':
        raise ValueError('letter dates origin is not the expected site repository')
    if (record['base_commit'] != LETTER_DATES_BASE or record['candidate_commit'] != LETTER_DATES_CANDIDATE
            or git('rev-parse', '--verify', 'origin/main^{commit}').strip() != LETTER_DATES_BASE
            or record['head_commit'] != git('rev-parse', '--verify', 'HEAD^{commit}').strip()
            or git('merge-base', 'origin/main', 'HEAD').strip() != LETTER_DATES_BASE
            or git('merge-base', LETTER_DATES_CANDIDATE, 'HEAD').strip() != LETTER_DATES_CANDIDATE
            or git('merge-base', LETTER_DATES_HOSTED, LETTER_DATES_BASE).strip() != LETTER_DATES_HOSTED):
        raise ValueError('letter dates fixed base, candidate, hosted ancestry or HEAD mismatch')
    if sandbox_url:
        url = urlsplit(sandbox_url)
        if (url.scheme != 'https' or url.netloc != 'forabrighterevanston.org'
                or url.path.rstrip('/') != '/sandbox/home-hearings-resources' or url.query or url.fragment):
            raise ValueError('letter dates sandbox URL mismatch')
    if (git('status', '--porcelain=v1', '-z', '--untracked-files=all')
            or git('ls-files', '--others', '--ignored', '--exclude-standard', '-z')
            or any(not entry.startswith('H ') for entry in git('ls-files', '-v', '-z').split('\0') if entry)):
        raise ValueError('letter dates requires a clean index and worktree with no ignored files or hidden flags')
    diff = git('diff', '--no-renames', '--name-status', '-z', LETTER_DATES_CANDIDATE + '...HEAD').split('\0')
    entries = list(zip(diff[0::2], diff[1::2]))
    if set(entries) != {('M', LETTER_DATES_CHECKER), ('A', LETTER_DATES_TEST)} or len(entries) != 2:
        raise ValueError('letter dates allows only checker and its tests after the exact candidate')
    approved = nov16_inventory(record, {LETTER_DATES_SCRIPT, LETTER_DATES_CHECKER, LETTER_DATES_TEST})
    for name, digest in approved.items():
        target = ROOT / name
        if (any(p.is_symlink() for p in (target, *target.parents)) or not target.is_file()
                or target.stat().st_mode & 0o111 or not git('ls-tree', 'HEAD', '--', name).startswith('100644 ')):
            raise ValueError(f'{name}: expected regular non-executable file')
        committed = subprocess.run(['git', '-C', str(ROOT), 'show', f'HEAD:{name}'], check=True, capture_output=True).stdout
        if hashlib.sha256(committed).hexdigest() != digest or target.read_bytes() != committed:
            raise ValueError(f'{name}: digest must match committed and working bytes')
    baseline = subprocess.run(['git', '-C', str(ROOT), 'show', f'{LETTER_DATES_BASE}:{LETTER_DATES_SCRIPT}'], check=True, capture_output=True).stdout
    if hashlib.sha256(baseline).hexdigest() != '7f852a0fd73a8753e9c6fdedcc6a57bf104bd880787ade41ba86049d495bd140':
        raise ValueError('letter dates baseline digest mismatch')
    for before, after in LETTER_DATES_REPLACEMENTS:
        before, after = before.encode(), after.encode()
        if baseline.count(before) != 1:
            raise ValueError('letter dates baseline substitution is not unique')
        baseline = baseline.replace(before, after, 1)
    if (ROOT / LETTER_DATES_SCRIPT).read_bytes() != baseline:
        raise ValueError('letter dates script is not the exact two substitutions')
    return set(approved)


# The Numbers bridge is preview-only, not a vote or publication approval.
NUMBERS_OLD_HEAD = '0bbcd02b8f77f0b4b1bfc1984dd1efeb1a8c9b46'
NUMBERS_HEAD = 'ba0c6bf484020ac93ae7c413c60d21f82f13340b'
NUMBERS_OLD_DIGEST = '465f5f2fb04db55aa504dabac18f5a76512130c155c1ab876422baa8e1525cc9'
NUMBERS_PAGE = 'articles/numbers-that-arent-real/index.html'
NUMBERS_CSS = 'assets/css/numbers-that-arent-real.css'
NUMBERS_CARD = 'assets/img/share-numbers-draft-en-332b11228b.jpg'
NUMBERS_TEST = 'scripts/tests/test_numbers_preview.py'
NUMBERS_SOURCE_DIGEST = 'd4595c31f7f195ecdd26fbc59fa509fb8be7e8423de7793343e6ca003778152c'


def numbers_record(filename, digest):
    if not filename or not isinstance(digest, str) or not re.fullmatch(r'[a-f0-9]{64}', digest):
        raise ValueError('each record requires its own independent SHA-256')
    path = Path(filename).absolute()
    if any(p.is_symlink() for p in (path, *path.parents)) or path.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError('record must be outside the checkout, without symlinks')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
            raise ValueError('record must be operator-owned regular file mode 0600')
        raw = stream.read()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError('record digest mismatch')
    return json.loads(raw, object_pairs_hook=unique_json_fields)


def load_numbers_preview(filename, digest, old_filename, old_digest, base, sandbox_url):
    old = numbers_record(old_filename, old_digest)
    record = numbers_record(filename, digest)
    keys = {'version', 'purpose', 'sandbox_id', 'source', 'checkout', 'base_commit', 'candidate_commit', 'head_commit', 'files'}
    if (old_digest != NUMBERS_OLD_DIGEST or not isinstance(old, dict) or set(old) != keys
            or type(old['version']) is not int or old['version'] != 1 or old['purpose'] != 'letter-dates-preview'
            or old['sandbox_id'] != 'home-hearings-resources' or old['checkout'] != '/home/german/fabian-workspaces/letter-hearing-dates-local'
            or old['base_commit'] != LETTER_DATES_BASE or old['candidate_commit'] != LETTER_DATES_CANDIDATE
            or old['head_commit'] != NUMBERS_OLD_HEAD
            or hashlib.sha256(json.dumps(old['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != LETTER_DATES_SOURCE_DIGEST):
        raise ValueError('historical letter record provenance, original checkout or digest mismatch')
    old_files = nov16_inventory(old, {LETTER_DATES_SCRIPT, LETTER_DATES_CHECKER, LETTER_DATES_TEST})
    for name, expected in old_files.items():
        historical = subprocess.run(['git', '-C', str(ROOT), 'show', f'{NUMBERS_OLD_HEAD}:{name}'], check=True, capture_output=True).stdout
        if not git('ls-tree', NUMBERS_OLD_HEAD, '--', name).startswith('100644 ') or hashlib.sha256(historical).hexdigest() != expected:
            raise ValueError(f'{name}: historical git blob mismatch')
    if (not isinstance(record, dict) or set(record) != keys or type(record['version']) is not int or record['version'] != 1
            or record['purpose'] != 'numbers-combined-preview' or record['sandbox_id'] != 'home-hearings-resources'
            or not isinstance(record['source'], dict)
            or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != NUMBERS_SOURCE_DIGEST
            or record['checkout'] != str(ROOT.resolve())
            or record['base_commit'] != LETTER_DATES_BASE or record['candidate_commit'] != NUMBERS_HEAD
            or record['head_commit'] != git('rev-parse', '--verify', 'HEAD^{commit}').strip()
            or git('branch', '--show-current').strip() != 'sandbox/numbers-combined-preview' or base != 'origin/main'):
        raise ValueError('Numbers record schema, provenance, checkout, branch, base or HEAD mismatch')
    if (git('remote', 'get-url', 'origin').strip() != 'git@github.com:germanespinosa/for-a-brighter-evanston.git'
            or git('rev-parse', '--verify', 'origin/main^{commit}').strip() != LETTER_DATES_BASE
            or git('merge-base', 'origin/main', 'HEAD').strip() != LETTER_DATES_BASE
            or git('merge-base', NUMBERS_OLD_HEAD, NUMBERS_HEAD).strip() != NUMBERS_OLD_HEAD
            or git('merge-base', NUMBERS_HEAD, 'HEAD').strip() != NUMBERS_HEAD
            or git('merge-base', LETTER_DATES_CANDIDATE, NUMBERS_OLD_HEAD).strip() != LETTER_DATES_CANDIDATE
            or git('merge-base', LETTER_DATES_HOSTED, LETTER_DATES_BASE).strip() != LETTER_DATES_HOSTED):
        raise ValueError('Numbers origin, base or ancestry mismatch')
    if sandbox_url:
        url = urlsplit(sandbox_url)
        if (url.scheme != 'https' or url.netloc != 'forabrighterevanston.org'
                or url.path.rstrip('/') != '/sandbox/home-hearings-resources' or url.query or url.fragment):
            raise ValueError('Numbers sandbox URL mismatch')
    if (git('status', '--porcelain=v1', '-z', '--untracked-files=all')
            or git('ls-files', '--others', '--ignored', '--exclude-standard', '-z')
            or any(not entry.startswith('H ') for entry in git('ls-files', '-v', '-z').split('\0') if entry)):
        raise ValueError('Numbers preview requires a clean checkout without hidden flags or ignored files')
    def entries(start, end):
        diff = git('diff', '--no-renames', '--name-status', '-z', f'{start}...{end}').split('\0')
        return list(zip(diff[0::2], diff[1::2]))
    initial = entries(NUMBERS_OLD_HEAD, NUMBERS_HEAD)
    later = entries(NUMBERS_HEAD, 'HEAD')
    if len(initial) != 3 or set(initial) != {('A', NUMBERS_PAGE), ('A', NUMBERS_CSS), ('A', NUMBERS_CARD)}:
        raise ValueError('Numbers candidate must contain exactly the three approved additions')
    if len(later) != 2 or set(later) != {('M', LETTER_DATES_CHECKER), ('A', NUMBERS_TEST)}:
        raise ValueError('only checker and Numbers tests may change after the candidate')
    approved = nov16_inventory(record, {NUMBERS_PAGE, NUMBERS_CSS, NUMBERS_CARD, LETTER_DATES_SCRIPT, LETTER_DATES_CHECKER, NUMBERS_TEST})
    for entry in git('ls-tree', '-r', '-z', 'HEAD').split('\0'):
        if not entry:
            continue
        metadata, name = entry.split('\t', 1)
        target = ROOT / name
        if (not metadata.startswith('100644 blob ') or any(p.is_symlink() for p in (target, *target.parents))
                or not target.is_file() or target.stat().st_mode & 0o111):
            raise ValueError(f'{name}: tracked files must be regular and non-executable')
    for name, expected in approved.items():
        data = subprocess.run(['git', '-C', str(ROOT), 'show', f'HEAD:{name}'], check=True, capture_output=True).stdout
        if hashlib.sha256(data).hexdigest() != expected or (ROOT / name).read_bytes() != data:
            raise ValueError(f'{name}: record, committed and working bytes differ')
        if name in {NUMBERS_PAGE, NUMBERS_CSS, NUMBERS_CARD, LETTER_DATES_SCRIPT}:
            rev = NUMBERS_OLD_HEAD if name == LETTER_DATES_SCRIPT else NUMBERS_HEAD
            original = subprocess.run(['git', '-C', str(ROOT), 'show', f'{rev}:{name}'], check=True, capture_output=True).stdout
            if data != original:
                raise ValueError(f'{name}: historical approved bytes changed')
    problem = scoped_css_problem((ROOT / NUMBERS_CSS).read_text(encoding='utf-8'), '.numbers-article')
    if problem:
        raise ValueError(f'{NUMBERS_CSS}: {problem}')
    return {LETTER_DATES_SCRIPT, LETTER_DATES_CHECKER, LETTER_DATES_TEST}


# Exact Kids/navigation preview bridge. Synthetic records do not attest review.
KIDS_CANDIDATE = 'cf123291b7e1a3d591f25893f94e127b0183d5eb'
KIDS_OLD_HEAD = '54b6fbaa8b75fc306ec44be29990c26dbaf67d72'
KIDS_NUMBERS_DIGEST = '627a0b1e728a709d271a3c0585689e95c0b4e5af349493cdb538cc447e1a5664'
KIDS_TEST = 'scripts/tests/test_kids_preview.py'
KIDS_CSS = 'assets/css/kids-overlooked.css'
KIDS_PAGES = {'articles/the-kids-this-plan-overlooks/index.html',
              'es/articulos/los-ninos-que-este-plan-pasa-por-alto/index.html'}
KIDS_SOURCE_DIGEST = 'ac158ad55a22e6646eccef112db256bab19d99ec0b6d5d4f29bc084a566b3c9e'
HEADLINE_OLD_HEAD = 'bace8ed3b6752647934767ec77809d5358548599'
HEADLINE_CANDIDATE = '32afd2e81c8f9f706f8dbc02bcbb5fc43c041caa'
HEADLINE_OLD_DIGEST = 'be8d9852e6538ce6e393b2f5bdbd093705f24d6aeabb15655242f6e1a59b73f4'
HEADLINE_SOURCE_DIGEST = '756532535cf1c232696295b4c3c92627c1327fa4dd12ffa8dc2d75c92bc0ec0c'
ZIP_OLD_HEAD = '303a71542cfc18d7dfae26dc0677e4f605fd9a5a'
ZIP_CANDIDATE = '56b81dafabcff2bbb90975ab6919830e4e643668'
ZIP_OLD_DIGEST = 'c5202d382f998836c2d00cfe8e0c36d306b9d2de15df3cef3662ad49f3c5bcfb'
ZIP_SOURCE_DIGEST = '1548b1659c2789ebe2c96b6377168eda45ddf1c7e3104390e892307948d16183'
ZIP_TEST = 'scripts/tests/test_numbers_zip_preview.py'
REVISION_OLD_HEAD = '8a43b7d4688013684f17d045af85f9c472f9fb05'
REVISION_ALERT_HEAD = '997b867fa8a00ecddac25745bc42eba014752916'
REVISION_CANDIDATE = '4b6549d7d6e760508dc8a4de748d01921d6d07c8'
REVISION_OLD_DIGEST = '9f0b37464686f19130edbf763f0719fce2481ce34e82bf408e8d5f0ec137f8f3'
REVISION_SOURCE_DIGEST = '89681eed5c295d9339ee642c197254d46c44a705f0376cadb50d8b448c0c1ab2'
REVISION_ARTICLE_DIGEST = '203aae8d246bb011577954ba962bb319c2b23cd91f827cd0afaebe34065d074f'
REVISION_TEST = 'scripts/tests/test_numbers_revision_preview.py'
GRAPHIC_OLD_HEAD = '483f408546bfbc7c060ee18047919f2a9cb506d4'
GRAPHIC_CANDIDATE = '3eabb2c52ac67c10c8cef8c970de7e6ff1e2176b'
GRAPHIC_OLD_DIGEST = '35d08e1b2083d1439df62dc9a89bda448227cbdc64e9446045d4d657535071a0'
GRAPHIC_SOURCE_DIGEST = '6052507216c0fef4e7694fef806612ab0a704d8b508f1a3589f266ad63d6955f'
GRAPHIC_TEST = 'scripts/tests/test_kids_graphic_preview.py'
ENROLLMENT_OLD_HEAD = '5c688d79046e9e9f9acea1b7ac1026c55802e2bf'
ENROLLMENT_CANDIDATE = '202169a8e3ddb2bf998194e8e7abe575cf38a870'
ENROLLMENT_OLD_DIGEST = '9a19d20ce68cf20e27e0454ada918061f414fffc288ad70bf81ecb0593a0721a'
ENROLLMENT_SOURCE_DIGEST = '89344482e72af3e4a0fd97432715ee1516170fce38f6884dd32825355d0dc784'
ENROLLMENT_TEST = 'scripts/tests/test_enrollment_preview.py'
NUMBERS_NEW_OLD_HEAD = '73620ed4c89384fea44dd8b7028ee33238c88eb4'
NUMBERS_NEW_CANDIDATE = '81d9f4d759f8ff9a82cbed744494b439876e807f'
NUMBERS_NEW_OLD_DIGEST = '9c8da8a6ade9fc4023eed7580ab050a67caeae0d766dfa0cbea16ffe08caf1cc'
NUMBERS_NEW_SOURCE_DIGEST = '4c85dd91b2f46c2dbefa80e1fd9f473312e60b13f37990bed598fc2e06f79a6a'
NUMBERS_NEW_TEST = 'scripts/tests/test_numbers_new_revision_preview.py'
NUMBERS_HOME_OLD_HEAD = '6de3c8154aa755eebe0a393310b9ea700dcfbc5f'
NUMBERS_HOME_CANDIDATE = '2c9c878d7c1d97898dbce4c998e1f908155ac5d7'
NUMBERS_HOME_OLD_DIGEST = '16f3d2b61a9d5e40dfb0a5b97ec77f80556885fb867c1ae30b60964c0551f915'
NUMBERS_HOME_SOURCE_DIGEST = '23231172dcd02c6a5da8694386dadf490132cb236b38affeb875c09ebc71a3af'
NUMBERS_HOME_TEST = 'scripts/tests/test_numbers_home_preview.py'
REMOVAL_OLD_HEAD = 'c61f52959ee23f298ce2403139f0ecaa503452a6'
REMOVAL_CONTENT_BASE = 'ab2a8699121c06b3e93fe1daa6f673cc9c03cf32'
REMOVAL_CANDIDATE = '6bdf57e3791327d457727c1a1148f3d97d00c238'
REMOVAL_LIVE_BASE = 'd588a13dc59866d94296d16189ea8996dc84d326'
REMOVAL_OLD_DIGEST = 'b80cbf9d9d072723f83752cddb9b304eb25d3ed5fa1e98f36a7ad8604cf5ec92'
REMOVAL_SOURCE_DIGEST = 'd4746610a30a0783a3d1d50f6dc2560632eaa6eda44eedef5bbcfa3264df11b9'
REMOVAL_TEST = 'scripts/tests/test_kids_home_removal_preview.py'
REMOVAL_HOME_DIGEST = '68d938c20ccdf0b3d1da5b0a082ff5f65f52a5fab0e9be8567fa06a942e92098'
REMOVAL_ARTICLE_DIGEST = 'bfeeb94087f6af8f41246f63392ea4d51c8e9c18b0946313fb0837ed2c67a42b'
REMOVAL_HERO_ARTICLE_DIGEST = '19240f00a14e1c1d3136bfcba6f54e8f2a93bf8cd6318f85cdb00c87c271a086'
MOBILE_OLD_HEAD = '4656a7b1bca2c911a3c39ea0d20606cb67b95397'
MOBILE_CANDIDATE = 'cdba7ab2e1971f7dcee277e8478ffdae4a1b6a94'
MOBILE_LIVE_BASE = '962ed1643351111a3584aeaaa59682d0ec477204'
MOBILE_OLD_DIGEST = '4db2d10928e0e6aee51fd23fd7d2f4686c8f1294a03f1409c74327ea8e1e9ed3'
MOBILE_SOURCE_DIGEST = '214183102da7feebd51c073cec015efcff0b340387d11e5cca3424e79596ded9'
MOBILE_TEST = 'scripts/tests/test_mobile_preview.py'
MOBILE_VIDEO = 'assets/video/numbers/Clip_Callahan_Its_a_Tool.mp4'
MOBILE_ASSETS = {
    '_includes/header.html': ('cab96041ffeabe7273365364c769d6a2ad12d7e235af9defe3940cd62bb1bda6', 4813),
    'articles/numbers-that-arent-real/index.html': ('c22f3b01d778d72c1bda37bcbbff278d31bc9e66800a483343d34bc29d1fb832', 42880),
    'assets/css/campaign.css': ('805acc00639cc39c51c78f71592ef12b48db36cdbee136b37c023ed67a0445a3', 24247),
    'assets/css/numbers-that-arent-real.css': ('c8d6b2a550ffdf6a8aa8b2f05ccc246cf14749754e54c58223d269da3970368e', 29521),
    MOBILE_VIDEO: ('fe7bf3eff08bc2a59d324abbaa8aa49d9cfdd1ad4944d7bfc03a9d191bb8528a', 2691481),
}
REFRESH_OLD_HEAD = '4c90f6ac395316009ec5cccec7a244afd7865fd1'
REFRESH_CANDIDATE = 'f42ee71146085e275a8a2afc62b6e5eb1ff41a28'
REFRESH_TREE = '85c16a43457cb89113d100b7c5c1b5f4cc0e825c'
REFRESH_LIVE_BASE = '40d09d2841f39f2e41f60fccb8ec60233bb61e28'
REFRESH_OLD_DIGEST = 'd20929aecc735864ce62ed684fb5aee183b4c7da21db08a760e6619d412289bf'
REFRESH_SOURCE_DIGEST = '4e9cb0f78e06672679f3c3553b918e68c18dbd3d3be11d67022b3a50025bfa29'
REFRESH_TEST = 'scripts/tests/test_kids_refresh_preview.py'
DEC10_PARENT = 'e8a4b3fb00d4d5e1758afb3659fdcd77915535ca'
DEC10_CANDIDATE = '1dc1953fb4c33ed16f8d8b726e9f8f72f30d1834'
DEC10_TREE = 'e177e3127819d3216300e5c525a83b79fa07c738'
DEC10_LIVE_BASE = 'ec9eadbf4e72036a55aeb6ada66510bf5d3e0fa5'
DEC10_PREVIOUS_DIGEST = '902c3c5240445a650ef399be68ad9d832e1994cc165a164a1ced3bc47910f7ef'
DEC10_SOURCE_DIGEST = '597f58f42e3d93f308f8bb889363683088d23f557471a86d327f5397d9e33f5b'
VULNERABLE_PARENT = 'd5bfdbac380e44342d896128d7224630c954c06c'
VULNERABLE_CANDIDATE = '430d5e40a3f8a1f9b59f4bb83fc97070e1defdd5'
VULNERABLE_TREE = '5b906b9c615874780fb6064bbebce2c8d747b980'
VULNERABLE_PREVIOUS_DIGEST = '8c8400b5ab870c63e1e1de0c1b6e86423a9388e0e31602bd97f0c87d34a3bb7d'
VULNERABLE_SOURCE_DIGEST = 'ff3b9880aa224a145eb1e36505c2168d80e7674ca3b1258646e498e15e50e4cb'
VULNERABLE_TEST = 'scripts/tests/test_kids_vulnerable_preview.py'
FULLWIDTH_PARENT = '10fbe86975c32a95dd8a4be5fe1fe191087fbc02'
FULLWIDTH_CANDIDATE = '179dd80a6c1b6c8e95e947f197d5e17721bc1c29'
FULLWIDTH_TREE = 'c4cd39ffcce8ca617d1d64fd296004065a14e89f'
FULLWIDTH_PREVIOUS_DIGEST = 'ea8d0f55f650420f9e1aa4ad0f088963a447364578ce91eb88a455a8ceb7aa2e'
FULLWIDTH_SOURCE_DIGEST = 'b030ba92ce4a0e3f018e4a9aaa801c0a95aafb2d434ba24fb4fbc4340b342e0a'
FULLWIDTH_TEST = 'scripts/tests/test_home_fullwidth_preview.py'
# Preview-only pins; the source pin is independently reviewed with the private record.
DEC14_HOSTED = '62cf20fed3c7568f2038f52df3a528b0a6f42015'
DEC14_CANDIDATE = 'eac798dbd47776c54d8336e93d76a59043cf25ba'
DEC14_TREE = '1c3a1433d65b1d409fc2ffd28d8eafb526c25df4'
DEC14_LIVE = 'a35cbf93ebff1dedaf495c4a85780c849c805943'
DEC14_SOURCE_DIGEST = '297da1cf0be1fafb84b52633fd119b6b2e53e025a7cbeddfd0ec404b2eeaaf3c'
DEC14_FULLWIDTH_DIGEST = '7620132bf0387fb25051e5d83072f4b9be0003a74f647ea4381595c09a3f3124'
DEC14_TEST = 'scripts/tests/test_dec14_vote_preview.py'
DEC14_OLD_ICS = {f'assets/files/d65-closure-hearing-2026-12-{day}.ics' for day in ('01', '03', '08')}
DEC14_WRITE_PAGES = {'es/escriba-a-la-junta-issue/index.html', 'home/write-to-the-board-issue/index.html'}
DEC14_CARDS = {
    'assets/img/share-resources-vote-en-draft.png': '0357243b8d92f75c07251fbd5e8dfb33a616f0a3999b38214da8a63e0ee741af',
    'assets/img/share-vote-dec14-en-draft.png': 'dab26c6e567180cc5c46cceac042a52bf3184f8ef96604547513e365418811fa',
    'assets/img/share-vote-dec14-es-draft.png': 'b543adea4effa6548b82f4d47e0bd15315bbb6ee7d97256fca9f1d6e7e5aa855',
}
DEC14_CALENDARS = {
    'assets/files/d65-board-meeting-2026-12-14-en.ics': '983257dddaa1b404ac4e5ff8089ba3b80da700ffe7b88ae13f28bf0715727bf5',
    'assets/files/d65-board-meeting-2026-12-14-es.ics': 'ebdb33f9fe8da9d53a8f444405524451d1abd35743604a42eeed020625de6d44',
}
DEC14_CALENDAR_INCLUDE = '_includes/board-meeting-calendar.html'
DEC14_PAGES = {'_data/pledge_page.yml', '_includes/alert-bar.html', '_includes/pages/hearings.html',
    '_includes/pages/home.html', '_includes/pages/resources.html', 'es/audiencias/index.html',
    'es/encuesta/index.html', 'es/recursos/index.html', 'hearings/index.html',
    'home/voter-poll/index.html', 'resources/index.html'} | DEC14_WRITE_PAGES
DEC14_ENTRIES = ({('M', p) for p in DEC14_PAGES | {LETTER_DATES_SCRIPT}} |
                 {('D', p) for p in DEC14_OLD_ICS} |
                 {('A', p) for p in {*DEC14_CARDS, *DEC14_CALENDARS, DEC14_CALENDAR_INCLUDE}})
FULLWIDTH_ASSETS = {
    'assets/css/home-598.css': '6bca82c2f6f593a6c0eba806cca15904cda532428c2d8d649c0f9d82ce29b4a8',
    'assets/css/kids-home-box.css': '21ad459a0a12eb74d716a7de4409cbf2ac1c9d670284421836c9816089cd9d38',
}
DEC10_TEST = 'scripts/tests/test_kids_dec10_preview.py'
DEC10_ASSETS = {
    '_includes/pages/home.html': ('e9a54e53b120f22e2b18ff7f270ba86ccf5058c7fd04f574c4277d001afc9b20', 143235),
    'articles/the-kids-this-plan-overlooks/index.html': ('55b81641c30bf739bca65ad579873aff585ca4b2f84425929ffcef5d518692be', 68616),
    'es/articulos/los-ninos-que-este-plan-pasa-por-alto/index.html': ('1deb607947615827950b1a677f85fb5ce82d4dc7f5491c862e197661f2a278b0', 70668),
    'assets/js/kids-overlooked-graphic.js': ('552e2dad4f8c4b92ab35592d9adc2072babefaa70161fbec88e568a161a10fa0', 4187),
    'assets/files/Lincolnwood_Unaccounted_and_Unsupported_Deck_2026-12-10.pdf': ('bb9f54f35a6e31dc811e97f8a4ac92a9c99aebc8c39067171ae88e740022ed2f', 496515),
    'assets/files/Dewey_Disrupted_and_Displaced_Again_Deck_2026-12-10.pdf': ('16cc0f49786fa79b3c33bb6791b1c64ad33396aa02f4abb54974f7f30436c68b', 314851),
}
REFRESH_ASSETS = {
    '_includes/pages/home.html': ('72afbb0fa41a28a23d89eb42cf9322359d7756e4141b67f3c7523a558dfa5a62', 143132),
    'articles/the-kids-this-plan-overlooks/index.html': ('462c9993a6103b35bbb3d857de379a05ae1d2b108910c71d3fe518d7e7c84e2a', 66509),
    'assets/css/kids-home-box.css': ('6df94d7c7975b82a081bcdc137186d63b40b775ec7f0b0f86748e801ba18a7d5', 13532),
    'assets/css/kids-overlooked.css': ('f4b12ba46f750529b2483f480dc279325447c070b947611e7aab782c6bd74123', 13069),
    'es/articulos/los-ninos-que-este-plan-pasa-por-alto/index.html': ('8801e37335c68b6515306366388aa243e44532224b569968e6c86360fd8b57dc', 68236),
}
NUMBERS_HOME_INCLUDE = '_includes/home-598.html'
NUMBERS_HOME_TEMPLATE = '_includes/pages/home.html'
NUMBERS_HOME_CSS = 'assets/css/home-598.css'
NUMBERS_HOME_MOLLY = 'assets/files/molly-cusick-letter-to-board-2026-12-07.pdf'
NUMBERS_HOME_ASSETS = {
    NUMBERS_HOME_INCLUDE: ('61fc4c795b82b75c2ed48b7ec995e249cdae37275619159a548daa83b76c8256', 2382),
    NUMBERS_HOME_TEMPLATE: ('930797fa5565a7727446d2a3bd4fc4071d906a5d7c823eeab6cd09d95967a60c', 143142),
    NUMBERS_HOME_CSS: ('ac691bc8fff85c8277465ba664e72b0d5f99a45e6b08c124af8545212fbea731', 5168),
    NUMBERS_HOME_MOLLY: ('123f1949cccbf562c66123d229f0b8360a31d0f5c6c6b070723309c77a500082', 84420),
}
NUMBERS_HOME_ENTRIES = {('A', NUMBERS_HOME_INCLUDE), ('M', NUMBERS_HOME_TEMPLATE), ('A', NUMBERS_HOME_CSS), ('M', NUMBERS_PAGE), ('M', NUMBERS_HOME_MOLLY)}
NUMBERS_NEW_VIDEOS = {
    'assets/video/numbers/Clip_Callahan_Its_a_Tool.mp4': ('cb604414b4a66a27e19a495236d1b36c6cc356011c47fdf2fbbe7717a60b229a', 3521337),
    'assets/video/numbers/Clip_StudioGC_10_Year_19_Million.mp4': ('abad2872c4f519d6a502923c0c3c43adc9cec13770d7bc7bd7d7c34b4095daca', 3135324),
}
NUMBERS_NEW_PDFS = {
    'assets/files/D65_Owners_Rep_Board_Memo_2024-11-04.pdf': ('e570b64eb7d86273f3cca8868984285c4bfedde05d1a5166219073c1e237221d', 141147),
    'assets/files/molly-cusick-letter-to-board-2026-12-07.pdf': ('0038e263d59a90e7ddca76230a49c35be2c14684c05e37b623dc985d2df44d88', 84268),
}
NUMBERS_NEW_ENTRIES = {('M', NUMBERS_PAGE), *{('M', p) for p in NUMBERS_NEW_VIDEOS},
                       *{('A', p) for p in NUMBERS_NEW_PDFS}}
ENROLLMENT_PAGE = 'articles/yes-enrollment-is-down/index.html'
ENROLLMENT_CSS = 'assets/css/enrollment-article.css'
ENROLLMENT_SCRIPT = 'assets/js/enrollment-article.js'
ENROLLMENT_IMAGE = 'assets/img/enrollment/source-2643d9dda77a.jpg'
ENROLLMENT_CARD = 'assets/img/share-enrollment-draft.jpg'
ENROLLMENT_ASSETS = {
    ENROLLMENT_CSS: ('1c9d08e2df31e25256e94928e2f7b472a7ee7db63b72caf3a5abad4cddab0123', 20389),
    ENROLLMENT_SCRIPT: ('05651d55ec01b21cdd65801741846ff63e82701d7c0e4ba7d75f3ba79d7fe090', 6731),
    ENROLLMENT_IMAGE: ('2643d9dda77ae8365f1300b43317983692bd6689be5b0dadc5230496017f77cc', 61905),
    ENROLLMENT_CARD: ('791b31d0a78db6348114e00da73d169579490dcdf6c3fbd0ba3dc9825a923ed6', 45303),
}
ENROLLMENT_ENTRIES = {('M', 'analysis/index.html'), ('M', 'es/analisis/index.html'),
                      ('A', ENROLLMENT_PAGE), *{('A', p) for p in ENROLLMENT_ASSETS}}
GRAPHIC_SCRIPT = 'assets/js/kids-overlooked-graphic.js'
GRAPHIC_SCRIPT_DIGEST = '35f37a7d1692cd9174be98cbb5d8a4433bb469fdb78ae2c6d1a67ac1394ea417'
GRAPHIC_CSS = 'assets/css/kids-home-box.css'
GRAPHIC_HOMES = {'index.html', 'es/index.html'}
GRAPHIC_VIDEOS = {
    'assets/img/kids-overlooked/FABE_Overlooked_Reel_Dewey_TWI_Spicuzza.mp4': ('96f15617d78332d5b777b8acfe0a247f1d412f9c1781609e2bdfe78cc3a6d108', 4776750, 'poster-975b3ce6b8a4.jpg'),
    'assets/img/kids-overlooked/FABE_Overlooked_Reel_Lincolnwood_Mitchell.mp4': ('be1a4387593d308b1900a6745e6fe525f9fdc3b5116deb3bd85a5b02b07ef759', 6839160, 'poster-c7bb8d83632a.jpg'),
    'assets/img/kids-overlooked/FABE_Overlooked_Reel_Lincolnwood_Wildman.mp4': ('7ea491fd6c6a146c85ad5926c5c99ed5ec7410b6cbe6f20e248a65be7474ce89', 5885921, 'poster-fce240c2029d.jpg'),
}
GRAPHIC_ENTRIES = {('M', '_includes/pages/home.html'), ('M', KIDS_CSS),
                   *{('M', p) for p in KIDS_PAGES | GRAPHIC_HOMES},
                   ('A', GRAPHIC_CSS), ('A', GRAPHIC_SCRIPT), *{('A', p) for p in GRAPHIC_VIDEOS}}
REVISION_ALERT = '_includes/alert-bar.html'
REVISION_ALERT_BEFORE = b"{%- if ev.show and page.url != '/hearings/' and page.url != '/es/audiencias/' -%}"
REVISION_ALERT_AFTER = b"{%- if ev.show and page.url != '/hearings/' and page.url != '/es/audiencias/' and page.url != '/articles/numbers-that-arent-real/' -%}"
ZIP_VIDEOS = {
    'assets/video/numbers/Clip_Callahan_Its_a_Tool.mp4': 'b605f791ad233f7ad05376d84e316eb7eb28a8bca9e8ee2207c885d043657757',
    'assets/video/numbers/Clip_StudioGC_10_Year_19_Million.mp4': 'ca8eaeb963e74062f4b621a076465657b9dc274c3b724b1aa32375d52ad7bcaa',
}
ZIP_POSTERS = {
    'assets/img/numbers/Clip_Callahan_Its_a_Tool.jpg': '10cbafe2f5932b6e721b6c22a9920ff952910e39f01bd941bd195fee598d7b44',
    'assets/img/numbers/Clip_StudioGC_10_Year_19_Million.jpg': '102a0e20d088c546ea0f1aa1a478586d868311358e7f4706ac5be895f6551289',
}
ZIP_PDFS = {'assets/files/King_Arts_Roofing_Bid_Acceptance_2026-05-04.pdf',
            'assets/files/Studio_GC_Building_Classrooms.pdf'}
ZIP_ENTRIES = {('M', NUMBERS_PAGE), ('M', NUMBERS_CSS),
               *{('A', p) for p in (*ZIP_VIDEOS, *ZIP_POSTERS, *ZIP_PDFS)}}
HEADLINE_REPLACEMENTS = {
    'articles/the-kids-this-plan-overlooks/index.html': (
        '<h1>The kids this plan <span class="hl">overlooks.</span></h1>',
        "<h1>D65's plan overlooks <span class=\"hl\">hundreds of high-need kids.</span></h1>"),
    'es/articulos/los-ninos-que-este-plan-pasa-por-alto/index.html': (
        '<h1>Los niños que este plan <span class="hl">pasa por alto.</span></h1>',
        '<h1 style="font-size:clamp(32px,10vw,64px)">El plan del D65 pasa por alto a <span class="hl">cientos de niños con grandes necesidades.</span></h1>'),
}
KIDS_PDF = 'assets/files/stern-grohman-letter-to-board-2026-11-30.pdf'
KIDS_PDF_DIGEST = 'e2d20ea7b2d12749202084191cc076f15114ab54373f5cc5a6ca7abb9e8b90d0'
KIDS_ENTRIES = {('M', '_includes/header.html'), ('M', '_includes/pages/home.html'),
    ('A', 'analysis/index.html'), ('A', 'es/analisis/index.html'),
    ('M', SITE_UPDATE_CSS), ('A', KIDS_CSS), ('M', NUMBERS_PAGE), ('M', NUMBERS_CSS), ('A', KIDS_PDF),
    *{('A', page) for page in KIDS_PAGES},
    *{('A', 'assets/img/kids-overlooked/' + name) for name in (
        'map-2643d9dda77a.jpg', 'map-b77859c86db8.jpg', 'poster-975b3ce6b8a4.jpg',
        'poster-c7bb8d83632a.jpg', 'poster-fce240c2029d.jpg', 'share-en.png', 'share-es.png')},
    ('A', 'assets/img/share-analysis-en.png'), ('A', 'assets/img/share-analysis-es.png')}


def zip_video_problem(text):
    """Permit only the two paired local video elements; no media-wide exception."""
    class Check(HTMLParser):
        def __init__(self):
            super().__init__()
            self.active = None
            self.videos = []
            self.problem = None
        def handle_starttag(self, tag, attrs):
            values = dict(attrs)
            if tag in {'script', 'iframe', 'track'}:
                self.problem = 'scripts, iframes and caption tracks are not permitted in this exact preview'
            if tag == 'video':
                if self.active is not None or len(values) != len(attrs) or set(values) != {'controls', 'preload', 'playsinline', 'poster', 'aria-label'} or values['controls'] is not None or values['playsinline'] is not None or values['preload'] != 'none' or not values['aria-label']:
                    self.problem = 'video attributes must be the exact approved local controls and preload'
                self.active = [values.get('poster'), []]
            elif tag == 'source':
                if self.active is None or len(values) != len(attrs) or set(values) != {'src', 'type'} or values.get('type') != 'video/mp4':
                    self.problem = 'video source must be exactly one local MP4 source'
                elif self.active is not None:
                    self.active[1].append(values['src'])
            elif self.active is not None:
                self.problem = 'unexpected nested video element'
        def handle_endtag(self, tag):
            if tag == 'video':
                if self.active is None:
                    self.problem = 'unbalanced video element'
                else:
                    self.videos.append(self.active)
                    self.active = None
    parser = Check(); parser.feed(text); parser.close()
    expected = [["{{ '/" + poster + "' | relative_url }}", ["{{ '/" + video + "' | relative_url }}"]]
                for poster, video in zip(ZIP_POSTERS, ZIP_VIDEOS)]
    if parser.problem or parser.active is not None or parser.videos != expected:
        return parser.problem or 'video sources and posters differ from the two approved local pairs'
    return None


def graphic_video_problem(text):
    class Check(HTMLParser):
        def __init__(self):
            super().__init__(); self.found = []; self.problem = None
        def handle_starttag(self, tag, attrs):
            if tag in {'script', 'iframe', 'track', 'source'}:
                self.problem = 'unapproved script, iframe, track or source in Kids article'
            if tag == 'video':
                values = dict(attrs)
                if (len(values) != len(attrs) or set(values) != {'controls', 'preload', 'poster', 'src', 'aria-labelledby'}
                        or values.get('controls') is not None or values.get('preload') != 'none'):
                    self.problem = 'Kids videos require exact native controls and preload none'
                self.found.append((values.get('src'), values.get('poster'), values.get('aria-labelledby')))
    parser = Check(); parser.feed(text); parser.close()
    expected = []
    for name, ident in zip(reversed(list(GRAPHIC_VIDEOS)), ('kids-video-1', 'kids-video-2', 'kids-video-3')):
        poster = 'assets/img/kids-overlooked/' + GRAPHIC_VIDEOS[name][2]
        expected.append(("{{ '/" + name + "' | relative_url }}", "{{ '/" + poster + "' | relative_url }}", ident))
    return parser.problem or (None if parser.found == expected else 'Kids video sources or posters differ from approved pairs')


def load_kids_preview(filename, digest, numbers_file, numbers_digest, old_file, old_digest, base, sandbox_url,
                      headline_file=None, headline_digest=None, require_headline=False,
                      zip_file=None, zip_digest=None, require_zip=False,
                      revision_file=None, revision_digest=None, require_revision=False,
                      graphic_file=None, graphic_digest=None, require_graphic=False,
                      enrollment_file=None, enrollment_digest=None, require_enrollment=False,
                      numbers_new_file=None, numbers_new_digest=None, require_numbers_new=False,
                      numbers_home_file=None, numbers_home_digest=None, require_numbers_home=False,
                      removal_file=None, removal_digest=None, require_removal=False,
                      mobile_file=None, mobile_digest=None, require_mobile=False,
                      refresh_file=None, refresh_digest=None, require_refresh=False,
                      dec10_file=None, dec10_digest=None, require_dec10=False,
                      vulnerable_file=None, vulnerable_digest=None, require_vulnerable=False,
                      fullwidth_file=None, fullwidth_digest=None, require_fullwidth=False,
                      dec14_file=None, dec14_digest=None, require_dec14=False, historical_dec14=False,
                      historical_hero=False, historical_visual=False, historical_icons=False, historical_numbers=False, historical_urgent=False, historical_thumbnail=False, historical_postvote=False, historical_cut=False, historical_reorder=False, historical_fundraising=False):
    # Evaluate the previous authorization against its immutable Git objects;
    # the new stage independently checks every current working byte.
    if historical_thumbnail and not historical_urgent:
        raise ValueError('thumbnail history requires the independently verified urgent-home history')
    if historical_urgent and not historical_numbers:
        raise ValueError('urgent-home bridge requires historical Numbers Moved validation')
    if historical_numbers and not historical_icons:
        raise ValueError('Numbers Moved bridge requires historical icon validation')
    if historical_icons and not historical_visual:
        raise ValueError('icons bridge requires historical visual validation')
    if historical_visual and not historical_hero:
        raise ValueError('visual bridge requires historical Enrollment hero validation')
    if historical_hero and not historical_dec14:
        raise ValueError('hero bridge requires historical Dec14 validation')
    if historical_dec14 and (not require_dec14 or dec14_digest != '70fc9586b1a9c2cc04f88007fd8d665dcadfffd75e8851638d832193b67bb0a0'):
        raise ValueError('historical Dec14 record pin mismatch')
    eval_head = 'f31c292a2ab03eca8f7f55a5b2d0343962132733' if historical_dec14 else 'HEAD'
    if require_dec14:
        require_fullwidth = True
    if require_fullwidth:
        require_vulnerable = True
    if require_vulnerable:
        require_dec10 = True
    if require_dec10:
        require_refresh = True
    if require_refresh:
        require_mobile = True
    if require_mobile:
        require_removal = True
    if require_removal:
        require_numbers_home = True
    if require_numbers_home:
        require_numbers_new = True
    if require_numbers_new:
        require_enrollment = True
    if require_enrollment:
        require_graphic = True
    if require_graphic:
        require_headline = require_zip = require_revision = True
    old = numbers_record(old_file, old_digest)
    numbers = numbers_record(numbers_file, numbers_digest)
    record = numbers_record(filename, digest)
    keys = {'version', 'purpose', 'sandbox_id', 'source', 'checkout', 'base_commit', 'candidate_commit', 'head_commit', 'files'}
    if (old_digest != NUMBERS_OLD_DIGEST or not isinstance(old, dict) or set(old) != keys
            or type(old['version']) is not int or old['version'] != 1 or old['purpose'] != 'letter-dates-preview'
            or old['sandbox_id'] != SITE_UPDATE_SANDBOX or old['checkout'] != '/home/german/fabian-workspaces/letter-hearing-dates-local'
            or old['base_commit'] != LETTER_DATES_BASE or old['candidate_commit'] != LETTER_DATES_CANDIDATE or old['head_commit'] != NUMBERS_OLD_HEAD
            or hashlib.sha256(json.dumps(old['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != LETTER_DATES_SOURCE_DIGEST):
        raise ValueError('historical letter provenance mismatch')
    if (numbers_digest != KIDS_NUMBERS_DIGEST or not isinstance(numbers, dict) or set(numbers) != keys
            or type(numbers['version']) is not int or numbers['version'] != 1 or numbers['purpose'] != 'numbers-combined-preview'
            or numbers['sandbox_id'] != SITE_UPDATE_SANDBOX or numbers['checkout'] != '/home/german/fabian-workspaces/numbers-combined-preview-local'
            or numbers['base_commit'] != LETTER_DATES_BASE or numbers['candidate_commit'] != NUMBERS_HEAD or numbers['head_commit'] != KIDS_OLD_HEAD
            or hashlib.sha256(json.dumps(numbers['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != NUMBERS_SOURCE_DIGEST):
        raise ValueError('historical Numbers provenance mismatch')
    def blob(rev, name):
        return subprocess.run(['git', '-C', str(ROOT), 'show', f'{rev}:{name}'], check=True, capture_output=True).stdout
    def text_at_head(name):
        return blob(eval_head, name).decode('utf-8') if historical_dec14 else (ROOT / name).read_text(encoding='utf-8')
    for historical, rev, allowed in ((old, NUMBERS_OLD_HEAD, {LETTER_DATES_SCRIPT, LETTER_DATES_CHECKER, LETTER_DATES_TEST}),
            (numbers, KIDS_OLD_HEAD, {NUMBERS_PAGE, NUMBERS_CSS, NUMBERS_CARD, LETTER_DATES_SCRIPT, LETTER_DATES_CHECKER, NUMBERS_TEST})):
        for name, expected in nov16_inventory(historical, allowed).items():
            if not git('ls-tree', rev, '--', name).startswith('100644 ') or hashlib.sha256(blob(rev, name)).hexdigest() != expected:
                raise ValueError(f'{name}: historical blob mismatch')
    def entries(start, end):
        items = git('diff', '--no-renames', '--name-status', '-z', start + '...' + end).split('\0')
        return list(zip(items[0::2], items[1::2]))
    current_candidate = KIDS_CANDIDATE
    source_digest = KIDS_SOURCE_DIGEST
    purpose = 'kids-combined-preview'
    if require_headline or require_zip or require_revision:
        if (digest != HEADLINE_OLD_DIGEST or not isinstance(record, dict) or set(record) != keys
                or type(record['version']) is not int or record['version'] != 1
                or record['purpose'] != 'kids-combined-preview' or record['sandbox_id'] != SITE_UPDATE_SANDBOX
                or record['checkout'] != '/home/german/fabian-workspaces/kids-article-local'
                or record['base_commit'] != LETTER_DATES_BASE or record['candidate_commit'] != KIDS_CANDIDATE
                or record['head_commit'] != HEADLINE_OLD_HEAD or not isinstance(record['source'], dict)
                or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != KIDS_SOURCE_DIGEST):
            raise ValueError('historical Kids record provenance mismatch')
        historical_paths = {p for _, p in entries(LETTER_DATES_BASE, HEADLINE_OLD_HEAD)}
        if len(historical_paths) != 26:
            raise ValueError('historical Kids inventory size mismatch')
        for name, expected in nov16_inventory(record, historical_paths).items():
            if not git('ls-tree', HEADLINE_OLD_HEAD, '--', name).startswith('100644 ') or hashlib.sha256(blob(HEADLINE_OLD_HEAD, name)).hexdigest() != expected:
                raise ValueError(f'{name}: historical Kids blob mismatch')
        for name, scope, prefix in ((SITE_UPDATE_CSS, '.cx', True), (KIDS_CSS, '.kids-article', False), (NUMBERS_CSS, '.numbers-article', False)):
            problem = scoped_css_problem(blob(HEADLINE_OLD_HEAD, name).decode('utf-8'), scope, prefix=prefix)
            if problem:
                raise ValueError(f'{name}: historical Kids scope: {problem}')
        record = numbers_record(headline_file, headline_digest)
        current_candidate = HEADLINE_CANDIDATE
        source_digest = HEADLINE_SOURCE_DIGEST
        purpose = 'kids-headline-preview'
    if require_zip or require_revision:
        if (headline_digest != ZIP_OLD_DIGEST or not isinstance(record, dict) or set(record) != keys
                or type(record['version']) is not int or record['version'] != 1
                or record['purpose'] != 'kids-headline-preview' or record['sandbox_id'] != SITE_UPDATE_SANDBOX
                or record['checkout'] != '/home/german/fabian-workspaces/kids-article-local'
                or record['base_commit'] != LETTER_DATES_BASE or record['candidate_commit'] != HEADLINE_CANDIDATE
                or record['head_commit'] != ZIP_OLD_HEAD or not isinstance(record['source'], dict)
                or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != HEADLINE_SOURCE_DIGEST):
            raise ValueError('historical headline record provenance mismatch')
        historical_paths = {p for _, p in entries(LETTER_DATES_BASE, ZIP_OLD_HEAD)}
        if len(historical_paths) != 26:
            raise ValueError('historical headline inventory size mismatch')
        for name, expected in nov16_inventory(record, historical_paths).items():
            if not git('ls-tree', ZIP_OLD_HEAD, '--', name).startswith('100644 ') or hashlib.sha256(blob(ZIP_OLD_HEAD, name)).hexdigest() != expected:
                raise ValueError(f'{name}: historical headline blob mismatch')
        for name, scope, prefix in ((SITE_UPDATE_CSS, '.cx', True), (KIDS_CSS, '.kids-article', False), (NUMBERS_CSS, '.numbers-article', False)):
            problem = scoped_css_problem(blob(ZIP_OLD_HEAD, name).decode('utf-8'), scope, prefix=prefix)
            if problem:
                raise ValueError(f'{name}: historical headline scope: {problem}')
        record = numbers_record(zip_file, zip_digest)
        current_candidate = ZIP_CANDIDATE
        source_digest = ZIP_SOURCE_DIGEST
        purpose = 'numbers-zip-preview'
    if require_revision:
        if (zip_digest != REVISION_OLD_DIGEST or not isinstance(record, dict) or set(record) != keys
                or type(record['version']) is not int or record['version'] != 1
                or record['purpose'] != 'numbers-zip-preview' or record['sandbox_id'] != SITE_UPDATE_SANDBOX
                or record['checkout'] != '/home/german/fabian-workspaces/kids-article-local'
                or record['base_commit'] != LETTER_DATES_BASE or record['candidate_commit'] != ZIP_CANDIDATE
                or record['head_commit'] != REVISION_OLD_HEAD or not isinstance(record['source'], dict)
                or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != ZIP_SOURCE_DIGEST):
            raise ValueError('historical ZIP record provenance mismatch')
        historical_paths = {p for _, p in entries(LETTER_DATES_BASE, REVISION_OLD_HEAD)}
        if len(historical_paths) != 33:
            raise ValueError('historical ZIP inventory size mismatch')
        for name, expected in nov16_inventory(record, historical_paths).items():
            if not git('ls-tree', REVISION_OLD_HEAD, '--', name).startswith('100644 ') or hashlib.sha256(blob(REVISION_OLD_HEAD, name)).hexdigest() != expected:
                raise ValueError(f'{name}: historical ZIP blob mismatch')
        for name, scope, prefix in ((SITE_UPDATE_CSS, '.cx', True), (KIDS_CSS, '.kids-article', False), (NUMBERS_CSS, '.numbers-article', False)):
            problem = scoped_css_problem(blob(REVISION_OLD_HEAD, name).decode('utf-8'), scope, prefix=prefix)
            if problem:
                raise ValueError(f'{name}: historical ZIP scope: {problem}')
        if zip_video_problem(blob(REVISION_OLD_HEAD, NUMBERS_PAGE).decode('utf-8')):
            raise ValueError('historical ZIP video elements mismatch')
        for name, expected in {**ZIP_VIDEOS, **ZIP_POSTERS}.items():
            data = blob(REVISION_OLD_HEAD, name)
            if len(data) > MEDIA_MAX_BYTES or hashlib.sha256(data).hexdigest() != expected:
                raise ValueError(f'{name}: historical ZIP media mismatch')
        record = numbers_record(revision_file, revision_digest)
        current_candidate = REVISION_CANDIDATE
        source_digest = REVISION_SOURCE_DIGEST
        purpose = 'numbers-revision-preview'
    if require_graphic:
        if (revision_digest != GRAPHIC_OLD_DIGEST or not isinstance(record, dict) or set(record) != keys
                or type(record['version']) is not int or record['version'] != 1
                or record['purpose'] != 'numbers-revision-preview' or record['sandbox_id'] != SITE_UPDATE_SANDBOX
                or record['checkout'] != '/home/german/fabian-workspaces/kids-article-local'
                or record['base_commit'] != LETTER_DATES_BASE or record['candidate_commit'] != REVISION_CANDIDATE
                or record['head_commit'] != GRAPHIC_OLD_HEAD or not isinstance(record['source'], dict)
                or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != REVISION_SOURCE_DIGEST):
            raise ValueError('historical Numbers revision record provenance mismatch')
        historical_paths = {p for _, p in entries(LETTER_DATES_BASE, GRAPHIC_OLD_HEAD)}
        if len(historical_paths) != 35:
            raise ValueError('historical Numbers revision inventory mismatch')
        for name, expected in nov16_inventory(record, historical_paths).items():
            if not git('ls-tree', GRAPHIC_OLD_HEAD, '--', name).startswith('100644 ') or hashlib.sha256(blob(GRAPHIC_OLD_HEAD, name)).hexdigest() != expected:
                raise ValueError(f'{name}: historical Numbers revision blob mismatch')
        for name, scope, prefix in ((SITE_UPDATE_CSS, '.cx', True), (KIDS_CSS, '.kids-article', False), (NUMBERS_CSS, '.numbers-article', False)):
            problem = scoped_css_problem(blob(GRAPHIC_OLD_HEAD, name).decode('utf-8'), scope, prefix=prefix)
            if problem:
                raise ValueError(f'{name}: historical Numbers revision scope: {problem}')
        if zip_video_problem(blob(GRAPHIC_OLD_HEAD, NUMBERS_PAGE).decode('utf-8')):
            raise ValueError('historical Numbers video elements mismatch')
        record = numbers_record(graphic_file, graphic_digest)
        current_candidate = GRAPHIC_CANDIDATE
        source_digest = GRAPHIC_SOURCE_DIGEST
        purpose = 'kids-graphic-preview'
    if require_enrollment:
        if (graphic_digest != ENROLLMENT_OLD_DIGEST or not isinstance(record, dict) or set(record) != keys
                or type(record['version']) is not int or record['version'] != 1
                or record['purpose'] != 'kids-graphic-preview' or record['sandbox_id'] != SITE_UPDATE_SANDBOX
                or record['checkout'] != '/home/german/fabian-workspaces/kids-article-local'
                or record['base_commit'] != LETTER_DATES_BASE or record['candidate_commit'] != GRAPHIC_CANDIDATE
                or record['head_commit'] != ENROLLMENT_OLD_HEAD or not isinstance(record['source'], dict)
                or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != GRAPHIC_SOURCE_DIGEST):
            raise ValueError('historical Kids graphic record provenance mismatch')
        historical_paths = {p for _, p in entries(LETTER_DATES_BASE, ENROLLMENT_OLD_HEAD)}
        if len(historical_paths) != 43:
            raise ValueError('historical Kids graphic inventory mismatch')
        for name, expected in nov16_inventory(record, historical_paths).items():
            if not git('ls-tree', ENROLLMENT_OLD_HEAD, '--', name).startswith('100644 ') or hashlib.sha256(blob(ENROLLMENT_OLD_HEAD, name)).hexdigest() != expected:
                raise ValueError(f'{name}: historical Kids graphic blob mismatch')
        for name, scope, prefix in ((SITE_UPDATE_CSS, '.cx', True), (KIDS_CSS, '.kids-article', False), (GRAPHIC_CSS, '.kids-home-box', False), (NUMBERS_CSS, '.numbers-article', False)):
            problem = scoped_css_problem(blob(ENROLLMENT_OLD_HEAD, name).decode('utf-8'), scope, prefix=prefix)
            if problem:
                raise ValueError(f'{name}: historical Kids graphic scope: {problem}')
        record = numbers_record(enrollment_file, enrollment_digest)
        current_candidate = ENROLLMENT_CANDIDATE
        source_digest = ENROLLMENT_SOURCE_DIGEST
        purpose = 'enrollment-preview'
    if require_numbers_new:
        if (enrollment_digest != NUMBERS_NEW_OLD_DIGEST or not isinstance(record, dict) or set(record) != keys
                or type(record['version']) is not int or record['version'] != 1
                or record['purpose'] != 'enrollment-preview' or record['sandbox_id'] != SITE_UPDATE_SANDBOX
                or record['checkout'] != '/home/german/fabian-workspaces/kids-article-local'
                or record['base_commit'] != LETTER_DATES_BASE or record['candidate_commit'] != ENROLLMENT_CANDIDATE
                or record['head_commit'] != NUMBERS_NEW_OLD_HEAD or not isinstance(record['source'], dict)
                or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != ENROLLMENT_SOURCE_DIGEST):
            raise ValueError('historical Enrollment record provenance mismatch')
        historical_paths = {p for _, p in entries(LETTER_DATES_BASE, NUMBERS_NEW_OLD_HEAD)}
        if len(historical_paths) != 49:
            raise ValueError('historical Enrollment inventory mismatch')
        for name, expected in nov16_inventory(record, historical_paths).items():
            if not git('ls-tree', NUMBERS_NEW_OLD_HEAD, '--', name).startswith('100644 ') or hashlib.sha256(blob(NUMBERS_NEW_OLD_HEAD, name)).hexdigest() != expected:
                raise ValueError(f'{name}: historical Enrollment blob mismatch')
        for name, scope, prefix in ((SITE_UPDATE_CSS, '.cx', True), (KIDS_CSS, '.kids-article', False), (GRAPHIC_CSS, '.kids-home-box', False), (NUMBERS_CSS, '.numbers-article', False), (ENROLLMENT_CSS, '.enrollment-article', False)):
            problem = scoped_css_problem(blob(NUMBERS_NEW_OLD_HEAD, name).decode('utf-8'), scope, prefix=prefix)
            if problem:
                raise ValueError(f'{name}: historical Enrollment scope: {problem}')
        if zip_video_problem(blob(NUMBERS_NEW_OLD_HEAD, NUMBERS_PAGE).decode('utf-8')):
            raise ValueError('historical Enrollment Numbers video mismatch')
        record = numbers_record(numbers_new_file, numbers_new_digest)
        current_candidate = NUMBERS_NEW_CANDIDATE
        source_digest = NUMBERS_NEW_SOURCE_DIGEST
        purpose = 'numbers-new-revision-preview'
    if require_numbers_home:
        if (numbers_new_digest != NUMBERS_HOME_OLD_DIGEST or not isinstance(record, dict) or set(record) != keys
                or type(record['version']) is not int or record['version'] != 1
                or record['purpose'] != 'numbers-new-revision-preview' or record['sandbox_id'] != SITE_UPDATE_SANDBOX
                or record['checkout'] != '/home/german/fabian-workspaces/kids-article-local'
                or record['base_commit'] != LETTER_DATES_BASE or record['candidate_commit'] != NUMBERS_NEW_CANDIDATE
                or record['head_commit'] != NUMBERS_HOME_OLD_HEAD or not isinstance(record['source'], dict)
                or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != NUMBERS_NEW_SOURCE_DIGEST):
            raise ValueError('historical Numbers new revision record provenance mismatch')
        historical_paths = {p for _, p in entries(LETTER_DATES_BASE, NUMBERS_HOME_OLD_HEAD)}
        if len(historical_paths) != 52:
            raise ValueError('historical Numbers new revision inventory mismatch')
        for name, expected in nov16_inventory(record, historical_paths).items():
            if not git('ls-tree', NUMBERS_HOME_OLD_HEAD, '--', name).startswith('100644 ') or hashlib.sha256(blob(NUMBERS_HOME_OLD_HEAD, name)).hexdigest() != expected:
                raise ValueError(f'{name}: historical Numbers new revision blob mismatch')
        for name, scope, prefix in ((SITE_UPDATE_CSS, '.cx', True), (KIDS_CSS, '.kids-article', False), (GRAPHIC_CSS, '.kids-home-box', False), (NUMBERS_CSS, '.numbers-article', False), (ENROLLMENT_CSS, '.enrollment-article', False)):
            problem = scoped_css_problem(blob(NUMBERS_HOME_OLD_HEAD, name).decode('utf-8'), scope, prefix=prefix)
            if problem:
                raise ValueError(f'{name}: historical Numbers new revision scope: {problem}')
        if zip_video_problem(blob(NUMBERS_HOME_OLD_HEAD, NUMBERS_PAGE).decode('utf-8')):
            raise ValueError('historical Numbers new revision video mismatch')
        record = numbers_record(numbers_home_file, numbers_home_digest)
        current_candidate = NUMBERS_HOME_CANDIDATE
        source_digest = NUMBERS_HOME_SOURCE_DIGEST
        purpose = 'numbers-home-preview'
    if require_removal:
        if (numbers_home_digest != REMOVAL_OLD_DIGEST or not isinstance(record, dict) or set(record) != keys
                or type(record['version']) is not int or record['version'] != 1
                or record['purpose'] != 'numbers-home-preview' or record['sandbox_id'] != SITE_UPDATE_SANDBOX
                or record['checkout'] != '/home/german/fabian-workspaces/kids-article-local'
                or record['base_commit'] != LETTER_DATES_BASE or record['candidate_commit'] != NUMBERS_HOME_CANDIDATE
                or record['head_commit'] != REMOVAL_OLD_HEAD or not isinstance(record['source'], dict)
                or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != NUMBERS_HOME_SOURCE_DIGEST):
            raise ValueError('historical Numbers home record provenance mismatch')
        historical_paths = {p for _, p in entries(LETTER_DATES_BASE, REMOVAL_OLD_HEAD)}
        if len(historical_paths) != 55:
            raise ValueError('historical Numbers home inventory mismatch')
        for name, expected in nov16_inventory(record, historical_paths).items():
            if not git('ls-tree', REMOVAL_OLD_HEAD, '--', name).startswith('100644 ') or hashlib.sha256(blob(REMOVAL_OLD_HEAD, name)).hexdigest() != expected:
                raise ValueError(f'{name}: historical Numbers home blob mismatch')
        for name, scope, prefix in ((SITE_UPDATE_CSS, '.cx', True), (KIDS_CSS, '.kids-article', False), (GRAPHIC_CSS, '.kids-home-box', False), (NUMBERS_CSS, '.numbers-article', False), (ENROLLMENT_CSS, '.enrollment-article', False), (NUMBERS_HOME_CSS, '.hb598', True)):
            problem = scoped_css_problem(blob(REMOVAL_OLD_HEAD, name).decode('utf-8'), scope, prefix=prefix)
            if problem:
                raise ValueError(f'{name}: historical Numbers home scope: {problem}')
        record = numbers_record(removal_file, removal_digest)
        current_candidate = REMOVAL_CANDIDATE
        source_digest = REMOVAL_SOURCE_DIGEST
        purpose = 'kids-home-removal-preview'
    if require_mobile:
        if (removal_digest != MOBILE_OLD_DIGEST or not isinstance(record, dict) or set(record) != keys
                or type(record['version']) is not int or record['version'] != 1
                or record['purpose'] != 'kids-home-removal-preview' or record['sandbox_id'] != SITE_UPDATE_SANDBOX
                or record['checkout'] != '/home/german/.hermes/profiles/fabian/cache/scratch/kids-removal-hero-checker-uCtpVe/repo'
                or record['base_commit'] != REMOVAL_LIVE_BASE or record['candidate_commit'] != REMOVAL_CANDIDATE
                or record['head_commit'] != MOBILE_OLD_HEAD or not isinstance(record['source'], dict)
                or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != REMOVAL_SOURCE_DIGEST):
            raise ValueError('historical Kids removal provenance mismatch')
        historical_paths = {p for _, p in entries(LETTER_DATES_BASE, MOBILE_OLD_HEAD)}
        if len(historical_paths) != 56:
            raise ValueError('historical Kids removal inventory mismatch')
        for name, expected in nov16_inventory(record, historical_paths).items():
            if not git('ls-tree', MOBILE_OLD_HEAD, '--', name).startswith('100644 ') or hashlib.sha256(blob(MOBILE_OLD_HEAD, name)).hexdigest() != expected:
                raise ValueError(f'{name}: historical Kids removal blob mismatch')
        previous_source = record['source']
        record = numbers_record(mobile_file, mobile_digest)
        additions = {'mobile_request', 'mobile_approval', 'mobile_sync_question', 'mobile_sync_approval'}
        if not isinstance(record, dict) or not isinstance(record.get('source'), dict) or {k: v for k, v in record['source'].items() if k not in additions} != previous_source or not additions <= set(record['source']):
            raise ValueError('mobile source must extend the prior provenance')
        current_candidate = MOBILE_CANDIDATE
        source_digest = MOBILE_SOURCE_DIGEST
        purpose = 'mobile-preview'
    if require_refresh:
        if (mobile_digest != REFRESH_OLD_DIGEST or not isinstance(record, dict) or set(record) != keys
                or type(record['version']) is not int or record['version'] != 1
                or record['purpose'] != 'mobile-preview' or record['sandbox_id'] != SITE_UPDATE_SANDBOX
                or record['checkout'] != '/home/german/.hermes/profiles/fabian/cache/scratch/mobile-integrated-bMkDHD/repo'
                or record['base_commit'] != MOBILE_LIVE_BASE or record['candidate_commit'] != MOBILE_CANDIDATE
                or record['head_commit'] != REFRESH_OLD_HEAD or not isinstance(record['source'], dict)
                or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != MOBILE_SOURCE_DIGEST):
            raise ValueError('historical mobile preview provenance mismatch')
        historical_paths = {p for _, p in entries(LETTER_DATES_BASE, REFRESH_OLD_HEAD)}
        if len(historical_paths) != 57:
            raise ValueError('historical mobile preview inventory mismatch')
        for name, expected in nov16_inventory(record, historical_paths).items():
            if not git('ls-tree', REFRESH_OLD_HEAD, '--', name).startswith('100644 ') or hashlib.sha256(blob(REFRESH_OLD_HEAD, name)).hexdigest() != expected:
                raise ValueError(f'{name}: historical mobile preview blob mismatch')
        previous_source = record['source']
        record = numbers_record(refresh_file, refresh_digest)
        additions = {'kids_refresh_approval_actor', 'kids_refresh_question', 'kids_refresh_approval', 'kids_refresh_tooltip_question', 'kids_refresh_tooltip_approval', 'kids_refresh_english_sha256', 'kids_refresh_spanish_sha256', 'kids_refresh_box_sha256'}
        if not isinstance(record, dict) or not isinstance(record.get('source'), dict) or {k: v for k, v in record['source'].items() if k not in additions} != previous_source or not additions <= set(record['source']):
            raise ValueError('Kids refresh source must extend prior provenance')
        current_candidate = REFRESH_CANDIDATE
        source_digest = REFRESH_SOURCE_DIGEST
        purpose = 'kids-refresh-preview'
    if require_dec10:
        if (refresh_digest != DEC10_PREVIOUS_DIGEST or not isinstance(record, dict) or set(record) != keys
                or type(record['version']) is not int or record['version'] != 1
                or record['purpose'] != 'kids-refresh-preview' or record['sandbox_id'] != SITE_UPDATE_SANDBOX
                or record['checkout'] != '/home/german/.hermes/profiles/fabian/cache/scratch/kids-combined-content'
                or record['base_commit'] != REFRESH_LIVE_BASE or record['candidate_commit'] != REFRESH_CANDIDATE
                or record['head_commit'] != DEC10_PARENT or not isinstance(record['source'], dict)
                or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != REFRESH_SOURCE_DIGEST):
            raise ValueError('historical Kids refresh provenance mismatch')
        historical_paths = {p for _, p in entries(LETTER_DATES_BASE, DEC10_PARENT)}
        if len(historical_paths) != 58:
            raise ValueError('historical Kids refresh inventory mismatch')
        for name, expected in nov16_inventory(record, historical_paths).items():
            if not git('ls-tree', DEC10_PARENT, '--', name).startswith('100644 ') or hashlib.sha256(blob(DEC10_PARENT, name)).hexdigest() != expected:
                raise ValueError(f'{name}: historical Kids refresh blob mismatch')
        previous_source = record['source']
        record = numbers_record(dec10_file, dec10_digest)
        additions = {'dec10_actor', 'dec10_request_actor', 'dec10_question_actor', 'dec10_channel', 'dec10_attachment_message', 'dec10_english_file', 'dec10_spanish_file', 'dec10_box_file', 'dec10_lincolnwood_file', 'dec10_dewey_file', 'dec10_question', 'dec10_approval', 'dec10_english_sha256', 'dec10_spanish_sha256', 'dec10_box_sha256', 'dec10_lincolnwood_sha256', 'dec10_dewey_sha256'}
        if not isinstance(record, dict) or not isinstance(record.get('source'), dict) or {k: v for k, v in record['source'].items() if k not in additions} != previous_source or not additions <= set(record['source']):
            raise ValueError('Kids Dec10 source must extend prior provenance')
        current_candidate = DEC10_CANDIDATE
        source_digest = DEC10_SOURCE_DIGEST
        purpose = 'kids-dec10-preview'
    if require_vulnerable:
        if (dec10_digest != VULNERABLE_PREVIOUS_DIGEST or not isinstance(record, dict) or set(record) != keys
                or type(record['version']) is not int or record['version'] != 1
                or record['purpose'] != 'kids-dec10-preview' or record['sandbox_id'] != SITE_UPDATE_SANDBOX
                or record['checkout'] != '/home/german/fabian-workspaces/kids-dec10-complete-local'
                or record['base_commit'] != DEC10_LIVE_BASE or record['candidate_commit'] != DEC10_CANDIDATE
                or record['head_commit'] != VULNERABLE_PARENT or not isinstance(record['source'], dict)
                or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != DEC10_SOURCE_DIGEST):
            raise ValueError('historical Kids Dec10 provenance mismatch')
        historical_paths = {p for _, p in entries(LETTER_DATES_BASE, VULNERABLE_PARENT)}
        if len(historical_paths) != 61:
            raise ValueError('historical Kids Dec10 inventory mismatch')
        for name, expected in nov16_inventory(record, historical_paths).items():
            if not git('ls-tree', VULNERABLE_PARENT, '--', name).startswith('100644 ') or hashlib.sha256(blob(VULNERABLE_PARENT, name)).hexdigest() != expected:
                raise ValueError(f'{name}: historical Kids Dec10 blob mismatch')
        previous_source = record['source']
        record = numbers_record(vulnerable_file, vulnerable_digest)
        additions = {'vulnerable_actor', 'vulnerable_question_actor', 'vulnerable_channel', 'vulnerable_request', 'vulnerable_question', 'vulnerable_approval'}
        if not isinstance(record, dict) or not isinstance(record.get('source'), dict) or {k: v for k, v in record['source'].items() if k not in additions} != previous_source or not additions <= set(record['source']):
            raise ValueError('Kids vulnerable source must extend prior provenance')
        current_candidate = VULNERABLE_CANDIDATE
        source_digest = VULNERABLE_SOURCE_DIGEST
        purpose = 'kids-vulnerable-preview'
    if require_fullwidth:
        if (vulnerable_digest != FULLWIDTH_PREVIOUS_DIGEST or not isinstance(record, dict) or set(record) != keys
                or type(record['version']) is not int or record['version'] != 1
                or record['purpose'] != 'kids-vulnerable-preview' or record['sandbox_id'] != SITE_UPDATE_SANDBOX
                or record['checkout'] != '/home/german/fabian-workspaces/kids-vulnerable-bilingual-local'
                or record['base_commit'] != DEC10_LIVE_BASE or record['candidate_commit'] != VULNERABLE_CANDIDATE
                or record['head_commit'] != FULLWIDTH_PARENT or not isinstance(record['source'], dict)
                or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != VULNERABLE_SOURCE_DIGEST):
            raise ValueError('historical Kids vulnerable provenance mismatch')
        historical_paths = {p for _, p in entries(LETTER_DATES_BASE, FULLWIDTH_PARENT)}
        if len(historical_paths) != 62:
            raise ValueError('historical Kids vulnerable inventory mismatch')
        for name, expected in nov16_inventory(record, historical_paths).items():
            if not git('ls-tree', FULLWIDTH_PARENT, '--', name).startswith('100644 ') or hashlib.sha256(blob(FULLWIDTH_PARENT, name)).hexdigest() != expected:
                raise ValueError(f'{name}: historical Kids vulnerable blob mismatch')
        previous_source = record['source']
        record = numbers_record(fullwidth_file, fullwidth_digest)
        additions = {'fullwidth_actor', 'fullwidth_question_actor', 'fullwidth_channel', 'fullwidth_request', 'fullwidth_question', 'fullwidth_approval'}
        if not isinstance(record, dict) or not isinstance(record.get('source'), dict) or {k: v for k, v in record['source'].items() if k not in additions} != previous_source or not additions <= set(record['source']):
            raise ValueError('full-width source must extend prior provenance')
        current_candidate = FULLWIDTH_CANDIDATE
        source_digest = FULLWIDTH_SOURCE_DIGEST
        purpose = 'home-fullwidth-preview'
    if require_dec14:
        if (fullwidth_digest != DEC14_FULLWIDTH_DIGEST or not isinstance(record, dict) or set(record) != keys
                or type(record['version']) is not int or record['version'] != 1
                or record['purpose'] != 'home-fullwidth-preview' or record['sandbox_id'] != SITE_UPDATE_SANDBOX
                or record['checkout'] != '/home/german/fabian-workspaces/home-fullwidth-prototype-local'
                or record['base_commit'] != DEC10_LIVE_BASE or record['candidate_commit'] != FULLWIDTH_CANDIDATE
                or record['head_commit'] != DEC14_HOSTED or not isinstance(record['source'], dict)
                or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != FULLWIDTH_SOURCE_DIGEST):
            raise ValueError('historical full-width provenance mismatch')
        historical_paths = {p for _, p in entries(LETTER_DATES_BASE, DEC14_HOSTED)}
        if len(historical_paths) != 63:
            raise ValueError('historical full-width inventory mismatch')
        for name, expected in nov16_inventory(record, historical_paths).items():
            if not git('ls-tree', DEC14_HOSTED, '--', name).startswith('100644 ') or hashlib.sha256(blob(DEC14_HOSTED, name)).hexdigest() != expected:
                raise ValueError(f'{name}: historical full-width blob mismatch')
        previous_source = record['source']
        record = numbers_record(dec14_file, dec14_digest)
        additions = {'dec14_actor', 'dec14_channel', 'dec14_question_actor', 'dec14_request', 'dec14_question', 'dec14_approval', 'dec14_calendar'}
        if not isinstance(record, dict) or not isinstance(record.get('source'), dict) or {k: v for k, v in record['source'].items() if k not in additions} != previous_source or not additions <= set(record['source']):
            raise ValueError('Dec14 source must extend prior provenance')
        current_candidate = DEC14_CANDIDATE
        source_digest = DEC14_SOURCE_DIGEST
        purpose = 'dec14-vote-preview'
    if (not isinstance(record, dict) or set(record) != (keys | {'candidate_tree', 'deletions'} if require_dec14 else keys) or type(record['version']) is not int or record['version'] != 1
            or record['purpose'] != purpose or record['sandbox_id'] != SITE_UPDATE_SANDBOX
            or not isinstance(record['source'], dict)
            or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != source_digest
            or record['checkout'] != ('/home/german/fabian-workspaces/dec14-vote-preview-local' if historical_dec14 else str(ROOT.resolve()))
            or record['base_commit'] != (DEC14_LIVE if require_dec14 else DEC10_LIVE_BASE if require_dec10 else REFRESH_LIVE_BASE if require_refresh else MOBILE_LIVE_BASE if require_mobile else REMOVAL_LIVE_BASE if require_removal else LETTER_DATES_BASE) or record['candidate_commit'] != current_candidate
            or record['head_commit'] != git('rev-parse', '--verify', eval_head + '^{commit}').strip()
            or base != 'origin/main' or (not historical_dec14 and git('branch', '--show-current').strip() != ('review/dec14-vote-preview-local' if require_dec14 else 'sandbox/home-hearings-resources' if require_fullwidth else 'kids-vulnerable-bilingual' if require_vulnerable else 'kids-dec10-complete' if require_dec10 else 'kids-combined-local' if require_refresh else 'preview/integrated-mobile' if require_mobile else 'sandbox/kids-preview-staging'))):
        raise ValueError('Kids record schema, source, checkout, base, branch or HEAD mismatch')
    if require_dec14 and (record['candidate_tree'] != DEC14_TREE or record['deletions'] != sorted(DEC14_OLD_ICS)):
        raise ValueError('Dec14 record tree or deleted-file inventory mismatch')
    if require_revision and (git('remote', 'get-url', '--all', 'origin').splitlines() != ['git@github.com:germanespinosa/for-a-brighter-evanston.git']
            or git('remote', 'get-url', '--all', '--push', 'origin').splitlines() != ['git@github.com:germanespinosa/for-a-brighter-evanston.git']):
        raise ValueError('origin fetch or push URL mismatch')
    if (git('remote', 'get-url', 'origin').strip() != 'git@github.com:germanespinosa/for-a-brighter-evanston.git'
            or (not historical_dec14 and git('rev-parse', '--verify', 'origin/main^{commit}').strip() != (DEC14_LIVE if require_dec14 else DEC10_LIVE_BASE if require_dec10 else REFRESH_LIVE_BASE if require_refresh else MOBILE_LIVE_BASE if require_mobile else REMOVAL_LIVE_BASE if require_removal else LETTER_DATES_BASE))
            or git('merge-base', DEC14_LIVE if historical_dec14 else 'origin/main', eval_head).strip() != LETTER_DATES_BASE):
        raise ValueError('Kids origin or base mismatch')
    for earlier, later in ((LETTER_DATES_HOSTED, LETTER_DATES_BASE), (LETTER_DATES_CANDIDATE, NUMBERS_OLD_HEAD),
                           (NUMBERS_OLD_HEAD, NUMBERS_HEAD), (NUMBERS_HEAD, KIDS_OLD_HEAD),
                           (KIDS_OLD_HEAD, KIDS_CANDIDATE), (KIDS_CANDIDATE, eval_head)):
        if git('merge-base', earlier, later).strip() != earlier:
            raise ValueError('Kids ancestry mismatch')
    if sandbox_url:
        url = urlsplit(sandbox_url)
        if (url.scheme != 'https' or url.netloc != 'forabrighterevanston.org'
                or url.path.rstrip('/') != '/sandbox/home-hearings-resources' or url.query or url.fragment):
            raise ValueError('Kids sandbox URL mismatch')
    if not historical_dec14 and (git('status', '--porcelain=v1', '-z', '--untracked-files=all')
            or git('ls-files', '--others', '--ignored', '--exclude-standard', '-z')
            or any(not x.startswith('H ') for x in git('ls-files', '-v', '-z').split('\0') if x)):
        raise ValueError('Kids requires a clean checkout without ignored files or hidden index flags')
    candidate = entries(KIDS_OLD_HEAD, KIDS_CANDIDATE)
    if len(candidate) != len(KIDS_ENTRIES) or set(candidate) != KIDS_ENTRIES:
        raise ValueError('Kids candidate inventory mismatch')
    later = entries(KIDS_CANDIDATE, HEADLINE_OLD_HEAD if (require_headline or require_zip or require_revision) else eval_head)
    if len(later) != 2 or set(later) != {('M', LETTER_DATES_CHECKER), ('A', KIDS_TEST)}:
        raise ValueError('only checker and Kids tests may change after candidate')
    if require_headline or require_zip or require_revision:
        if (git('rev-parse', HEADLINE_CANDIDATE + '^').strip() != HEADLINE_OLD_HEAD
                or git('rev-parse', (ZIP_OLD_HEAD if (require_zip or require_revision) else eval_head) + '^').strip() != HEADLINE_CANDIDATE):
            raise ValueError('headline candidate and checker must be direct children')
        revised = entries(HEADLINE_OLD_HEAD, HEADLINE_CANDIDATE)
        if len(revised) != 2 or set(revised) != {('M', name) for name in KIDS_PAGES}:
            raise ValueError('headline candidate must change exactly two Kids pages')
        for name, (before, after) in HEADLINE_REPLACEMENTS.items():
            old_bytes = blob(HEADLINE_OLD_HEAD, name)
            before, after = before.encode('utf-8'), after.encode('utf-8')
            if old_bytes.count(before) != 1 or blob(HEADLINE_CANDIDATE, name) != old_bytes.replace(before, after, 1):
                raise ValueError(f'{name}: headline must be the exact approved substitution')
        later = entries(HEADLINE_CANDIDATE, ZIP_OLD_HEAD if (require_zip or require_revision) else eval_head)
        if len(later) != 2 or set(later) != {('M', LETTER_DATES_CHECKER), ('M', KIDS_TEST)}:
            raise ValueError('only checker and Kids tests may change after headline candidate')
    if require_zip or require_revision:
        if (git('rev-parse', ZIP_CANDIDATE + '^').strip() != ZIP_OLD_HEAD
                or git('rev-parse', (REVISION_OLD_HEAD if require_revision else eval_head) + '^').strip() != ZIP_CANDIDATE):
            raise ValueError('ZIP candidate and checker must be direct children')
        revised = entries(ZIP_OLD_HEAD, ZIP_CANDIDATE)
        if len(revised) != len(ZIP_ENTRIES) or set(revised) != ZIP_ENTRIES:
            raise ValueError('ZIP candidate must contain exactly the eight approved paths')
        later = entries(ZIP_CANDIDATE, REVISION_OLD_HEAD if require_revision else eval_head)
        if len(later) != 2 or set(later) != {('M', LETTER_DATES_CHECKER), ('A', ZIP_TEST)}:
            raise ValueError('only checker and ZIP tests may change after ZIP candidate')
    if require_revision:
        if (git('rev-parse', REVISION_ALERT_HEAD + '^').strip() != REVISION_OLD_HEAD
                or git('rev-parse', REVISION_CANDIDATE + '^').strip() != REVISION_ALERT_HEAD
                or git('rev-list', '--parents', '-n', '1', GRAPHIC_OLD_HEAD if require_graphic else eval_head).split() != [GRAPHIC_OLD_HEAD if require_graphic else record['head_commit'], REVISION_CANDIDATE]):
            raise ValueError('revision chain must use exact direct parents')
        if entries(REVISION_OLD_HEAD, REVISION_ALERT_HEAD) != [('M', REVISION_ALERT)]:
            raise ValueError('alert commit must change exactly the approved template')
        original_alert = blob(REVISION_OLD_HEAD, REVISION_ALERT)
        if original_alert.count(REVISION_ALERT_BEFORE) != 1 or blob(REVISION_ALERT_HEAD, REVISION_ALERT) != original_alert.replace(REVISION_ALERT_BEFORE, REVISION_ALERT_AFTER, 1):
            raise ValueError('alert must contain only the exact approved condition')
        if entries(REVISION_ALERT_HEAD, REVISION_CANDIDATE) != [('M', NUMBERS_PAGE)]:
            raise ValueError('revision candidate must change exactly the Numbers article')
        before = blob(REVISION_ALERT_HEAD, NUMBERS_PAGE)
        after = blob(REVISION_CANDIDATE, NUMBERS_PAGE)
        changes = [op for op in difflib.SequenceMatcher(None, before.splitlines(keepends=True), after.splitlines(keepends=True), autojunk=False).get_opcodes() if op[0] != 'equal']
        if (hashlib.sha256(after).hexdigest() != REVISION_ARTICLE_DIGEST or len(changes) != 5
                or any(tag != 'replace' or a2 - a1 != 1 or b2 - b1 != 1 for tag, a1, a2, b1, b2 in changes)):
            raise ValueError('Numbers revision must be the exact five approved line substitutions')
        later = entries(REVISION_CANDIDATE, GRAPHIC_OLD_HEAD if require_graphic else eval_head)
        if len(later) != 2 or set(later) != {('M', LETTER_DATES_CHECKER), ('A', REVISION_TEST)}:
            raise ValueError('only checker and revision tests may change after revision candidate')
    if require_graphic:
        if (git('rev-list', '--parents', '-n', '1', GRAPHIC_CANDIDATE).split() != [GRAPHIC_CANDIDATE, GRAPHIC_OLD_HEAD]
                or git('rev-list', '--parents', '-n', '1', ENROLLMENT_OLD_HEAD if require_enrollment else eval_head).split() != [ENROLLMENT_OLD_HEAD if require_enrollment else record['head_commit'], GRAPHIC_CANDIDATE]):
            raise ValueError('Kids graphic candidate and checker must have exact sole parents')
        revised = entries(GRAPHIC_OLD_HEAD, GRAPHIC_CANDIDATE)
        if len(revised) != 11 or set(revised) != GRAPHIC_ENTRIES:
            raise ValueError('Kids graphic candidate must contain exactly the 11 approved paths')
        later = entries(GRAPHIC_CANDIDATE, ENROLLMENT_OLD_HEAD if require_enrollment else eval_head)
        if len(later) != 2 or set(later) != {('M', LETTER_DATES_CHECKER), ('A', GRAPHIC_TEST)}:
            raise ValueError('only checker and Kids graphic tests may change after graphic candidate')
    if require_enrollment:
        if (git('rev-list', '--parents', '-n', '1', ENROLLMENT_CANDIDATE).split() != [ENROLLMENT_CANDIDATE, ENROLLMENT_OLD_HEAD]
                or git('rev-list', '--parents', '-n', '1', NUMBERS_NEW_OLD_HEAD if require_numbers_new else eval_head).split() != [NUMBERS_NEW_OLD_HEAD if require_numbers_new else record['head_commit'], ENROLLMENT_CANDIDATE]):
            raise ValueError('Enrollment candidate and checker must have exact sole parents')
        revised = entries(ENROLLMENT_OLD_HEAD, ENROLLMENT_CANDIDATE)
        if len(revised) != 7 or set(revised) != ENROLLMENT_ENTRIES:
            raise ValueError('Enrollment candidate must contain exactly the seven approved paths')
        later = entries(ENROLLMENT_CANDIDATE, NUMBERS_NEW_OLD_HEAD if require_numbers_new else eval_head)
        if len(later) != 2 or set(later) != {('M', LETTER_DATES_CHECKER), ('A', ENROLLMENT_TEST)}:
            raise ValueError('only checker and Enrollment tests may change after candidate')
    if require_numbers_new:
        if (git('rev-list', '--parents', '-n', '1', NUMBERS_NEW_CANDIDATE).split() != [NUMBERS_NEW_CANDIDATE, NUMBERS_NEW_OLD_HEAD]
                or git('rev-list', '--parents', '-n', '1', NUMBERS_HOME_OLD_HEAD if require_numbers_home else eval_head).split() != [NUMBERS_HOME_OLD_HEAD if require_numbers_home else record['head_commit'], NUMBERS_NEW_CANDIDATE]):
            raise ValueError('Numbers new revision candidate and checker must have exact sole parents')
        revised = entries(NUMBERS_NEW_OLD_HEAD, NUMBERS_NEW_CANDIDATE)
        if len(revised) != 5 or set(revised) != NUMBERS_NEW_ENTRIES:
            raise ValueError('Numbers new revision candidate must contain exactly five approved paths')
        later = entries(NUMBERS_NEW_CANDIDATE, NUMBERS_HOME_OLD_HEAD if require_numbers_home else eval_head)
        if len(later) != 2 or set(later) != {('M', LETTER_DATES_CHECKER), ('A', NUMBERS_NEW_TEST)}:
            raise ValueError('only checker and Numbers new revision tests may change after candidate')
    if require_numbers_home:
        if (git('rev-list', '--parents', '-n', '1', NUMBERS_HOME_CANDIDATE).split() != [NUMBERS_HOME_CANDIDATE, NUMBERS_HOME_OLD_HEAD]
                or git('rev-list', '--parents', '-n', '1', REMOVAL_OLD_HEAD if require_removal else eval_head).split() != [REMOVAL_OLD_HEAD if require_removal else record['head_commit'], NUMBERS_HOME_CANDIDATE]):
            raise ValueError('Numbers home candidate and checker must have exact sole parents')
        revised = entries(NUMBERS_HOME_OLD_HEAD, NUMBERS_HOME_CANDIDATE)
        if len(revised) != 5 or set(revised) != NUMBERS_HOME_ENTRIES:
            raise ValueError('Numbers home candidate must contain exactly five approved paths')
        later = entries(NUMBERS_HOME_CANDIDATE, REMOVAL_OLD_HEAD if require_removal else eval_head)
        if len(later) != 2 or set(later) != {('M', LETTER_DATES_CHECKER), ('A', NUMBERS_HOME_TEST)}:
            raise ValueError('only checker and Numbers home tests may change after candidate')
    if require_removal:
        if (git('rev-list', '--parents', '-n', '1', REMOVAL_CONTENT_BASE).split() != [REMOVAL_CONTENT_BASE, REMOVAL_OLD_HEAD]
                or git('rev-list', '--parents', '-n', '1', REMOVAL_CANDIDATE).split() != [REMOVAL_CANDIDATE, REMOVAL_CONTENT_BASE]
                or git('rev-list', '--parents', '-n', '1', MOBILE_OLD_HEAD if require_mobile else eval_head).split() != [MOBILE_OLD_HEAD if require_mobile else record['head_commit'], REMOVAL_CANDIDATE]):
            raise ValueError('Kids home removal candidate and checker must have exact sole parents')
        revised = entries(REMOVAL_OLD_HEAD, REMOVAL_CONTENT_BASE)
        if len(revised) != 2 or set(revised) != {('M', NUMBERS_HOME_TEMPLATE), ('M', NUMBERS_PAGE)}:
            raise ValueError('Kids home removal candidate must contain exactly two approved paths')
        old_article = blob(REMOVAL_OLD_HEAD, NUMBERS_PAGE)
        old_article, replacements = re.subn(rb'<a href="#">([^<]+)</a>', rb'\1', old_article)
        new_article = blob(REMOVAL_CONTENT_BASE, NUMBERS_PAGE)
        if replacements != 3 or old_article != new_article or hashlib.sha256(new_article).hexdigest() != REMOVAL_ARTICLE_DIGEST:
            raise ValueError('Numbers article must contain only the three approved plain-text replacements')
        if entries(REMOVAL_CONTENT_BASE, REMOVAL_CANDIDATE) != [('M', NUMBERS_PAGE)]:
            raise ValueError('hero candidate must change only the Numbers article')
        before = b'Molly Cusick&rsquo;s Dec.&nbsp;7 letter to the Board'
        after = b'another D65 parent&rsquo;s Dec.&nbsp;7 letter to the Board'
        hero = re.search(rb'<header class="hero".*?</header>', new_article, re.S)
        note = re.search(rb'<p class="note">.*?</p>', hero.group(), re.S) if hero else None
        if not note or note.group().count(before) != 1:
            raise ValueError('hero text must match the exact approved substitution')
        start = hero.start() + note.start()
        end = hero.start() + note.end()
        expected = new_article[:start] + note.group().replace(before, after, 1) + new_article[end:]
        corrected = blob(REMOVAL_CANDIDATE, NUMBERS_PAGE)
        live_hero = re.search(rb'<header class="hero".*?</header>', blob(REMOVAL_LIVE_BASE, NUMBERS_PAGE), re.S)
        live_note = re.search(rb'<p class="note">.*?</p>', live_hero.group(), re.S) if live_hero else None
        anchor = rb'<a\b[^>]*>' + re.escape(after) + rb'</a>'
        candidate_anchor = re.search(anchor, expected[start:start + len(note.group().replace(before, after, 1))])
        live_anchor = re.search(anchor, live_note.group()) if live_note else None
        if (corrected != expected or hashlib.sha256(corrected).hexdigest() != REMOVAL_HERO_ARTICLE_DIGEST
                or not candidate_anchor or not live_anchor or candidate_anchor.group() != live_anchor.group()):
            raise ValueError('hero text must match the exact approved substitution and live anchor')
        old_home = blob(REMOVAL_OLD_HEAD, NUMBERS_HOME_TEMPLATE).splitlines(keepends=True)
        new_home = blob(REMOVAL_CANDIDATE, NUMBERS_HOME_TEMPLATE)
        changes = [op for op in difflib.SequenceMatcher(None, old_home, new_home.splitlines(keepends=True), autojunk=False).get_opcodes() if op[0] != 'equal']
        if (hashlib.sha256(new_home).hexdigest() != REMOVAL_HOME_DIGEST or len(changes) != 2
                or any(tag != 'delete' or b1 != b2 for tag, a1, a2, b1, b2 in changes)
                or [a2-a1 for _, a1, a2, _, _ in changes] != [1, 26]
                or b'kids-home-box.css' not in b''.join(old_home[changes[0][1]:changes[0][2]])
                or b'<div class="kids-home-box" id="kids-home-box">' not in b''.join(old_home[changes[1][1]:changes[1][2]])
                or b'kids-home-box' in new_home):
            raise ValueError('Home template must remove only the Kids feature and its stylesheet link')
        later = entries(REMOVAL_CANDIDATE, MOBILE_OLD_HEAD if require_mobile else eval_head)
        if len(later) != 2 or set(later) != {('M', LETTER_DATES_CHECKER), ('A', REMOVAL_TEST)}:
            raise ValueError('only checker and Kids home removal tests may change after candidate')
    if require_mobile:
        if (git('rev-list', '--parents', '-n', '1', MOBILE_CANDIDATE).split() != [MOBILE_CANDIDATE, MOBILE_OLD_HEAD]
                or git('rev-list', '--parents', '-n', '1', REFRESH_OLD_HEAD if require_refresh else eval_head).split() != [REFRESH_OLD_HEAD if require_refresh else record['head_commit'], MOBILE_CANDIDATE]):
            raise ValueError('mobile candidate and checker must have exact sole parents')
        if set(entries(MOBILE_OLD_HEAD, MOBILE_CANDIDATE)) != {('M', p) for p in MOBILE_ASSETS} or len(entries(MOBILE_OLD_HEAD, MOBILE_CANDIDATE)) != 5:
            raise ValueError('mobile candidate must change exactly the five approved files')
        if set(entries(MOBILE_CANDIDATE, REFRESH_OLD_HEAD if require_refresh else eval_head)) != {('M', LETTER_DATES_CHECKER), ('A', MOBILE_TEST)} or len(entries(MOBILE_CANDIDATE, REFRESH_OLD_HEAD if require_refresh else eval_head)) != 2:
            raise ValueError('only checker and mobile tests may change after the mobile candidate')
        for name, (digest, size) in MOBILE_ASSETS.items():
            data = blob(MOBILE_CANDIDATE, name)
            if not git('ls-tree', MOBILE_CANDIDATE, '--', name).startswith('100644 ') or len(data) != size or hashlib.sha256(data).hexdigest() != digest:
                raise ValueError(f'{name}: exact approved mobile bytes or mode mismatch')
        def separate(data):
            if not data.startswith(b'---\n') or b'\n---\n' not in data[4:]:
                raise ValueError('Numbers article front matter missing')
            end = data.index(b'\n---\n', 4) + 5
            return data[:end], data[end:]
        mobile_fm, mobile_body = separate(blob(MOBILE_CANDIDATE, NUMBERS_PAGE))
        if (mobile_fm != separate(blob(MOBILE_OLD_HEAD, NUMBERS_PAGE))[0]
                or mobile_body != separate(blob(MOBILE_LIVE_BASE, NUMBERS_PAGE))[1]
                or blob(MOBILE_CANDIDATE, MOBILE_VIDEO) != blob(MOBILE_LIVE_BASE, MOBILE_VIDEO)):
            raise ValueError('mobile article body/video must match current live and retain preview metadata')
    if require_refresh:
        if (git('rev-parse', REFRESH_CANDIDATE + '^{tree}').strip() != REFRESH_TREE
                or git('rev-list', '--parents', '-n', '1', REFRESH_CANDIDATE).split() != [REFRESH_CANDIDATE, REFRESH_OLD_HEAD]
                or git('rev-list', '--parents', '-n', '1', DEC10_PARENT if require_dec10 else eval_head).split() != [DEC10_PARENT if require_dec10 else record['head_commit'], REFRESH_CANDIDATE]):
            raise ValueError('Kids refresh candidate tree and checker must have exact sole parents')
        revised = entries(REFRESH_OLD_HEAD, REFRESH_CANDIDATE)
        if len(revised) != 5 or set(revised) != {('M', p) for p in REFRESH_ASSETS}:
            raise ValueError('Kids refresh candidate must change exactly the five approved files')
        later = entries(REFRESH_CANDIDATE, DEC10_PARENT if require_dec10 else eval_head)
        if len(later) != 2 or set(later) != {('M', LETTER_DATES_CHECKER), ('A', REFRESH_TEST)}:
            raise ValueError('only checker and Kids refresh tests may change after candidate')
        for name, (expected, size) in REFRESH_ASSETS.items():
            data = blob(REFRESH_CANDIDATE, name)
            if not git('ls-tree', REFRESH_CANDIDATE, '--', name).startswith('100644 ') or len(data) != size or hashlib.sha256(data).hexdigest() != expected:
                raise ValueError(f'{name}: exact approved Kids refresh bytes or mode mismatch')
    if require_dec10:
        if (git('rev-parse', DEC10_CANDIDATE + '^{tree}').strip() != DEC10_TREE
                or git('rev-list', '--parents', '-n', '1', DEC10_CANDIDATE).split() != [DEC10_CANDIDATE, DEC10_PARENT]
                or git('rev-list', '--parents', '-n', '1', VULNERABLE_PARENT if require_vulnerable else eval_head).split() != [VULNERABLE_PARENT if require_vulnerable else record['head_commit'], DEC10_CANDIDATE]):
            raise ValueError('Kids Dec10 content and checker must have exact sole parents')
        expected = {('M', p) for p in DEC10_ASSETS if not p.startswith('assets/files/')} | {('A', p) for p in DEC10_ASSETS if p.startswith('assets/files/')}
        if set(entries(DEC10_PARENT, DEC10_CANDIDATE)) != expected or len(entries(DEC10_PARENT, DEC10_CANDIDATE)) != 6:
            raise ValueError('Kids Dec10 candidate inventory mismatch')
        later = entries(DEC10_CANDIDATE, VULNERABLE_PARENT if require_vulnerable else eval_head)
        if set(later) != {('M', LETTER_DATES_CHECKER), ('A', DEC10_TEST)} or len(later) != 2:
            raise ValueError('only checker and Kids Dec10 tests may change after candidate')
        for name, (expected_digest, size) in DEC10_ASSETS.items():
            data = blob(DEC10_CANDIDATE, name)
            if not git('ls-tree', DEC10_CANDIDATE, '--', name).startswith('100644 ') or len(data) != size or hashlib.sha256(data).hexdigest() != expected_digest:
                raise ValueError(f'{name}: exact approved Kids Dec10 bytes or mode mismatch')
        old_js = blob(DEC10_PARENT, GRAPHIC_SCRIPT)
        for before, after in (("STEP program (students with autism)", "STEP special education program"), ("Programa STEP (estudiantes con autismo)", "Programa STEP de educación especial")):
            before, after = before.encode(), after.encode()
            if old_js.count(before) != 1:
                raise ValueError('Kids Dec10 original STEP label mismatch')
            old_js = old_js.replace(before, after, 1)
        if old_js != blob(DEC10_CANDIDATE, GRAPHIC_SCRIPT):
            raise ValueError('Kids Dec10 script must change only the two STEP labels')
    if require_vulnerable:
        if (git('rev-parse', VULNERABLE_CANDIDATE + '^{tree}').strip() != VULNERABLE_TREE
                or git('rev-list', '--parents', '-n', '1', VULNERABLE_CANDIDATE).split() != [VULNERABLE_CANDIDATE, VULNERABLE_PARENT]
                or git('rev-list', '--parents', '-n', '1', FULLWIDTH_PARENT if require_fullwidth else eval_head).split() != [FULLWIDTH_PARENT if require_fullwidth else record['head_commit'], VULNERABLE_CANDIDATE]):
            raise ValueError('Kids vulnerable candidate and checker must have exact sole parents')
        pages = KIDS_PAGES | {'_includes/pages/home.html'}
        if set(entries(VULNERABLE_PARENT, VULNERABLE_CANDIDATE)) != {('M', p) for p in pages | {GRAPHIC_SCRIPT}}:
            raise ValueError('Kids vulnerable candidate must change exactly the four approved files')
        if set(entries(VULNERABLE_CANDIDATE, FULLWIDTH_PARENT if require_fullwidth else eval_head)) != {('M', LETTER_DATES_CHECKER), ('A', VULNERABLE_TEST)}:
            raise ValueError('only checker and Kids vulnerable tests may change after candidate')
        replacements = (('high&#8209;need', 'vulnerable'), ('high-need', 'vulnerable'), ('High-need', 'Vulnerable'),
                        ('tienen grandes necesidades', 'son vulnerables'), ('tener grandes necesidades', 'ser vulnerable'),
                        ('con grandes necesidades', 'vulnerables'), ('Grandes necesidades', 'Vulnerable'))
        for name in pages:
            data = blob(VULNERABLE_PARENT, name)
            for before, after in replacements:
                data = data.replace(before.encode(), after.encode())
            if data != blob(VULNERABLE_CANDIDATE, name):
                raise ValueError(f'{name}: only exact bilingual vocabulary substitutions allowed')
        data = blob(VULNERABLE_PARENT, GRAPHIC_SCRIPT)
        for before, after in (("other: 'Not counted as high-need'", "other: 'Not counted as vulnerable'"),
                              ("other: 'No contado como de grandes necesidades'", "other: 'No contado como vulnerable'")):
            before, after = before.encode(), after.encode()
            if data.count(before) != 1:
                raise ValueError('Kids vulnerable original graphic label mismatch')
            data = data.replace(before, after, 1)
        if data != blob(VULNERABLE_CANDIDATE, GRAPHIC_SCRIPT):
            raise ValueError('Kids vulnerable script must change only the two approved labels')
    if require_fullwidth:
        if (git('rev-parse', FULLWIDTH_CANDIDATE + '^{tree}').strip() != FULLWIDTH_TREE
                or git('rev-list', '--parents', '-n', '1', FULLWIDTH_CANDIDATE).split() != [FULLWIDTH_CANDIDATE, FULLWIDTH_PARENT]
                or git('rev-list', '--parents', '-n', '1', DEC14_HOSTED if require_dec14 else eval_head).split() != [DEC14_HOSTED if require_dec14 else record['head_commit'], FULLWIDTH_CANDIDATE]):
            raise ValueError('full-width candidate and checker must have exact sole parents')
        if set(entries(FULLWIDTH_PARENT, FULLWIDTH_CANDIDATE)) != {('M', p) for p in FULLWIDTH_ASSETS} or len(entries(FULLWIDTH_PARENT, FULLWIDTH_CANDIDATE)) != 2:
            raise ValueError('full-width candidate must change exactly the two approved stylesheets')
        if set(entries(FULLWIDTH_CANDIDATE, DEC14_HOSTED if require_dec14 else eval_head)) != {('M', LETTER_DATES_CHECKER), ('A', FULLWIDTH_TEST)} or len(entries(FULLWIDTH_CANDIDATE, DEC14_HOSTED if require_dec14 else eval_head)) != 2:
            raise ValueError('only checker and full-width tests may change after candidate')
        for name, expected in FULLWIDTH_ASSETS.items():
            old_css = blob(FULLWIDTH_PARENT, name)
            new_css = blob(FULLWIDTH_CANDIDATE, name)
            if not git('ls-tree', FULLWIDTH_CANDIDATE, '--', name).startswith('100644 ') or hashlib.sha256(new_css).hexdigest() != expected:
                raise ValueError(f'{name}: full-width approved bytes or mode mismatch')
            if not new_css.startswith(old_css):
                raise ValueError(f'{name}: historical stylesheet bytes must remain intact')
            problem = scoped_css_problem(new_css[len(old_css):].decode('utf-8'), '.cx', prefix=True)
            if problem:
                raise ValueError(f'{name}: full-width additions outside homepage scope: {problem}')
    if require_dec14:
        if (git('rev-parse', DEC14_CANDIDATE + '^{tree}').strip() != DEC14_TREE
                or git('rev-list', '--parents', '-n', '1', DEC14_CANDIDATE).split() != [DEC14_CANDIDATE, DEC14_HOSTED]
                or git('rev-list', '--parents', '-n', '1', eval_head).split() != [record['head_commit'], DEC14_CANDIDATE]):
            raise ValueError('Dec14 content and checker require exact trees and sole parents')
        if set(entries(DEC14_HOSTED, DEC14_CANDIDATE)) != DEC14_ENTRIES or len(entries(DEC14_HOSTED, DEC14_CANDIDATE)) != len(DEC14_ENTRIES):
            raise ValueError('Dec14 sandbox content inventory mismatch')
        if set(entries(DEC14_CANDIDATE, eval_head)) != {('M', LETTER_DATES_CHECKER), ('A', DEC14_TEST)} or len(entries(DEC14_CANDIDATE, eval_head)) != 2:
            raise ValueError('only checker and Dec14 test may follow content')
        for name, digest in {**DEC14_CARDS, **DEC14_CALENDARS, DEC14_CALENDAR_INCLUDE: 'e505625eb0bbdb71af657e243d8b8b7670be642b491b218954fce350c14fe4cb'}.items():
            if hashlib.sha256(blob(DEC14_CANDIDATE, name)).hexdigest() != digest:
                raise ValueError(f'{name}: Dec14 approved asset digest mismatch')
        original = blob(DEC14_HOSTED, LETTER_DATES_SCRIPT)
        for before, after in (
            ('Public hearings on the proposed closures are scheduled for December 1, 3, and 8; the board is expected to vote on December 14.', 'Public hearings on the proposed closures have concluded; the board is expected to vote on December 14.'),
            ('Las audiencias públicas sobre los cierres propuestos están programadas para el 1, 3 y 8 de diciembre; se espera que la junta vote el 14 de diciembre.', 'Las audiencias públicas sobre los cierres propuestos concluyeron; se espera que la junta vote el 14 de diciembre.'),
        ):
            before, after = before.encode(), after.encode()
            if original.count(before) != 1:
                raise ValueError('Dec14 letter original mismatch')
            original = original.replace(before, after, 1)
        if original != blob(DEC14_CANDIDATE, LETTER_DATES_SCRIPT):
            raise ValueError('Dec14 letter must contain exactly two replacements')
        for name in DEC14_WRITE_PAGES:
            old = blob(DEC14_HOSTED, name)
            before = b'scripts: [letter-content.js, letter.js]'
            after = b'scripts: ["letter-content.js?v=dec14-hearings", letter.js]'
            if old.count(before) != 1 or old.replace(before, after, 1) != blob(DEC14_CANDIDATE, name):
                raise ValueError(f'{name}: only the exact cache query is authorized')
        try:
            remote = subprocess.run(['git', '-C', str(ROOT), 'ls-remote', '--heads', 'origin', 'refs/heads/main', 'refs/heads/sandbox/home-hearings-resources'], capture_output=True, text=True, check=True, timeout=20).stdout.splitlines()
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            raise ValueError('cannot verify current remote refs') from error
        expected_hosted = FUNDRAISING_HOSTED if historical_fundraising else REORDER_HOSTED if historical_reorder else CUT_HOSTED if historical_cut else POSTVOTE_HOSTED if historical_postvote else THUMBNAIL_HOSTED if historical_thumbnail else URGENT_HOME_HOSTED if historical_urgent else NUMBERS_MOVED_HOSTED if historical_numbers else ICONS1967_HOSTED if historical_icons else VISUAL_HOSTED if historical_visual else ENROLLMENT_HERO_HOSTED if historical_hero else eval_head if historical_dec14 else DEC14_HOSTED
        expected_live = FUNDRAISING_MAIN if historical_fundraising else POSTVOTE_MAIN if historical_postvote else URGENT_HOME_MAIN if historical_urgent else NUMBERS_MOVED_LIVE if historical_numbers else ICONS1967_LIVE if historical_icons else ENROLLMENT_DEC11_BASE if historical_dec14 else DEC14_LIVE
        if set(remote) != {expected_live + '\trefs/heads/main', expected_hosted + '\trefs/heads/sandbox/home-hearings-resources'}:
            raise ValueError('current remote main or hosted sandbox changed')
    all_changes = entries(LETTER_DATES_BASE, eval_head)
    expected_paths = {p for _, p in entries(LETTER_DATES_BASE, REFRESH_CANDIDATE if require_refresh else MOBILE_CANDIDATE if require_mobile else REMOVAL_CANDIDATE if require_removal else NUMBERS_HOME_CANDIDATE if require_numbers_home else NUMBERS_NEW_CANDIDATE if require_numbers_new else ENROLLMENT_CANDIDATE if require_enrollment else GRAPHIC_CANDIDATE if require_graphic else REVISION_CANDIDATE if require_revision else ZIP_CANDIDATE if require_zip else KIDS_CANDIDATE)} | ({REFRESH_TEST} if require_refresh else {MOBILE_TEST} if require_mobile else {REMOVAL_TEST} if require_removal else {NUMBERS_HOME_TEST} if require_numbers_home else {NUMBERS_NEW_TEST} if require_numbers_new else {ENROLLMENT_TEST} if require_enrollment else {GRAPHIC_TEST} if require_graphic else {REVISION_TEST} if require_revision else {ZIP_TEST} if require_zip else {KIDS_TEST})
    if require_dec10:
        expected_paths = {p for _, p in entries(LETTER_DATES_BASE, DEC10_CANDIDATE)} | {DEC10_TEST}
        if len(expected_paths) != 61:
            raise ValueError('Kids Dec10 full inventory must contain exactly 61 paths')
    if require_vulnerable:
        expected_paths = {p for _, p in entries(LETTER_DATES_BASE, VULNERABLE_CANDIDATE)} | {VULNERABLE_TEST}
        if len(expected_paths) != 62:
            raise ValueError('Kids vulnerable full inventory must contain exactly 62 paths')
    if require_fullwidth:
        expected_paths = {p for _, p in entries(LETTER_DATES_BASE, FULLWIDTH_CANDIDATE)} | {FULLWIDTH_TEST}
        if len(expected_paths) != 63:
            raise ValueError('full-width inventory must contain exactly 63 paths')
    if require_dec14:
        expected_paths = {p for status, p in entries(LETTER_DATES_BASE, DEC14_CANDIDATE) if status != 'D'} | {DEC14_TEST}
    if require_refresh and not require_dec10 and len(expected_paths) != 58:
        raise ValueError('Kids refresh full inventory must contain exactly 58 paths')
    if require_mobile and not require_refresh and len(expected_paths) != 57:
        raise ValueError('mobile full inventory must contain exactly 57 paths')
    if require_removal and not require_mobile and len(expected_paths) != 56:
        raise ValueError('Kids home removal full inventory must contain exactly 56 paths')
    if require_numbers_home and not require_removal and len(expected_paths) != 55:
        raise ValueError('Numbers home full inventory must contain exactly 55 paths')
    if require_numbers_new and not require_numbers_home and len(expected_paths) != 52:
        raise ValueError('Numbers new revision full inventory must contain exactly 52 paths')
    if require_enrollment and not require_numbers_new and len(expected_paths) != 49:
        raise ValueError('Enrollment full inventory must contain exactly 49 paths')
    if require_graphic and not require_enrollment and len(expected_paths) != 43:
        raise ValueError('Kids graphic full inventory must contain exactly 43 paths')
    if require_revision and not require_graphic and len(expected_paths) != 35:
        raise ValueError('revision full inventory must contain exactly 35 paths')
    allowed_deletions = DEC14_OLD_ICS if require_dec14 else set()
    if (len(all_changes) != len(expected_paths) + len(allowed_deletions)
            or {p for s, p in all_changes if s != 'D'} != expected_paths
            or {p for s, p in all_changes if s == 'D'} != allowed_deletions
            or any(s not in {'A', 'M', 'D'} for s, _ in all_changes)):
        raise ValueError('full changed inventory mismatch')
    approved = nov16_inventory(record, expected_paths)
    tracked = []
    for entry in git('ls-tree', '-r', '-z', eval_head).split('\0'):
        if not entry:
            continue
        metadata, name = entry.split('\t', 1)
        target = ROOT / name
        if (not metadata.startswith('100644 blob ') or (not historical_dec14 and (any(p.is_symlink() for p in (target, *target.parents))
                or not target.is_file() or target.stat().st_mode & 0o111))):
            raise ValueError(f'{name}: tracked files must be regular and non-executable')
        tracked.append((metadata.split()[2], name))
    if require_revision and not historical_dec14:
        request = ''.join(oid + '\n' for oid, _ in tracked).encode('ascii')
        result = subprocess.run(['git', '-C', str(ROOT), 'cat-file', '--batch'], input=request, capture_output=True, check=True)
        contents = BytesIO(result.stdout)
        for oid, name in tracked:
            header = contents.readline().split()
            if len(header) != 3 or header[0] != oid.encode('ascii') or header[1] != b'blob' or not header[2].isdigit():
                raise ValueError(f'{name}: cannot read committed blob')
            data = contents.read(int(header[2]))
            if contents.read(1) != b'\n' or (ROOT / name).read_bytes() != data:
                raise ValueError(f'{name}: tracked working bytes differ from committed blob')
    for name, expected in approved.items():
        data = blob(eval_head, name)
        if hashlib.sha256(data).hexdigest() != expected or (not historical_dec14 and (ROOT / name).read_bytes() != data):
            raise ValueError(f'{name}: record, committed and working bytes differ')
        if name not in {LETTER_DATES_CHECKER, DEC14_TEST if require_dec14 else FULLWIDTH_TEST if require_fullwidth else VULNERABLE_TEST if require_vulnerable else DEC10_TEST if require_dec10 else REFRESH_TEST if require_refresh else MOBILE_TEST if require_mobile else REMOVAL_TEST if require_removal else NUMBERS_HOME_TEST if require_numbers_home else NUMBERS_NEW_TEST if require_numbers_new else ENROLLMENT_TEST if require_enrollment else GRAPHIC_TEST if require_graphic else REVISION_TEST if require_revision else ZIP_TEST if require_zip else KIDS_TEST} and data != blob(current_candidate, name):
            raise ValueError(f'{name}: exact candidate bytes changed')
    if require_zip or require_revision:
        video_digests = {p: item[0] for p, item in NUMBERS_NEW_VIDEOS.items()} if require_numbers_new else ZIP_VIDEOS
        if require_mobile:
            video_digests[MOBILE_VIDEO] = MOBILE_ASSETS[MOBILE_VIDEO][0]
        for name, media_digest in {**video_digests, **ZIP_POSTERS}.items():
            target = ROOT / name
            if len(blob(eval_head, name)) > MEDIA_MAX_BYTES or hashlib.sha256(blob(eval_head, name)).hexdigest() != media_digest:
                raise ValueError(f'{name}: exact media digest or 5 MB limit mismatch')
        problem = zip_video_problem(text_at_head(NUMBERS_PAGE))
        if problem:
            raise ValueError(f'{NUMBERS_PAGE}: {problem}')
    if require_numbers_new:
        for name, (expected_digest, size) in {**NUMBERS_NEW_VIDEOS, **NUMBERS_NEW_PDFS}.items():
            if require_mobile and name == MOBILE_VIDEO:
                expected_digest, size = MOBILE_ASSETS[MOBILE_VIDEO]
            if require_numbers_home and name == NUMBERS_HOME_MOLLY:
                expected_digest, size = NUMBERS_HOME_ASSETS[NUMBERS_HOME_MOLLY]
            data = blob(eval_head, name)
            if len(data) != size or hashlib.sha256(data).hexdigest() != expected_digest:
                raise ValueError(f'{name}: exact Numbers new revision asset size or digest mismatch')
    if require_numbers_home:
        for name, (expected_digest, size) in NUMBERS_HOME_ASSETS.items():
            data = blob(NUMBERS_HOME_CANDIDATE if require_removal and name == NUMBERS_HOME_TEMPLATE else FULLWIDTH_PARENT if require_fullwidth and name == NUMBERS_HOME_CSS else eval_head, name)
            if len(data) != size or hashlib.sha256(data).hexdigest() != expected_digest:
                raise ValueError(f'{name}: exact Numbers home asset size or digest mismatch')
        problem = scoped_css_problem(blob(FULLWIDTH_PARENT, NUMBERS_HOME_CSS).decode('utf-8') if require_fullwidth else text_at_head(NUMBERS_HOME_CSS), '.hb598', prefix=True)
        if problem:
            raise ValueError(f'{NUMBERS_HOME_CSS}: {problem}')
        old_home = blob(NUMBERS_HOME_OLD_HEAD, NUMBERS_HOME_TEMPLATE)
        start = b'<section class="cx-section cx-section--cream" aria-labelledby="featured-analysis-title">'
        end = b'</section>\n\n<section class="cx-section cx-section--navy cx-grid-bg"'
        replacement = b'</section>{% else %}{% include home-598.html %}{% endif %}\n\n<section class="cx-section cx-section--navy cx-grid-bg"'
        if (old_home.count(start) != 1 or not old_home.count(end)
                or old_home.replace(start, b'{% if es %}' + start, 1).replace(end, replacement, 1) != blob(NUMBERS_HOME_CANDIDATE if require_removal else eval_head, NUMBERS_HOME_TEMPLATE)):
            raise ValueError('Numbers home must retain the Spanish box and add the English-only box after Kids')
        home_refs, css_refs = set(), set()
        for name in (git('ls-tree', '-r', '--name-only', '-z', eval_head) if historical_dec14 else git('ls-files', '-z')).split('\0'):
            if name.endswith(('.html', '.md', '.liquid', '.markdown')):
                text = text_at_head(name)
                if 'include home-598.html' in text: home_refs.add(name)
                if 'home-598.css' in text: css_refs.add(name)
        if home_refs != {NUMBERS_HOME_TEMPLATE} or css_refs != {NUMBERS_HOME_INCLUDE}:
            raise ValueError('Numbers home include or stylesheet used outside the approved home box')
    if hashlib.sha256(blob(eval_head, KIDS_PDF)).hexdigest() != KIDS_PDF_DIGEST:
        raise ValueError('Kids PDF digest mismatch')
    for name in (NUMBERS_CARD, LETTER_DATES_SCRIPT, NUMBERS_TEST, LETTER_DATES_TEST):
        if require_dec14 and name == LETTER_DATES_SCRIPT:
            continue  # exact two replacements checked against the hosted blob above
        if blob(eval_head, name) != blob(KIDS_OLD_HEAD, name):
            raise ValueError(f'{name}: held preview bytes changed')
    for name, scope, prefix in ((SITE_UPDATE_CSS, '.cx', True), (KIDS_CSS, '.kids-article', False), (NUMBERS_CSS, '.numbers-article', False)):
        problem = scoped_css_problem(text_at_head(name), scope, prefix=prefix)
        if problem:
            raise ValueError(f'{name}: {problem}')
    uses = set()
    for name in (git('ls-tree', '-r', '--name-only', '-z', eval_head) if historical_dec14 else git('ls-files', '-z')).split('\0'):
        if name.endswith(('.html', '.md')):
            fm = parse_front_matter(split_front_matter(text_at_head(name))[0])
            if fm.get('css') == 'kids-overlooked.css':
                uses.add(name)
    if uses != KIDS_PAGES:
        raise ValueError('Kids CSS must load on exactly the two approved pages')
    if require_graphic:
        for name, (expected_digest, size, _) in GRAPHIC_VIDEOS.items():
            data = blob(eval_head, name)
            if len(data) != size or hashlib.sha256(data).hexdigest() != expected_digest:
                raise ValueError(f'{name}: exact approved video size or digest mismatch')
        data = blob(eval_head, GRAPHIC_SCRIPT)
        if (len(data), hashlib.sha256(data).hexdigest()) != ((4176, 'c8e73cd2699aff7486b91d8c8fc4c2cd8a1dc82bdbe107742f71084cf55f26c6') if require_vulnerable else (DEC10_ASSETS[GRAPHIC_SCRIPT][1], DEC10_ASSETS[GRAPHIC_SCRIPT][0]) if require_dec10 else (4195, GRAPHIC_SCRIPT_DIGEST)):
            raise ValueError('Kids graphic script digest or size mismatch')
        if re.search(r'\b(?:fetch|XMLHttpRequest|WebSocket|EventSource|sendBeacon|eval|Function|import|require)\s*\(|\b(?:innerHTML|outerHTML|insertAdjacentHTML|document\.write)\b', data.decode('utf-8')):
            raise ValueError('Kids graphic script contains unapproved network or dynamic execution')
        problem = scoped_css_problem(blob(FULLWIDTH_PARENT, GRAPHIC_CSS).decode('utf-8') if require_fullwidth else text_at_head(GRAPHIC_CSS), '.kids-home-box')
        if problem:
            raise ValueError(f'{GRAPHIC_CSS}: {problem}')
        for page in KIDS_PAGES:
            problem = graphic_video_problem(text_at_head(page))
            if problem:
                raise ValueError(f'{page}: {problem}')
        script_uses, home_includes, css_uses = set(), set(), set()
        for name in (git('ls-tree', '-r', '--name-only', '-z', eval_head) if historical_dec14 else git('ls-files', '-z')).split('\0'):
            if not name.endswith(('.html', '.md', '.liquid', '.markdown')):
                continue
            text = text_at_head(name)
            if 'kids-overlooked-graphic.js' in text:
                script_uses.add(name)
                fm = parse_front_matter(split_front_matter(text)[0])
                expected = ['home.js', 'hero-slideshow.js', 'pledge.js', 'kids-overlooked-graphic.js'] if name in GRAPHIC_HOMES else ['kids-overlooked-graphic.js']
                if text.count('kids-overlooked-graphic.js') != 1 or fm.get('scripts') != expected:
                    raise ValueError(f'{name}: Kids graphic script settings differ')
            if 'include pages/home.html' in text:
                home_includes.add(name)
            if 'kids-home-box.css' in text:
                css_uses.add(name)
        if script_uses != KIDS_PAGES | GRAPHIC_HOMES or home_includes != GRAPHIC_HOMES or css_uses != (set() if require_removal and not require_refresh else {'_includes/pages/home.html'}):
            raise ValueError('Kids graphic script or home-box stylesheet loads outside the four approved routes')
        link = '<link rel="stylesheet" href="{{ \'/assets/css/kids-home-box.css\' | relative_url }}">'
        if text_at_head('_includes/pages/home.html').count(link) != (0 if require_removal and not require_refresh else 1):
            raise ValueError('Kids home-box stylesheet link differs from the exact approved link')
    if require_enrollment:
        for name, (expected_digest, size) in ENROLLMENT_ASSETS.items():
            data = blob(eval_head, name)
            if len(data) != size or hashlib.sha256(data).hexdigest() != expected_digest:
                raise ValueError(f'{name}: exact Enrollment asset size or digest mismatch')
        css = text_at_head(ENROLLMENT_CSS)
        problem = scoped_css_problem(css, '.enrollment-article')
        if problem or re.search(r'\burl\s*\(', css, re.I):
            raise ValueError(f'{ENROLLMENT_CSS}: {problem or "URLs are not allowed"}')
        script = text_at_head(ENROLLMENT_SCRIPT)
        if re.search(r'\b(?:fetch|XMLHttpRequest|WebSocket|EventSource|sendBeacon|eval|Function|import|require)\s*\(|\b(?:document\.write|document\.cookie|location)\b|(?:https?:)?//|createElement\s*\(\s*[\'"]form', script, re.I):
            raise ValueError('Enrollment script contains unapproved network, form or dynamic execution')
        script_uses, css_uses = set(), set()
        for name in (git('ls-tree', '-r', '--name-only', '-z', eval_head) if historical_dec14 else git('ls-files', '-z')).split('\0'):
            if not name.endswith(('.html', '.md', '.liquid', '.markdown')):
                continue
            text = text_at_head(name)
            if 'enrollment-article.js' in text:
                script_uses.add(name)
            if 'enrollment-article.css' in text:
                css_uses.add(name)
        text = text_at_head(ENROLLMENT_PAGE)
        fm = parse_front_matter(split_front_matter(text)[0])
        if (script_uses != {ENROLLMENT_PAGE} or css_uses != {ENROLLMENT_PAGE}
                or text.count('enrollment-article.js') != 1 or text.count('enrollment-article.css') != 1
                or fm.get('scripts') != ['enrollment-article.js'] or fm.get('css') != 'enrollment-article.css'
                or fm.get('share_image') != '/assets/img/share-enrollment-draft.jpg'
                or fm.get('lang') != 'en' or fm.get('alt_url')
                or page_url(ENROLLMENT_PAGE, fm) != '/articles/yes-enrollment-is-down/'):
            raise ValueError('Enrollment script and scoped CSS must load only on the approved English article')
    return {LETTER_DATES_SCRIPT, LETTER_DATES_CHECKER, LETTER_DATES_TEST}


THUMBNAIL_HOSTED = '459aac6f2d80815883859e27e5813ea20a2e48b9'
THUMBNAIL_PREVIOUS_DIGEST = '51c349509598a7d27c6a13521e4d15905b9a3f5513842e947f2cd18e3183421f'
THUMBNAIL_CONTENT = 'd14c6644494f4cff010abb37bbb158d76c0e2904'
THUMBNAIL_TREE = '83f5cc36659a4974cf4cfbdaeb80bf11ae32e0f8'
THUMBNAIL_SOURCE = '50993de2f112707a1f59604ecf2e50d9fc53cabcead0bc2bd075c1dfb560c10a'
THUMBNAIL_TEST = 'scripts/tests/test_home_thumbnail_preview.py'
THUMBNAIL_HASHES = {
    '_includes/pages/home.html': '39bf03e8af65fc98bca2cfe9c06f8dea10bae4219f7e2b76d697faf525188c06',
    'assets/img/flyers/10-reasons-current-en.png': '9f6dd4d0c1e3c4b4191e632c44d83f0b6f8ee2b4a901ebb54e5387fccb9c79da',
    'assets/img/flyers/10-reasons-current-es.png': 'd3afc8f2e676bcf25264bb944ea178eed573f4f3411977b7dc1084917611900a',
}
THUMBNAIL_PDFS = {
    'assets/files/10-reasons-to-say-no-en.pdf': '194c2891068cfb59f68a442c49d529f3b8917a3427cac4f63628a5d07fe50673',
    'assets/files/10-reasons-to-say-no-es.pdf': '743cddc7b22224025e2a67b982af1fd413e91deef0089bee13061c88cbe9d4e4',
}

URGENT_HOME_MAIN = '608276a267a0436a2f20516a0492f1f2fa6cf8b5'
URGENT_HOME_HOSTED = '76f808aee0c1fde8b85bcc6580e1de45df10ba1a'
URGENT_HOME_PREVIOUS_DIGEST = '9b6688680d3c8018ea4d7ef5c7cbf3777572365b0ebd50cfb94203065fb42448'
URGENT_HOME_CONTENT = '3fda595a74a252b583d2bc8dd3792d8b5eed4e75'
URGENT_HOME_TREE = 'aa47c8b7a246915a1d959e6a180adb767d74a33e'
URGENT_HOME_SOURCE = '09ecfbd3372a8dcb5c2cba027a9c951c2396d326f06ac85dc9de2f56f2c7b706'
URGENT_HOME_PATH = '_includes/pages/home.html'
URGENT_HOME_TEST = 'scripts/tests/test_urgent_home_preview.py'
URGENT_HOME_SHA256 = 'c4b1cad3718bea1000d6c9b9c260242f199a96c298eb3c904f1ff0232c35c086'
URGENT_HOME_NEWS = '1e29d67b2994f6ebadff5ec7160b1b8cd1e284498954f7fd52dafc2f710f4f18'

NUMBERS_MOVED_LIVE = 'cc33f7a2f0812fed27e55383cc025cf254c4c3c3'
NUMBERS_MOVED_HOSTED = '31f1dc9dcd069d9753ca8542a03f399eb76bdc12'
NUMBERS_MOVED_PREVIOUS_DIGEST = '8ca69da0ff4d95c8c0256d844f66e4d74ae00f328aad8993f95d8acb61d08948'
NUMBERS_MOVED_CONTENT = '5cb21d64706df4a57072b010c877a7acfa449144'
NUMBERS_MOVED_TREE = '76be65b2f4c4343c6c888cb4d8697cc425b65412'
NUMBERS_MOVED_SOURCE = '84766927bfdc72d9f0af3acdd25e6e491d488d74c3ed0e71c430e39463ad98ed'
NUMBERS_MOVED_TEST = 'scripts/tests/test_numbers_moved_preview.py'
NUMBERS_MOVED_PAGES = {'en': 'articles/the-numbers-moved/index.html', 'es': 'es/articulos/las-cifras-cambiaron/index.html'}
NUMBERS_MOVED_CSS = {'en': 'assets/css/numbers-moved-en.css', 'es': 'assets/css/numbers-moved-es.css'}
NUMBERS_MOVED_HASHES = {
    'articles/the-numbers-moved/index.html': 'd841245037a184090fa63341ee6bd54005466d59a10f016673a04a0f538b5617',
    'es/articulos/las-cifras-cambiaron/index.html': 'a51798796ab5ff026d4a6319afb3607df6e66bac808a0f1c023237aa39f4155f',
    'assets/css/numbers-moved-en.css': 'ddaf6563611951c95446e2c204b82a1b7ca6bfe36d9023e871f24faaad42cb3c',
    'assets/css/numbers-moved-es.css': '85bb8f5aa1bc196e69712b27f20541ceb6ceec18f681b56e858c3d9cf1f989a0',
    'assets/img/numbers-moved/thumbnail-en.jpg': 'dce068190f44d5e31f1c5f7afdb1a818f3fbd8167ee01361792684460ddee045',
    'assets/img/numbers-moved/thumbnail-es.jpg': '7e5cf9ebe19283946401b29a7269319cf3529c0cc9740d42e23af5e58cdbd361',
    'assets/img/numbers-moved/share-en.png': '30cd4e58990fcd976aa05521563cf75ed834858bf740b259e80118b080fd5a00',
    'assets/img/numbers-moved/share-es.png': '5977da35f7ecedb13beedd396e714b48def9965a9346c87a20185d1cba810948',
}
# These text and anchor digests are independently derived from the two supplied
# standalone HTML bodies; only the language-switch destination is normalized.
NUMBERS_MOVED_BODY_HASHES = {
    'en': ('c49778b50b0f086a30bf0047dd09fc0a7b1f342b0bf4e18eb333dedbcfe99e11', 'b34e238c276996f54bc7520504ad1494deda2c3016e09c16de41153f58f29506'),
    'es': ('b633fe720f52c4825fff61c627290df5007c57d4d4c20739d11790f2754948eb', 'f50ca3c752841b036d87b15e752250ffd64f10a51a622a6e17257bddbb874080'),
}


def numbers_moved_source_problem(body, lang):
    class SourceText(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.skip, self.text, self.href = 0, [], []
        def handle_starttag(self, tag, attrs):
            if tag in ('style', 'script'):
                self.skip += 1
            if tag == 'a':
                value = dict(attrs).get('href', '')
                self.href.append('LANG_SWITCH' if value in ('The_Numbers_Moved_EN.html', 'The_Numbers_Moved_ES.html', '{{ page.alt_url | relative_url }}') else value)
        def handle_endtag(self, tag):
            if tag in ('style', 'script'):
                self.skip -= 1
        def handle_data(self, data):
            if not self.skip:
                self.text.append(data)
    parser = SourceText()
    parser.feed(body)
    text = ' '.join(' '.join(parser.text).split())
    hashes = (hashlib.sha256(text.encode()).hexdigest(), hashlib.sha256(json.dumps(parser.href, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest())
    if len(parser.href) != 30 or hashes != NUMBERS_MOVED_BODY_HASHES[lang]:
        return 'source text or source anchors differ'
    return None

NUMBERS_MOVED_CORRECTIONS = {'en': [('<p>The deficit is real. No one is saying the increased operating reserves solve it. But closing schools '
         "doesn't solve it either. The District's newest projection already assumes both closures and both "
         'building sales, and it still shows spending above revenue every year starting in 2030, with the gap '
         "growing to about $9 million in 2032 alone. Reserves fall below the District's own three-month minimum "
         'by 2031 and to two months by 2032.</p>\n',
         '<p>The deficit is real. No one is saying the increased operating reserves solve it. But closing schools '
         "doesn't solve it either. The District's newest projection already assumes both closures and both "
         'building sales. The projection shows a negative result after other financing sources and uses in each '
         'year from FY2030 through FY2032, reaching about $9 million in FY2032. Reserves fall below the '
         "District's own three-month minimum by 2031 and to two months by 2032.</p>\n"),
        ('<div class="b"><div class="tg">What D65\'s own numbers show</div><ul><li><b>No balanced budget after '
         '2029.</b> Spending tops revenue in 2030, 2031 and 2032.</li><li><b>A $9 million deficit in 2032 '
         'alone.</b></li><li><b>A shrinking fund balance,</b> down to two months of spending by 2032.</li><li>All '
         'of this <b>with both schools already closed.</b></li></ul></div></div>\n',
         '<div class="b"><div class="tg">What D65\'s own numbers show</div><ul><li><b>Annual decreases after '
         'financing.</b> Revenue exceeds expenditures in FY2030 and FY2031 before other financing uses; in '
         'FY2032, expenditures exceed revenue.</li><li><b>About a $9 million decrease in fund balance in '
         'FY2032.</b></li><li><b>A shrinking fund balance,</b> down to two months of spending by '
         '2032.</li><li>All of this <b>with both schools already closed.</b></li></ul></div></div>\n'),
        ("<p>That barely dents a gap that grows every year. The $9 million deficit in 2032 is what's left "
         "<b>after</b> these savings are counted. Uprooting hundreds of kids for that doesn't stop the problem. "
         'It only makes the real fix harder.</p>\n',
         '<p>That barely dents an annual fund-balance decrease that grows each year from FY2030 through FY2032. '
         "The approximately $9 million decrease in FY2032 is what's left <b>after</b> these savings are counted. "
         "Uprooting hundreds of kids for that doesn't stop the problem. It only makes the real fix harder.</p>\n"),
        ('<blockquote>"The report says overcoming a structural deficit requires a referendum, and the '
         "administration's own Dec. 8 figures shows the same: expenses will exceed revenues in FY 2030 and beyond "
         'even after closing two schools."<cite>Dave Azari, Dewey parent and operations professional, to the <a '
         'href="https://evanstonroundtable.com/2026/12/09/new-report-says-district-65-plan-takes-concrete-actions-to-address-budget-woes-but-referendum-is-likely-necessary/">Evanston '
         'RoundTable</a>, Dec. 9</cite></blockquote>\n',
         '<blockquote>"The report says overcoming a structural deficit requires a referendum, and the '
         "administration's own Dec. 8 figures shows the same: expenses will exceed revenues in FY 2030 and beyond "
         'even after closing two schools."<cite>Dave Azari, Dewey parent and operations professional, to the <a '
         'href="https://evanstonroundtable.com/2026/12/09/new-report-says-district-65-plan-takes-concrete-actions-to-address-budget-woes-but-referendum-is-likely-necessary/">Evanston '
         'RoundTable</a>, Dec. 9</cite></blockquote>\n'
         "<p>In the District's v13 table, revenue exceeds expenditures by $3.97 million in FY2030 and $1.71 "
         'million in FY2031; in FY2032, expenditures exceed revenue by $3.10 million. The projected fund balance '
         'decreases in each of those years after other financing sources and uses.</p>\n')],
 'es': [('<p>El déficit es real. Nadie dice que el aumento de las reservas operativas lo resuelva. Pero cerrar '
         'escuelas tampoco lo resuelve. La proyección más reciente del Distrito ya incluye ambos cierres y la '
         'venta de ambos edificios, y aun así muestra gastos mayores que los ingresos cada año a partir de 2030, '
         'con una brecha que llega a unos $9 millones solo en 2032. Las reservas caen por debajo del propio '
         'mínimo de tres meses del Distrito para 2031 y a dos meses para 2032.</p>\n',
         '<p>El déficit es real. Nadie dice que el aumento de las reservas operativas lo resuelva. Pero cerrar '
         'escuelas tampoco lo resuelve. La proyección más reciente del Distrito ya incluye ambos cierres y la '
         'venta de ambos edificios. La proyección muestra un resultado negativo después de otras fuentes y usos '
         'de financiamiento en cada año fiscal de 2030 a 2032, que alcanza unos $9 millones en 2032. Las reservas '
         'caen por debajo del propio mínimo de tres meses del Distrito para 2031 y a dos meses para 2032.</p>\n'),
        ('<div class="b"><div class="tg">Lo que muestran las propias cifras del D65</div><ul><li><b>Ningún '
         'presupuesto equilibrado después de 2029.</b> Los gastos superan los ingresos en 2030, 2031 y '
         '2032.</li><li><b>Un déficit de $9 millones solo en 2032.</b></li><li><b>Un saldo del fondo cada vez '
         'menor,</b> hasta dos meses de gastos en 2032.</li><li>Todo esto <b>con ambas escuelas ya '
         'cerradas.</b></li></ul></div></div>\n',
         '<div class="b"><div class="tg">Lo que muestran las propias cifras del D65</div><ul><li><b>Disminuciones '
         'anuales después del financiamiento.</b> Los ingresos superan los gastos en los años fiscales 2030 y '
         '2031 antes de otros usos de financiamiento; en 2032, los gastos superan los ingresos.</li><li><b>Una '
         'disminución de unos $9 millones en el saldo del fondo en el año fiscal 2032.</b></li><li><b>Un saldo '
         'del fondo cada vez menor,</b> hasta dos meses de gastos en 2032.</li><li>Todo esto <b>con ambas '
         'escuelas ya cerradas.</b></li></ul></div></div>\n'),
        ('<p>Eso apenas hace mella en una brecha que crece cada año. El déficit de $9 millones en 2032 es lo que '
         'queda <b>después</b> de contar estos ahorros. Desarraigar a cientos de niños por eso no detiene el '
         'problema. Solo hace más difícil la verdadera solución.</p>\n',
         '<p>Eso apenas hace mella en una disminución anual del saldo del fondo que crece cada año fiscal de 2030 '
         'a 2032. La disminución de unos $9 millones en 2032 es lo que queda <b>después</b> de contar estos '
         'ahorros. Desarraigar a cientos de niños por eso no detiene el problema. Solo hace más difícil la '
         'verdadera solución.</p>\n'),
        ('<blockquote>"El informe dice que superar un déficit estructural requiere un referéndum, y las propias '
         'cifras de la administración del 8 de diciembre muestran lo mismo: los gastos superarán a los ingresos '
         'en el año fiscal 2030 y después, incluso tras cerrar dos escuelas".<cite>Dave Azari, padre de Dewey y '
         'profesional de operaciones, al <a '
         'href="https://evanstonroundtable.com/2026/12/09/new-report-says-district-65-plan-takes-concrete-actions-to-address-budget-woes-but-referendum-is-likely-necessary/">Evanston '
         'RoundTable</a>, 9 de dic. (traducido del inglés)</cite></blockquote>\n',
         '<blockquote>"El informe dice que superar un déficit estructural requiere un referéndum, y las propias '
         'cifras de la administración del 8 de diciembre muestran lo mismo: los gastos superarán a los ingresos '
         'en el año fiscal 2030 y después, incluso tras cerrar dos escuelas".<cite>Dave Azari, padre de Dewey y '
         'profesional de operaciones, al <a '
         'href="https://evanstonroundtable.com/2026/12/09/new-report-says-district-65-plan-takes-concrete-actions-to-address-budget-woes-but-referendum-is-likely-necessary/">Evanston '
         'RoundTable</a>, 9 de dic. (traducido del inglés)</cite></blockquote>\n'
         '<p>En la tabla v13 del Distrito, los ingresos superan los gastos por $3.97 millones en el año fiscal '
         '2030 y $1.71 millones en el año fiscal 2031; en 2032, los gastos superan los ingresos por $3.10 '
         'millones. El saldo proyectado del fondo disminuye en cada uno de esos años después de otras fuentes y '
         'usos de financiamiento.</p>\n')]}
NUMBERS_MOVED_ORIGINAL_PAGE_SHA256 = {
    'en': '90fa3a1ccc81714fb35686467dcffd167765c7f34569c3441f3fa6886db268e3',
    'es': '9727c1385eef7621b2f6bf6a43ce55523e158dcd8e1fb03efae58f58060e955f',
}


def numbers_moved_corrected_source_problem(text, lang):
    # Reverse the exact approved substitutions to the original integrated bytes.
    # This does not require the undeployed original commit to remain reachable.
    restored = text
    for before, after in reversed(NUMBERS_MOVED_CORRECTIONS[lang]):
        if restored.count(after) != 1:
            return 'corrected passage missing, duplicated or altered'
        restored = restored.replace(after, before, 1)
    if hashlib.sha256(restored.encode('utf-8')).hexdigest() != NUMBERS_MOVED_ORIGINAL_PAGE_SHA256[lang]:
        return 'unapproved change outside the corrected passages'
    return numbers_moved_source_problem(split_front_matter(restored)[1], lang)


# The icon adjustment is strictly preview-only, never a vote or release.
ICONS1967_LIVE = '62f1508a4b160c0050220f8b5e43be139d70a982'
ICONS1967_HOSTED = '3bbde2d8feffbb8280bc1723afc2011078836916'
ICONS1967_CONTENT = '4c473b90c3d6b5f4b2640d5a6f28ff4389019a4d'
ICONS1967_TREE = '980980eb46b2ac012a6d13bafa494c662e5f7303'
ICONS1967_SOURCE = '6f56e23bae71cb166dcc847edd0437bf0fde333d76d381567b8a1887b23bbd1b'
ICONS1967_PREVIOUS_DIGEST = '5b0158f6a082e57d2ced103b9a294c2eb628b80508fbad10e0a7e20bc7407636'
ICONS1967_SCRIPT_DIGEST = 'ca830e1655e5b85cc147c00bf66ac7347c1b5811541060a36390f685277d3e34'
ICONS1967_TEST = 'scripts/tests/test_icons1967_preview.py'


def icons1967_script_matches(before, after):
    old = b"(_,i)=>sch(i>=13?'gone':'','')"
    new = b"()=>sch('','')"
    return before.count(old) == 1 and before.replace(old, new, 1) == after


# A combined visual adjustment remains preview-only, never a vote or release.
VISUAL_HOSTED = '690437706fdb553e081cfee541e9929462776023'
VISUAL_CONTENT = '303a9a89231e32914c79cd42794989190e29df71'
VISUAL_TREE = 'a11ff284d3105b5eb39c63484c8d0bb78eeec5a5'
VISUAL_SOURCE = '835ec33f29b1fbd5c0b02103f1ed787b4b90d00af9a51261025c7b6df93907fb'
VISUAL_PREVIOUS_DIGEST = '4a1c5dd63139ba40ca13485a1ddeb7f5a1c7efb02a20363ac8aab8590a4ba9d8'
VISUAL_TEST = 'scripts/tests/test_visual_preview.py'
VISUAL_HASHES = {
    'articles/the-kids-this-plan-overlooks/index.html': '05297dd9a4d50a3aebeb379586c242a15dd6e346c7d51cd542a501291f5d938f',
    'es/articulos/los-ninos-que-este-plan-pasa-por-alto/index.html': 'e99bda8958b25104d6fec7e2f72e51bf2bb04f20a49db638cf2ca3506b60406b',
    ENROLLMENT_PAGE: 'c2c7ff5184503fe73190985fb6079393402909dcb043d68d6399538fcb26bc16',
    ENROLLMENT_CSS: '507649021453bb78bd1a7307dba2f1bc3c3bb43a18d93cee144a820b7af1394e',
}


def visual_content_matches(before, after):
    if set(before) != set(VISUAL_HASHES) or set(after) != set(VISUAL_HASHES):
        return False
    image = b'''<img class="map-background" src="{{ '/assets/img/kids-overlooked/map-2643d9dda77a.jpg' | relative_url }}" alt="" aria-hidden="true">'''
    for page in KIDS_PAGES:
        if before[page].count(image) != 2 or before[page].replace(image, b'', 2) != after[page]:
            return False
    section = b'<section class="navy on-dark map">'
    extra = b'''<img src="{{ '/assets/img/enrollment/source-2643d9dda77a.jpg' | relative_url }}" alt="" aria-hidden="true" style="position:absolute;inset:0;width:100%;height:100%;object-fit:cover;pointer-events:none">'''
    if before[ENROLLMENT_PAGE].count(section + extra) != 1 or before[ENROLLMENT_PAGE].replace(section + extra, section, 1) != after[ENROLLMENT_PAGE]:
        return False
    anchor = b'.enrollment-article ol.asks {'
    rules = b'.enrollment-article .range .band {padding-block:0}\n.enrollment-article .chartbox:has(> .strands) {align-self:start}\n'
    return before[ENROLLMENT_CSS].count(anchor) == 1 and before[ENROLLMENT_CSS].replace(anchor, rules + anchor, 1) == after[ENROLLMENT_CSS]


# The hero adjustment is a new preview authorization, not a vote or release.
ENROLLMENT_HERO_HOSTED = '7742d1ed6fafe37864070099d3783dba22f1d9cd'
ENROLLMENT_HERO_CONTENT = 'a8d8f80ee3eda0fe3b9eaa0472c13be9db3fd428'
ENROLLMENT_HERO_TREE = '2cc01b08b5d3b24fb93c5d3e338004f562c24791'
ENROLLMENT_HERO_SOURCE = '66c79200a6e7ae809c2b1aa17152000cba6a60f5fe1853f412196836d8cac669'
ENROLLMENT_HERO_PREVIOUS_DIGEST = 'b6699fd50500c321a834ce254cac56c29f10d3894489e65c37de254d5206d78a'
ENROLLMENT_HERO_PAGE_DIGEST = '331dc8077de509351bf59014d3aa33538b6d89afbafb34d78e0515db3ae31eb0'
ENROLLMENT_HERO_TEST = 'scripts/tests/test_enrollment_hero_preview.py'

# The Dec 11 bridge is strictly preview-only; the historical record remains
# independently checked against its own objects by load_kids_preview.
ENROLLMENT_DEC11_BASE = '8bdf5faff5086487da29ce9ea80bdd9f24d628d1'
ENROLLMENT_DEC11_HOSTED = 'f31c292a2ab03eca8f7f55a5b2d0343962132733'
ENROLLMENT_DEC11_CONTENT = '1c7759082bfa25072b24d7f299f63e5834af77a9'
ENROLLMENT_DEC11_TREE = '40e1aea212a81828ff947b0d5366e93aa1c187e7'
ENROLLMENT_DEC11_SOURCE = '3437d392d7489218e670c67ca9fdb9346fe0a1a5dfa20cf4af8b7ffe1ffd5259'
ENROLLMENT_DEC11_TEST = 'scripts/tests/test_enrollment_dec11_preview.py'
ENROLLMENT_DEC11_HASHES = {
    ENROLLMENT_PAGE: '4366c584f77644cef13639ac9857212d158e5c92e983b04cc5617e36e246c098',
    ENROLLMENT_SCRIPT: '13ec541ccb3084a3e0d558623efad619752ddfd3fcf0954f5a1c8b94cb78d3c5',
}


def enrollment_hero_deletions_match(before, after):
    banner = '<div class="draft">Draft for review · not live</div>'.encode('utf-8')
    hero = b'<section class="hero map on-dark">'
    image = b'''<img src="{{ '/assets/img/enrollment/source-2643d9dda77a.jpg' | relative_url }}" alt="" aria-hidden="true" style="position:absolute;inset:0;width:100%;height:100%;object-fit:cover;pointer-events:none">'''
    return (before.count(banner) == 1 and before.count(hero + image) == 1
            and before.replace(banner, b'', 1).replace(hero + image, hero, 1) == after)


def load_enrollment_dec11_preview(filename, digest, base, sandbox_url, historical_hero=False, historical_visual=False, historical_icons=False, historical_numbers=False, historical_urgent=False, historical_thumbnail=False, historical_postvote=False, historical_cut=False, historical_reorder=False, historical_fundraising=False):
    if historical_thumbnail and not historical_urgent:
        raise ValueError('thumbnail history requires the independently verified urgent-home history')
    if historical_urgent and not historical_numbers:
        raise ValueError('urgent-home bridge requires historical Numbers Moved validation')
    if historical_numbers and not historical_icons:
        raise ValueError('Numbers Moved bridge requires historical icon validation')
    if historical_icons and not historical_visual:
        raise ValueError('icons bridge requires historical visual validation')
    if historical_visual and not historical_hero:
        raise ValueError('visual bridge requires historical Enrollment validation')
    if historical_hero and digest != ENROLLMENT_HERO_PREVIOUS_DIGEST:
        raise ValueError("historical Enrollment record pin mismatch")
    record = numbers_record(filename, digest)
    keys = {'version', 'purpose', 'sandbox_id', 'source', 'checkout', 'base_commit',
            'hosted_commit', 'candidate_commit', 'candidate_tree', 'head_commit', 'files'}
    head = ENROLLMENT_HERO_HOSTED if historical_hero else git('rev-parse', '--verify', 'HEAD^{commit}').strip()
    if (not isinstance(record, dict) or set(record) != keys
            or type(record['version']) is not int or record['version'] != 1
            or record['purpose'] != 'enrollment-dec11-preview' or record['sandbox_id'] != SITE_UPDATE_SANDBOX
            or not isinstance(record['source'], dict)
            or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != ENROLLMENT_DEC11_SOURCE
            or record['checkout'] != ('/home/german/fabian-workspaces/enrollment-dec11-local' if historical_hero else str(ROOT.resolve())) or base != 'origin/main'
            or record['base_commit'] != ENROLLMENT_DEC11_BASE or record['hosted_commit'] != ENROLLMENT_DEC11_HOSTED
            or record['candidate_commit'] != ENROLLMENT_DEC11_CONTENT or record['candidate_tree'] != ENROLLMENT_DEC11_TREE
            or record['head_commit'] != head or (not historical_hero and git('branch', '--show-current').strip() != 'review/enrollment-dec11-local')):
        raise ValueError('Enrollment Dec11 record identity, source, checkout or base mismatch')
    if sandbox_url:
        url = urlsplit(sandbox_url)
        if url.scheme != 'https' or url.netloc != 'forabrighterevanston.org' or url.path.rstrip('/') != '/sandbox/home-hearings-resources' or url.query or url.fragment:
            raise ValueError('Enrollment Dec11 sandbox URL mismatch')
    if (git('remote', 'get-url', '--all', 'origin').splitlines() != ['git@github.com:germanespinosa/for-a-brighter-evanston.git']
            or git('remote', 'get-url', '--all', '--push', 'origin').splitlines() != ['git@github.com:germanespinosa/for-a-brighter-evanston.git']
            or git('rev-parse', '--verify', 'origin/main^{commit}').strip() != (FUNDRAISING_MAIN if historical_fundraising else POSTVOTE_MAIN if historical_postvote else URGENT_HOME_MAIN if historical_urgent else NUMBERS_MOVED_LIVE if historical_numbers else ICONS1967_LIVE if historical_icons else ENROLLMENT_DEC11_BASE)
            or git('merge-base', 'origin/main', 'HEAD').strip() != LETTER_DATES_BASE):
        raise ValueError('Enrollment Dec11 current origin or base mismatch')
    remote = subprocess.run(['git', '-C', str(ROOT), 'ls-remote', '--heads', 'origin', 'refs/heads/main', 'refs/heads/sandbox/home-hearings-resources'], capture_output=True, text=True, check=True, timeout=20).stdout.splitlines()
    if set(remote) != {(FUNDRAISING_MAIN if historical_fundraising else POSTVOTE_MAIN if historical_postvote else URGENT_HOME_MAIN if historical_urgent else NUMBERS_MOVED_LIVE if historical_numbers else ICONS1967_LIVE if historical_icons else ENROLLMENT_DEC11_BASE) + '\trefs/heads/main', (FUNDRAISING_HOSTED if historical_fundraising else REORDER_HOSTED if historical_reorder else CUT_HOSTED if historical_cut else POSTVOTE_HOSTED if historical_postvote else THUMBNAIL_HOSTED if historical_thumbnail else URGENT_HOME_HOSTED if historical_urgent else NUMBERS_MOVED_HOSTED if historical_numbers else ICONS1967_HOSTED if historical_icons else VISUAL_HOSTED if historical_visual else ENROLLMENT_HERO_HOSTED if historical_hero else ENROLLMENT_DEC11_HOSTED) + '\trefs/heads/sandbox/home-hearings-resources'}:
        raise ValueError('Enrollment Dec11 current remote refs changed')
    if (git('rev-parse', ENROLLMENT_DEC11_CONTENT + '^{tree}').strip() != ENROLLMENT_DEC11_TREE
            or git('rev-list', '--parents', '-n', '1', ENROLLMENT_DEC11_CONTENT).split() != [ENROLLMENT_DEC11_CONTENT, ENROLLMENT_DEC11_HOSTED]
            or git('rev-list', '--parents', '-n', '1', head).split() != [head, ENROLLMENT_DEC11_CONTENT]):
        raise ValueError('Enrollment Dec11 content and checker require exact sole parents and tree')
    def changes(start, end):
        parts = git('diff', '--no-renames', '--name-status', '-z', start, end).split('\0')
        return list(zip(parts[0::2], parts[1::2]))
    content_paths = {('M', ENROLLMENT_PAGE), ('M', ENROLLMENT_SCRIPT)}
    child_paths = {('M', LETTER_DATES_CHECKER), ('A', ENROLLMENT_DEC11_TEST)}
    if (set(changes(ENROLLMENT_DEC11_HOSTED, ENROLLMENT_DEC11_CONTENT)) != content_paths
            or len(changes(ENROLLMENT_DEC11_HOSTED, ENROLLMENT_DEC11_CONTENT)) != len(content_paths)
            or set(changes(ENROLLMENT_DEC11_CONTENT, head)) != child_paths
            or len(changes(ENROLLMENT_DEC11_CONTENT, head)) != len(child_paths)
            or set(changes(ENROLLMENT_DEC11_HOSTED, head)) != content_paths | child_paths
            or len(changes(ENROLLMENT_DEC11_HOSTED, head)) != 4):
        raise ValueError('Enrollment Dec11 exact four-path inventory mismatch')
    # Direct main comparison is intentionally separate from the historical
    # merge-base inventory. It is also reported in the normal report below.
    changes(ENROLLMENT_DEC11_BASE, head)
    if not historical_hero and (git('status', '--porcelain=v1', '-z', '--untracked-files=all')
            or git('ls-files', '--others', '--ignored', '--exclude-standard', '-z')
            or any(not item.startswith('H ') for item in git('ls-files', '-v', '-z').split('\0') if item)):
        raise ValueError('Enrollment Dec11 requires clean checkout without ignored files or hidden index flags')
    approved = nov16_inventory(record, {ENROLLMENT_PAGE, ENROLLMENT_SCRIPT, LETTER_DATES_CHECKER, ENROLLMENT_DEC11_TEST})
    tracked = []
    for entry in git('ls-tree', '-r', '-z', head).split('\0'):
        if not entry:
            continue
        metadata, name = entry.split('\t', 1)
        target = ROOT / name
        if (not metadata.startswith('100644 blob ') or (not historical_hero and (any(p.is_symlink() for p in (target, *target.parents))
                or not target.is_file() or target.stat().st_mode & 0o111))):
            raise ValueError(f'{name}: tracked files must be regular non-executable files without symlinks')
        tracked.append((metadata.split()[2], name))
    result = subprocess.run(['git', '-C', str(ROOT), 'cat-file', '--batch'], input=''.join(oid + '\n' for oid, _ in tracked).encode('ascii'), capture_output=True, check=True)
    contents = BytesIO(result.stdout)
    for oid, name in tracked:
        header = contents.readline().split()
        if len(header) != 3 or header[0] != oid.encode('ascii') or header[1] != b'blob' or not header[2].isdigit():
            raise ValueError(f'{name}: cannot read committed blob')
        data = contents.read(int(header[2]))
        if contents.read(1) != b'\n' or (not historical_hero and (ROOT / name).read_bytes() != data):
            raise ValueError(f'{name}: tracked working bytes differ from committed blob')
        if name in approved and hashlib.sha256(data).hexdigest() != approved[name]:
            raise ValueError(f'{name}: record inventory digest mismatch')
        if name in ENROLLMENT_DEC11_HASHES and hashlib.sha256(data).hexdigest() != ENROLLMENT_DEC11_HASHES[name]:
            raise ValueError(f'{name}: revised Enrollment content digest mismatch')
    script = (subprocess.run(['git', '-C', str(ROOT), 'show', f'{head}:{ENROLLMENT_SCRIPT}'], capture_output=True, check=True).stdout.decode('utf-8') if historical_hero else (ROOT / ENROLLMENT_SCRIPT).read_text(encoding='utf-8'))
    if re.search(r'\b(?:fetch|XMLHttpRequest|WebSocket|EventSource|sendBeacon|eval|Function|import|require)\s*\(|\b(?:document\.write|document\.cookie|location)\b|(?:https?:)?//|createElement\s*\(\s*[\'"]form', script, re.I):
        raise ValueError('Enrollment revised script contains unapproved network, form or dynamic execution')
    return True


def load_enrollment_hero_preview(filename, digest, base, sandbox_url, historical_visual=False, historical_icons=False, historical_numbers=False, historical_urgent=False, historical_thumbnail=False, historical_postvote=False, historical_cut=False, historical_reorder=False, historical_fundraising=False):
    if historical_thumbnail and not historical_urgent:
        raise ValueError('thumbnail history requires the independently verified urgent-home history')
    if historical_urgent and not historical_numbers:
        raise ValueError('urgent-home bridge requires historical Numbers Moved validation')
    if historical_numbers and not historical_icons:
        raise ValueError('Numbers Moved bridge requires historical icon validation')
    if historical_icons and not historical_visual:
        raise ValueError('icons bridge requires historical visual validation')
    if historical_visual and digest != VISUAL_PREVIOUS_DIGEST:
        raise ValueError("historical hero record pin mismatch")
    record = numbers_record(filename, digest)
    keys = {'version', 'purpose', 'sandbox_id', 'source', 'checkout', 'base_commit', 'hosted_commit',
            'candidate_commit', 'candidate_tree', 'head_commit', 'previous_record_sha256', 'files'}
    head = VISUAL_HOSTED if historical_visual else git('rev-parse', '--verify', 'HEAD^{commit}').strip()
    if (not isinstance(record, dict) or set(record) != keys or type(record['version']) is not int or record['version'] != 1
            or record['purpose'] != 'enrollment-hero-preview' or record['sandbox_id'] != SITE_UPDATE_SANDBOX
            or not isinstance(record['source'], dict)
            or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != ENROLLMENT_HERO_SOURCE
            or record['checkout'] != ('/home/german/fabian-workspaces/enrollment-dec11-local' if historical_visual else str(ROOT.resolve())) or base != 'origin/main'
            or record['base_commit'] != ENROLLMENT_DEC11_BASE or record['hosted_commit'] != ENROLLMENT_HERO_HOSTED
            or record['candidate_commit'] != ENROLLMENT_HERO_CONTENT or record['candidate_tree'] != ENROLLMENT_HERO_TREE
            or record['head_commit'] != head or record['previous_record_sha256'] != ENROLLMENT_HERO_PREVIOUS_DIGEST
            or (not historical_visual and git('branch', '--show-current').strip() != 'review/enrollment-dec11-local')):
        raise ValueError('Enrollment hero record identity, source, checkout or base mismatch')
    if sandbox_url:
        url = urlsplit(sandbox_url)
        if url.scheme != 'https' or url.netloc != 'forabrighterevanston.org' or url.path.rstrip('/') != '/sandbox/home-hearings-resources' or url.query or url.fragment:
            raise ValueError('Enrollment hero sandbox URL mismatch')
    if (git('remote', 'get-url', '--all', 'origin').splitlines() != ['git@github.com:germanespinosa/for-a-brighter-evanston.git']
            or git('remote', 'get-url', '--all', '--push', 'origin').splitlines() != ['git@github.com:germanespinosa/for-a-brighter-evanston.git']
            or git('rev-parse', '--verify', 'origin/main^{commit}').strip() != (FUNDRAISING_MAIN if historical_fundraising else POSTVOTE_MAIN if historical_postvote else URGENT_HOME_MAIN if historical_urgent else NUMBERS_MOVED_LIVE if historical_numbers else ICONS1967_LIVE if historical_icons else ENROLLMENT_DEC11_BASE)
            or git('merge-base', 'origin/main', 'HEAD').strip() != LETTER_DATES_BASE):
        raise ValueError('Enrollment hero current origin or base mismatch')
    remote = subprocess.run(['git', '-C', str(ROOT), 'ls-remote', '--heads', 'origin', 'refs/heads/main', 'refs/heads/sandbox/home-hearings-resources'], capture_output=True, text=True, check=True, timeout=20).stdout.splitlines()
    if set(remote) != {(FUNDRAISING_MAIN if historical_fundraising else POSTVOTE_MAIN if historical_postvote else URGENT_HOME_MAIN if historical_urgent else NUMBERS_MOVED_LIVE if historical_numbers else ICONS1967_LIVE if historical_icons else ENROLLMENT_DEC11_BASE) + '\trefs/heads/main', (FUNDRAISING_HOSTED if historical_fundraising else REORDER_HOSTED if historical_reorder else CUT_HOSTED if historical_cut else POSTVOTE_HOSTED if historical_postvote else THUMBNAIL_HOSTED if historical_thumbnail else URGENT_HOME_HOSTED if historical_urgent else NUMBERS_MOVED_HOSTED if historical_numbers else ICONS1967_HOSTED if historical_icons else VISUAL_HOSTED if historical_visual else ENROLLMENT_HERO_HOSTED) + '\trefs/heads/sandbox/home-hearings-resources'}:
        raise ValueError('Enrollment hero current remote refs changed')
    if (git('rev-parse', ENROLLMENT_HERO_CONTENT + '^{tree}').strip() != ENROLLMENT_HERO_TREE
            or git('rev-list', '--parents', '-n', '1', ENROLLMENT_HERO_CONTENT).split() != [ENROLLMENT_HERO_CONTENT, ENROLLMENT_HERO_HOSTED]
            or git('rev-list', '--parents', '-n', '1', head).split() != [head, ENROLLMENT_HERO_CONTENT]):
        raise ValueError('Enrollment hero content and checker require exact sole parents and tree')
    def changes(start, end):
        parts = git('diff', '--no-renames', '--name-status', '-z', start, end).split('\0')
        return list(zip(parts[0::2], parts[1::2]))
    content = {('M', ENROLLMENT_PAGE)}
    child = {('M', LETTER_DATES_CHECKER), ('A', ENROLLMENT_HERO_TEST)}
    if (set(changes(ENROLLMENT_HERO_HOSTED, ENROLLMENT_HERO_CONTENT)) != content or len(changes(ENROLLMENT_HERO_HOSTED, ENROLLMENT_HERO_CONTENT)) != 1
            or set(changes(ENROLLMENT_HERO_CONTENT, head)) != child or len(changes(ENROLLMENT_HERO_CONTENT, head)) != 2
            or set(changes(ENROLLMENT_HERO_HOSTED, head)) != content | child or len(changes(ENROLLMENT_HERO_HOSTED, head)) != 3):
        raise ValueError('Enrollment hero exact three-path inventory mismatch')
    changes(ENROLLMENT_DEC11_BASE, head)  # also reported by the ordinary direct-main comparison
    def blob(rev, name):
        return subprocess.run(['git', '-C', str(ROOT), 'show', f'{rev}:{name}'], check=True, capture_output=True).stdout
    before, after = blob(ENROLLMENT_HERO_HOSTED, ENROLLMENT_PAGE), blob(ENROLLMENT_HERO_CONTENT, ENROLLMENT_PAGE)
    if (hashlib.sha256(before).hexdigest() != ENROLLMENT_DEC11_HASHES[ENROLLMENT_PAGE]
            or hashlib.sha256(after).hexdigest() != ENROLLMENT_HERO_PAGE_DIGEST
            or not enrollment_hero_deletions_match(before, after)):
        raise ValueError('Enrollment hero must remove exactly the banner and decorative image')
    if not historical_visual and (git('status', '--porcelain=v1', '-z', '--untracked-files=all')
            or git('ls-files', '--others', '--ignored', '--exclude-standard', '-z')
            or any(not item.startswith('H ') for item in git('ls-files', '-v', '-z').split('\0') if item)):
        raise ValueError('Enrollment hero requires clean checkout without ignored files or hidden index flags')
    approved = nov16_inventory(record, {ENROLLMENT_PAGE, LETTER_DATES_CHECKER, ENROLLMENT_HERO_TEST})
    tracked = []
    for entry in git('ls-tree', '-r', '-z', head).split('\0'):
        if not entry:
            continue
        metadata, name = entry.split('\t', 1)
        target = ROOT / name
        if (not metadata.startswith('100644 blob ') or (not historical_visual and (any(p.is_symlink() for p in (target, *target.parents))
                or not target.is_file() or target.stat().st_mode & 0o111))):
            raise ValueError(f'{name}: tracked files must be regular non-executable files without symlinks')
        tracked.append((metadata.split()[2], name))
    result = subprocess.run(['git', '-C', str(ROOT), 'cat-file', '--batch'], input=''.join(oid + '\n' for oid, _ in tracked).encode('ascii'), capture_output=True, check=True)
    contents = BytesIO(result.stdout)
    for oid, name in tracked:
        header = contents.readline().split()
        if len(header) != 3 or header[0] != oid.encode('ascii') or header[1] != b'blob' or not header[2].isdigit():
            raise ValueError(f'{name}: cannot read committed blob')
        data = contents.read(int(header[2]))
        if contents.read(1) != b'\n' or (not historical_visual and (ROOT / name).read_bytes() != data):
            raise ValueError(f'{name}: tracked working bytes differ from committed blob')
        if name in approved and hashlib.sha256(data).hexdigest() != approved[name]:
            raise ValueError(f'{name}: record inventory digest mismatch')
    return True


def load_visual_preview(filename, digest, base, sandbox_url, historical_icons=False, historical_numbers=False, historical_urgent=False, historical_thumbnail=False, historical_postvote=False, historical_cut=False, historical_reorder=False, historical_fundraising=False):
    if historical_thumbnail and not historical_urgent:
        raise ValueError('thumbnail history requires the independently verified urgent-home history')
    if historical_urgent and not historical_numbers:
        raise ValueError('urgent-home bridge requires historical Numbers Moved validation')
    if historical_numbers and not historical_icons:
        raise ValueError('Numbers Moved bridge requires historical icon validation')
    if historical_icons and digest != ICONS1967_PREVIOUS_DIGEST:
        raise ValueError('historical visual record pin mismatch')
    record = numbers_record(filename, digest)
    keys = {'version', 'purpose', 'sandbox_id', 'source', 'checkout', 'base_commit', 'hosted_commit',
            'candidate_commit', 'candidate_tree', 'head_commit', 'previous_record_sha256', 'files'}
    head = ICONS1967_HOSTED if historical_icons else git('rev-parse', '--verify', 'HEAD^{commit}').strip()
    if (not isinstance(record, dict) or set(record) != keys or type(record['version']) is not int or record['version'] != 1
            or record['purpose'] != 'combined-visual-preview' or record['sandbox_id'] != SITE_UPDATE_SANDBOX
            or not isinstance(record['source'], dict)
            or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != VISUAL_SOURCE
            or record['checkout'] != ('/home/german/fabian-workspaces/kids-clear-background-local' if historical_icons else str(ROOT.resolve())) or base != 'origin/main'
            or record['base_commit'] != ENROLLMENT_DEC11_BASE or record['hosted_commit'] != VISUAL_HOSTED
            or record['candidate_commit'] != VISUAL_CONTENT or record['candidate_tree'] != VISUAL_TREE
            or record['head_commit'] != head or record['previous_record_sha256'] != VISUAL_PREVIOUS_DIGEST
            or (not historical_icons and git('branch', '--show-current').strip() != 'review/kids-clear-background-local')):
        raise ValueError('visual record identity, source, checkout or base mismatch')
    if sandbox_url:
        url = urlsplit(sandbox_url)
        if url.scheme != 'https' or url.netloc != 'forabrighterevanston.org' or url.path.rstrip('/') != '/sandbox/home-hearings-resources' or url.query or url.fragment:
            raise ValueError('visual sandbox URL mismatch')
    if (git('remote', 'get-url', '--all', 'origin').splitlines() != ['git@github.com:germanespinosa/for-a-brighter-evanston.git']
            or git('remote', 'get-url', '--all', '--push', 'origin').splitlines() != ['git@github.com:germanespinosa/for-a-brighter-evanston.git']
            or git('rev-parse', '--verify', 'origin/main^{commit}').strip() != (FUNDRAISING_MAIN if historical_fundraising else POSTVOTE_MAIN if historical_postvote else URGENT_HOME_MAIN if historical_urgent else NUMBERS_MOVED_LIVE if historical_numbers else ICONS1967_LIVE if historical_icons else ENROLLMENT_DEC11_BASE)
            or git('merge-base', 'origin/main', 'HEAD').strip() != LETTER_DATES_BASE):
        raise ValueError('visual current origin or base mismatch')
    remote = subprocess.run(['git', '-C', str(ROOT), 'ls-remote', '--heads', 'origin', 'refs/heads/main', 'refs/heads/sandbox/home-hearings-resources'], capture_output=True, text=True, check=True, timeout=20).stdout.splitlines()
    if set(remote) != {(FUNDRAISING_MAIN if historical_fundraising else POSTVOTE_MAIN if historical_postvote else URGENT_HOME_MAIN if historical_urgent else NUMBERS_MOVED_LIVE if historical_numbers else ICONS1967_LIVE if historical_icons else ENROLLMENT_DEC11_BASE) + '\trefs/heads/main', (FUNDRAISING_HOSTED if historical_fundraising else REORDER_HOSTED if historical_reorder else CUT_HOSTED if historical_cut else POSTVOTE_HOSTED if historical_postvote else THUMBNAIL_HOSTED if historical_thumbnail else URGENT_HOME_HOSTED if historical_urgent else NUMBERS_MOVED_HOSTED if historical_numbers else ICONS1967_HOSTED if historical_icons else VISUAL_HOSTED) + '\trefs/heads/sandbox/home-hearings-resources'}:
        raise ValueError('visual current remote refs changed')
    if (git('rev-parse', VISUAL_CONTENT + '^{tree}').strip() != VISUAL_TREE
            or git('rev-list', '--parents', '-n', '1', VISUAL_CONTENT).split() != [VISUAL_CONTENT, VISUAL_HOSTED]
            or git('rev-list', '--parents', '-n', '1', head).split() != [head, VISUAL_CONTENT]):
        raise ValueError('visual content and checker require exact sole parents and tree')
    def changes(start, end):
        parts = git('diff', '--no-renames', '--name-status', '-z', start, end).split('\0')
        return list(zip(parts[0::2], parts[1::2]))
    content = {('M', path) for path in VISUAL_HASHES}
    child = {('M', LETTER_DATES_CHECKER), ('A', VISUAL_TEST)}
    if (set(changes(VISUAL_HOSTED, VISUAL_CONTENT)) != content or len(changes(VISUAL_HOSTED, VISUAL_CONTENT)) != 4
            or set(changes(VISUAL_CONTENT, head)) != child or len(changes(VISUAL_CONTENT, head)) != 2
            or set(changes(VISUAL_HOSTED, head)) != content | child or len(changes(VISUAL_HOSTED, head)) != 6):
        raise ValueError('visual exact six-path inventory mismatch')
    changes(ENROLLMENT_DEC11_BASE, head)
    def blob(rev, name):
        return subprocess.run(['git', '-C', str(ROOT), 'show', f'{rev}:{name}'], check=True, capture_output=True).stdout
    before = {name: blob(VISUAL_HOSTED, name) for name in VISUAL_HASHES}
    after = {name: blob(VISUAL_CONTENT, name) for name in VISUAL_HASHES}
    if (not visual_content_matches(before, after)
            or any(hashlib.sha256(after[name]).hexdigest() != expected for name, expected in VISUAL_HASHES.items())):
        raise ValueError('visual content differs from exact four image removals, TWI removal and two scoped rules')
    css = after[ENROLLMENT_CSS].decode('utf-8')
    problem = scoped_css_problem(css, '.enrollment-article')
    if problem or re.search(r'\burl\s*\(', css, re.I):
        raise ValueError(f'{ENROLLMENT_CSS}: {problem or "URLs are not allowed"}')
    if not historical_icons and (git('status', '--porcelain=v1', '-z', '--untracked-files=all')
            or git('ls-files', '--others', '--ignored', '--exclude-standard', '-z')
            or any(not item.startswith('H ') for item in git('ls-files', '-v', '-z').split('\0') if item)):
        raise ValueError('visual preview requires clean checkout without ignored files or hidden index flags')
    approved = nov16_inventory(record, set(VISUAL_HASHES) | {LETTER_DATES_CHECKER, VISUAL_TEST})
    tracked = []
    for entry in git('ls-tree', '-r', '-z', head).split('\0'):
        if not entry:
            continue
        metadata, name = entry.split('\t', 1)
        target = ROOT / name
        if (not metadata.startswith('100644 blob ') or (not historical_icons and (any(p.is_symlink() for p in (target, *target.parents))
                or not target.is_file() or target.stat().st_mode & 0o111))):
            raise ValueError(f'{name}: tracked files must be regular non-executable files without symlinks')
        tracked.append((metadata.split()[2], name))
    result = subprocess.run(['git', '-C', str(ROOT), 'cat-file', '--batch'], input=''.join(oid + '\n' for oid, _ in tracked).encode('ascii'), capture_output=True, check=True)
    contents = BytesIO(result.stdout)
    for oid, name in tracked:
        header = contents.readline().split()
        if len(header) != 3 or header[0] != oid.encode('ascii') or header[1] != b'blob' or not header[2].isdigit():
            raise ValueError(f'{name}: cannot read committed blob')
        data = contents.read(int(header[2]))
        if contents.read(1) != b'\n' or (not historical_icons and (ROOT / name).read_bytes() != data):
            raise ValueError(f'{name}: tracked working bytes differ from committed blob')
        if name in approved and hashlib.sha256(data).hexdigest() != approved[name]:
            raise ValueError(f'{name}: record inventory digest mismatch')
    return True


def load_icons1967_preview(filename, digest, base, sandbox_url, historical_numbers=False, historical_urgent=False, historical_thumbnail=False, historical_postvote=False, historical_cut=False, historical_reorder=False, historical_fundraising=False):
    if historical_thumbnail and not historical_urgent:
        raise ValueError('thumbnail history requires the independently verified urgent-home history')
    if historical_urgent and not historical_numbers:
        raise ValueError('urgent-home bridge requires historical Numbers Moved validation')
    if historical_numbers and digest != NUMBERS_MOVED_PREVIOUS_DIGEST:
        raise ValueError('historical 1967 icon record pin mismatch')
    record = numbers_record(filename, digest)
    keys = {'version', 'purpose', 'sandbox_id', 'source', 'checkout', 'base_commit', 'hosted_commit',
            'candidate_commit', 'candidate_tree', 'head_commit', 'previous_record_sha256', 'files'}
    head = NUMBERS_MOVED_HOSTED if historical_numbers else git('rev-parse', '--verify', 'HEAD^{commit}').strip()
    if (not isinstance(record, dict) or set(record) != keys or type(record['version']) is not int or record['version'] != 1
            or record['purpose'] != 'icons1967-preview' or record['sandbox_id'] != SITE_UPDATE_SANDBOX
            or not isinstance(record['source'], dict)
            or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != ICONS1967_SOURCE
            or record['checkout'] != ('/home/german/fabian-workspaces/enrollment-1967-icons-local' if historical_numbers else str(ROOT.resolve())) or base != 'origin/main'
            or record['base_commit'] != ICONS1967_LIVE or record['hosted_commit'] != ICONS1967_HOSTED
            or record['candidate_commit'] != ICONS1967_CONTENT or record['candidate_tree'] != ICONS1967_TREE
            or record['head_commit'] != head or record['previous_record_sha256'] != ICONS1967_PREVIOUS_DIGEST
            or (not historical_numbers and git('branch', '--show-current').strip() != 'review/enrollment-1967-icons-local')):
        raise ValueError('icons1967 record identity, source, checkout or base mismatch')
    if sandbox_url:
        url = urlsplit(sandbox_url)
        if url.scheme != 'https' or url.netloc != 'forabrighterevanston.org' or url.path.rstrip('/') != '/sandbox/home-hearings-resources' or url.query or url.fragment:
            raise ValueError('icons1967 sandbox URL mismatch')
    if (git('remote', 'get-url', '--all', 'origin').splitlines() != ['git@github.com:germanespinosa/for-a-brighter-evanston.git']
            or git('remote', 'get-url', '--all', '--push', 'origin').splitlines() != ['git@github.com:germanespinosa/for-a-brighter-evanston.git']
            or git('rev-parse', '--verify', 'origin/main^{commit}').strip() != (FUNDRAISING_MAIN if historical_fundraising else POSTVOTE_MAIN if historical_postvote else URGENT_HOME_MAIN if historical_urgent else NUMBERS_MOVED_LIVE if historical_numbers else ICONS1967_LIVE)
            or git('merge-base', 'origin/main', 'HEAD').strip() != LETTER_DATES_BASE):
        raise ValueError('icons1967 current origin or base mismatch')
    remote = subprocess.run(['git', '-C', str(ROOT), 'ls-remote', '--heads', 'origin', 'refs/heads/main', 'refs/heads/sandbox/home-hearings-resources'], capture_output=True, text=True, check=True, timeout=20).stdout.splitlines()
    if set(remote) != {(FUNDRAISING_MAIN if historical_fundraising else POSTVOTE_MAIN if historical_postvote else URGENT_HOME_MAIN if historical_urgent else NUMBERS_MOVED_LIVE if historical_numbers else ICONS1967_LIVE) + '\trefs/heads/main', (FUNDRAISING_HOSTED if historical_fundraising else REORDER_HOSTED if historical_reorder else CUT_HOSTED if historical_cut else POSTVOTE_HOSTED if historical_postvote else THUMBNAIL_HOSTED if historical_thumbnail else URGENT_HOME_HOSTED if historical_urgent else NUMBERS_MOVED_HOSTED if historical_numbers else ICONS1967_HOSTED) + '\trefs/heads/sandbox/home-hearings-resources'}:
        raise ValueError('icons1967 current remote refs changed')
    if (git('rev-parse', ICONS1967_CONTENT + '^{tree}').strip() != ICONS1967_TREE
            or git('rev-list', '--parents', '-n', '1', ICONS1967_CONTENT).split() != [ICONS1967_CONTENT, ICONS1967_HOSTED]
            or git('rev-list', '--parents', '-n', '1', head).split() != [head, ICONS1967_CONTENT]):
        raise ValueError('icons1967 content and checker require exact sole parents and tree')
    def changes(start, end):
        parts = git('diff', '--no-renames', '--name-status', '-z', start, end).split('\0')
        return list(zip(parts[0::2], parts[1::2]))
    content = {('M', ENROLLMENT_SCRIPT)}
    child = {('M', LETTER_DATES_CHECKER), ('A', ICONS1967_TEST)}
    if (set(changes(ICONS1967_HOSTED, ICONS1967_CONTENT)) != content or len(changes(ICONS1967_HOSTED, ICONS1967_CONTENT)) != 1
            or set(changes(ICONS1967_CONTENT, head)) != child or len(changes(ICONS1967_CONTENT, head)) != 2
            or set(changes(ICONS1967_HOSTED, head)) != content | child or len(changes(ICONS1967_HOSTED, head)) != 3):
        raise ValueError('icons1967 exact three-path inventory mismatch')
    changes(ICONS1967_LIVE, head)
    def blob(rev, name):
        return subprocess.run(['git', '-C', str(ROOT), 'show', f'{rev}:{name}'], check=True, capture_output=True).stdout
    before, after = blob(ICONS1967_HOSTED, ENROLLMENT_SCRIPT), blob(ICONS1967_CONTENT, ENROLLMENT_SCRIPT)
    if (hashlib.sha256(before).hexdigest() != ENROLLMENT_DEC11_HASHES[ENROLLMENT_SCRIPT]
            or hashlib.sha256(after).hexdigest() != ICONS1967_SCRIPT_DIGEST
            or not icons1967_script_matches(before, after)):
        raise ValueError('icons1967 requires the exact single script substitution')
    script = after.decode('utf-8')
    if re.search(r'\b(?:fetch|XMLHttpRequest|WebSocket|EventSource|sendBeacon|eval|Function|import|require)\s*\(|\b(?:document\.write|document\.cookie|location)\b|(?:https?:)?//|createElement\s*\(\s*[\'"]form', script, re.I):
        raise ValueError('icons1967 script contains unapproved network, form or dynamic execution')
    if not historical_numbers and (git('status', '--porcelain=v1', '-z', '--untracked-files=all')
            or git('ls-files', '--others', '--ignored', '--exclude-standard', '-z')
            or any(not item.startswith('H ') for item in git('ls-files', '-v', '-z').split('\0') if item)):
        raise ValueError('icons1967 preview requires clean checkout without ignored files or hidden index flags')
    approved = nov16_inventory(record, {ENROLLMENT_SCRIPT, LETTER_DATES_CHECKER, ICONS1967_TEST})
    tracked = []
    for entry in git('ls-tree', '-r', '-z', head).split('\0'):
        if not entry:
            continue
        metadata, name = entry.split('\t', 1)
        target = ROOT / name
        if (not metadata.startswith('100644 blob ') or (not historical_numbers and (any(p.is_symlink() for p in (target, *target.parents))
                or not target.is_file() or target.stat().st_mode & 0o111))):
            raise ValueError(f'{name}: tracked files must be regular non-executable files without symlinks')
        tracked.append((metadata.split()[2], name))
    result = subprocess.run(['git', '-C', str(ROOT), 'cat-file', '--batch'], input=''.join(oid + '\n' for oid, _ in tracked).encode('ascii'), capture_output=True, check=True)
    contents = BytesIO(result.stdout)
    script_uses = set()
    for oid, name in tracked:
        header = contents.readline().split()
        if len(header) != 3 or header[0] != oid.encode('ascii') or header[1] != b'blob' or not header[2].isdigit():
            raise ValueError(f'{name}: cannot read committed blob')
        data = contents.read(int(header[2]))
        if contents.read(1) != b'\n' or (not historical_numbers and (ROOT / name).read_bytes() != data):
            raise ValueError(f'{name}: tracked working bytes differ from committed blob')
        if name in approved and hashlib.sha256(data).hexdigest() != approved[name]:
            raise ValueError(f'{name}: record inventory digest mismatch')
        if name.endswith(('.html', '.md', '.liquid', '.markdown')) and b'enrollment-article.js' in data:
            script_uses.add(name)
    page = blob(head, ENROLLMENT_PAGE).decode('utf-8') if historical_numbers else (ROOT / ENROLLMENT_PAGE).read_text(encoding='utf-8')
    fm = parse_front_matter(split_front_matter(page)[0])
    if script_uses != {ENROLLMENT_PAGE} or page.count('enrollment-article.js') != 1 or fm.get('scripts') != ['enrollment-article.js']:
        raise ValueError('icons1967 script must load only on the approved English article')
    return True


def load_numbers_moved_preview(filename, digest, base, sandbox_url, historical_urgent=False, historical_thumbnail=False, historical_postvote=False, historical_cut=False, historical_reorder=False, historical_fundraising=False):
    if historical_thumbnail and not historical_urgent:
        raise ValueError('thumbnail history requires the independently verified urgent-home history')
    if historical_urgent and digest != URGENT_HOME_PREVIOUS_DIGEST:
        raise ValueError('historical Numbers Moved record pin mismatch')
    record = numbers_record(filename, digest)
    keys = {'version', 'purpose', 'sandbox_id', 'source', 'checkout', 'base_commit', 'hosted_commit',
            'candidate_commit', 'candidate_tree', 'head_commit', 'previous_record_sha256', 'files'}
    head = URGENT_HOME_HOSTED if historical_urgent else git('rev-parse', '--verify', 'HEAD^{commit}').strip()
    if (not isinstance(record, dict) or set(record) != keys or type(record['version']) is not int or record['version'] != 1
            or record['purpose'] != 'numbers-moved-preview' or record['sandbox_id'] != SITE_UPDATE_SANDBOX
            or not isinstance(record['source'], dict)
            or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != NUMBERS_MOVED_SOURCE
            or record['checkout'] != ('/home/german/fabian-workspaces/numbers-moved-corrected-preview-local' if historical_urgent else str(ROOT.resolve())) or base != 'origin/main'
            or record['base_commit'] != NUMBERS_MOVED_LIVE or record['hosted_commit'] != NUMBERS_MOVED_HOSTED
            or record['candidate_commit'] != NUMBERS_MOVED_CONTENT or record['candidate_tree'] != NUMBERS_MOVED_TREE
            or record['head_commit'] != head or record['previous_record_sha256'] != NUMBERS_MOVED_PREVIOUS_DIGEST
            or (not historical_urgent and git('branch', '--show-current').strip() != 'preview/numbers-moved-corrected-preview-local')):
        raise ValueError('Numbers Moved record identity, source, checkout or base mismatch')
    if sandbox_url:
        url = urlsplit(sandbox_url)
        if url.scheme != 'https' or url.netloc != 'forabrighterevanston.org' or url.path.rstrip('/') != '/sandbox/home-hearings-resources' or url.query or url.fragment:
            raise ValueError('Numbers Moved sandbox URL mismatch')
    if (git('remote', 'get-url', '--all', 'origin').splitlines() != ['git@github.com:germanespinosa/for-a-brighter-evanston.git']
            or git('remote', 'get-url', '--all', '--push', 'origin').splitlines() != ['git@github.com:germanespinosa/for-a-brighter-evanston.git']
            or git('rev-parse', '--verify', 'origin/main^{commit}').strip() != (FUNDRAISING_MAIN if historical_fundraising else POSTVOTE_MAIN if historical_postvote else URGENT_HOME_MAIN if historical_urgent else NUMBERS_MOVED_LIVE)
            or git('merge-base', 'origin/main', 'HEAD').strip() != LETTER_DATES_BASE):
        raise ValueError('Numbers Moved current origin or base mismatch')
    remote = subprocess.run(['git', '-C', str(ROOT), 'ls-remote', '--heads', 'origin', 'refs/heads/main', 'refs/heads/sandbox/home-hearings-resources'], capture_output=True, text=True, check=True, timeout=20).stdout.splitlines()
    if set(remote) != {(FUNDRAISING_MAIN if historical_fundraising else POSTVOTE_MAIN if historical_postvote else URGENT_HOME_MAIN if historical_urgent else NUMBERS_MOVED_LIVE) + '\trefs/heads/main', (FUNDRAISING_HOSTED if historical_fundraising else REORDER_HOSTED if historical_reorder else CUT_HOSTED if historical_cut else POSTVOTE_HOSTED if historical_postvote else THUMBNAIL_HOSTED if historical_thumbnail else URGENT_HOME_HOSTED if historical_urgent else NUMBERS_MOVED_HOSTED) + '\trefs/heads/sandbox/home-hearings-resources'}:
        raise ValueError('Numbers Moved current remote refs changed')
    if (git('rev-parse', NUMBERS_MOVED_CONTENT + '^{tree}').strip() != NUMBERS_MOVED_TREE
            or git('rev-list', '--parents', '-n', '1', NUMBERS_MOVED_CONTENT).split() != [NUMBERS_MOVED_CONTENT, NUMBERS_MOVED_HOSTED]
            or git('rev-list', '--parents', '-n', '1', head).split() != [head, NUMBERS_MOVED_CONTENT]):
        raise ValueError('Numbers Moved content and checker require exact sole parents and tree')
    def changes(start, end):
        parts = git('diff', '--no-renames', '--name-status', '-z', start, end).split('\0')
        return list(zip(parts[0::2], parts[1::2]))
    content = {('A', path) for path in NUMBERS_MOVED_HASHES}
    child = {('M', LETTER_DATES_CHECKER), ('A', NUMBERS_MOVED_TEST)}
    if (set(changes(NUMBERS_MOVED_HOSTED, NUMBERS_MOVED_CONTENT)) != content or len(changes(NUMBERS_MOVED_HOSTED, NUMBERS_MOVED_CONTENT)) != 8
            or set(changes(NUMBERS_MOVED_CONTENT, head)) != child or len(changes(NUMBERS_MOVED_CONTENT, head)) != 2
            or set(changes(NUMBERS_MOVED_HOSTED, head)) != content | child or len(changes(NUMBERS_MOVED_HOSTED, head)) != 10):
        raise ValueError('Numbers Moved exact ten-path inventory mismatch')
    changes(NUMBERS_MOVED_LIVE, head)  # ordinary report also compares real main and merge base
    if not historical_urgent and (git('status', '--porcelain=v1', '-z', '--untracked-files=all')
            or git('ls-files', '--others', '--ignored', '--exclude-standard', '-z')
            or any(not item.startswith('H ') for item in git('ls-files', '-v', '-z').split('\0') if item)):
        raise ValueError('Numbers Moved preview requires clean checkout without ignored files or hidden index flags')
    approved = nov16_inventory(record, set(NUMBERS_MOVED_HASHES) | {LETTER_DATES_CHECKER, NUMBERS_MOVED_TEST})
    tracked = []
    for entry in git('ls-tree', '-r', '-z', head).split('\0'):
        if not entry:
            continue
        metadata, name = entry.split('\t', 1)
        target = ROOT / name
        if (not metadata.startswith('100644 blob ') or (not historical_urgent and (any(p.is_symlink() for p in (target, *target.parents))
                or not target.is_file() or target.stat().st_mode & 0o111))):
            raise ValueError(f'{name}: tracked files must be regular non-executable files without symlinks')
        tracked.append((metadata.split()[2], name))
    result = subprocess.run(['git', '-C', str(ROOT), 'cat-file', '--batch'], input=''.join(oid + '\n' for oid, _ in tracked).encode('ascii'), capture_output=True, check=True)
    contents = BytesIO(result.stdout)
    css_uses = {lang: set() for lang in NUMBERS_MOVED_PAGES}
    for oid, name in tracked:
        header = contents.readline().split()
        if len(header) != 3 or header[0] != oid.encode('ascii') or header[1] != b'blob' or not header[2].isdigit():
            raise ValueError(f'{name}: cannot read committed blob')
        data = contents.read(int(header[2]))
        if contents.read(1) != b'\n' or (not historical_urgent and (ROOT / name).read_bytes() != data):
            raise ValueError(f'{name}: tracked working bytes differ from committed blob')
        if name in approved and hashlib.sha256(data).hexdigest() != approved[name]:
            raise ValueError(f'{name}: record inventory digest mismatch')
        if name in NUMBERS_MOVED_HASHES and hashlib.sha256(data).hexdigest() != NUMBERS_MOVED_HASHES[name]:
            raise ValueError(f'{name}: exact reviewed content digest mismatch')
        if name.endswith(('.html', '.md', '.liquid', '.markdown')):
            for lang, css in NUMBERS_MOVED_CSS.items():
                if Path(css).name.encode() in data:
                    css_uses[lang].add(name)
    def text_at_head(name):
        return subprocess.run(['git', '-C', str(ROOT), 'show', f'{head}:{name}'], check=True, capture_output=True).stdout.decode('utf-8') if historical_urgent else (ROOT / name).read_text(encoding='utf-8')
    for lang, name in NUMBERS_MOVED_PAGES.items():
        text = text_at_head(name)
        front, body = split_front_matter(text)
        fm = parse_front_matter(front)
        expected_alt = '/es/articulos/las-cifras-cambiaron/' if lang == 'en' else '/articles/the-numbers-moved/'
        if (css_uses[lang] != {name} or text.count(Path(NUMBERS_MOVED_CSS[lang]).name) != 1
                or fm.get('css') != Path(NUMBERS_MOVED_CSS[lang]).name or fm.get('scripts') not in (None, [])
                or fm.get('lang') != lang or fm.get('alt_url') != expected_alt
                or fm.get('share_image') != f'/assets/img/numbers-moved/share-{lang}.png'
                or ('DRAFT' if lang == 'en' else 'BORRADOR') not in fm.get('share_title', '')
                or body.count('class="numbers-moved-article"') != 1):
            raise ValueError(f'{name}: page scope, language, metadata or script mismatch')
        if numbers_moved_corrected_source_problem(text, lang) or any(rx.search(body) for rx, _ in UNSAFE):
            raise ValueError(f'{name}: source text, anchors or generic HTML safety mismatch')
        if body.count('height:calc((100% - 50px) * 0.545)') != 1 or body.count('height:calc((100% - 50px) * 0.87)') != 1:
            raise ValueError(f'{name}: approved chart scale mismatch')
        thumbnail = f"{{{{ '/assets/img/numbers-moved/thumbnail-{lang}.jpg' | relative_url }}}}"
        if body.count(thumbnail) != 1:
            raise ValueError(f'{name}: exact source thumbnail link mismatch')
        css = text_at_head(NUMBERS_MOVED_CSS[lang])
        problem = scoped_css_problem(css, '.numbers-moved-article')
        if problem or re.search(r'\burl\s*\(', css, re.I) or '.numbers-moved-article .rcol i{flex-shrink:0}' not in css:
            raise ValueError(f'{NUMBERS_MOVED_CSS[lang]}: {problem or "URL or chart scope mismatch"}')
    return True


def load_urgent_home_preview(filename, digest, base, sandbox_url, historical_thumbnail=False, historical_postvote=False, historical_cut=False, historical_reorder=False, historical_fundraising=False):
    if historical_thumbnail and digest != THUMBNAIL_PREVIOUS_DIGEST:
        raise ValueError('historical urgent-home record pin mismatch')
    record = numbers_record(filename, digest)
    keys = {'version', 'purpose', 'sandbox_id', 'source', 'checkout', 'base_commit', 'hosted_commit',
            'candidate_commit', 'candidate_tree', 'head_commit', 'previous_record_sha256', 'files'}
    head = THUMBNAIL_HOSTED if historical_thumbnail else git('rev-parse', '--verify', 'HEAD^{commit}').strip()
    if (not isinstance(record, dict) or set(record) != keys or type(record['version']) is not int or record['version'] != 1
            or record['purpose'] != 'urgent-home-preview' or record['sandbox_id'] != SITE_UPDATE_SANDBOX
            or not isinstance(record['source'], dict)
            or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != URGENT_HOME_SOURCE
            or record['checkout'] != ('/home/german/fabian-workspaces/urgent-home-preview-local' if historical_thumbnail else str(ROOT.resolve())) or base != 'origin/main'
            or record['base_commit'] != URGENT_HOME_MAIN or record['hosted_commit'] != URGENT_HOME_HOSTED
            or record['candidate_commit'] != URGENT_HOME_CONTENT or record['candidate_tree'] != URGENT_HOME_TREE
            or record['head_commit'] != head or record['previous_record_sha256'] != URGENT_HOME_PREVIOUS_DIGEST
            or (not historical_thumbnail and git('branch', '--show-current').strip() != 'preview/urgent-home-preview-local')):
        raise ValueError('urgent-home record identity, source, checkout or base mismatch')
    if sandbox_url:
        url = urlsplit(sandbox_url)
        if url.scheme != 'https' or url.netloc != 'forabrighterevanston.org' or url.path.rstrip('/') != '/sandbox/home-hearings-resources' or url.query or url.fragment:
            raise ValueError('urgent-home sandbox URL mismatch')
    if (git('remote', 'get-url', '--all', 'origin').splitlines() != ['git@github.com:germanespinosa/for-a-brighter-evanston.git']
            or git('remote', 'get-url', '--all', '--push', 'origin').splitlines() != ['git@github.com:germanespinosa/for-a-brighter-evanston.git']
            or git('rev-parse', '--verify', 'origin/main^{commit}').strip() != (FUNDRAISING_MAIN if historical_fundraising else POSTVOTE_MAIN if historical_postvote else URGENT_HOME_MAIN)
            or git('merge-base', 'origin/main', 'HEAD').strip() != LETTER_DATES_BASE):
        raise ValueError('urgent-home current origin or base mismatch')
    remote = subprocess.run(['git', '-C', str(ROOT), 'ls-remote', '--heads', 'origin', 'refs/heads/main', 'refs/heads/sandbox/home-hearings-resources'], capture_output=True, text=True, check=True, timeout=20).stdout.splitlines()
    if set(remote) != {(FUNDRAISING_MAIN if historical_fundraising else POSTVOTE_MAIN if historical_postvote else URGENT_HOME_MAIN) + '\trefs/heads/main', (FUNDRAISING_HOSTED if historical_fundraising else REORDER_HOSTED if historical_reorder else CUT_HOSTED if historical_cut else POSTVOTE_HOSTED if historical_postvote else THUMBNAIL_HOSTED if historical_thumbnail else URGENT_HOME_HOSTED) + '\trefs/heads/sandbox/home-hearings-resources'}:
        raise ValueError('urgent-home current remote refs changed')
    if (git('rev-parse', URGENT_HOME_CONTENT + '^{tree}').strip() != URGENT_HOME_TREE
            or git('rev-list', '--parents', '-n', '1', URGENT_HOME_CONTENT).split() != [URGENT_HOME_CONTENT, URGENT_HOME_HOSTED]
            or git('rev-list', '--parents', '-n', '1', head).split() != [head, URGENT_HOME_CONTENT]):
        raise ValueError('urgent-home content and checker require exact sole parents and tree')
    def changes(start, end):
        parts = git('diff', '--no-renames', '--name-status', '-z', start, end).split('\0')
        return list(zip(parts[0::2], parts[1::2]))
    content = {('M', URGENT_HOME_PATH)}
    child = {('M', LETTER_DATES_CHECKER), ('A', URGENT_HOME_TEST)}
    if (set(changes(URGENT_HOME_HOSTED, URGENT_HOME_CONTENT)) != content or len(changes(URGENT_HOME_HOSTED, URGENT_HOME_CONTENT)) != 1
            or set(changes(URGENT_HOME_CONTENT, head)) != child or len(changes(URGENT_HOME_CONTENT, head)) != 2
            or set(changes(URGENT_HOME_HOSTED, head)) != content | child or len(changes(URGENT_HOME_HOSTED, head)) != 3):
        raise ValueError('urgent-home exact three-path inventory mismatch')
    changes(URGENT_HOME_MAIN, head)  # inspect separately; main-only flyer files are not sandbox deletions
    if not historical_thumbnail and (git('status', '--porcelain=v1', '-z', '--untracked-files=all')
            or git('ls-files', '--others', '--ignored', '--exclude-standard', '-z')
            or any(not item.startswith('H ') for item in git('ls-files', '-v', '-z').split('\0') if item)):
        raise ValueError('urgent-home requires clean checkout without ignored files or hidden index flags')
    approved = nov16_inventory(record, {URGENT_HOME_PATH, LETTER_DATES_CHECKER, URGENT_HOME_TEST})
    tracked = []
    for entry in git('ls-tree', '-r', '-z', head).split('\0'):
        if not entry:
            continue
        metadata, name = entry.split('\t', 1)
        target = ROOT / name
        if (not metadata.startswith('100644 blob ') or (not historical_thumbnail and (any(p.is_symlink() for p in (target, *target.parents))
                or not target.is_file() or target.stat().st_mode & 0o111))):
            raise ValueError(f'{name}: tracked files must be regular non-executable files without symlinks')
        tracked.append((metadata.split()[2], name))
    result = subprocess.run(['git', '-C', str(ROOT), 'cat-file', '--batch'], input=''.join(oid + '\n' for oid, _ in tracked).encode('ascii'), capture_output=True, check=True)
    contents = BytesIO(result.stdout)
    for oid, name in tracked:
        header = contents.readline().split()
        if len(header) != 3 or header[0] != oid.encode('ascii') or header[1] != b'blob' or not header[2].isdigit():
            raise ValueError(f'{name}: cannot read committed blob')
        data = contents.read(int(header[2]))
        if contents.read(1) != b'\n' or (not historical_thumbnail and (ROOT / name).read_bytes() != data):
            raise ValueError(f'{name}: tracked working bytes differ from committed blob')
        if name in approved and hashlib.sha256(data).hexdigest() != approved[name]:
            raise ValueError(f'{name}: record inventory digest mismatch')
    home = subprocess.run(['git', '-C', str(ROOT), 'show', f'{head}:{URGENT_HOME_PATH}'], check=True, capture_output=True).stdout if historical_thumbnail else (ROOT / URGENT_HOME_PATH).read_bytes()
    if hashlib.sha256(home).hexdigest() != URGENT_HOME_SHA256:
        raise ValueError('urgent-home exact reviewed template digest mismatch')
    for marker, expected_count in (('The district’s projections have changed. Before a closure vote, compare the current scenarios—including keeping both schools open.', 2),
                   ('Las proyecciones del Distrito han cambiado. Antes de votar sobre los cierres, comparemos los escenarios actuales, incluido mantener abiertas ambas escuelas.', 2),
                   ('https://forabrighterevanston.org/resources/#vote-flyer', 1), ('https://forabrighterevanston.org/es/recursos/#vote-flyer', 1),
                   ('https://forabrighterevanston.org/es/escriba-a-la-junta-issue/', 2)):
        if home.count(marker.encode()) != expected_count:
            raise ValueError(f'urgent-home required localized content or link missing: {marker}')
    if any(s in home for s in (b'FY33', b'FY34')):
        raise ValueError('urgent-home stale FY33/FY34 claim remains')
    news = subprocess.run(['git', '-C', str(ROOT), 'show', f'{URGENT_HOME_MAIN}:data/news.json'], check=True, capture_output=True).stdout
    if hashlib.sha256(news).hexdigest() != URGENT_HOME_NEWS:
        raise ValueError('urgent-home live news overlay digest mismatch')
    return True


POSTVOTE_MAIN = '0ce0a52d7d5e2c015a6a56fb3a22da0ca30ab53c'
POSTVOTE_HOSTED = 'bd464c85b8e879e8f14ea11d1868acd60b337ad4'
POSTVOTE_CONTENT = '4318580f02d414e00cd54dece131571d722469ff'
POSTVOTE_TREE = '18ac03d3a28efdc967a5cc189afd2bb4ea76302a'
POSTVOTE_TEST = 'scripts/tests/test_postvote_preview.py'
POSTVOTE_SOURCE = 'd7ce43f526dcc0b086861e22aeb6f00b930d881338537ea14fb27ac33419c9f4'
POSTVOTE_CONTENT_HASHES = {
    '_includes/alert-bar.html': 'cbb8ba2b11385a96fe2bbad553e7f2d12df4e1e9c9e5f65f21eec3cee014b43e',
    '_includes/header.html': '968769882b9b8f10765159db383db5a32a2f407cb2946aa5d29379727f39f31b',
    '_includes/home-598.html': 'c2aa98fb8213d3b5136e1814cae9f38fa9126adcb792dbe8014b01ae750f7ec3',
    '_includes/pages/home.html': '879563509f685fad1fd65a965634b91187e515da4b96af43963d0dbf779c5842',
    'index.html': 'b518b0461bcd94aa41604c1a41904ded789051cb86cd479aa9daa51f5a2e3e47',
    'es/index.html': '820465a3cf8b79610f8fe848f60ef158dd2554e11089e404e5a4d92b2e979928',
}
POSTVOTE_PREVIOUS = (
    '465f5f2fb04db55aa504dabac18f5a76512130c155c1ab876422baa8e1525cc9',
    '627a0b1e728a709d271a3c0585689e95c0b4e5af349493cdb538cc447e1a5664',
    'be8d9852e6538ce6e393b2f5bdbd093705f24d6aeabb15655242f6e1a59b73f4',
    'c5202d382f998836c2d00cfe8e0c36d306b9d2de15df3cef3662ad49f3c5bcfb',
    '9f0b37464686f19130edbf763f0719fce2481ce34e82bf408e8d5f0ec137f8f3',
    '35d08e1b2083d1439df62dc9a89bda448227cbdc64e9446045d4d657535071a0',
    '9a19d20ce68cf20e27e0454ada918061f414fffc288ad70bf81ecb0593a0721a',
    '9c8da8a6ade9fc4023eed7580ab050a67caeae0d766dfa0cbea16ffe08caf1cc',
    '16f3d2b61a9d5e40dfb0a5b97ec77f80556885fb867c1ae30b60964c0551f915',
    'b80cbf9d9d072723f83752cddb9b304eb25d3ed5fa1e98f36a7ad8604cf5ec92',
    '4db2d10928e0e6aee51fd23fd7d2f4686c8f1294a03f1409c74327ea8e1e9ed3',
    'd20929aecc735864ce62ed684fb5aee183b4c7da21db08a760e6619d412289bf',
    '902c3c5240445a650ef399be68ad9d832e1994cc165a164a1ced3bc47910f7ef',
    '8c8400b5ab870c63e1e1de0c1b6e86423a9388e0e31602bd97f0c87d34a3bb7d',
    'ea8d0f55f650420f9e1aa4ad0f088963a447364578ce91eb88a455a8ceb7aa2e',
    '7620132bf0387fb25051e5d83072f4b9be0003a74f647ea4381595c09a3f3124',
    '70fc9586b1a9c2cc04f88007fd8d665dcadfffd75e8851638d832193b67bb0a0',
    'b6699fd50500c321a834ce254cac56c29f10d3894489e65c37de254d5206d78a',
    '4a1c5dd63139ba40ca13485a1ddeb7f5a1c7efb02a20363ac8aab8590a4ba9d8',
    '5b0158f6a082e57d2ced103b9a294c2eb628b80508fbad10e0a7e20bc7407636',
    '8ca69da0ff4d95c8c0256d844f66e4d74ae00f328aad8993f95d8acb61d08948',
    '9b6688680d3c8018ea4d7ef5c7cbf3777572365b0ebd50cfb94203065fb42448',
    '51c349509598a7d27c6a13521e4d15905b9a3f5513842e947f2cd18e3183421f',
    'c71c4e30192e5fd0b14e9b973a7f04723128a71c293b50e22bab86d00b974310',
)


CUT_HOSTED = '5de4fed0da16344859d8062f12b2363b0ccdf856'
CUT_CONTENT = '1831ca38a194069b0da9da7b3c8d13efc983de31'
CUT_TREE = 'fc43c4d189826993eac652fc9cfcd316b75553be'
CUT_HOME = '_includes/pages/home.html'
CUT_HOME_SHA256 = '199b8a5cc9401adff3be0e9eda4f657247f59534d8a69df95375e681cec1db5c'
CUT_BLOCK_SHA256 = '00531d9eec628dcff2ed0b6426377361d1febef40aec1986dd2ef24cc4babf4c'
CUT_PREVIOUS_DIGEST = '292e0600b51374bd6fd1331856e96e20424f3aaf58ac393917bd8669c91cbe42'
CUT_SOURCE = '250933ad671f8bc8b0d5899a5b17fb3d640b0b4774e9375b0da965ea4505011c'
CUT_TEST = 'scripts/tests/test_postvote_cut_preview.py'


REORDER_HOSTED = 'd9ed54f4f1c01dbd6fb1eb852181eb9878b952c7'
REORDER_CONTENT = '598ea77a46d4c80aa2e9959c9899427a50446caa'
REORDER_TREE = 'f7887f2f0a006bcc50a027c122e01611993ed8b1'
REORDER_HOME_SHA256 = '1dec51ebdf2fa23534253b748d8f9e3cb6f0b0720e014bfcba62d0c229378253'
REORDER_BLOCK_SHA256 = '437f6733215b55825da3fef68ff842fa2a8b5a5a2f96c01057cb04040654cf4d'
REORDER_PREVIOUS_DIGEST = '3739d9175f18b29485df63746c3ef738d1f20d6db6acbbb475b9e4de72f42fda'
REORDER_SOURCE = '6c24cca3358f399fdf72f169bbf3ff711ac954be7ec6ebe42b2c3302f41f30b0'
REORDER_TEST = 'scripts/tests/test_postvote_reorder_preview.py'


FUNDRAISING_MAIN = 'be0e2d2271db24393a670cb02050e3ced1633cd6'
FUNDRAISING_HOSTED = 'fcffcdc93496022e9109128bc446ffa2e71b59e9'
FUNDRAISING_CONTENT = '83caa2197461e2043da80a2a720ca6f2740b01fc'
FUNDRAISING_TREE = '171d0854229afd6fc9ee81b4a65da3396d0e667c'
FUNDRAISING_DOCX = 'assets/files/fundraising-transparency-review.docx'
FUNDRAISING_DOCX_SHA256 = '7be66e3115d1b1e3e63834249ae6cf056c72f1b4a2812f36aaaca7f7de57b7a7'
FUNDRAISING_PREVIOUS_DIGEST = '308933544795bae29f1bdbf7b63527224335acc036d1fa98ddbb65351d150af1'
FUNDRAISING_SOURCE = '2b1b5148a305b6331688e15fa62231f7bb47b17c1c967b22f9fe44ca8915f335'
FUNDRAISING_TEST = 'scripts/tests/test_fundraising_preview.py'
FUNDRAISING_CONTENT_HASHES = {
    'home/voter-poll/index.html': '0bdf67b28069be2bc5e8e91c119aeec98ddde7d63e907724842d7a7d05f08aa9',
    'es/encuesta/index.html': '3554a260ac4ae1be1df4545f56fce7aeb07aff0fc45d51a1dc51e4636f459b89',
    FUNDRAISING_DOCX: FUNDRAISING_DOCX_SHA256,
}


def load_postvote_preview(filename, digest, base, sandbox_url, prior_records=None, historical_cut=False, historical_reorder=False, historical_fundraising=False):
    """Validate the exact new candidate before enabling historical evaluation."""
    if historical_cut and digest != CUT_PREVIOUS_DIGEST:
        raise ValueError('historical post-vote record pin mismatch')
    record = numbers_record(filename, digest)
    keys = {'version', 'purpose', 'sandbox_id', 'source', 'checkout', 'base_commit',
            'hosted_commit', 'candidate_commit', 'candidate_tree', 'head_commit',
            'previous_record_sha256', 'previous_records', 'files'}
    head = CUT_HOSTED if historical_cut else git('rev-parse', '--verify', 'HEAD^{commit}').strip()
    if (not isinstance(record, dict) or set(record) != keys or type(record['version']) is not int or record['version'] != 1
            or record['purpose'] != 'postvote-home-preview' or record['sandbox_id'] != SITE_UPDATE_SANDBOX
            or record['checkout'] != ('/home/german/fabian-workspaces/post-vote-hosted-preview-local' if historical_cut else str(ROOT.resolve())) or base != 'origin/main'
            or record['base_commit'] != POSTVOTE_MAIN or record['hosted_commit'] != POSTVOTE_HOSTED
            or record['candidate_commit'] != POSTVOTE_CONTENT or record['candidate_tree'] != POSTVOTE_TREE
            or record['head_commit'] != head or record['previous_record_sha256'] != POSTVOTE_PREVIOUS[-1]
            or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != POSTVOTE_SOURCE):
        raise ValueError('post-vote identity, source, checkout, candidate or base mismatch')
    if sandbox_url:
        url = urlsplit(sandbox_url)
        if url.scheme != 'https' or url.netloc != 'forabrighterevanston.org' or url.path.rstrip('/') != '/sandbox/home-hearings-resources' or url.query or url.fragment:
            raise ValueError('post-vote sandbox URL mismatch')
    if (git('remote', 'get-url', '--all', 'origin').splitlines() != ['git@github.com:germanespinosa/for-a-brighter-evanston.git']
            or git('remote', 'get-url', '--all', '--push', 'origin').splitlines() != ['git@github.com:germanespinosa/for-a-brighter-evanston.git']
            or git('rev-parse', '--verify', 'origin/main^{commit}').strip() != (FUNDRAISING_MAIN if historical_fundraising else POSTVOTE_MAIN)
            or git('merge-base', 'origin/main', 'HEAD').strip() != LETTER_DATES_BASE):
        raise ValueError('post-vote current origin or base mismatch')
    remote = subprocess.run(['git', '-C', str(ROOT), 'ls-remote', '--heads', 'origin', 'refs/heads/main', 'refs/heads/sandbox/home-hearings-resources'], capture_output=True, text=True, check=True, timeout=20).stdout.splitlines()
    if set(remote) != {(FUNDRAISING_MAIN if historical_fundraising else POSTVOTE_MAIN) + '\trefs/heads/main', (FUNDRAISING_HOSTED if historical_fundraising else REORDER_HOSTED if historical_reorder else CUT_HOSTED if historical_cut else POSTVOTE_HOSTED) + '\trefs/heads/sandbox/home-hearings-resources'}:
        raise ValueError('post-vote current remote refs changed')
    if (git('rev-parse', POSTVOTE_CONTENT + '^{tree}').strip() != POSTVOTE_TREE
            or git('rev-list', '--parents', '-n', '1', POSTVOTE_CONTENT).split() != [POSTVOTE_CONTENT, POSTVOTE_HOSTED]
            or git('rev-list', '--parents', '-n', '1', head).split() != [head, POSTVOTE_CONTENT]):
        raise ValueError('post-vote exact sole-parent ancestry or tree mismatch')
    def changes(start, end):
        parts = git('diff', '--no-renames', '--name-status', '-z', start, end).split('\0')
        return list(zip(parts[0::2], parts[1::2]))
    content = {('M', name) for name in POSTVOTE_CONTENT_HASHES}
    maintenance = {('M', LETTER_DATES_CHECKER), ('A', POSTVOTE_TEST)}
    if (set(changes(POSTVOTE_HOSTED, POSTVOTE_CONTENT)) != content or len(changes(POSTVOTE_HOSTED, POSTVOTE_CONTENT)) != len(content)
            or set(changes(POSTVOTE_CONTENT, head)) != maintenance or len(changes(POSTVOTE_CONTENT, head)) != len(maintenance)):
        raise ValueError('post-vote exact content or maintenance inventory mismatch')
    if not historical_cut and (git('status', '--porcelain=v1', '-z', '--untracked-files=all')
            or git('ls-files', '--others', '--ignored', '--exclude-standard', '-z')
            or any(not entry.startswith('H ') for entry in git('ls-files', '-v', '-z').split('\0') if entry)):
        raise ValueError('post-vote requires clean checkout without ignored files or hidden index flags')
    approved = nov16_inventory(record, set(POSTVOTE_CONTENT_HASHES) | {LETTER_DATES_CHECKER, POSTVOTE_TEST})
    if any(approved[name] != value for name, value in POSTVOTE_CONTENT_HASHES.items()):
        raise ValueError('post-vote reviewed content digest mismatch')
    tracked = []
    for entry in git('ls-tree', '-r', '-z', head).split('\0'):
        if not entry:
            continue
        metadata, name = entry.split('\t', 1)
        target = ROOT / name
        if (not metadata.startswith('100644 blob ') or (not historical_cut and (any(p.is_symlink() for p in (target, *target.parents))
                or not target.is_file() or target.stat().st_mode & 0o111))):
            raise ValueError(f'{name}: tracked files must be regular non-executable files without symlinks')
        tracked.append((metadata.split()[2], name))
    index = {}
    for entry in ([] if historical_cut else git('ls-files', '--stage', '-z').split('\0')):
        if not entry:
            continue
        metadata, name = entry.split('\t', 1)
        parts = metadata.split()
        if len(parts) != 3 or parts[0] != '100644' or parts[2] != '0' or name in index:
            raise ValueError(f'{name}: invalid index mode or stage')
        index[name] = parts[1]
    if not historical_cut and index != {name: oid for oid, name in tracked}:
        raise ValueError('post-vote index differs from committed tree')
    result = subprocess.run(['git', '-C', str(ROOT), 'cat-file', '--batch'], input=''.join(oid + '\n' for oid, _ in tracked).encode('ascii'), capture_output=True, check=True)
    contents = BytesIO(result.stdout)
    for oid, name in tracked:
        header = contents.readline().split()
        if len(header) != 3 or header[0] != oid.encode('ascii') or header[1] != b'blob' or not header[2].isdigit():
            raise ValueError(f'{name}: cannot read committed blob')
        data = contents.read(int(header[2]))
        if contents.read(1) != b'\n' or (not historical_cut and (ROOT / name).read_bytes() != data):
            raise ValueError(f'{name}: tracked working bytes differ from committed blob')
        if name in approved and hashlib.sha256(data).hexdigest() != approved[name]:
            raise ValueError(f'{name}: post-vote record inventory digest mismatch')
    if not isinstance(prior_records, list) or len(prior_records) != len(POSTVOTE_PREVIOUS):
        raise ValueError('all 24 original history records are required')
    if record['previous_records'] != [{'path': p, 'sha256': h} for p, h in prior_records]:
        raise ValueError('post-vote prior record paths or digests mismatch')
    for (path, expected), pinned in zip(prior_records, POSTVOTE_PREVIOUS):
        if expected != pinned:
            raise ValueError('post-vote original record digest pin mismatch')
        historical = numbers_record(path, expected)
        revision = historical['head_commit']
        files = historical['files']
        if not isinstance(files, list):
            raise ValueError('historical record inventory must be a list')
        for item in files:
            name = item['path']
            if not git('ls-tree', revision, '--', name).startswith('100644 blob '):
                raise ValueError(f'{name}: historical file mode mismatch')
            data = subprocess.run(['git', '-C', str(ROOT), 'show', f'{revision}:{name}'], check=True, capture_output=True).stdout
            if hashlib.sha256(data).hexdigest() != item['sha256']:
                raise ValueError(f'{name}: historical blob digest mismatch')
    return True


def load_postvote_cut_preview(filename, digest, base, sandbox_url, previous_file, previous_digest, prior_records, historical_reorder=False, historical_fundraising=False):
    """Bind the single approved deletion and the complete prior preview chain."""
    if historical_reorder and digest != REORDER_PREVIOUS_DIGEST:
        raise ValueError('historical background cut record pin mismatch')
    record = numbers_record(filename, digest)
    keys = {'version', 'purpose', 'sandbox_id', 'source', 'checkout', 'base_commit',
            'hosted_commit', 'candidate_commit', 'candidate_tree', 'head_commit', 'head_tree',
            'previous_record_sha256', 'previous_records', 'content_changes', 'maintenance_changes', 'files'}
    head = REORDER_HOSTED if historical_reorder else git('rev-parse', '--verify', 'HEAD^{commit}').strip()
    if (not isinstance(record, dict) or set(record) != keys or type(record['version']) is not int or record['version'] != 1
            or record['purpose'] != 'postvote-background-cut-preview' or record['sandbox_id'] != SITE_UPDATE_SANDBOX
            or record['checkout'] != ('/home/german/fabian-workspaces/post-vote-cut-background-preview-local' if historical_reorder else str(ROOT.resolve())) or base != 'origin/main'
            or record['base_commit'] != POSTVOTE_MAIN or record['hosted_commit'] != CUT_HOSTED
            or record['candidate_commit'] != CUT_CONTENT or record['candidate_tree'] != CUT_TREE
            or record['head_commit'] != head or record['head_tree'] != git('rev-parse', head + '^{tree}').strip()
            or record['previous_record_sha256'] != CUT_PREVIOUS_DIGEST
            or previous_digest != CUT_PREVIOUS_DIGEST
            or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != CUT_SOURCE):
        raise ValueError('cut preview identity, source, checkout, candidate or base mismatch')
    source_image = record['source']['screenshot']
    evidence = Path(source_image['path']).absolute()
    if any(p.is_symlink() for p in (evidence, *evidence.parents)) or evidence.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError('cut screenshot evidence must be private and outside the checkout without symlinks')
    fd = os.open(evidence, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_size != source_image['bytes'] or hashlib.sha256(stream.read()).hexdigest() != source_image['sha256']):
            raise ValueError('cut screenshot private evidence mismatch')
    url = urlsplit(sandbox_url or '')
    if (url.scheme != 'https' or url.netloc != 'forabrighterevanston.org'
            or url.path.rstrip('/') != '/sandbox/home-hearings-resources' or url.query or url.fragment):
        raise ValueError('cut preview requires the exact hosted sandbox URL')
    if (git('remote', 'get-url', '--all', 'origin').splitlines() != ['git@github.com:germanespinosa/for-a-brighter-evanston.git']
            or git('remote', 'get-url', '--all', '--push', 'origin').splitlines() != ['git@github.com:germanespinosa/for-a-brighter-evanston.git']
            or git('rev-parse', '--verify', 'origin/main^{commit}').strip() != (FUNDRAISING_MAIN if historical_fundraising else POSTVOTE_MAIN)
            or git('merge-base', 'origin/main', 'HEAD').strip() != LETTER_DATES_BASE):
        raise ValueError('cut preview current origin or base mismatch')
    remote = subprocess.run(['git', '-C', str(ROOT), 'ls-remote', '--heads', 'origin', 'refs/heads/main', 'refs/heads/sandbox/home-hearings-resources'], capture_output=True, text=True, check=True, timeout=20).stdout.splitlines()
    if set(remote) != {(FUNDRAISING_MAIN if historical_fundraising else POSTVOTE_MAIN) + '\trefs/heads/main', (FUNDRAISING_HOSTED if historical_fundraising else REORDER_HOSTED if historical_reorder else CUT_HOSTED) + '\trefs/heads/sandbox/home-hearings-resources'}:
        raise ValueError('cut preview current remote refs changed')
    if (git('rev-parse', CUT_CONTENT + '^{tree}').strip() != CUT_TREE
            or git('rev-list', '--parents', '-n', '1', CUT_CONTENT).split() != [CUT_CONTENT, CUT_HOSTED]
            or git('rev-list', '--parents', '-n', '1', head).split() != [head, CUT_CONTENT]):
        raise ValueError('cut preview exact sole-parent ancestry or tree mismatch')
    def changes(start, end):
        parts = git('diff', '--no-renames', '--name-status', '-z', start, end).split('\0')
        return list(zip(parts[0::2], parts[1::2]))
    if (changes(CUT_HOSTED, CUT_CONTENT) != [('M', CUT_HOME)]
            or set(changes(CUT_CONTENT, head)) != {('M', LETTER_DATES_CHECKER), ('A', CUT_TEST)}
            or len(changes(CUT_CONTENT, head)) != 2):
        raise ValueError('cut preview exact content or checker/test inventory mismatch')
    old = subprocess.run(['git', '-C', str(ROOT), 'show', f'{CUT_HOSTED}:{CUT_HOME}'], check=True, capture_output=True).stdout
    new = subprocess.run(['git', '-C', str(ROOT), 'show', f'{CUT_CONTENT}:{CUT_HOME}'], check=True, capture_output=True).stdout
    marker = b'<section class="cx-section--navy" aria-labelledby="home-action-title">\n'
    if old.count(marker) != 1:
        raise ValueError('cut preview original section marker mismatch')
    start = old.index(marker)
    try:
        end = old.index(b'</section>\n\n', start) + len(b'</section>\n\n')
    except ValueError as error:
        raise ValueError('cut preview original section terminator mismatch') from error
    if (hashlib.sha256(old[start:end]).hexdigest() != CUT_BLOCK_SHA256 or old[:start] + old[end:] != new
            or hashlib.sha256(new).hexdigest() != CUT_HOME_SHA256):
        raise ValueError('cut preview must be the exact approved pure deletion')
    if not historical_reorder and (git('status', '--porcelain=v1', '-z', '--untracked-files=all')
            or git('ls-files', '--others', '--ignored', '--exclude-standard', '-z')
            or any(not entry.startswith('H ') for entry in git('ls-files', '-v', '-z').split('\0') if entry)):
        raise ValueError('cut preview requires clean checkout without ignored files or hidden index flags')
    approved = nov16_inventory(record, {CUT_HOME, LETTER_DATES_CHECKER, CUT_TEST})
    if approved[CUT_HOME] != CUT_HOME_SHA256:
        raise ValueError('cut preview reviewed homepage digest mismatch')
    if (record['content_changes'] != [{'path': CUT_HOME, 'status': 'M', 'mode': '100644', 'sha256': approved[CUT_HOME]}]
            or record['maintenance_changes'] != [
                {'path': LETTER_DATES_CHECKER, 'status': 'M', 'mode': '100644', 'sha256': approved[LETTER_DATES_CHECKER]},
                {'path': CUT_TEST, 'status': 'A', 'mode': '100644', 'sha256': approved[CUT_TEST]}]):
        raise ValueError('cut preview record path, status, mode or digest inventory mismatch')
    tracked = []
    for entry in git('ls-tree', '-r', '-z', head).split('\0'):
        if not entry:
            continue
        metadata, name = entry.split('\t', 1)
        target = ROOT / name
        if (not metadata.startswith('100644 blob ') or (not historical_reorder and (any(p.is_symlink() for p in (target, *target.parents))
                or not target.is_file() or target.stat().st_mode & 0o111))):
            raise ValueError(f'{name}: tracked files must be regular non-executable files without symlinks')
        tracked.append((metadata.split()[2], name))
    index = {}
    for entry in ([] if historical_reorder else git('ls-files', '--stage', '-z').split('\0')):
        if not entry:
            continue
        metadata, name = entry.split('\t', 1)
        parts = metadata.split()
        if len(parts) != 3 or parts[0] != '100644' or parts[2] != '0' or name in index:
            raise ValueError(f'{name}: invalid index mode or stage')
        index[name] = parts[1]
    if not historical_reorder and index != {name: oid for oid, name in tracked}:
        raise ValueError('cut preview index differs from committed tree')
    result = subprocess.run(['git', '-C', str(ROOT), 'cat-file', '--batch'], input=''.join(oid + '\n' for oid, _ in tracked).encode('ascii'), capture_output=True, check=True)
    contents = BytesIO(result.stdout)
    for oid, name in tracked:
        header = contents.readline().split()
        if len(header) != 3 or header[0] != oid.encode('ascii') or header[1] != b'blob' or not header[2].isdigit():
            raise ValueError(f'{name}: cannot read committed blob')
        data = contents.read(int(header[2]))
        if contents.read(1) != b'\n' or (not historical_reorder and (ROOT / name).read_bytes() != data):
            raise ValueError(f'{name}: tracked working bytes differ from committed blob')
        if name in approved and hashlib.sha256(data).hexdigest() != approved[name]:
            raise ValueError(f'{name}: cut record inventory digest mismatch')
    if not isinstance(prior_records, list) or len(prior_records) != 24:
        raise ValueError('cut preview requires all 24 earlier records')
    if record['previous_records'] != [{'path': p, 'sha256': h} for p, h in prior_records + [(previous_file, previous_digest)]]:
        raise ValueError('cut preview prior record paths or digests mismatch')
    if not load_postvote_preview(previous_file, previous_digest, base, sandbox_url, prior_records, historical_cut=True, historical_reorder=historical_reorder, historical_fundraising=historical_fundraising):
        raise ValueError('cut preview historical post-vote validation failed')
    return True


def load_postvote_reorder_preview(filename, digest, base, sandbox_url, cut_file, cut_digest, post_file, post_digest, prior_records, historical_fundraising=False):
    """Bind the exact bilingual signup move and all original history."""
    if historical_fundraising and digest != FUNDRAISING_PREVIOUS_DIGEST:
        raise ValueError('historical signup reorder record pin mismatch')
    record = numbers_record(filename, digest)
    keys = {'version', 'purpose', 'sandbox_id', 'source', 'checkout', 'base_commit',
            'hosted_commit', 'candidate_commit', 'candidate_tree', 'head_commit', 'head_tree',
            'previous_record_sha256', 'previous_records', 'content_changes', 'maintenance_changes', 'files'}
    head = FUNDRAISING_HOSTED if historical_fundraising else git('rev-parse', '--verify', 'HEAD^{commit}').strip()
    if (not isinstance(record, dict) or set(record) != keys or type(record['version']) is not int or record['version'] != 1
            or record['purpose'] != 'postvote-signup-reorder-preview' or record['sandbox_id'] != SITE_UPDATE_SANDBOX
            or record['checkout'] != ('/home/german/fabian-workspaces/post-vote-reorder-preview-local' if historical_fundraising else str(ROOT.resolve())) or base != 'origin/main'
            or record['base_commit'] != POSTVOTE_MAIN or record['hosted_commit'] != REORDER_HOSTED
            or record['candidate_commit'] != REORDER_CONTENT or record['candidate_tree'] != REORDER_TREE
            or record['head_commit'] != head or record['head_tree'] != git('rev-parse', head + '^{tree}').strip()
            or record['previous_record_sha256'] != REORDER_PREVIOUS_DIGEST or cut_digest != REORDER_PREVIOUS_DIGEST
            or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != REORDER_SOURCE):
        raise ValueError('reorder preview identity, source, checkout, candidate or base mismatch')
    url = urlsplit(sandbox_url or '')
    if (url.scheme != 'https' or url.netloc != 'forabrighterevanston.org'
            or url.path.rstrip('/') != '/sandbox/home-hearings-resources' or url.query or url.fragment):
        raise ValueError('reorder preview requires the exact hosted sandbox URL')
    if (git('remote', 'get-url', '--all', 'origin').splitlines() != ['git@github.com:germanespinosa/for-a-brighter-evanston.git']
            or git('remote', 'get-url', '--all', '--push', 'origin').splitlines() != ['git@github.com:germanespinosa/for-a-brighter-evanston.git']
            or git('rev-parse', '--verify', 'origin/main^{commit}').strip() != (FUNDRAISING_MAIN if historical_fundraising else POSTVOTE_MAIN)
            or git('merge-base', 'origin/main', 'HEAD').strip() != LETTER_DATES_BASE):
        raise ValueError('reorder preview current origin or base mismatch')
    remote = subprocess.run(['git', '-C', str(ROOT), 'ls-remote', '--heads', 'origin', 'refs/heads/main', 'refs/heads/sandbox/home-hearings-resources'], capture_output=True, text=True, check=True, timeout=20).stdout.splitlines()
    if set(remote) != {(FUNDRAISING_MAIN if historical_fundraising else POSTVOTE_MAIN) + '\trefs/heads/main', (FUNDRAISING_HOSTED if historical_fundraising else REORDER_HOSTED) + '\trefs/heads/sandbox/home-hearings-resources'}:
        raise ValueError('reorder preview current remote refs changed')
    if (git('rev-parse', REORDER_CONTENT + '^{tree}').strip() != REORDER_TREE
            or git('rev-list', '--parents', '-n', '1', REORDER_CONTENT).split() != [REORDER_CONTENT, REORDER_HOSTED]
            or git('rev-list', '--parents', '-n', '1', head).split() != [head, REORDER_CONTENT]):
        raise ValueError('reorder preview exact sole-parent ancestry or tree mismatch')
    def changes(start, end):
        parts = git('diff', '--no-renames', '--name-status', '-z', start, end).split('\0')
        return list(zip(parts[0::2], parts[1::2]))
    if (changes(REORDER_HOSTED, REORDER_CONTENT) != [('M', CUT_HOME)]
            or set(changes(REORDER_CONTENT, head)) != {('M', LETTER_DATES_CHECKER), ('A', REORDER_TEST)}
            or len(changes(REORDER_CONTENT, head)) != 2):
        raise ValueError('reorder preview exact content or checker/test inventory mismatch')
    old = subprocess.run(['git', '-C', str(ROOT), 'show', f'{REORDER_HOSTED}:{CUT_HOME}'], check=True, capture_output=True).stdout
    new = subprocess.run(['git', '-C', str(ROOT), 'show', f'{REORDER_CONTENT}:{CUT_HOME}'], check=True, capture_output=True).stdout
    start_marker = b'      <div class="cx-btns cx-btns--flush">\n'
    h1 = b'      <h1 class="cx-h2" id="hero-title">'
    lead = b'      <p class="cx-hero__lead">'
    credit = b'      <p class="cx-credit">'
    if old.count(start_marker) != 1 or old.count(h1) != 1 or old.count(credit) != 1:
        raise ValueError('reorder preview original section markers mismatch')
    try:
        start = old.index(start_marker); end = old.index(h1, start)
        p = old.index(lead, end); after = old.index(b'\n', p) + 1
    except ValueError as error:
        raise ValueError('reorder preview original headline or lead missing') from error
    block = old[start:end]
    if (not old[after:].startswith(credit) or hashlib.sha256(block).hexdigest() != REORDER_BLOCK_SHA256
            or old[:start] + old[end:after] + block + old[after:] != new
            or hashlib.sha256(new).hexdigest() != REORDER_HOME_SHA256):
        raise ValueError('reorder preview must be the exact unchanged signup block move')
    if not historical_fundraising and (git('status', '--porcelain=v1', '-z', '--untracked-files=all')
            or git('ls-files', '--others', '--ignored', '--exclude-standard', '-z')
            or any(not entry.startswith('H ') for entry in git('ls-files', '-v', '-z').split('\0') if entry)):
        raise ValueError('reorder preview requires clean checkout without ignored files or hidden index flags')
    approved = nov16_inventory(record, {CUT_HOME, LETTER_DATES_CHECKER, REORDER_TEST})
    if approved[CUT_HOME] != REORDER_HOME_SHA256:
        raise ValueError('reorder preview reviewed homepage digest mismatch')
    if (record['content_changes'] != [{'path': CUT_HOME, 'status': 'M', 'mode': '100644', 'sha256': approved[CUT_HOME]}]
            or record['maintenance_changes'] != [
                {'path': LETTER_DATES_CHECKER, 'status': 'M', 'mode': '100644', 'sha256': approved[LETTER_DATES_CHECKER]},
                {'path': REORDER_TEST, 'status': 'A', 'mode': '100644', 'sha256': approved[REORDER_TEST]}]):
        raise ValueError('reorder preview record path, status, mode or digest inventory mismatch')
    tracked = []
    for entry in git('ls-tree', '-r', '-z', head).split('\0'):
        if not entry:
            continue
        metadata, name = entry.split('\t', 1)
        target = ROOT / name
        if (not metadata.startswith('100644 blob ') or (not historical_fundraising and (any(p.is_symlink() for p in (target, *target.parents))
                or not target.is_file() or target.stat().st_mode & 0o111))):
            raise ValueError(f'{name}: tracked files must be regular non-executable files without symlinks')
        tracked.append((metadata.split()[2], name))
    index = {}
    for entry in ([] if historical_fundraising else git('ls-files', '--stage', '-z').split('\0')):
        if not entry:
            continue
        metadata, name = entry.split('\t', 1); parts = metadata.split()
        if len(parts) != 3 or parts[0] != '100644' or parts[2] != '0' or name in index:
            raise ValueError(f'{name}: invalid index mode or stage')
        index[name] = parts[1]
    if not historical_fundraising and index != {name: oid for oid, name in tracked}:
        raise ValueError('reorder preview index differs from committed tree')
    result = subprocess.run(['git', '-C', str(ROOT), 'cat-file', '--batch'], input=''.join(oid + '\n' for oid, _ in tracked).encode('ascii'), capture_output=True, check=True)
    contents = BytesIO(result.stdout)
    for oid, name in tracked:
        header = contents.readline().split()
        if len(header) != 3 or header[0] != oid.encode('ascii') or header[1] != b'blob' or not header[2].isdigit():
            raise ValueError(f'{name}: cannot read committed blob')
        data = contents.read(int(header[2]))
        if contents.read(1) != b'\n' or (not historical_fundraising and (ROOT / name).read_bytes() != data):
            raise ValueError(f'{name}: tracked working bytes differ from committed blob')
        if name in approved and hashlib.sha256(data).hexdigest() != approved[name]:
            raise ValueError(f'{name}: reorder record inventory digest mismatch')
    if not isinstance(prior_records, list) or len(prior_records) != 24:
        raise ValueError('reorder preview requires all 24 earlier records')
    if record['previous_records'] != [{'path': p, 'sha256': h} for p, h in prior_records + [(post_file, post_digest), (cut_file, cut_digest)]]:
        raise ValueError('reorder preview prior record paths or digests mismatch')
    if not load_postvote_cut_preview(cut_file, cut_digest, base, sandbox_url, post_file, post_digest, prior_records, historical_reorder=True, historical_fundraising=historical_fundraising):
        raise ValueError('reorder preview historical background cut validation failed')
    return True


def fundraising_docx_problem(data):
    """Independently validate the one authorized OOXML package, not DOCX generally."""
    expected = {'[Content_Types].xml', '_rels/.rels', 'word/document.xml', 'word/_rels/document.xml.rels',
                'word/theme/theme1.xml', 'word/settings.xml', 'word/numbering.xml', 'word/styles.xml',
                'word/webSettings.xml', 'word/fontTable.xml', 'docProps/core.xml', 'docProps/app.xml'}
    try:
        with zipfile.ZipFile(BytesIO(data)) as archive:
            entries = archive.infolist(); names = [item.filename for item in entries]
            if (len(names) != len(set(names)) or set(names) != expected or any(i.flag_bits & 1 for i in entries)
                    or any(i.file_size > 500000 or i.filename.startswith('/') or '..' in i.filename.split('/') for i in entries)
                    or sum(i.file_size for i in entries) > 1000000 or archive.testzip() is not None):
                return 'unexpected, encrypted, unsafe, oversized or corrupt ZIP members'
            externals = []
            forbidden = {'attachedTemplate', 'altChunk', 'object', 'oleObject', 'control', 'subDoc', 'binData',
                         'ins', 'del', 'moveFrom', 'moveTo', 'pPrChange', 'rPrChange', 'tblPrChange',
                         'trPrChange', 'tcPrChange', 'sectPrChange', 'commentRangeStart', 'commentRangeEnd', 'commentReference',
                         'fldSimple', 'instrText'}
            for name in names:
                if not name.endswith(('.xml', '.rels')):
                    continue
                raw = archive.read(name)
                if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
                    return 'XML DTDs and entities are not allowed'
                root = ET.fromstring(raw)
                if name == '[Content_Types].xml' and any(x in raw.lower() for x in (b'macroenabled', b'vbaproject', b'activex', b'oleobject')):
                    return 'macro-enabled or executable content type'
                if name.startswith('word/') and any(isinstance(node.tag, str) and node.tag.rsplit('}', 1)[-1] in forbidden for node in root.iter()):
                    return 'embedded objects, external templates, tracked changes or comments are not allowed'
                if name.endswith('.rels'):
                    source = '' if name == '_rels/.rels' else name.replace('/_rels/', '/')[:-5]
                    base_dir = posixpath.dirname(source); seen = set()
                    for rel in root:
                        attrs = rel.attrib; rid = attrs.get('Id'); target = attrs.get('Target', '')
                        kind = attrs.get('Type', ''); mode = attrs.get('TargetMode', '')
                        if not rid or rid in seen or any(x in kind.lower() for x in ('vbaproject', 'oleobject', 'activex', 'attachedtemplate', 'externallink', 'customui')):
                            return 'duplicate or executable relationship'
                        seen.add(rid)
                        if mode == 'External':
                            externals.append((kind, target)); continue
                        if mode not in ('', 'Internal'):
                            return 'unknown relationship mode'
                        target = unquote(target.split('#', 1)[0])
                        resolved = posixpath.normpath(target.lstrip('/') if target.startswith('/') else posixpath.join(base_dir, target))
                        if not target or resolved not in expected:
                            return 'missing or unsafe internal relationship target'
            if externals != [('http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink', 'https://www.publicpolicypolling.com/')]:
                return 'unexpected external relationship'
    except (OSError, ValueError, KeyError, ET.ParseError, zipfile.BadZipFile, RuntimeError):
        return 'invalid DOCX package'
    return None


def load_fundraising_preview(filename, digest, base, sandbox_url, reorder_file, reorder_digest, cut_file, cut_digest, post_file, post_digest, prior_records):
    """Bind only the reviewed bilingual links and exact original DOCX."""
    record = numbers_record(filename, digest)
    keys = {'version', 'purpose', 'sandbox_id', 'source', 'checkout', 'base_commit',
            'hosted_commit', 'candidate_commit', 'candidate_tree', 'head_commit', 'head_tree',
            'previous_record_sha256', 'previous_records', 'content_changes', 'maintenance_changes', 'files'}
    head = git('rev-parse', '--verify', 'HEAD^{commit}').strip()
    if (not isinstance(record, dict) or set(record) != keys or type(record['version']) is not int or record['version'] != 1
            or record['purpose'] != 'poll-fundraising-docx-preview' or record['sandbox_id'] != SITE_UPDATE_SANDBOX
            or record['checkout'] != str(ROOT.resolve()) or base != 'origin/main'
            or record['base_commit'] != FUNDRAISING_MAIN or record['hosted_commit'] != FUNDRAISING_HOSTED
            or record['candidate_commit'] != FUNDRAISING_CONTENT or record['candidate_tree'] != FUNDRAISING_TREE
            or record['head_commit'] != head or record['head_tree'] != git('rev-parse', head + '^{tree}').strip()
            or record['previous_record_sha256'] != FUNDRAISING_PREVIOUS_DIGEST or reorder_digest != FUNDRAISING_PREVIOUS_DIGEST
            or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != FUNDRAISING_SOURCE):
        raise ValueError('fundraising preview identity, source, checkout, candidate or base mismatch')
    attachment = record['source']['attachment']
    for key in ('original_path', 'durable_path'):
        evidence = Path(attachment[key]).absolute()
        if any(p.is_symlink() for p in (evidence, *evidence.parents)) or evidence.resolve().is_relative_to(ROOT.resolve()):
            raise ValueError('original DOCX evidence must be private and outside checkout without symlinks')
        fd = os.open(evidence, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno()); data = stream.read()
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600
                    or info.st_size != attachment['bytes'] or hashlib.sha256(data).hexdigest() != FUNDRAISING_DOCX_SHA256
                    or fundraising_docx_problem(data)):
                raise ValueError('original DOCX private evidence mismatch or unsafe package')
    url = urlsplit(sandbox_url or '')
    if (url.scheme != 'https' or url.netloc != 'forabrighterevanston.org'
            or url.path.rstrip('/') != '/sandbox/home-hearings-resources' or url.query or url.fragment):
        raise ValueError('fundraising preview requires the exact hosted sandbox URL')
    if (git('remote', 'get-url', '--all', 'origin').splitlines() != ['git@github.com:germanespinosa/for-a-brighter-evanston.git']
            or git('remote', 'get-url', '--all', '--push', 'origin').splitlines() != ['git@github.com:germanespinosa/for-a-brighter-evanston.git']
            or git('rev-parse', '--verify', 'origin/main^{commit}').strip() != FUNDRAISING_MAIN
            or git('merge-base', 'origin/main', 'HEAD').strip() != LETTER_DATES_BASE):
        raise ValueError('fundraising preview current origin or base mismatch')
    remote = subprocess.run(['git', '-C', str(ROOT), 'ls-remote', '--heads', 'origin', 'refs/heads/main', 'refs/heads/sandbox/home-hearings-resources'], capture_output=True, text=True, check=True, timeout=20).stdout.splitlines()
    if set(remote) != {FUNDRAISING_MAIN + '\trefs/heads/main', FUNDRAISING_HOSTED + '\trefs/heads/sandbox/home-hearings-resources'}:
        raise ValueError('fundraising preview current remote refs changed')
    if (git('rev-parse', FUNDRAISING_CONTENT + '^{tree}').strip() != FUNDRAISING_TREE
            or git('rev-list', '--parents', '-n', '1', FUNDRAISING_CONTENT).split() != [FUNDRAISING_CONTENT, FUNDRAISING_HOSTED]
            or git('rev-list', '--parents', '-n', '1', head).split() != [head, FUNDRAISING_CONTENT]):
        raise ValueError('fundraising preview exact sole-parent ancestry or tree mismatch')
    def changes(start, end):
        parts = git('diff', '--no-renames', '--name-status', '-z', start, end).split('\0')
        return list(zip(parts[0::2], parts[1::2]))
    expected_content = {('M', 'home/voter-poll/index.html'), ('M', 'es/encuesta/index.html'), ('A', FUNDRAISING_DOCX)}
    if (set(changes(FUNDRAISING_HOSTED, FUNDRAISING_CONTENT)) != expected_content or len(changes(FUNDRAISING_HOSTED, FUNDRAISING_CONTENT)) != 3
            or set(changes(FUNDRAISING_CONTENT, head)) != {('M', LETTER_DATES_CHECKER), ('A', FUNDRAISING_TEST)}
            or len(changes(FUNDRAISING_CONTENT, head)) != 2):
        raise ValueError('fundraising preview exact content or checker/test inventory mismatch')
    for name in ('home/voter-poll/index.html', 'es/encuesta/index.html'):
        old = subprocess.run(['git', '-C', str(ROOT), 'show', f'{FUNDRAISING_HOSTED}:{name}'], check=True, capture_output=True).stdout
        new = subprocess.run(['git', '-C', str(ROOT), 'show', f'{FUNDRAISING_CONTENT}:{name}'], check=True, capture_output=True).stdout
        marker = b'<div class="rp-funding">'; end_marker = b'</p></div>'
        if old.count(marker) != 1:
            raise ValueError('fundraising poll section marker mismatch')
        start = old.index(marker); end = old.index(end_marker, start) + len(b'</p>')
        label = 'Revisión de transparencia de la recaudación de fondos (documento Word, en inglés)' if name.startswith('es/') else 'Fundraising Transparency Review (Word document)'
        insertion = ('<p><a href="{{ \'/assets/files/fundraising-transparency-review.docx\' | relative_url }}">' + label + '</a></p>').encode()
        if old[:end] + insertion + old[end:] != new or hashlib.sha256(new).hexdigest() != FUNDRAISING_CONTENT_HASHES[name]:
            raise ValueError(f'{name}: only the exact reviewed document link is authorized')
    if (git('status', '--porcelain=v1', '-z', '--untracked-files=all')
            or git('ls-files', '--others', '--ignored', '--exclude-standard', '-z')
            or any(not entry.startswith('H ') for entry in git('ls-files', '-v', '-z').split('\0') if entry)):
        raise ValueError('fundraising preview requires clean checkout without ignored files or hidden index flags')
    allowed = set(FUNDRAISING_CONTENT_HASHES) | {LETTER_DATES_CHECKER, FUNDRAISING_TEST}
    approved = nov16_inventory(record, allowed)
    if any(approved[name] != value for name, value in FUNDRAISING_CONTENT_HASHES.items()):
        raise ValueError('fundraising preview reviewed content digest mismatch')
    if (record['content_changes'] != [
            {'path': 'home/voter-poll/index.html', 'status': 'M', 'mode': '100644', 'sha256': approved['home/voter-poll/index.html']},
            {'path': 'es/encuesta/index.html', 'status': 'M', 'mode': '100644', 'sha256': approved['es/encuesta/index.html']},
            {'path': FUNDRAISING_DOCX, 'status': 'A', 'mode': '100644', 'sha256': approved[FUNDRAISING_DOCX]}]
            or record['maintenance_changes'] != [
            {'path': LETTER_DATES_CHECKER, 'status': 'M', 'mode': '100644', 'sha256': approved[LETTER_DATES_CHECKER]},
            {'path': FUNDRAISING_TEST, 'status': 'A', 'mode': '100644', 'sha256': approved[FUNDRAISING_TEST]}]):
        raise ValueError('fundraising preview record path, status, mode or digest inventory mismatch')
    tracked = []
    for entry in git('ls-tree', '-r', '-z', head).split('\0'):
        if not entry:
            continue
        metadata, name = entry.split('\t', 1); target = ROOT / name
        if (not metadata.startswith('100644 blob ') or any(p.is_symlink() for p in (target, *target.parents))
                or not target.is_file() or target.stat().st_mode & 0o111):
            raise ValueError(f'{name}: tracked files must be regular non-executable files without symlinks')
        tracked.append((metadata.split()[2], name))
    index = {}
    for entry in git('ls-files', '--stage', '-z').split('\0'):
        if not entry:
            continue
        metadata, name = entry.split('\t', 1); parts = metadata.split()
        if len(parts) != 3 or parts[0] != '100644' or parts[2] != '0' or name in index:
            raise ValueError(f'{name}: invalid index mode or stage')
        index[name] = parts[1]
    if index != {name: oid for oid, name in tracked}:
        raise ValueError('fundraising preview index differs from committed tree')
    result = subprocess.run(['git', '-C', str(ROOT), 'cat-file', '--batch'], input=''.join(oid + '\n' for oid, _ in tracked).encode('ascii'), capture_output=True, check=True)
    contents = BytesIO(result.stdout)
    for oid, name in tracked:
        header = contents.readline().split()
        if len(header) != 3 or header[0] != oid.encode('ascii') or header[1] != b'blob' or not header[2].isdigit():
            raise ValueError(f'{name}: cannot read committed blob')
        data = contents.read(int(header[2]))
        if contents.read(1) != b'\n' or (ROOT / name).read_bytes() != data:
            raise ValueError(f'{name}: tracked working bytes differ from committed blob')
        if name in approved and hashlib.sha256(data).hexdigest() != approved[name]:
            raise ValueError(f'{name}: fundraising record inventory digest mismatch')
        if name == FUNDRAISING_DOCX and (len(data) != 20028 or fundraising_docx_problem(data)):
            raise ValueError(f'{name}: unsafe or invalid DOCX package')
    if not isinstance(prior_records, list) or len(prior_records) != 24:
        raise ValueError('fundraising preview requires all 24 earlier records')
    previous = prior_records + [(post_file, post_digest), (cut_file, cut_digest), (reorder_file, reorder_digest)]
    if record['previous_records'] != [{'path': p, 'sha256': h} for p, h in previous]:
        raise ValueError('fundraising preview prior record paths or digests mismatch')
    if not load_postvote_reorder_preview(reorder_file, reorder_digest, base, sandbox_url, cut_file, cut_digest, post_file, post_digest, prior_records, historical_fundraising=True):
        raise ValueError('fundraising preview historical reorder validation failed')
    return True


def load_home_thumbnail_preview(filename, digest, base, sandbox_url, historical_postvote=False, historical_cut=False, historical_reorder=False, historical_fundraising=False):
    if historical_postvote and digest != POSTVOTE_PREVIOUS[-1]:
        raise ValueError('historical thumbnail record pin mismatch')
    record = numbers_record(filename, digest)
    keys = {'version', 'purpose', 'sandbox_id', 'source', 'checkout', 'base_commit', 'hosted_commit',
            'candidate_commit', 'candidate_tree', 'head_commit', 'previous_record_sha256', 'files'}
    head = POSTVOTE_HOSTED if historical_postvote else git('rev-parse', '--verify', 'HEAD^{commit}').strip()
    if (not isinstance(record, dict) or set(record) != keys or type(record['version']) is not int or record['version'] != 1
            or record['purpose'] != 'home-thumbnail-preview' or record['sandbox_id'] != SITE_UPDATE_SANDBOX
            or not isinstance(record['source'], dict)
            or hashlib.sha256(json.dumps(record['source'], sort_keys=True, separators=(',', ':')).encode()).hexdigest() != THUMBNAIL_SOURCE
            or record['checkout'] != ('/home/german/fabian-workspaces/urgent-home-preview-local' if historical_postvote else str(ROOT.resolve())) or base != 'origin/main'
            or record['base_commit'] != URGENT_HOME_MAIN or record['hosted_commit'] != THUMBNAIL_HOSTED
            or record['candidate_commit'] != THUMBNAIL_CONTENT or record['candidate_tree'] != THUMBNAIL_TREE
            or record['head_commit'] != head or record['previous_record_sha256'] != THUMBNAIL_PREVIOUS_DIGEST
            or (not historical_postvote and git('branch', '--show-current').strip() != 'preview/urgent-home-preview-local')):
        raise ValueError('thumbnail preview record identity, source, checkout or base mismatch')
    screenshot = record['source']['screenshot']
    evidence = Path(screenshot['local_path']).absolute()
    if any(p.is_symlink() for p in (evidence, *evidence.parents)) or evidence.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError('thumbnail screenshot evidence must be private and outside the checkout without symlinks')
    fd = os.open(evidence, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size != 364636:
            raise ValueError('thumbnail screenshot evidence must be an owner-only 0600 regular file with exact size')
        if hashlib.sha256(stream.read()).hexdigest() != screenshot['sha256'] or screenshot['sha256'] != 'db81a100cf890b506872b3fa9745c32f33ff902940718de59b1741616c5c2936':
            raise ValueError('thumbnail screenshot evidence digest mismatch')
    if sandbox_url:
        url = urlsplit(sandbox_url)
        if url.scheme != 'https' or url.netloc != 'forabrighterevanston.org' or url.path.rstrip('/') != '/sandbox/home-hearings-resources' or url.query or url.fragment:
            raise ValueError('thumbnail preview sandbox URL mismatch')
    if (git('remote', 'get-url', '--all', 'origin').splitlines() != ['git@github.com:germanespinosa/for-a-brighter-evanston.git']
            or git('remote', 'get-url', '--all', '--push', 'origin').splitlines() != ['git@github.com:germanespinosa/for-a-brighter-evanston.git']
            or git('rev-parse', '--verify', 'origin/main^{commit}').strip() != (FUNDRAISING_MAIN if historical_fundraising else POSTVOTE_MAIN if historical_postvote else URGENT_HOME_MAIN)
            or git('merge-base', 'origin/main', 'HEAD').strip() != LETTER_DATES_BASE):
        raise ValueError('thumbnail preview current origin or base mismatch')
    remote = subprocess.run(['git', '-C', str(ROOT), 'ls-remote', '--heads', 'origin', 'refs/heads/main', 'refs/heads/sandbox/home-hearings-resources'], capture_output=True, text=True, check=True, timeout=20).stdout.splitlines()
    if set(remote) != {(FUNDRAISING_MAIN if historical_fundraising else POSTVOTE_MAIN if historical_postvote else URGENT_HOME_MAIN) + '\trefs/heads/main', (FUNDRAISING_HOSTED if historical_fundraising else REORDER_HOSTED if historical_reorder else CUT_HOSTED if historical_cut else POSTVOTE_HOSTED if historical_postvote else THUMBNAIL_HOSTED) + '\trefs/heads/sandbox/home-hearings-resources'}:
        raise ValueError('thumbnail preview current remote refs changed')
    if (git('rev-parse', THUMBNAIL_CONTENT + '^{tree}').strip() != THUMBNAIL_TREE
            or git('rev-list', '--parents', '-n', '1', THUMBNAIL_CONTENT).split() != [THUMBNAIL_CONTENT, THUMBNAIL_HOSTED]
            or git('rev-list', '--parents', '-n', '1', head).split() != [head, THUMBNAIL_CONTENT]):
        raise ValueError('thumbnail preview content and checker require exact sole parents and tree')
    def changes(start, end):
        parts = git('diff', '--no-renames', '--name-status', '-z', start, end).split('\0')
        return list(zip(parts[0::2], parts[1::2]))
    content = {('M', URGENT_HOME_PATH)} | {('A', p) for p in THUMBNAIL_HASHES if p != URGENT_HOME_PATH}
    child = {('M', LETTER_DATES_CHECKER), ('A', THUMBNAIL_TEST)}
    if (set(changes(THUMBNAIL_HOSTED, THUMBNAIL_CONTENT)) != content or len(changes(THUMBNAIL_HOSTED, THUMBNAIL_CONTENT)) != 3
            or set(changes(THUMBNAIL_CONTENT, head)) != child or len(changes(THUMBNAIL_CONTENT, head)) != 2
            or set(changes(THUMBNAIL_HOSTED, head)) != content | child or len(changes(THUMBNAIL_HOSTED, head)) != 5):
        raise ValueError('thumbnail preview exact five-path inventory mismatch')
    changes(URGENT_HOME_MAIN, head)
    if not historical_postvote and (git('status', '--porcelain=v1', '-z', '--untracked-files=all')
            or git('ls-files', '--others', '--ignored', '--exclude-standard', '-z')
            or any(not item.startswith('H ') for item in git('ls-files', '-v', '-z').split('\0') if item)):
        raise ValueError('thumbnail preview requires clean checkout without ignored files or hidden index flags')
    approved = nov16_inventory(record, set(THUMBNAIL_HASHES) | {LETTER_DATES_CHECKER, THUMBNAIL_TEST})
    tracked = []
    for entry in git('ls-tree', '-r', '-z', head).split('\0'):
        if not entry:
            continue
        metadata, name = entry.split('\t', 1)
        target = ROOT / name
        if (not metadata.startswith('100644 blob ') or (not historical_postvote and (any(p.is_symlink() for p in (target, *target.parents))
                or not target.is_file() or target.stat().st_mode & 0o111))):
            raise ValueError(f'{name}: tracked files must be regular non-executable files without symlinks')
        tracked.append((metadata.split()[2], name))
    result = subprocess.run(['git', '-C', str(ROOT), 'cat-file', '--batch'], input=''.join(oid + '\n' for oid, _ in tracked).encode('ascii'), capture_output=True, check=True)
    contents = BytesIO(result.stdout)
    for oid, name in tracked:
        header = contents.readline().split()
        if len(header) != 3 or header[0] != oid.encode('ascii') or header[1] != b'blob' or not header[2].isdigit():
            raise ValueError(f'{name}: cannot read committed blob')
        data = contents.read(int(header[2]))
        if contents.read(1) != b'\n' or (not historical_postvote and (ROOT / name).read_bytes() != data):
            raise ValueError(f'{name}: tracked working bytes differ from committed blob')
        if name in approved and hashlib.sha256(data).hexdigest() != approved[name]:
            raise ValueError(f'{name}: record inventory digest mismatch')
        if name in THUMBNAIL_HASHES and hashlib.sha256(data).hexdigest() != THUMBNAIL_HASHES[name]:
            raise ValueError(f'{name}: exact reviewed content digest mismatch')
        if name in THUMBNAIL_HASHES and name.endswith('.png'):
            if (len(data) > 500000 or data[:16] != b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR'
                    or int.from_bytes(data[16:20], 'big') != 918 or int.from_bytes(data[20:24], 'big') != 1188
                    or data[24:29] != b'\x08\x02\x00\x00\x00'):
                raise ValueError(f'{name}: expected bounded 918x1188 RGB PNG')
    for name, expected in THUMBNAIL_PDFS.items():
        pdf = subprocess.run(['git', '-C', str(ROOT), 'show', f'{URGENT_HOME_MAIN}:{name}'], check=True, capture_output=True).stdout
        if not pdf.startswith(b'%PDF-') or hashlib.sha256(pdf).hexdigest() != expected:
            raise ValueError(f'{name}: current live PDF source digest mismatch')
    home = subprocess.run(['git', '-C', str(ROOT), 'show', f'{head}:{URGENT_HOME_PATH}'], check=True, capture_output=True).stdout if historical_postvote else (ROOT / URGENT_HOME_PATH).read_bytes()
    for marker, expected_count in (('The district’s projections have changed. Before a closure vote, compare the current scenarios—including keeping both schools open.', 2),
            ('Las proyecciones del Distrito han cambiado. Antes de votar sobre los cierres, comparemos los escenarios actuales, incluido mantener abiertas ambas escuelas.', 2),
            ('width="180" height="233" loading="lazy" decoding="async"', 1),
            ('10-reasons-current-', 1), ('https://forabrighterevanston.org/resources/#vote-flyer', 2),
            ('https://forabrighterevanston.org/es/recursos/#vote-flyer', 2)):
        if home.count(marker.encode()) != expected_count:
            raise ValueError(f'thumbnail preview required localized content or link missing: {marker}')
    if any(s in home for s in (b'FY33', b'FY34')):
        raise ValueError('thumbnail preview stale FY33/FY34 claim remains')
    news = subprocess.run(['git', '-C', str(ROOT), 'show', f'{URGENT_HOME_MAIN}:data/news.json'], check=True, capture_output=True).stdout
    if hashlib.sha256(news).hexdigest() != URGENT_HOME_NEWS:
        raise ValueError('thumbnail preview live news overlay digest mismatch')
    return True


# Separate provenance pins: content is not permission for process maintenance.
LETTER_VOTE_SOURCE_DIGEST = "c216bf944d4b60ba8f9c3cc12f71e619021f68cba249e547ff453e50c0d1aa30"
LETTER_VOTE_MAINTENANCE_SOURCE_DIGEST = "26ffb965db9260b8afff15da6faf7bc1da000b4aab1de5915da82038806a88c1"
LETTER_VOTE_BASE = "5b14e14d977916a937effef74dcc5cb91122efe3"
LETTER_VOTE_BASE_SHA256 = "090694a356a8020db6d7d5df48d22e180b2b5a51a3ce2db66caab83d8e695b32"
LETTER_VOTE_SCRIPT = "assets/js/letter-content.js"
LETTER_VOTE_MAINTENANCE = frozenset({
    "scripts/sandbox_check.py", "scripts/tests/test_letter_vote_approval.py",
    "docs/agents/fabian-website.md", "docs/agents/fabian-website-cards.md",
    "docs/help/team-help.md", "docs/help/team-help.pdf", "docs/help/reviewed-sources.json",
})
LETTER_VOTE_REPLACEMENTS = (
    ("D65 describes November 9 as a plan vote, with closure hearings and later final action still to follow.",
     "The board is expected to vote on the plan on November 16, with closure hearings and any final closure decision to follow."),
    ("El D65 describe la votación del 9 de noviembre como una votación sobre el plan, a la que todavía seguirían audiencias sobre los cierres y una decisión final posterior.",
     "Se espera que la Junta vote sobre el plan el 16 de noviembre; después seguirían audiencias sobre los cierres y cualquier decisión final al respecto."),
)
LETTER_VOTE_REMOVALS = (
    ("School Age Child Care (SACC)", "d51ce57e1172c061425a27c4b48e32a8752f818057da30bc2182bce83a0de979"),
    ("Cuidado infantil escolar (SACC)", "0baf9c04bf58bfa97b346079145b5b68efb4a1ce9ae5c3726006a31ff583d4a9"),
)


def load_letter_vote_approval(filename, purpose, base, sandbox_url):
    if not filename:
        return {}
    provenance = {
        "letter-vote-copy": ({"date", "delegation", "removal", "confirmation"}, LETTER_VOTE_SOURCE_DIGEST),
        "letter-vote-maintenance": ({"delegation", "maintenance"}, LETTER_VOTE_MAINTENANCE_SOURCE_DIGEST),
    }
    if purpose not in provenance:
        raise ValueError("unknown letter approval purpose")
    source_keys, source_digest = provenance[purpose]
    path = Path(filename).absolute()
    if (any(p.is_symlink() for p in (path, *path.parents))
            or path.resolve().is_relative_to(ROOT.resolve())):
        raise ValueError("letter approval must be a private non-symlink file outside the checkout")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "r", encoding="utf-8") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600):
            raise ValueError("letter approval must be operator-owned, regular and mode 0600")
        record = json.load(stream, object_pairs_hook=unique_json_fields)
    keys = {"version", "purpose", "sandbox_id", "authorizer_id", "source", "checkout",
            "base_commit", "head_commit", "files"}
    if (not isinstance(record, dict) or set(record) != keys
            or type(record["version"]) is not int or record["version"] != 1
            or record["purpose"] != purpose or record["sandbox_id"] != "letter-vote-nov16"
            or not isinstance(record["authorizer_id"], str) or not isinstance(record["source"], dict)
            or set(record["source"]) != source_keys
            or hashlib.sha256(json.dumps({"authorizer_id": record["authorizer_id"], "source": record["source"]},
                                         sort_keys=True, separators=(",", ":")).encode()).hexdigest() != source_digest
            or record["checkout"] != str(ROOT.resolve())
            or git("branch", "--show-current").strip() != "sandbox/letter-vote-nov16"
            or base != "origin/main"):
        raise ValueError("letter approval schema, provenance, checkout, base or branch does not match")
    if (git("rev-parse", "--verify", "origin/main^{commit}").strip() != LETTER_VOTE_BASE
            or record["base_commit"] != LETTER_VOTE_BASE
            or record["head_commit"] != git("rev-parse", "--verify", "HEAD^{commit}").strip()
            or git("merge-base", "origin/main", "HEAD").strip() != LETTER_VOTE_BASE):
        raise ValueError("letter approval must bind the exact base, current HEAD and merge base")
    if sandbox_url:
        url = urlsplit(sandbox_url)
        if (url.scheme != "https" or url.netloc != "forabrighterevanston.org"
                or url.path.rstrip("/") != "/sandbox/letter-vote-nov16" or url.query or url.fragment):
            raise ValueError("letter approval sandbox URL does not match")
    allowed = {LETTER_VOTE_SCRIPT} if purpose == "letter-vote-copy" else LETTER_VOTE_MAINTENANCE
    approved = nov16_inventory(record, allowed)

    # Nothing else, even normally editable live data, was part of this consent.
    diff = git("diff", "--no-renames", "--name-status", "-z", "origin/main...HEAD").split("\0")
    entries = list(zip(diff[0::2], diff[1::2]))
    for status, name in entries:
        if (name == LETTER_VOTE_SCRIPT and status == "M"):
            continue
        if name in LETTER_VOTE_MAINTENANCE and (status == "M" or
                (name == "scripts/tests/test_letter_vote_approval.py" and status == "A")):
            continue
        raise ValueError(f"{name}: change outside letter vote authorization")
    if ("M", LETTER_VOTE_SCRIPT) not in entries:
        raise ValueError("letter approval requires the committed copy change")
    if git("status", "--porcelain=v1", "-z", "--untracked-files=all"):
        raise ValueError("letter approval requires a clean committed working tree and index")
    if any(not entry.startswith("H ") for entry in git("ls-files", "-v", "-z").split("\0") if entry):
        raise ValueError("letter approval forbids assume-unchanged and skip-worktree index entries")
    if git("ls-files", "--others", "--ignored", "--exclude-standard", "--", "assets/js/"):
        raise ValueError("letter approval forbids even ignored untracked assets/js files")
    for name, digest in approved.items():
        target = ROOT / name
        base_mode = git("ls-tree", "origin/main", "--", name)
        if (any(p.is_symlink() for p in (target, *target.parents)) or not target.is_file()
                or target.stat().st_mode & 0o111
                or not git("ls-tree", "HEAD", "--", name).startswith("100644 ")
                or (not base_mode and name != "scripts/tests/test_letter_vote_approval.py")
                or (base_mode and not base_mode.startswith("100644 "))):
            raise ValueError(f"{name}: expected regular non-executable committed file with valid base")
        committed = subprocess.run(["git", "-C", str(ROOT), "show", f"HEAD:{name}"],
                                   check=True, capture_output=True).stdout
        if hashlib.sha256(committed).hexdigest() != digest or target.read_bytes() != committed:
            raise ValueError(f"{name}: digest must match committed and working bytes")
        if name == LETTER_VOTE_SCRIPT:
            baseline = subprocess.run(["git", "-C", str(ROOT), "show", f"origin/main:{name}"],
                                      check=True, capture_output=True).stdout
            if hashlib.sha256(baseline).hexdigest() != LETTER_VOTE_BASE_SHA256:
                raise ValueError("letter script baseline SHA-256 mismatch")
            for before, after in LETTER_VOTE_REPLACEMENTS:
                before, after = before.encode(), after.encode()
                if baseline.count(before) != 1:
                    raise ValueError("letter script baseline substitution is not unique")
                baseline = baseline.replace(before, after, 1)
            for title, expected in LETTER_VOTE_REMOVALS:
                marker = b'      {\n        "title": "' + title.encode() + b'",'
                if baseline.count(marker) != 1:
                    raise ValueError("letter SACC removal marker is not unique")
                start = baseline.index(marker)
                ending = b'\n      },\n'
                end = baseline.index(ending, start) + len(ending)
                if hashlib.sha256(baseline[start:end]).hexdigest() != expected:
                    raise ValueError("letter SACC removal block SHA-256 mismatch")
                baseline = baseline[:start] + baseline[end:]
            if committed != baseline:
                raise ValueError("letter script must contain exactly the approved date substitutions and bilingual SACC removals")
    return approved


# This source digest must be filled only after independent verification of the
# human's original content and maintenance approvals. None fails closed.
HEARING_SOURCE_DIGEST = "6dd11e8bc87136a864c73061f4eb2552d4792d11877a05f52573275f3783a219"
HEARING_BASE = "8f27dc4f9639f11becba65876cb99148e823b66e"
HEARING_CANDIDATE = "ecf6122496fca1215afcc2751cdd6e6f04ccc579"
HEARING_SCRIPT = "assets/js/letter-content.js"
HEARING_CALENDAR = "d65-board-meeting.ics"
HEARING_MAINTENANCE = {
    "scripts/sandbox_check.py": "M",
    "scripts/tests/test_hearing_approval.py": "A",
    "docs/agents/fabian-website.md": "M",
    "docs/help/team-help.md": "M",
    "docs/help/team-help.pdf": "M",
    "docs/help/reviewed-sources.json": "M",
}


def load_hearing_approval(filename, base, sandbox_url):
    if not filename:
        return set()
    path = Path(filename).absolute()
    if any(p.is_symlink() for p in (path, *path.parents)) or path.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError("hearing record must be a private non-symlink outside the checkout")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "r", encoding="utf-8") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
            raise ValueError("hearing record must be operator-owned, regular and mode 0600")
        record = json.load(stream, object_pairs_hook=unique_json_fields)
    keys = {"version", "purpose", "sandbox_id", "source", "checkout", "base_commit",
            "candidate_commit", "head_commit", "files", "deleted"}
    if (not isinstance(record, dict) or set(record) != keys or type(record["version"]) is not int
            or record["version"] != 1 or record["purpose"] != "closure-hearings"
            or record["sandbox_id"] != "closure-hearings" or base != "origin/main"
            or record["checkout"] != str(ROOT.resolve())
            or git("branch", "--show-current").strip() != "sandbox/closure-hearings"
            or not isinstance(record["source"], dict)
            or set(record["source"]) != {"actor", "channel", "content_approval", "maintenance_approval"}
            or any(not isinstance(value, str) or not value.strip() for value in record["source"].values())
            or not isinstance(HEARING_SOURCE_DIGEST, str)
            or hashlib.sha256(json.dumps(record["source"], sort_keys=True, separators=(",", ":")).encode()).hexdigest() != HEARING_SOURCE_DIGEST):
        raise ValueError("hearing record schema, independently reviewed source, checkout or branch mismatch")
    if (record["base_commit"] != HEARING_BASE or record["candidate_commit"] != HEARING_CANDIDATE
            or git("rev-parse", "--verify", "origin/main^{commit}").strip() != HEARING_BASE
            or record["head_commit"] != git("rev-parse", "--verify", "HEAD^{commit}").strip()
            or git("merge-base", "origin/main", "HEAD").strip() != HEARING_BASE
            or git("merge-base", HEARING_CANDIDATE, "HEAD").strip() != HEARING_CANDIDATE):
        raise ValueError("hearing base, candidate, HEAD or ancestry mismatch")
    if sandbox_url:
        url = urlsplit(sandbox_url)
        if (url.scheme != "https" or url.netloc != "forabrighterevanston.org"
                or url.path.rstrip("/") != "/sandbox/closure-hearings" or url.query or url.fragment):
            raise ValueError("hearing sandbox URL mismatch")
    if git("status", "--porcelain=v1", "-z", "--untracked-files=all"):
        raise ValueError("hearing approval requires a clean committed worktree and index")
    if any(not entry.startswith("H ") for entry in git("ls-files", "-v", "-z").split("\0") if entry):
        raise ValueError("hearing approval forbids hidden index entries")
    diff = git("diff", "--no-renames", "--name-status", "-z", HEARING_CANDIDATE + "...HEAD").split("\0")
    entries = list(zip(diff[0::2], diff[1::2]))
    if any(HEARING_MAINTENANCE.get(name) != status for status, name in entries):
        raise ValueError("changes beyond the exact candidate and bounded maintenance are not authorized")
    if ("M", "scripts/sandbox_check.py") not in entries or ("A", "scripts/tests/test_hearing_approval.py") not in entries:
        raise ValueError("reviewed checker and its tests are required")
    allowed = {HEARING_SCRIPT} | {name for _, name in entries}
    approved = nov16_inventory(record, allowed)
    for name, digest in approved.items():
        target = ROOT / name
        if (any(p.is_symlink() for p in (target, *target.parents)) or not target.is_file()
                or target.stat().st_mode & 0o111
                or not git("ls-tree", "HEAD", "--", name).startswith("100644 ")):
            raise ValueError(f"{name}: expected regular non-executable committed file")
        committed = subprocess.run(["git", "-C", str(ROOT), "show", f"HEAD:{name}"],
                                   check=True, capture_output=True).stdout
        if hashlib.sha256(committed).hexdigest() != digest or target.read_bytes() != committed:
            raise ValueError(f"{name}: reviewed digest must match committed and working bytes")
    deleted = record["deleted"]
    if (not isinstance(deleted, dict) or set(deleted) != {"path", "base_sha256"}
            or deleted["path"] != HEARING_CALENDAR or not isinstance(deleted["base_sha256"], str)
            or not re.fullmatch(r"[a-f0-9]{64}", deleted["base_sha256"])):
        raise ValueError("hearing record must bind the exact deleted calendar and base digest")
    target = ROOT / HEARING_CALENDAR
    baseline = subprocess.run(["git", "-C", str(ROOT), "show", f"origin/main:{HEARING_CALENDAR}"],
                              check=True, capture_output=True).stdout
    if (any(p.is_symlink() for p in (target, *target.parents)) or os.path.lexists(target)
            or git("ls-tree", "HEAD", "--", HEARING_CALENDAR)
            or not git("ls-tree", "origin/main", "--", HEARING_CALENDAR).startswith("100644 ")
            or hashlib.sha256(baseline).hexdigest() != deleted["base_sha256"]):
        raise ValueError("hearing calendar deletion or base digest mismatch")
    return allowed | {HEARING_CALENDAR}


def unique_json_fields(pairs):
    record = {}
    for key, value in pairs:
        if key in record:
            raise ValueError("duplicate approval field: " + key)
        record[key] = value
    return record


# Preview-only: independently conveyed record digests are the trust boundary.
# Reviewers must verify private provenance and exact final candidate bytes.
# This policy check is not a security review or publication authorization.
MAILCHIMP_FILES = {"_includes/updates-dialog.html": "M", "assets/js/mailchimp-updates.js": "A"}
MAILCHIMP_MAINTENANCE = frozenset({
    "scripts/sandbox_check.py", "scripts/tests/test_mailchimp_script_approval.py",
    "docs/agents/fabian-website.md", "docs/agents/fabian-website-cards.md",
    "docs/help/team-help.md", "docs/help/team-help.pdf", "docs/help/reviewed-sources.json",
})
MAILCHIMP_PURPOSES = frozenset({"mailchimp-script-preview", "mailchimp-script-maintenance"})


def load_mailchimp_approval(filename, purpose, base, sandbox_url, review_sha256=None):
    """Bind exact record bytes to an independently conveyed review digest."""
    if not filename:
        if review_sha256:
            raise ValueError("Mailchimp review digest requires its approval record")
        return {}
    path = Path(filename).absolute()
    if any(p.is_symlink() for p in (path, *path.parents)) or path.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError("Mailchimp approval must be outside checkout without symlinks")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
            raise ValueError("Mailchimp approval must be operator-owned regular mode 0600")
        raw = stream.read()
    if (not isinstance(review_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", review_sha256)
            or hashlib.sha256(raw).hexdigest() != review_sha256):
        raise ValueError("Mailchimp requires an independently attested SHA-256 of the exact record bytes")
    record = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_json_fields)
    keys = {"version", "purpose", "sandbox_id", "authorizer_id", "source", "checkout", "base_commit", "head_commit", "files"}
    if (not isinstance(record, dict) or set(record) != keys or type(record["version"]) is not int
            or record["version"] != 1 or purpose not in MAILCHIMP_PURPOSES or record["purpose"] != purpose
            or record["sandbox_id"] != "mailchimp-script-preview"
            or not isinstance(record["authorizer_id"], str) or not re.fullmatch(r"U[A-Z0-9]+", record["authorizer_id"])
            or not isinstance(record["source"], dict)
            or set(record["source"]) != {"channel_id", "question_ts", "answer_ts"}
            or not isinstance(record["source"]["channel_id"], str)
            or not re.fullmatch(r"C[A-Z0-9]+", record["source"]["channel_id"])
            or any(not isinstance(record["source"][key], str) or not re.fullmatch(r"[0-9]+\.[0-9]{6}", record["source"][key])
                   for key in ("question_ts", "answer_ts"))
            or record["source"]["question_ts"] == record["source"]["answer_ts"]
            or record["checkout"] != str(ROOT.resolve()) or base != "origin/main"
            or git("branch", "--show-current").strip() != "sandbox/mailchimp-script-preview"):
        raise ValueError("Mailchimp record schema, provenance, checkout or branch mismatch")
    current_base = git("rev-parse", "--verify", "origin/main^{commit}").strip()
    head = git("rev-parse", "--verify", "HEAD^{commit}").strip()
    if (record["base_commit"] != current_base or record["head_commit"] != head
            or git("merge-base", "origin/main", "HEAD").strip() != current_base):
        raise ValueError("Mailchimp record must bind current base, HEAD and merge base")
    if sandbox_url:
        url = urlsplit(sandbox_url)
        if (url.scheme != "https" or url.netloc != "forabrighterevanston.org"
                or url.path.rstrip("/") != "/sandbox/mailchimp-script-preview" or url.query or url.fragment):
            raise ValueError("Mailchimp sandbox URL mismatch")
    if git("status", "--porcelain=v1", "-z", "--untracked-files=all"):
        raise ValueError("Mailchimp approval requires a clean committed worktree and index")
    if any(not item.startswith("H ") for item in git("ls-files", "-v", "-z").split("\0") if item):
        raise ValueError("Mailchimp approval forbids hidden index entries")
    if git("ls-files", "--others", "--ignored", "--exclude-standard", "-z"):
        raise ValueError("Mailchimp approval forbids all ignored untracked files in the checkout")
    diff = git("diff", "--no-renames", "--name-status", "-z", "origin/main...HEAD").split("\0")
    entries = list(zip(diff[0::2], diff[1::2]))
    actual = {name: status for status, name in entries}
    if len(actual) != len(entries) or any(actual.get(name) != status for name, status in MAILCHIMP_FILES.items()):
        raise ValueError("Mailchimp behavior change inventory mismatch")
    maintenance = {name: status for status, name in entries if name in MAILCHIMP_MAINTENANCE}
    if (maintenance.get("scripts/sandbox_check.py") != "M"
            or maintenance.get("scripts/tests/test_mailchimp_script_approval.py") != "A"
            or any(status not in {"A", "M"} for status in maintenance.values())
            or actual != {**MAILCHIMP_FILES, **maintenance}):
        raise ValueError("Mailchimp candidate contains missing or unauthorized maintenance or other changes")
    expected = set(MAILCHIMP_FILES if purpose == "mailchimp-script-preview" else maintenance)
    files = record["files"]
    if not isinstance(files, list):
        raise ValueError("Mailchimp approval needs an exact file inventory")
    approved = {}
    for item in files:
        if (not isinstance(item, dict) or set(item) != {"path", "mode", "working_mode", "sha256"}
                or not isinstance(item["path"], str) or item["path"] not in expected
                or item["path"] in approved or item["mode"] != "100644"
                or not isinstance(item["working_mode"], str) or not re.fullmatch(r"0[0-7]{3}", item["working_mode"])
                or int(item["working_mode"], 8) & 0o133
                or not isinstance(item["sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", item["sha256"])):
            raise ValueError("invalid or duplicate Mailchimp file inventory")
        approved[item["path"]] = (item["sha256"], int(item["working_mode"], 8))
    if set(approved) != expected:
        raise ValueError("Mailchimp approval needs the exact file inventory")
    for name, (digest, working_mode) in approved.items():
        target = ROOT / name
        baseline = git("ls-tree", "origin/main", "--", name)
        if (any(p.is_symlink() for p in (target, *target.parents)) or not target.is_file()
                or stat.S_IMODE(target.stat().st_mode) != working_mode
                or not git("ls-tree", "HEAD", "--", name).startswith("100644 ")
                or (baseline and not baseline.startswith("100644 "))):
            raise ValueError(f"{name}: expected committed and working regular mode 100644")
        committed = subprocess.run(["git", "-C", str(ROOT), "show", f"HEAD:{name}"],
                                   check=True, capture_output=True).stdout
        if hashlib.sha256(committed).hexdigest() != digest or target.read_bytes() != committed:
            raise ValueError(f"{name}: reviewed digest must match committed and working bytes")
    return approved


HERO_CSS = "assets/css/release-home.css"
HERO_SCRIPT = "assets/js/hero-slideshow.js"
HERO_SOURCE_SHA256 = "7b61ae81b9bd7f6a7cecc23f8a8f6c58a4fb1ebbc7e46fffc0499ca4f6e41643"
HERO_PUBLICATION_SOURCE_SHA256 = "c99b405655561a1af8a7ecbb0afa2fbe116bc1151ab567e00edcd36bc6defa71"
HERO_BASE_COMMIT = "09a9d89b86586e9779454fcdb4911bda62dd03f9"
HERO_AUTHORIZATION_HEAD = "fa6b193ea35c2bface8ddf90074208bd6720f93e"
HERO_TEMPLATE = "_includes/pages/home.html"
HERO_TEMPLATE_BASE_SHA256 = "f74d592ded8bfa7196061e8044040c86171f7d65118a145ea794d1212657c762"
HERO_TEMPLATE_SHA256 = "b183e0c0d4c36016a195709273bdc387153c4aed59230cab9a8dd2162d1463e8"
HERO_DATA = "_data/hero.yml"
HERO_DATA_SHA256 = "46f404c057fe2faf2ad9190734006a236654e651cf8257305ef0ef69dd85ecad"
# Supplied prepared-manifest hashes; changing these requires independent review.
HERO_PHOTO_SHA256 = {
    "assets/img/hero/heather-eidson-meetup-01.jpg": "99cd6be7fc893dcbff422c11e34d011823017f6b1932911aea501860b66fef29",
    "assets/img/hero/heather-eidson-meetup-02.jpg": "ee6551ec55a55b2a17ece23c2a9f8191d1175c771433e5c27251e7fdffc2f913",
    "assets/img/hero/heather-eidson-meetup-03.jpg": "c1623e1bd8efeb5dc5c1402888bce134f362d61668bd9493a2aecb901ac02f58",
    "assets/img/hero/heather-eidson-meetup-04.jpg": "5fa69917710f58ef552a5dd5c2fdf254dc8a13632e4b9be342668a8c8cdf942a",
    "assets/img/hero/heather-eidson-meetup-05.jpg": "a5964e4b5559d704c22f38f28c68dd03c0ea1841467be20299cd87b7cb917ed8",
    "assets/img/hero/heather-eidson-meetup-06.jpg": "2351890bf401c1f4066d413669bfad8e83682458678e6090aaff06fa7f9bf56f",
    "assets/img/hero/heather-eidson-meetup-07.jpg": "8d04500a427513b1f7cc5cb7b3aae2a4e018829ab003929f12ec5491aa61c0cf",
    "assets/img/hero/heather-eidson-meetup-08.jpg": "01b7ceaf333a501ea3d99acb550ebd99f338c9a67a84a2f8cf87e3e192b744e4",
    "assets/img/hero/heather-eidson-meetup-09.jpg": "f4a232facbc5297a5556a1b1a947d3ac8ad9a99608ae675addc48edc81a591e1",
    "assets/img/hero/heather-eidson-meetup-10.jpg": "f1cf0c8d9aa8c5b304f1e7f0ca2876f1285b39d1eef7daf36283951698d983c7",
}
HERO_REVIEWED_SHA256 = {
    HERO_CSS: "ba6e19296d74cedd93468847b89538cf7fa0e61d37ee683d3af17ff4fdb87a2c",
    HERO_SCRIPT: "3963b9f166e4a22dcac0aa9410a3366279889257d9dcf2c32cb6532b797fd92a",
}
HERO_PAGES = ["index.html", "es/index.html"]
HERO_ROUTES = ["/", "/es/"]
HERO_OLD_LINK = "  {%- if page.url == '/home/voter-poll/' or page.url == '/es/encuesta/' %}\n"
HERO_NEW_LINK = ("  {%- if page.url == '/' or page.url == '/es/' %}\n"
                 "  <link rel=\"stylesheet\" href=\"{{ '/assets/css/release-home.css' | relative_url }}\">\n"
                 "  {%- elsif page.url == '/home/voter-poll/' or page.url == '/es/encuesta/' %}\n")
HERO_OLD_BODY = "{% if page.url == '/home/voter-poll/' or page.url == '/es/encuesta/' %} release-poll"
HERO_NEW_BODY = "{% if page.url == '/' or page.url == '/es/' %} release-home{% elsif page.url == '/home/voter-poll/' or page.url == '/es/encuesta/' %} release-poll"
HERO_MAINTENANCE = frozenset({
    "scripts/sandbox_check.py", "scripts/tests/test_homepage_hero_approval.py", "scripts/tests/test_hero_slideshow.py",
    "docs/agents/fabian-website.md", "docs/agents/fabian-website-cards.md",
    "docs/help/team-help.md", "docs/help/team-help.pdf", "docs/help/reviewed-sources.json",
})
# Fail closed until an independent review of the final non-checker inventory.
# The source manifest refers back to this checker, so pin its other entries
# canonically and bind its exact bytes via the separately attested record.
HERO_MAINTENANCE_INVENTORY_SHA256 = "4473e1763738e3c7059b16691fa570fa99682720f2f78fdead1bc8841443dff1"

# This is the exact original human approval record, not a new approval or vote.
VIDEO_APPROVAL_SHA256 = "e2881eb4e9f724f69290d033ae9bf5efef9e50ace29f0f1435b175b09075a30f"
VIDEO_SOURCE_SHA256 = "beebcaf5faf1610228ad02fd04622426a31aecf02f1177a8ae565a7a918bcc7a"
VIDEO_CHECKOUT = "/home/german/fabian-workspaces/homepage-hero-heather"
VIDEO_AUTHORIZATION_HEAD = "959fa91be86ad0fe5feb852dda21469bde323fad"
VIDEO_TEMPLATE_SHA256 = "2f8e069bf9b3d2f14d37f9c825b001a1efcbf0b8dee3a9956d709a37f65b03eb"
VIDEO_FILES = {
    "home/video/index.html": "6e7dc095d395300bcc19230ae4ae9010dc54b0ec910051dca6eb3133a90be267",
    "es/video/index.html": "d56fa9c2c2a2fbdb776248ec7ecc5dc5dcbec51cbf15b80053efcd629248f5ff",
    "assets/img/share-video-en.png": "9718c494e5974ca12d9a797d15e51fca696ce302c62c439548844f130934d8a6",
    "assets/img/share-video-es.png": "fe86fa77a6821803c231694cc44b58471c9297fc8c5db4690e9f8bb07986b7cd",
}
VIDEO_START = b'<section class="hm-section hm-section--white" aria-labelledby="video-title">'
VIDEO_END = b'<section class="hm-section hm-section--cream" id="the-problem"'


def load_youtube_approval(filename, base, sandbox_url):
    if not filename:
        return False
    path = Path(filename).absolute()
    if any(p.is_symlink() for p in (path, *path.parents)) or path.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError("YouTube approval must be outside checkout with no symlinks")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
            raise ValueError("YouTube approval must be operator-owned regular mode 0600")
        raw = stream.read()
    if hashlib.sha256(raw).hexdigest() != VIDEO_APPROVAL_SHA256:
        raise ValueError("YouTube approval bytes differ from the verified original provenance")
    record = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_json_fields)
    source_keys = {"channel_id", "authorizer_id", "question_ts", "answer_ts", "answer"}
    keys = source_keys | {"purpose", "video_url", "video_id", "scope"}
    if (not isinstance(record, dict) or set(record) != keys
            or not all(isinstance(record[key], str) for key in keys)
            or record["purpose"] != "youtube-embed-exception-for-video-preview-and-safety-checks"
            or record["video_url"] != "https://youtu.be/EMAzDgqHdYI"
            or record["video_id"] != "EMAzDgqHdYI"
            or record["scope"] != "Only this video’s YouTube player and necessary safety checks; preserve hero and normal team vote. No approval to bypass vote."
            or hashlib.sha256(json.dumps({key: record[key] for key in source_keys}, sort_keys=True,
                                         separators=(",", ":")).encode()).hexdigest() != VIDEO_SOURCE_SHA256
            or str(ROOT.resolve()) != VIDEO_CHECKOUT or base != "origin/main"):
        raise ValueError("YouTube approval schema, provenance or exact checkout mismatch")
    if (git("branch", "--show-current").strip() != "sandbox/homepage-hero-heather"
            or git("rev-parse", "origin/main^{commit}").strip() != HERO_BASE_COMMIT
            or git("merge-base", "origin/main", "HEAD").strip() != HERO_BASE_COMMIT
            or subprocess.run(["git", "-C", str(ROOT), "merge-base", "--is-ancestor",
                               VIDEO_AUTHORIZATION_HEAD, "HEAD"], capture_output=True).returncode):
        raise ValueError("YouTube approval branch, base or authorization HEAD mismatch")
    if sandbox_url:
        url = urlsplit(sandbox_url)
        if (url.scheme != "https" or url.netloc != "forabrighterevanston.org"
                or url.path.rstrip("/") != "/sandbox/homepage-hero-heather" or url.query or url.fragment):
            raise ValueError("YouTube approval sandbox URL mismatch")
    for name, digest in VIDEO_FILES.items():
        target = ROOT / name
        if (any(p.is_symlink() for p in (target, *target.parents)) or not target.is_file()
                or target.stat().st_mode & 0o111 or target.stat().st_size > MEDIA_MAX_BYTES
                or not git("ls-tree", "HEAD", "--", name).startswith("100644 ")
                or git("ls-tree", "origin/main", "--", name)):
            raise ValueError(f"{name}: approved video file must be a new regular file")
        committed = subprocess.run(["git", "-C", str(ROOT), "show", f"HEAD:{name}"],
                                   check=True, capture_output=True).stdout
        if hashlib.sha256(committed).hexdigest() != digest or target.read_bytes() != committed:
            raise ValueError(f"{name}: video file differs from the exact approved bytes")
    return True


def load_homepage_hero_approval(filename, purpose, base, sandbox_url, review_sha256=None, video=False):
    """Trusted, independently reviewed hashes; never infer approval from assets."""
    if not filename:
        return {}
    path = Path(filename).absolute()
    if any(p.is_symlink() for p in (path, *path.parents)) or path.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError("hero approval must be a private non-symlink file outside the checkout")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
            raise ValueError("hero approval must be operator-owned, regular and mode 0600")
        raw = stream.read()
        if purpose == "homepage-hero-maintenance":
            if (not isinstance(review_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", review_sha256)
                    or hashlib.sha256(raw).hexdigest() != review_sha256):
                raise ValueError("maintenance needs the independently reviewed record SHA-256")
        record = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_json_fields)
    keys = {"version", "purpose", "sandbox_id", "authorizer_id", "source", "checkout",
            "base_commit", "head_commit", "pages", "routes", "scope", "files"}
    if (not isinstance(record, dict) or set(record) != keys or type(record["version"]) is not int
            or record["version"] != 1 or record["purpose"] != purpose
            or purpose not in {"homepage-hero-assets", "homepage-hero-maintenance"}
            or record["sandbox_id"] != "homepage-hero-heather"
            or not isinstance(record["authorizer_id"], str) or not isinstance(record["source"], dict)
            or set(record["source"]) != {"channel_id", "message_ts", "question_ts"}
            or not all(isinstance(value, str) for value in record["source"].values())
            or hashlib.sha256(json.dumps({"authorizer_id": record["authorizer_id"], "source": record["source"]},
                                        sort_keys=True, separators=(",", ":")).encode()).hexdigest() != HERO_SOURCE_SHA256
            or record["checkout"] != str(ROOT.resolve()) or base != "origin/main"
            or git("branch", "--show-current").strip() != "sandbox/homepage-hero-heather"
            or record["pages"] != HERO_PAGES or record["routes"] != HERO_ROUTES
            or record["scope"] != ".release-home"):
        raise ValueError("hero approval schema, provenance, scope, checkout or sandbox does not match")
    current_base = git("rev-parse", "--verify", "origin/main^{commit}").strip()
    if (current_base != HERO_BASE_COMMIT or record["base_commit"] != current_base or record["head_commit"] != git("rev-parse", "HEAD^{commit}").strip()
            or git("merge-base", "origin/main", "HEAD").strip() != current_base):
        raise ValueError("hero approval must bind current base, HEAD and merge base")
    if git("status", "--porcelain=v1", "-z", "--untracked-files=all"):
        raise ValueError("hero approval requires a clean committed checkout and index")
    if any(not entry.startswith("H ") for entry in git("ls-files", "-v", "-z").split("\0") if entry):
        raise ValueError("hero approval forbids hidden index entries")
    if git("ls-files", "--others", "--ignored", "--exclude-standard", "--", "assets/js/"):
        raise ValueError("hero approval forbids ignored untracked scripts")
    if git("ls-files", "--others", "--ignored", "--exclude-standard", "--", *MEDIA_DIRS):
        raise ValueError("hero approval forbids ignored untracked media")
    if sandbox_url:
        url = urlsplit(sandbox_url)
        if (url.scheme != "https" or url.netloc != "forabrighterevanston.org"
                or url.path.rstrip("/") != "/sandbox/homepage-hero-heather" or url.query or url.fragment):
            raise ValueError("hero approval sandbox URL does not match")
    allowed = frozenset({HERO_CSS, HERO_SCRIPT}) if purpose == "homepage-hero-assets" else HERO_MAINTENANCE
    approved = nov16_inventory(record, allowed)
    if purpose == "homepage-hero-maintenance":
        independent_inventory = {name: digest for name, digest in approved.items()
                                 if name != "scripts/sandbox_check.py"}
        manifest_path = ROOT / "docs/help/reviewed-sources.json"
        if any(p.is_symlink() for p in (manifest_path, *manifest_path.parents)) or not manifest_path.is_file():
            raise ValueError("maintenance source manifest must be a regular file")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"), object_pairs_hook=unique_json_fields)
        if (not isinstance(manifest, dict)
                or manifest.pop("scripts/sandbox_check.py", None) != approved["scripts/sandbox_check.py"]):
            raise ValueError("maintenance source manifest must bind the approved checker SHA-256")
        independent_inventory["docs/help/reviewed-sources.json"] = hashlib.sha256(
            json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        inventory_digest = hashlib.sha256(json.dumps(independent_inventory, sort_keys=True,
                                                     separators=(",", ":")).encode()).hexdigest()
        if inventory_digest != HERO_MAINTENANCE_INVENTORY_SHA256:
            raise ValueError("maintenance requires the independently pinned maintenance inventory")
    if purpose == "homepage-hero-assets":
        if approved != HERO_REVIEWED_SHA256:
            raise ValueError("hero asset hashes must match the independently reviewed pinned bytes")
        for name, digest in ((HERO_TEMPLATE, HERO_TEMPLATE_SHA256), (HERO_DATA, HERO_DATA_SHA256)):
            target = ROOT / name
            if (any(p.is_symlink() for p in (target, *target.parents)) or not target.is_file()
                    or target.stat().st_mode & 0o111
                    or not git("ls-tree", "HEAD", "--", name).startswith("100644 ")
                    or not git("ls-tree", "origin/main", "--", name).startswith("100644 ")):
                raise ValueError(f"{name}: reviewed hero input must be a regular existing file")
            content = subprocess.run(["git", "-C", str(ROOT), "show", f"HEAD:{name}"],
                                     check=True, capture_output=True).stdout
            if name == HERO_TEMPLATE and video:
                if (hashlib.sha256(content).hexdigest() != VIDEO_TEMPLATE_SHA256
                        or content.count(VIDEO_START) != 1 or content.count(VIDEO_END) != 1):
                    raise ValueError("video discovery template differs from approved bytes")
                start, end = content.index(VIDEO_START), content.index(VIDEO_END)
                if end <= start or hashlib.sha256(content[:start] + content[end:]).hexdigest() != digest:
                    raise ValueError("video discovery must preserve the entire reviewed hero template")
            elif hashlib.sha256(content).hexdigest() != digest:
                raise ValueError(f"{name}: hero input must match independently reviewed exact bytes")
            if target.read_bytes() != content:
                raise ValueError(f"{name}: hero input must match independently reviewed exact bytes")
        # Parse a deliberately narrow YAML subset identically with and without PyYAML.
        # Reject extra keys, aliases, foreign paths, duplicates and unsafe CSS values.
        try:
            lines = [line for line in (ROOT / HERO_DATA).read_text(encoding="ascii").splitlines()
                     if line and not line.startswith("#")]
        except UnicodeError as error:
            raise ValueError("hero photo records must use the strict ASCII format") from error
        if len(lines) != 4 * len(HERO_PHOTO_SHA256):
            raise ValueError("hero photo records must contain exactly the approved inventory")
        names = []
        for offset in range(0, len(lines), 4):
            file = re.fullmatch(r"- file: (heather-eidson-meetup-[0-9]{2}\.jpg)", lines[offset])
            # CSS has exact attribute selectors for canonical 0% through 100%.
            position = re.fullmatch(r'  position: "(0|[1-9][0-9]?|100)% (0|[1-9][0-9]?|100)%"', lines[offset + 1])
            width = re.fullmatch(r"  width: ([1-9][0-9]{0,3})", lines[offset + 2])
            height = re.fullmatch(r"  height: ([1-9][0-9]{0,3})", lines[offset + 3])
            if (not file or not position or not width or not height
                    or any(int(value) > 100 for value in position.groups())
                    or int(width.group(1)) > 1600 or int(height.group(1)) > 1600):
                raise ValueError("hero photo record has unsafe file, position or dimensions")
            names.append("assets/img/hero/" + file.group(1))
        if names != list(HERO_PHOTO_SHA256):
            raise ValueError("hero photo records must list the approved local files in order")
        for lang, old_credit, new_credit in (
                ("en", b"  photo_credit: Photo by Joerg Metzner\n", b"  photo_credit: Photos by Heather Eidson\n"),
                ("es", b"  photo_credit: Foto de Joerg Metzner\n", b"  photo_credit: Fotos de Heather Eidson\n")):
            name = f"_data/i18n/{lang}.yml"
            original = subprocess.run(["git", "-C", str(ROOT), "show", f"origin/main:{name}"],
                                      check=True, capture_output=True).stdout
            current = subprocess.run(["git", "-C", str(ROOT), "show", f"HEAD:{name}"],
                                     check=True, capture_output=True).stdout
            target = ROOT / name
            if (original.count(old_credit) != 1 or current != original.replace(old_credit, new_credit, 1)
                    or any(p.is_symlink() for p in (target, *target.parents)) or not target.is_file()
                    or target.stat().st_mode & 0o111
                    or not git("ls-tree", "HEAD", "--", name).startswith("100644 ")
                    or not git("ls-tree", "origin/main", "--", name).startswith("100644 ")
                    or target.read_bytes() != current):
                raise ValueError(f"{name}: homepage translation must match base except the exact photo credit")
        original_template = subprocess.run(["git", "-C", str(ROOT), "show", f"origin/main:{HERO_TEMPLATE}"],
                                           check=True, capture_output=True).stdout
        if hashlib.sha256(original_template).hexdigest() != HERO_TEMPLATE_BASE_SHA256:
            raise ValueError("hero template baseline differs from reviewed current main")
        layout = git_show("origin/main", "_layouts/default.html")
        if (layout is None or layout.count(HERO_OLD_LINK) != 1 or layout.count(HERO_OLD_BODY) != 1
                or git_show("HEAD", "_layouts/default.html") != layout.replace(HERO_OLD_LINK, HERO_NEW_LINK, 1).replace(HERO_OLD_BODY, HERO_NEW_BODY, 1)):
            raise ValueError("hero stylesheet/wrapper requires the exact two-route layout change and no other layout edits")
        diff = git("diff", "--no-renames", "--name-status", "-z", "origin/main...HEAD").split("\0")
        entries = list(zip(diff[0::2], diff[1::2]))
        images = {name: status for status, name in entries if name.startswith(MEDIA_DIRS)}
        expected_images = {name: "A" for name in HERO_PHOTO_SHA256}
        if video:
            expected_images.update({name: "A" for name in VIDEO_FILES if name.startswith(MEDIA_DIRS)})
        if images != expected_images:
            raise ValueError("hero photo image change inventory must be exactly the ten approved additions")
        for name, digest in HERO_PHOTO_SHA256.items():
            target = ROOT / name
            if (any(p.is_symlink() for p in (target, *target.parents)) or not target.is_file()
                    or target.stat().st_mode & 0o111 or target.stat().st_size > MEDIA_MAX_BYTES
                    or not git("ls-tree", "HEAD", "--", name).startswith("100644 ")
                    or git("ls-tree", "origin/main", "--", name)):
                raise ValueError(f"{name}: approved photo must be a new regular non-executable file")
            committed = subprocess.run(["git", "-C", str(ROOT), "show", f"HEAD:{name}"],
                                       check=True, capture_output=True).stdout
            if hashlib.sha256(committed).hexdigest() != digest or target.read_bytes() != committed:
                raise ValueError(f"{name}: photo must match the supplied pinned bytes")
        for status, name in entries:
            if name.startswith(TEMPLATE_DIRS) and name not in {"_layouts/default.html", "_includes/pages/home.html"}:
                raise ValueError(f"{name}: other template changes require separate review")
        for name, route in zip(HERO_PAGES, HERO_ROUTES):
            original_bytes = subprocess.run(["git", "-C", str(ROOT), "show", f"origin/main:{name}"],
                                            check=True, capture_output=True).stdout
            current_bytes = subprocess.run(["git", "-C", str(ROOT), "show", f"HEAD:{name}"],
                                           check=True, capture_output=True).stdout
            loader = b"scripts: [home.js]\n"
            new_loader = b"scripts: [home.js, hero-slideshow.js]\n"
            target = ROOT / name
            if (original_bytes.count(loader) != 1 or not original_bytes.startswith(b"---\n")
                    or loader not in original_bytes.split(b"\n---\n", 1)[0] + b"\n"
                    or current_bytes != original_bytes.replace(loader, new_loader, 1)
                    or any(p.is_symlink() for p in (target, *target.parents))
                    or not target.is_file() or target.stat().st_mode & 0o111
                    or not git("ls-tree", "HEAD", "--", name).startswith("100644 ")
                    or not git("ls-tree", "origin/main", "--", name).startswith("100644 ")
                    or target.read_bytes() != current_bytes):
                raise ValueError(f"{name}: homepage must match base bytes except the exact approved loader")
            original = git_show("origin/main", name)
            current = git_show("HEAD", name)
            if original is None or current is None:
                raise ValueError("both existing homepage loaders are required")
            old = parse_front_matter(split_front_matter(original)[0])
            new = parse_front_matter(split_front_matter(current)[0])
            if (not isinstance(old.get("scripts"), list) or new.get("scripts") != old["scripts"] + ["hero-slideshow.js"]
                    or page_url(name, new) != route):
                raise ValueError("hero script must load exactly once on both approved homepage routes")
    for name, digest in approved.items():
        target = ROOT / name
        baseline = git("ls-tree", "origin/main", "--", name)
        if (any(p.is_symlink() for p in (target, *target.parents)) or not target.is_file()
                or target.stat().st_mode & 0o111
                or not git("ls-tree", "HEAD", "--", name).startswith("100644 ")
                or (baseline and not baseline.startswith("100644 "))
                or (name == HERO_SCRIPT and baseline)
                or git("diff", "--cached", "--name-only", "HEAD", "--", name)):
            raise ValueError(f"{name}: requires regular non-executable committed and unstaged file")
        committed = subprocess.run(["git", "-C", str(ROOT), "show", f"HEAD:{name}"],
                                   check=True, capture_output=True).stdout
        if hashlib.sha256(committed).hexdigest() != digest or target.read_bytes() != committed:
            raise ValueError(f"{name}: reviewed hash must match committed and working bytes")
        if name == HERO_CSS:
            problem = scoped_css_problem(committed.decode("utf-8"), ".release-home")
            if problem or len(committed) > MEDIA_MAX_BYTES:
                raise ValueError(f"{name}: {problem or 'CSS exceeds 5 MB'}")
    # Compare the entire candidate tree to the pinned merged main, not just
    # media/templates or paths covered by the two approval records.  Normal
    # editable content is not a separate authorization for this exception.
    additions = {HERO_SCRIPT, *HERO_PHOTO_SHA256,
                 "scripts/tests/test_homepage_hero_approval.py", "scripts/tests/test_hero_slideshow.py"}
    if video:
        additions.update(VIDEO_FILES)
    modifications = {HERO_CSS, HERO_TEMPLATE, HERO_DATA, "_layouts/default.html",
                     "_data/i18n/en.yml", "_data/i18n/es.yml", *HERO_PAGES,
                     *(HERO_MAINTENANCE - additions)}
    expected = {**{name: "A" for name in additions}, **{name: "M" for name in modifications}}
    diff = git("diff", "--no-renames", "--name-status", "-z", "origin/main...HEAD").split("\0")
    entries = list(zip(diff[0::2], diff[1::2]))
    actual = {name: status for status, name in entries}
    if len(actual) != len(entries) or actual != expected:
        unexpected = sorted(name for name, status in actual.items() if expected.get(name) != status)
        missing = sorted(name for name, status in expected.items() if actual.get(name) != status)
        raise ValueError(f"hero candidate changed-path inventory mismatch: unexpected/status {unexpected}; missing/status {missing}")
    return approved


def load_hero_publication_safeguards(filename, review_sha256, base, assets, maintenance):
    """Distinct user authorization and independently attested record, not a vote."""
    if not filename:
        if review_sha256:
            raise ValueError("publication review digest without record")
        return False
    if not assets or not maintenance:
        raise ValueError("both original preview approvals are required")
    path = Path(filename).absolute()
    if any(p.is_symlink() for p in (path, *path.parents)) or path.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError("publication record must be outside checkout without symlinks")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
            raise ValueError("publication record must be operator-owned regular mode 0600")
        raw = stream.read()
    if (not isinstance(review_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", review_sha256)
            or hashlib.sha256(raw).hexdigest() != review_sha256):
        raise ValueError("publication requires independently attested record SHA-256")
    record = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_json_fields)
    keys = {"version", "purpose", "sandbox_id", "authorizer_id", "source", "authorization_head",
            "checkout", "base_commit", "head_commit", "pages", "routes", "scope", "files"}
    if (not isinstance(record, dict) or set(record) != keys or type(record["version"]) is not int
            or record["version"] != 1 or record["purpose"] != "homepage-hero-publication-safeguards"
            or record["sandbox_id"] != "homepage-hero-heather"
            or hashlib.sha256(json.dumps({"authorizer_id": record["authorizer_id"], "source": record["source"]},
                                         sort_keys=True, separators=(",", ":")).encode()).hexdigest() != HERO_PUBLICATION_SOURCE_SHA256
            or record["authorization_head"] != HERO_AUTHORIZATION_HEAD
            or record["checkout"] != str(ROOT.resolve()) or base != "origin/main"
            or record["base_commit"] != HERO_BASE_COMMIT
            or record["head_commit"] != git("rev-parse", "HEAD^{commit}").strip()
            or record["pages"] != HERO_PAGES or record["routes"] != HERO_ROUTES
            or record["scope"] != ".release-home"):
        raise ValueError("publication record schema, provenance or binding mismatch")
    if subprocess.run(["git", "-C", str(ROOT), "merge-base", "--is-ancestor",
                       HERO_AUTHORIZATION_HEAD, "HEAD"], capture_output=True).returncode != 0:
        raise ValueError("authorization preview HEAD must be an ancestor of the candidate")
    if nov16_inventory(record, HERO_MAINTENANCE) != maintenance:
        raise ValueError("publication record must bind independently reviewed maintenance bytes")
    return True


def load_poll_copy_approval(filename, sandbox_url=None):
    """One immutable clipboard script, two existing pages, German's exact consent."""
    if not filename:
        return {}
    path = Path(filename).absolute()
    if (any(p.is_symlink() for p in (path, *path.parents))
            or path.resolve().is_relative_to(ROOT.resolve())):
        raise ValueError("poll-copy approval must be a private non-symlink file outside the repository")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "r", encoding="utf-8") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600):
            raise ValueError("poll-copy approval must be operator-owned, regular and mode 0600")
        record = json.load(stream, object_pairs_hook=unique_json_fields)
    expected = {
        "version": 1, "purpose": "poll-copy-sandbox", "sandbox_id": "poll-model-release",
        "authorizer_id": "U0CE2G08ZRC",
        "source": {"channel_id": "C0CEMKENSQ1", "message_ts": "1794242873.127109"},
        "script": {"path": POLL_COPY_SCRIPT, "sha256": POLL_COPY_SHA256},
        "pages": POLL_COPY_PAGES, "routes": POLL_COPY_ROUTES,
    }
    if (not isinstance(record, dict) or record != expected or type(record.get("version")) is not int
            or git("branch", "--show-current").strip() != "sandbox/poll-model-release"):
        raise ValueError("poll-copy approval must match the exact schema, German authorization, digest and sandbox branch")
    if sandbox_url:
        url = urlsplit(sandbox_url)
        if (url.scheme != "https" or url.netloc != "forabrighterevanston.org"
                or url.path.rstrip("/") != "/sandbox/poll-model-release" or url.query or url.fragment):
            raise ValueError("poll-copy approval sandbox does not match deployed URL")
    target = ROOT / POLL_COPY_SCRIPT
    if (any(p.is_symlink() for p in (target, *target.parents)) or not target.is_file()
            or target.stat().st_mode & 0o111
            or not git("ls-tree", "HEAD", "--", POLL_COPY_SCRIPT).startswith("100644 ")):
        raise ValueError("poll-copy requires a regular non-executable 100644 committed script; no deletions")
    committed = subprocess.run(["git", "-C", str(ROOT), "show", f"HEAD:{POLL_COPY_SCRIPT}"],
                               check=True, capture_output=True).stdout
    if (hashlib.sha256(committed).hexdigest() != POLL_COPY_SHA256
            or hashlib.sha256(target.read_bytes()).hexdigest() != POLL_COPY_SHA256):
        raise ValueError("poll-copy SHA-256 must match both committed revision and working bytes")
    return record


def scoped_css_problem(text, scope, prefix=False):
    """Conservative CSS subset: scoped selectors, declarations, media/supports only.

    No escape syntax, fetches, imports, global keyframes or executable legacy CSS.
    This is a safety boundary, not a complete CSS parser or visual review.
    """
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    if re.search(r"\\|url\s*\(|@import|expression\s*\(|javascript|behavior\s*:|-moz-binding|<", text, re.I):
        return "CSS contains escapes, external resources or unsafe syntax"
    # Mask strings so quoted braces cannot change the structural parser.
    text = re.sub(r'''"[^"\n]*"|'[^'\n]*' ''', '"value"', text, flags=re.X)

    def scoped_selector(selector):
        selector = selector.strip()
        head = re.match(re.escape(scope) + (r"[-\w]*" if prefix else "") + r"(?=[\s.#:\[>]|$)", selector)
        if not head or "||" in selector:
            return False
        # Remove attribute/function interiors before finding the first combinator.
        # A sibling of the wrapper escapes scope; siblings of its descendants do not.
        tail = selector[head.end():]
        previous = None
        while tail != previous:
            previous = tail
            tail = re.sub(r"\([^()]*\)|\[[^\[\]]*\]", "", tail)
        combinator = re.search(r"[\s>+~]", tail)
        return not combinator or not tail[combinator.start():].lstrip().startswith(("+", "~"))

    def rules(source):
        while source.strip():
            opening = source.find("{")
            if opening < 0:
                return False
            head = source[:opening].strip()
            depth, end = 1, opening + 1
            while end < len(source) and depth:
                depth += (source[end] == "{") - (source[end] == "}")
                end += 1
            if depth:
                return False
            body = source[opening + 1:end - 1]
            source = source[end:]
            if head.startswith("@"):
                if not re.fullmatch(r"@(media|supports)\b[^{};]+", head, re.I) or not rules(body):
                    return False
            else:
                if not head or any(not scoped_selector(s) for s in head.split(",")) or "{" in body or "}" in body:
                    return False
        return True

    return None if rules(text) else "every CSS selector must start with the approved page scope; only media/supports nesting is allowed"


def ics_problem(text):
    """Plain single-event iCalendar text with a fixed set of harmless properties."""
    lines = text.replace("\r\n", "\n").rstrip("\n").split("\n")
    if not text.isascii() or len(text) > 4000 or lines[:1] != ["BEGIN:VCALENDAR"] or lines[-1:] != ["END:VCALENDAR"]:
        return "calendar files must be short ASCII iCalendar text"
    for line in lines:
        name = re.split(r"[:;]", line, maxsplit=1)[0]
        if line.startswith((" ", "\t")) or name not in ICS_PROPERTIES:
            return f"calendar property not allowed: {name or line[:20]}"
        if name in {"BEGIN", "END"} and line.split(":", 1)[1] not in {"VCALENDAR", "VEVENT"}:
            return "calendar files may contain one plain event only"
        if name == "URL" and not line.startswith("URL:https://forabrighterevanston.org/"):
            return "calendar links must point to forabrighterevanston.org"
    if sum(line == "BEGIN:VEVENT" for line in lines) != 1:
        return "calendar files may contain one plain event only"
    return None


def workbook_problem(target):
    """Inspect OOXML without executing formulas, resaving or trusting its extension."""
    try:
        with zipfile.ZipFile(target) as archive:
            entries = archive.infolist()
            names = [entry.filename for entry in entries]
            if len(names) != len(set(names)) or sum(e.file_size for e in entries) > 100 * 1024 * 1024:
                return "duplicate ZIP entries or excessive expanded workbook size"
            for entry in entries:
                name = entry.filename.lower()
                if (not entry.is_dir() and not name.endswith(".rels")
                        and Path(name).suffix not in {".xml", ".png", ".jpg", ".jpeg", ".gif", ".emf", ".wmf"}
                        and not re.fullmatch(r"xl/printersettings/printersettings[0-9]+\.bin", name)):
                    return "unsupported packaged binary or executable file"
                if (name.startswith("/") or ".." in name.split("/") or "\\" in name or entry.flag_bits & 1
                        or re.search(r"vba|macrosheet|dialogsheet|activex|embedding|externallink|customui", name)):
                    return "macros, embedded code/objects, external workbooks or unsafe ZIP entries"
                if name.endswith((".xml", ".rels")):
                    content = archive.read(entry)
                    if b"<!DOCTYPE" in content.upper() or b"<!ENTITY" in content.upper():
                        return "unsafe XML declarations"
                    tree = ET.fromstring(content)
                    for node in tree.iter():
                        if ("macroenabled" in str(node.attrib).lower() or "vbaproject" in str(node.attrib).lower()
                                or node.attrib.get("TargetMode", "").lower() == "external"):
                            return "macro-enabled content or external relationships"
                        if node.tag.rsplit("}", 1)[-1] == "f" and re.search(
                                r"\[|\||\b(?:WEBSERVICE|RTD|CALL|EXEC|REGISTER(?:\.ID)?)\s*\(", node.text or "", re.I):
                            return "external or executable formula"
            if not {"[Content_Types].xml", "xl/workbook.xml", "_rels/.rels"}.issubset(names):
                return "not an OOXML workbook"
            content_types = archive.read("[Content_Types].xml")
            if b"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml" not in content_types:
                return "not a macro-free XLSX workbook"
    except (OSError, zipfile.BadZipFile, ET.ParseError, RuntimeError, ValueError):
        return "invalid or unreadable XLSX archive"
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="origin/main", help="what the sandbox is compared to (default origin/main)")
    ap.add_argument("--url", help="deployed sandbox address, e.g. https://forabrighterevanston.org/sandbox/faq-page/")
    ap.add_argument("--approval-file", help="operator-owned private sandbox-review authorization JSON, outside the repository")
    ap.add_argument("--maintenance-approval-file", help="separate German-only private delegation-maintenance or poll-copy-maintenance authorization JSON")
    ap.add_argument("--poll-copy-approval-file", help="German-only private hash-bound poll-copy-sandbox authorization JSON")
    ap.add_argument("--deletion-approval-file", help="German-only private exact nov16 page-deletion authorization JSON")
    ap.add_argument("--nov16-maintenance-approval-file", help="German-only private exact nov16 checker-maintenance authorization JSON")
    ap.add_argument("--letter-vote-approval-file", help="private exact bilingual letter-copy approval with date, delegation and removal provenance")
    ap.add_argument("--letter-vote-maintenance-approval-file", help="private exact letter-vote checker-maintenance approval JSON")
    ap.add_argument("--hearing-approval-file", help="private exact closure-hearings authorization and maintenance record")
    ap.add_argument("--letter-dates-preview-approval-file", help="private exact letter date preview record; not publication approval")
    ap.add_argument("--letter-dates-preview-review-sha256", help="independently reviewed SHA-256 of the exact preview record")
    ap.add_argument("--numbers-preview-approval-file", help="private exact Numbers combined preview record")
    ap.add_argument("--numbers-preview-review-sha256", help="independently reviewed SHA-256 of the Numbers record")
    ap.add_argument("--kids-preview-approval-file", help="private exact Kids combined preview record")
    ap.add_argument("--kids-preview-review-sha256", help="independently reviewed SHA-256 of the Kids record")
    ap.add_argument("--kids-headline-preview-approval-file", help="private exact Kids headline preview record")
    ap.add_argument("--kids-headline-preview-review-sha256", help="independently reviewed SHA-256 of the headline record")
    ap.add_argument("--numbers-zip-preview-approval-file", help="private exact Numbers ZIP preview record")
    ap.add_argument("--numbers-zip-preview-review-sha256", help="independently reviewed SHA-256 of the ZIP record")
    ap.add_argument("--numbers-revision-preview-approval-file", help="private exact Numbers revision preview record")
    ap.add_argument("--numbers-revision-preview-review-sha256", help="independently reviewed SHA-256 of the revision record")
    ap.add_argument("--kids-graphic-preview-approval-file", help="private exact Kids graphic preview record")
    ap.add_argument("--kids-graphic-preview-review-sha256", help="independently reviewed SHA-256 of the graphic record")
    ap.add_argument("--enrollment-preview-approval-file", help="private exact Enrollment preview record")
    ap.add_argument("--enrollment-preview-review-sha256", help="independently reviewed SHA-256 of the Enrollment record")
    ap.add_argument("--numbers-new-revision-preview-approval-file", help="private exact Numbers new revision preview record")
    ap.add_argument("--numbers-new-revision-preview-review-sha256", help="independently reviewed SHA-256 of the Numbers new revision record")
    ap.add_argument("--numbers-home-preview-approval-file", help="private exact Numbers home preview record")
    ap.add_argument("--numbers-home-preview-review-sha256", help="independently reviewed SHA-256 of the Numbers home record")
    ap.add_argument("--kids-home-removal-preview-approval-file", help="private exact Kids home removal preview record")
    ap.add_argument("--kids-home-removal-preview-review-sha256", help="independently reviewed SHA-256 of the removal record")
    ap.add_argument("--mobile-preview-approval-file", help="private exact mobile preview record")
    ap.add_argument("--mobile-preview-review-sha256", help="independently reviewed SHA-256 of the mobile preview record")
    ap.add_argument("--kids-refresh-preview-approval-file", help="private exact Kids revision preview record")
    ap.add_argument("--kids-refresh-preview-review-sha256", help="independently reviewed SHA-256 of the Kids revision record")
    ap.add_argument("--kids-dec10-preview-approval-file", help="private exact Kids Dec10 preview record")
    ap.add_argument("--kids-dec10-preview-review-sha256", help="independently reviewed SHA-256 of Kids Dec10 record")
    ap.add_argument("--kids-vulnerable-preview-approval-file", help="private exact Kids vulnerable preview record")
    ap.add_argument("--kids-vulnerable-preview-review-sha256", help="independently reviewed SHA-256 of Kids vulnerable record")
    ap.add_argument("--home-fullwidth-preview-approval-file", help="private exact full-width preview record")
    ap.add_argument("--home-fullwidth-preview-review-sha256", help="independently reviewed SHA-256 of full-width record")
    ap.add_argument("--dec14-vote-preview-approval-file", help="private exact Dec14 preview record")
    ap.add_argument("--dec14-vote-preview-review-sha256", help="independently reviewed SHA-256 of Dec14 record")
    ap.add_argument("--enrollment-dec11-preview-approval-file", help="private exact revised Enrollment preview record")
    ap.add_argument("--enrollment-dec11-preview-review-sha256", help="independently reviewed SHA-256 of revised Enrollment record")
    ap.add_argument("--enrollment-hero-preview-approval-file", help="private exact Enrollment hero preview record")
    ap.add_argument("--enrollment-hero-preview-review-sha256", help="independently reviewed SHA-256 of Enrollment hero record")
    ap.add_argument("--visual-preview-approval-file", help="private exact combined visual preview record")
    ap.add_argument("--visual-preview-review-sha256", help="independently reviewed SHA-256 of combined visual record")
    ap.add_argument("--icons1967-preview-approval-file", help="private exact 1967 icon preview record")
    ap.add_argument("--icons1967-preview-review-sha256", help="independently reviewed SHA-256 of 1967 icon record")
    ap.add_argument("--numbers-moved-preview-approval-file", help="private exact bilingual Numbers Moved preview record")
    ap.add_argument("--numbers-moved-preview-review-sha256", help="independently reviewed SHA-256 of Numbers Moved record")
    ap.add_argument("--urgent-home-preview-approval-file", help="private exact urgent-home preview record")
    ap.add_argument("--urgent-home-preview-review-sha256", help="independently reviewed SHA-256 of urgent-home record")
    ap.add_argument("--home-thumbnail-preview-approval-file", help="private exact thumbnail preview record")
    ap.add_argument("--home-thumbnail-preview-review-sha256", help="independently reviewed SHA-256 of thumbnail preview record")
    ap.add_argument("--postvote-preview-approval-file", help="private exact post-vote preview record")
    ap.add_argument("--postvote-preview-review-sha256", help="independently reviewed SHA-256 of post-vote preview record")
    ap.add_argument("--postvote-cut-preview-approval-file", help="private exact bilingual background removal preview record")
    ap.add_argument("--postvote-cut-preview-review-sha256", help="independently reviewed SHA-256 of cut preview record")
    ap.add_argument("--postvote-reorder-preview-approval-file", help="private exact signup reorder preview record")
    ap.add_argument("--postvote-reorder-preview-review-sha256", help="independently reviewed SHA-256 of reorder preview record")
    ap.add_argument("--fundraising-preview-approval-file", help="private exact fundraising DOCX preview record")
    ap.add_argument("--fundraising-preview-review-sha256", help="independently reviewed SHA-256 of fundraising preview record")
    ap.add_argument("--homepage-hero-approval-file", help="private reviewed homepage hero asset approval JSON")
    ap.add_argument("--homepage-hero-maintenance-approval-file", help="private reviewed homepage hero safety-maintenance approval JSON")
    ap.add_argument("--homepage-hero-maintenance-review-sha256", help="independently reviewed SHA-256 of the exact maintenance record bytes")
    ap.add_argument("--homepage-hero-publication-approval-file", help="separate private publication-safeguards authorization JSON (not a vote)")
    ap.add_argument("--homepage-hero-publication-review-sha256", help="independently attested SHA-256 of exact publication-safeguards record bytes")
    ap.add_argument("--youtube-approval-file", help="original private exact YouTube exception record for the combined hero candidate")
    ap.add_argument("--mailchimp-script-approval-file", help="independently reviewed private preview behavior approval JSON")
    ap.add_argument("--mailchimp-script-maintenance-approval-file", help="separate independently reviewed private preview maintenance approval JSON")
    ap.add_argument("--mailchimp-script-review-sha256", help="out-of-band independently attested SHA-256 of exact behavior record bytes")
    ap.add_argument("--mailchimp-script-maintenance-review-sha256", help="out-of-band independently attested SHA-256 of exact maintenance record bytes")
    ap.add_argument("--json", action="store_true", help="print the report as JSON")
    args = ap.parse_args()

    blocking, warnings, spanish, changes, notes = [], [], [], [], []
    numbers_candidate = subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', NUMBERS_HEAD, 'HEAD'], capture_output=True).returncode == 0
    kids_candidate = subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', KIDS_CANDIDATE, 'HEAD'], capture_output=True).returncode == 0
    headline_candidate = subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', HEADLINE_CANDIDATE, 'HEAD'], capture_output=True).returncode == 0
    zip_candidate = subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', ZIP_CANDIDATE, 'HEAD'], capture_output=True).returncode == 0
    revision_candidate = subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', REVISION_CANDIDATE, 'HEAD'], capture_output=True).returncode == 0
    graphic_candidate = subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', GRAPHIC_CANDIDATE, 'HEAD'], capture_output=True).returncode == 0
    enrollment_candidate = subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', ENROLLMENT_CANDIDATE, 'HEAD'], capture_output=True).returncode == 0
    numbers_new_candidate = subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', NUMBERS_NEW_CANDIDATE, 'HEAD'], capture_output=True).returncode == 0
    numbers_home_candidate = subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', NUMBERS_HOME_CANDIDATE, 'HEAD'], capture_output=True).returncode == 0
    removal_candidate = subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', REMOVAL_CANDIDATE, 'HEAD'], capture_output=True).returncode == 0
    mobile_candidate = subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', MOBILE_CANDIDATE, 'HEAD'], capture_output=True).returncode == 0
    refresh_candidate = subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', REFRESH_CANDIDATE, 'HEAD'], capture_output=True).returncode == 0
    dec10_candidate = subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', DEC10_CANDIDATE, 'HEAD'], capture_output=True).returncode == 0
    vulnerable_candidate = subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', VULNERABLE_CANDIDATE, 'HEAD'], capture_output=True).returncode == 0
    fullwidth_candidate = subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', FULLWIDTH_CANDIDATE, 'HEAD'], capture_output=True).returncode == 0
    numbers = False
    kids = False
    zip_preview = False
    revision_preview = False
    graphic_preview = False
    enrollment_preview = False
    numbers_new_preview = False
    numbers_home_preview = False
    removal_preview = False
    mobile_preview = False
    refresh_preview = False
    dec10_preview = False
    vulnerable_preview = False
    fullwidth_preview = False
    dec14_preview = False
    prefixes = ('letter_dates', 'numbers', 'kids', 'kids_headline', 'numbers_zip', 'numbers_revision',
                'kids_graphic', 'enrollment', 'numbers_new_revision', 'numbers_home', 'kids_home_removal',
                'mobile', 'kids_refresh', 'kids_dec10', 'kids_vulnerable', 'home_fullwidth', 'dec14_vote',
                'enrollment_dec11', 'enrollment_hero', 'visual', 'icons1967', 'numbers_moved', 'urgent_home', 'home_thumbnail')
    prior = [(getattr(args, prefix + '_preview_approval_file'), getattr(args, prefix + '_preview_review_sha256')) for prefix in prefixes]
    fundraising_preview = False
    if args.fundraising_preview_approval_file or args.fundraising_preview_review_sha256:
        try:
            fundraising_preview = load_fundraising_preview(args.fundraising_preview_approval_file,
                args.fundraising_preview_review_sha256, args.base, args.url,
                args.postvote_reorder_preview_approval_file, args.postvote_reorder_preview_review_sha256,
                args.postvote_cut_preview_approval_file, args.postvote_cut_preview_review_sha256,
                args.postvote_preview_approval_file, args.postvote_preview_review_sha256, prior)
        except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            blocking.append(f'Invalid fundraising DOCX preview approval: {error}')
    elif subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', FUNDRAISING_CONTENT, 'HEAD'], capture_output=True).returncode == 0:
        blocking.append('Fundraising DOCX preview requires its separate exact preview record.')
    reorder_preview = False
    if args.postvote_reorder_preview_approval_file or args.postvote_reorder_preview_review_sha256:
        try:
            reorder_preview = load_postvote_reorder_preview(args.postvote_reorder_preview_approval_file,
                args.postvote_reorder_preview_review_sha256, args.base, args.url,
                args.postvote_cut_preview_approval_file, args.postvote_cut_preview_review_sha256,
                args.postvote_preview_approval_file, args.postvote_preview_review_sha256, prior, historical_fundraising=fundraising_preview)
        except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            blocking.append(f'Invalid signup reorder preview approval: {error}')
    elif subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', REORDER_CONTENT, 'HEAD'], capture_output=True).returncode == 0:
        blocking.append('Signup reorder preview requires its separate exact preview record.')
    cut_preview = False
    if args.postvote_cut_preview_approval_file or args.postvote_cut_preview_review_sha256:
        try:
            cut_preview = load_postvote_cut_preview(args.postvote_cut_preview_approval_file,
                args.postvote_cut_preview_review_sha256, args.base, args.url,
                args.postvote_preview_approval_file, args.postvote_preview_review_sha256, prior, historical_reorder=reorder_preview, historical_fundraising=fundraising_preview)
        except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            blocking.append(f'Invalid background cut preview approval: {error}')
    elif subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', CUT_CONTENT, 'HEAD'], capture_output=True).returncode == 0:
        blocking.append('Background cut preview requires its separate exact preview record.')
    postvote_preview = False
    if args.postvote_preview_approval_file or args.postvote_preview_review_sha256:
        try:
            postvote_preview = load_postvote_preview(args.postvote_preview_approval_file, args.postvote_preview_review_sha256, args.base, args.url, prior, historical_cut=cut_preview, historical_reorder=reorder_preview, historical_fundraising=fundraising_preview)
        except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            blocking.append(f'Invalid post-vote preview approval: {error}')
    elif subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', POSTVOTE_CONTENT, 'HEAD'], capture_output=True).returncode == 0:
        blocking.append('Post-vote homepage preview requires its separate exact preview record.')
    thumbnail_preview = False
    if args.home_thumbnail_preview_approval_file or args.home_thumbnail_preview_review_sha256:
        try:
            thumbnail_preview = load_home_thumbnail_preview(args.home_thumbnail_preview_approval_file, args.home_thumbnail_preview_review_sha256, args.base, args.url, historical_postvote=postvote_preview, historical_cut=cut_preview, historical_reorder=reorder_preview, historical_fundraising=fundraising_preview)
        except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            blocking.append(f'Invalid homepage thumbnail preview approval: {error}')
    elif subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', THUMBNAIL_CONTENT, 'HEAD'], capture_output=True).returncode == 0:
        blocking.append('Homepage thumbnail preview requires its separate exact preview record.')
    urgent_home_preview = False
    if args.urgent_home_preview_approval_file or args.urgent_home_preview_review_sha256:
        try:
            urgent_home_preview = load_urgent_home_preview(args.urgent_home_preview_approval_file, args.urgent_home_preview_review_sha256, args.base, args.url, historical_thumbnail=thumbnail_preview, historical_postvote=postvote_preview, historical_cut=cut_preview, historical_reorder=reorder_preview, historical_fundraising=fundraising_preview)
        except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            blocking.append(f'Invalid urgent-home preview approval: {error}')
    elif subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', URGENT_HOME_CONTENT, 'HEAD'], capture_output=True).returncode == 0:
        blocking.append('Urgent homepage preview requires its separate exact preview record.')
    numbers_moved_preview = False
    if args.numbers_moved_preview_approval_file or args.numbers_moved_preview_review_sha256:
        try:
            numbers_moved_preview = load_numbers_moved_preview(args.numbers_moved_preview_approval_file, args.numbers_moved_preview_review_sha256, args.base, args.url, historical_urgent=urgent_home_preview, historical_thumbnail=thumbnail_preview, historical_postvote=postvote_preview, historical_cut=cut_preview, historical_reorder=reorder_preview, historical_fundraising=fundraising_preview)
        except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            blocking.append(f'Invalid Numbers Moved preview approval: {error}')
    elif subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', NUMBERS_MOVED_CONTENT, 'HEAD'], capture_output=True).returncode == 0:
        blocking.append('Numbers Moved content requires its separate exact preview record.')
    icons1967_preview = False
    if args.icons1967_preview_approval_file or args.icons1967_preview_review_sha256:
        try:
            icons1967_preview = load_icons1967_preview(args.icons1967_preview_approval_file, args.icons1967_preview_review_sha256, args.base, args.url, historical_numbers=numbers_moved_preview, historical_urgent=urgent_home_preview, historical_thumbnail=thumbnail_preview, historical_postvote=postvote_preview, historical_cut=cut_preview, historical_reorder=reorder_preview, historical_fundraising=fundraising_preview)
        except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            blocking.append(f'Invalid icons1967 preview approval: {error}')
    elif subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', ICONS1967_CONTENT, 'HEAD'], capture_output=True).returncode == 0:
        blocking.append('1967 icon content requires its separate exact preview record.')
    visual_preview = False
    if args.visual_preview_approval_file or args.visual_preview_review_sha256:
        try:
            visual_preview = load_visual_preview(args.visual_preview_approval_file, args.visual_preview_review_sha256, args.base, args.url, historical_icons=icons1967_preview, historical_numbers=numbers_moved_preview, historical_urgent=urgent_home_preview, historical_thumbnail=thumbnail_preview, historical_postvote=postvote_preview, historical_cut=cut_preview, historical_reorder=reorder_preview, historical_fundraising=fundraising_preview)
        except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            blocking.append(f'Invalid visual preview approval: {error}')
    elif subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', VISUAL_CONTENT, 'HEAD'], capture_output=True).returncode == 0:
        blocking.append('Combined visual content requires its separate exact preview record.')
    enrollment_hero_preview = False
    if args.enrollment_hero_preview_approval_file or args.enrollment_hero_preview_review_sha256:
        try:
            enrollment_hero_preview = load_enrollment_hero_preview(args.enrollment_hero_preview_approval_file,
                args.enrollment_hero_preview_review_sha256, args.base, args.url, historical_visual=visual_preview, historical_icons=icons1967_preview, historical_numbers=numbers_moved_preview, historical_urgent=urgent_home_preview, historical_thumbnail=thumbnail_preview, historical_postvote=postvote_preview, historical_cut=cut_preview, historical_reorder=reorder_preview, historical_fundraising=fundraising_preview)
        except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            blocking.append(f'Invalid Enrollment hero preview approval: {error}')
    elif subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', ENROLLMENT_HERO_CONTENT, 'HEAD'], capture_output=True).returncode == 0:
        blocking.append('Enrollment hero content requires its separate exact preview record.')
    enrollment_dec11_preview = False
    if args.enrollment_dec11_preview_approval_file or args.enrollment_dec11_preview_review_sha256:
        try:
            enrollment_dec11_preview = load_enrollment_dec11_preview(
                args.enrollment_dec11_preview_approval_file, args.enrollment_dec11_preview_review_sha256,
                args.base, args.url, historical_hero=enrollment_hero_preview, historical_visual=visual_preview, historical_icons=icons1967_preview, historical_numbers=numbers_moved_preview, historical_urgent=urgent_home_preview, historical_thumbnail=thumbnail_preview, historical_postvote=postvote_preview, historical_cut=cut_preview, historical_reorder=reorder_preview, historical_fundraising=fundraising_preview)
        except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            blocking.append(f'Invalid Enrollment Dec11 preview approval: {error}')
    elif subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', ENROLLMENT_DEC11_CONTENT, 'HEAD'], capture_output=True).returncode == 0:
        blocking.append('Enrollment Dec11 content requires its separate exact preview record.')
    try:
        if fullwidth_candidate or args.home_fullwidth_preview_approval_file or args.home_fullwidth_preview_review_sha256 or vulnerable_candidate or args.kids_vulnerable_preview_approval_file or args.kids_vulnerable_preview_review_sha256 or dec10_candidate or args.kids_dec10_preview_approval_file or args.kids_dec10_preview_review_sha256 or refresh_candidate or args.kids_refresh_preview_approval_file or args.kids_refresh_preview_review_sha256 or mobile_candidate or args.mobile_preview_approval_file or args.mobile_preview_review_sha256 or kids_candidate or args.kids_preview_approval_file or args.kids_preview_review_sha256 or args.kids_headline_preview_approval_file or args.kids_headline_preview_review_sha256 or args.numbers_zip_preview_approval_file or args.numbers_zip_preview_review_sha256 or args.numbers_revision_preview_approval_file or args.numbers_revision_preview_review_sha256 or args.kids_graphic_preview_approval_file or args.kids_graphic_preview_review_sha256 or args.enrollment_preview_approval_file or args.enrollment_preview_review_sha256 or args.numbers_new_revision_preview_approval_file or args.numbers_new_revision_preview_review_sha256 or args.numbers_home_preview_approval_file or args.numbers_home_preview_review_sha256 or args.kids_home_removal_preview_approval_file or args.kids_home_removal_preview_review_sha256:
            letter_dates = load_kids_preview(args.kids_preview_approval_file, args.kids_preview_review_sha256,
                args.numbers_preview_approval_file, args.numbers_preview_review_sha256,
                args.letter_dates_preview_approval_file, args.letter_dates_preview_review_sha256, args.base, args.url,
                args.kids_headline_preview_approval_file, args.kids_headline_preview_review_sha256,
                headline_candidate or bool(args.kids_headline_preview_approval_file or args.kids_headline_preview_review_sha256),
                args.numbers_zip_preview_approval_file, args.numbers_zip_preview_review_sha256,
                zip_candidate or bool(args.numbers_zip_preview_approval_file or args.numbers_zip_preview_review_sha256),
                args.numbers_revision_preview_approval_file, args.numbers_revision_preview_review_sha256,
                revision_candidate or bool(args.numbers_revision_preview_approval_file or args.numbers_revision_preview_review_sha256),
                args.kids_graphic_preview_approval_file, args.kids_graphic_preview_review_sha256,
                graphic_candidate or bool(args.kids_graphic_preview_approval_file or args.kids_graphic_preview_review_sha256),
                args.enrollment_preview_approval_file, args.enrollment_preview_review_sha256,
                enrollment_candidate or bool(args.enrollment_preview_approval_file or args.enrollment_preview_review_sha256),
                args.numbers_new_revision_preview_approval_file, args.numbers_new_revision_preview_review_sha256,
                numbers_new_candidate or bool(args.numbers_new_revision_preview_approval_file or args.numbers_new_revision_preview_review_sha256),
                args.numbers_home_preview_approval_file, args.numbers_home_preview_review_sha256,
                numbers_home_candidate or bool(args.numbers_home_preview_approval_file or args.numbers_home_preview_review_sha256),
                args.kids_home_removal_preview_approval_file, args.kids_home_removal_preview_review_sha256,
                removal_candidate or bool(args.kids_home_removal_preview_approval_file or args.kids_home_removal_preview_review_sha256),
                args.mobile_preview_approval_file, args.mobile_preview_review_sha256,
                mobile_candidate or bool(args.mobile_preview_approval_file or args.mobile_preview_review_sha256),
                args.kids_refresh_preview_approval_file, args.kids_refresh_preview_review_sha256,
                refresh_candidate or bool(args.kids_refresh_preview_approval_file or args.kids_refresh_preview_review_sha256),
                args.kids_dec10_preview_approval_file, args.kids_dec10_preview_review_sha256,
                dec10_candidate or bool(args.kids_dec10_preview_approval_file or args.kids_dec10_preview_review_sha256),
                args.kids_vulnerable_preview_approval_file, args.kids_vulnerable_preview_review_sha256,
                vulnerable_candidate or bool(args.kids_vulnerable_preview_approval_file or args.kids_vulnerable_preview_review_sha256),
                args.home_fullwidth_preview_approval_file, args.home_fullwidth_preview_review_sha256,
                fullwidth_candidate or bool(args.home_fullwidth_preview_approval_file or args.home_fullwidth_preview_review_sha256),
                args.dec14_vote_preview_approval_file, args.dec14_vote_preview_review_sha256,
                bool(args.dec14_vote_preview_approval_file or args.dec14_vote_preview_review_sha256),
                historical_dec14=enrollment_dec11_preview, historical_hero=enrollment_hero_preview, historical_visual=visual_preview, historical_icons=icons1967_preview, historical_numbers=numbers_moved_preview, historical_urgent=urgent_home_preview, historical_thumbnail=thumbnail_preview, historical_postvote=postvote_preview, historical_cut=cut_preview, historical_reorder=reorder_preview, historical_fundraising=fundraising_preview)
            kids = numbers = True
            zip_preview = zip_candidate or bool(args.numbers_zip_preview_approval_file or args.numbers_zip_preview_review_sha256)
            revision_preview = revision_candidate or bool(args.numbers_revision_preview_approval_file or args.numbers_revision_preview_review_sha256)
            graphic_preview = graphic_candidate or bool(args.kids_graphic_preview_approval_file or args.kids_graphic_preview_review_sha256)
            enrollment_preview = enrollment_candidate or bool(args.enrollment_preview_approval_file or args.enrollment_preview_review_sha256)
            numbers_new_preview = numbers_new_candidate or bool(args.numbers_new_revision_preview_approval_file or args.numbers_new_revision_preview_review_sha256)
            numbers_home_preview = numbers_home_candidate or bool(args.numbers_home_preview_approval_file or args.numbers_home_preview_review_sha256)
            removal_preview = removal_candidate or bool(args.kids_home_removal_preview_approval_file or args.kids_home_removal_preview_review_sha256)
            mobile_preview = mobile_candidate or bool(args.mobile_preview_approval_file or args.mobile_preview_review_sha256)
            refresh_preview = refresh_candidate or bool(args.kids_refresh_preview_approval_file or args.kids_refresh_preview_review_sha256)
            dec10_preview = dec10_candidate or bool(args.kids_dec10_preview_approval_file or args.kids_dec10_preview_review_sha256)
            vulnerable_preview = vulnerable_candidate or bool(args.kids_vulnerable_preview_approval_file or args.kids_vulnerable_preview_review_sha256)
            fullwidth_preview = fullwidth_candidate or bool(args.home_fullwidth_preview_approval_file or args.home_fullwidth_preview_review_sha256)
            dec14_preview = bool(args.dec14_vote_preview_approval_file or args.dec14_vote_preview_review_sha256)
        elif numbers_candidate or args.numbers_preview_approval_file or args.numbers_preview_review_sha256:
            letter_dates = load_numbers_preview(args.numbers_preview_approval_file, args.numbers_preview_review_sha256,
                args.letter_dates_preview_approval_file, args.letter_dates_preview_review_sha256, args.base, args.url)
            numbers = True
        else:
            letter_dates = load_letter_dates_preview(args.letter_dates_preview_approval_file, args.letter_dates_preview_review_sha256, args.base, args.url)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.CalledProcessError) as error:
        letter_dates = set()
        blocking.append(f"Invalid letter dates preview approval: {error}")
    if letter_dates:
        notes.append("Letter dates preview only; independent provenance and checker review, normal team review and vote, and all other holds remain. This is not publication authorization.")
    if dec14_preview:
        notes.append('Dec14 hearing-to-vote candidate is PREVIEW ONLY, not live publication approval.')
    if enrollment_dec11_preview and letter_dates:
        notes.append('Revised Enrollment is PREVIEW ONLY; the old Dec14 record remains historical, not a new authorization.')
    if enrollment_hero_preview and enrollment_dec11_preview and letter_dates:
        notes.append('Enrollment hero adjustment is PREVIEW ONLY; all earlier records remain historical.')
    if visual_preview and enrollment_hero_preview and enrollment_dec11_preview and letter_dates:
        notes.append('Combined visual adjustment is PREVIEW ONLY; the 19 prior records remain historical.')
    if icons1967_preview and visual_preview and enrollment_hero_preview and enrollment_dec11_preview and letter_dates:
        notes.append('1967 icon adjustment is PREVIEW ONLY; all 20 prior records remain historical.')
    numbers_moved_ready = bool(numbers_moved_preview and icons1967_preview and visual_preview and enrollment_hero_preview and enrollment_dec11_preview and letter_dates)
    urgent_home_ready = bool(urgent_home_preview and numbers_moved_ready)
    thumbnail_ready = bool(thumbnail_preview and urgent_home_ready)
    postvote_ready = bool(postvote_preview and thumbnail_ready)
    cut_ready = bool(cut_preview and postvote_ready)
    reorder_ready = bool(reorder_preview and cut_ready)
    fundraising_ready = bool(fundraising_preview and reorder_ready)
    if fundraising_ready:
        notes.append('FUNDRAISING DOCX PREVIEW ONLY: exact original file and disclosed metadata are public in preview; all 27 prior records remain historical. No live release is authorized.')
    if reorder_ready:
        notes.append('SIGNUP REORDER PREVIEW ONLY: the existing disabled preview control is moved below the headline and summary; all 26 prior records remain historical. No live release is authorized.')
    if cut_ready:
        notes.append('BACKGROUND CUT PREVIEW ONLY: the approved bilingual section is removed; all 25 prior records remain historical. No live release is authorized.')
    if postvote_ready:
        notes.append('POST-VOTE HOME PREVIEW ONLY: historical records retain original bindings; shared alert changes all affected routes. No live release is authorized.')
    if thumbnail_ready and not postvote_ready:
        notes.append('SMALL FLYER THUMBNAIL PREVIEW ONLY: two PDF-rendered images and homepage are scoped; historical records retain their original commits. Verify both localized images and homepage after deployment.')
    if urgent_home_ready and not postvote_ready:
        notes.append('URGENT HOME PREVIEW ONLY: all historical drafts remain byte-identical except the approved homepage template; flyer buttons link to live resources. News is overlaid from current main at build time.')
        warnings.append('The today/tomorrow language and 5 p.m. hearing deadline do not expire automatically; verify freshness before presenting and arrange an authorized transition.')
    if numbers_moved_ready:
        notes.append('Numbers Moved is PUBLIC PREVIEW ONLY; 21 prior records remain historical. No vote or publication is authorized.')
        warnings.append('Numbers Moved: financing wording is corrected but the attributed quotation remains; the requester reports the reserve comparison was confirmed, not independently verified here. No vote or publication is authorized.')
    if numbers and not kids:
        notes.append("Numbers preview only: five source-link placeholders remain, DRAFT figures require confirmation, and the article is English-only. No vote or publication is authorized.")
    if kids:
        if removal_preview:
            warnings.append("Numbers preview: three source references remain unlinked; claims and figures require confirmation; the article is English-only. No new publication is authorized.")
        elif numbers_new_preview:
            warnings.append("Numbers preview: three source-link placeholders remain; claims and figures require confirmation; the article is English-only. No publication is authorized.")
        else:
            warnings.append("Numbers preview: six source-link placeholders remain; claims and figures require confirmation; the article is English-only. No publication is authorized.")
        if dec10_preview:
            warnings.append("Kids preview: three videos have missing caption tracks; claims remain unverified. Spanish links to English-language research decks; some source details may differ. No publication is authorized.")
            warnings.append("Kids preview: two exact approved videos exceed 5 MB; review playback and mobile data use. The exception does not apply to other media.")
            if vulnerable_preview:
                warnings.append("Kids preview: the unchanged supplied Dewey PDF still says high-need; web wording now says vulnerable.")
        elif refresh_preview:
            warnings.append("Kids preview: two English brief links remain placeholders; three videos have missing caption tracks; claims remain unverified. Spanish omits the briefs and some source details. No publication is authorized.")
            warnings.append("Kids preview: two exact approved videos exceed 5 MB; review playback and mobile data use. The exception does not apply to other media.")
        elif removal_preview:
            warnings.append("Kids feature hidden from the home page; held Kids articles retain two brief placeholders and three videos with missing caption tracks; claims remain unverified. Spanish omits the briefs and some source details. No publication is authorized.")
            warnings.append("Kids preview: two exact approved videos exceed 5 MB; review playback and mobile data use. The exception does not apply to other media.")
        elif graphic_preview:
            warnings.append("Kids preview: two Kids brief links are placeholders; three videos have missing caption tracks; claims remain unverified. Spanish omits the briefs and some source details. No publication is authorized.")
            warnings.append("Kids preview: two exact approved videos exceed 5 MB; review playback and mobile data use. The exception does not apply to other media.")
        else:
            warnings.append("Kids preview: two Kids brief links are placeholders; three missing videos use posters; claims remain unverified. Spanish omits the briefs and some source details. No publication is authorized.")
    if zip_preview:
        warnings.append("Numbers ZIP preview: both clips have missing caption tracks; source claims require verification. No publication is authorized.")
    if enrollment_preview:
        warnings.append("Enrollment preview: figures and claims remain unverified; there is no Spanish counterpart. No vote or publication is authorized.")
    if numbers_home_preview:
        warnings.append("Numbers home box is English-only; claims require verification and the board-writing CTA points to the live site. No publication is authorized.")
    candidate_in_head = subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor',
                                        LETTER_DATES_CANDIDATE, 'HEAD'], capture_output=True).returncode == 0
    if candidate_in_head and not letter_dates:
        blocking.append('The exact letter dates candidate requires its scoped preview approval and origin/main baseline.')
    mailchimp_behavior, mailchimp_maintenance = {}, {}
    for filename, purpose, digest in ((args.mailchimp_script_approval_file, "mailchimp-script-preview", args.mailchimp_script_review_sha256),
                                      (args.mailchimp_script_maintenance_approval_file, "mailchimp-script-maintenance", args.mailchimp_script_maintenance_review_sha256)):
        try:
            approved = load_mailchimp_approval(filename, purpose, args.base, args.url, digest)
            if purpose == "mailchimp-script-preview":
                mailchimp_behavior = approved
            else:
                mailchimp_maintenance = approved
        except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.CalledProcessError) as error:
            blocking.append(f"Invalid {purpose} approval: {error}")
    if bool(mailchimp_behavior) != bool(mailchimp_maintenance):
        blocking.append("Mailchimp preview requires both independent behavior and maintenance records.")
    if mailchimp_behavior and mailchimp_maintenance:
        notes.append("Mailchimp policy pass is not security approval: independent security and checker review of the exact final revision is required; privacy and possible external CAPTCHA review remain. Not live release approval.")
    else:
        mailchimp_behavior, mailchimp_maintenance = {}, {}
    try:
        hearing = load_hearing_approval(args.hearing_approval_file, args.base, args.url)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.CalledProcessError) as error:
        hearing = set()
        blocking.append(f"Invalid hearing approval: {error}")
    if hearing:
        notes.append("Hearing record bound to this candidate and maintenance; normal team review and vote and all other holds remain.")
    try:
        video = load_youtube_approval(args.youtube_approval_file, args.base, args.url)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.CalledProcessError) as error:
        video = False
        blocking.append(f"Invalid YouTube approval: {error}")
    hero_assets, hero_maintenance = {}, {}
    for filename, purpose in ((args.homepage_hero_approval_file, "homepage-hero-assets"),
                              (args.homepage_hero_maintenance_approval_file, "homepage-hero-maintenance")):
        try:
            approved = load_homepage_hero_approval(filename, purpose, args.base, args.url,
                                                  args.homepage_hero_maintenance_review_sha256, video)
            if purpose == "homepage-hero-assets":
                hero_assets = approved
            else:
                hero_maintenance = approved
        except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.CalledProcessError) as error:
            blocking.append(f"Invalid {purpose} approval: {error}")
    if video and not (hero_assets and hero_maintenance):
        blocking.append("YouTube exception requires both independently reviewed hero approvals for this exact HEAD.")
    hero_publication = False
    try:
        hero_publication = load_hero_publication_safeguards(
            args.homepage_hero_publication_approval_file, args.homepage_hero_publication_review_sha256,
            args.base, hero_assets, hero_maintenance)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.CalledProcessError) as error:
        blocking.append(f"Invalid homepage-hero publication safeguards approval: {error}")
    if hero_publication:
        notes.append("Publication safeguards reviewed; normal team review and vote, verified deployment, photo permission and all other holds remain. No code action is a vote.")
    elif hero_assets or hero_maintenance:
        notes.append("Reviewed preview only; vote and publication are held until a separately authorized and reviewed publication procedure exists; other holds remain.")
    letter_copy, letter_maintenance = {}, {}
    for filename, purpose in ((args.letter_vote_approval_file, "letter-vote-copy"),
                              (args.letter_vote_maintenance_approval_file, "letter-vote-maintenance")):
        try:
            approved = load_letter_vote_approval(filename, purpose, args.base, args.url)
            if purpose == "letter-vote-copy":
                letter_copy = approved
            else:
                letter_maintenance = approved
            if approved:
                notes.append(f"Bound {purpose} approval; preview only, normal team review and vote remain.")
        except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.CalledProcessError) as error:
            blocking.append(f"Invalid {purpose} approval: {error}")
    try:
        approved_deletions = load_nov16_deletion_approval(args.deletion_approval_file, args.base, args.url)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.CalledProcessError) as error:
        approved_deletions = set()
        blocking.append(f"Invalid page-deletion approval: {error}")
    if approved_deletions:
        notes.append("German authorized only these four sandbox page deletions; team review/vote and other holds remain.")
    try:
        nov16_maintenance = load_nov16_maintenance_approval(args.nov16_maintenance_approval_file, args.base, args.url)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.CalledProcessError) as error:
        nov16_maintenance = {}
        blocking.append(f"Invalid nov16 maintenance approval: {error}")
    if nov16_maintenance:
        notes.append("German-only nov16 fixed-inventory checker maintenance approval; no publication authorization.")
    try:
        poll_copy_approval = load_poll_copy_approval(args.poll_copy_approval_file, args.url)
        if poll_copy_approval:
            notes.append("German-only poll-copy-sandbox approval loaded for the immutable script and two exact page loaders; no live publication authorization. Team review/vote and all other holds remain.")
    except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.CalledProcessError) as error:
        poll_copy_approval = {}
        blocking.append(f"Invalid poll-copy approval: {error}")
    try:
        approved_maintenance = load_maintenance_approval(args.maintenance_approval_file, args.url)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.CalledProcessError) as error:
        approved_maintenance = {}
        blocking.append(f"Invalid maintenance approval: {error}")
    if approved_maintenance:
        notes.append("German-only fixed-inventory maintenance approval loaded for six exact files in this sandbox only; no live publication authorization. Team review/vote and copy/resource holds remain.")
    try:
        approval = load_scoped_approval(args.approval_file, args.url)
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as error:
        approval = {"css": [], "workbooks": []}
        blocking.append(f"Invalid scoped approval: {error}")
    approved_css = {item["path"]: item for item in approval["css"]}
    approved_workbooks = {item["path"]: item for item in approval["workbooks"]}
    if args.approval_file and (approved_css or approved_workbooks):
        notes.append("Scoped sandbox-review approval loaded; no live publication authorization. Team review/vote and all other holds remain.")

    try:
        diff = git("diff", "--name-status", "-M", f"{args.base}...HEAD")
    except subprocess.CalledProcessError as e:
        print(f"Could not compare with {args.base}: {e.stderr.strip()}")
        return 2

    entries = []
    for line in diff.splitlines():
        parts = line.split("\t")
        status = parts[0][0]
        if status == "R":
            entries.append(("D", parts[1]))
            entries.append(("A", parts[2]))
        else:
            entries.append((status, parts[-1]))

    if dec10_preview:
        # The ordinary report still uses the historical merge base. Classify the
        # real direct-main comparison separately; a live-only file absent from
        # the hosted parent is a baseline difference, not a new deletion.
        direct = git('diff', '--no-renames', '--name-status', '-z', 'origin/main', 'HEAD').split('\0')
        direct_entries = list(zip(direct[0::2], direct[1::2]))
        live_only = [path for status, path in direct_entries if status == 'D' and not git('ls-tree', DEC10_PARENT, '--', path).strip()]
        revision_paths = set(DEC10_ASSETS)
        revision_count = sum(path in revision_paths for _, path in direct_entries)
        notes.append(f"Direct current-main comparison: {len(direct_entries)} paths, including {revision_count} Dec10 content paths; remaining differences are held preview, checker, or live-baseline differences.")
        for path in live_only:
            notes.append(f"Live-only baseline file absent from hosted parent and current preview, not a new preview deletion: {path}")

    if not entries:
        notes.append("No changes compared with the live site.")

    changed_pages = []   # (path, front matter, body)
    changed_data = []

    for status, path in entries:
        ext = Path(path).suffix.lower()
        verb = {"A": "added", "M": "changed", "D": "deleted"}.get(status, "changed")

        if fundraising_ready and status == 'A' and path == FUNDRAISING_TEST:
            changes.append(f"Scoped fundraising DOCX preview tests {verb}: {path}")
            continue
        if fundraising_ready and status == 'A' and path == FUNDRAISING_DOCX:
            payload = (ROOT / path).read_bytes()
            problem = fundraising_docx_problem(payload)
            if hashlib.sha256(payload).hexdigest() != FUNDRAISING_DOCX_SHA256 or len(payload) != 20028 or problem:
                blocking.append(f"{path}: exact DOCX digest or package safety validation failed: {problem or 'digest/size mismatch'}.")
            else:
                changes.append(f"Exact reviewed original Word file {verb}: {path}")
                warnings.append(f"{path}: public preview exposes the disclosed author/editor/company metadata and the original external hyperlink; no live approval.")
            continue
        if reorder_ready and status == 'A' and path == REORDER_TEST:
            changes.append(f"Scoped signup reorder preview tests {verb}: {path}")
            continue
        if cut_ready and status == 'A' and path == CUT_TEST:
            changes.append(f"Scoped background cut preview tests {verb}: {path}")
            continue
        if postvote_ready and status == 'A' and path == POSTVOTE_TEST:
            changes.append(f"Scoped post-vote preview tests {verb}: {path}")
            continue
        if thumbnail_ready and status == 'A' and path == THUMBNAIL_TEST:
            changes.append(f"Scoped thumbnail preview tests {verb}: {path}")
            continue
        if urgent_home_ready and status == 'A' and path == URGENT_HOME_TEST:
            changes.append(f"Scoped urgent-home preview tests {verb}: {path}")
            continue
        if numbers_moved_ready and status == 'A' and (path == NUMBERS_MOVED_TEST or path in NUMBERS_MOVED_CSS.values()):
            changes.append(f"Exact scoped Numbers Moved preview checker/CSS {verb}: {path}")
            continue
        if icons1967_preview and visual_preview and enrollment_hero_preview and enrollment_dec11_preview and letter_dates and status == 'A' and path == ICONS1967_TEST:
            changes.append(f"Scoped 1967 icon preview tests {verb}: {path}")
            continue
        if visual_preview and enrollment_hero_preview and enrollment_dec11_preview and letter_dates and status == 'A' and path == VISUAL_TEST:
            changes.append(f"Scoped combined visual preview tests {verb}: {path}")
            continue
        if enrollment_hero_preview and enrollment_dec11_preview and letter_dates and status == 'A' and path == ENROLLMENT_HERO_TEST:
            changes.append(f"Scoped Enrollment hero preview tests {verb}: {path}")
            continue
        if enrollment_dec11_preview and letter_dates and status == 'A' and path == ENROLLMENT_DEC11_TEST:
            changes.append(f"Scoped Enrollment Dec11 preview tests {verb}: {path}")
            continue
        if dec14_preview and status == 'A' and path == DEC14_TEST:
            changes.append(f"Scoped Dec14 preview tests {verb}: {path}")
            continue
        if dec14_preview and status == 'D' and path in DEC14_OLD_ICS:
            changes.append(f"Exact expired hearing calendar retired: {path}")
            continue
        if dec14_preview and status == 'A' and path in DEC14_CALENDARS:
            changes.append(f"Exact bilingual board meeting calendar added: {path}")
            continue
        if fullwidth_preview and status == 'A' and path == FULLWIDTH_TEST:
            changes.append(f"Scoped full-width preview tests {verb}: {path}")
            continue
        if vulnerable_preview and status == 'A' and path == VULNERABLE_TEST:
            changes.append(f"Scoped Kids vulnerable preview tests {verb}: {path}")
            continue
        if dec10_preview and status == 'A' and path == DEC10_TEST:
            changes.append(f"Scoped Kids Dec10 preview tests {verb}: {path}")
            continue
        if refresh_preview and status == 'A' and path == REFRESH_TEST:
            changes.append(f"Scoped Kids refresh preview tests {verb}: {path}")
            continue
        if mobile_preview and status == 'A' and path == MOBILE_TEST:
            changes.append(f"Scoped mobile preview tests {verb}: {path}")
            continue
        if removal_preview and status == 'A' and path == REMOVAL_TEST:
            changes.append(f"Scoped Kids home removal preview tests {verb}: {path}")
            continue
        if numbers_home_preview and status == 'A' and path in {NUMBERS_HOME_CSS, NUMBERS_HOME_TEST}:
            changes.append(f"Exact Numbers home preview asset {verb}: {path}")
            continue
        if numbers_new_preview and status == 'A' and path == NUMBERS_NEW_TEST:
            changes.append(f"Scoped Numbers new revision preview tests {verb}: {path}")
            continue
        if enrollment_preview and status == 'A' and path in {ENROLLMENT_CSS, ENROLLMENT_SCRIPT, ENROLLMENT_TEST}:
            changes.append(f"Exact Enrollment preview asset {verb}: {path}")
            continue
        if graphic_preview and status == 'A' and path in set(GRAPHIC_VIDEOS) | {GRAPHIC_SCRIPT, GRAPHIC_CSS, GRAPHIC_TEST}:
            changes.append(f"Exact Kids graphic preview asset {verb}: {path}")
            continue
        if zip_preview and path in ZIP_VIDEOS and status == 'A':
            changes.append(f"Exact Numbers ZIP preview video {verb}: {path}")
            continue
        if revision_preview and path == REVISION_TEST:
            changes.append(f"Scoped Numbers revision preview tests {verb}: {path}")
            continue
        if zip_preview and path == ZIP_TEST:
            changes.append(f"Scoped Numbers ZIP preview tests {verb}: {path}")
            continue
        if kids and path in {KIDS_CSS, KIDS_TEST}:
            changes.append(f"Scoped Kids preview {verb}: {path}")
            continue
        if numbers and path in {NUMBERS_CSS, NUMBERS_TEST}:
            changes.append(f"Scoped Numbers preview {verb}: {path}")
            continue
        if path in letter_dates:
            changes.append(f"Scoped letter dates preview {verb}: {path}")
            continue
        if path in mailchimp_behavior:
            changes.append(f"Reviewed Mailchimp preview {verb}: {path}")
            if path == "_includes/updates-dialog.html":
                warnings.append(f"{path}: check all affected English and Spanish rendered pages in the sandbox; a template is not a standalone route.")
            continue
        if path in mailchimp_maintenance:
            changes.append(f"Separately reviewed Mailchimp maintenance {verb}: {path}")
            continue
        if path in hearing:
            changes.append(f"Reviewed hearing authorization {verb}: {path}")
            continue
        if path in letter_copy:
            changes.append(f"Authorized bilingual letter text {verb}: {path}")
            continue
        if path in hero_assets:
            if (path == HERO_SCRIPT and status != "A") or (path == HERO_CSS and status != "M"):
                blocking.append(f"{path}: hero approval requires the exact new script and modified stylesheet, no deletion or mode changes.")
            else:
                changes.append(f"Reviewed homepage hero asset {verb}: {path}")
            continue
        if poll_copy_approval and path == POLL_COPY_SCRIPT:
            base_mode = git("ls-tree", args.base, "--", path)
            if status not in {"A", "M"} or (base_mode and not base_mode.startswith("100644 ")):
                blocking.append(f"{path}: poll-copy authorizes no deletion, type or mode changes.")
            else:
                changes.append(f"German-authorized poll-copy script {verb}: {path}")
            continue
        if path in approved_maintenance or path in nov16_maintenance or path in letter_maintenance or path in hero_maintenance:
            if status not in {"A", "M"}:
                blocking.append(f"{path}: maintenance authorizes additions/updates only, never deletion or type changes.")
            else:
                authorizer = "Delegate" if path in letter_maintenance or path in hero_maintenance else "German"
                changes.append(f"{authorizer}-authorized fixed-inventory maintenance {verb}: {path}")
            continue
        if path in approved_css or path in approved_workbooks:
            target = ROOT / path
            if (status not in {"A", "M"} or any(p.is_symlink() for p in (target, *target.parents))
                    or not target.is_file() or not git("ls-tree", "HEAD", "--", path).startswith("100644 ")):
                blocking.append(f"{path}: scoped assets must be regular, non-executable files; deletion is not authorized.")
                continue
            if git("diff", "HEAD", "--", path):
                blocking.append(f"{path}: scoped asset differs from the committed revision; commit before validation.")
                continue
            if target.stat().st_size > MEDIA_MAX_BYTES:
                blocking.append(f"{path}: scoped asset exceeds the 5 MB limit.")
                continue
            if path in approved_css:
                try:
                    problem = scoped_css_problem(target.read_text(encoding="utf-8"), approved_css[path]["scope"])
                except UnicodeError:
                    problem = "CSS must be UTF-8 text"
                warnings.append(f"{path}: verify the stylesheet is loaded only on its approved routes and its scope wrapper exists only there; review both languages on desktop/phone.")
            else:
                problem = workbook_problem(target)
                if hashlib.sha256(target.read_bytes()).hexdigest() != approved_workbooks[path]["sha256"]:
                    problem = "workbook SHA-256 does not match the unchanged supplied file"
            if problem:
                blocking.append(f"{path}: {problem}.")
            changes.append(f"Scoped sandbox-review asset {verb}: {path}")
            continue
        if path == SITE_UPDATE_CSS or path in SITE_UPDATE_ICS:
            target = ROOT / path
            if git("branch", "--show-current").strip() == "sandbox/" + SITE_UPDATE_SANDBOX or (kids and path == SITE_UPDATE_CSS):
                if (status not in {"A", "M"} or any(p.is_symlink() for p in (target, *target.parents))
                        or not target.is_file() or not git("ls-tree", "HEAD", "--", path).startswith("100644 ")):
                    blocking.append(f"{path}: approved site-update files must be regular, non-executable files; deletion is not authorized.")
                    continue
                if git("diff", "HEAD", "--", path):
                    blocking.append(f"{path}: differs from the committed revision; commit before validation.")
                    continue
                try:
                    text = target.read_text(encoding="utf-8")
                except UnicodeError:
                    text = None
                if path == SITE_UPDATE_CSS:
                    problem = ("CSS must be UTF-8 text" if text is None else
                               "stylesheet is larger than 100 KB" if len(text) > 100_000 else
                               scoped_css_problem(text, ".cx", prefix=True))
                else:
                    problem = "calendar files must be text" if text is None else ics_problem(text)
                if problem:
                    blocking.append(f"{path}: {problem}.")
                    continue
                changes.append(f"Owner-approved site-update file {verb}: {path}")
                warnings.append(f"{path}: owner-approved for this update; review every affected page in both languages on desktop and phone.")
                continue
        if path == "data/news.json":
            blocking.append("The news list (data/news.json) was changed. News is managed only in #news; this change must be removed.")
            continue
        if path.startswith(TEMPLATE_DIRS) and ext in TEMPLATE_EXT:
            if status == "D":
                blocking.append(f"{path} was deleted. Templates may be added or updated, not deleted.")
                continue
            if (ROOT / path).is_symlink() or git("ls-tree", "HEAD", "--", path).startswith("120000 "):
                blocking.append(f"{path}: template symlinks aren't allowed.")
                continue
            text = (ROOT / path).read_text(encoding="utf-8")
            if template_hazards(text) - template_hazards(git_show(args.base, path) or ""):
                blocking.append(f"{path}: adds or modifies unsafe HTML or executable code, which isn't allowed in templates.")
            changes.append(f"Template {verb}: {path}")
            warnings.append(f"{path}: check all affected English and Spanish rendered pages in the sandbox; a template is not a standalone route.")
            continue
        if path in STRUCTURAL_FILES or path.startswith(STRUCTURAL_PREFIXES) or path.startswith("."):
            blocking.append(f"{path} was {verb}. It's part of the site's structure, which #website updates can't change.")
            continue

        if path in TEXT_DATA_FILES:
            if status == "D":
                blocking.append(f"{path} was deleted. Page text files can be edited but not deleted.")
                continue
            changed_data.append(path)
            changes.append(f"Text {verb}: {path}")
            continue

        if path.startswith(MEDIA_DIRS):
            if ext not in MEDIA_EXT:
                blocking.append(f"{path}: {ext or 'this'} files aren't allowed. Use JPG, PNG, WebP, GIF or PDF.")
                continue
            if status == "D":
                if git_show(args.base, path) is not None:
                    warnings.append(f"{path} was deleted from the live site's files; check nothing still uses it.")
                changes.append(f"File deleted: {path}")
                continue
            target = ROOT / path
            if target.is_symlink() or not target.is_file():
                blocking.append(f"{path}: media must be a regular file, not a symlink or missing file.")
                continue
            size = target.stat().st_size
            if size > MEDIA_MAX_BYTES:
                blocking.append(f"{path} is {size/1048576:.1f} MB; the limit is 5 MB. Resize or compress it.")
            elif size > MEDIA_WARN_BYTES and ext in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
                warnings.append(f"{path} is {size//1024} KB; images over 500 KB slow the site down on phones. Resize it to about 1600 px wide.")
            changes.append(f"File {verb}: {path} ({size//1024} KB)")
            continue

        if ext in PAGE_EXT and not path.startswith("_"):
            if status == "D":
                if path in approved_deletions:
                    changes.append(f"German-authorized page deletion: {path}")
                    continue
                blocking.append(f"The page {path} was deleted. Deleting published pages breaks existing links; ask German or Kerstin for scoped authorization and reviewed enforcement.")
                continue
            text = (ROOT / path).read_text(encoding="utf-8")
            fm_text, body = split_front_matter(text)
            fm = parse_front_matter(fm_text)
            changed_pages.append((path, fm, body, status))
            changes.append(f"Page {verb}: {path} → {page_url(path, fm)}")
            continue

        blocking.append(f"{path} was {verb}. Only pages, page text files and files in assets/img/ or assets/files/ may be changed.")

    # ---- pages
    all_pages = set(git("ls-files").splitlines())
    added_files = {path for status, path in entries if status == "A"}
    generic_images = generic_share_images(args.base) if any(st == "A" for *_, st in changed_pages) else set()
    for path, fm, body, status in changed_pages:
        label = f"{path}"
        if fm is None or not fm:
            blocking.append(f"{label}: missing the page settings block (front matter between --- lines).")
            continue
        layout = fm.get("layout")
        layout_paths = []
        if isinstance(layout, str) and re.fullmatch(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*", layout):
            layout_paths = [f"_layouts/{layout}{ext}" for ext in sorted(TEMPLATE_EXT)
                            if f"_layouts/{layout}{ext}" in all_pages]
        if not layout_paths:
            blocking.append(f"{label}: layout {layout!r} must name an existing HTML, Liquid or Markdown layout (no traversal or file extensions).")
        for layout_path in layout_paths:
            target = ROOT / layout_path
            if target.is_symlink() or git("ls-tree", "HEAD", "--", layout_path).startswith("120000 "):
                blocking.append(f"{label}: layout {layout!r} is a symlink, which isn't allowed.")
            elif template_hazards(target.read_text(encoding="utf-8")) - template_hazards(git_show(args.base, layout_path) or ""):
                blocking.append(f"{label}: layout {layout!r} adds or modifies unsafe HTML or executable code.")
        if fm.get("lang") not in ("en", "es"):
            blocking.append(f"{label}: lang must be \"en\" or \"es\" (found {fm.get('lang')!r}).")
        for k in ("title", "description"):
            if not isinstance(fm.get(k), str) or not fm[k].strip():
                blocking.append(f"{label}: {k} must be a nonempty string.")
        allowed_fm = {"layout", "lang", "title", "description", "alt_url", "share_title", "share_description", "share_image", "nav", "css", "scripts", "body_class", "permalink", "is_home"}
        extra = set(fm) - allowed_fm
        if extra:
            warnings.append(f"{label}: unusual settings {sorted(extra)}.")
        if status == "A":
            problem = share_image_problem(fm.get("share_image"), added_files, generic_images)
            if problem:
                blocking.append(f"{label}: share_image {problem}.")
            warnings.append(f"{label}: include the sharing card in review; check page-specific visual relevance, localized English/Spanish title and description, and localized image text. A language-neutral image may be shared; 1200×630 is recommended. This check cannot verify visual meaning or platform caches.")
            for k in ("css", "scripts", "nav", "is_home"):
                if k in fm:
                    if numbers and path == NUMBERS_PAGE and k == 'css' and fm[k] == 'numbers-that-arent-real.css':
                        continue
                    if kids and path in KIDS_PAGES and k == 'css' and fm[k] == 'kids-overlooked.css':
                        continue
                    if graphic_preview and path in KIDS_PAGES and k == 'scripts' and fm[k] == ['kids-overlooked-graphic.js']:
                        continue
                    if enrollment_preview and path == ENROLLMENT_PAGE and ((k == 'css' and fm[k] == 'enrollment-article.css') or (k == 'scripts' and fm[k] == ['enrollment-article.js'])):
                        continue
                    if numbers_moved_ready and k == 'css' and path in NUMBERS_MOVED_PAGES.values() and fm[k] == Path(NUMBERS_MOVED_CSS[fm['lang']]).name:
                        continue
                    blocking.append(f"{label}: new pages can't set {k!r}; that changes how the site works.")
        base_text = git_show(args.base, path)
        if base_text is not None:
            base_fm = parse_front_matter(split_front_matter(base_text)[0])
            for k in ("css", "scripts", "nav", "is_home", "permalink", "lang"):
                if base_fm.get(k) != fm.get(k):
                    if (dec14_preview and path in DEC14_WRITE_PAGES and k == 'scripts'
                            and base_fm.get(k) == ['letter-content.js', 'letter.js']
                            and fm.get(k) == ['letter-content.js?v=dec14-hearings', 'letter.js']):
                        continue
                    if (graphic_preview and path in GRAPHIC_HOMES and k == 'scripts'
                            and isinstance(base_fm.get(k), list)
                            and fm.get(k) == base_fm[k] + ['kids-overlooked-graphic.js']):
                        continue
                    if (k == "scripts" and hero_assets and path in HERO_PAGES
                            and page_url(path, fm) == HERO_ROUTES[HERO_PAGES.index(path)]
                            and isinstance(base_fm.get(k), list)
                            and fm.get(k) == base_fm[k] + ["hero-slideshow.js"]):
                        continue
                    if (k == "scripts" and poll_copy_approval and path in POLL_COPY_PAGES
                            and base_fm.get(k) in (None, []) and fm.get(k) == ["poll-copy.js"]
                            and page_url(path, fm) == POLL_COPY_ROUTES[POLL_COPY_PAGES.index(path)]):
                        continue
                    blocking.append(f"{label}: the {k!r} setting was changed; that's structural.")

        # Only flag what this update introduced (existing pages may use includes by design)
        base_body = split_front_matter(base_text)[1] if base_text is not None else ""
        for rx, what in UNSAFE:
            if len(rx.findall(body)) > len(rx.findall(base_body)):
                if (video and hero_assets and hero_maintenance and path in VIDEO_FILES
                        and what == "an embedded frame or object"):
                    continue  # exact pinned page bytes contain only the reviewed YouTube player
                blocking.append(f"{label}: adds {what}, which isn't allowed in page content.")
        for rx, what in WARN_PATTERNS:
            if len(rx.findall(body)) > len(rx.findall(base_body)):
                warnings.append(f"{label}: contains {what}.")
        if body.count("{%") != body.count("%}") or body.count("{{") != body.count("}}"):
            blocking.append(f"{label}: unbalanced Liquid braces ({{{{ }}}} or {{% %}}).")

        # Spanish counterpart
        alt = fm.get("alt_url")
        lang = fm.get("lang")
        if not alt:
            if lang == "en":
                spanish.append(f"{page_url(path, fm)} has no Spanish version (no alt_url).")
            else:
                spanish.append(f"{page_url(path, fm)} (Spanish) has no English version linked (no alt_url).")
        else:
            target = str(alt).strip("/")
            candidates = {f"{target}/index.html", f"{target}/index.md", f"{target}.html", f"{target}.md"} if target else {"index.html"}
            found = [c for c in candidates if c in all_pages or (ROOT / c).exists()]
            if not found:
                blocking.append(f"{label}: alt_url {alt} points to a page that doesn't exist.")
            else:
                other = found[0]
                other_changed = any(p == other for p, *_ in changed_pages)
                if status == "A" and not other_changed:
                    warnings.append(f"{label}: links to {alt} as its other-language version, but that page is not new or changed in this update.")
                if status == "M" and not other_changed:
                    spanish.append(f"{page_url(path, fm)} changed, but its {'Spanish' if lang == 'en' else 'English'} version ({alt}) did not.")
                else:
                    spanish.append(f"{page_url(path, fm)} ↔ {alt}: both versions are in this update.")

    # ---- text data files
    for path in changed_data:
        head_text = (ROOT / path).read_text(encoding="utf-8")
        base_text = git_show(args.base, path) or ""
        head, base = load_yaml(head_text), load_yaml(base_text)
        if head is None:
            try:
                import yaml  # noqa: F401
                blocking.append(f"{path}: not valid YAML after the change.")
            except ImportError:
                warnings.append(f"{path}: couldn't validate YAML here (PyYAML not installed); the sandbox build will show errors.")
            continue
        added = key_paths(head) - key_paths(base)
        removed = key_paths(base) - key_paths(head)
        if added or removed:
            blocking.append(f"{path}: settings were added or removed ({', '.join(sorted(added | removed)[:6])}); only the text values may change.")
        hv, bv = flat_values(head), flat_values(base)
        changed_keys = sorted(k for k in hv if bv.get(k) != hv[k])
        for k in changed_keys:
            v = hv[k]
            if isinstance(v, str) and any(rx.search(v) for rx, _ in UNSAFE):
                blocking.append(f"{path} → {k}: contains code that isn't allowed.")
        locked = LOCKED_DATA_KEYS.get(path)
        if locked:
            for k in sorted(set(changed_keys) | {k for k in bv if k not in hv}):
                if locked.fullmatch(k):
                    blocking.append(f"{path} → {k}: this is a pledge setting (where signatures go, the Mailchimp form, or a pledge page link), not text. #website updates can't change it; ask German.")
        if changed_keys:
            changes.append(f"  {path}: {len(changed_keys)} value(s) changed: {', '.join(changed_keys[:8])}{' …' if len(changed_keys) > 8 else ''}")
        pair = {"_data/i18n/en.yml": "_data/i18n/es.yml", "_data/i18n/es.yml": "_data/i18n/en.yml"}.get(path)
        if pair:
            other_head = load_yaml((ROOT / pair).read_text(encoding="utf-8"))
            other_base = load_yaml(git_show(args.base, pair) or "")
            ov, ob = flat_values(other_head or {}), flat_values(other_base or {})
            other_changed = {k for k in ov if ob.get(k) != ov[k]}
            missing = [k for k in changed_keys if k not in other_changed]
            if missing:
                spanish.append(f"{path} changed {', '.join(missing[:6])}, but {pair} did not change the same text.")
            elif changed_keys:
                spanish.append(f"{path} and {pair}: the same text was changed in both languages.")
        elif path in ("_data/new_homes.yml", "_data/news_page.yml", "_data/event.yml",
                      "_data/pledge.yml", "_data/pledge_page.yml", "_data/pledge_embed.yml"):
            en = [k for k in changed_keys if k.startswith("en.")]
            es = [k for k in changed_keys if k.startswith("es.")]
            missing = [k for k in en if "es." + k[3:] not in es] + [k for k in es if "en." + k[3:] not in en]
            if missing:
                spanish.append(f"{path}: changed in one language only: {', '.join(missing[:6])}.")
            elif en or es:
                spanish.append(f"{path}: changes made in both English and Spanish.")

    # ---- deployed sandbox checks
    if args.url:
        base_url = args.url if args.url.endswith("/") else args.url + "/"
        status, _ = fetch(base_url)
        if status != 200:
            blocking.append(f"The sandbox home page {base_url} doesn't load (HTTP {status}). Wait for the build, or check the build status.")
        if letter_dates:
            script_url = urljoin(base_url, LETTER_DATES_SCRIPT)
            if dec14_preview:
                hosted_revision = FUNDRAISING_HOSTED if fundraising_ready else REORDER_HOSTED if reorder_ready else CUT_HOSTED if cut_ready else POSTVOTE_HOSTED if postvote_ready else THUMBNAIL_HOSTED if thumbnail_ready else URGENT_HOME_HOSTED if urgent_home_ready else NUMBERS_MOVED_HOSTED if numbers_moved_ready else ICONS1967_HOSTED if icons1967_preview else VISUAL_HOSTED if visual_preview else ENROLLMENT_HERO_HOSTED if enrollment_hero_preview else ENROLLMENT_DEC11_HOSTED if enrollment_dec11_preview else DEC14_HOSTED
                expected_script = subprocess.run(['git', '-C', str(ROOT), 'show', f'{hosted_revision}:{LETTER_DATES_SCRIPT}'], check=True, capture_output=True).stdout
                notes.append('Deployed letter check is against the currently hosted sandbox only; after deployment separately verify the candidate query URL and bytes.')
            else:
                expected_script = (ROOT / LETTER_DATES_SCRIPT).read_bytes()
            problem = served_letter_problem(script_url, expected_script)
            if problem:
                blocking.append(problem)
        if icons1967_preview and visual_preview and enrollment_hero_preview and enrollment_dec11_preview and letter_dates:
            script_revision = FUNDRAISING_HOSTED if fundraising_ready else REORDER_HOSTED if reorder_ready else CUT_HOSTED if cut_ready else POSTVOTE_HOSTED if postvote_ready else THUMBNAIL_HOSTED if thumbnail_ready else URGENT_HOME_HOSTED if urgent_home_ready else NUMBERS_MOVED_HOSTED if numbers_moved_ready else ICONS1967_HOSTED
            expected_script = subprocess.run(['git', '-C', str(ROOT), 'show', f'{script_revision}:{ENROLLMENT_SCRIPT}'], check=True, capture_output=True).stdout
            problem = served_icons1967_problem(urljoin(base_url, ENROLLMENT_SCRIPT), expected_script)
            if problem:
                blocking.append(problem)
            notes.append('Enrollment script check is against the currently hosted sandbox only; after deployment verify exact candidate bytes at the ordinary URL, including cache behavior.')
        # Load all changed pages at once, then check every unique same-site
        # link at once; messages are reported in the same order as before.
        deployed_pages = [item for item in changed_pages if not (numbers_moved_ready and not urgent_home_ready and item[0] in NUMBERS_MOVED_PAGES.values() and item[3] == 'A')]
        if numbers_moved_ready and not urgent_home_ready:
            notes.append('The two new Numbers Moved routes are absent from the current hosted parent; verify their rendered pages, noindex, banner and assets after deployment.')
        if urgent_home_ready:
            notes.append('Hosted checks refer to the currently hosted parent; verify the exact new homepage, both languages, live news overlay and both flyer links after deployment.')
        page_urls = [urljoin(base_url, page_url(path, fm).lstrip("/")) for path, fm, body, st in deployed_pages]
        with ThreadPoolExecutor(max_workers=LINK_WORKERS) as pool:
            fetched = list(pool.map(fetch, page_urls))
        checked = set()
        to_check = []  # (page url, tag, link, full url) in report order
        for (path, fm, body, st), url, (code, html) in zip(deployed_pages, page_urls, fetched):
            if code != 200:
                blocking.append(f"{url} doesn't load (HTTP {code}).")
                continue
            parser = LinkParser()
            parser.feed(html)
            if video and hero_assets and hero_maintenance and path in HERO_PAGES:
                actual = DiscoveryParser()
                actual.feed(html)
                try:
                    expected = expected_discovery(fm.get("lang"), base_url)
                except (OSError, ValueError):
                    expected = []
                if len(expected) != 1 or actual.sections != expected or actual.depth or actual.inert:
                    blocking.append(f"{url}: deployed video discovery content or sandbox-relative localized link differs from the approved rendering.")
            if video and hero_assets and hero_maintenance and path in VIDEO_FILES:
                approved = LinkParser()
                approved.feed(body)
                existing_form_frame = sorted([("name", "gf_hidden"), ("title", "Form submission"), ("hidden", None)], key=repr)
                actual_frames = [sorted(frame, key=repr) for frame in parser.iframes]
                expected_player = sorted(approved.iframes[0], key=repr) if len(approved.iframes) == 1 else None
                if (expected_player is None or actual_frames.count(expected_player) != 1
                        or actual_frames.count(existing_form_frame) > 1
                        or any(frame not in (expected_player, existing_form_frame) for frame in actual_frames)):
                    blocking.append(f"{url}: deployed video player must be the single exact approved iframe and attributes.")
                rendered_body = re.sub(r"{{ '(.*?)' \| relative_url }}",
                                       lambda m: urlsplit(base_url).path + m.group(1).lstrip("/"), body)
                for marker in (("class", "page-hero"), ("aria-label", "Video")):
                    actual_section, expected_section = DiscoveryParser(marker), DiscoveryParser(marker)
                    actual_section.feed(html)
                    expected_section.feed(rendered_body)
                    if (len(expected_section.sections) != 1 or actual_section.depth or actual_section.inert
                            or actual_section.sections != expected_section.sections):
                        blocking.append(f"{url}: deployed video content differs from the approved rendering.")
            if st == "A":
                sharing_description = fm.get("share_description") or fm.get("description", "")
                expected = {"og:title": fm.get("share_title") or fm.get("title"),
                            "og:description": re.sub(r"<[^>]*>", "", sharing_description)
                            if isinstance(sharing_description, str) else None,
                            "twitter:card": "summary_large_image"}
                image = fm.get("share_image")
                expected["og:image"] = urljoin(base_url, image.lstrip("/")) if isinstance(image, str) else None
                for key, value in expected.items():
                    if not value or parser.metadata.get(key) != [value]:
                        blocking.append(f"{url}: {key} is missing, duplicated or does not match the page sharing settings (expected {value!r}).")
                if not share_image_problem(image, added_files, generic_images):
                    image_url = expected["og:image"]
                    image_status, mime, has_content = fetch_sharing_image(image_url)
                    if image_status != 200 or not mime.startswith("image/") or not has_content:
                        blocking.append(f"{url}: sharing image {image_url} must load with image MIME and nonempty content (HTTP {image_status}, MIME {mime!r}).")
                    if (video and hero_assets and hero_maintenance and path in VIDEO_FILES
                            and (image.lstrip("/") not in VIDEO_FILES
                                 or not fetch_approved_video_card(image_url, VIDEO_FILES[image.lstrip("/")]))):
                        blocking.append(f"{url}: sharing image {image_url} bytes could not be verified against the approved video card.")
            for tag, link in parser.links:
                full = urljoin(url, link)
                parts = urlsplit(full)
                if parts.scheme not in ("http", "https") or full in checked:
                    continue
                checked.add(full)
                if parts.netloc != urlsplit(base_url).netloc:
                    continue  # outside links aren't checked
                to_check.append((url, tag, link, full))
        targets = sorted({full.split("#")[0] for _, _, _, full in to_check})
        with ThreadPoolExecutor(max_workers=LINK_WORKERS) as pool:
            statuses = dict(zip(targets, pool.map(link_status, targets)))
        for url, tag, link, full in to_check:
            c = statuses[full.split("#")[0]]
            if c >= 400 or c == 0:
                blocking.append(f"{url}: broken {'image' if tag == 'img' else 'link'} → {link} (HTTP {c}).")
            elif "/sandbox/" in base_url and "/sandbox/" not in urlsplit(full).path and tag in ("a", "img"):
                warnings.append(f"{url}: {tag} {link} points to the live site instead of the sandbox.")

    report = {"blocking": blocking, "warnings": warnings, "spanish": spanish, "changes": changes, "notes": notes}
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for title, items in (("BLOCKING", blocking), ("WARNINGS", warnings), ("SPANISH", spanish), ("CHANGES", changes), ("NOTES", notes)):
            print(f"{title} ({len(items)})")
            for i in items:
                print(f"  - {i}")
        if blocking:
            result = "NOT READY FOR A VOTE"
        elif letter_dates or ((hero_assets or hero_maintenance) and not hero_publication):
            result = "OK FOR PREVIEW ONLY (vote/publication held)"
        else:
            result = "OK TO VOTE (review warnings)"
        print("RESULT:", result)
    return 1 if blocking else 0


if __name__ == "__main__":
    sys.exit(main())
