"""The signer proves a clean rebase with git, or names the fact that fails (`attest.reviewed_head`): the spec builds
its own repository, changes into it as attest.sh does and back after, and imports the signer through the fixture."""
import collections
import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

import test_attest_plan_approval as spec  # noqa: E402  (the signer fixture; skips this spec without trusted-src)
import attest  # noqa: E402

Rebase = collections.namedtuple("Rebase", "reviewed_parent reviewed base head")
DELIVERY, OTHER, TEXT, ENTRY = "delivery.txt", "other.txt", "1\n2\n3\n4\n5\n6\n7\n", "queue-entry.json"
RAW = ("diff", "--raw", "-z", "--no-renames", "--no-abbrev")  # git's plain raw diff: no submodule option
ENV = spec.git_env(tempfile.gettempdir())  # hermetic: no config, hook or signing of this workstation


def git(repo, *args, stdin=None):
    """Plain git in the repository (replace refs and its settings on): its stdout bytes, or git's line when it fails."""
    done = subprocess.run(["git", "-C", repo, *spec.COMMITTER, *args], env=ENV, input=stdin, capture_output=True)
    assert not done.returncode, done.stderr.decode("utf-8", "replace").strip()
    return done.stdout


def commit(repo, holds, parents, message):
    """A commit holding what HOLDS holds (a commit's or a tree's id) on PARENTS: commit-tree, no working tree."""
    tree_id = git(repo, "rev-parse", holds + "^{tree}").decode().strip()
    return git(repo, "commit-tree", tree_id, *[f for p in parents for f in ("-p", p)], "-m", message).decode().strip()


def rebase_graph(directory, base_touches_delivery=False):
    """A repository in DIRECTORY: the reviewed parent, the reviewed head (the delivery file), a moved base (another
    file, or another hunk of the delivery file with the flag) and the rebased head; the working tree is left at it."""
    def edit(name, text, message):  # one file's new text, committed on the checked-out branch
        spec.write(os.path.join(directory, name), text)
        git(directory, "add", "-f", ".")
        git(directory, "commit", "-q", "-m", message)
        return git(directory, "rev-parse", "HEAD").decode().strip()

    git(directory, "init", "-q")
    parent = edit(DELIVERY, TEXT, "the reviewed parent")
    reviewed = edit(DELIVERY, TEXT + "8\n", "the reviewed head")
    git(directory, "checkout", "-q", "-b", "moved", parent)
    base = edit(DELIVERY, "one\n2\n3\n4\n5\n6\n7\n", "the base moved") if base_touches_delivery else edit(
        OTHER, "base\n", "the base moved")
    git(directory, "cherry-pick", reviewed)
    return Rebase(parent, reviewed, base, git(directory, "rev-parse", "HEAD").decode().strip())


