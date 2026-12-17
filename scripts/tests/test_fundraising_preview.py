"""Synthetic fundraising preview authorization; genuine old records read-only."""
import hashlib
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

from scripts import sandbox_check

ROOT = Path(__file__).resolve().parents[2]
CONTENT = '83caa2197461e2043da80a2a720ca6f2740b01fc'
HOSTED = 'fcffcdc93496022e9109128bc446ffa2e71b59e9'
MAIN = 'be0e2d2271db24393a670cb02050e3ced1633cd6'
TREE = '171d0854229afd6fc9ee81b4a65da3396d0e667c'
CHECKER = 'scripts/sandbox_check.py'
TEST = 'scripts/tests/test_fundraising_preview.py'
URL = 'https://forabrighterevanston.org/sandbox/home-hearings-resources/'
SOURCE = Path('/home/german/.fabian/website-drafts/poll-fundraising-review-local/original-fundraising-review.private.docx')


class FundraisingPreviewTests(unittest.TestCase):
    def test_independent_record_required(self):
        with self.assertRaisesRegex(ValueError, 'independent SHA-256'):
            sandbox_check.load_fundraising_preview(None, None, 'origin/main', None, None, None, None, None, None, None, None)

    def test_generic_markup_hazards_remain_active(self):
        for markup in ('<script>fetch("https://invalid.example")</script>', '<img src=x onerror=alert(1)>', '<iframe src="https://invalid.example"></iframe>'):
            self.assertTrue(sandbox_check.template_hazards(markup))

    def test_docx_package_semantics_fail_closed(self):
        original = SOURCE.read_bytes(); self.assertIsNone(sandbox_check.fundraising_docx_problem(original))
        with zipfile.ZipFile(io.BytesIO(original)) as z:
            parts = {name: z.read(name) for name in z.namelist()}
        def pack(d):
            out = io.BytesIO()
            with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
                for n, b in d.items(): z.writestr(n, b)
            return out.getvalue()
        for name, mutate in [('macro', lambda d: d.update({'word/vbaProject.bin': b'bad'})),
                             ('missing', lambda d: d.pop('word/document.xml')),
                             ('external-template', lambda d: d.update({'word/_rels/document.xml.rels': d['word/_rels/document.xml.rels'].replace(b'/hyperlink', b'/attachedTemplate')})),
                             ('external-destination', lambda d: d.update({'word/_rels/document.xml.rels': d['word/_rels/document.xml.rels'].replace(b'https://www.publicpolicypolling.com/', b'https://invalid.example/')})),
                             ('dtd', lambda d: d.update({'word/document.xml': b'<!DOCTYPE x><x/>'})),
                             ('malformed', lambda d: d.update({'word/document.xml': b'<bad>'}))]:
            with self.subTest(name=name):
                copied = dict(parts); mutate(copied); self.assertIsNotNone(sandbox_check.fundraising_docx_problem(pack(copied)))
        self.assertIsNotNone(sandbox_check.fundraising_docx_problem(b'not a zip'))


class FundraisingFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='fundraising-synthetic-', dir=os.environ.get('TMPDIR'))
        cls.repo = Path(cls.tmp.name) / 'repo'
        cls.env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', GIT_OPTIONAL_LOCKS='0',
                       GIT_AUTHOR_NAME='Synthetic Fixture', GIT_AUTHOR_EMAIL='fixture@example.invalid',
                       GIT_COMMITTER_NAME='Synthetic Fixture', GIT_COMMITTER_EMAIL='fixture@example.invalid')
        subprocess.run(['git', 'clone', '-q', '--no-hardlinks', '--no-checkout', str(ROOT), str(cls.repo)], check=True, env=cls.env, capture_output=True)
        cls.git('remote', 'set-url', 'origin', 'git@github.com:germanespinosa/for-a-brighter-evanston.git')
        cls.git('fetch', '-q', '--no-tags', 'origin', 'main:refs/remotes/origin/main')
        cls.git('checkout', '-q', '--detach', CONTENT)
        for name in (CHECKER, TEST): shutil.copyfile(ROOT / name, cls.repo / name)
        cls.source_dir = Path(cls.tmp.name) / 'source'; cls.source_dir.mkdir(mode=0o700)
        cls.original = cls.source_dir / 'original.docx'; cls.durable = cls.source_dir / 'durable.docx'
        for p in (cls.original, cls.durable): shutil.copyfile(SOURCE, p); p.chmod(0o600)
        cls.source = {'authorization': 'synthetic-only', 'attachment': {'original_path': str(cls.original), 'durable_path': str(cls.durable), 'bytes': 20028}}
        pin = hashlib.sha256(json.dumps(cls.source, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        checker = cls.repo / CHECKER; text = checker.read_text()
        old = "FUNDRAISING_SOURCE = '" + sandbox_check.FUNDRAISING_SOURCE + "'"; assert text.count(old) == 1
        checker.write_text(text.replace(old, "FUNDRAISING_SOURCE = '" + pin + "'"))
        cls.git('add', CHECKER, TEST); cls.git('commit', '-qm', 'synthetic fundraising checker')
        cls.head = cls.git('rev-parse', 'HEAD').strip()
        invocation = Path('/home/german/.fabian/website-drafts/post-vote-reorder-598ea77/checker-command-fcffcdc.private.txt')
        args = shlex.split(invocation.read_text().splitlines()[1]); cls.original_args = args[args.index('--letter-dates-preview-approval-file'):]
        records = [(args[i + 1], args[i + 3]) for i in range(len(args) - 3) if args[i].endswith('-approval-file') and args[i + 2].endswith('-review-sha256')]
        assert len(records) == 27
        cls.prior = records[:24]; cls.post_file, cls.post_digest = records[24]; cls.cut_file, cls.cut_digest = records[25]; cls.reorder_file, cls.reorder_digest = records[26]
        cls.record_path = Path(cls.tmp.name) / 'synthetic-record.json'

    @classmethod
    def tearDownClass(cls): cls.tmp.cleanup()

    @classmethod
    def git(cls, *args):
        return subprocess.run(['git', '-C', str(cls.repo), *args], env=cls.env, check=True, capture_output=True, text=True).stdout

    def record(self):
        paths = ['home/voter-poll/index.html', 'es/encuesta/index.html', sandbox_check.FUNDRAISING_DOCX, CHECKER, TEST]
        files = [{'path': p, 'sha256': hashlib.sha256((self.repo / p).read_bytes()).hexdigest()} for p in paths]
        prev = self.prior + [(self.post_file, self.post_digest), (self.cut_file, self.cut_digest), (self.reorder_file, self.reorder_digest)]
        return {'version': 1, 'purpose': 'poll-fundraising-docx-preview', 'sandbox_id': 'home-hearings-resources',
                'source': self.source, 'checkout': str(self.repo.resolve()), 'base_commit': MAIN, 'hosted_commit': HOSTED,
                'candidate_commit': CONTENT, 'candidate_tree': TREE, 'head_commit': self.git('rev-parse', 'HEAD').strip(),
                'head_tree': self.git('rev-parse', 'HEAD^{tree}').strip(), 'previous_record_sha256': self.reorder_digest,
                'previous_records': [{'path': p, 'sha256': d} for p, d in prev],
                'content_changes': [dict(files[0], status='M', mode='100644'), dict(files[1], status='M', mode='100644'), dict(files[2], status='A', mode='100644')],
                'maintenance_changes': [dict(files[3], status='M', mode='100644'), dict(files[4], status='A', mode='100644')], 'files': files}

    def save(self, record=None):
        self.record_path.write_text(json.dumps(self.record() if record is None else record)); self.record_path.chmod(0o600)
        return hashlib.sha256(self.record_path.read_bytes()).hexdigest()

    def loader(self, digest, reorder_file=None, remote_override=None, candidate_override=None):
        code = ('from scripts.sandbox_check import load_fundraising_preview;import json,sys;'
                'load_fundraising_preview(sys.argv[1],sys.argv[2],"origin/main",sys.argv[3],sys.argv[4],sys.argv[5],sys.argv[6],sys.argv[7],sys.argv[8],sys.argv[9],json.loads(sys.argv[10]))')
        if remote_override:
            code = ('import sys,subprocess;old=subprocess.run;subprocess.run=lambda a,*x,**k: subprocess.CompletedProcess(a,0,stdout=sys.argv[11],stderr="") if isinstance(a,list) and "ls-remote" in a else old(a,*x,**k);' + code)
        if candidate_override:
            code = 'import sys,scripts.sandbox_check as sc;sc.FUNDRAISING_CONTENT=sys.argv[12];sc.FUNDRAISING_TREE=sys.argv[13];' + code
        candidate = candidate_override or ('', '')
        return subprocess.run([sys.executable, '-c', code, str(self.record_path), digest, URL, reorder_file or self.reorder_file, self.reorder_digest,
                               self.cut_file, self.cut_digest, self.post_file, self.post_digest, json.dumps(self.prior), remote_override or '', *candidate],
                              cwd=self.repo, env=self.env, capture_output=True, text=True)

    def test_full_checker_requires_28th(self):
        args = [sys.executable, CHECKER, '--base', 'origin/main', '--url', URL, *self.original_args]
        result = subprocess.run(args, cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=150)
        self.assertNotEqual(result.returncode, 0); self.assertIn('requires its separate exact preview record', result.stdout)
        self.assertNotIn('FUNDRAISING DOCX PREVIEW ONLY', result.stdout)

    def test_full_checker_with_all_28(self):
        digest = self.save(); args = [sys.executable, CHECKER, '--base', 'origin/main', '--url', URL, *self.original_args,
                                     '--fundraising-preview-approval-file', str(self.record_path), '--fundraising-preview-review-sha256', digest]
        result = subprocess.run(args, cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=180)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('BLOCKING (0)', result.stdout); self.assertIn('FUNDRAISING DOCX PREVIEW ONLY', result.stdout)

    def test_record_source_ref_and_symlink_rejections(self):
        digest = self.save(); good = self.loader(digest); self.assertEqual(good.returncode, 0, good.stderr)
        self.assertNotEqual(self.loader('0' * 64).returncode, 0)
        for key, value in [('base_commit', '0' * 40), ('hosted_commit', '0' * 40), ('candidate_tree', '0' * 40),
                           ('head_commit', '0' * 40), ('head_tree', '0' * 40), ('previous_record_sha256', '0' * 64),
                           ('files', []), ('content_changes', []), ('maintenance_changes', [])]:
            with self.subTest(key=key):
                rec = self.record(); rec[key] = value; self.assertNotEqual(self.loader(self.save(rec)).returncode, 0)
        digest = self.save(); self.record_path.chmod(0o644); self.assertNotEqual(self.loader(digest).returncode, 0); self.record_path.chmod(0o600)
        link = Path(self.tmp.name) / 'record-symlink'; link.symlink_to(self.record_path.parent, target_is_directory=True)
        real = self.record_path; self.record_path = link / real.name; self.assertNotEqual(self.loader(digest).returncode, 0); self.record_path = real
        bad = Path(self.tmp.name) / 'altered-previous.json'; bad.write_bytes(Path(self.reorder_file).read_bytes() + b' '); bad.chmod(0o600)
        rec = self.record(); rec['previous_records'][-1]['path'] = str(bad)
        self.assertNotEqual(self.loader(self.save(rec), reorder_file=str(bad)).returncode, 0)
        old = Path(self.reorder_file); alias = Path(self.tmp.name) / 'prior-symlink'; alias.symlink_to(old.parent, target_is_directory=True)
        rec = self.record(); rec['previous_records'][-1]['path'] = str(alias / old.name)
        self.assertIn('without symlinks', self.loader(self.save(rec), reorder_file=str(alias / old.name)).stderr)
        remote = MAIN + '\trefs/heads/main\n' + ('0' * 40) + '\trefs/heads/sandbox/home-hearings-resources\n'
        self.assertIn('current remote refs changed', self.loader(self.save(), remote_override=remote).stderr)
        original = self.original.read_bytes(); self.original.write_bytes(bytes([original[0] ^ 1]) + original[1:])
        try:
            self.assertIn('private evidence mismatch', self.loader(self.save()).stderr)
        finally:
            self.original.write_bytes(original)
        real_dir = Path(self.tmp.name) / 'source-real'; self.source_dir.rename(real_dir); self.source_dir.symlink_to(real_dir, target_is_directory=True)
        try:
            self.assertIn('without symlinks', self.loader(self.save()).stderr)
        finally:
            self.source_dir.unlink(); real_dir.rename(self.source_dir)

    def test_historical_blob_corruption_rejected(self):
        digest = self.save(); rec = json.loads(Path(self.prior[0][0]).read_text())
        old = self.git('rev-parse', rec['head_commit'] + ':' + CHECKER).strip()
        changed = subprocess.run(['git', '-C', str(self.repo), 'hash-object', '-w', '--stdin'], input=b'synthetic altered historical blob', env=self.env, capture_output=True, check=True).stdout.decode().strip()
        self.git('replace', old, changed)
        try: self.assertIn('historical blob digest mismatch', self.loader(digest).stderr)
        finally: self.git('replace', '-d', old)

    def test_dirty_index_ignored_untracked_symlink_and_stat_cache(self):
        digest = self.save(); path = self.repo / 'README.md'; original = path.read_bytes()
        path.write_bytes(original + b'\nstaged synthetic change\n'); self.git('add', 'README.md')
        try: self.assertNotEqual(self.loader(digest).returncode, 0)
        finally: self.git('reset', '-q', 'HEAD', '--', 'README.md'); path.write_bytes(original)
        path.unlink(); path.symlink_to('/etc/hosts')
        try: self.assertNotEqual(self.loader(digest).returncode, 0)
        finally: path.unlink(); path.write_bytes(original)
        self.git('config', 'core.excludesFile', str(Path(self.tmp.name) / 'exclude')); (Path(self.tmp.name) / 'exclude').write_text('ignored-fixture\n')
        for name in ('untracked-fixture', 'ignored-fixture'):
            path = self.repo / name; path.write_text('x')
            try: self.assertIn('clean checkout', self.loader(digest).stderr)
            finally: path.unlink()
        for flag, undo in (('--assume-unchanged', '--no-assume-unchanged'), ('--skip-worktree', '--no-skip-worktree')):
            self.git('update-index', flag, 'data/news.json')
            try: self.assertIn('hidden index flags', self.loader(digest).stderr)
            finally: self.git('update-index', undo, 'data/news.json')
        path = self.repo / 'README.md'; self.git('config', 'core.trustctime', 'false'); self.git('config', 'core.checkStat', 'minimal')
        os.utime(path, ns=(1600000000000000000, 1600000000000000000)); self.git('update-index', '--refresh', '--', 'README.md')
        original = path.read_bytes(); st = path.stat()
        try:
            path.write_bytes(bytes([original[0] ^ 1]) + original[1:]); os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
            self.assertEqual(self.git('status', '--porcelain=v1'), ''); self.assertIn('tracked working bytes differ', self.loader(digest).stderr)
        finally: path.write_bytes(original); os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.git('update-ref', 'refs/remotes/origin/main', HOSTED)
        try: self.assertIn('current origin or base mismatch', self.loader(digest).stderr)
        finally: self.git('update-ref', 'refs/remotes/origin/main', MAIN)

    def test_changed_content_link_and_original_docx_rejected(self):
        checker = (self.repo / CHECKER).read_bytes(); test = (self.repo / TEST).read_bytes()
        paths = ['home/voter-poll/index.html', 'es/encuesta/index.html', sandbox_check.FUNDRAISING_DOCX]
        content = {name: (self.repo / name).read_bytes() for name in paths}
        try:
            for kind in ('external-link', 'changed-docx'):
                with self.subTest(kind=kind):
                    self.git('checkout', '-q', '--detach', HOSTED)
                    for name in paths:
                        data = content[name]
                        if kind == 'external-link' and name == paths[0]:
                            data = data.replace(b"/assets/files/fundraising-transparency-review.docx", b"https://invalid.example/other.docx")
                        if kind == 'changed-docx' and name == sandbox_check.FUNDRAISING_DOCX:
                            data += b' changed metadata bytes'
                        (self.repo / name).write_bytes(data)
                    self.git('add', *paths); self.git('commit', '-qm', 'synthetic bad content')
                    fake = self.git('rev-parse', 'HEAD').strip(); tree = self.git('rev-parse', 'HEAD^{tree}').strip()
                    (self.repo / CHECKER).write_bytes(checker); (self.repo / TEST).write_bytes(test)
                    self.git('add', CHECKER, TEST); self.git('commit', '-qm', 'synthetic checker child')
                    rec = self.record(); rec['candidate_commit'] = fake; rec['candidate_tree'] = tree
                    error = self.loader(self.save(rec), candidate_override=(fake, tree)).stderr
                    self.assertIn('only the exact reviewed document link' if kind == 'external-link' else 'reviewed content digest mismatch', error)
        finally:
            self.git('checkout', '-q', '--detach', self.head)

    def test_unauthorized_paths_mode_and_ancestry(self):
        for name, addition in [('assets/js/letter-content.js', b'\nfetch("https://invalid.example")'), ('assets/css/campaign.css', b'\nbody{background:url(https://invalid.example)}'), ('home/voter-poll/index.html', b'\n<script>bad()</script>'), ('assets/files/other.docx', b'PK synthetic')]:
            with self.subTest(path=name):
                path = self.repo / name; path.write_bytes((path.read_bytes() if path.exists() else b'') + addition)
                self.git('add', name); self.git('commit', '--amend', '-qm', 'synthetic unauthorized edit')
                self.assertIn('inventory mismatch', self.loader(self.save()).stderr); self.git('reset', '--hard', self.head)
        path = self.repo / 'README.md'; path.chmod(0o755); self.git('add', 'README.md'); self.git('commit', '--amend', '-qm', 'synthetic mode change')
        self.assertIn('inventory mismatch', self.loader(self.save()).stderr); self.git('reset', '--hard', self.head)
        self.git('commit', '--allow-empty', '-qm', 'synthetic extra parent step')
        self.assertIn('sole-parent ancestry', self.loader(self.save()).stderr); self.git('reset', '--hard', self.head)


if __name__ == '__main__': unittest.main()
