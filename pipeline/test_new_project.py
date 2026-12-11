"""new-project.sh: it builds a project offline, the factory's way. A bare repository `<root>/NAME.git` with `main` and
`next` (one initial commit each, the scaffold committed on `next`), a worktree of each beside the bare repository's
files, the core files of templates/project/ with {name}, {owner} and {slug} filled, and a factory.toml made from
`profile.py template`. It refuses a bad name, an existing target and an unknown stack, and never overwrites."""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "new-project.sh")
CORE = ("AGENTS.md", "CLAUDE.md", "GEMINI.md", ".gitignore", ".editorconfig", "README.md", "CONTRIBUTING.md",
        "LICENSE", "Makefile", "factory.toml")


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "projects")
        os.mkdir(self.root)
        self.env = {"PATH": os.environ["PATH"], "HOME": self.tmp.name, "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_CONFIG_SYSTEM": os.devnull, "USER": "ada",
                    "PIPELINE_DIR": os.path.join(self.tmp.name, "pipeline-dir")}  # install.sh refuses a linked worktree without it
        self.bare = os.path.join(self.root, "demo.git")

    def run_it(self, *args):
        return subprocess.run(["bash", SCRIPT, *args], capture_output=True, text=True, env=self.env)

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], capture_output=True, text=True, check=True, cwd=cwd or self.bare).stdout

    def make(self, *extra):
        run = self.run_it("demo", "--root", self.root, *extra)
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        return run


