"""Synthetic preview fixtures do not attest human authorization."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.tests import test_numbers_revision_preview as previous

ROOT = Path(__file__).resolve().parents[2]
BASE = previous.BASE
ENV = previous.ENV
CHECKER = previous.CHECKER
TEST = 'scripts/tests/test_kids_graphic_preview.py'
CANDIDATE = '3eabb2c52ac67c10c8cef8c970de7e6ff1e2176b'
REVISION_DIGEST = '35d08e1b2083d1439df62dc9a89bda448227cbdc64e9446045d4d657535071a0'
SOURCE_PIN = '6052507216c0fef4e7694fef806612ab0a704d8b508f1a3589f266ad63d6955f'
SOURCE = dict(previous.SOURCE, kids_5ef_zip_message='FIXTURE_ZIP', kids_5ef_zip_sha256='fixture-zip-sha', kids_5ef_correction_message='FIXTURE_CORRECTION', kids_5ef_english_sha256='fixture-en', kids_5ef_spanish_sha256='fixture-es', kids_5ef_screenshot_sha256='fixture-screenshot', kids_5ef_approval_question='FIXTURE_QUESTION', kids_5ef_approval='FIXTURE_APPROVAL')

class KidsGraphicPreviewTests(unittest.TestCase):
    git = previous.NumbersRevisionPreviewTests.git

    def setUp(self):
        early = previous.earlier
        self.records = [early.LETTER, early.NUMBERS, early.PREVIOUS_KIDS, early.HEADLINE,
                        early.historical_record('numbers-zip-*/preview-authorization.json', previous.ZIP_DIGEST),
                        early.historical_record('numbers-adjustment-*/preview-authorization.json', REVISION_DIGEST)]
        if not all(self.records): self.fail('Historical private records unavailable; no test skipped')
        self.digests = [early.LD, early.ND, early.PREVIOUS_KIDS_DIGEST, early.HEADLINE_DIGEST, previous.ZIP_DIGEST, REVISION_DIGEST]
        self.temp = tempfile.TemporaryDirectory(prefix='kids-graphic-preview-'); self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / 'repo'
        subprocess.run(['git', 'clone', '-q', '--no-hardlinks', '--no-checkout', str(ROOT), str(self.repo)], check=True, env=ENV, capture_output=True)
        self.git('checkout', '-qB', 'sandbox/kids-preview-staging', CANDIDATE)
        self.git('remote', 'set-url', 'origin', previous.ORIGIN); self.git('update-ref', 'refs/remotes/origin/main', BASE)
        for name in (CHECKER, TEST): (self.repo / name).write_bytes((ROOT / name).read_bytes())
        checker = self.repo / CHECKER
        pin = hashlib.sha256(json.dumps(SOURCE, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        checker.write_text(checker.read_text().replace(SOURCE_PIN, pin))
        self.git('add', CHECKER, TEST); self.git('commit', '-qm', 'synthetic kids graphic checker')
        self.initial = self.git('rev-parse', 'HEAD').strip(); self.record_path = Path(self.temp.name) / 'synthetic.json'

    def record(self):
        paths = self.git('diff', '--no-renames', '--name-only', BASE + '...HEAD').splitlines()
        return {'version': 1, 'purpose': 'kids-graphic-preview', 'sandbox_id': 'home-hearings-resources', 'source': SOURCE.copy(), 'checkout': str(self.repo.resolve()), 'base_commit': BASE, 'candidate_commit': CANDIDATE, 'head_commit': self.git('rev-parse', 'HEAD').strip(), 'files': [{'path': p, 'sha256': hashlib.sha256((self.repo / p).read_bytes()).hexdigest()} for p in paths]}

    def check(self, record=None, extra=(), digest_override=None, records=None, digests=None):
        self.record_path.write_text(json.dumps(self.record() if record is None else record)); self.record_path.chmod(0o600)
        sha = hashlib.sha256(self.record_path.read_bytes()).hexdigest() if digest_override is None else digest_override
        names = ['letter-dates', 'numbers', 'kids', 'kids-headline', 'numbers-zip', 'numbers-revision']
        args = [sys.executable, str(self.repo / CHECKER)]
        for name, path, digest in zip(names, self.records if records is None else records, self.digests if digests is None else digests):
            args += ['--' + name + '-preview-approval-file', path, '--' + name + '-preview-review-sha256', digest]
        args += ['--kids-graphic-preview-approval-file', str(self.record_path), '--kids-graphic-preview-review-sha256', sha]
        p = subprocess.run(args + list(extra), env=ENV, capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr

    def test_exact_candidate_is_preview_only(self):
        code, output = self.check()
        self.assertEqual(code, 0, output)
        self.assertIn('OK FOR PREVIEW ONLY (vote/publication held)', output)
        self.assertIn('six source-link placeholders', output)
        self.assertIn('missing caption tracks', output)
        self.assertIn('two Kids brief', output)

    def test_bad_records_and_provenance_are_rejected(self):
        for digest in ('', '0' * 64):
            code, output = self.check(digest_override=digest); self.assertNotEqual(code, 0); self.assertIn('record', output)
        for key, value in [('source', {}), ('source', dict(SOURCE, kids_5ef_approval='WRONG')), ('checkout', '/wrong'), ('base_commit', '0' * 40), ('candidate_commit', '0' * 40), ('head_commit', '0' * 40), ('files', []), ('extra', True)]:
            with self.subTest(key=key, value=value):
                record = self.record(); record[key] = value
                code, output = self.check(record=record); self.assertNotEqual(code, 0); self.assertIn('Invalid letter dates preview approval', output)
        fake = Path(self.temp.name) / 'corrupt.json'
        for i, original in enumerate(self.records):
            with self.subTest(historical=i):
                fake.write_bytes(Path(original).read_bytes() + b' '); fake.chmod(0o600)
                files = list(self.records); files[i] = str(fake)
                code, output = self.check(records=files); self.assertNotEqual(code, 0); self.assertIn('record digest mismatch', output)
                digests = list(self.digests); digests[i] = hashlib.sha256(fake.read_bytes()).hexdigest()
                code, output = self.check(records=files, digests=digests); self.assertNotEqual(code, 0); self.assertIn('historical', output)

    def test_origin_base_branch_url_and_dirty_index(self):
        code, output = self.check(extra=('--base', 'HEAD')); self.assertNotEqual(code, 0); self.assertIn('base, branch or HEAD mismatch', output)
        self.git('checkout', '-qb', 'sandbox/renamed')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('base, branch or HEAD mismatch', output)
        self.git('checkout', 'sandbox/kids-preview-staging')
        self.git('remote', 'set-url', '--add', '--push', 'origin', previous.ORIGIN)
        self.git('remote', 'set-url', '--add', '--push', 'origin', 'https://invalid.example/')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('origin fetch or push URL mismatch', output)
        self.git('config', '--unset-all', 'remote.origin.pushurl')
        self.check(); digest = hashlib.sha256(self.record_path.read_bytes()).hexdigest()
        snippet = 'import sys; from scripts.sandbox_check import load_kids_preview; a=sys.argv[1:]; load_kids_preview(*a[:8], *a[8:10], True, *a[10:12], True, *a[12:14], True, *a[14:16], True)'
        letter, numbers, kids, headline, oldzip, revision = self.records
        common = [sys.executable, '-c', snippet, kids, self.digests[2], numbers, self.digests[1], letter, self.digests[0], 'origin/main']
        for url, ok in [('https://forabrighterevanston.org/sandbox/home-hearings-resources/', True), ('https://forabrighterevanston.org/sandbox/other/', False)]:
            p = subprocess.run(common + [url, headline, self.digests[3], oldzip, self.digests[4], revision, self.digests[5], str(self.record_path), digest], cwd=self.repo, env=ENV, capture_output=True, text=True)
            self.assertEqual(p.returncode == 0, ok, p.stderr)
            if not ok: self.assertIn('sandbox URL mismatch', p.stderr)
        article = 'articles/the-kids-this-plan-overlooks/index.html'
        with (self.repo / article).open('ab') as f: f.write(b' ')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output)
        self.git('add', article); code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output)
        self.git('reset', '--hard', self.initial)
        for flag, undo in [('--assume-unchanged', '--no-assume-unchanged'), ('--skip-worktree', '--no-skip-worktree')]:
            self.git('update-index', flag, 'data/news.json')
            code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('hidden index flags', output)
            self.git('update-index', undo, 'data/news.json')
        exclude = Path(self.temp.name) / 'exclude'; exclude.write_text('ignored-fixture\n'); self.git('config', 'core.excludesFile', str(exclude))
        for name in ('ignored-fixture', 'untracked-fixture'):
            extra = self.repo / name; extra.write_text('x')
            code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output); extra.unlink()

    def test_trusted_index_and_merge_commit_fail_closed(self):
        name = 'README.md'; path = self.repo / name
        self.assertNotIn(name, {item['path'] for item in self.record()['files']})
        self.git('config', 'core.trustctime', 'false'); self.git('config', 'core.checkStat', 'minimal')
        os.utime(path, ns=(1600000000000000000, 1600000000000000000)); self.git('update-index', '--refresh', '--', name)
        original = path.read_bytes(); st = path.stat(); path.write_bytes(bytes([original[0] ^ 1]) + original[1:]); os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertEqual(self.git('status', '--porcelain=v1'), '')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('tracked working bytes differ', output)
        path.write_bytes(original); os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        tree = self.git('rev-parse', 'HEAD^{tree}').strip(); alt_tree = self.git('rev-parse', CANDIDATE + '^{tree}').strip()
        second = self.git('commit-tree', alt_tree, '-p', CANDIDATE, '-m', 'synthetic second parent').strip()
        merge = self.git('commit-tree', tree, '-p', CANDIDATE, '-p', second, '-m', 'synthetic merge').strip()
        self.git('reset', '--hard', merge)
        self.assertEqual(self.git('rev-list', '--parents', '-n', '1', 'HEAD').split(), [merge, CANDIDATE, second])
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('exact sole parents', output)

    def test_committed_extra_files_css_script_media_and_modes_are_rejected(self):
        for name, addition in [('assets/css/kids-home-box.css', b'\nbody{color:red}'), ('assets/css/kids-overlooked.css', b'\nbody{color:red}'), ('assets/js/kids-overlooked-graphic.js', b'\nfetch("https://invalid.example")'), ('assets/img/kids-overlooked/FABE_Overlooked_Reel_Dewey_TWI_Spicuzza.mp4', b'corrupt'), ('assets/img/kids-overlooked/extra.mp4', b'not allowed'), ('articles/the-kids-this-plan-overlooks/index.html', b'\n<script>alert(1)</script>'), ('docs/extra.md', b'not allowed')]:
            with self.subTest(name=name):
                p = self.repo / name; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes((p.read_bytes() if p.exists() else b'') + addition)
                self.git('add', name); self.git('commit', '--amend', '-qm', 'synthetic unauthorized change')
                code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and Kids graphic tests', output)
                self.git('reset', '--hard', self.initial)
        name = 'assets/js/kids-overlooked-graphic.js'
        (self.repo / name).chmod(0o755); self.git('add', name); self.git('commit', '--amend', '-qm', 'synthetic executable')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and Kids graphic tests', output)
        self.git('reset', '--hard', self.initial)
        (self.repo / name).unlink(); (self.repo / name).symlink_to('/etc/hosts'); self.git('add', name); self.git('commit', '--amend', '-qm', 'synthetic symlink')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and Kids graphic tests', output)

    def test_media_scope_and_generic_safety_checks(self):
        from scripts.sandbox_check import graphic_video_problem, scoped_css_problem
        page = (ROOT / 'articles/the-kids-this-plan-overlooks/index.html').read_text()
        self.assertIsNone(graphic_video_problem(page))
        for before, after in [('video controls preload="none"', 'video autoplay controls preload="none"'), ('preload="none"', 'preload="auto"'), ('FABE_Overlooked_Reel_Dewey_TWI_Spicuzza.mp4', 'other.mp4'), ('</video>', '<script>alert(1)</script></video>')]:
            self.assertIn(before, page); self.assertIsNotNone(graphic_video_problem(page.replace(before, after, 1)))
        self.assertIsNotNone(scoped_css_problem('.kids-home-box p{color:red} body{color:red}', '.kids-home-box'))
        self.assertIsNotNone(scoped_css_problem('.kids-article p{color:red} body{color:red}', '.kids-article'))
        checker = self.repo / CHECKER; original = checker.read_text()
        probes = [('35f37a7d1692cd9174be98cbb5d8a4433bb469fdb78ae2c6d1a67ac1394ea417', '0' * 64, 'script digest or size mismatch'),
                  ('96f15617d78332d5b777b8acfe0a247f1d412f9c1781609e2bdfe78cc3a6d108', '0' * 64, 'approved video size or digest mismatch'),
                  ('WARN_PATTERNS = [', 'UNSAFE.append((re.compile(r"Angelo Spicuzza", re.I), "test unsafe marker"))\nWARN_PATTERNS = [', 'adds test unsafe marker')]
        for old, new, expected in probes:
            with self.subTest(expected=expected):
                checker.write_text(original.replace(old, new, 1)); self.git('add', CHECKER); self.git('commit', '--amend', '-qm', 'synthetic safety probe')
                code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn(expected, output)

if __name__ == '__main__': unittest.main()
