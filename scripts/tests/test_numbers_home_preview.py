"""Synthetic preview fixtures are not independent human authorization."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import yaml
from scripts.tests import test_numbers_new_revision_preview as prior

ROOT = Path(__file__).resolve().parents[2]
BASE, ENV, CHECKER = prior.BASE, prior.ENV, prior.CHECKER
TEST = 'scripts/tests/test_numbers_home_preview.py'
CANDIDATE = '2c9c878d7c1d97898dbce4c998e1f908155ac5d7'
OLD_DIGEST = '16f3d2b61a9d5e40dfb0a5b97ec77f80556885fb867c1ae30b60964c0551f915'
SOURCE_PIN = '23231172dcd02c6a5da8694386dadf490132cb236b38affeb875c09ebc71a3af'
SOURCE = dict(prior.SOURCE, numbers_home_request='FIXTURE_REQUEST', numbers_home_source_message='FIXTURE_SOURCE', numbers_home_html_sha256='fixture-html', numbers_home_zip_sha256='fixture-zip', numbers_home_box_sha256='fixture-box', numbers_home_approval_question='FIXTURE_QUESTION', numbers_home_approval='FIXTURE_APPROVAL')

class NumbersHomePreviewTests(unittest.TestCase):
    git = prior.NumbersNewRevisionPreviewTests.git

    def setUp(self):
        self.assertEqual(yaml.__version__, '6.0.4', 'Use the verified YAML-aware preview interpreter')
        enrollment = prior.prior; graphic = enrollment.prior; revision = graphic.previous; early = revision.earlier
        self.records = [early.LETTER, early.NUMBERS, early.PREVIOUS_KIDS, early.HEADLINE,
            early.historical_record('numbers-zip-*/preview-authorization.json', revision.ZIP_DIGEST),
            early.historical_record('numbers-adjustment-*/preview-authorization.json', graphic.REVISION_DIGEST),
            early.historical_record('kids-revised-*/preview-authorization.json', enrollment.KIDS_DIGEST),
            early.historical_record('enrollment-*/preview-authorization.json', prior.ENROLLMENT_DIGEST),
            early.historical_record('numbers-update-*/preview-authorization.json', OLD_DIGEST)]
        self.digests = [early.LD, early.ND, early.PREVIOUS_KIDS_DIGEST, early.HEADLINE_DIGEST, revision.ZIP_DIGEST, graphic.REVISION_DIGEST, enrollment.KIDS_DIGEST, prior.ENROLLMENT_DIGEST, OLD_DIGEST]
        if not all(self.records): self.fail('Historical private records unavailable; no tests skipped')
        self.temp = tempfile.TemporaryDirectory(prefix='numbers-home-preview-'); self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / 'repo'
        subprocess.run(['git', 'clone', '-q', '--no-hardlinks', '--no-checkout', str(ROOT), str(self.repo)], check=True, env=ENV, capture_output=True)
        self.git('checkout', '-qB', 'sandbox/kids-preview-staging', CANDIDATE)
        self.git('remote', 'set-url', 'origin', revision.ORIGIN); self.git('update-ref', 'refs/remotes/origin/main', BASE)
        for name in (CHECKER, TEST): (self.repo / name).write_bytes((ROOT / name).read_bytes())
        checker = self.repo / CHECKER
        pin = hashlib.sha256(json.dumps(SOURCE, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        checker.write_text(checker.read_text().replace(SOURCE_PIN, pin))
        self.git('add', CHECKER, TEST); self.git('commit', '-qm', 'synthetic Numbers home checker')
        self.initial = self.git('rev-parse', 'HEAD').strip(); self.record_path = Path(self.temp.name) / 'synthetic.json'

    def record(self):
        paths = self.git('diff', '--no-renames', '--name-only', BASE + '...HEAD').splitlines()
        return {'version': 1, 'purpose': 'numbers-home-preview', 'sandbox_id': 'home-hearings-resources', 'source': SOURCE.copy(), 'checkout': str(self.repo.resolve()), 'base_commit': BASE, 'candidate_commit': CANDIDATE, 'head_commit': self.git('rev-parse', 'HEAD').strip(), 'files': [{'path': p, 'sha256': hashlib.sha256((self.repo / p).read_bytes()).hexdigest()} for p in paths]}

    def check(self, record=None, extra=(), digest_override=None, records=None, digests=None):
        self.record_path.write_text(json.dumps(self.record() if record is None else record)); self.record_path.chmod(0o600)
        sha = hashlib.sha256(self.record_path.read_bytes()).hexdigest() if digest_override is None else digest_override
        args = [sys.executable, str(self.repo / CHECKER)]
        names = ['letter-dates', 'numbers', 'kids', 'kids-headline', 'numbers-zip', 'numbers-revision', 'kids-graphic', 'enrollment', 'numbers-new-revision']
        for name, path, digest in zip(names, self.records if records is None else records, self.digests if digests is None else digests):
            args += ['--' + name + '-preview-approval-file', path, '--' + name + '-preview-review-sha256', digest]
        args += ['--numbers-home-preview-approval-file', str(self.record_path), '--numbers-home-preview-review-sha256', sha]
        p = subprocess.run(args + list(extra), env=ENV, capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr

    def test_exact_candidate_and_prior_nine_records_preview_only(self):
        self.assertEqual(len(self.record()['files']), 55)
        code, output = self.check()
        self.assertEqual(code, 0, output)
        self.assertIn('BLOCKING (0)', output)
        self.assertIn('OK FOR PREVIEW ONLY (vote/publication held)', output)
        self.assertIn('three source-link placeholders', output)
        self.assertIn('missing caption tracks', output)

    def test_bad_source_digests_and_historical_records_fail_closed(self):
        for digest in ('', '0' * 64):
            code, output = self.check(digest_override=digest); self.assertNotEqual(code, 0); self.assertIn('Invalid letter dates preview approval', output)
        for key, value in [('source', {}), ('source', dict(SOURCE, numbers_home_approval='WRONG')), ('checkout', '/wrong'), ('base_commit', '0' * 40), ('candidate_commit', '0' * 40), ('head_commit', '0' * 40), ('files', []), ('extra', True)]:
            with self.subTest(key=key, value=value):
                record = self.record(); record[key] = value
                code, output = self.check(record=record); self.assertNotEqual(code, 0); self.assertIn('Invalid letter dates preview approval', output)
        fake = Path(self.temp.name) / 'corrupt.json'
        for i in (0, len(self.records) - 1):
            with self.subTest(historical=i):
                fake.write_bytes(Path(self.records[i]).read_bytes() + b' '); fake.chmod(0o600)
                files = list(self.records); files[i] = str(fake)
                code, output = self.check(records=files); self.assertNotEqual(code, 0); self.assertIn('record digest mismatch', output)
                digests = list(self.digests); digests[i] = hashlib.sha256(fake.read_bytes()).hexdigest()
                code, output = self.check(records=files, digests=digests); self.assertNotEqual(code, 0); self.assertIn('historical', output)

    def test_base_branch_origin_url_and_index_fail_closed(self):
        code, output = self.check(extra=('--base', 'HEAD')); self.assertNotEqual(code, 0); self.assertIn('base, branch or HEAD mismatch', output)
        self.git('checkout', '-qb', 'sandbox/renamed'); code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('base, branch or HEAD mismatch', output)
        self.git('checkout', 'sandbox/kids-preview-staging')
        origin = prior.prior.prior.previous.ORIGIN
        self.git('remote', 'set-url', '--add', '--push', 'origin', origin); self.git('remote', 'set-url', '--add', '--push', 'origin', 'https://invalid.example/')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('origin fetch or push URL mismatch', output)
        self.git('config', '--unset-all', 'remote.origin.pushurl'); self.git('remote', 'set-url', 'origin', 'https://invalid.example/')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('origin fetch or push URL mismatch', output)
        self.git('remote', 'set-url', 'origin', origin)
        self.check(); digest = hashlib.sha256(self.record_path.read_bytes()).hexdigest()
        snippet = 'import sys; from scripts.sandbox_check import load_kids_preview; a=sys.argv[1:]; load_kids_preview(*a[:8], *a[8:10], True, *a[10:12], True, *a[12:14], True, *a[14:16], True, *a[16:18], True, *a[18:20], True, *a[20:22], True)'
        letter, numbers, kids, headline, oldzip, revision, graphic, enrollment, newnumbers = self.records
        common = [sys.executable, '-c', snippet, kids, self.digests[2], numbers, self.digests[1], letter, self.digests[0], 'origin/main']
        for url, ok in [('https://forabrighterevanston.org/sandbox/home-hearings-resources/', True), ('https://forabrighterevanston.org/sandbox/other/', False)]:
            p = subprocess.run(common + [url, headline, self.digests[3], oldzip, self.digests[4], revision, self.digests[5], graphic, self.digests[6], enrollment, self.digests[7], newnumbers, self.digests[8], str(self.record_path), digest], cwd=self.repo, env=ENV, capture_output=True, text=True)
            self.assertEqual(p.returncode == 0, ok, p.stderr)
            if not ok: self.assertIn('sandbox URL mismatch', p.stderr)
        page = 'articles/numbers-that-arent-real/index.html'
        with (self.repo / page).open('ab') as f: f.write(b' ')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output)
        self.git('add', page); code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output)
        self.git('reset', '--hard', self.initial)
        for flag, undo in [('--assume-unchanged', '--no-assume-unchanged'), ('--skip-worktree', '--no-skip-worktree')]:
            self.git('update-index', flag, 'data/news.json'); code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('hidden index flags', output); self.git('update-index', undo, 'data/news.json')
        exclude = Path(self.temp.name) / 'exclude'; exclude.write_text('ignored-fixture\n'); self.git('config', 'core.excludesFile', str(exclude))
        for name in ('ignored-fixture', 'untracked-fixture'):
            extra = self.repo / name; extra.write_text('x'); code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output); extra.unlink()

    def test_trusted_index_and_merge_commit_are_rejected(self):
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
        self.git('reset', '--hard', merge); self.assertEqual(self.git('rev-list', '--parents', '-n', '1', 'HEAD').split(), [merge, CANDIDATE, second])
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('exact sole parents', output)

    def test_committed_extra_files_css_and_modes_fail_closed(self):
        for name, addition in [('assets/css/home-598.css', b'\nbody{color:red}'), ('_includes/home-598.html', b'\n<script>alert(1)</script>'), ('articles/numbers-that-arent-real/index.html', b'\n<script>alert(1)</script>'), ('assets/files/molly-cusick-letter-to-board-2026-12-07.pdf', b'corrupt'), ('assets/img/unknown.jpg', b'not allowed')]:
            with self.subTest(name=name):
                p = self.repo / name; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes((p.read_bytes() if p.exists() else b'') + addition)
                self.git('add', name); self.git('commit', '--amend', '-qm', 'synthetic unauthorized change')
                code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and Numbers home tests', output)
                self.git('reset', '--hard', self.initial)
        name = 'assets/css/home-598.css'
        (self.repo / name).chmod(0o755); self.git('add', name); self.git('commit', '--amend', '-qm', 'synthetic executable')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and Numbers home tests', output)
        self.git('reset', '--hard', self.initial)
        (self.repo / name).unlink(); (self.repo / name).symlink_to('/etc/hosts'); self.git('add', name); self.git('commit', '--amend', '-qm', 'synthetic symlink')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and Numbers home tests', output)

    def test_scoping_asset_pins_and_generic_checks_remain_active(self):
        from scripts.sandbox_check import scoped_css_problem
        self.assertIsNotNone(scoped_css_problem('.hb598 p{color:red} body{color:red}', '.hb598', prefix=True))
        self.assertIn('filter="url(#hero-ink)"', (ROOT / 'articles/numbers-that-arent-real/index.html').read_text())
        checker = self.repo / CHECKER; original = checker.read_text()
        probes = [('ac691bc8fff85c8277465ba664e72b0d5f99a45e6b08c124af8545212fbea731', '0' * 64, 'exact Numbers home asset size or digest mismatch'),
                  ('WARN_PATTERNS = [', 'UNSAFE.append((re.compile(r"Video clip: Patrick Callahan", re.I), "test unsafe marker"))\nWARN_PATTERNS = [', 'adds test unsafe marker'),
                  ('problem = share_image_problem(fm.get("share_image"), added_files, generic_images)', 'problem = share_image_problem(None if path == NUMBERS_PAGE else fm.get("share_image"), added_files, generic_images)', 'share_image must be a nonempty local image path')]
        for old, new, expected in probes:
            with self.subTest(expected=expected):
                self.assertIn(old, original); checker.write_text(original.replace(old, new, 1)); self.git('add', CHECKER); self.git('commit', '--amend', '-qm', 'synthetic safety probe')
                code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn(expected, output)

if __name__ == '__main__': unittest.main()
