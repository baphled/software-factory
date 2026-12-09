"""A gate marked `trusted` runs its checker from a commit the change under review cannot touch.

`trusted = [paths]` names the files and trees a gate needs (the checker, its config); `trusted_from` is `base` (the
commit given as --base, $FACTORY_BASE_SHA) or `tip` (refs/remotes/<remote>/<integration branch>). gates.py copies
those paths from that commit into a private temp folder, reading git objects with `ls-tree -z` and `cat-file blob`
(not `git archive`: archive applies .gitattributes, so export-subst and export-ignore would change the bytes), runs
the gate there with $FACTORY_CANDIDATE naming the change's worktree and GIT_DIR/GIT_WORK_TREE set so the checker reads
the change's objects but runs the base's code. Specs on a stub project (a temporary repository, no home, no network),
each one an attack by the author of a hostile change, or a guarantee:
  - the change rewrites its own checker, or swaps it for a symlink, or sets replace refs, attributes: the base's wins;
  - the base lacks a trusted path, holds a symlink, a gitlink, a huge or too many files, or is no ancestor of HEAD, or
    is not a 40-hex commit id, or its path climbs out (`..`, absolute): refused (exit 4), nothing runs;
  - the folder is private (0700), holds regular files only, and is gone after every exit, a signal included.
"""
import json
import os
import signal
import stat
import subprocess
import sys
import time
import unittest

from test_hook_ci_phases import Stub, toml_gate, GATES
import profile as profile_lib

PY = sys.executable
FAIL = 'import sys\nprint("base verdict")\nsys.exit(1)\n'
PASS = 'import sys\nsys.exit(0)\n'
SEES = ('import os, subprocess, sys\n'
        'print(subprocess.check_output(["git", "show", "HEAD:candidate.txt"]).decode(), end="")\n'
        'print(os.environ["FACTORY_CANDIDATE"])\n'
        'print(open(os.path.join(os.environ["FACTORY_CANDIDATE"], "candidate.txt")).read(), end="")\n')
REFUSED = 4