class NewProjectTest(Base):
    def test_it_makes_a_bare_repository_with_main_and_next_one_commit_each(self):
        self.make()
        self.assertEqual(self.git("rev-parse", "--is-bare-repository").strip(), "true")
        self.assertEqual(self.git("for-each-ref", "--format=%(refname:short)", "refs/heads").split(), ["main", "next"])
        self.assertEqual(self.git("rev-list", "--count", "main").strip(), "1")
        self.assertEqual(self.git("rev-list", "--count", "next").strip(), "2")

    def test_the_worktrees_sit_in_the_bare_directory_on_main_and_next(self):
        self.make()
        listed = [line.split()[0] for line in self.git("worktree", "list").splitlines()]
        self.assertEqual(listed, [self.bare, os.path.join(self.bare, "main"), os.path.join(self.bare, "next")])

    def test_the_scaffold_is_committed_on_next_and_the_worktree_is_clean(self):
        self.make()
        wt = os.path.join(self.bare, "next")
        self.assertEqual(self.git("status", "--porcelain", cwd=wt), "")
        self.assertEqual(sorted(self.git("ls-tree", "-r", "--name-only", "next").split()), sorted(CORE))

    def test_placeholders_are_filled_in_every_file(self):
        self.make()
        wt = os.path.join(self.bare, "next")
        for name in CORE[:-1]:  # factory.toml keeps the runtime braces of its texts ({name} of the review intro)
            self.assertNotRegex(read(os.path.join(wt, name)), r"\{(name|owner|slug)\}", name)
        values = [l.partition(" #")[0] for l in read(os.path.join(wt, "factory.toml")).splitlines() if l[:1] != "#"]
        self.assertNotRegex("\n".join(values), r"(?i)blank|trunk")
        self.assertIn("Copyright (c) ada", read(os.path.join(wt, "LICENSE")))
        self.assertIn("# demo", read(os.path.join(wt, "README.md")))

    def test_the_agent_entry_file_forbids_the_bare_directory_and_shows_the_worktree_command(self):
        self.make()
        text = read(os.path.join(self.bare, "next", "AGENTS.md"))
        self.assertIn("Never work in the bare directory", text)
        self.assertIn("git -C <bare> worktree add -b <type>/<slug> wt-<slug> next", text)
        self.assertIn("Never commit to `main` or `next`", text)

    def test_the_worktree_command_the_generated_files_give_works_in_the_new_project(self):
        self.make()
        for name in ("AGENTS.md", "CONTRIBUTING.md"):
            self.assertNotIn("origin/next", read(os.path.join(self.bare, "next", name)), name)
        self.git("-C", self.bare, "worktree", "add", "-q", "-b", "feat/one", "wt-one", "next")
        self.assertTrue(os.path.isfile(os.path.join(self.bare, "wt-one", "AGENTS.md")))

    def test_it_refuses_an_owner_the_profile_would_refuse(self):
        for owner in ("o.w", "o_w", "-o", "o w", "o/w", "o-", "ab-"):
            with self.subTest(owner=owner):
                run = self.run_it("demo", "--root", self.root, "--owner", owner)
                self.assertEqual((run.returncode, os.listdir(self.root)), (2, []))

    def test_every_owner_it_accepts_gives_a_profile_that_validates(self):
        for owner in ("a", "1", "A-b", "a--b"):
            with self.subTest(owner=owner):
                root = os.path.join(self.root, owner)
                self.assertEqual(self.run_it("demo", "--root", root, "--owner", owner).returncode, 0)
                check = subprocess.run([sys.executable, os.path.join(HERE, "profile.py"), "check", "--file",
                                        os.path.join(root, "demo.git", "next", "factory.toml")],
                                       capture_output=True, text=True, env=self.env)
                self.assertEqual((check.returncode, check.stderr), (0, ""))

    def test_every_name_it_accepts_gives_a_profile_that_validates_and_a_digit_first_name_is_refused(self):
        for name in ("a", "a--b", "a-", "a0", "z9-x", "a" * 60):
            with self.subTest(name=name):
                root = os.path.join(self.root, "n-" + name)
                self.assertEqual(self.run_it(name, "--root", root).returncode, 0)
                check = subprocess.run([sys.executable, os.path.join(HERE, "profile.py"), "check", "--file",
                                        os.path.join(root, name + ".git", "next", "factory.toml")],
                                       capture_output=True, text=True, env=self.env)
                self.assertEqual((check.returncode, check.stderr), (0, ""))
        for name in ("0", "1a", "9-x"):
            with self.subTest(name=name):
                root = os.path.join(self.root, "d-" + name)
                self.assertEqual((self.run_it(name, "--root", root).returncode, os.path.exists(root)), (2, False))

    def test_a_value_ending_in_a_newline_is_refused(self):
        for args in (("demo", "--owner", "a\n"), ("demo\n",), ("demo", "--stack", "x\n")):
            with self.subTest(args=args):
                run = self.run_it(*args, "--root", self.root)
                self.assertEqual((run.returncode, os.listdir(self.root)), (2, []))

    def test_a_profile_the_factory_would_refuse_stops_the_run_before_anything_is_made(self):
        run = subprocess.run([sys.executable, "-c", "import sys, new_project as n; n.NAME = n.re.compile('.*'); "
                              "sys.exit(n.main(['1a', '--root', sys.argv[1]]))", self.root],
                             capture_output=True, text=True, env=dict(self.env, PYTHONPATH=HERE))
        self.assertEqual((run.returncode, os.listdir(self.root)), (2, []))
        self.assertIn("factory.toml", run.stderr)

    def test_it_refuses_a_root_that_cannot_be_written_into_the_profile_as_it_is(self):
        for root in (os.path.join(self.root, 'qu"ote'), os.path.join(self.root, "back\\slash")):
            with self.subTest(root=root):
                run = self.run_it("demo", "--root", root)
                self.assertEqual((run.returncode, os.listdir(self.root)), (2, []))

    def test_a_root_that_is_a_file_is_refused_without_a_traceback(self):
        path = os.path.join(self.root, "afile")
        with open(path, "w") as handle:
            handle.write("x")
        run = self.run_it("demo", "--root", path)
        self.assertEqual((run.returncode, "Traceback" in run.stderr, read(path)), (1, False, "x"))

    def test_the_closing_hint_quotes_a_root_with_a_space(self):
        root = os.path.join(self.root, "my projects")
        run = self.run_it("demo", "--root", root)
        self.assertIn("git -C '%s' worktree add" % os.path.join(root, "demo.git"), run.stdout)

    def test_the_other_agents_files_only_point_at_the_entry_file(self):
        self.make()
        wt = os.path.join(self.bare, "next")
        self.assertEqual((read(os.path.join(wt, "CLAUDE.md")), read(os.path.join(wt, "GEMINI.md"))),
                         ("@AGENTS.md\n", "@./AGENTS.md\n"))

    def test_factory_toml_is_the_profile_template_for_this_project_and_validates(self):
        self.make("--owner", "ada")
        path = os.path.join(self.bare, "next", "factory.toml")
        text = read(path)
        for wanted in ('name = "demo"', 'slug = "ada/demo"', 'integration_branch = "next"', 'release_branch = "main"',
                       'release_worktree = "%s"' % os.path.join(self.bare, "main")):
            self.assertIn(wanted, text)
        check = subprocess.run([sys.executable, os.path.join(HERE, "profile.py"), "check", "--file", path],
                               capture_output=True, text=True, env=self.env)
        self.assertEqual((check.returncode, check.stderr), (0, ""))

    def test_the_commits_carry_a_conventional_subject(self):
        self.make()
        self.assertEqual(self.git("log", "-1", "--format=%s", "next").strip(), "chore: scaffold the project")

    def test_it_refuses_an_existing_target_and_changes_nothing(self):
        os.mkdir(self.bare)
        marker = os.path.join(self.bare, "mine")
        with open(marker, "w") as handle:
            handle.write("x")
        run = self.run_it("demo", "--root", self.root)
        self.assertEqual((run.returncode, os.listdir(self.bare)), (1, ["mine"]))
        self.assertIn("exists", run.stderr)

    def test_a_second_run_is_refused_and_the_first_result_stays(self):
        self.make()
        before = self.git("rev-parse", "next").strip()
        run = self.run_it("demo", "--root", self.root)
        self.assertEqual((run.returncode, self.git("rev-parse", "next").strip()), (1, before))

    def test_it_refuses_a_name_that_is_not_lowercase_letters_digits_and_hyphens(self):
        for name in ("Demo", "a_b", "a b", "../x", "-x", "", "a.b"):
            with self.subTest(name=name):
                run = self.run_it(name, "--root", self.root)
                self.assertEqual((run.returncode, os.listdir(self.root)), (2, []))
                self.assertIn("usage: new-project.sh", run.stderr)

    def test_it_refuses_an_unknown_stack_and_makes_nothing(self):
        run = self.run_it("demo", "--root", self.root, "--stack", "nosuch")
        self.assertEqual((run.returncode, os.listdir(self.root)), (2, []))
        self.assertIn("unknown stack nosuch", run.stderr)

    def test_dry_run_prints_the_plan_and_makes_nothing(self):
        run = self.run_it("demo", "--root", self.root, "--dry-run")
        self.assertEqual((run.returncode, os.listdir(self.root)), (0, []))
        self.assertIn(self.bare, run.stdout)

    def test_public_and_private_are_accepted_together_with_neither_but_not_both(self):
        self.assertEqual(self.run_it("demo", "--root", self.root, "--public", "--dry-run").returncode, 0)
        self.assertEqual(self.run_it("demo", "--root", self.root, "--public", "--private").returncode, 2)

    def test_a_failure_part_way_leaves_no_half_made_target(self):
        env = dict(self.env, PATH=os.path.join(self.tmp.name, "nobin"))
        run = subprocess.run([sys.executable, os.path.join(HERE, "new_project.py"), "demo", "--root", self.root],
                             capture_output=True, text=True, env=env)
        self.assertEqual((run.returncode != 0, os.listdir(self.root)), (True, []))

    def test_a_failure_after_the_repository_is_made_removes_it_and_nothing_else(self):
        shim = os.path.join(self.tmp.name, "shim")
        os.mkdir(shim)
        with open(os.path.join(shim, "git"), "w") as handle:
            handle.write('#!/bin/bash\n[[ " $* " == *" commit "* ]] && exit 9\nPATH=%s exec git "$@"\n' % self.env["PATH"])
        os.chmod(os.path.join(shim, "git"), 0o755)
        keep = os.path.join(self.root, "other.git")
        os.mkdir(keep)
        run = subprocess.run(["bash", SCRIPT, "demo", "--root", self.root], capture_output=True, text=True,
                             env=dict(self.env, PATH=shim + os.pathsep + self.env["PATH"]))
        self.assertEqual((run.returncode, os.listdir(self.root)), (1, ["other.git"]))