class RebaseReproofTest(unittest.TestCase):
    def setUp(self):
        """The oracle's graph in a temporary repository, changed into as attest.sh changes into its worktree."""
        self.temp, self.here = tempfile.TemporaryDirectory(), os.getcwd()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(os.chdir, self.here)
        self.folder = self.temp.name
        os.chdir(self.folder)
        self.graph = rebase_graph(self.folder)
        self.out = self.entry(self.graph.reviewed, self.graph.head)

    def entry(self, head, new):
        """The queue entry as merge_queue.py writes it when re-attesting (head HEAD moved to NEW); the record's path."""
        fields = dict(pr=7, head=head, base=self.graph.base, new=new, state="re-attesting")
        spec.write(os.path.join(self.folder, ENTRY), json.dumps(fields))
        return os.path.join(self.folder, "agent-review.json")

    def refuses(self, fact, head, base, out):
        """reviewed_head refuses, naming the whole text of the fact."""
        with self.assertRaises(SystemExit) as raised:
            attest.reviewed_head(head, base, out)
        self.assertEqual(str(raised.exception), "not a clean rebase: " + fact)

    def test_a_clean_rebase_is_proved_by_git(self):
        self.assertEqual(attest.reviewed_head(self.graph.head, self.graph.base, self.out), self.graph.reviewed)

    def test_a_replace_ref_or_a_hidden_submodule_change_cannot_forge_the_reviewed_change(self):
        """diff.ignoreSubmodules=all hides a submodule entry added to the rebased tree; a replace ref for the reviewed
        head (a crafted commit on its parent holding its tree) reads the reviewed change as empty, as the forged
        head's does (the base's own tree). Both are refused."""
        g, repo = self.graph, os.getcwd()
        git(repo, "config", "diff.ignoreSubmodules", "all")
        git(repo, "update-index", "--add", "--cacheinfo", "160000,%s,sub" % g.reviewed)
        with_sub = commit(repo, git(repo, "write-tree").decode().strip(), [g.base], "adds a submodule")
        self.assertNotIn(b"sub\x00", git(repo, *RAW, g.base, with_sub))
        self.refuses("the changes differ", with_sub, g.base, self.entry(g.reviewed, with_sub))
        forged, crafted = commit(repo, g.base, [g.base], "drops the delivery"), commit(
            repo, g.reviewed_parent, [g.reviewed_parent], "crafted")
        git(repo, "replace", g.reviewed, crafted)
        self.assertEqual([git(repo, *RAW, g.reviewed_parent, g.reviewed), git(repo, *RAW, g.base, forged)], [b"", b""])
        self.refuses("the changes differ", forged, g.base, self.entry(g.reviewed, forged))

    def test_a_graft_for_the_reviewed_head_leaves_the_clean_rebase_proved(self):
        """The graft names the rebased head as the reviewed head's parent: rev-list reports it, the raw bytes do not."""
        g, repo = self.graph, os.getcwd()
        spec.write(os.path.join(repo, ".git", "info", "grafts"), "%s %s\n" % (g.reviewed, g.head))
        if git(repo, "rev-list", "--parents", "-n", "1", g.reviewed).split()[1:] != [g.head.encode()]:
            self.skipTest("the installed git ignores grafts")
        self.assertEqual(attest.reviewed_head(g.head, g.base, self.out), g.reviewed)

    def test_each_fact_that_fails_is_refused_by_its_whole_text(self):
        """A merge commit as reviewed head; a head not on the base given; the graph read backwards (equal raw diffs, so
        only the ancestor fact refuses it); a base that changed the delivery file in another hunk (the same patch-id,
        unequal raw diffs: stricter than rebase-confirm.sh by design)."""
        g, repo, entry = self.graph, os.getcwd(), self.entry
        merge = commit(repo, g.base, [g.base, g.reviewed], "a merge")
        self.refuses("the reviewed head is not one commit on one parent", g.head, g.base, entry(merge, g.head))
        self.refuses("the head is not one commit on the base", g.head, g.reviewed_parent, entry(g.reviewed, g.head))
        self.refuses("the base does not descend from the reviewed parent", g.reviewed, g.reviewed_parent,
                     entry(g.head, g.reviewed))
        moved = tempfile.mkdtemp(dir=self.folder)
        other = rebase_graph(moved, base_touches_delivery=True)
        patch_id = lambda a, b: git(moved, "patch-id", "--stable", stdin=git(moved, "diff", a, b))
        self.assertEqual(patch_id(other.reviewed_parent, other.reviewed), patch_id(other.base, other.head))
        os.chdir(moved)
        self.refuses("the changes differ", other.head, other.base, entry(other.reviewed, other.head))

    def test_an_entry_that_does_not_ask_for_the_proof_gives_none_and_never_runs_git(self):
        """Absent, not JSON, not an object, without its keys, too deep to parse, not re-attesting, cut by the bound or
        with another new head; and a head, base or entry head that is not 40 lower-case hex digits."""
        g, path, out = self.graph, os.path.join(self.folder, ENTRY), self.out
        asking = dict(state="re-attesting", head=g.reviewed, new=g.head)

        def none(label, head, base, text):  # the entry is TEXT (absent when None): None, and git never runs
            with self.subTest(label), mock.patch.object(attest.common.profile, "git") as run:
                os.remove(path) if text is None else spec.write(path, text)
                self.assertIsNone(attest.reviewed_head(head, base, out))
                run.assert_not_called()

        for label, text in [("absent", None), ("not JSON", "{"), ("not an object", "[1]"), ("without its keys", "{}"),
                            ("too deep", "[" * 60000 + "]" * 60000),
                            ("not re-attesting", json.dumps(dict(asking, state="queued"))),
                            ("cut by the bound", json.dumps(dict(asking, pad="x" * attest.RECORD_BOUND))),
                            ("another new head", json.dumps(dict(asking, new="0" * 40))),
                            ("no head key", json.dumps(dict(state="re-attesting", new=g.head))),
                            ("entry head not a string", json.dumps(dict(asking, head=1)))]:
            none(label, g.head, g.base, text)
        for label, head, base in [("leading dash", "-" + g.head, g.base), ("null", g.head, g.base + "\0"),
                                  ("not a string", None, g.base), ("base not a string", g.head, 7)]:
            none(label, head, base, json.dumps(asking))

    def test_git_that_cannot_run_or_fails_is_named_and_every_call_is_bounded(self):
        """git that cannot run, runs out of time or fails (the first call, and merge-base) refuses naming git, a
        missing object included; each call carries the 120-second bound."""
        g, real, bounds = self.graph, attest.common.profile.git, []
        failed = subprocess.CompletedProcess([], 128, b"", b"usage: hint\nfatal: no repository\n")
        status = subprocess.CompletedProcess([], 2, b"", b"")  # merge-base exiting other than 0 or 1
        rows = [(dict(side_effect=FileNotFoundError("git")), "git cannot run"),
                (dict(side_effect=attest.common.subprocess.TimeoutExpired("git", 120)), "git cannot run"),
                (dict(return_value=failed), "a git call failed: fatal: no repository"),
                (dict(side_effect=lambda *a, **k: status if a[0] == "merge-base" else real(*a, **k)),
                 "a git call failed: ")]
        for stand_in, fact in rows:
            with mock.patch.object(attest.common.profile, "git", **stand_in) as run:
                self.refuses(fact, g.head, g.base, self.out)
                bounds.extend(call.kwargs["timeout"] for call in run.call_args_list)
        with self.assertRaisesRegex(SystemExit, "^not a clean rebase: a git call failed: "):
            attest.reviewed_head(g.head, g.base, self.entry("1" * 40, g.head))
        self.assertEqual(set(bounds), {120})
