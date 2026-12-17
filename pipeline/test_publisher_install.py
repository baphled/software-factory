"""publisher_install.py on temporary folders: a temporary git repository is the release source, a temporary folder
the service home, three temporary files the harness settings. systemctl and the venv build are passed in; nothing real
(the service home, a unit, systemd, the harness settings) is touched."""
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
import zlib
from unittest import mock

import publisher_install as installer

IDENTITY = ['-c', 'user.name=t', '-c', 'user.email=t@example.com']


def git(folder, *args):
    return subprocess.run(['git', '-C', folder, *IDENTITY, *args], check=True, capture_output=True, text=True).stdout.strip()


class Install(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.source = self.path('source')
        git(self.tmp, 'init', '-q', '-b', 'main', self.source)
        self.commit_files('first')
        git(self.source, 'tag', 'v1.0.0')
        self.first = git(self.source, 'rev-parse', 'HEAD')
        self.checkout = self.path('checkout')
        git(self.tmp, 'clone', '-q', self.source, self.checkout)
        self.home = os.path.realpath(self.path('home'))
        os.mkdir(self.home, 0o700)
        self.settings = []
        for name in ('claude', 'opencode', 'pi'):
            self.settings.append(self.path(name + '.json'))
            with open(self.settings[-1], 'w') as handle:
                handle.write(json.dumps({'deny': ['Read(%s/**)' % self.home]}))
        self.calls, self.venvs, self.out = [], [], io.StringIO()

    def path(self, *names):
        return os.path.join(self.tmp, *names)

    def commit_files(self, text):
        os.makedirs(os.path.join(self.source, 'runner'), exist_ok=True)
        os.makedirs(os.path.join(self.source, 'pipeline'), exist_ok=True)
        for name, body in (('runner/a.py', text), ('pipeline/profile.py', 'LOADER\n'), ('runner/requirements-admission.txt', 'x==1 --hash=sha256:' + 'a' * 64 + '\n')):
            with open(os.path.join(self.source, name), 'w') as handle:
                handle.write(body)
        git(self.source, 'add', '.')
        git(self.source, 'commit', '-qm', text)
        return git(self.source, 'rev-parse', 'HEAD')

    def run_install(self, commit=None, release='v1.0.0', go=True, venv=None, settings=None):
        args = installer.parser().parse_args(['--release', release, '--commit', commit or self.first, '--home', self.home,
                                              '--checkout', self.checkout, '--unit-dir', self.path('units')])
        args.settings, args.go = settings or self.settings, go
        return installer.install(args, systemctl=lambda *a: self.calls.append(a) or 0,
                                 venv=venv or (lambda home, commit: self.venvs.append(commit)), out=self.out)

    def pin(self):
        return installer.pinned(self.home)

    def test_a_good_install_copies_read_only_with_a_sha256_list_pins_and_restarts(self):
        self.assertEqual(self.run_install(), 0)
        release = os.path.join(self.home, 'releases', self.first)
        self.assertEqual((self.pin(), self.venvs, self.calls),
                         (self.first, [self.first], [('daemon-reload',), ('restart', 'software-factory-publisher.service')]))
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(release, 'runner', 'a.py')).st_mode), 0o444)
        with open(os.path.join(release, 'SHA256SUMS')) as handle:
            self.assertIn('runner/a.py', handle.read())
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.home, 'service.toml')).st_mode), 0o600)

    def test_without_go_the_changed_files_are_printed_and_nothing_is_installed(self):
        self.assertEqual(self.run_install(go=False), 0)
        self.assertEqual((self.pin(), os.path.exists(os.path.join(self.home, 'releases')), 'runner/a.py' in self.out.getvalue()),
                         (None, False, True))

    def test_the_list_holds_only_the_files_changed_since_the_pin(self):
        self.run_install()
        second = self.commit_files('second')
        git(self.source, 'tag', 'v1.0.1')
        git(self.checkout, 'pull', '-q')
        self.out = io.StringIO()
        self.run_install(commit=second, release='v1.0.1', go=False)
        self.assertEqual(self.out.getvalue().splitlines()[:2], ['changed since the current pin (1):', '  runner/a.py'])

    def refused(self, **kwargs):
        with self.assertRaises((installer.Refused, installer.sibling('trusted_base').Refused)):
            self.run_install(**kwargs)
        self.assertEqual((self.pin(), self.calls), (None, []))

    def test_a_tag_that_is_not_the_commit_is_refused(self):
        other = self.commit_files('other')
        git(self.checkout, 'pull', '-q')
        self.refused(commit=other)

    def worktree(self):
        folder = self.path('linked')
        git(self.checkout, 'worktree', 'add', '-q', '--detach', folder)
        self.checkout = folder

    def test_a_linked_worktree_is_refused_naming_the_live_checkout_when_the_key_is_unset(self):
        self.worktree()
        with self.assertRaises(installer.Refused) as caught:
            self.run_install()
        self.assertIn('linked worktree', str(caught.exception))
        self.assertIn('live checkout', str(caught.exception))
        self.assertEqual((self.pin(), self.calls, self.venvs), (None, [], []))

    def test_main_refuses_a_linked_worktree_before_the_lock_creates_the_home(self):
        self.worktree()
        absent = self.path('never-made')
        argv = ['--release', 'v1.0.0', '--commit', self.first, '--home', absent, '--checkout', self.checkout]
        self.assertEqual(installer.main(argv), 1)
        self.assertFalse(os.path.exists(absent))

    def test_a_checkout_that_is_not_the_configured_live_checkout_is_refused_before_anything_is_read(self):
        other = self.path('elsewhere')
        os.mkdir(other)
        self.enterContext(mock.patch.object(installer, 'configured_live', return_value=other))
        with self.assertRaises(installer.Refused) as caught:
            self.run_install(settings=[self.path('absent.json')])  # the settings check comes later
        self.assertIn(other, str(caught.exception))
        self.assertEqual((self.pin(), self.calls), (None, []))

    def test_a_subfolder_of_another_clone_is_not_the_live_checkout(self):
        other = self.path('elsewhere')
        os.mkdir(other)
        self.enterContext(mock.patch.object(installer, 'configured_live', return_value=other))
        self.checkout = os.path.join(self.checkout, 'runner')
        with self.assertRaises(installer.Refused):
            self.run_install()
        self.enterContext(mock.patch.object(installer, 'configured_live', return_value=self.path('checkout')))
        self.assertEqual(self.run_install(go=False), 0)  # the live clone's own subfolder is that clone

    def test_the_configured_live_checkout_and_a_link_to_it_are_accepted(self):
        self.enterContext(mock.patch.object(installer, 'configured_live', return_value=self.checkout))
        self.assertEqual(self.run_install(go=False), 0)
        link = self.path('link')
        os.symlink(self.checkout, link)
        self.enterContext(mock.patch.object(installer, 'configured_live', return_value=link))
        self.assertEqual(self.run_install(go=False), 0)

    def test_a_linked_worktree_is_refused_even_when_it_is_the_configured_one_of_another_folder(self):
        self.worktree()
        self.enterContext(mock.patch.object(installer, 'configured_live', return_value=self.path('checkout')))
        with self.assertRaises(installer.Refused):
            self.run_install()

    def test_a_tracked_profile_that_cannot_be_read_is_refused_not_ignored(self):
        with open(os.path.join(self.checkout, 'factory.toml'), 'w') as handle:
            handle.write('x = 1\n')
        git(self.checkout, 'add', 'factory.toml')
        git(self.checkout, 'commit', '-qm', 'profile')
        self.first = git(self.checkout, 'rev-parse', 'HEAD')
        with self.assertRaises(installer.Refused) as caught:
            self.run_install()
        self.assertIn('profile', str(caught.exception))

    def test_a_dirty_checkout_is_refused(self):
        with open(os.path.join(self.checkout, 'runner', 'a.py'), 'a') as handle:
            handle.write('edit')
        self.refused()

    def test_a_commit_off_main_is_refused(self):
        git(self.source, 'checkout', '-q', '-b', 'side')
        side = self.commit_files('side')
        git(self.source, 'tag', 'v9.9.9')
        git(self.checkout, 'fetch', '-q', '--tags', 'origin')
        git(self.checkout, 'checkout', '-q', side)
        git(self.source, 'checkout', '-q', 'main')
        self.refused(commit=side, release='v9.9.9')

    def test_a_missing_deny_rule_is_refused(self):
        with open(self.settings[1], 'w') as handle:
            handle.write('{}')
        self.refused()

    def test_the_default_pi_entry_is_the_guard_extension_and_one_lacking_the_home_is_refused(self):
        self.assertEqual(installer.SETTINGS[2], '~/.pi/agent/extensions/factory-home-guard.ts')
        self.assertNotIn('~/.pi/agent/settings.json', installer.SETTINGS)
        guard = self.path('factory-home-guard.ts')
        with open(guard, 'w') as handle:
            handle.write('export default {}')
        with self.assertRaises(installer.Refused) as caught:
            installer.deny_rules(self.home, list(self.settings[:2]) + [guard])
        self.assertIn(guard, str(caught.exception))

    def test_a_missing_settings_file_is_refused(self):
        self.refused(settings=self.settings[:2] + [self.path('absent.json')])

    def test_an_object_whose_hash_does_not_match_is_refused(self):
        mirror = installer.fetch(self.home, self.source, 'v1.0.0', self.first)
        blob = git(mirror, 'rev-parse', '%s:runner/a.py' % self.first)
        loose = os.path.join(mirror, 'objects', blob[:2], blob[2:])
        if not os.path.exists(loose):
            self.skipTest('the object is packed')
        os.chmod(loose, 0o644)
        with open(loose, 'wb') as handle:
            handle.write(zlib.compress(b'blob 6\0forged'))
        self.refused()

    def test_an_interruption_between_the_copy_and_the_pin_leaves_the_old_pin_and_release(self):
        self.run_install()
        second = self.commit_files('second')
        git(self.source, 'tag', 'v1.0.1')
        git(self.checkout, 'pull', '-q')

        def interrupted(home, commit):
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            self.run_install(commit=second, release='v1.0.1', venv=interrupted)
        self.assertEqual((self.pin(), os.path.isfile(os.path.join(self.home, 'releases', self.first, 'runner', 'a.py'))),
                         (self.first, True))

    def test_a_leftover_partial_folder_is_removed_by_the_next_run(self):
        leftover = os.path.join(self.home, 'releases', self.first + '.partial', 'runner')
        os.makedirs(leftover)
        os.chmod(leftover, 0o500)
        self.run_install()
        self.assertFalse(os.path.exists(leftover))

    def test_a_failed_venv_build_is_rebuilt_by_the_rerun_before_the_pin(self):
        def broken(home, commit):
            os.makedirs(os.path.join(home, 'venv', commit))
            raise subprocess.CalledProcessError(1, 'venv')

        with self.assertRaises(subprocess.CalledProcessError):
            self.run_install(venv=broken)
        self.assertEqual((self.pin(), self.calls), (None, []))
        self.assertEqual(self.run_install(), 0)
        self.assertEqual((self.pin(), self.venvs), (self.first, [self.first]))

    def test_requirements_without_a_hash_are_refused(self):
        self.assertEqual([installer.hashed(t) for t in ('', 'x==1\n', 'x==1 \\\n  --hash=sha256:%s\n' % ('a' * 64))],
                         [False, False, True])