class Trusted(Stub):
    def setUp(self):
        super().setUp()
        self.scratch = os.path.join(self.tmp, 'scratch')
        os.makedirs(self.scratch)
        self.env['TMPDIR'] = self.scratch

    def write(self, name, text, mode=None):
        path = os.path.join(self.wt, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as handle:
            handle.write(text if isinstance(text, bytes) else text.encode())
        if mode:
            os.chmod(path, mode)

    def gate(self, trusted=('check.py',), argv=None, **fields):
        fields.setdefault('trusted_from', 'base')
        return toml_gate('check', argv or [PY, 'check.py'], 'pre-push', trusted=list(trusted), **fields)

    def project(self, checker=FAIL, gate=None, extra=()):
        """The base: a profile with the trusted gate, the checker and any extra files; returns its commit id."""
        self.write('check.py', checker)
        self.write('candidate.txt', 'base\n')
        for name, text in extra:
            self.write(name, text)
        self.base = self.commit('chore(config): base', self.profile(gate or self.gate()))
        return self.base

    def with_gitlink(self, path, gate):
        """The base, its index holding a gitlink (a submodule entry) at `path` that `add -A` would drop."""
        self.write('factory.toml', self.profile(gate))
        self.git('add', '-A')
        self.git('update-index', '--add', '--cacheinfo', '160000,%s,%s' % ('1' * 40, path))
        self.git('commit', '-q', '-m', 'chore(config): sub')
        self.base = self.git('rev-parse', 'HEAD')

    def change(self, subject='feat(x): change'):
        return self.commit(subject)

    def run_base(self, *more, base=None, env=None):
        return self.run_gates('--phase', 'pre-push', '--base', base or self.base, *more, env=env)

    def leftovers(self):
        return os.listdir(self.scratch)

    def refused(self, run, *words):
        self.assertEqual((run.returncode, self.logged(), self.leftovers()), (REFUSED, [], []), run.stderr)
        for word in words:
            self.assertIn(word, run.stderr)

    def spec_run(self, gate, *more):
        """gates.py without --base: the gate as a FACTORY_RUN_JSON the schema never saw (a hostile profile)."""
        item = dict({'blocking': True, 'phase': 'pre-push', 'name': 'check', 'argv': [PY, 'check.py']}, **gate)
        env = dict(self.env, FACTORY_RUN_JSON=json.dumps({'gates': [item], 'commands': {}}),
                   FACTORY_REPOSITORY_REMOTE='origin', FACTORY_REPOSITORY_INTEGRATION_BRANCH='trunk')
        return subprocess.run([PY, '-I', GATES, 'run', '--phase', 'pre-push', '--worktree', self.wt, *more],
                              env=env, capture_output=True, text=True, timeout=60)


class Judge(Trusted):
    def test_a_change_that_rewrites_its_own_checker_is_judged_by_the_base_s_checker(self):
        self.project(FAIL)
        self.write('check.py', PASS)
        self.change()
        run = self.run_base()
        self.assertEqual((run.returncode, 'base verdict' in run.stdout, self.leftovers()), (1, True, []), run.stderr)

    def test_a_checker_the_change_adds_a_failure_to_is_judged_by_the_base_s_passing_one(self):
        self.project(PASS)
        self.write('check.py', FAIL)
        self.change()
        self.assertEqual(self.run_base().returncode, 0)

    def test_the_checker_reads_the_change_s_files_through_candidate_and_git(self):
        self.project(SEES)
        self.write('candidate.txt', 'changed\n')
        self.change()
        run = self.run_base()
        self.assertEqual((run.returncode, run.stdout), (0, 'changed\n%s\nchanged\n' % os.path.realpath(self.wt)),
                         run.stderr)

    def test_a_trusted_gate_runs_in_a_private_folder_of_regular_files_without_the_callers_git_or_python_paths(self):
        probe = ('import os, stat, json\nname = "check.py"\n'
                 'print(json.dumps({"mode": stat.S_IMODE(os.stat(".").st_mode), "cwd": os.getcwd(), '
                 '"git_dir": os.environ["GIT_DIR"], "work": os.environ["GIT_WORK_TREE"], '
                 '"replace": os.environ["GIT_NO_REPLACE_OBJECTS"], "py": os.environ.get("PYTHONPATH"), '
                 '"index": os.environ.get("GIT_INDEX_FILE"), "files": sorted(os.listdir("."))}))\n')
        self.project(probe, gate=self.gate(trusted=['check.py', 'lib']), extra=[('lib/a.py', 'A = 1\n')])
        self.change()
        run = self.run_base(env={'PYTHONPATH': '/evil', 'GIT_INDEX_FILE': '/evil'})
        seen = json.loads(run.stdout)
        self.assertEqual((run.returncode, seen['mode'], seen['py'], seen['index'], seen['replace'], seen['files']),
                         (0, 0o700, None, None, '1', ['check.py', 'lib']), run.stderr)
        self.assertEqual((os.path.dirname(seen['cwd']), seen['work'], os.path.realpath(seen['git_dir'])),
                         (self.scratch, seen['cwd'], os.path.realpath(os.path.join(self.wt, '.git'))))

    def test_only_the_trusted_paths_are_copied_not_a_sibling_that_shares_the_prefix(self):
        probe = 'import os\nprint(sorted(os.listdir(".")))\n'
        self.project(probe, gate=self.gate(trusted=['check.py', 'lib']),
                     extra=[('lib/a.py', ''), ('lib2/b.py', ''), ('other.py', '')])
        self.change()
        self.assertEqual(self.run_base().stdout, "['check.py', 'lib']\n")

    def test_the_copy_keeps_the_executable_bit_and_nothing_else(self):
        probe = 'import os, stat\nprint(oct(stat.S_IMODE(os.stat("run.sh").st_mode)), oct(stat.S_IMODE(os.stat("c").st_mode)))\n'
        self.write('run.sh', '#!/bin/sh\n', 0o755)
        self.project(probe, gate=self.gate(trusted=['check.py', 'run.sh', 'c']), extra=[('c', 'x')])
        self.change()
        self.assertEqual(self.run_base().stdout, '0o700 0o600\n')

    def test_each_of_two_gates_gets_its_own_folder_and_both_are_gone_after(self):
        self.project(PASS)
        two = self.gate() + toml_gate('two', [PY, 'check.py'], 'pre-push', trusted=['check.py'], trusted_from='base')
        self.base = self.commit('chore(config): two', self.profile(two))
        self.assertEqual((self.run_base().returncode, self.leftovers()), (0, []))


class Plain(Trusted):
    def test_a_gate_with_both_keys_empty_runs_in_the_worktree_as_before(self):
        self.write('check.py', 'import os\nprint(os.getcwd())\n')
        self.base = self.commit('chore(config): plain', self.profile(self.gate(trusted=[], trusted_from='')))
        self.assertEqual(self.run_base().stdout, os.path.realpath(self.wt) + '\n')


class Tip(Trusted):
    def tip_gate(self):
        return self.gate(trusted_from='tip')

    def test_tip_takes_the_copy_from_the_integration_branch_s_remote_ref_not_from_the_base(self):
        self.project(PASS, gate=self.tip_gate())          # the base's checker passes
        tip = self.change('feat(x): tip')
        self.write('check.py', FAIL)                       # the tip's checker fails
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'feat(x): fail')
        tip = self.git('rev-parse', 'HEAD')
        self.write('check.py', PASS)
        self.change('feat(x): own')                        # the change passes its own
        self.git('update-ref', 'refs/remotes/origin/trunk', tip)
        self.assertEqual(self.run_base().returncode, 1)

    def test_tip_with_no_remote_ref_is_refused(self):
        self.project(PASS, gate=self.tip_gate())
        self.refused(self.run_base(), 'refs/remotes/origin/trunk')

    def test_tip_need_not_be_an_ancestor_of_head(self):
        self.project(PASS, gate=self.tip_gate())
        self.git('checkout', '-q', '-b', 'ahead')
        self.write('check.py', FAIL)
        self.change('feat(x): ahead')
        self.git('update-ref', 'refs/remotes/origin/trunk', 'HEAD')
        self.git('checkout', '-q', '-b', 'mine', self.base)
        self.change('feat(x): mine')
        self.assertEqual(self.run_base().returncode, 1)

    def test_a_tip_ref_that_is_not_a_commit_is_refused(self):
        self.project(PASS, gate=self.tip_gate())
        self.git('update-ref', 'refs/remotes/origin/trunk', self.git('rev-parse', 'HEAD^{tree}'))
        self.refused(self.run_base(), 'tip')


