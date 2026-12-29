"""Simplified sandbox checker: real CLI against temporary Git repositories."""
import base64
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CHECKER = Path(__file__).resolve().parents[1] / "sandbox_check.py"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=")


class SandboxCheckTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.write("scripts/sandbox_check.py", CHECKER.read_text())
        self.write("_layouts/default.html", "<main>{{ content }}</main>\n")
        self.write("_data/i18n/en.yml", "home:\n  title: Hello\n  share_image: /assets/img/home.png\n")
        self.write("_data/i18n/es.yml", "home:\n  title: Hola\n  share_image: /assets/img/home.png\n")
        self.write("_data/pledge.yml", "endpoint: https://example.invalid/a\nen:\n  title: Pledge\nes:\n  title: Compromiso\n")
        self.write("data/news.json", "[]\n")
        self.write("assets/css/main.css", "body{}\n")
        self.page("about/index.html", alt_url="/es/acerca/")
        self.page("es/acerca/index.html", lang="es", alt_url="/about/")
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Checker Test")
        self.git("config", "user.email", "checker@example.invalid")
        self.git("add", "-A")
        self.git("commit", "-qm", "live site")
        self.git("checkout", "-q", "-b", "sandbox/test")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True, text=True).stdout

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def page(self, path, body="<p>Content</p>", **fields):
        data = dict(layout="default", lang="en", title="A page", description="About it.")
        data.update(fields)
        self.write(path, "---\n" + "\n".join(f"{k}: {json.dumps(v)}" for k, v in data.items()) + "\n---\n" + body + "\n")

    def check(self, message="update", *args):
        self.git("add", "-A")
        self.git("commit", "-qm", message, "--allow-empty")
        result = subprocess.run([sys.executable, str(self.root / "scripts/sandbox_check.py"),
                                 "--base", "main", "--json", *args], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.stderr, "")
        return result.returncode, json.loads(result.stdout)

    def test_text_change_in_both_languages_is_ready(self):
        self.write("_data/i18n/en.yml", "home:\n  title: Hello there\n  share_image: /assets/img/home.png\n")
        self.write("_data/i18n/es.yml", "home:\n  title: Hola a todos\n  share_image: /assets/img/home.png\n")
        code, report = self.check()
        self.assertEqual((code, report["blocking"], report["owner"]), (0, [], []))

    def test_new_page_with_its_own_card_is_ready(self):
        (self.root / "assets/img").mkdir(parents=True, exist_ok=True)
        (self.root / "assets/img/faq.png").write_bytes(PNG)
        self.page("faq/index.html", share_image="/assets/img/faq.png")
        code, report = self.check()
        self.assertEqual(code, 0, report)

    def test_prebuilt_page_edit_is_ready(self):
        self.write("es/opciones/index.html", "---\nlayout: null\nlang: es\n---\n<html><head><title>Viejo</title></head></html>\n")
        self.git("add", "-A"); self.git("commit", "-qm", "prebuilt"); self.git("branch", "-f", "main", "HEAD")
        self.write("es/opciones/index.html", "---\nlayout: null\nlang: es\n---\n<html><head><title>Un camino mejor</title></head></html>\n")
        code, report = self.check()
        self.assertEqual(report["blocking"], [])
        self.assertEqual(code, 0)

    def test_new_prebuilt_page_needs_no_card(self):
        self.write("es/recursos/index.html", "---\nlayout: null\nlang: es\n---\n<html><head><title>Recursos</title></head></html>\n")
        self.write("plain/index.html", "<html><head><title>Plain</title></head></html>\n")
        code, report = self.check()
        self.assertEqual(report["blocking"], [])

    def test_redirect_stub_is_ready(self):
        self.write("_layouts/redirect.html", "<meta http-equiv=refresh>\n")
        self.git("add", "-A"); self.git("commit", "-qm", "layout"); self.git("branch", "-f", "main", "HEAD")
        self.write("old/index.html", "---\nlayout: redirect\nlang: en\nredirect_to: /about/\nsitemap: false\n---\n")
        code, report = self.check()
        self.assertEqual(report["blocking"], [])

    def test_prebuilt_page_with_secret_still_blocks(self):
        fake_key = "AKIA" + "ABCDEFGHIJKLMNOP"
        self.write("es/x/index.html", "---\nlayout: null\nlang: es\n---\n<script>k='" + fake_key + "'</script>\n")
        code, report = self.check()
        self.assertEqual(code, 1)

    def test_css_closing_braces_in_prebuilt_page_are_fine(self):
        self.write("home2/index.html", "---\nlayout: null\nlang: en\n---\n<style>@media(x){a{b:c}}</style><script>if(a){if(b){c()}}</script>{% endraw %}\n")
        code, report = self.check()
        self.assertEqual(report["blocking"], [])

    def test_unclosed_liquid_tag_blocks(self):
        self.write("about/index.html", "---\nlayout: default\nlang: en\ntitle: A\ndescription: B\n---\n<p>{{ page.title </p>\n")
        code, report = self.check()
        self.assertEqual(code, 1)
        self.assertTrue(any("never closed" in b for b in report["blocking"]))

    def test_new_prebuilt_page_copy_needs_no_owner(self):
        html = "---\nlayout: null\nlang: en\n---\n<html><head><link rel=stylesheet href=/assets/x.css><script src=/assets/x.js></script></head><body><form action=/x></form></body></html>\n"
        self.write("old/index.html", html)
        self.git("add", "-A"); self.git("commit", "-qm", "old"); self.git("branch", "-f", "main", "HEAD")
        self.write("new/index.html", html)
        code, report = self.check()
        self.assertEqual(report["blocking"], [])
        self.assertEqual(report["owner"], [])

    def test_new_outside_script_host_needs_owner(self):
        self.write("x/index.html", "---\nlayout: null\nlang: en\n---\n<script src=\"https://evil.example.com/a.js\"></script>\n")
        code, report = self.check()
        self.assertEqual(code, 3)
        self.assertTrue(any("evil.example.com" in o for o in report["owner"]))

    def test_redesign_images_are_media(self):
        (self.root / "assets/redesign-static/assets/img").mkdir(parents=True, exist_ok=True)
        (self.root / "assets/redesign-static/assets/img/p.png").write_bytes(PNG)
        code, report = self.check()
        self.assertEqual(report["blocking"], [])
        self.assertEqual(report["owner"], [])

    def test_permalink_collision_blocks(self):
        self.write("a/index.html", "---\nlayout: default\nlang: en\ntitle: A\ndescription: B\npermalink: /same/\n---\nA\n")
        self.git("add", "-A"); self.git("commit", "-qm", "a"); self.git("branch", "-f", "main", "HEAD")
        self.write("b/index.html", "---\nlayout: default\nlang: en\ntitle: B\ndescription: B\npermalink: /same/\n---\nB\n")
        code, report = self.check()
        self.assertEqual(code, 1)
        self.assertTrue(any("already used" in b for b in report["blocking"]))

    def test_new_page_without_card_only_warns(self):
        self.page("faq/index.html")
        code, report = self.check()
        self.assertEqual(report["blocking"], [])
        self.assertTrue(any("share_image" in w for w in report["warnings"]))

    def test_new_page_with_missing_card_file_blocks(self):
        self.page("faq/index.html", share_image="/assets/img/nope.png")
        code, report = self.check()
        self.assertEqual(code, 1)
        self.assertTrue(any("doesn't exist" in b for b in report["blocking"]))

    def test_generic_home_card_only_warns(self):
        (self.root / "assets/img").mkdir(parents=True, exist_ok=True)
        (self.root / "assets/img/home.png").write_bytes(PNG)
        self.page("faq/index.html", share_image="/assets/img/home.png")
        code, report = self.check()
        self.assertEqual(report["blocking"], [])
        self.assertTrue(any("generic" in w for w in report["warnings"]))

    def test_news_change_blocks(self):
        self.write("data/news.json", '[{"title": "x"}]\n')
        code, report = self.check()
        self.assertEqual(code, 1)
        self.assertTrue(any("news" in b for b in report["blocking"]))

    def test_secret_blocks(self):
        fake_token = "ghp" + "_abcdefghijklmnopqrstuvwxyz0123"
        self.write("_data/i18n/en.yml", "home:\n  title: " + fake_token + "\n  share_image: /assets/img/home.png\n")
        code, report = self.check()
        self.assertTrue(any("token" in b for b in report["blocking"]))

    def test_missing_layout_blocks_but_title_and_lang_only_warn(self):
        self.write("about/index.html", "---\nlayout: missing\nlang: fr\n---\n<p>x</p>\n")
        code, report = self.check()
        self.assertEqual(code, 1)
        self.assertTrue(any("layout" in b for b in report["blocking"]))
        self.assertFalse(any(w in " ".join(report["blocking"]) for w in ("lang", "title", "description")))
        warned = " ".join(report["warnings"])
        for word in ("lang", "title", "description"):
            self.assertIn(word, warned)

    def test_big_video_warns_and_huge_file_blocks(self):
        (self.root / "assets/img").mkdir(parents=True, exist_ok=True)
        (self.root / "assets/img/reel.mp4").write_bytes(b"0" * (7 * 1024 * 1024))
        code, report = self.check()
        self.assertEqual(report["blocking"], [])
        self.assertEqual(report["owner"], [])
        self.assertTrue(any("7.0 MB" in w for w in report["warnings"]))
        (self.root / "assets/files").mkdir(parents=True, exist_ok=True)
        (self.root / "assets/files/huge.pdf").write_bytes(b"0" * (96 * 1024 * 1024))
        code, report = self.check()
        self.assertEqual(code, 1)

    def test_structural_changes_need_owner_ok_not_blocking(self):
        self.write("assets/css/main.css", "body{color:red}\n")
        self.write("assets/js/new.js", "console.log(1)\n")
        self.write("_config.yml", "title: x\n")
        self.write("scripts/sandbox_check.py", CHECKER.read_text() + "\n# tweak\n")
        self.write("assets/files/hearing.ics", "BEGIN:VCALENDAR\nEND:VCALENDAR\n")
        self.page("about/index.html", body="<script>x()</script>", css="x.css")
        self.git("rm", "-q", "es/acerca/index.html")
        code, report = self.check()
        self.assertEqual(code, 3, report)
        self.assertEqual(report["blocking"], [])
        owner = " ".join(report["owner"])
        for item in ("main.css", "new.js", "_config.yml", "sandbox_check.py", "script", "'css'", "deleted"):
            self.assertIn(item, owner)

    def test_owner_approval_trailer_clears_owner_items(self):
        self.write("assets/css/main.css", "body{color:red}\n")
        code, report = self.check("Restyle\n\nOwner-approval: Kerstin in #website, 2026-12-26 14:05")
        self.assertEqual(code, 0)
        self.assertEqual(len(report["approvals"]), 1)

    def test_approval_from_someone_else_does_not_count(self):
        self.write("assets/css/main.css", "body{color:red}\n")
        code, report = self.check("Restyle\n\nOwner-approval: Ana in #website")
        self.assertEqual(code, 3)

    def test_pledge_settings_need_owner_ok_wording_does_not(self):
        self.write("_data/pledge.yml", "endpoint: https://example.invalid/b\nen:\n  title: Pledge now\nes:\n  title: Comprométete\n")
        code, report = self.check()
        self.assertEqual(code, 3)
        self.assertEqual(len(report["owner"]), 1)
        self.assertIn("endpoint", report["owner"][0])

    def test_one_language_change_is_reported_not_blocked(self):
        self.page("about/index.html", alt_url="/es/acerca/", body="<p>New text</p>")
        code, report = self.check()
        self.assertEqual(code, 0)
        self.assertTrue(any("did not" in s for s in report["spanish"]))

    def test_templates_are_normal_work_but_new_code_needs_owner(self):
        self.write("_includes/card.html", "<div>{% for x in site.data.list %}{{ x }}{% endfor %}</div>\n")
        code, report = self.check()
        self.assertEqual(code, 0, report)
        self.write("_includes/card.html", "<div onclick=\"x()\"></div><script>y()</script>\n")
        code, report = self.check()
        self.assertEqual(code, 3)

    def test_old_approval_options_are_ignored_not_fatal(self):
        code, report = self.check("noop", "--approval-file", "/private/x.json")
        self.assertEqual(code, 0)
        self.assertTrue(report["warnings"][0].startswith("Ignored old options"))


if __name__ == "__main__":
    unittest.main()
