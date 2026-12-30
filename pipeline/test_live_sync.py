"""live_sync.py: after a release the live checkout moves to the new tag and reinstalls, or says why not.

Every spec runs on temp repositories only: a bare origin at <tmp>/example/project.git (its last two path parts are the
slug the profile names), a clone of it as the live checkout, two tags on main (v1.0.0 and v1.1.0) and a fake
pipeline/install.sh and pipeline/factory.sh in the tree that log what they ran and where HEAD stood. Nothing reads or
writes the real live checkout, the real attempts folder or the real home.
"""
import contextlib
import io
import json
import os
import shutil
import signal
import subprocess
import threading
import sys
import tempfile
import time
import unittest
import unittest.mock

import live_sync
import release_cli

HERE = os.path.dirname(os.path.abspath(__file__))
SLUG = "example/project"
INSTALL = '#!/bin/bash\necho "install.sh at $(git describe --tags --always)" >> "$LS_LOG"\n%s'
FACTORY = '#!/bin/bash\necho "factory.sh $* at $(git describe --tags --always)" >> "$LS_LOG"\n%s'


FAKE_PUBLISHER = """import os, subprocess, sys
now = subprocess.run(["git", "describe", "--tags", "--always"], capture_output=True, text=True).stdout.strip()
with open(os.environ["LS_LOG"], "a") as log:
    log.write("publisher_install " + " ".join(sys.argv[1:]) + " at " + now + " isolated=" + str(sys.flags.isolated) + "\\n")
if "--go" in sys.argv:
    sys.exit(int(os.environ.get("LS_GO_EXIT", "0")))
print("changed since the current pin (@N@):")
sys.exit(int(os.environ.get("LS_DRY_EXIT", "0")))
"""