class Refused(Trusted):
    def test_a_trusted_path_the_base_lacks_is_refused_even_when_the_working_tree_has_it(self):
        self.project(PASS, gate=self.gate(trusted=['check.py', 'extra.py']))
        self.write('extra.py', PASS)           # in the change, not in the base
        self.change()
        self.write('untracked.py', PASS)
        self.refused(self.run_base(), 'extra.py')

    def test_a_trusted_tree_the_base_lacks_is_refused(self):
        self.project(PASS, gate=self.gate(trusted=['check.py', 'lib']))
        self.write('lib/a.py', '')
        self.change()
        self.refused(self.run_base(), 'lib')

    def test_a_symlink_the_change_puts_over_a_trusted_file_does_not_change_the_copy(self):
        self.project(FAIL)
        os.remove(os.path.join(self.wt, 'check.py'))
        self.write('pass.py', PASS)
        os.symlink('pass.py', os.path.join(self.wt, 'check.py'))
        self.change()
        run = self.run_base()
        self.assertEqual((run.returncode, 'base verdict' in run.stdout), (1, True), run.stderr)

    def test_a_symlink_in_the_base_at_a_trusted_path_is_refused(self):
        self.write('real.py', PASS)
        os.symlink('real.py', os.path.join(self.wt, 'check.py'))
        self.base = self.commit('chore(config): link', self.profile(self.gate()))
        self.refused(self.run_base(), 'check.py', 'regular')

    def test_a_symlink_inside_a_trusted_tree_is_refused(self):
        self.write('lib/a.py', '')
        self.write('check.py', PASS)
        os.symlink('/etc/passwd', os.path.join(self.wt, 'lib', 'link'))
        self.base = self.commit('chore(config): link', self.profile(self.gate(trusted=['check.py', 'lib'])))
        self.refused(self.run_base(), 'lib/link', 'regular')

    def test_a_trusted_directory_that_is_a_symlink_in_the_base_is_refused(self):
        self.write('real/a.py', '')
        self.write('check.py', PASS)
        os.symlink('real', os.path.join(self.wt, 'lib'))
        self.base = self.commit('chore(config): link', self.profile(self.gate(trusted=['check.py', 'lib/a.py'])))
        self.refused(self.run_base(), 'lib/a.py')

    def test_a_submodule_entry_in_a_trusted_tree_is_refused(self):
        self.write('check.py', PASS)
        self.write('lib/a.py', '')
        self.with_gitlink('lib/sub', self.gate(trusted=['check.py', 'lib']))
        self.refused(self.run_base(), 'lib/sub')

    def test_a_submodule_entry_at_a_trusted_path_is_refused(self):
        self.write('check.py', PASS)
        self.with_gitlink('sub', self.gate(trusted=['check.py', 'sub']))
        self.refused(self.run_base(), 'sub')

    def test_a_file_over_the_size_bound_is_refused_and_leaves_nothing_behind(self):
        self.project(PASS, gate=self.gate(trusted=['check.py', 'big']), extra=[('big/a.bin', b'x' * (5 << 20))])
        self.refused(self.run_base(), 'big/a.bin', 'size')

    def test_too_many_files_are_refused(self):
        for index in range(1001):
            self.write('lib/f%d' % index, 'x')
        self.project(PASS, gate=self.gate(trusted=['check.py', 'lib']))
        self.refused(self.run_base(), 'files')

    def test_a_base_that_is_not_an_ancestor_of_head_is_refused(self):
        self.project(PASS)
        self.git('checkout', '-q', '-b', 'sibling')
        self.write('check.py', PASS + '# sibling\n')
        sibling = self.commit('chore(config): sibling', self.profile(self.gate()))
        self.git('checkout', '-q', 'trunk')
        self.write('head.txt', 'x')
        self.change()
        self.refused(self.run_base(base=sibling), 'ancestor')

    def test_a_replace_ref_that_makes_a_non_ancestor_look_like_one_is_refused(self):
        self.project(PASS)
        self.git('checkout', '-q', '-b', 'sibling')
        self.write('s.txt', 'x')
        sibling = self.commit('chore(config): sibling', self.profile(self.gate()))
        self.git('checkout', '-q', 'trunk')
        self.write('head.txt', 'x')
        head = self.change()
        self.git('replace', '--graft', head, sibling, self.base)     # head now "has" the sibling as a parent
        self.git('update-ref', 'refs/probe', head)
        self.refused(self.run_base(base=sibling), 'ancestor')

    def test_a_base_given_as_a_ref_name_or_short_or_upper_case_is_refused(self):
        self.project(PASS)
        self.change()
        for word in ('trunk', 'HEAD~1', self.base[:12], self.base.upper()):
            with self.subTest(base=word):
                self.refused(self.spec_run(self.gate_item(), '--var', 'BASE_SHA=' + word), '40')

    def test_a_tag_object_id_is_not_a_commit_id(self):
        self.project(PASS)
        self.change()
        self.git('tag', '-a', '-m', 't', 'v1', self.base)
        tag = self.git('rev-parse', 'v1')
        self.refused(self.spec_run(self.gate_item(), '--var', 'BASE_SHA=' + tag), 'commit')

    def test_a_base_the_repository_lacks_is_refused(self):
        self.project(PASS)
        self.refused(self.spec_run(self.gate_item(), '--var', 'BASE_SHA=' + '0' * 40), 'commit')

    def test_a_trusted_gate_with_no_base_is_refused(self):
        self.project(PASS)
        self.refused(self.spec_run(self.gate_item()), 'BASE_SHA')

    def gate_item(self, **fields):
        return dict({'trusted': ['check.py'], 'trusted_from': 'base'}, **fields)

    def test_paths_that_climb_out_or_are_absolute_or_odd_are_refused_before_anything_is_written(self):
        self.project(PASS)
        for path in ('../check.py', '/etc/passwd', 'a/../check.py', './check.py', 'a//b', '', '.git/config', 'a/.git/x',
                     'a\x00b', 'a/', ':(top)check.py', '*'):
            with self.subTest(path=path):
                self.refused(self.spec_run(self.gate_item(trusted=[path]), '--var', 'BASE_SHA=' + self.base))

    def test_a_trusted_gate_with_no_paths_or_a_bad_origin_is_refused(self):
        self.project(PASS)
        for fields in ({'trusted': []}, {'trusted_from': 'head'}, {'trusted_from': ''}, {'trusted': 'check.py'}):
            with self.subTest(fields=fields):
                self.refused(self.spec_run(self.gate_item(**fields), '--var', 'BASE_SHA=' + self.base))

    def test_a_trusted_from_without_paths_is_refused(self):
        self.project(PASS)
        self.refused(self.spec_run({'trusted_from': 'base'}, '--var', 'BASE_SHA=' + self.base))

    def test_a_worktree_that_is_not_a_repository_is_refused(self):
        self.project(PASS)
        os.makedirs(os.path.join(self.tmp, 'plain'))
        env = dict(self.env, FACTORY_RUN_JSON=json.dumps({'gates': [dict(self.gate_item(), name='c', phase='pre-push',
                   blocking=True, argv=[PY, 'check.py'])], 'commands': {}}))
        run = subprocess.run([PY, '-I', GATES, 'run', '--phase', 'pre-push', '--worktree', os.path.join(self.tmp, 'plain'),
                              '--var', 'BASE_SHA=' + self.base], env=env, capture_output=True, text=True)
        self.assertEqual((run.returncode, self.logged(), self.leftovers()), (REFUSED, [], []), run.stderr)