IDENTITY = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@localhost", "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@localhost"}


class OriginTest(Base):
    """`--origin URL`: the same project with a remote, a runtime home and hooks. The origin is a local bare repository."""

    def make_origin(self, name="origin.git", branches=()):
        origin = os.path.join(self.tmp.name, name)
        subprocess.run(["git", "init", "-q", "--bare", origin], check=True, env=self.env)
        for branch in branches:
            work = os.path.join(self.tmp.name, "seed-%s-%s" % (name, branch))
            subprocess.run(["git", "clone", "-q", origin, work], check=True, capture_output=True, env=self.env)
            subprocess.run(["git", "-C", work, "commit", "-q", "--allow-empty", "-m", "chore: seed"], check=True,
                           env=dict(self.env, **IDENTITY))
            subprocess.run(["git", "-C", work, "push", "-q", "origin", "HEAD:refs/heads/" + branch], check=True,
                           env=self.env)
        return origin

    def refs(self, repo):
        return self.git("for-each-ref", "--format=%(refname) %(objectname)", "refs/heads", cwd=repo)

    def make_with_origin(self, origin=None, *extra):
        origin = origin or self.make_origin()
        run = self.run_it("demo", "--root", self.root, "--origin", origin, *extra)
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        return origin, run

    def test_it_pushes_main_and_next_and_the_remote_branches_equal_the_local_ones(self):
        origin, _ = self.make_with_origin()
        self.assertEqual(self.refs(origin), self.refs(self.bare))
        self.assertEqual(self.git("for-each-ref", "--format=%(refname)", "refs/remotes/origin").split(),
                         ["refs/remotes/origin/main", "refs/remotes/origin/next"])
        self.assertEqual(self.git("rev-parse", "origin/next").strip(), self.git("rev-parse", "next").strip())

    def test_the_upstreams_are_set_and_the_remote_is_origin(self):
        origin, _ = self.make_with_origin()
        self.assertEqual(self.git("config", "remote.origin.url").strip(), origin)
        for branch in ("main", "next"):
            self.assertEqual(self.git("rev-parse", "--abbrev-ref", branch + "@{upstream}").strip(), "origin/" + branch)

    def test_the_runtime_home_is_found_by_the_profile_is_private_and_names_the_remote_ref(self):
        self.make_with_origin()
        home = subprocess.run([sys.executable, "-I", os.path.join(HERE, "profile.py"), "home", "--worktree",
                               os.path.join(self.bare, "next")], capture_output=True, text=True, env=self.env)
        self.assertEqual((home.returncode, home.stdout.strip()), (0, os.path.join(self.bare, ".factory")))
        self.assertEqual(oct(os.stat(home.stdout.strip()).st_mode & 0o777), "0o700")
        self.assertEqual(read(os.path.join(self.bare, ".factory", "source.toml")), 'ref = "refs/remotes/origin/next"\n')

    def test_the_three_hooks_exist_and_the_hooks_path_is_set(self):
        self.make_with_origin()
        folder = self.git("config", "--local", "core.hooksPath").strip()
        self.assertEqual(folder, os.path.join(self.bare, "factory-hooks"))
        self.assertEqual(sorted(os.listdir(folder)), ["commit-msg", "pre-commit", "pre-push"])

    def test_the_project_the_run_leaves_is_one_the_factory_accepts(self):
        self.make_with_origin()
        check = subprocess.run([sys.executable, "-I", os.path.join(HERE, "profile.py"), "check", "--worktree",
                                os.path.join(self.bare, "next"), "--home-only"], capture_output=True, text=True,
                               env=self.env)
        self.assertEqual((check.returncode, check.stderr), (0, ""))

    def command_from(self, name):
        import re
        found = re.search(r"`(git -C <bare> fetch origin && [^`]+)`", read(os.path.join(self.bare, "next", name)))
        self.assertIsNotNone(found, name)
        return found.group(1).replace("<bare>", self.bare).replace("<type>", "feat").replace("<slug>", "one")

    def test_the_documented_command_starts_a_branch_from_the_fetched_origin_next(self):
        origin, _ = self.make_with_origin()
        for name in ("AGENTS.md", "CONTRIBUTING.md"):
            self.assertIn("wt-<slug> origin/next", read(os.path.join(self.bare, "next", name)), name)
            self.assertIn("never from `main`", read(os.path.join(self.bare, "next", name)).replace("Never", "never"), name)
        seed = os.path.join(self.tmp.name, "seed")  # another clone moves origin/next after the project was made
        subprocess.run(["git", "clone", "-q", "-b", "next", origin, seed], check=True, capture_output=True, env=self.env)
        subprocess.run(["git", "-C", seed, "commit", "-q", "--allow-empty", "-m", "chore: later"], check=True,
                       env=dict(self.env, **IDENTITY))
        subprocess.run(["git", "-C", seed, "push", "-q", "origin", "next"], check=True, env=self.env)
        tip = self.git("rev-parse", "next", cwd=seed).strip()
        run = subprocess.run(["bash", "-c", self.command_from("AGENTS.md")], capture_output=True, text=True, env=self.env)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=os.path.join(self.bare, "wt-one")).strip(), tip)
        self.assertEqual(self.command_from("AGENTS.md"), self.command_from("CONTRIBUTING.md"))

    def test_a_commit_in_a_feature_worktree_runs_the_hooks_and_they_need_the_remote_next_ref(self):
        self.make_with_origin()
        subprocess.run(["bash", "-c", self.command_from("AGENTS.md")], check=True, capture_output=True, env=self.env)
        wt = os.path.join(self.bare, "wt-one")
        with open(os.path.join(wt, "f.txt"), "w") as handle:
            handle.write("x")
        self.git("add", "f.txt", cwd=wt)
        env = dict(self.env, **IDENTITY)
        ref = self.git("rev-parse", "refs/remotes/origin/next").strip()
        self.git("update-ref", "-d", "refs/remotes/origin/next")
        bad = subprocess.run(["git", "commit", "-q", "-m", "feat: one"], cwd=wt, capture_output=True, text=True, env=env)
        self.git("update-ref", "refs/remotes/origin/next", ref)
        good = subprocess.run(["git", "commit", "-q", "-m", "feat: one"], cwd=wt, capture_output=True, text=True, env=env)
        self.assertEqual((bad.returncode != 0, "does not resolve" in bad.stderr, good.returncode, good.stderr),
                         (True, True, 0, ""))

    def test_without_origin_the_files_keep_next_and_the_closing_output_gives_the_follow_up(self):
        run = self.make()
        self.assertIn("wt-<slug> next`", read(os.path.join(self.bare, "next", "AGENTS.md")))
        self.assertFalse(os.path.exists(os.path.join(self.bare, ".factory")))
        for part in ("remote add origin <URL>", "push", "fetch origin", "install.sh --project", "--profile-ref refs/remotes/origin/next",
                     "install_hooks.py", "--tip refs/remotes/origin/next"):
            self.assertIn(part, run.stdout)

    def test_the_follow_up_commands_run_as_printed_bring_the_project_to_the_origin_state(self):
        origin = self.make_origin()
        lines = [line[2:] for line in self.make().stdout.splitlines() if line.startswith("  ")]
        self.assertEqual(len(lines), 3)
        for line in lines:
            run = subprocess.run(["bash", "-c", line.replace("<URL>", origin)], capture_output=True, text=True, env=self.env)
            self.assertEqual((run.returncode, line), (0, line), run.stderr)
        self.assertEqual(self.refs(origin), self.refs(self.bare))
        self.assertTrue(os.path.isfile(os.path.join(self.bare, ".factory", "source.toml")))
        hooks = self.git("config", "core.hooksPath").strip()
        self.assertEqual(sorted(os.listdir(hooks)), ["commit-msg", "pre-commit", "pre-push"])

    def test_an_option_given_as_the_origin_with_an_equals_sign_is_refused(self):
        for url in ("-x", "--upload-pack=touch x"):
            with self.subTest(url=url):
                root = os.path.join(self.root, "o%d" % len(url))
                run = self.run_it("demo", "--root", root, "--origin=" + url)
                self.assertEqual((run.returncode, os.path.exists(root)), (2, False))
                self.assertIn("--origin must be", run.stderr)

    def test_a_relative_origin_is_the_repository_it_names_from_where_the_script_is_run(self):
        origin = self.make_origin()
        run = subprocess.run(["bash", SCRIPT, "demo", "--root", self.root, "--origin", os.path.basename(origin)],
                             capture_output=True, text=True, env=self.env, cwd=os.path.dirname(origin))
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.assertEqual((self.refs(origin), self.git("config", "remote.origin.url").strip()), (self.refs(self.bare), origin))

    def test_a_remote_url_that_would_be_misread_is_refused_before_anything_is_made(self):
        for url in ("-x", "--upload-pack=x", 'a"b', "a'b", "a\nb", "a\\b", "", "a\x7fb"):
            with self.subTest(url=url):
                root = os.path.join(self.root, "u%d" % abs(hash(url)))
                run = self.run_it("demo", "--root", root, "--origin", url)
                self.assertEqual((run.returncode, os.path.exists(root), "Traceback" in run.stderr), (2, False, False))

    def test_a_root_the_home_cannot_live_under_is_refused_up_front_with_an_origin(self):
        origin = self.make_origin()
        before = self.refs(origin)
        for bit in ("my projects", "a:b"):
            with self.subTest(bit=bit):
                root = os.path.join(self.root, bit)
                run = self.run_it("demo", "--root", root, "--origin", origin)
                self.assertEqual((run.returncode, os.path.exists(root), "Traceback" in run.stderr), (2, False, False))
                self.assertIn("home", run.stderr)
        self.assertEqual(self.refs(origin), before)

    def test_an_unreachable_origin_leaves_nothing(self):
        run = self.run_it("demo", "--root", self.root, "--origin", os.path.join(self.tmp.name, "nowhere.git"))
        self.assertEqual((run.returncode, os.listdir(self.root), "Traceback" in run.stderr), (1, [], False))

    def test_an_origin_that_already_has_next_or_main_is_refused_and_not_touched(self):
        for branches in (["next"], ["main"], ["main", "next"]):
            with self.subTest(branches=branches):
                origin = self.make_origin("o-" + "-".join(branches) + ".git", branches)
                before = self.refs(origin)
                root = os.path.join(self.root, "r-" + "-".join(branches))
                run = self.run_it("demo", "--root", root, "--origin", origin)
                self.assertEqual((run.returncode, os.listdir(root) if os.path.isdir(root) else [], self.refs(origin)),
                                 (1, [], before))
                self.assertIn("already has", run.stderr)

    def test_a_refused_push_removes_the_local_repository_and_the_origin_stays_empty(self):
        origin = self.make_origin()
        hook = os.path.join(origin, "hooks", "pre-receive")
        with open(hook, "w") as handle:
            handle.write("#!/bin/sh\nexit 1\n")
        os.chmod(hook, 0o755)
        run = self.run_it("demo", "--root", self.root, "--origin", origin)
        self.assertEqual((run.returncode, os.listdir(self.root), self.refs(origin)), (1, [], ""))
        self.assertNotIn("Traceback", run.stderr)

    def run_patched(self, origin, patch):
        code = ("import sys, new_project as n; %s; "
                "sys.exit(n.main(['demo', '--root', sys.argv[1], '--origin', sys.argv[2]]))" % patch)
        return subprocess.run([sys.executable, "-c", code, self.root, origin], capture_output=True, text=True,
                              env=dict(self.env, PYTHONPATH=HERE))

    def test_a_refusal_by_the_home_script_leaves_the_origin_untouched_and_nothing_local(self):
        origin = self.make_origin()
        run = self.run_patched(origin, "n.INSTALL = '/nonexistent/install.sh'")
        self.assertEqual((run.returncode, os.listdir(self.root), self.refs(origin), "pushed" in run.stderr),
                         (1, [], "", False))

    def test_a_failure_after_the_push_removes_the_local_repository_and_says_what_was_pushed(self):
        origin = self.make_origin()
        run = self.run_patched(origin, "n.INSTALL_HOOKS = '/nonexistent/install_hooks.py'")
        self.assertEqual((run.returncode, os.listdir(self.root)), (1, []))
        self.assertIn("pushed", run.stderr)
        self.assertIn("--delete main next", run.stderr)
        self.assertEqual(sorted(l.split()[0] for l in self.refs(origin).splitlines()),
                         ["refs/heads/main", "refs/heads/next"])

    def test_dry_run_with_an_origin_makes_nothing_and_does_not_touch_the_origin(self):
        origin = self.make_origin()
        run = self.run_it("demo", "--root", self.root, "--origin", origin, "--dry-run")
        self.assertEqual((run.returncode, os.listdir(self.root), self.refs(origin)), (0, [], ""))


if __name__ == "__main__":
    unittest.main()