class Evidence(Install):
    def config(self, project, body):
        installer.write_private(os.path.join(self.home, 'projects', project, 'config.json'), json.dumps(body).encode())

    def unit_text(self):
        with open(self.path('units', 'software-factory-publisher.service')) as handle:
            return handle.read()

    def test_each_projects_local_evidence_root_is_bound_in_the_unit(self):
        root = self.path('evidence')
        os.mkdir(root)
        self.config('a', {'dropbox_local_path': root})
        self.config('b', {'dropbox_read_token': 'x'})
        self.assertEqual(self.run_install(), 0)
        self.assertIn('BindReadOnlyPaths=%s\n' % root, self.unit_text())

    def test_each_projects_hook_cache_is_bound_in_and_a_missing_one_is_skipped(self):
        cache = self.path('hooks')
        os.mkdir(cache)
        self.config('a', {'dropbox_read_token': 'x', 'gate_cache': cache})
        self.config('b', {'dropbox_read_token': 'x', 'gate_cache': self.path('nowhere')})
        self.assertEqual(self.run_install(), 0)
        text = self.unit_text()
        self.assertIn('BindReadOnlyPaths=%s\n' % cache, text)
        self.assertNotIn('nowhere', text)

    def test_an_unsafe_hook_cache_is_refused_before_anything_is_written(self):
        real = self.path('real')
        os.mkdir(real)
        link = self.path('link')
        os.symlink(real, link)
        for value in ('relative/cache', link, self.home, 7):
            with self.subTest(value=value):
                self.config('a', {'dropbox_read_token': 'x', 'gate_cache': value})
                with self.assertRaises(installer.Refused):
                    self.run_install()
                self.assertEqual(self.pin(), None)

    def test_a_missing_evidence_root_is_refused_before_anything_is_written(self):
        self.config('a', {'dropbox_local_path': self.path('nowhere')})
        with self.assertRaises(installer.Refused):
            self.run_install()
        self.assertEqual(self.pin(), None)