class Objects(Trusted):
    def test_a_replace_ref_on_the_checker_blob_does_not_change_the_copy(self):
        self.project(FAIL)
        blob = self.git('rev-parse', '%s:check.py' % self.base)
        self.write('ok.py', PASS)
        passing = self.git('hash-object', '-w', 'ok.py')
        self.git('replace', blob, passing)
        self.change()
        run = self.run_base()
        self.assertEqual((run.returncode, 'base verdict' in run.stdout), (1, True), run.stderr)

    def test_a_replace_ref_on_the_base_commit_does_not_change_the_copy_or_the_profile(self):
        self.project(FAIL)
        other = self.change('feat(x): other')
        self.write('check.py', PASS)
        self.git('checkout', '-q', '--detach', self.base)
        self.write('check.py', PASS)
        self.write('factory.toml', self.profile(self.gate(), toml_gate('extra', ['false'], 'pre-push')))
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'chore(config): decoy')
        decoy = self.git('rev-parse', 'HEAD')
        self.git('checkout', '-q', 'trunk')
        self.git('replace', self.base, decoy)
        run = self.run_base()
        self.assertEqual((run.returncode, 'base verdict' in run.stdout), (1, True), run.stderr)

    def test_the_callers_no_replace_setting_cannot_be_turned_off(self):
        self.project(FAIL)
        self.change()
        run = self.run_base(env={'GIT_NO_REPLACE_OBJECTS': '0', 'GIT_REPLACE_REF_BASE': 'refs/other/'})
        self.assertEqual(run.returncode, 1, run.stderr)

    def test_export_subst_export_ignore_and_eol_attributes_do_not_change_the_bytes(self):
        checker = ('# $Format:%H$\nimport sys\n'
                   'data = open(__file__, "rb").read()\n'
                   'sys.exit(0 if b"$Format:%H$" in data and b"\\r" not in data else 1)\n')
        self.project(checker, extra=[('.gitattributes', 'check.py export-subst export-ignore\n* text eol=crlf\n'
                                                       '* filter=evil\n')])
        self.write('check.py', PASS)
        self.write('.gitattributes', '')
        self.change()
        self.assertEqual(self.run_base().returncode, 0)

    def test_attributes_in_the_candidate_s_info_file_do_not_change_the_bytes(self):
        checker = '# $Format:%H$\nimport sys\nsys.exit(0 if b"$Format:%H$" in open(__file__, "rb").read() else 1)\n'
        self.project(checker)
        os.makedirs(os.path.join(self.wt, '.git', 'info'), exist_ok=True)
        with open(os.path.join(self.wt, '.git', 'info', 'attributes'), 'w') as handle:
            handle.write('check.py export-subst export-ignore\n')
        self.change()
        self.assertEqual(self.run_base().returncode, 0)

    def test_a_checker_that_modifies_its_copy_does_not_reach_the_next_run(self):
        self.project('import sys\nopen("check.py", "w").write("import sys\\nsys.exit(0)\\n")\nsys.exit(1)\n')
        self.change()
        self.assertEqual((self.run_base().returncode, self.run_base().returncode), (1, 1))


