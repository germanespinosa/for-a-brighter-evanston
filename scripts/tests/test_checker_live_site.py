"""The checker must never block the live site.

Every page and page-text file that is live today is, by definition, fine. This test
copies the real repository, edits every page and text file, copies every page to a new
address (what moving a page does), and runs the checker. Any blocking result is a
false alarm in the checker and fails the build, so a checker change that would stop
the team's normal work can't reach main.
"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CHECKER = Path(__file__).resolve().parents[1] / "sandbox_check.py"
SKIP_PREFIXES = ("_", "docs/", "scripts/", ".github/", "apps-script/", "vendor/", "node_modules/")


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout


class LiveSiteNeverBlocked(unittest.TestCase):
    def test_every_live_page_passes_edited_and_moved(self):
        sys.path.insert(0, str(CHECKER.parent))
        import sandbox_check as c  # noqa: E402

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            subprocess.run(["git", "clone", "-q", str(REPO), str(root)], check=True)
            git(root, "config", "user.email", "test@example.com")
            git(root, "config", "user.name", "test")
            git(root, "branch", "-q", "base", "HEAD")
            files = git(root, "ls-files").split()
            pages = [f for f in files if f.endswith((".html", ".md")) and not f.startswith(SKIP_PREFIXES)
                     and "/" in f or f in ("index.html", "404.html")]
            pages = [f for f in pages if not f.startswith(SKIP_PREFIXES) and f not in ("README.md", "AGENTS.md")]
            self.assertGreater(len(pages), 20)
            for f in pages:
                p = root / f
                with p.open("a", encoding="utf-8") as h:
                    h.write("\n<!-- edited -->\n" if f.endswith(".html") else "\n")
            for f in files:
                if f in c.TEXT_DATA_FILES:
                    with (root / f).open("a", encoding="utf-8") as h:
                        h.write("\n# edited\n")
            for f in pages:
                text = (root / f).read_text(encoding="utf-8", errors="ignore")
                head = text.split("\n---", 1)[0] if text.startswith("---") else ""
                if "permalink:" in head:
                    continue  # a copy would claim the same address; that collision is a real problem
                dst = root / "moved" / f
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(root / f, dst)
            git(root, "add", "-A")
            git(root, "commit", "-qm", "edit and move every page")
            result = subprocess.run([sys.executable, str(CHECKER), "--base", "base", "--json"],
                                    cwd=root, capture_output=True, text=True)
            report = json.loads(result.stdout)
            self.assertEqual(report["blocking"], [], "the checker blocks pages that are live and working")
            noisy = [o for o in report["owner"] if not o.startswith(("404.html",))]
            self.assertEqual(noisy, [], "moving or editing live pages should not need an owner's yes")


if __name__ == "__main__":
    unittest.main()