class Acknowledge(unittest.TestCase):
    def setUp(self):
        self.home = self.enterContext(tempfile.TemporaryDirectory())
        self.config = os.path.join(self.home, 'projects', 'example', 'config.json')
        installer.write_private(self.config, json.dumps({'repository': 'a/b', 'policy_sha256': '0' * 64}).encode())

    def test_the_hash_is_stored_with_the_rest_of_the_config_kept_and_owner_only(self):
        installer.acknowledge(self.home, 'example', 'f' * 64, out=io.StringIO())
        with open(self.config) as handle:
            self.assertEqual(json.load(handle), {'repository': 'a/b', 'policy_sha256': 'f' * 64})
        self.assertEqual(stat.S_IMODE(os.stat(self.config).st_mode), 0o600)

    def test_a_running_unit_is_asked_to_restart_so_the_worker_reads_the_pin(self):
        calls = []
        installer.acknowledge(self.home, 'example', 'f' * 64, out=io.StringIO(), systemctl=lambda *a: calls.append(a) or 0)
        self.assertEqual(calls, [('try-restart', 'software-factory-publisher.service')])

    def test_a_bad_hash_or_an_unknown_project_is_refused(self):
        for project, digest in (('example', 'abc'), ('nobody', 'f' * 64), ('../x', 'f' * 64)):
            with self.assertRaises(installer.Refused):
                installer.acknowledge(self.home, project, digest, out=io.StringIO())


