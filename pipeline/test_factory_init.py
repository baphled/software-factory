"""factory_init.py (`factory software init`) and `factory software resume` calling detect first, on a scratch repository
with a remote and a scratch HOME. init writes factory.toml uncommitted, fills only what git shows, copies every other
value from --defaults, never overwrites, never commits and never uses the network."""
import os
import stat
import subprocess
import sys
import tomllib
import unittest
from unittest import mock

import factory_init
from test_factory_detect import EXAMPLE, Scratch, profile_text

HERE = os.path.dirname(os.path.abspath(__file__))
INIT = os.path.join(HERE, "factory_init.py")
CLI = os.path.join(HERE, "factory.sh")
WRITES = ("fetch", "push", "commit", "pull", "ls-remote", "clone", "add", "merge", "checkout", "config")


FIXED = {"name": "widget", "repository.slug": "acme/widget", "repository.integration_branch": "next",
         "repository.release_branch": "main"}
URL = "https://example.test/acme/widget.git"


def leaves(data, prefix=""):
    found = {}
    for key, value in data.items():
        if isinstance(value, dict) and value:
            found.update(leaves(value, prefix + key + "."))
        else:
            found[prefix + key] = value
    return found


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


class InitTest(unittest.TestCase):
    def setUp(self):
        self.s = Scratch()
        self.addCleanup(self.s.cleanup)
        self.toml = os.path.join(self.s.work, "factory.toml")
        self.defaults = os.path.join(self.s.tmp, "defaults.toml")
        with open(self.defaults, "w", encoding="utf-8") as handle:
            handle.write(profile_text())
        self.set_url(URL)  # init takes the slug only from an OWNER/NAME URL, never a local path

    def set_url(self, url):
        """Fetch URL `url`; a push to it still reaches the scratch bare repository."""
        self.s.git("remote", "set-url", "origin", url)
        self.s.git("remote", "set-url", "--push", "origin", self.s.origin)

    def init(self, *args, **extra):
        return self.s.run(INIT, *args, **extra)

    def test_init_in_a_bare_root_or_the_git_folder_writes_nothing(self):
        for folder in (self.s.origin, os.path.join(self.s.work, ".git")):
            before = sorted(os.listdir(folder))
            run = self.init("--defaults", self.defaults, cwd=folder)
            self.assertEqual(run.returncode, 1, folder)
            self.assertEqual(sorted(os.listdir(folder)), before)
            self.assertIn("in no worktree", run.stderr, folder)
            self.assertNotIn("not in a git repository", run.stderr, folder)

    def test_after_no_factory_toml_a_bad_defaults_is_not_read_and_init_exits_0(self):
        self.s.merge_profile()
        run = self.init("--defaults", os.path.join(self.s.tmp, "absent.toml"))
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.assertTrue(run.stdout.startswith("project: "), run.stdout)

    def test_init_writes_factory_toml_uncommitted_with_only_git_values_changed(self):
        run = self.init("--defaults", self.defaults)
        self.assertEqual(run.returncode, 0, run.stderr)
        text = read(self.toml)
        self.assertIn('name = "widget"', text)
        self.assertIn('slug = "acme/widget"', text)
        self.assertIn('integration_branch = "next"', text)
        self.assertIn('release_branch = "main"', text)
        written, wanted = leaves(tomllib.loads(text)), leaves(tomllib.loads(profile_text()))
        self.assertEqual({key: value for key, value in written.items() if key in FIXED}, FIXED)
        self.assertEqual({key: value for key, value in written.items() if key not in FIXED},
                         {key: value for key, value in wanted.items() if key not in FIXED})  # not one more key filled
        original = profile_text().splitlines()
        self.assertEqual(len(original), len(text.splitlines()))
        self.assertEqual([a.split("=")[0].strip() for a, b in zip(original, text.splitlines()) if a != b],
                         ["name", "slug"])  # the branches are next and main in the defaults already
        self.assertEqual(self.s.git("status", "--porcelain"), "?? factory.toml")
        self.assertEqual(self.s.git("rev-list", "--count", "HEAD"), "1")

    def test_init_says_defaults_nothing_guessed_and_lists_the_copied_values(self):
        run = self.init("--defaults", self.defaults)
        self.assertIn("defaults, nothing guessed", run.stdout)
        self.assertIn(self.defaults, run.stdout)
        self.assertIn("repository.remote = ", run.stdout)
        self.assertIn("next: commit factory.toml through the project's own review", run.stdout)

    def test_the_branches_are_the_default_branch_when_the_repository_has_not_next_and_main(self):
        self.s.git("branch", "-D", "main")
        self.s.git("push", "-q", "origin", "--delete", "main")
        self.s.git("remote", "set-head", "origin", "next")
        run = self.init("--defaults", self.defaults)
        self.assertEqual(run.returncode, 0, run.stderr)
        text = read(self.toml)
        self.assertIn('integration_branch = "next"', text)
        self.assertIn('release_branch = "next"', text)

    def test_without_defaults_init_refuses_and_writes_nothing(self):
        run = self.init()
        self.assertEqual(run.returncode, 1)
        self.assertIn("needs --defaults FILE", run.stderr)
        self.assertFalse(os.path.lexists(self.toml))

    def test_a_missing_or_invalid_defaults_file_refuses_and_writes_nothing(self):
        bad = os.path.join(self.s.tmp, "bad.toml")
        with open(bad, "w", encoding="utf-8") as handle:
            handle.write('schema = "factory-profile-v1"\nname = [broken\n')
        for path in (os.path.join(self.s.tmp, "absent.toml"), bad):
            run = self.init("--defaults", path)
            self.assertEqual(run.returncode, 1, path)
            self.assertIn("--defaults", run.stderr)
            self.assertEqual(os.listdir(self.s.work).count("factory.toml"), 0)
            self.assertEqual([n for n in os.listdir(self.s.work) if n.startswith(".factory.toml")], [])

    def test_no_origin_remote_refuses_with_nothing_written(self):
        self.s.git("remote", "remove", "origin")
        run = self.init("--defaults", self.defaults)
        self.assertEqual(run.returncode, 1)
        self.assertIn("no remote 'origin'", run.stderr)
        self.assertEqual(sorted(os.listdir(self.s.work)), [".git"])

    def test_an_origin_with_no_owner_and_name_refuses(self):
        self.s.git("remote", "set-url", "origin", "justaname")
        run = self.init("--defaults", self.defaults)
        self.assertEqual(run.returncode, 1)
        self.assertFalse(os.path.lexists(self.toml))

    def test_a_token_in_the_remote_url_is_never_printed(self):
        self.set_url("https://user:tok_SECRET_9@example.test/acme/widget.git")
        for args in (("--defaults", self.defaults), ("--defaults", os.path.join(self.s.tmp, "absent.toml"))):
            run = self.init(*args, GH_TOKEN="ghp_dummy_secret_1")
            self.assertNotIn("tok_SECRET_9", run.stdout + run.stderr)
            self.assertNotIn("ghp_dummy_secret_1", run.stdout + run.stderr)
        os.unlink(self.toml)
        for url, said in (("https://user:tok_SECRET_9@example.test/", "names no owner/name"),
                          ("https://user:tok_SECRET_9@example.test/a/b/widget.git", "names no owner/name"),
                          ("https://user:tok_SECRET_9@example.test/acme-/wi..dget.git", "refused by the schema")):
            self.set_url(url)
            run = self.init("--defaults", self.defaults)  # no factory.toml: it is refused in from_git or the schema
            self.assertEqual(run.returncode, 1, url)
            self.assertIn(said, run.stderr, url)
            self.assertNotIn("tok_SECRET_9", run.stdout + run.stderr)
            self.assertFalse(os.path.lexists(self.toml))

    def test_a_url_that_is_not_exactly_owner_and_name_is_refused_and_not_printed(self):
        for url in ("https://example.test/group/sub/widget.git", "git@example.test:group/sub/widget.git",
                    "file://" + self.s.origin, self.s.origin, "ssh://git@example.test/acme/widget/extra",
                    "https://example.test/acme", "example.test:widget", "https://example.test/acme/widget.git/x"):
            self.set_url(url)
            run = self.init("--defaults", self.defaults)
            self.assertEqual(run.returncode, 1, url)
            self.assertIn("names no owner/name", run.stderr, url)
            self.assertNotIn("example.test", run.stdout + run.stderr)
            self.assertNotIn(self.s.tmp, run.stdout + run.stderr)
            self.assertEqual(sorted(os.listdir(self.s.work)), [".git"], url)

    def test_the_three_url_forms_with_an_optional_dot_git_give_the_slug(self):
        for url in ("git@example.test:acme/widget.git", "git@example.test:acme/widget",
                    "ssh://git@example.test:2222/acme/widget.git", "ssh://example.test/acme/widget",
                    "http://u:p@example.test:8080/acme/widget", "https://example.test/acme/widget.git"):
            self.set_url(url)
            run = self.init("--defaults", self.defaults)
            self.assertEqual(run.returncode, 0, (url, run.stderr))
            self.assertIn('slug = "acme/widget"', read(self.toml), url)
            os.unlink(self.toml)

    def test_values_the_schema_refuses_are_refused_and_nothing_is_written(self):
        for url in ("https://example.test/acme-/widget.git", "https://example.test/acme/wid..get.git"):
            self.set_url(url)
            run = self.init("--defaults", self.defaults)
            self.assertEqual(run.returncode, 1, url)
            self.assertIn("refused by the schema", run.stderr, url)
            self.assertEqual(sorted(os.listdir(self.s.work)), [".git"], url)

    def test_an_existing_factory_toml_is_never_overwritten(self):
        with open(self.toml, "w", encoding="utf-8") as handle:
            handle.write("# mine\n")
        run = self.init("--defaults", self.defaults)
        self.assertEqual(run.returncode, 1)
        self.assertEqual(read(self.toml), "# mine\n")

    def test_a_symlink_at_factory_toml_is_not_followed_or_replaced(self):
        elsewhere = os.path.join(self.s.tmp, "elsewhere.toml")
        with open(elsewhere, "w", encoding="utf-8") as handle:
            handle.write("# other\n")
        os.symlink(elsewhere, self.toml)
        run = self.init("--defaults", self.defaults)
        self.assertEqual(run.returncode, 1)
        self.assertIn("symlink", run.stderr)
        self.assertTrue(os.path.islink(self.toml))
        self.assertEqual(read(elsewhere), "# other\n")

    def test_a_half_written_factory_toml_is_left_alone(self):
        with open(self.toml, "w", encoding="utf-8") as handle:
            handle.write('schema = "factory-profile-v1"\nname = "Half')
        run = self.init("--defaults", self.defaults)
        self.assertEqual(run.returncode, 1)
        self.assertEqual(read(self.toml), 'schema = "factory-profile-v1"\nname = "Half')

    def test_a_failed_write_leaves_no_temporary_file(self):
        os.chmod(self.s.work, 0o500)
        self.addCleanup(os.chmod, self.s.work, 0o700)
        run = self.init("--defaults", self.defaults)
        if os.geteuid() != 0:
            self.assertEqual((run.returncode, run.stderr.count("\n"), "Traceback" in run.stderr), (1, 1, False))
        os.chmod(self.s.work, 0o700)
        self.assertEqual([n for n in os.listdir(self.s.work) if n.startswith(".factory.toml")], [])

    def test_a_failed_link_leaves_neither_the_temporary_file_nor_factory_toml(self):
        with mock.patch.object(factory_init.os, "link", side_effect=PermissionError(1, "Operation not permitted")):
            with self.assertRaises(factory_init.Refused):
                factory_init.write(self.s.work, self.defaults)
        self.assertEqual(sorted(os.listdir(self.s.work)), [".git"])

    def test_a_factory_toml_that_appears_meanwhile_is_not_replaced_and_leaves_no_temporary_file(self):
        def appear(_source, target):
            with open(target, "w", encoding="utf-8") as handle:
                handle.write("# mine\n")
            raise FileExistsError(17, "File exists")
        with mock.patch.object(factory_init.os, "link", side_effect=appear):
            with self.assertRaises(factory_init.Refused):
                factory_init.write(self.s.work, self.defaults)
        self.assertEqual((sorted(os.listdir(self.s.work)), read(self.toml)), ([".git", "factory.toml"], "# mine\n"))

    def test_a_value_that_holds_a_decoy_table_is_left_alone_and_the_real_table_is_filled(self):
        text = profile_text().replace("""intro = 'Exact-head review of {name} PR #{pr} "{title}". TIME BUDGET: {budget} minutes; you will be stopped at 25.'""",
                                      'intro = """Exact-head review of {name} PR #{pr} "{title}". TIME BUDGET: {budget} minutes; you will be stopped at 25.\n'
                                      '[repository]\nslug = "decoy/decoy"\n"""')
        self.assertIn("decoy/decoy", text)
        with open(self.defaults, "w", encoding="utf-8") as handle:
            handle.write(text)
        run = self.init("--defaults", self.defaults)
        self.assertEqual(run.returncode, 0, run.stderr)
        data = tomllib.loads(read(self.toml))
        self.assertEqual(data["repository"]["slug"], "acme/widget")
        self.assertIn('slug = "decoy/decoy"', data["review"]["intro"] if "review" in data else read(self.toml))

    def test_a_fill_that_changes_a_fifth_value_is_refused_and_nothing_is_written(self):
        real = factory_init.fill
        with mock.patch.object(factory_init, "fill", lambda text, values: real(text, values).replace(
                'rebase_agent = "QA-Engineer"', 'rebase_agent = "Other"')):
            with self.assertRaises(factory_init.Refused) as caught:
                factory_init.write(self.s.work, self.defaults)
        self.assertIn("review.rebase_agent", str(caught.exception))
        self.assertEqual(sorted(os.listdir(self.s.work)), [".git"])

    def test_the_line_endings_of_the_defaults_are_kept(self):
        with open(self.defaults, "wb") as handle:
            handle.write(profile_text().replace("\n", "\r\n").encode())
        run = self.init("--defaults", self.defaults)
        self.assertEqual(run.returncode, 0, run.stderr)
        with open(self.toml, "rb") as handle:
            blob = handle.read()
        self.assertEqual(blob.count(b"\n"), blob.count(b"\r\n"))
        self.assertEqual(blob.count(b"\r\n"), profile_text().count("\n"))

    def test_the_file_mode_is_0666_less_the_umask(self):
        for mask in (0o022, 0o077, 0o002):
            run = subprocess.run(["sh", "-c", 'umask %s && exec "$0" "$@"' % format(mask, "03o"), sys.executable, "-I", INIT,
                                  "--defaults", self.defaults], cwd=self.s.work, env=self.s.env(), capture_output=True,
                                 text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(stat.S_IMODE(os.stat(self.toml).st_mode), 0o666 & ~mask, oct(mask))
            os.unlink(self.toml)

    def test_init_uses_no_network_and_never_commits_or_changes_git(self):
        head, refs = self.s.git("rev-parse", "HEAD"), self.s.git("for-each-ref")
        self.init("--defaults", self.defaults)
        used = set(self.s.subcommands())
        self.assertFalse(used & set(WRITES), used)
        self.assertEqual((self.s.git("rev-parse", "HEAD"), self.s.git("for-each-ref")), (head, refs))
        self.assertEqual(self.s.git("diff", "--cached", "--name-only"), "")

    def test_init_in_a_folder_outside_a_repository_refuses(self):
        outside = os.path.join(self.s.tmp, "plain")
        os.makedirs(outside)
        run = self.s.run(INIT, "--defaults", self.defaults, cwd=outside)
        self.assertEqual(run.returncode, 1)
        self.assertEqual(os.listdir(outside), [])

    def test_a_profile_at_the_reviewed_ref_makes_init_write_nothing_and_print_what_remains(self):
        self.s.merge_profile()
        before = read(self.toml)
        run = self.init("--defaults", self.defaults)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("nothing written", run.stdout)
        self.assertIn("install.sh --project", run.stdout)
        self.assertIn("install_hooks.py", run.stdout)
        self.assertEqual(read(self.toml), before)

    def test_when_ready_init_says_so(self):
        self.s.ready()
        run = self.init("--defaults", self.defaults)
        self.assertEqual(run.returncode, 0)
        self.assertIn("nothing to do", run.stdout)

    def test_bad_arguments_exit_2(self):
        self.assertEqual(self.init("--bogus").returncode, 2)

    def test_the_example_profile_is_what_the_scratch_copies(self):
        self.assertEqual(read(self.defaults), read(EXAMPLE))


class ResumeTest(unittest.TestCase):
    def setUp(self):
        self.s = Scratch()
        self.addCleanup(self.s.cleanup)
        self.plan = os.path.join(self.s.tmp, "plan")
        os.makedirs(os.path.join(self.plan, "_tools"))
        with open(os.path.join(self.plan, "_tools", "status.py"), "w", encoding="utf-8") as handle:
            handle.write("print('job-one')\n")

    def resume(self, *extra_args, **extra):
        return subprocess.run(["bash", CLI, "software", *(extra_args or ("resume",))], capture_output=True, text=True,
                              cwd=self.s.work, env=self.s.env(FACTORY_PLAN_HOME=self.plan, **extra))

    def project_section(self, run):
        return run.stdout.split("== project ==\n", 1)[1].split("\n== jobs ==", 1)[0]

    def test_resume_runs_detect_first_and_tells_the_agent_to_ask_once(self):
        run = self.resume()
        section = self.project_section(run)
        self.assertTrue(section.startswith("project: no factory.toml\n"), section)
        self.assertIn("ask: yes", section)
        self.assertIn("question: Set the factory up", section)
        self.assertLess(run.stdout.index("== project =="), run.stdout.index("== jobs =="))

    def test_the_override_skips_the_question(self):
        section = self.project_section(self.resume(FACTORY_SETUP="owner-session"))
        self.assertIn("ask: no (FACTORY_SETUP=owner-session)", section)
        self.assertNotIn("question:", section)

    def test_any_other_value_still_asks(self):
        section = self.project_section(self.resume(FACTORY_SETUP="yes"))
        self.assertIn("ask: yes", section)
        self.assertIn("question:", section)

    def test_a_ready_project_asks_nothing(self):
        self.s.ready()
        section = self.project_section(self.resume())
        self.assertIn("project: ready", section)
        self.assertNotIn("question:", section)

    def test_the_detect_and_init_verbs_reach_their_scripts(self):
        run = subprocess.run(["bash", CLI, "software", "detect"], capture_output=True, text=True, cwd=self.s.work,
                             env=self.s.env(FACTORY_PLAN_HOME=self.plan))
        self.assertEqual(run.stdout.splitlines()[0], "project: no factory.toml")
        run = subprocess.run(["bash", CLI, "software", "init"], capture_output=True, text=True, cwd=self.s.work,
                             env=self.s.env(FACTORY_PLAN_HOME=self.plan))
        self.assertEqual(run.returncode, 1)
        self.assertIn("--defaults", run.stderr)

    def test_resume_prints_no_secret(self):
        run = self.resume(GH_TOKEN="ghp_dummy_secret_1", FACTORY_SETUP="x_secret_3")
        self.assertNotIn("ghp_dummy_secret_1", run.stdout + run.stderr)
        self.assertNotIn("x_secret_3", run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