class Cleanup(Trusted):
    def test_the_folder_is_gone_after_a_pass_a_failure_and_a_gate_that_cannot_start(self):
        for checker, gate, code in ((PASS, None, 0), (FAIL, None, 1),
                                    (PASS, self.gate(argv=['/nonexistent/tool']), 1)):
            with self.subTest(code=code):
                self.project(checker, gate=gate)
                self.change()
                self.assertEqual((self.run_base().returncode, self.leftovers()), (code, []))

    def test_the_folder_is_gone_after_a_timeout(self):
        self.project('import time\ntime.sleep(30)\n', gate=self.gate(timeout=1))
        self.change()
        run = self.run_base()
        self.assertEqual((run.returncode, self.leftovers()), (1, []), run.stderr)

    def test_the_folder_is_gone_after_a_signal(self):
        marker = os.path.join(self.tmp, 'started')
        self.project('import os\nopen(%r, "w").close()\nos.execvp("sleep", ["sleep", "60"])\n' % marker)
        self.change()
        for sent in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            with self.subTest(signal=sent.name):
                if os.path.exists(marker):
                    os.remove(marker)
                proc = subprocess.Popen([PY, '-I', GATES, 'run', '--phase', 'pre-push', '--base', self.base],
                                        cwd=self.wt, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                deadline = time.time() + 20
                while not os.path.exists(marker) and time.time() < deadline:
                    time.sleep(0.05)
                self.assertTrue(os.path.exists(marker))
                self.assertEqual(len(self.leftovers()), 1)
                proc.send_signal(sent)
                proc.communicate(timeout=20)
                self.assertNotEqual(proc.returncode, 0)
                self.assertEqual(self.leftovers(), [])


class Schema(unittest.TestCase):
    def test_trusted_and_trusted_from_are_optional_gate_keys(self):
        gate = profile_lib.GATE
        self.assertEqual((gate['trusted'].default, gate['trusted_from'].default), ((), ''))

    def check(self, **fields):
        item = dict({'name': 'g', 'argv': ['x'], 'phase': 'pre-push', 'blocking': True, 'timeout': 0, 'when_paths': [],
                     'env': {}, 'job': '', 'each': '', 'trusted': [], 'trusted_from': ''}, **fields)
        return profile_lib._gate_rules([item])

    def test_the_two_keys_go_together(self):
        self.assertEqual((self.check(), self.check(trusted=['a'], trusted_from='base'),
                          self.check(trusted=['a'], trusted_from='tip')), ([], [], []))
        self.assertEqual([len(self.check(trusted=['a'])), len(self.check(trusted_from='base'))], [1, 1])

    def test_a_path_that_is_not_a_safe_relative_path_is_refused(self):
        for path in ('..', '../a', '/a', 'a/..', 'a//b', './a', '.git', 'x/.git/y', 'a/', '*', ':(top)a', '-a'):
            with self.subTest(path=path):
                with self.assertRaises(profile_lib.Bad):
                    profile_lib._check(path, profile_lib.TRUSTED_PATH, 'gates[0].trusted[0]')

    def test_a_plain_path_is_accepted(self):
        for path in ('check.py', 'scripts/code-contract', 'go.mod', '.golangci-contract.yml', 'a-b/c_d.e'):
            with self.subTest(path=path):
                self.assertEqual(profile_lib._check(path, profile_lib.TRUSTED_PATH, 'k'), path)

    def test_a_loaded_profile_refuses_a_bad_origin(self):
        errors = []
        try:
            profile_lib._check('head', profile_lib.TRUSTED_FROM, 'gates[0].trusted_from')
        except profile_lib.Bad as error:
            errors.append(str(error))
        self.assertEqual(len(errors), 1)


if __name__ == '__main__':
    unittest.main()