class GateCache(unittest.TestCase):
    def setUp(self):
        self.home = self.enterContext(tempfile.TemporaryDirectory())
        self.units = os.path.join(self.home, 'units')
        self.cache = self.enterContext(tempfile.TemporaryDirectory())
        self.config = os.path.join(self.home, 'projects', 'example', 'config.json')
        self.body = {'repository': 'a/b', 'policy_sha256': '0' * 64}
        installer.write_private(self.config, json.dumps(self.body).encode())
        installer.write_private(os.path.join(self.home, 'service.toml'), ('release = "v1"\ncommit = "%s"\n' % ('a' * 40)).encode())
        self.calls = []

    def run_verb(self, path=None, project='example', code=0):
        out = io.StringIO()
        return installer.set_gate_cache(self.home, self.units, project, self.cache if path is None else path, out=out,
                                        systemctl=lambda *a: self.calls.append(a) or code), out.getvalue()

    def stored(self):
        with open(self.config) as handle:
            return json.load(handle)

    def unit_text(self):
        with open(os.path.join(self.units, 'software-factory-publisher.service')) as handle:
            return handle.read()

    def test_the_key_is_set_the_rest_kept_and_the_unit_binds_the_folder(self):
        self.assertEqual(self.run_verb()[0], 0)
        self.assertEqual(self.stored(), dict(self.body, gate_cache=self.cache))
        self.assertEqual(stat.S_IMODE(os.stat(self.config).st_mode), 0o600)
        self.assertIn('BindReadOnlyPaths=%s\n' % self.cache, self.unit_text())
        self.assertEqual(self.calls, [('daemon-reload',), ('try-restart', 'software-factory-publisher.service')])

    def test_only_the_project_the_path_and_the_action_are_printed(self):
        text = self.run_verb()[1]
        self.assertIn('example', text)
        self.assertIn(self.cache, text)
        self.assertNotIn('0' * 64, text)

    def test_each_refusal_changes_nothing(self):
        link = os.path.join(self.home, 'link')
        os.symlink(self.cache, link)
        before = open(self.config, 'rb').read()
        for project, path in (('nobody', None), ('../x', None), ('example', 'relative/cache'), ('example', link),
                              ('example', os.path.join(self.home, 'nowhere')), ('example', self.home),
                              ('example', os.path.join(self.home, 'projects')), ('example', os.path.dirname(self.home))):
            with self.subTest(project=project, path=path), self.assertRaises(installer.Refused):
                self.run_verb(path, project)
            self.assertEqual(open(self.config, 'rb').read(), before)
        self.assertFalse(os.path.exists(self.units))
        self.assertEqual(self.calls, [])

    def test_a_file_is_refused(self):
        file = os.path.join(self.home, 'file')
        open(file, 'w').close()
        with self.assertRaises(installer.Refused):
            self.run_verb(file)

    def test_no_pin_refuses_and_leaves_the_config_as_it_was(self):
        os.unlink(os.path.join(self.home, 'service.toml'))
        before = open(self.config, 'rb').read()
        with self.assertRaises(installer.Refused):
            self.run_verb()
        self.assertEqual(open(self.config, 'rb').read(), before)
        self.assertFalse(os.path.exists(self.units))

    def test_another_projects_bad_config_restores_this_one(self):
        installer.write_private(os.path.join(self.home, 'projects', 'other', 'config.json'),
                                json.dumps({'gate_cache': 'relative'}).encode())
        before = open(self.config, 'rb').read()
        with self.assertRaises(installer.Refused):
            self.run_verb()
        self.assertEqual(open(self.config, 'rb').read(), before)

    def test_a_failed_restart_is_reported_after_the_change_is_made(self):
        with self.assertRaises(installer.Refused) as error:
            self.run_verb(code=1)
        self.assertIn('restart', str(error.exception))
        self.assertEqual(self.stored()['gate_cache'], self.cache)
        self.assertIn(self.cache, self.unit_text())

    def test_the_command_line_runs_the_verb(self):
        args = installer.parser().parse_args(['--gate-cache', 'example', '--path', self.cache])
        self.assertEqual((args.gate_cache, args.path), ('example', self.cache))
        with self.assertRaises(SystemExit):
            installer.main(['--gate-cache', 'example'])
        with self.assertRaises(SystemExit):
            installer.main(['--gate-cache', 'example', '--path', self.cache, '--sha256', 'f' * 64])


