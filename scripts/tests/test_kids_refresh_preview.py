"""Synthetic revision records are not independent human authorization."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import yaml
from scripts.tests import test_mobile_preview as prior

ROOT = Path(__file__).resolve().parents[2]
BASE, ENV, CHECKER = prior.BASE, prior.ENV, prior.CHECKER
CANDIDATE = 'f42ee71146085e275a8a2afc62b6e5eb1ff41a28'
LIVE_BASE = '40d09d2841f39f2e41f60fccb8ec60233bb61e28'
SOURCE_PIN = '4e9cb0f78e06672679f3c3553b918e68c18dbd3d3be11d67022b3a50025bfa29'
OLD_DIGEST = 'd20929aecc735864ce62ed684fb5aee183b4c7da21db08a760e6619d412289bf'
TEST = 'scripts/tests/test_kids_refresh_preview.py'

class KidsRefreshPreviewTests(unittest.TestCase):
    git = prior.MobilePreviewTests.git

    def setUp(self):
        self.assertEqual(yaml.__version__, '6.0.4')
        removal = prior.prior; home = removal.prior; new = home.prior; enrollment = new.prior; graphic = enrollment.prior; revision = graphic.previous; early = revision.earlier
        self.records = [early.LETTER, early.NUMBERS, early.PREVIOUS_KIDS, early.HEADLINE,
            early.historical_record('numbers-zip-*/preview-authorization.json', revision.ZIP_DIGEST),
            early.historical_record('numbers-adjustment-*/preview-authorization.json', graphic.REVISION_DIGEST),
            early.historical_record('kids-revised-*/preview-authorization.json', enrollment.KIDS_DIGEST),
            early.historical_record('enrollment-*/preview-authorization.json', new.ENROLLMENT_DIGEST),
            early.historical_record('numbers-update-*/preview-authorization.json', home.OLD_DIGEST),
            early.historical_record('numbers-home-*/preview-authorization.json', removal.OLD_DIGEST),
            prior.OLD_RECORD, early.historical_record('mobile-preview-*/preview-authorization.json', OLD_DIGEST)]
        self.digests = [early.LD, early.ND, early.PREVIOUS_KIDS_DIGEST, early.HEADLINE_DIGEST, revision.ZIP_DIGEST, graphic.REVISION_DIGEST, enrollment.KIDS_DIGEST, new.ENROLLMENT_DIGEST, home.OLD_DIGEST, removal.OLD_DIGEST, prior.OLD_DIGEST, OLD_DIGEST]
        self.assertTrue(all(self.records), 'All twelve historical records required; no skips')
        self.source = json.loads(Path(self.records[-1]).read_text())['source']
        self.source.update(kids_refresh_approval_actor='FIXTURE_ACTOR', kids_refresh_question='FIXTURE_QUESTION', kids_refresh_approval='FIXTURE_APPROVAL', kids_refresh_tooltip_question='FIXTURE_TOOLTIP_QUESTION', kids_refresh_tooltip_approval='FIXTURE_TOOLTIP_APPROVAL', kids_refresh_english_sha256='fixture-en', kids_refresh_spanish_sha256='fixture-es', kids_refresh_box_sha256='fixture-box')
        self.temp = tempfile.TemporaryDirectory(prefix='kids-refresh-preview-test-'); self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / 'repo'
        subprocess.run(['git', 'clone', '-q', '--no-hardlinks', '--no-checkout', str(ROOT), str(self.repo)], check=True, env=ENV, capture_output=True)
        self.git('checkout', '-qB', 'kids-combined-local', CANDIDATE)
        self.git('remote', 'set-url', 'origin', revision.ORIGIN)
        self.git('fetch', '--quiet', '--no-tags', str(ROOT), '+refs/remotes/origin/main:refs/remotes/origin/main')
        self.assertEqual(self.git('rev-parse', 'origin/main').strip(), LIVE_BASE)
        for name in (CHECKER, TEST): (self.repo / name).write_bytes((ROOT / name).read_bytes())
        checker = self.repo / CHECKER
        pin = hashlib.sha256(json.dumps(self.source, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        checker.write_text(checker.read_text().replace(SOURCE_PIN, pin))
        self.git('add', CHECKER, TEST); self.git('commit', '-qm', 'synthetic Kids refresh checker')
        self.initial = self.git('rev-parse', 'HEAD').strip(); self.record_path = Path(self.temp.name) / 'synthetic-refresh.json'

    def record(self):
        paths = self.git('diff', '--no-renames', '--name-only', BASE + '...HEAD').splitlines()
        return {'version': 1, 'purpose': 'kids-refresh-preview', 'sandbox_id': 'home-hearings-resources', 'source': self.source.copy(), 'checkout': str(self.repo.resolve()), 'base_commit': LIVE_BASE, 'candidate_commit': CANDIDATE, 'head_commit': self.git('rev-parse', 'HEAD').strip(), 'files': [{'path': p, 'sha256': hashlib.sha256((self.repo / p).read_bytes()).hexdigest()} for p in paths]}

    def check(self, record=None, extra=(), digest_override=None, records=None, digests=None, omit_refresh=False):
        self.record_path.write_text(json.dumps(self.record() if record is None else record)); self.record_path.chmod(0o600)
        digest = hashlib.sha256(self.record_path.read_bytes()).hexdigest() if digest_override is None else digest_override
        args = [sys.executable, str(self.repo / CHECKER)]
        names = ['letter-dates', 'numbers', 'kids', 'kids-headline', 'numbers-zip', 'numbers-revision', 'kids-graphic', 'enrollment', 'numbers-new-revision', 'numbers-home', 'kids-home-removal', 'mobile']
        for name, path, sha in zip(names, self.records if records is None else records, self.digests if digests is None else digests):
            args += ['--' + name + '-preview-approval-file', path, '--' + name + '-preview-review-sha256', sha]
        if not omit_refresh: args += ['--kids-refresh-preview-approval-file', str(self.record_path), '--kids-refresh-preview-review-sha256', digest]
        p = subprocess.run(args + list(extra), cwd=self.repo, env=ENV, capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr

    def test_exact_revision_and_twelve_historical_records(self):
        self.assertEqual(len(self.record()['files']), 58)
        code, output = self.check()
        self.assertEqual(code, 0, output)
        self.assertIn('BLOCKING (0)', output)
        self.assertIn('OK FOR PREVIEW ONLY', output)
        self.assertNotIn('Kids feature hidden', output)

    def test_provenance_digest_and_historical_records_fail_closed(self):
        code, output = self.check(omit_refresh=True); self.assertNotEqual(code, 0); self.assertIn('Invalid letter dates preview approval', output)
        code, output = self.check(digest_override='0' * 64); self.assertNotEqual(code, 0); self.assertIn('digest mismatch', output)
        for key, value in [('source', dict(self.source, kids_refresh_approval='WRONG')), ('source', dict(self.source, kids_refresh_tooltip_approval='WRONG')), ('source', dict(self.source, kids_refresh_english_sha256='WRONG')), ('checkout', '/wrong'), ('base_commit', prior.LIVE_BASE), ('candidate_commit', '0' * 40), ('head_commit', '0' * 40), ('files', [])]:
            with self.subTest(key=key):
                record = self.record(); record[key] = value
                code, output = self.check(record=record); self.assertNotEqual(code, 0); self.assertIn('Invalid letter dates preview approval', output)
        fake = Path(self.temp.name) / 'corrupt.json'
        for i in (0, 11):
            fake.write_bytes(Path(self.records[i]).read_bytes() + b' '); fake.chmod(0o600)
            files = list(self.records); files[i] = str(fake)
            code, output = self.check(records=files); self.assertNotEqual(code, 0); self.assertIn('digest mismatch', output)
            hashes = list(self.digests); hashes[i] = hashlib.sha256(fake.read_bytes()).hexdigest()
            code, output = self.check(records=files, digests=hashes); self.assertNotEqual(code, 0); self.assertIn('historical', output)

    def test_base_branch_and_remote_fail_closed(self):
        self.assertEqual(self.git('rev-parse', 'origin/main').strip(), LIVE_BASE)
        self.assertEqual(self.git('merge-base', 'origin/main', 'HEAD').strip(), BASE)
        code, output = self.check(extra=('--base', 'HEAD')); self.assertNotEqual(code, 0); self.assertIn('base, branch or HEAD mismatch', output)
        self.git('checkout', '-qb', 'preview/renamed'); code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('base, branch or HEAD mismatch', output)
        self.git('checkout', 'kids-combined-local'); self.git('checkout', '--detach', self.initial)
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('base, branch or HEAD mismatch', output)
        self.git('checkout', 'kids-combined-local')
        origin = self.git('remote', 'get-url', 'origin').strip()
        self.git('remote', 'set-url', '--add', '--push', 'origin', origin); self.git('remote', 'set-url', '--add', '--push', 'origin', 'https://invalid.example/')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('origin fetch or push URL mismatch', output)
        self.git('config', '--unset-all', 'remote.origin.pushurl'); self.git('remote', 'set-url', 'origin', 'https://invalid.example/')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('origin fetch or push URL mismatch', output)
        self.git('remote', 'set-url', 'origin', origin); self.git('update-ref', 'refs/remotes/origin/main', prior.LIVE_BASE)
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('origin or base mismatch', output)
        self.git('fetch', '--quiet', '--no-tags', str(ROOT), '+refs/remotes/origin/main:refs/remotes/origin/main')
        self.git('remote', 'remove', 'origin'); code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('Could not compare with origin/main', output)

    def test_dirty_ignored_and_hidden_index_fail_closed(self):
        for flag, undo in [('--assume-unchanged', '--no-assume-unchanged'), ('--skip-worktree', '--no-skip-worktree')]:
            self.git('update-index', flag, 'data/news.json'); code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('hidden index flags', output); self.git('update-index', undo, 'data/news.json')
        exclude = Path(self.temp.name) / 'exclude'; exclude.write_text('ignored-fixture\n'); self.git('config', 'core.excludesFile', str(exclude))
        for name in ('ignored-fixture', 'untracked-fixture'):
            extra = self.repo / name; extra.write_text('x'); code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output); extra.unlink()
        page = self.repo / 'articles/the-kids-this-plan-overlooks/index.html'
        with page.open('ab') as f: f.write(b' ')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output)
        self.git('add', str(page.relative_to(self.repo))); code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output)

    def test_trusted_index_and_merge_fail_closed(self):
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
        self.git('reset', '--hard', merge); code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('exact sole parents', output)

    def test_extra_css_js_media_and_article_drift_rejected(self):
        for name, addition in [('assets/css/kids-overlooked.css', b'\nbody{color:red}'), ('assets/js/unapproved.js', b'alert(1)'), ('articles/the-kids-this-plan-overlooks/index.html', b'\n<script>alert(1)</script>'), ('assets/img/unknown.jpg', b'not allowed')]:
            with self.subTest(name=name):
                p = self.repo / name; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes((p.read_bytes() if p.exists() else b'') + addition)
                self.git('add', name); self.git('commit', '--amend', '-qm', 'synthetic unauthorized change')
                code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and Kids refresh tests', output)
                self.git('reset', '--hard', self.initial)

    def test_modes_symlinks_and_generic_checks(self):
        name = 'assets/css/kids-home-box.css'
        (self.repo / name).chmod(0o755); self.git('add', name); self.git('commit', '--amend', '-qm', 'synthetic executable')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and Kids refresh tests', output)
        self.git('reset', '--hard', self.initial)
        (self.repo / name).unlink(); (self.repo / name).symlink_to('/etc/hosts'); self.git('add', name); self.git('commit', '--amend', '-qm', 'synthetic symlink')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and Kids refresh tests', output)
        self.git('reset', '--hard', self.initial)
        checker = self.repo / CHECKER; original = checker.read_text()
        probes = [('462c9993a6103b35bbb3d857de379a05ae1d2b108910c71d3fe518d7e7c84e2a', '0' * 64, 'exact approved Kids refresh bytes'),
                  ('WARN_PATTERNS = [', 'UNSAFE.append((re.compile(r"Angelo Spicuzza", re.I), "test unsafe marker"))\nWARN_PATTERNS = [', 'adds test unsafe marker'),
                  ('problem = share_image_problem(fm.get("share_image"), added_files, generic_images)', 'problem = share_image_problem(None if path in KIDS_PAGES else fm.get("share_image"), added_files, generic_images)', 'share_image must be a nonempty local image path')]
        for old, new, expected in probes:
            with self.subTest(expected=expected):
                self.assertIn(old, original); checker.write_text(original.replace(old, new, 1)); self.git('add', CHECKER); self.git('commit', '--amend', '-qm', 'synthetic safety probe')
                code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn(expected, output)

if __name__ == '__main__': unittest.main()
