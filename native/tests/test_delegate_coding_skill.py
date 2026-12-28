"""Shared coding instructions for the owner, implementers and read-only judges."""

from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

NATIVE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(NATIVE / 'scripts'))
import provision_host
import workflow_sandbox as sandbox

GUIDES = NATIVE / 'worker_skills'
SKILL = Path('john-delegate-coding/SKILL.md')


class DelegateCodingSkillTests(unittest.TestCase):
    def test_skill_metadata_and_roles(self):
        source = (GUIDES / SKILL).read_text(encoding='utf-8')
        _, metadata, body = source.split('---', 2)
        fields = dict(line.split(': ', 1) for line in metadata.strip().splitlines())
        self.assertEqual(fields['name'], SKILL.parent.name)
        self.assertRegex(fields['name'], r'^[a-z0-9]+(-[a-z0-9]+)*$')
        self.assertTrue(1 <= len(fields['name']) <= 64)
        self.assertTrue(1 <= len(fields['description']) <= 1024)
        self.assertLess(len(source.splitlines()), 500)
        for link in re.findall(r'\]\(([^)]+)\)', body):
            self.assertLessEqual(len(Path(link).parts), 2)
            self.assertTrue((GUIDES / SKILL.parent / link).is_file())
        for term in ('john_workflow', 'codex', 'agy', 'using-skill.md', 'read-only judge',
                     'independent audit', 'after every revision', 'PERSONALITY.md'):
            self.assertIn(term, body)

    def test_worker_first_plan_and_owner_approval(self):
        router = NATIVE.parent / 'skills/john-coding-router/SKILL.md'
        for path in (router, GUIDES / SKILL, GUIDES / 'using-skill.md'):
            with self.subTest(path=path):
                body = ' '.join(path.read_text(encoding='utf-8').split())
                for term in ('non-trivial', '`plan-only`', 'Markdown plan', 'stop without edits',
                             '`.md` attachment', 'explicit owner approval', 'trivial work'):
                    self.assertIn(term, body)
                self.assertRegex(body, r'Only genuinely trivial work(?: \([^)]+\))? may proceed directly')
        self.assertNotIn('git log', router.read_text(encoding='utf-8'))
        gate = (GUIDES / 'using-skill.md').read_text(encoding='utf-8')
        self.assertLess(gate.index('git log'), gate.index('Plan before editing'))

    def test_owner_provision_uses_the_worker_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp)
            provision_host.install_coding_guidance(profile)
            self.assertEqual((profile / 'skills' / SKILL).read_bytes(), (GUIDES / SKILL).read_bytes())
            for guide in GUIDES.glob('*.md'):
                self.assertEqual((profile / 'worker_skills' / guide.name).read_bytes(), guide.read_bytes())

    @unittest.skipIf(sys.platform == 'win32', 'Deployment requires Linux fcntl.')
    def test_deploy_upgrades_provisioned_owner_and_records_rollback(self):
        import deploy_host
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile = root / 'home/profiles/owner'
            provision_host.install_coding_guidance(profile)
            backups = []
            deploy_host.link_coding_guidance(root, NATIVE.parent, backups)
            self.assertEqual((profile / 'skills' / SKILL).resolve(), GUIDES / SKILL)
            self.assertEqual((profile / 'worker_skills').resolve(), GUIDES)
            self.assertFalse((root / 'home/skills' / SKILL).exists())
            self.assertEqual(len(backups), 2)
            for _, _, backup in backups:
                self.assertTrue(backup.is_dir())

    def test_both_roles_and_repositories_receive_same_read_only_guidance(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / '.gemini').mkdir()
            (home / '.codex').mkdir()
            (home / '.codex/auth.json').write_text('{}')
            task = home / 'task'
            repo = task / 'worktree'
            (repo / '.git').mkdir(parents=True)
            for engine in ('codex', 'agy'):
                for builder, paths in (
                    (sandbox.build_worker_args, [repo]),
                    (sandbox.build_judge_args, [repo]),
                    (sandbox.build_vps_worker_args, [repo, task]),
                    (sandbox.build_vps_judge_args, [repo, task]),
                ):
                    with self.subTest(engine=engine, builder=builder.__name__):
                        args, _, _ = builder(*paths, [str(home / engine)], home_dir=home)
                        if engine == 'agy':
                            self.assertEqual(args[-2:], ['/usr/bin/dbus-run-session', '--'])
                            self.assertNotIn('DBUS_SESSION_BUS_ADDRESS', args)
                            self.assertFalse(any(arg.startswith('/run/user/') for arg in args))
                        else:
                            self.assertNotIn('/usr/bin/dbus-run-session', args)
                        index = args.index('/tmp/home/.agents/skills')
                        self.assertEqual(args[index - 2:index], ['--ro-bind', str(GUIDES)])
                        for name in sandbox.CODING_REFERENCES:
                            index = args.index('/tmp/home/.john-coding-skills/' + name)
                            self.assertEqual(args[index - 2:index], ['--ro-bind', str(NATIVE.parent / 'skills' / name)])
                        self.assertNotIn('/tmp/home/.john-coding-skills/email-inbox-triage', args)

    def test_private_library_is_worker_only_and_read_only(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(Path, 'home', return_value=Path(tmp)):
            home = Path(tmp)
            library = home / '.local/share/john-native/private/worker-skills'
            library.mkdir(parents=True)
            (library / 'INDEX.md').write_text('frontend-design')
            profile = home / 'profile'
            provision_host.install_coding_guidance(profile)
            self.assertFalse(list(profile.rglob('INDEX.md')))
            repo = home / 'repo'
            (repo / '.git').mkdir(parents=True)
            config = home / '.config/opencode/opencode.jsonc'
            config.parent.mkdir(parents=True)
            config.write_text('{"provider":{"9router":{}}}')
            for run in (sandbox.worker, sandbox.vps_worker):
                with patch.object(sandbox.subprocess, 'run') as launch:
                    run(repo, *([home] if run is sandbox.vps_worker else []), ['opencode'])
                    args = launch.call_args.args[0]
                    self.assertEqual(args[args.index('npm_config_offline') + 1], 'true')
                    self.assertEqual(args[args.index('OPENCODE_DISABLE_PROJECT_CONFIG') + 1], '1')
                    index = args.index('/tmp/home/.john-worker-skills')
                    self.assertEqual(args[index-2:index], ['--ro-bind', str(library)])
                    self.assertEqual(args[args.index(str(repo / '.git'))-1], '--ro-bind')
            (library / 'brain').mkdir()
            with self.assertRaisesRegex(RuntimeError, 'Invalid private'):
                sandbox._append_skills_mounts([])

    def test_ui_screenshots_run_offline_with_quoted_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaisesRegex(RuntimeError, 'Chromium'):
                sandbox.build_ui_shot_args(root, root, ['index.html'], root)
            chrome = root / 'home/tools/chromium-1/chrome-linux/chrome'
            chrome.parent.mkdir(parents=True)
            chrome.touch()
            args = sandbox.build_ui_shot_args(root / 'site', root / 'out', ['a b$(id).html'], root)
            self.assertIn('--unshare-all', args)
            self.assertNotIn('--share-net', args)
            self.assertEqual(args[args.index('/site') - 2], '--ro-bind')
            self.assertEqual(args[-1], 'a%20b%24%28id%29.html')
            self.assertIn('width="390"', sandbox._UI_SERVER)
            self.assertIn(sandbox._UI_SERVER, args)

    def test_missing_required_files_stop_launch(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
                sandbox, '_worker_skills_dir', return_value=Path(tmp)):
            with self.assertRaisesRegex(RuntimeError, 'SKILL.md'):
                sandbox._append_skills_mounts([])
            (Path(tmp) / SKILL.parent).mkdir()
            (Path(tmp) / SKILL).write_text('fixture')
            with self.assertRaisesRegex(RuntimeError, 'using-skill.md'):
                sandbox._append_skills_mounts([])

    def test_frozen_mounts_override_the_writable_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / '.gemini').mkdir()
            (home / '.codex').mkdir()
            (home / '.codex/auth.json').write_text('{}')
            work = home / 'task/worktree'
            frozen = [work / 'native/host/PERSONALITY.md']
            for path in frozen:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            for engine in ('codex', 'agy'):
                args, _, _ = sandbox.build_worker_args(work, [engine], home_dir=home)
                for path in frozen:
                    i = args.index(str(path))
                    self.assertGreater(i, args.index(str(work)))
                    self.assertEqual(args[i-1:i+2], ['--ro-bind', str(path), str(path)])

    def test_frozen_mount_rejects_linked_files_and_directories(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for name in ('native', 'native/host', 'native/host/PERSONALITY.md'):
                link = work / name
                link.parent.mkdir(parents=True, exist_ok=True)
                try:
                    link.symlink_to(work / 'missing', target_is_directory=not name.endswith('.md'))
                except OSError as exc:
                    self.skipTest(str(exc))
                with self.assertRaisesRegex(RuntimeError, 'symlink'):
                    sandbox._append_john_checkout([], work)
                link.unlink()