class Lock(unittest.TestCase):
    def setUp(self):
        self.home = self.enterContext(tempfile.TemporaryDirectory())

    def other(self):
        """Try the lock from a second process: its exit code is 0 when taken, 1 when refused."""
        code = 'import sys; sys.path.insert(0, %r); import publisher_install as i\n' \
               'try:\n    with i.lock(%r): pass\nexcept i.Refused as e:\n    print(e); sys.exit(1)' % (installer.HERE, self.home)
        return subprocess.run([sys.executable, '-c', code], capture_output=True, text=True)

    def test_a_second_taker_is_refused_with_nothing_written_to_the_pin(self):
        with installer.lock(self.home):
            done = self.other()
            self.assertEqual((done.returncode, done.stdout.strip()), (1, 'another install is running'))
        self.assertEqual(os.listdir(self.home), ['.install.lock'])
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.home, '.install.lock')).st_mode), 0o600)

    def test_it_is_released_on_success_on_refusal_and_on_an_exception(self):
        with installer.lock(self.home):
            pass
        self.assertEqual(self.other().returncode, 0)
        with self.assertRaises(installer.Refused), installer.lock(self.home):
            raise installer.Refused('x')
        self.assertEqual(self.other().returncode, 0)
        with self.assertRaises(ZeroDivisionError), installer.lock(self.home):
            1 / 0
        self.assertEqual(self.other().returncode, 0)

    def test_a_leftover_file_with_no_holder_does_not_block(self):
        with open(os.path.join(self.home, '.install.lock'), 'w') as handle:
            handle.write('12345')
        with installer.lock(self.home):
            pass

    def test_main_reports_a_held_lock_as_a_refusal(self):
        with installer.lock(self.home):
            self.assertEqual(installer.main(['--ack-policy', 'p', '--sha256', 'f' * 64, '--home', self.home]), 1)


if __name__ == '__main__':
    unittest.main()
