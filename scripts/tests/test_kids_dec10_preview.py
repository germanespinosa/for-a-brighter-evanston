"""Synthetic current-record fixture; historical records are not new consent."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.tests import test_kids_refresh_preview as prior

ROOT = Path(__file__).resolve().parents[2]
CANDIDATE = '1dc1953fb4c33ed16f8d8b726e9f8f72f30d1834'
LIVE = 'ec9eadbf4e72036a55aeb6ada66510bf5d3e0fa5'
OLD = 'e8a4b3fb00d4d5e1758afb3659fdcd77915535ca'
TEST = 'scripts/tests/test_kids_dec10_preview.py'
SOURCE_PIN = '597f58f42e3d93f308f8bb889363683088d23f557471a86d327f5397d9e33f5b'

class KidsDec10PreviewTests(unittest.TestCase):
    git = prior.KidsRefreshPreviewTests.git

    def setUp(self):
        removal = prior.prior.prior; home = removal.prior; new = home.prior; enrollment = new.prior; graphic = enrollment.prior; revision = graphic.previous; early = revision.earlier
        self.records = [early.LETTER, early.NUMBERS, early.PREVIOUS_KIDS, early.HEADLINE,
            early.historical_record('numbers-zip-*/preview-authorization.json', revision.ZIP_DIGEST),
            early.historical_record('numbers-adjustment-*/preview-authorization.json', graphic.REVISION_DIGEST),
            early.historical_record('kids-revised-*/preview-authorization.json', enrollment.KIDS_DIGEST),
            early.historical_record('enrollment-*/preview-authorization.json', new.ENROLLMENT_DIGEST),
            early.historical_record('numbers-update-*/preview-authorization.json', home.OLD_DIGEST),
            early.historical_record('numbers-home-*/preview-authorization.json', removal.OLD_DIGEST),
            prior.prior.OLD_RECORD, early.historical_record('mobile-preview-*/preview-authorization.json', prior.OLD_DIGEST),
            '/home/german/.fabian/website-drafts/kids-refresh-f42ee7/preview-authorization.json']
        self.assertTrue(all(self.records), 'Thirteen historical records required; no skips')
        self.digests = [early.LD, early.ND, early.PREVIOUS_KIDS_DIGEST, early.HEADLINE_DIGEST, revision.ZIP_DIGEST, graphic.REVISION_DIGEST, enrollment.KIDS_DIGEST, new.ENROLLMENT_DIGEST, home.OLD_DIGEST, removal.OLD_DIGEST, prior.prior.OLD_DIGEST, prior.OLD_DIGEST, '902c3c5240445a650ef399be68ad9d832e1994cc165a164a1ced3bc47910f7ef']
        self.source = json.loads(Path(self.records[-1]).read_text())['source']
        self.source.update(dec10_actor='FIXTURE_ACTOR', dec10_request_actor='FIXTURE_ACTOR', dec10_question_actor='FIXTURE_BOT', dec10_channel='FIXTURE_CHANNEL', dec10_attachment_message='FIXTURE_ATTACHMENT', dec10_english_file='FIXTURE_EN', dec10_spanish_file='FIXTURE_ES', dec10_box_file='FIXTURE_BOX', dec10_lincolnwood_file='FIXTURE_LINCOLNWOOD', dec10_dewey_file='FIXTURE_DEWEY', dec10_question='FIXTURE_QUESTION', dec10_approval='FIXTURE_APPROVAL', dec10_english_sha256='b208778385b9682fa6087a50a3fc36bcd4d3c7d4045fad980276dba1a86371c8', dec10_spanish_sha256='24c1e83363bc064a8482addc93cff76814a58412dc17c2f4ac323b6785451e64', dec10_box_sha256='c76294f2e4ff9afd6e9fb83e7a7ce631ae91f8cc24415905a5eed83cfc965f67', dec10_lincolnwood_sha256='bb9f54f35a6e31dc811e97f8a4ac92a9c99aebc8c39067171ae88e740022ed2f', dec10_dewey_sha256='16cc0f49786fa79b3c33bb6791b1c64ad33396aa02f4abb54974f7f30436c68b')
        self.temp = tempfile.TemporaryDirectory(prefix='kids-dec10-test-'); self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / 'repo'
        subprocess.run(['git', 'clone', '-q', '--no-hardlinks', '--no-checkout', str(ROOT), str(self.repo)], check=True, env=prior.ENV, capture_output=True)
        self.git('checkout', '-qB', 'kids-dec10-complete', CANDIDATE)
        self.git('remote', 'set-url', 'origin', revision.ORIGIN)
        self.git('fetch', '--quiet', '--no-tags', str(ROOT), '+refs/remotes/origin/main:refs/remotes/origin/main')
        self.assertEqual(self.git('rev-parse', 'origin/main').strip(), LIVE)
        for name in (prior.CHECKER, TEST): (self.repo / name).write_bytes((ROOT / name).read_bytes())
        checker = self.repo / prior.CHECKER
        pin = hashlib.sha256(json.dumps(self.source, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        checker.write_text(checker.read_text().replace(SOURCE_PIN, pin))
        self.git('add', prior.CHECKER, TEST); self.git('commit', '-qm', 'synthetic checker review')
        self.initial = self.git('rev-parse', 'HEAD').strip()
        self.record_path = Path(self.temp.name) / 'synthetic.json'

    def record(self):
        paths = self.git('diff', '--no-renames', '--name-only', prior.BASE + '...HEAD').splitlines()
        return {'version': 1, 'purpose': 'kids-dec10-preview', 'sandbox_id': 'home-hearings-resources', 'source': self.source.copy(), 'checkout': str(self.repo.resolve()), 'base_commit': LIVE, 'candidate_commit': CANDIDATE, 'head_commit': self.git('rev-parse', 'HEAD').strip(), 'files': [{'path': p, 'sha256': hashlib.sha256((self.repo / p).read_bytes()).hexdigest()} for p in paths]}

    def check(self, record=None, extra=(), digest_override=None, omit=False, records=None, digests=None, mode=0o600):
        self.record_path.write_text(json.dumps(self.record() if record is None else record)); self.record_path.chmod(0o600)
        digest = hashlib.sha256(self.record_path.read_bytes()).hexdigest() if digest_override is None else digest_override
        self.record_path.chmod(mode)
        args = [sys.executable, str(self.repo / prior.CHECKER)]
        names = ['letter-dates', 'numbers', 'kids', 'kids-headline', 'numbers-zip', 'numbers-revision', 'kids-graphic', 'enrollment', 'numbers-new-revision', 'numbers-home', 'kids-home-removal', 'mobile', 'kids-refresh']
        for name, path, sha in zip(names, self.records if records is None else records, self.digests if digests is None else digests):
            args += ['--' + name + '-preview-approval-file', path, '--' + name + '-preview-review-sha256', sha]
        if not omit: args += ['--kids-dec10-preview-approval-file', str(self.record_path), '--kids-dec10-preview-review-sha256', digest]
        p = subprocess.run(args + list(extra), cwd=self.repo, env=prior.ENV, capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr

    def test_exact_candidate_all_historical_records(self):
        code, output = self.check()
        self.assertEqual(code, 0, output)
        self.assertIn('BLOCKING (0)', output)
        self.assertIn('OK FOR PREVIEW ONLY', output)
        self.assertIn('Spanish links to English-language research decks', output)
        self.assertNotIn('Spanish omits the briefs', output)
        self.assertIn('Direct current-main comparison:', output)
        self.assertIn('Live-only baseline file absent from hosted parent', output)

    def test_base_remote_branch_and_url(self):
        self.assertEqual(self.git('merge-base', 'origin/main', 'HEAD').strip(), prior.BASE)
        code, output = self.check(extra=('--base', 'HEAD')); self.assertNotEqual(code, 0); self.assertIn('base, branch or HEAD mismatch', output)
        code, output = self.check(extra=('--url', 'https://example.invalid/')); self.assertNotEqual(code, 0); self.assertIn('sandbox URL mismatch', output)
        self.git('checkout', '-qb', 'renamed'); code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('base, branch or HEAD mismatch', output)
        self.git('checkout', 'kids-dec10-complete'); self.git('checkout', '--detach', self.initial)
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('base, branch or HEAD mismatch', output)
        self.git('checkout', 'kids-dec10-complete')
        origin = self.git('remote', 'get-url', 'origin').strip()
        self.git('remote', 'set-url', '--add', '--push', 'origin', origin); self.git('remote', 'set-url', '--add', '--push', 'origin', 'https://invalid.example/')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('origin fetch or push URL mismatch', output)
        self.git('config', '--unset-all', 'remote.origin.pushurl'); self.git('remote', 'set-url', 'origin', 'https://invalid.example/')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('origin fetch or push URL mismatch', output)
        self.git('remote', 'set-url', 'origin', origin); self.git('update-ref', 'refs/remotes/origin/main', prior.LIVE_BASE)
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('origin or base mismatch', output)

    def test_record_provenance_digest_permissions_and_chain(self):
        code, output = self.check(omit=True); self.assertNotEqual(code, 0); self.assertIn('requires its own independent', output)
        code, output = self.check(digest_override='0' * 64); self.assertNotEqual(code, 0); self.assertIn('record digest mismatch', output)
        code, output = self.check(mode=0o644); self.assertNotEqual(code, 0); self.assertIn('mode 0600', output)
        for field in ('dec10_english_sha256', 'dec10_spanish_sha256', 'dec10_box_sha256', 'dec10_lincolnwood_sha256', 'dec10_dewey_sha256', 'dec10_approval'):
            with self.subTest(field=field):
                record = self.record(); record['source'][field] = 'WRONG'
                code, output = self.check(record=record); self.assertNotEqual(code, 0); self.assertIn('source, checkout, base, branch or HEAD mismatch', output)
        for i in (0, 12):
            fake = Path(self.temp.name) / 'corrupt.json'; fake.write_bytes(Path(self.records[i]).read_bytes() + b' '); fake.chmod(0o600)
            records = list(self.records); records[i] = str(fake)
            code, output = self.check(records=records); self.assertNotEqual(code, 0); self.assertIn('record digest mismatch', output)
            digests = list(self.digests); digests[i] = hashlib.sha256(fake.read_bytes()).hexdigest()
            code, output = self.check(records=records, digests=digests); self.assertNotEqual(code, 0); self.assertIn('historical', output)

    def test_unsupported_script_style_media_and_copy_drift(self):
        for name, extra in [('assets/js/kids-overlooked-graphic.js', b'\nalert(1)'), ('assets/js/other.js', b'alert(1)'), ('scripts/other.py', b'pass'), ('assets/css/kids-overlooked.css', b'\nbody{color:red}'), ('assets/img/other.jpg', b'bad'), ('articles/the-kids-this-plan-overlooks/index.html', b'\nunsafe copy')]:
            with self.subTest(name=name):
                path = self.repo / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes((path.read_bytes() if path.exists() else b'') + extra)
                self.git('add', name); self.git('commit', '--amend', '-qm', 'synthetic drift')
                code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and Kids Dec10 tests', output)
                self.git('reset', '--hard', self.initial)

    def test_hidden_flags_untracked_modes_and_symlinks(self):
        for flag, undo in [('--assume-unchanged', '--no-assume-unchanged'), ('--skip-worktree', '--no-skip-worktree')]:
            self.git('update-index', flag, 'data/news.json'); code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('hidden index flags', output); self.git('update-index', undo, 'data/news.json')
        exclude = Path(self.temp.name) / 'exclude'; exclude.write_text('ignored-fixture\n'); self.git('config', 'core.excludesFile', str(exclude))
        for name in ('ignored-fixture', 'untracked-fixture'):
            path = self.repo / name; path.write_text('x'); code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output); path.unlink()
        name = 'assets/css/kids-home-box.css'; path = self.repo / name
        path.chmod(0o755); self.git('add', name); self.git('commit', '--amend', '-qm', 'mode change')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and Kids Dec10 tests', output)
        self.git('reset', '--hard', self.initial)
        path.unlink(); path.symlink_to('/etc/hosts'); self.git('add', name); self.git('commit', '--amend', '-qm', 'symlink')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and Kids Dec10 tests', output)

    def test_stat_cache_staging_merge_and_wrong_head(self):
        name = 'README.md'; path = self.repo / name
        self.git('config', 'core.trustctime', 'false'); self.git('config', 'core.checkStat', 'minimal')
        os.utime(path, ns=(1600000000000000000, 1600000000000000000)); self.git('update-index', '--refresh', '--', name)
        original = path.read_bytes(); st = path.stat(); path.write_bytes(bytes([original[0] ^ 1]) + original[1:]); os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertEqual(self.git('status', '--porcelain=v1'), '')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('tracked working bytes differ', output)
        path.write_bytes(original); os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        path.write_bytes(original + b' '); self.git('add', name); code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output)
        self.git('reset', '--hard', self.initial)
        tree = self.git('rev-parse', 'HEAD^{tree}').strip(); alt = self.git('rev-parse', CANDIDATE + '^{tree}').strip()
        second = self.git('commit-tree', alt, '-p', CANDIDATE, '-m', 'other').strip()
        merge = self.git('commit-tree', tree, '-p', CANDIDATE, '-p', second, '-m', 'merge').strip()
        self.git('reset', '--hard', merge); code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('exact sole parents', output)
        self.git('reset', '--hard', self.initial); self.git('commit', '--allow-empty', '-qm', 'extra commit')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('exact sole parents', output)

    def test_generic_security_guards_still_run(self):
        checker = self.repo / prior.CHECKER; original = checker.read_text()
        probes = [('WARN_PATTERNS = [', 'UNSAFE.append((re.compile(r"Angelo Spicuzza", re.I), "test unsafe marker"))\nWARN_PATTERNS = [', 'adds test unsafe marker'),
                  ('problem = share_image_problem(fm.get("share_image"), added_files, generic_images)', 'problem = share_image_problem(None if path in KIDS_PAGES else fm.get("share_image"), added_files, generic_images)', 'share_image must be a nonempty local image path')]
        for old, new, expected in probes:
            with self.subTest(expected=expected):
                self.assertIn(old, original); checker.write_text(original.replace(old, new, 1)); self.git('add', prior.CHECKER); self.git('commit', '--amend', '-qm', 'generic safety probe')
                code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn(expected, output)

if __name__ == '__main__': unittest.main()
