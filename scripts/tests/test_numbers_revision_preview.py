"""Synthetic review records are fixtures, not independent authorization."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.tests import test_numbers_zip_preview as earlier

ROOT = Path(__file__).resolve().parents[2]
BASE = earlier.BASE
ENV = earlier.ENV
CHECKER = earlier.CHECKER
TEST = 'scripts/tests/test_numbers_revision_preview.py'
CANDIDATE = '4b6549d7d6e760508dc8a4de748d01921d6d07c8'
ZIP_DIGEST = '9f0b37464686f19130edbf763f0719fce2481ce34e82bf408e8d5f0ec137f8f3'
SOURCE_PIN = '89681eed5c295d9339ee642c197254d46c44a705f0376cadb50d8b448c0c1ab2'
SOURCE = dict(earlier.SOURCE, alert_request='FIXTURE_ALERT', zip_revision_message='FIXTURE_REVISION', revision_zip_sha256='fixture-revision-zip', revision_html_sha256='fixture-revision-html', revision_approval_question='FIXTURE_REVISION_QUESTION', revision_approval='FIXTURE_REVISION_APPROVAL')
ORIGIN = 'git@github.com:germanespinosa/for-a-brighter-evanston.git'

class NumbersRevisionPreviewTests(unittest.TestCase):
    git = earlier.KidsPreviewTests.git

    def setUp(self):
        self.records = [earlier.LETTER, earlier.NUMBERS, earlier.PREVIOUS_KIDS, earlier.HEADLINE,
            earlier.historical_record('numbers-zip-*/preview-authorization.json', ZIP_DIGEST)]
        if not all(self.records):
            self.fail('Required historical fixture records are unavailable; no tests may be skipped')
        self.temp = tempfile.TemporaryDirectory(prefix='numbers-revision-preview-')
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / 'repo'
        subprocess.run(['git', 'clone', '-q', '--no-hardlinks', '--no-checkout', str(ROOT), str(self.repo)], check=True, env=ENV, capture_output=True)
        self.git('checkout', '-qB', 'sandbox/kids-preview-staging', CANDIDATE)
        self.git('remote', 'set-url', 'origin', ORIGIN)
        self.git('update-ref', 'refs/remotes/origin/main', BASE)
        for name in (CHECKER, TEST):
            (self.repo / name).write_bytes((ROOT / name).read_bytes())
        checker = self.repo / CHECKER
        pin = hashlib.sha256(json.dumps(SOURCE, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        checker.write_text(checker.read_text().replace(SOURCE_PIN, pin))
        self.git('add', CHECKER, TEST); self.git('commit', '-qm', 'synthetic revision checker')
        self.initial = self.git('rev-parse', 'HEAD').strip()
        self.record_path = Path(self.temp.name) / 'synthetic.json'

    def record(self):
        paths = self.git('diff', '--no-renames', '--name-only', BASE + '...HEAD').splitlines()
        return {'version': 1, 'purpose': 'numbers-revision-preview', 'sandbox_id': 'home-hearings-resources', 'source': SOURCE.copy(), 'checkout': str(self.repo.resolve()), 'base_commit': BASE, 'candidate_commit': CANDIDATE, 'head_commit': self.git('rev-parse', 'HEAD').strip(), 'files': [{'path': p, 'sha256': hashlib.sha256((self.repo / p).read_bytes()).hexdigest()} for p in paths]}

    def check(self, record=None, extra=(), digest_override=None, records=None, digests=None):
        self.record_path.write_text(json.dumps(self.record() if record is None else record)); self.record_path.chmod(0o600)
        digest = digest_override if digest_override is not None else hashlib.sha256(self.record_path.read_bytes()).hexdigest()
        records = self.records if records is None else records
        digests = [earlier.LD, earlier.ND, earlier.PREVIOUS_KIDS_DIGEST, earlier.HEADLINE_DIGEST, ZIP_DIGEST] if digests is None else digests
        names = ['letter-dates', 'numbers', 'kids', 'kids-headline', 'numbers-zip']
        args = [sys.executable, str(self.repo / CHECKER)]
        for name, path, sha in zip(names, records, digests):
            args += ['--' + name + '-preview-approval-file', path, '--' + name + '-preview-review-sha256', sha]
        args += ['--numbers-revision-preview-approval-file', str(self.record_path), '--numbers-revision-preview-review-sha256', digest]
        p = subprocess.run(args + list(extra), env=ENV, capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr

    def test_exact_candidate_is_preview_only(self):
        code, output = self.check()
        self.assertEqual(code, 0, output)
        self.assertIn('OK FOR PREVIEW ONLY (vote/publication held)', output)
        self.assertIn('six source-link placeholders', output)
        self.assertIn('missing caption tracks', output)

    def test_unapproved_tracked_file_drift_with_trusted_index_is_rejected(self):
        name = 'README.md'
        self.assertNotIn(name, {item['path'] for item in self.record()['files']})
        path = self.repo / name
        self.git('config', 'core.trustctime', 'false')
        self.git('config', 'core.checkStat', 'minimal')
        os.utime(path, ns=(1600000000000000000, 1600000000000000000))
        self.git('update-index', '--refresh', '--', name)
        before = path.read_bytes(); stat = path.stat()
        self.assertTrue(before)
        path.write_bytes(bytes([before[0] ^ 1]) + before[1:])
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        self.assertEqual(len(path.read_bytes()), len(before))
        self.assertEqual(path.stat().st_mtime_ns, stat.st_mtime_ns)
        self.assertNotEqual(path.read_bytes(), before)
        self.assertEqual(self.git('status', '--porcelain=v1'), '')
        code, output = self.check()
        self.assertNotEqual(code, 0, output)
        self.assertIn('README.md: tracked working bytes differ', output)

    def test_merge_commit_with_candidate_first_parent_is_rejected(self):
        tree = self.git('rev-parse', 'HEAD^{tree}').strip()
        alt_tree = self.git('rev-parse', CANDIDATE + '^{tree}').strip()
        second = self.git('commit-tree', alt_tree, '-p', CANDIDATE, '-m', 'synthetic second parent').strip()
        merge = self.git('commit-tree', tree, '-p', CANDIDATE, '-p', second, '-m', 'synthetic merge').strip()
        self.git('reset', '--hard', merge)
        self.assertEqual(self.git('rev-list', '--parents', '-n', '1', 'HEAD').split(), [merge, CANDIDATE, second])
        self.assertEqual(self.git('status', '--porcelain=v1'), '')
        code, output = self.check()
        self.assertNotEqual(code, 0, output)
        self.assertIn('revision chain must use exact direct parents', output)

    def test_wrong_fetch_origin_is_rejected(self):
        self.git('remote', 'set-url', '--push', 'origin', ORIGIN)
        self.git('remote', 'set-url', 'origin', 'https://invalid.example/')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('origin fetch or push URL mismatch', output)

    def test_wrong_push_origin_is_rejected(self):
        self.git('remote', 'set-url', '--push', 'origin', 'https://invalid.example/')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('origin fetch or push URL mismatch', output)

    def test_multiple_push_origins_are_rejected(self):
        self.git('remote', 'set-url', '--add', '--push', 'origin', ORIGIN)
        self.git('remote', 'set-url', '--add', '--push', 'origin', 'https://invalid.example/')
        self.assertEqual(len(self.git('remote', 'get-url', '--all', '--push', 'origin').splitlines()), 2)
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('origin fetch or push URL mismatch', output)

    def test_duplicate_push_and_multiple_fetch_origins_are_rejected(self):
        self.git('remote', 'set-url', '--add', '--push', 'origin', ORIGIN)
        self.git('remote', 'set-url', '--add', '--push', 'origin', ORIGIN)
        self.assertEqual(self.git('remote', 'get-url', '--all', '--push', 'origin').splitlines(), [ORIGIN, ORIGIN])
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('origin fetch or push URL mismatch', output)
        self.git('config', '--unset-all', 'remote.origin.pushurl')
        self.git('remote', 'set-url', '--add', 'origin', 'https://invalid.example/')
        self.assertEqual(len(self.git('remote', 'get-url', '--all', 'origin').splitlines()), 2)
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('origin fetch or push URL mismatch', output)

    def test_new_and_historical_records_fail_closed(self):
        for digest in ('', '0' * 64):
            code, output = self.check(digest_override=digest); self.assertNotEqual(code, 0); self.assertIn('record', output)
        for key, value in [('source', dict(SOURCE, revision_approval='WRONG')), ('source', {}), ('checkout', '/wrong'), ('base_commit', '0' * 40), ('candidate_commit', '0' * 40), ('head_commit', '0' * 40), ('files', []), ('extra', True)]:
            with self.subTest(key=key, value=value):
                record = self.record(); record[key] = value
                code, output = self.check(record=record); self.assertNotEqual(code, 0); self.assertIn('Invalid letter dates preview approval', output)
        original_digests = [earlier.LD, earlier.ND, earlier.PREVIOUS_KIDS_DIGEST, earlier.HEADLINE_DIGEST, ZIP_DIGEST]
        fake = Path(self.temp.name) / 'corrupt.json'
        for i, original in enumerate(self.records):
            with self.subTest(historical=i):
                fake.write_bytes(Path(original).read_bytes() + b' '); fake.chmod(0o600)
                files = list(self.records); files[i] = str(fake)
                code, output = self.check(records=files); self.assertNotEqual(code, 0); self.assertIn('record digest mismatch', output)
                digests = list(original_digests); digests[i] = hashlib.sha256(fake.read_bytes()).hexdigest()
                code, output = self.check(records=files, digests=digests); self.assertNotEqual(code, 0); self.assertIn('historical', output)

    def test_historical_zip_blobs_are_checked_independently(self):
        prior = json.loads(Path(self.records[-1]).read_text()); prior['files'][0]['sha256'] = '0' * 64
        fake = Path(self.temp.name) / 'forged.json'; fake.write_text(json.dumps(prior)); fake.chmod(0o600)
        fake_digest = hashlib.sha256(fake.read_bytes()).hexdigest()
        checker = self.repo / CHECKER; checker.write_text(checker.read_text().replace(ZIP_DIGEST, fake_digest))
        self.git('add', CHECKER); self.git('commit', '--amend', '-qm', 'synthetic historical blob probe')
        files = list(self.records); files[-1] = str(fake)
        digests = [earlier.LD, earlier.ND, earlier.PREVIOUS_KIDS_DIGEST, earlier.HEADLINE_DIGEST, fake_digest]
        code, output = self.check(records=files, digests=digests); self.assertNotEqual(code, 0); self.assertIn('historical ZIP blob mismatch', output)

    def test_extra_commit_is_rejected_even_without_tree_changes(self):
        self.git('commit', '--allow-empty', '-qm', 'synthetic extra ancestry')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('revision chain must use exact direct parents', output)

    def test_base_branch_origin_url_and_index_fail_closed(self):
        code, output = self.check(extra=('--base', 'HEAD')); self.assertNotEqual(code, 0); self.assertIn('base, branch or HEAD mismatch', output)
        no_records = subprocess.run([sys.executable, str(self.repo / CHECKER), '--base', 'HEAD'], env=ENV, capture_output=True, text=True)
        self.assertNotEqual(no_records.returncode, 0); self.assertIn('Invalid letter dates preview approval', no_records.stdout)
        self.git('checkout', '-qb', 'sandbox/renamed')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('base, branch or HEAD mismatch', output)
        self.git('checkout', '--detach')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('base, branch or HEAD mismatch', output)
        self.git('checkout', 'sandbox/kids-preview-staging')
        self.git('remote', 'remove', 'origin'); self.git('update-ref', 'refs/remotes/origin/main', BASE)
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('Invalid letter dates preview approval', output)
        self.git('remote', 'add', 'origin', ORIGIN); self.git('update-ref', 'refs/remotes/origin/main', BASE)
        self.check(); digest = hashlib.sha256(self.record_path.read_bytes()).hexdigest()
        snippet = 'import sys; from scripts.sandbox_check import load_kids_preview; a=sys.argv[1:]; load_kids_preview(*a[:8], *a[8:10], True, *a[10:12], True, *a[12:14], True)'
        letter, numbers, kids, headline, oldzip = self.records
        common = [sys.executable, '-c', snippet, kids, earlier.PREVIOUS_KIDS_DIGEST, numbers, earlier.ND, letter, earlier.LD, 'origin/main']
        for url, ok in [('https://forabrighterevanston.org/sandbox/home-hearings-resources/', True), ('https://forabrighterevanston.org/sandbox/other/', False)]:
            p = subprocess.run(common + [url, headline, earlier.HEADLINE_DIGEST, oldzip, ZIP_DIGEST, str(self.record_path), digest], cwd=self.repo, env=ENV, capture_output=True, text=True)
            self.assertEqual(p.returncode == 0, ok, p.stderr)
            if not ok: self.assertIn('sandbox URL mismatch', p.stderr)
        article = 'articles/numbers-that-arent-real/index.html'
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

    def test_mutation_extra_file_media_and_modes_fail_closed(self):
        for name, addition in [('articles/numbers-that-arent-real/index.html', b'\nsixth edit'), ('articles/numbers-that-arent-real/index.html', b'\n<script>alert(1)</script>'), ('_includes/alert-bar.html', b'\nextra'), ('assets/css/numbers-that-arent-real.css', b'\nbody{color:red}'), ('assets/video/numbers/Clip_Callahan_Its_a_Tool.mp4', b'corrupt'), ('assets/video/numbers/unapproved.mp4', b'not allowed'), ('docs/extra.md', b'not allowed')]:
            with self.subTest(name=name, addition=addition):
                p = self.repo / name; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes((p.read_bytes() if p.exists() else b'') + addition)
                self.git('add', name); self.git('commit', '--amend', '-qm', 'synthetic unauthorized change')
                code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and revision tests', output)
                self.git('reset', '--hard', self.initial)
        name = 'assets/video/numbers/Clip_Callahan_Its_a_Tool.mp4'
        (self.repo / name).chmod(0o755); self.git('add', name); self.git('commit', '--amend', '-qm', 'synthetic executable')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and revision tests', output)
        self.git('reset', '--hard', self.initial)
        (self.repo / name).unlink(); (self.repo / name).symlink_to('/etc/hosts'); self.git('add', name); self.git('commit', '--amend', '-qm', 'synthetic symlink')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and revision tests', output)

    def test_exact_revision_and_generic_security_checks_run(self):
        from scripts.sandbox_check import zip_video_problem, scoped_css_problem
        page = (ROOT / 'articles/numbers-that-arent-real/index.html').read_text()
        self.assertIsNone(zip_video_problem(page))
        self.assertIsNotNone(zip_video_problem(page.replace('video controls preload="none"', 'video autoplay controls preload="none"', 1)))
        self.assertIsNotNone(scoped_css_problem('.numbers-article p{color:red} body{color:red}', '.numbers-article'))
        checker = self.repo / CHECKER; original = checker.read_text()
        probes = [('203aae8d246bb011577954ba962bb319c2b23cd91f827cd0afaebe34065d074f', '0' * 64, 'exact five approved line substitutions'),
                  ("and page.url != '/articles/numbers-that-arent-real/' -%}", "and page.url != '/other/' -%}", 'alert must contain only the exact approved condition'),
                  ('WARN_PATTERNS = [', 'UNSAFE.append((re.compile(r"Video clip: Patrick Callahan", re.I), "test unsafe marker"))\nWARN_PATTERNS = [', 'adds test unsafe marker')]
        for old, new, expected in probes:
            with self.subTest(expected=expected):
                checker.write_text(original.replace(old, new, 1)); self.git('add', CHECKER); self.git('commit', '--amend', '-qm', 'synthetic safety probe')
                code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn(expected, output)

if __name__ == '__main__': unittest.main()