def git_env():
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "FACTORY_"))}
    env.update(GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null", GIT_AUTHOR_NAME="t",
               GIT_AUTHOR_EMAIL="t@localhost", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@localhost")
    return env


class Fixture(unittest.TestCase):
    install_tail = ""
    factory_tail = ""
    publisher_changes = None  # a number puts a fake pipeline/publisher_install.py in the tree; None leaves it out

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="live-sync-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        os.makedirs(os.path.join(self.tmp, "noproc"))  # the host's own deliveries must not defer a spec
        self.addCleanup(setattr, live_sync, "PROC", live_sync.PROC)
        live_sync.PROC = os.path.join(self.tmp, "noproc")
        self.origin = os.path.join(self.tmp, "example", "project.git")
        self.seed = os.path.join(self.tmp, "seed")
        self.live = os.path.join(self.tmp, "live")
        self.log = os.path.join(self.tmp, "ls.log")
        os.makedirs(os.path.dirname(self.origin))
        self.git(self.tmp, "init", "-q", "--bare", "-b", "main", self.origin)
        self.git(self.tmp, "clone", "-q", self.origin, self.seed)
        self.git(self.seed, "checkout", "-q", "-b", "main")
        os.makedirs(os.path.join(self.seed, "pipeline"))
        self.write(self.seed, "pipeline/install.sh", INSTALL % self.install_tail)
        self.write(self.seed, "pipeline/factory.sh", FACTORY % self.factory_tail)
        self.write(self.seed, "app.txt", "one\n")
        self.write(self.seed, "other.txt", "one\n")
        if self.publisher_changes is not None:
            self.write(self.seed, "pipeline/publisher_install.py", FAKE_PUBLISHER.replace("@N@", str(self.publisher_changes)))
        self.release("v1.0.0")
        self.git(self.tmp, "clone", "-q", self.origin, self.live)
        self.git(self.live, "checkout", "-q", "--detach", "v1.0.0")
        self.write(self.seed, "app.txt", "two\n")
        self.release("v1.1.0")  # the live checkout has not fetched this one
        self.attempts = os.path.join(self.tmp, "evidence", "tree", "attempts")
        self.cfg = live_sync.Config(slug=SLUG, live=self.live, remote="origin", release_branch="main",
                                    work=os.path.join(self.tmp, "work"), attempts=self.attempts,
                                    evidence_root=os.path.join(self.tmp, "evidence"))
        os.environ["LS_LOG"] = self.log
        self.addCleanup(os.environ.pop, "LS_LOG", None)

    def git(self, cwd, *args):
        return subprocess.run(["git", *args], cwd=cwd, env=git_env(), check=True, capture_output=True,
                              text=True).stdout.strip()

    def write(self, root, relative, text):
        path = os.path.join(root, relative)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        if relative.endswith(".sh"):
            os.chmod(path, 0o755)

    def release(self, tag, message=None):
        self.git(self.seed, "add", "-A")
        self.git(self.seed, "commit", "-q", "--allow-empty", "-m", message or "chore(release): " + tag)
        self.git(self.seed, "tag", tag)
        self.git(self.seed, "push", "-q", "origin", "main", tag)

    def sync(self, tag="v1.1.0", wait=0, **changes):
        """live_sync.sync with the printed lines; the run lock must be free afterwards, whatever happened."""
        cfg = self.cfg._replace(**changes) if changes else self.cfg
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = live_sync.sync(cfg, tag, wait=wait)
        with release_cli.run_lock(cfg.work, SLUG):
            pass  # raises LockError when the sync left the lock held
        return code, out.getvalue()

    def head(self):
        return self.git(self.live, "describe", "--tags", "--always")

    def notices(self):
        found = []
        for folder in sorted(os.listdir(self.attempts)) if os.path.isdir(self.attempts) else []:
            path = os.path.join(self.attempts, folder, "notice.txt")
            if os.path.exists(path):
                with open(path, encoding="utf-8") as handle:
                    found.append((folder, handle.read()))
        return found

    def logged(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log, encoding="utf-8") as handle:
            return handle.read().splitlines()

    def only_notice(self):
        found = self.notices()
        self.assertEqual(len(found), 1, found)
        return found[0][1]


class MoveTest(Fixture):
    def test_a_clean_checkout_moves_to_the_tag_then_installs_in_order(self):
        code, out = self.sync()
        self.assertEqual((code, self.head()), (0, "v1.1.0"), out)
        self.assertEqual(self.logged(), ["install.sh at v1.1.0", "factory.sh software install --force at v1.1.0"])
        self.assertEqual(self.notices(), [])
        folder = [n for n in os.listdir(self.attempts) if n.endswith("-release-sync-v1.1.0")]
        self.assertEqual(len(folder), 1)
        with open(os.path.join(self.attempts, folder[0], "sync.out"), encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        self.assertTrue(all(line[:4].isdigit() and "Z " in line for line in lines), lines)  # a time on each line
        self.assertTrue(any("install.sh" in line for line in lines))

    def test_a_non_conflicting_edit_is_carried_and_no_stash_exists(self):
        self.write(self.live, "other.txt", "mine\n")
        code, out = self.sync()
        self.assertEqual((code, self.head()), (0, "v1.1.0"), out)
        with open(os.path.join(self.live, "other.txt"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "mine\n")
        self.assertEqual(self.git(self.live, "stash", "list"), "")
        self.assertEqual(subprocess.run(["git", "rev-parse", "-q", "--verify", "refs/stash"], cwd=self.live,
                                        env=git_env(), capture_output=True).returncode, 1)

    def test_a_conflicting_edit_refuses_with_the_checkout_unchanged_and_names_the_file(self):
        self.write(self.live, "app.txt", "mine\n")
        code, out = self.sync()
        self.assertEqual((code, self.head()), (2, "v1.0.0"), out)
        self.assertIn("app.txt", self.only_notice())
        with open(os.path.join(self.live, "app.txt"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "mine\n")
        self.assertEqual(self.logged(), [])  # no install ran
        self.assertEqual(self.git(self.live, "stash", "list"), "")

    def test_already_at_the_tag_says_so_and_changes_nothing(self):
        self.assertEqual(self.sync("v1.0.0")[0], 0)
        code, out = self.sync("v1.0.0")
        self.assertEqual((code, out.strip().splitlines()[-1]), (0, "live checkout: at v1.0.0"))
        self.assertEqual(self.logged(), [])

    def test_a_success_clears_the_notice_of_an_earlier_failure(self):
        self.write(self.live, "app.txt", "mine\n")
        self.assertEqual(self.sync()[0], 2)
        self.git(self.live, "checkout", "--", "app.txt")
        self.assertEqual(self.sync()[0], 0)
        self.assertEqual(self.notices(), [])


class PublisherTest(Fixture):
    publisher_changes = 2

    def env(self, name):
        os.environ[name] = "1"
        self.addCleanup(os.environ.pop, name, None)

    def test_a_listed_change_runs_the_dry_run_then_go_after_both_installs_from_the_live_checkout(self):
        code, out = self.sync()
        commit = self.git(self.live, "rev-parse", "HEAD")
        self.assertEqual((code, self.head(), self.notices()), (0, "v1.1.0", []), out)
        args = "--release v1.1.0 --commit " + commit
        self.assertEqual(self.logged(), [
            "install.sh at v1.1.0", "factory.sh software install --force at v1.1.0",
            "publisher_install %s at v1.1.0 isolated=1" % args,
            "publisher_install %s --go at v1.1.0 isolated=1" % args])

    def test_local_edits_stop_the_publisher_step_with_a_notice_and_touch_nothing(self):
        self.write(self.live, "other.txt", "mine\n")  # git can carry it, so the checkout still moves
        code, out = self.sync()
        self.assertEqual((code, self.head()), (2, "v1.1.0"), out)
        notice = self.only_notice()
        for word in ("local edits", "pull request", "other.txt", "not installed"):
            self.assertIn(word, notice)
        self.assertEqual([entry.split(" ")[0] for entry in self.logged()], ["install.sh", "factory.sh"])
        with open(os.path.join(self.live, "other.txt"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "mine\n")
        self.assertEqual(self.git(self.live, "stash", "list"), "")

    def test_an_untracked_file_is_a_local_edit(self):
        self.write(self.live, "new.txt", "mine\n")
        code, out = self.sync()
        self.assertEqual(code, 2, out)
        self.assertIn("local edits", self.only_notice())
        self.assertEqual(len(self.logged()), 2)

    def test_a_failing_dry_run_writes_the_notice_and_never_goes(self):
        self.env("LS_DRY_EXIT")
        os.environ["LS_DRY_EXIT"] = "1"
        code, out = self.sync()
        self.assertEqual((code, self.head()), (2, "v1.1.0"), out)
        for word in ("moved", "publisher_install.py", "exit 1", "--go"):
            self.assertIn(word, self.only_notice())
        self.assertEqual(len([e for e in self.logged() if "--go" in e and "publisher" in e]), 0)

    def test_a_failing_go_writes_the_notice_and_keeps_the_lock_free(self):
        os.environ["LS_GO_EXIT"] = "4"
        self.addCleanup(os.environ.pop, "LS_GO_EXIT", None)
        code, out = self.sync()  # sync() fails when the lock is left held
        self.assertEqual(code, 2, out)
        self.assertIn("exit 4", self.only_notice())


class NothingChangedTest(Fixture):
    publisher_changes = 0

    def test_a_dry_run_that_lists_nothing_installs_nothing(self):
        code, out = self.sync()
        self.assertEqual((code, self.notices()), (0, []), out)
        self.assertEqual([entry.split(" ")[0] for entry in self.logged()],
                         ["install.sh", "factory.sh", "publisher_install"])
        self.assertNotIn("--go", self.logged()[-1])


class RefusalTest(Fixture):
    def refused(self, code, out, *words):
        self.assertEqual(code, 2, out)
        notice = self.only_notice()
        for word in words:
            self.assertIn(word, notice)
        self.assertEqual(self.logged(), [])
        self.assertEqual(self.head(), "v1.0.0")

    def test_a_folder_that_is_not_a_git_checkout_is_refused(self):
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(plain)
        code, out = self.sync(live=plain)
        self.assertEqual(code, 2, out)
        self.assertIn("not a git checkout", self.only_notice())

    def test_a_linked_worktree_is_refused(self):
        linked = os.path.join(self.tmp, "linked")
        self.git(self.live, "worktree", "add", "-q", "--detach", linked)
        code, out = self.sync(live=linked)
        self.assertEqual(code, 2, out)
        self.assertIn("linked worktree", self.only_notice())

    def worktree_of(self, name, bare):
        """A worktree NAME at v1.0.0 of a clone of the origin, bare or not. A bare clone gets the fetch rule of the
        real bare repository: alone it makes no refs/remotes/origin/main, and without that ref the sync stops at
        the tag check."""
        clone = os.path.join(self.tmp, "clone.git" if bare else "clone")
        self.git(self.tmp, "clone", "-q", *(["--bare"] if bare else []), self.origin, clone)
        if bare:
            self.git(clone, "config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*")
            self.git(clone, "fetch", "-q", "origin")
        worktree = os.path.join(clone, name)
        self.git(clone, "worktree", "add", "-q", "--detach", worktree, "v1.0.0")
        return worktree

    def test_the_live_worktree_of_a_bare_repository_moves_to_the_tag(self):
        live = self.worktree_of("live", bare=True)
        code, out = self.sync(live=live)
        self.assertEqual((code, self.git(live, "describe", "--tags", "--always"), self.logged(), self.notices()), (
            0, "v1.1.0", ["install.sh at v1.1.0", "factory.sh software install --force at v1.1.0"], []), out)

    def test_a_worktree_of_the_bare_repository_that_is_not_named_live_is_refused(self):
        feature = self.worktree_of("wt-feature", bare=True)
        code, out = self.sync(live=feature)
        self.refused(code, out, "linked worktree")
        self.assertEqual(self.git(feature, "describe", "--tags", "--always"), "v1.0.0")

    def test_a_worktree_named_live_of_a_repository_that_is_not_bare_is_refused(self):
        live = self.worktree_of("live", bare=False)
        code, out = self.sync(live=live)
        self.refused(code, out, "linked worktree")
        self.assertEqual(self.git(live, "describe", "--tags", "--always"), "v1.0.0")

    def test_an_origin_of_another_project_is_refused(self):
        self.git(self.live, "remote", "set-url", "origin", os.path.join(self.tmp, "other", "thing.git"))
        code, out = self.sync()
        self.refused(code, out, "other/thing", SLUG)

    def test_a_tag_that_is_not_a_release_tag_is_refused(self):
        code, out = self.sync("v1.2.3;x")
        self.refused(code, out, "does not match")
        self.assertTrue(all(";" not in name for name in os.listdir(self.attempts)))

    def test_a_tag_that_is_not_on_the_release_branch_is_refused(self):
        self.git(self.seed, "checkout", "-q", "-b", "side")
        self.git(self.seed, "commit", "-q", "--allow-empty", "-m", "side work")
        self.git(self.seed, "tag", "v9.9.9")
        self.git(self.seed, "push", "-q", "origin", "side", "v9.9.9")
        code, out = self.sync("v9.9.9")
        self.refused(code, out, "not on main")

    def test_a_tag_that_does_not_exist_is_refused(self):
        code, out = self.sync("v7.7.7")
        self.refused(code, out, "v7.7.7")

    def test_a_live_checkout_inside_the_evidence_root_is_refused(self):
        inside = os.path.join(self.tmp, "evidence", "live")
        shutil.copytree(self.live, inside, symlinks=True)
        code, out = self.sync(live=inside)
        self.assertEqual(code, 2, out)
        self.assertIn("evidence", self.only_notice())

    def test_a_failed_fetch_writes_the_notice_and_leaves_the_checkout_unchanged(self):
        self.git(self.live, "remote", "set-url", "origin", os.path.join(self.tmp, "gone", "example", "project"))
        code, out = self.sync()
        self.refused(code, out, "fetch")


class InstallTest(Fixture):
    def test_an_install_failure_writes_the_notice_with_the_previous_tag_and_both_commands(self):
        os.environ["LS_FAIL"] = "1"
        self.addCleanup(os.environ.pop, "LS_FAIL", None)
        self.git(self.seed, "checkout", "-q", "main")
        self.write(self.seed, "pipeline/install.sh", INSTALL % '[[ -z ${LS_FAIL:-} ]] || exit 3\n')
        self.release("v1.2.0")
        code, out = self.sync("v1.2.0")
        self.assertEqual((code, self.head()), (2, "v1.2.0"), out)  # moved; no rollback
        notice = self.only_notice()
        for word in ("moved", "v1.0.0", "v1.2.0", "pipeline/install.sh", "factory.sh software install --force",
                     "exit 3"):
            self.assertIn(word, notice)
        self.assertEqual(self.logged(), ["install.sh at v1.2.0"])  # the second command never ran after the first failed

    def test_an_install_script_missing_at_the_tag_writes_the_notice(self):
        self.git(self.seed, "rm", "-q", "pipeline/install.sh")
        self.release("v1.2.0")
        code, out = self.sync("v1.2.0")
        self.assertEqual((code, self.head(), self.logged()), (2, "v1.2.0", []), out)
        self.assertIn("install.sh", self.only_notice())

    def test_a_failing_factory_install_writes_the_notice(self):
        self.git(self.seed, "checkout", "-q", "main")
        self.write(self.seed, "pipeline/factory.sh", FACTORY % "exit 5\n")
        self.release("v1.2.0")
        code, out = self.sync("v1.2.0")
        self.assertEqual((code, self.head()), (2, "v1.2.0"), out)
        self.assertIn("exit 5", self.only_notice())

def fake_proc(root, pid, argv):
    os.makedirs(os.path.join(root, str(pid)))
    with open(os.path.join(root, str(pid), "cmdline"), "wb") as handle:
        handle.write(b"".join(item.encode() + b"\0" for item in argv))


class HookTest(Fixture):
    def test_a_moved_checkout_is_never_reported_unchanged(self):
        hook = os.path.join(self.live, ".git", "hooks", "post-checkout")
        with open(hook, "w") as handle:
            handle.write("#!/bin/sh\nexit 1\n")
        os.chmod(hook, 0o755)
        code, out = self.sync("v1.1.0")
        self.assertEqual((code, self.head()), (0, "v1.1.0"), out)  # moved, so it goes on to the install
        self.assertIn("git exited 1 after moving", out)
        self.assertNotIn("unchanged", out)
        self.assertEqual(len(self.logged()), 2)


class DeferTest(Fixture):
    def test_a_delivery_script_of_the_project_defers_and_a_stray_copy_does_not(self):
        children = []
        for folder in (os.path.join(self.live, "pipeline"), os.path.join(self.tmp, "stray")):
            self.write(folder, "ship.sh", "#!/bin/bash\nsleep 30\n")
            children.append(subprocess.Popen(["bash", os.path.join(folder, "ship.sh")], env=git_env(),
                                             start_new_session=True))
            self.addCleanup(children[-1].wait)
            self.addCleanup(os.killpg, children[-1].pid, signal.SIGKILL)
        live_sync.PROC = "/proc"
        code, out = self.sync()
        self.assertEqual((code, self.head()), (0, "v1.0.0"), out)
        self.assertIn("sync pending", self.only_notice())
        self.assertEqual(self.logged(), [])
        children[0].kill()
        children[0].wait()
        code, out = self.sync()
        self.assertEqual((code, self.head()), (0, "v1.1.0"), out)

    def test_every_delivery_script_the_plan_names_is_seen_running(self):
        for name in ("ship.sh", "attest.sh", "wait-merge.sh", "precheck.sh", "rebase-confirm.sh", "pi-review.sh"):
            proc = os.path.join(self.tmp, "proc-" + name)
            fake_proc(proc, 7, ["bash", "/links/" + name, "wt"])
            self.assertFalse(live_sync.delivery_running(proc, own=[self.live]), name)
            shutil.rmtree(proc)
            fake_proc(proc, 7, ["bash", os.path.join(self.live, "pipeline", name), "wt"])
            self.assertTrue(live_sync.delivery_running(proc, own=[self.live]), name)

    def test_a_held_release_lock_defers_with_a_pending_notice(self):
        with release_cli.run_lock(self.cfg.work, SLUG):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = live_sync.sync(self.cfg, "v1.1.0", wait=0)
        self.assertEqual((code, self.head()), (0, "v1.0.0"), out.getvalue())
        self.assertIn("sync pending", self.only_notice())

    def test_a_delivery_that_ends_during_the_wait_lets_the_sync_go_on(self):
        fake_proc(live_sync.PROC, 21, ["bash", os.path.join(self.live, "pipeline", "wait-merge.sh"), "wt"])
        fake_proc(live_sync.PROC, 22, ["bash", "/stray/ship.sh", "wt"])
        timer = threading.Timer(1.5, shutil.rmtree, [os.path.join(live_sync.PROC, "21")])
        timer.start()
        self.addCleanup(timer.cancel)
        code, out = self.sync(wait=5)
        self.assertEqual((code, self.head()), (0, "v1.1.0"), out)

    def test_proc_command_lines_are_read_as_nul_separated_arguments(self):
        proc, own = os.path.join(self.tmp, "proc"), [self.tmp]
        fake_proc(proc, 11, ["bash", os.path.join(self.tmp, "my dir", "ship.sh"), "arg\nwith newline"])
        self.assertTrue(live_sync.delivery_running(proc, own=own))
        shutil.rmtree(proc)
        fake_proc(proc, 12, ["vim", "notes ship.sh"])  # a file name with a space is not the script
        fake_proc(proc, 13, ["bash", "-c", "echo\nattest.sh"])  # nor is a word inside an argument
        fake_proc(proc, 14, ["python3", "other.py", "wait-merge.sh"])
        fake_proc(proc, 16, ["bash", "/var/tmp/my dir/ship.sh", "arg\nwith newline"])  # a stray copy
        self.assertFalse(live_sync.delivery_running(proc, own=own))
        fake_proc(proc, 15, [os.path.join(self.tmp, "attest.sh"), "wt"])
        self.assertTrue(live_sync.delivery_running(proc, own=own))

    def test_the_default_folders_are_this_projects_and_every_script_counts_when_git_cannot_say(self):
        proc = os.path.join(self.tmp, "proc")
        fake_proc(proc, 11, ["bash", os.path.join(self.tmp, "ship.sh")])
        self.assertFalse(live_sync.delivery_running(proc))
        fake_proc(proc, 12, ["bash", os.path.join(HERE, "ship.sh")])
        self.assertTrue(live_sync.delivery_running(proc))
        shutil.rmtree(os.path.join(proc, "12"))
        with unittest.mock.patch.object(live_sync, "project_folders", return_value=None):
            self.assertTrue(live_sync.delivery_running(proc))

    def test_a_script_is_the_projects_by_its_real_path_and_its_working_folder(self):
        proc, own = os.path.join(self.tmp, "proc"), [self.live]
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        for name, target in (("in", self.live), ("out", outside), ("near", self.live + "-near")):
            os.makedirs(target, exist_ok=True)
            os.makedirs(os.path.join(self.tmp, "links", name))
            os.symlink(os.path.join(target, "ship.sh"), os.path.join(self.tmp, "links", name, "ship.sh"))
        for name, counts in (("in", True), ("out", False), ("near", False)):  # a shared name prefix is no folder
            shutil.rmtree(proc, ignore_errors=True)
            fake_proc(proc, 7, ["bash", os.path.join(self.tmp, "links", name, "ship.sh")])
            self.assertEqual(live_sync.delivery_running(proc, own=own), counts, name)
        for argv, folder, counts in ((["bash", "ship.sh"], self.live, True), (["bash", "ship.sh"], outside, False),
                                     (["bash", "../../outside/ship.sh"], os.path.join(self.live, ".git"), False),
                                     (["bash", "../pipeline/ship.sh"], os.path.join(self.live, ".git"), True),
                                     (["bash", "ship.sh"], None, True)):  # no working folder to read: it counts
            shutil.rmtree(proc, ignore_errors=True)
            fake_proc(proc, 8, argv)
            if folder:
                os.symlink(folder, os.path.join(proc, "8", "cwd"))
            self.assertEqual(live_sync.delivery_running(proc, own=own), counts, (argv, folder))

    def test_the_project_folders_are_its_worktrees_and_none_when_git_cannot_say(self):
        self.assertIsNone(live_sync.project_folders(self.origin))  # a bare repository with no worktree
        norepo = os.path.join(self.tmp, "norepo")  # a gitfile to nowhere: git stops there, whatever folder holds this
        os.makedirs(norepo)
        self.write(norepo, ".git", "gitdir: " + os.path.join(self.tmp, "nowhere") + "\n")
        self.assertIsNone(live_sync.project_folders(norepo))
        self.assertIsNone(live_sync.project_folders(os.path.join(self.tmp, "missing")))
        linked = os.path.join(self.tmp, "linked")
        self.git(self.live, "worktree", "add", "-q", "--detach", linked, "v1.0.0")
        self.assertEqual(live_sync.project_folders(self.live), [self.live, linked])
        self.assertEqual(live_sync.project_folders(linked), [self.live, linked])
        held = os.path.join(self.tmp, "held")
        self.git(self.origin, "worktree", "add", "-q", "--detach", held, "v1.0.0")
        self.assertEqual(live_sync.project_folders(self.origin), [held])  # the bare folder is left out

class OffTest(Fixture):
    def test_an_empty_live_checkout_is_a_no_op(self):
        code, out = self.sync(live="")
        self.assertEqual((code, out.strip()), (0, "live sync: off"))
        self.assertFalse(os.path.exists(self.attempts))
        self.assertEqual(self.head(), "v1.0.0")


class SignalTest(Fixture):
    install_tail = 'echo "install.sh started" >> "$LS_LOG"\nsleep 60\n'

    def start(self, **env):
        code = ("import json,sys,live_sync\n"
                "live_sync.PROC = sys.argv[3]\n"
                "cfg = live_sync.Config(**json.loads(sys.argv[1]))\n"
                "sys.exit(live_sync.sync(cfg, 'v1.1.0', wait=int(sys.argv[2])))\n")
        child = subprocess.Popen([sys.executable, "-B", "-c", code, json.dumps(self.cfg._asdict()), env.pop("wait", "0"),
                                  live_sync.PROC],
                                 cwd=HERE, env=dict(git_env(), LS_LOG=self.log, **env), stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True)
        self.addCleanup(child.kill)
        self.addCleanup(child.wait)
        self.addCleanup(child.stdout.close)
        self.addCleanup(child.stderr.close)
        return child

    def test_sigterm_during_the_install_writes_the_notice_and_frees_the_lock(self):
        child = self.start()
        deadline = time.time() + 20
        while "install.sh started" not in self.logged() and time.time() < deadline:
            time.sleep(0.05)
        self.assertIn("install.sh started", self.logged())
        child.send_signal(signal.SIGTERM)
        self.assertEqual(child.wait(timeout=20), 2, child.stderr.read())
        self.assertEqual(self.head(), "v1.1.0")  # moved, and the notice says the install was cut short
        self.assertIn("interrupted", self.only_notice())
        with release_cli.run_lock(self.cfg.work, SLUG):
            pass


class ReportTest(Fixture):
    def test_the_report_says_where_the_live_checkout_stands_against_the_latest_tag(self):
        self.git(self.live, "fetch", "-q", "--tags", "origin")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            live_sync.report(self.cfg)
        self.assertEqual(out.getvalue().splitlines()[0], "live checkout: v1.0.0 (latest v1.1.0)")
        self.assertEqual(self.head(), "v1.0.0")  # reading moves nothing

    def test_the_report_is_off_when_no_live_checkout_is_set(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            live_sync.report(self.cfg._replace(live=""))
        self.assertEqual(out.getvalue().strip(), "live sync: off")

    def test_the_report_shows_only_the_newest_notice(self):
        for day, text in (("2026-12-01", "old one"), ("2026-12-05", "new one")):
            folder = os.path.join(self.attempts, day + "-release-sync-v1.0.0")
            os.makedirs(folder)
            with open(os.path.join(folder, "notice.txt"), "w", encoding="utf-8") as handle:
                handle.write("release sync: %s\n" % text)
        os.utime(os.path.join(self.attempts, "2026-12-01-release-sync-v1.0.0", "notice.txt"), (1, 1))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            live_sync.report(self.cfg)
        self.assertIn("new one", out.getvalue())
        self.assertNotIn("old one", out.getvalue())


class IntegrationTest(Fixture):
    """`--integration`: the live checkout at the tip of the integration branch for a test. The spec's branch is `trunk`,
    so a hard-coded `next` cannot pass. One case calls live_sync.main, with the profile load and sync stubbed: no
    case reads a profile or moves a checkout outside its own temp folder."""
    publisher_changes = 2  # the fake publisher lists a changed file, so a publisher step that runs leaves a log line
    MISSING = ("release sync: refused: the integration branch trunk is not on origin; "
               "the live checkout is unchanged")  # the tool's own sentence when the branch is not on the origin

    def setUp(self):
        """One commit on `trunk` past v1.1.0, not pushed: option() pushes it unless the case says not to."""
        super().setUp()
        self.git(self.seed, "checkout", "-q", "-b", "trunk")
        self.write(self.seed, "app.txt", "three\n")
        self.git(self.seed, "add", "-A")
        self.git(self.seed, "commit", "-q", "-m", "feat: work on the integration branch")
        self.tip = self.git(self.seed, "rev-parse", "trunk")

    def options(self):
        """Every option of live_sync.parser() but the help option (-h, --help) and --worktree (factory.sh passes
        --worktree itself)."""
        return {option for action in live_sync.parser()._actions for option in action.option_strings} - {"-h", "--help",
                "--worktree"}

    def option(self, pushed=True, **changes):
        """live_sync.sync with the option, on a config whose integration branch is `trunk` and any other field
        changed: (exit code, the printed lines). It asserts first that the parser offers --integration, so the base
        fails by assertion and not by a TypeError, and only then builds the `trunk` config, which the base's Config
        refuses."""
        self.assertIn("--integration", self.options())
        if pushed:
            self.git(self.seed, "push", "-q", "origin", "trunk")
        cfg = self.cfg._replace(integration="trunk", **changes)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = live_sync.sync(cfg, None, wait=0, integration=True)
        with release_cli.run_lock(cfg.work, SLUG):
            pass  # raises LockError when the sync left the lock held
        return code, out.getvalue()

    def test_the_integration_option_moves_the_live_checkout_to_the_branch_tip_and_installs(self):
        """Fails when the checkout stops short of the tip, when an install does not run there, or when the publisher
        step runs or stops with exit 2."""
        code, out = self.option()
        self.assertEqual((code, self.git(self.live, "rev-parse", "HEAD"), self.notices()), (0, self.tip, []), out)
        self.assertEqual(len(self.logged()), 2, self.logged())
        for entry, script in zip(self.logged(), ("install.sh", "factory.sh software install --force")):
            self.assertRegex(entry, r"\A%s at v1\.1\.0-1-g[0-9a-f]+\Z" % script)  # git describe one commit past the tag
        self.assertRegex(out, r"(?m)^publisher: .*pin stays on the last release")
        folder = [n for n in os.listdir(self.attempts) if n.endswith("-release-sync-integration")]
        self.assertEqual(len(folder), 1, os.listdir(self.attempts))

    def test_an_origin_without_the_integration_branch_is_refused_with_the_checkout_unchanged(self):
        """Fails when the refusal goes: on a ref that is not there the checkout would move or an install would run."""
        code, out = self.option(pushed=False)
        self.assertEqual((code, self.head(), self.logged()), (2, "v1.0.0", []), out)
        self.assertIn("trunk", self.only_notice())

    def test_after_the_option_the_plain_command_returns_the_checkout_to_the_latest_tag_and_runs_the_publisher(self):
        """Fails when the return needs a tag, or when the publisher step stays skipped for a tag."""
        self.assertEqual(self.option()[0], 0)
        self.assertNotEqual(self.head(), "v1.1.0")
        code, out = self.sync(None)
        self.assertEqual((code, self.head(), self.notices()), (0, "v1.1.0", []), out)
        self.assertEqual([entry.split(" ")[0] for entry in self.logged()][2:],
                         ["install.sh", "factory.sh", "publisher_install", "publisher_install"])
        self.assertIn("--release v1.1.0 --commit", self.logged()[-2])

    def test_from_profile_passes_the_profile_s_integration_branch_and_not_the_default(self):
        """Fails when from_profile drops the field: the config would hold the default, the empty string. It takes a
        plain dict, so no profile is loaded; a branch git cannot name is refused as the release branch is."""
        self.assertIn("--integration", self.options())
        loaded = {"repository": {"slug": SLUG, "remote": "origin", "release_branch": "main",
                                 "integration_branch": "trunk"},
                  "release": {"live_checkout": self.live}, "paths": {"work": self.cfg.work},
                  "evidence": {"root": self.cfg.evidence_root, "tree": "tree", "attempts": "attempts"}}
        self.assertEqual(live_sync.from_profile(loaded).integration, "trunk")
        loaded["repository"]["integration_branch"] = "-next"  # would read as an option
        with self.assertRaises(live_sync.due.Cannot):
            live_sync.from_profile(loaded)

    def test_a_tag_with_the_integration_option_is_a_usage_error(self):
        """Calls live_sync.parser().parse_args and nothing else. It asserts argparse's own message, so the base
        (unrecognized arguments) is red; it fails when both options are taken together."""
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as stopped:
            live_sync.parser().parse_args(["--tag", "v1.1.0", "--integration"])
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("argument --integration: not allowed with argument --tag", err.getvalue())

    def test_every_option_is_in_the_usage_line_and_in_the_stage_page_s_usage_text(self):
        """Fails when an option of the parser is missing from the usage line of pipeline/factory.sh or from the
        release-sync usage text of the Check paragraph of stages/07-release.md, read across its line wrap; red at
        the base, whose usage line names neither --wait nor --report."""
        with open(os.path.join(HERE, "factory.sh"), encoding="utf-8") as handle:
            usage = next(text for text in handle if text.startswith("#   release-sync "))
        with open(os.path.join(HERE, os.pardir, "stages", "07-release.md"), encoding="utf-8") as handle:
            check = handle.read().split("## Check\n", 1)[1]
        page = check.split("`factory software release-sync", 1)[1].split("`", 1)[0]
        for option in sorted(self.options()):
            self.assertIn(option, usage, "pipeline/factory.sh's release-sync line does not name %s" % option)
            self.assertIn(option, page, "stages/07-release.md's Check paragraph does not name %s" % option)

    def test_a_missing_integration_branch_is_refused_in_the_tool_s_own_words(self):
        """Fails when the refusal's own sentence goes: the shared path would then refuse in git's words, and with
        that path cut too, both installs would run at the old tag. The sentence is asserted first, on whatever
        notices exist, so the case fails on it in both breaks."""
        self.option(pushed=False)
        self.assertIn(self.MISSING + "\n", "".join(text for _, text in self.notices()))
        self.assertEqual(len(self.notices()), 1)
        self.assertEqual((self.head(), self.logged()), ("v1.0.0", []))

    def test_main_hands_the_option_to_the_sync_and_nothing_else(self):
        """Calls the real main with the profile load and sync stubbed: no profile is read and no checkout moves.
        Fails when main drops args.integration, so the option gets the default, False, or hands a tag or the
        option to the wrong command."""
        self.assertIn("--integration", self.options())
        calls = []

        def load(worktree):
            return {"repository": {"slug": SLUG, "remote": "origin", "release_branch": "main",
                                   "integration_branch": "trunk"},
                    "release": {"live_checkout": self.live}, "paths": {"work": self.cfg.work},
                    "evidence": {"root": self.cfg.evidence_root, "tree": "tree", "attempts": "attempts"}}

        def sync(cfg, tag=None, wait=live_sync.WAIT, integration=False):
            calls.append((cfg.integration, tag, integration))
            return 0

        self.addCleanup(setattr, live_sync.profile, "load", live_sync.profile.load)
        self.addCleanup(setattr, live_sync, "sync", live_sync.sync)
        live_sync.profile.load, live_sync.sync = load, sync
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual([live_sync.main(argv) for argv in (["--integration"], [])], [0, 0])
        self.assertEqual(calls, [("trunk", None, True), ("trunk", None, False)])

    def test_the_report_shows_the_option_s_refusal_under_the_option_s_own_folder(self):
        """Fails when the report cannot find the option's log folder, so a refusal of the option would not reach
        the status lines, or when it shows another line of that notice."""
        self.option(pushed=False)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            live_sync.report(self.cfg)
        lines = out.getvalue().splitlines()
        self.assertRegex(lines[1], r"\Arelease notice \(.*-release-sync-integration\):\Z")
        self.assertEqual(lines[2], "  " + self.MISSING)

    def test_the_report_names_an_untagged_checkout_and_the_latest_tag(self):
        """Fails when the report cannot describe a checkout on the branch tip, or when reading it moves
        something."""
        self.assertEqual(self.option()[0], 0)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            live_sync.report(self.cfg)
        self.assertRegex(out.getvalue().splitlines()[0],
                         r"\Alive checkout: [0-9a-f]+, no tag \(latest v1\.1\.0\)\Z")
        self.assertEqual(self.git(self.live, "rev-parse", "HEAD"), self.tip)

    def test_a_local_edit_git_can_carry_is_kept_and_does_not_stop_the_option(self):
        """Fails when the option stops on a local edit, as a tag's sync does at its publisher step (exit 2), or
        when the edit is lost or stashed: the option has no publisher step, so both installs run and the exit
        is 0."""
        self.write(self.live, "other.txt", "mine\n")
        code, out = self.option()
        self.assertEqual((code, self.git(self.live, "rev-parse", "HEAD"), self.notices()), (0, self.tip, []), out)
        with open(os.path.join(self.live, "other.txt"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "mine\n")
        self.assertEqual([entry.split(" ")[0] for entry in self.logged()], ["install.sh", "factory.sh"])
        self.assertEqual(self.git(self.live, "stash", "list"), "")

    def test_a_failing_install_at_the_tip_writes_the_notice_with_the_old_tag_and_both_commands(self):
        """Fails when a failed install on the branch tip leaves no notice, or one without the way back: the
        previous tag and both commands. The checkout stays at the tip and the publisher is not reached."""
        os.environ["LS_FAIL"] = "1"
        self.addCleanup(os.environ.pop, "LS_FAIL", None)
        self.write(self.seed, "pipeline/install.sh", INSTALL % '[[ -z ${LS_FAIL:-} ]] || exit 3\n')
        self.git(self.seed, "commit", "-q", "-am", "fix: an install that fails on the branch")
        code, out = self.option()
        tip = self.git(self.seed, "rev-parse", "trunk")
        self.assertEqual((code, self.git(self.live, "rev-parse", "HEAD")), (2, tip), out)
        for word in ("moved from v1.0.0 to trunk", "previous tag: v1.0.0",
                     "pipeline/install.sh; then pipeline/factory.sh software install --force", "exit 3",
                     "nothing was rolled back"):
            self.assertIn(word, self.only_notice())
        self.assertEqual([entry.split(" ")[0] for entry in self.logged()], ["install.sh"])

    def test_the_option_takes_no_value(self):
        """Fails when the option takes a value: a branch named on the command line would move the live checkout
        to unreviewed work (the plan's choice 1)."""
        self.assertIn("--integration", self.options())
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as stopped:
            live_sync.parser().parse_args(["--integration", "side"])
        self.assertEqual(stopped.exception.code, 2)
        self.assertRegex(err.getvalue(), r"unrecognized arguments: side\s*$")

    def test_the_tool_s_usage_line_names_the_option_as_the_other_choice(self):
        """Fails when the module docstring's usage line drops the option or the either-or, so that --help would
        disagree with the parser."""
        self.assertIn("[--tag vX.Y.Z | --integration]", live_sync.__doc__.splitlines()[2])

    def test_the_stage_page_gives_the_option_to_the_owner(self):
        """Fails when step 6 of stages/07-release.md stops naming the option as the owner's act, or stops saying
        that an agent runs it only on the owner's word (the plan's choice 7)."""
        with open(os.path.join(HERE, os.pardir, "stages", "07-release.md"), encoding="utf-8") as handle:
            text = " ".join(handle.read().split())
        self.assertIn("By the owner's word only, `factory software release-sync --integration` moves the checkout",
                      text)
        self.assertIn("An agent runs it only when the owner asks.", text)


if __name__ == "__main__":
    unittest.main()
