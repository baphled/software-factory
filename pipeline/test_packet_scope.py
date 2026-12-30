"""checks/packet_scope.py: the refusals admission gives for a change outside its packet, before ship. Each case runs the
script as precheck.sh does (`python3 -I`) on a throwaway repository."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))  # the repository root: runner.*

from runner.admission.reconcile.changes import Change  # noqa: E402
from runner.admission.reconcile.protect import effective_globs  # noqa: E402
from runner.admission.reconcile.paths import Work  # noqa: E402
from runner.admission.reconcile.scope import MAX_BYTES, _change_defect  # noqa: E402

SCRIPT = os.path.join(HERE, "checks", "packet_scope.py")
OUTSIDE = "changed path outside allowed_paths: "
SPECIAL = "a symlink or gitlink change is not allowed: "
PROTECTED = "changed protected path absent from the packet's protected_paths: "
RECEIPT = "admission also needs it in the approval receipt: "


class ScopeTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = folder.name
        self.wt = os.path.join(self.root, "wt")
        os.mkdir(self.wt)
        self.git("init", "-q")
        self.put("admission-policy.json", "{}")
        self.put("pipeline/x.py", "one\n")
        self.put("docs/old.md", "old\n")
        self.base = self.commit()

    def git(self, *args):
        env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_AUTHOR_NAME="f", GIT_AUTHOR_EMAIL="f@x",
                   GIT_COMMITTER_NAME="f", GIT_COMMITTER_EMAIL="f@x")
        return subprocess.run(["git", "-C", self.wt, *args], env=env, check=True, capture_output=True, text=True).stdout

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "c")
        return self.git("rev-parse", "HEAD").strip()

    def put(self, path, text="new\n"):
        full = os.path.join(self.wt, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as handle:
            handle.write(text)

    def check(self, allowed, protected=(), packet=None, policy="admission-policy.json", base=None, **where):
        record = os.path.join(self.root, "packet.json")
        with open(record, "w", encoding="utf-8") as handle:
            handle.write(packet if packet is not None else
                         json.dumps({"allowed_paths": list(allowed), "protected_paths": list(protected)}))
        run = subprocess.run([sys.executable, "-I", SCRIPT, "--packet", where.get("record", record), "--policy", policy,
                              "--profile", "factory.toml", "--base", base or self.base, "--worktree", self.wt],
                             capture_output=True, text=True, encoding="utf-8")
        self.assertNotIn("Traceback", run.stderr)
        return run.returncode, run.stdout.splitlines(), run.stderr.splitlines()

    def cannot_run(self, **kwargs):
        code, out, err = self.check(kwargs.pop("allowed", ["pipeline/**"]), **kwargs)
        self.assertEqual((code, out, len(err)), (2, [], 1), err)
        return err[0]

    def test_the_paths_of_pull_request_226_against_its_packet(self):
        for path in (".github/workflows/ci.yml", "pipeline/test_release_config.py", "README.md", "Makefile",
                     "pipeline/run_tests.py", "pipeline/test_run_tests.py"):
            self.put(path)
        allowed = [".github/workflows/ci.yml", "pipeline/test_release_config.py"]
        code, out, _ = self.check(allowed, protected=allowed[:1])
        self.assertEqual((code, out), (1, [RECEIPT + allowed[0], OUTSIDE + "Makefile", OUTSIDE + "README.md",
                                           OUTSIDE + "pipeline/run_tests.py", OUTSIDE + "pipeline/test_run_tests.py"]))

    def test_a_change_inside_the_paths_and_an_empty_change_exit_0(self):
        self.assertEqual(self.check(["pipeline/**"]), (0, [], []))
        self.put("pipeline/x.py")
        self.assertEqual(self.check(["pipeline/**"]), (0, [], []))
        for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):  # as in a git hook: none may override -C
            self.addCleanup(os.environ.pop, name)
            os.environ[name] = self.root
        self.assertEqual(self.check(["pipeline/**"]), (0, [], []))

    def test_check_and_admission_agree_on_one_table(self):
        allowed = ["pipeline/*.py", "docs/**", "a/**/z", ".GitHub/x", "factory.toml"]
        paths = ["pipeline/a.py", "pipeline/a.python", "pipeline/sub/a.py", "docs/a/b.md", "a/z", "a/b/c/z", "a/y/z/no",
                 ".GitHub/x", "factory.toml", "admission-policy.json", "sp ace", "né.py"]
        for path in paths:
            self.put(path, "{ }")  # still JSON, for the policy file
        globs = effective_globs([], "factory.toml", "admission-policy.json")
        lines = [_change_defect(Change(path, "A", "100644", "000000"), {"allowed_paths": allowed, "protected_paths": []},
                                {"protected_paths_approved": [path]}, globs, Work()) for path in sorted(paths)]
        run = self.check(allowed)
        self.assertEqual(run[:2], (1, [line for line in lines if line]), run[2])
        self.assertIn(PROTECTED + ".GitHub/x", lines)  # case folded
        self.assertIn(OUTSIDE + "sp ace", lines)  # outside the path grammar: printed whole
        self.assertIn(OUTSIDE + "né.py", lines)

    def test_a_protected_path_must_be_listed_by_the_packet(self):
        self.put("factory.toml")
        self.assertEqual(self.check(["factory.toml"])[:2], (1, [PROTECTED + "factory.toml"]))
        self.assertEqual(self.check(["factory.toml"], ["factory.toml"])[:2], (0, [RECEIPT + "factory.toml"]))

    def test_the_policy_adds_protected_paths_and_cannot_exempt_one(self):
        self.put("admission-policy.json", '{"protected_globs": ["pipeline/**"]}')
        self.base = self.commit()
        self.put("pipeline/x.py")
        self.assertEqual(self.check(["pipeline/**"])[:2], (1, [PROTECTED + "pipeline/x.py"]))
        for bad in ('{"protected_globs": ["!factory.toml"]}', '{"protected_globs": "x"}', "[]", "not json"):
            self.put("admission-policy.json", bad)
            self.cannot_run()

    def test_deleted_renamed_untracked_and_committed_paths_are_each_checked(self):
        self.git("mv", "docs/old.md", "pipeline/new.md")
        self.commit()
        os.remove(os.path.join(self.wt, "pipeline/x.py"))
        self.put("stray.txt")
        self.put(".gitignore", "ignored\n")
        self.put("ignored")
        self.put("zz.txt")  # allowed, and sorted after every refusal
        os.chmod(os.path.join(self.wt, "admission-policy.json"), 0o755)  # a mode change is a change
        self.assertEqual(self.check(["pipeline/new.md", ".gitignore", "zz.txt"])[:2], (1, [
            OUTSIDE + "admission-policy.json", OUTSIDE + "docs/old.md", OUTSIDE + "pipeline/x.py",
            OUTSIDE + "stray.txt"]))

    def test_upstream_commits_after_the_merge_base_are_not_the_change(self):
        branch = self.git("branch", "--show-current").strip()
        self.git("checkout", "-q", "-b", "other")
        self.put("upstream.txt")
        upstream = self.commit()
        self.git("checkout", "-q", branch)
        self.assertEqual(self.check(["pipeline/**"], base=upstream), (0, [], []))

    def test_a_symlink_or_gitlink_is_refused_even_inside_the_paths(self):
        os.symlink("x.py", os.path.join(self.wt, "pipeline/link"))
        self.git("rm", "-q", "--cached", "docs/old.md")  # a deletion in the diff, a symlink in the new files
        os.remove(os.path.join(self.wt, "docs/old.md"))
        os.symlink("../pipeline/x.py", os.path.join(self.wt, "docs/old.md"))
        nested = os.path.join(self.wt, "pipeline/sub")
        subprocess.run(["git", "init", "-q", nested], check=True, capture_output=True)
        self.put("pipeline/sub/f")
        self.assertEqual(self.check(["pipeline/**", "docs/**"])[:2], (1, [
            SPECIAL + "docs/old.md", SPECIAL + "pipeline/link", SPECIAL + "pipeline/sub"]))

    def test_the_symlink_rule_comes_first(self):
        os.symlink("x", os.path.join(self.wt, "factory.toml"))
        self.assertEqual(self.check(["pipeline/**"])[:2], (1, [SPECIAL + "factory.toml"]))

    def test_a_control_character_in_a_name_stays_on_one_line(self):
        self.put("a\nb\x1f\x7f")
        self.put("..x")  # dots in a name are text: printed whole, never resolved
        self.assertEqual(self.check(["pipeline/**"])[:2], (1, [OUTSIDE + "..x", OUTSIDE + "a\\x0ab\\x1f\\x7f"]))

    def test_more_than_200_paths_is_admissions_refusal(self):
        for number in range(200):
            self.put("pipeline/f%d" % number)
        self.assertEqual(self.check(["pipeline/**"])[0], 0)
        self.put("pipeline/last")
        self.assertEqual(self.check(["pipeline/**"])[:2], (1, ["more than 200 changed paths"]))

    def test_an_input_that_cannot_be_read_exits_2_with_one_line(self):
        for packet in ("not json", "[]", "{}", '{"allowed_paths": "x", "protected_paths": []}',
                       '{"allowed_paths": ["**/x"], "protected_paths": []}', '{"allowed_paths": [], "protected_paths": [1]}',
                       "[" * 100000):
            self.cannot_run(packet=packet)
        self.assertIn("not a JSON object", self.cannot_run(packet="[]"))
        self.cannot_run(record=os.path.join(self.root, "no", "attempts", "packet.json"))
        os.mkdir(os.path.join(self.root, "a\nb"))  # a name with a newline is folded into the one line
        self.assertIn("a b is not a regular file", self.cannot_run(record=os.path.join(self.root, "a\nb")))
        self.cannot_run(packet='{"allowed_paths": [], "protected_paths": [], "pad": "%s"}' % ("x" * (MAX_BYTES - 54)))  # one byte over the limit, still JSON
        self.assertIn("admission.policy", self.cannot_run(policy=""))
        self.put("../outside.json", "x")  # not a repository path: refused unopened
        self.assertNotIn("JSON", self.cannot_run(policy="../outside.json"))
        self.cannot_run(policy="a\nb")  # the one line holds the name whole
        self.cannot_run(policy="no.json")
        self.cannot_run(base="no-such-commit")

    def test_nothing_is_written(self):
        def snapshot():
            return sorted((path, os.lstat(path).st_mtime_ns) for folder, dirs, files in os.walk(self.wt)
                          for path in [os.path.join(folder, name) for name in dirs + files])

        os.symlink("x.py", os.path.join(self.wt, "link"))
        self.base = self.commit()
        for path in ("pipeline/x.py", "link"):  # stat-dirty, content unchanged: a plain `git diff` rewrites the index
            os.utime(os.path.join(self.wt, path), (1, 1), follow_symlinks=False)
        before = snapshot()
        self.assertEqual(self.check([]), (0, [], []))  # a stat-dirty file listed would be refused
        self.assertEqual(snapshot(), before)


if __name__ == "__main__":
    unittest.main()
