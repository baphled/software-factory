"""install.sh as it runs today, recorded not designed (7 December 2026): the commands it runs in order, what it
prints and how it exits, for a fresh directory, a second run, a target it must refuse, --force, and a bad argument,
on the stub harness in test_support.py. No real link is touched: the script runs from a copy in a temporary source
(the links point there) against PIPELINE_DIR, a temporary destination; the real ~/.cache/software-factory is never
named. A change to install.sh changes these records on purpose.

The default folder (job project-agnostic): the script links into FACTORY_DEFAULT, the folder profile.sh names
(~/.cache/software-factory), and names no project. The folder the scripts were linked into before is moved to it
once: InstallMigrationTest records that, on a fresh HOME.

What the fixture gives it: `~/tmp/src/` with a copy of install.sh and of profile.sh (which it reads the default
folder from, and which it links like any other script), `one.sh`, `two.py`, a `test_skip.py` it must skip and a
`notes.txt` it never looks at; `~/tmp/dest/` as the destination. The `date` stub answers 2026-12-07, so the
backup folder's name is the same every run. `readlink`, `cmp`, `mkdir`, `cp` and `ln` are the real ones and leave no
trace line.

`--project` (the runtime home of plan section 3) is recorded in InstallProjectTest: `install.sh --project DIR
--profile-ref REF [--profile-path PATH]` makes `<project>/.factory` (mode 0700, a .gitignore holding `*`, a
source.toml) and nothing else; the project is found by the loader (`profile.py home --worktree DIR`), so the
same run covers a bare repository and a plain checkout. The script refuses to run from a linked worktree unless
PIPELINE_DIR is set, as the tests of the link mode do. Every copy of the script is made with profile.sh beside it,
which it reads the default folder from."""
import os
import shutil
import stat
import subprocess
import sys
import unittest

from test_support import HERE, HarnessTest, Run, record, tool, write_executable

FILES = {"one.sh": "#!/bin/bash\necho one\n", "two.py": "print('two')\n", "test_skip.py": "# a test\n",
         "notes.txt": "not a script\n"}
DEFAULT = os.path.join(".cache", "software-factory")
# The folder the scripts were linked into before the tool was renamed, named for the first project: written in
# two parts, as install.sh writes it, so that neither this file nor the record below holds the name.
OLD = os.path.join(".cache", "flow" + "state-pipeline")
MOVED = "moved     ~/moved/%s -> ~/moved/%s; a link is left at the old path" % (OLD, DEFAULT)
# The link at the old path refused (a stub ln), and the folder put back; with the put-back refused too (a stub mv).
PUT_BACK = ("exit 1\n--- stdout\n--- stderr\n"
            "ln: stub: cannot make a link at the old path ~/moved/%s\n"
            "install: cannot leave a link at ~/moved/%s; the folder was put back\n"
            "--- trace\nbash ~/tmp/src/install.sh\n"
            "git -C ~/tmp/src rev-parse --path-format=absolute --git-common-dir --git-dir\n")
NOT_PUT_BACK = ("exit 1\n--- stdout\n--- stderr\n"
                "ln: stub: cannot make a link at the old path ~/moved/%s\n"
                "mv: stub: cannot put the folder back ~/moved/%s\n"
                "install: cannot leave a link at ~/moved/%s, nor put the folder back: nothing is lost, the folder is "
                "at ~/moved/%s\n"
                "--- trace\nbash ~/tmp/src/install.sh\n"
                "git -C ~/tmp/src rev-parse --path-format=absolute --git-common-dir --git-dir\n")
COPIES = ("install.sh", "profile.py", "profile.sh")  # what a copy of the script needs beside it
REFUSAL = ("REFUSED   %s: ~/tmp/dest/%s exists and is neither the expected symlink nor identical to the repo copy "
           "(use --force)\ninstall: some targets were refused; nothing was overwritten for them")

FRESH = record("""\
exit 0
--- stdout
linked    one.sh
linked    profile.sh
linked    two.py
--- stderr
--- trace
bash ~/tmp/src/install.sh
""")
AGAIN = record("""\
exit 0
--- stdout
ok        one.sh
ok        profile.sh
ok        two.py
--- stderr
--- trace
bash ~/tmp/src/install.sh
""")
REFUSED = record("""\
exit 1
--- stdout
ok        profile.sh
ok        two.py
--- stderr
@REFUSAL@
--- trace
bash ~/tmp/src/install.sh
""", REFUSAL=REFUSAL % ("one.sh", "one.sh"))
FORCED = record("""\
exit 0
--- stdout
linked    one.sh
ok        profile.sh
ok        two.py
--- stderr
--- trace
bash ~/tmp/src/install.sh --force
""")
IDENTICAL_COPY = record("""\
exit 0
--- stdout
ok        one.sh
ok        profile.sh
linked    two.py
--- stderr
--- trace
bash ~/tmp/src/install.sh
""")
FOREIGN_LINK = record("""\
exit 1
--- stdout
ok        one.sh
ok        profile.sh
--- stderr
@REFUSAL@
--- trace
bash ~/tmp/src/install.sh
""", REFUSAL=REFUSAL % ("two.py", "two.py"))
USAGE = record("""\
exit 2
--- stdout
--- stderr
usage: install.sh [--force] | install.sh --project DIR --profile-ref REF [--profile-path PATH]
--- trace
bash ~/tmp/src/install.sh --bogus
""")


class InstallTest(HarnessTest):
    def setUp(self):
        super().setUp()
        self.src = os.path.join(self.h.home, "tmp", "src")
        self.dest = os.path.join(self.h.home, "tmp", "dest")
        os.makedirs(self.src)
        for name in ("install.sh", "profile.sh"):
            shutil.copy(os.path.join(HERE, name), self.src)
        for name, text in FILES.items():
            self.h._write("tmp/src/" + name, text)

    def install(self, *args):
        """Run the copy of install.sh from the temporary source against the temporary destination."""
        process = subprocess.run([os.path.join(self.h.home, "bin", "bash"), os.path.join(self.src, "install.sh"),
                                  *args], cwd=self.h.home, env=self.h.env(PIPELINE_DIR=self.dest),
                                 capture_output=True, text=True, timeout=60)
        run = Run(self.h, process)
        self.h.forget_trace()
        return run

    def targets(self):
        """Every file in the destination: its link target under the temporary HOME, or NOT A LINK."""
        found = {}
        for name in sorted(os.listdir(self.dest)):
            path = os.path.join(self.dest, name)
            if os.path.isfile(path):
                found[name] = "~" + os.path.realpath(path).replace(self.h.home, "") if os.path.islink(path) \
                    else "NOT A LINK"
        return found

    def put(self, name, text):
        """A regular file (not the link) in the destination."""
        path = os.path.join(self.dest, name)
        if os.path.lexists(path):
            os.remove(path)
        self.h._write("tmp/dest/" + name, text)

    def test_a_fresh_directory_gets_every_script_linked_and_a_second_run_changes_nothing(self):
        self.assertEqual(self.install().pin(), FRESH)
        self.assertEqual(self.targets(), {"one.sh": "~/tmp/src/one.sh", "profile.sh": "~/tmp/src/profile.sh",
                                         "two.py": "~/tmp/src/two.py"})
        self.assertEqual(self.install().pin(), AGAIN)

    def test_bot_comments_is_linked_with_a_compatibility_link_at_its_old_name_and_a_second_run_prints_only_ok(self):
        self.h._write("tmp/src/bot_comments.sh", "#!/bin/bash\necho bot\n")
        first = self.install()
        self.assertEqual((first.code, first.stdout, first.stderr),
                         (0, "linked    bot_comments.sh\nlinked    copilot_comments.sh\nlinked    one.sh\n"
                          "linked    profile.sh\nlinked    two.py\n", ""))
        self.assertEqual((self.targets()["bot_comments.sh"], self.targets()["copilot_comments.sh"]),
                         ("~/tmp/src/bot_comments.sh", "~/tmp/src/bot_comments.sh"))
        again = self.install()
        self.assertEqual((again.code, again.stdout),
                         (0, "ok        bot_comments.sh\nok        copilot_comments.sh\nok        one.sh\n"
                          "ok        profile.sh\nok        two.py\n"))

    def test_a_dangling_link_into_the_source_folder_is_replaced_without_force(self):
        """A renamed or removed script leaves its old link pointing into the source folder at nothing: that link is
        the installer's own, so it is replaced; a second run prints only ok."""
        self.h._write("tmp/src/bot_comments.sh", "#!/bin/bash\necho bot\n")
        os.makedirs(self.dest, exist_ok=True)
        os.symlink(os.path.join(self.h.home, "tmp", "src", "copilot_comments.sh"),
                   os.path.join(self.dest, "copilot_comments.sh"))
        run = self.install()
        self.assertEqual((run.code, run.stderr, self.targets()["copilot_comments.sh"]),
                         (0, "", "~/tmp/src/bot_comments.sh"))
        self.assertIn("replaced  copilot_comments.sh", run.stdout)
        self.assertEqual(self.install().stdout.split()[::2], ["ok"] * 5)

    def test_a_dangling_link_elsewhere_is_still_refused(self):
        os.makedirs(self.dest, exist_ok=True)
        os.symlink(os.path.join(self.h.home, "gone", "one.sh"), os.path.join(self.dest, "one.sh"))
        run = self.install()
        self.assertEqual((run.code, os.readlink(os.path.join(self.dest, "one.sh"))),
                         (1, os.path.join(self.h.home, "gone", "one.sh")))

    def test_a_differing_file_at_the_old_name_is_refused_and_the_rest_are_linked(self):
        self.h._write("tmp/src/bot_comments.sh", "#!/bin/bash\necho bot\n")
        self.put("copilot_comments.sh", "#!/bin/bash\necho mine\n")
        run = self.install()
        self.assertEqual((run.code, self.targets()["copilot_comments.sh"], self.targets()["two.py"]),
                         (1, "NOT A LINK", "~/tmp/src/two.py"))

    def test_a_differing_file_is_refused_and_left_as_it_is_while_the_rest_are_linked(self):
        self.install()
        self.put("one.sh", "#!/bin/bash\necho something else\n")
        self.assertEqual(self.install().pin(), REFUSED)
        self.assertEqual((self.targets()["one.sh"], sorted(os.listdir(self.dest))),
                         ("NOT A LINK", ["one.sh", "profile.sh", "two.py"]))
        with open(os.path.join(self.dest, "one.sh")) as handle:
            self.assertEqual(handle.read(), "#!/bin/bash\necho something else\n")

    def test_force_links_over_the_differing_file_and_keeps_no_copy_of_it(self):
        self.install()
        self.put("one.sh", "#!/bin/bash\necho something else\n")
        self.assertEqual(self.install("--force").pin(), FORCED)
        self.assertEqual((self.targets(), sorted(os.listdir(self.dest))),
                         ({"one.sh": "~/tmp/src/one.sh", "profile.sh": "~/tmp/src/profile.sh",
                           "two.py": "~/tmp/src/two.py"}, ["one.sh", "profile.sh", "two.py"]))

    def test_an_identical_copy_is_replaced_by_the_link_silently_and_a_foreign_link_is_refused(self):
        self.install()
        self.put("two.py", FILES["two.py"])
        self.assertEqual(self.install().pin(), IDENTICAL_COPY)
        self.assertEqual(self.targets()["two.py"], "~/tmp/src/two.py")
        os.remove(os.path.join(self.dest, "two.py"))
        os.symlink(os.path.join(self.h.home, "msg.txt"), os.path.join(self.dest, "two.py"))
        self.assertEqual(self.install().pin(), FOREIGN_LINK)
        self.assertEqual(self.targets()["two.py"], "~/msg.txt")

    def test_an_unknown_argument_is_usage_and_exit_two(self):
        self.assertEqual(self.install("--bogus").pin(), USAGE)
        self.assertEqual(os.path.exists(self.dest), False)

    def test_a_realpath_that_cannot_answer_does_not_skip_the_linked_worktree_check(self):
        """The comparison that lets PIPELINE_DIR skip the check must itself fail closed: here the default folder
        resolves and the named one does not (a parent the account cannot traverse)."""
        write_executable(os.path.join(self.h.home, "bin", "realpath"),
                         "#!/bin/bash\n# Stub realpath: answers for the default folder, fails for any other path.\n"
                         'path=${*: -1}; [[ $path == "$HOME"/.cache/software-factory ]] && { echo "$path"; exit 0; }\n'
                         'echo "realpath: stub failure for $path" >&2; exit 1\n')
        process = subprocess.run([os.path.join(self.h.home, "bin", "bash"), os.path.join(self.src, "install.sh")],
                                  cwd=self.h.home, env=self.h.env(PIPELINE_DIR=self.dest), capture_output=True, text=True,
                                  timeout=60)
        self.h.forget_trace()
        self.assertNotEqual(process.returncode, 0)
        self.assertIn("realpath: stub failure", process.stderr)
        self.assertEqual(os.path.exists(self.dest), False, "nothing is linked when the check cannot be made")


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


# The script's own folder (~/tmp/src) is no repository, so its one git call fails quietly and it is not a linked
# worktree; the loader's call then finds the project's common dir.
SRC_TRACE = ["git -C ~/tmp/src rev-parse --path-format=absolute --git-common-dir --git-dir"]
LOOKUP_TRACE = ["python3 -I ~/tmp/src/profile.py home --worktree ~/Projects/example.git",
                "git -C ~/Projects/example.git rev-parse --path-format=absolute --git-common-dir"]
# The venv step after the home's files: the profile of the fixture's `origin/next` holds no factory.toml, so the
# declaration cannot be read and the venv is made with no package (and, the first time, no pip).
VENV_HOME = "~/Projects/example.git/.factory"
VENV_SKIPPED = ("skipped   venv packages: profile not read (profile: example has no factory.toml at NEXT; add one "
                "through the project's own review (profile.py template prints a starting file))")
VENV_READ_TRACE = ["python3 -I ~/tmp/src/profile.py python --worktree ~/Projects/example.git --requirements-to "
                   "~/Projects/example.git/.factory/venv-requirements.txt",
                   "git -C ~/Projects/example.git rev-parse --path-format=absolute --git-common-dir",
                   "git -C ~/Projects/example.git worktree list --porcelain",
                   "git -C ~/Projects/example.git fetch -q origin next",
                   "git -C ~/Projects/example.git rev-parse --verify refs/remotes/origin/next^{commit}",
                   "git -C ~/Projects/example.git ls-tree -l -z NEXT -- factory.toml"]
VENV_MAKE_TRACE = ["python3 -m venv --without-pip %s/venv" % VENV_HOME]
BARE_ARGS = "bash ~/tmp/src/install.sh --project ~/Projects/example.git --profile-ref refs/remotes/origin/next"
HOME_CREATED = record("""\
exit 0
--- stdout
created   home ~/Projects/example.git/.factory
wrote     ~/Projects/example.git/.factory/.gitignore
wrote     ~/Projects/example.git/.factory/source.toml
@SKIPPED@
installed venv ~/Projects/example.git/.factory/venv (no packages)
--- stderr
--- trace
@BASH@
@SRC@
@LOOKUP@
@VENV@
""", BASH=BARE_ARGS, SRC="\n".join(SRC_TRACE), LOOKUP="\n".join(LOOKUP_TRACE), SKIPPED=VENV_SKIPPED,
   VENV="\n".join(VENV_READ_TRACE + VENV_MAKE_TRACE))
HOME_AGAIN = record("""\
exit 0
--- stdout
ok        home ~/Projects/example.git/.factory
ok        ~/Projects/example.git/.factory/.gitignore
ok        ~/Projects/example.git/.factory/source.toml
@SKIPPED@
ok        venv ~/Projects/example.git/.factory/venv
--- stderr
--- trace
@BASH@
@SRC@
@LOOKUP@
@VENV@
""", BASH=BARE_ARGS, SRC="\n".join(SRC_TRACE), LOOKUP="\n".join(LOOKUP_TRACE), SKIPPED=VENV_SKIPPED,
   VENV="\n".join(VENV_READ_TRACE))
HOME_DIFFERS = record("""\
exit 1
--- stdout
ok        home ~/Projects/example.git/.factory
ok        ~/Projects/example.git/.factory/.gitignore
--- stderr
install: ~/Projects/example.git/.factory/source.toml exists and differs; change the ref by hand (nothing was overwritten)
--- trace
@BASH@
@SRC@
@LOOKUP@
""", BASH=BARE_ARGS.replace("refs/remotes/origin/next", "MAIN"), SRC="\n".join(SRC_TRACE), LOOKUP="\n".join(LOOKUP_TRACE))
HOME_MODE = ("exit 1\n--- stdout\n--- stderr\ninstall: home ~/Projects/example.git/.factory has mode 755: chmod 700 it\n"
             "--- trace\n@BASH@\n@SRC@\n@LOOKUP@\n")
USAGE_LINE = USAGE.split("--- stderr\n")[1].split("\n--- trace")[0] + "\n"
LINKED = ("install: ~/Projects/example.git/wt-tool/pipeline is a linked worktree: install.sh runs from the live "
          "checkout and never from a feature worktree\n")
GOOD = ("--project", "~/Projects/example.git", "--profile-ref", "refs/remotes/origin/next")
SHOWN = "~/Projects/example.git/.factory"
LINK_MESSAGE = ("install: %s/%%s is a symbolic link: the home holds regular files only (nothing was written through "
                "it)\n") % SHOWN
REFUSED_SHAPE = "is refused: a 40-hex commit id or refs/remotes/<remote>/<branch>\n"


class InstallProjectTest(HarnessTest):
    """--project on the fixture's bare repository (the home in the bare root, inside no worktree) and on a plain checkout.

    The copy of install.sh runs as the owner runs it, from its folder with PIPELINE_DIR unset; `~/tmp/src` is a
    plain repository of its own, so the script's check of its own folder finds a live checkout, not a linked
    worktree, and it goes on. The fixture's home (the virtualenv stub of attest.sh and ship.sh) is removed first, so
    each test starts with no home.
    """

    def setUp(self):
        super().setUp()
        self.src = os.path.join(self.h.home, "tmp", "src")
        os.makedirs(self.src)
        for name in COPIES:
            shutil.copy(os.path.join(HERE, name), self.src)
        self.h.git(self.src, "init", "-q")
        self.home = self.h.factory
        shutil.rmtree(self.home)

    def install(self, *args, **extra):
        """Run the copy of install.sh under the temporary HOME with a clean environment, PIPELINE_DIR unset unless named."""
        process = subprocess.run([os.path.join(self.h.home, "bin", "bash"), os.path.join(self.src, "install.sh"),
                                  *args], cwd=self.h.home, env=self.h.env(**extra), capture_output=True, text=True,
                                 timeout=60)
        run = Run(self.h, process)
        self.h.forget_trace()
        return run

    def bare(self, *args):
        """install.sh --project on the fixture's bare repository, named by its real path."""
        return self.install("--project", self.h.root, *args)

    def contents(self, home):
        """The home's files (its venv/ folder is the venv's: VenvTest in test_project_venv.py) and their text."""
        return {name: read(os.path.join(home, name)) for name in sorted(os.listdir(home))
                if os.path.isfile(os.path.join(home, name))}

    def test_a_bare_repository_gets_a_home_in_its_root_that_git_never_shows_and_the_loader_accepts(self):
        run = self.bare("--profile-ref", "refs/remotes/origin/next")
        self.assertEqual(run.pin(), HOME_CREATED)
        self.assertEqual((mode(self.home), self.contents(self.home)),
                         (0o700, {".gitignore": "*\n", "source.toml": 'ref = "refs/remotes/origin/next"\n',
                                  "venv-installed.txt": "requirements-sha256 -\n"}))
        self.assertEqual(os.path.exists(os.path.join(self.home, "keys")), False, "no keys/ is made: the move brings it")
        self.assertEqual(self.h.git(self.h.main_wt, "status", "--porcelain"), "")  # wt-ship holds the change to ship
        self.assertEqual(self.h.git(self.h.main_wt, "ls-files", "--", ".factory"), "")
        # What install.sh made is a home the loader's check accepts (the fetch is from the fixture's local origin).
        check = subprocess.run([sys.executable, "-I", os.path.join(self.src, "profile.py"), "check", "--home-only",
                                "--worktree", self.h.wt], env=self.h.env(), capture_output=True, text=True)
        lines = check.stdout.splitlines()
        self.assertEqual((check.returncode, check.stderr), (0, ""))
        self.assertEqual(lines[0], "home: " + self.home)
        self.assertEqual(lines[1], "layout: bare (%s), common dir %s" % (self.h.root, self.h.root))
        self.assertIn("keys: %s (missing)" % os.path.join(self.home, "keys"), lines)

    def test_a_second_run_changes_nothing_and_a_different_ref_is_refused_with_the_file_untouched(self):
        self.bare("--profile-ref", "refs/remotes/origin/next")
        before = {name: os.stat(os.path.join(self.home, name)).st_mtime_ns for name in os.listdir(self.home)}
        self.assertEqual(self.bare("--profile-ref", "refs/remotes/origin/next").pin(), HOME_AGAIN)
        self.assertEqual({name: os.stat(os.path.join(self.home, name)).st_mtime_ns for name in os.listdir(self.home)},
                         before)
        run = self.bare("--profile-ref", self.h.main_sha)
        self.assertEqual(run.pin(), HOME_DIFFERS)
        self.assertEqual(read(os.path.join(self.home, "source.toml")), 'ref = "refs/remotes/origin/next"\n')

    def test_a_home_of_another_mode_is_refused_and_left_alone(self):
        os.mkdir(self.home, 0o755)
        os.chmod(self.home, 0o755)
        run = self.bare("--profile-ref", "refs/remotes/origin/next")
        self.assertEqual(run.pin(), record(HOME_MODE, BASH=BARE_ARGS, SRC="\n".join(SRC_TRACE), LOOKUP="\n".join(LOOKUP_TRACE)))
        self.assertEqual((mode(self.home), os.listdir(self.home)), (0o755, []))

    def test_a_plain_checkout_gets_its_home_in_the_checkout_root_with_the_profile_path(self):
        plain = os.path.join(self.h.home, "Projects", "plain")
        self.h.git(self.h.home, "init", "-q", "-b", "main", plain)
        self.h._write("Projects/plain/README.md", "# Plain\n")
        self.h.git(plain, "add", "-A")
        self.h.git(plain, "commit", "-q", "-m", "one")
        head = self.h.git(plain, "rev-parse", "HEAD")
        self.h.names["PLAIN"] = head
        run = self.install("--project", plain, "--profile-ref", head, "--profile-path", "profiles/factory.toml")
        self.assertEqual((run.code, run.stderr), (0, ""), run.pin())
        self.assertEqual(run.stdout, "created   home ~/Projects/plain/.factory\nwrote     ~/Projects/plain/.factory"
                         "/.gitignore\nwrote     ~/Projects/plain/.factory/source.toml\n"
                         "skipped   venv packages: profile not read (profile: plain has no profiles/factory.toml at "
                         "PLAIN; add one through the project's own review (profile.py template prints a starting "
                         "file))\ninstalled venv ~/Projects/plain/.factory/venv (no packages)\n")
        self.assertEqual(run.trace[:4], ["bash ~/tmp/src/install.sh --project ~/Projects/plain --profile-ref PLAIN "
                                         "--profile-path profiles/factory.toml", SRC_TRACE[0],
                                         "python3 -I ~/tmp/src/profile.py home --worktree ~/Projects/plain",
                                         "git -C ~/Projects/plain rev-parse --path-format=absolute --git-common-dir"])
        self.assertEqual(run.trace[4].split(" --requirements-to")[0],
                         "python3 -I ~/tmp/src/profile.py python --worktree ~/Projects/plain")
        self.assertEqual(run.trace[-1], "python3 -m venv --without-pip ~/Projects/plain/.factory/venv")
        home = os.path.join(plain, ".factory")
        self.assertEqual((mode(home), self.contents(home)),
                         (0o700, {".gitignore": "*\n", "source.toml": 'ref = "%s"\npath = "profiles/factory.toml"\n'
                                                                    % head,
                                  "venv-installed.txt": "requirements-sha256 -\n"}))
        self.assertEqual(self.h.git(plain, "check-ignore", "-q", ".factory/x"), "")
        self.assertEqual(self.h.git(plain, "status", "--porcelain"), "")

    def test_a_quote_in_a_branch_name_is_written_as_toml_escapes_it_and_the_second_run_agrees(self):
        ref = 'refs/remotes/origin/feat"x'  # a quote: a branch name the loader admits, not a TOML string as is
        self.bare("--profile-ref", ref)
        self.assertEqual(read(os.path.join(self.home, "source.toml")), 'ref = "refs/remotes/origin/feat\\"x"\n')
        again = self.bare("--profile-ref", ref)  # the same file: nothing was rewritten
        self.assertEqual((again.code, again.stderr), (0, ""))  # the files are "ok"; the venv step reads no profile here
        self.assertEqual(again.stdout.splitlines()[:3], HOME_AGAIN.split("--- stderr")[0].splitlines()[2:5])
        loader = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import "
                                "profile; print(profile.read_source(sys.argv[2])[0])", self.src, self.home],
                                env=self.h.env(), capture_output=True, text=True)
        self.assertEqual((loader.returncode, loader.stdout), (0, ref + "\n"), loader.stderr)

    def test_a_control_character_in_the_ref_is_refused(self):
        run = self.bare("--profile-ref", "refs/remotes/origin/next\x01")
        self.assertEqual((run.code, run.stdout), (2, ""))
        self.assertEqual(run.stderr, "install: --profile-ref $'refs/remotes/origin/next\\001' " + REFUSED_SHAPE)
        self.assertEqual(os.path.exists(self.home), False)

    def test_a_ref_or_path_of_the_wrong_shape_is_refused_before_the_home_is_made(self):
        cases = (("--project", self.h.root, "--profile-ref", "HEAD"),
                 ("--project", self.h.root, "--profile-ref", "refs/heads/next"),
                 ("--project", self.h.root, "--profile-ref", "next"),
                 ("--project", self.h.root, "--profile-ref", "refs/remotes/origin/next/x y"),
                 ("--project", self.h.root, "--profile-ref", "refs/remotes/origin/next", "--profile-path", "/abs"),
                 ("--project", self.h.root, "--profile-ref", "refs/remotes/origin/next", "--profile-path", "a/../b"))
        for args, refused in zip(cases, ("--profile-ref HEAD", "--profile-ref refs/heads/next", "--profile-ref next",
                                         "--profile-ref refs/remotes/origin/next/x\\ y", "--profile-path /abs",
                                         "--profile-path a/../b")):
            with self.subTest(args=args):
                run = self.install(*args)
                self.assertEqual((run.code, run.stdout), (2, ""))
                self.assertEqual(run.stderr, "install: %s %s" % (
                    refused, REFUSED_SHAPE if "ref" in refused else "is refused: a relative path inside the "
                                                             "repository\n"))
                self.assertEqual(run.trace, ["bash ~/tmp/src/install.sh " + " ".join(
                    arg.replace(self.h.home, "~") for arg in args)] + SRC_TRACE)
                self.assertEqual(os.path.exists(self.home), False)

    def test_project_without_a_ref_or_with_force_is_usage_and_nothing_is_made(self):
        cases = (("--project", self.h.root),
                 ("--project", self.h.root, "--force", "--profile-ref", "refs/remotes/origin/next"),
                 ("--project", self.h.root, "--profile-ref", "refs/remotes/origin/next", "--force"),
                 ("--project", self.h.root, "--profile-ref", "refs/remotes/origin/next", "--profile-path"),
                 ("--profile-ref", "refs/remotes/origin/next"),
                 ("--project", self.h.root, "--profile-ref"))
        for args in cases:
            with self.subTest(args=args):
                run = self.install(*args)
                self.assertEqual((run.code, run.stdout), (2, ""))
                self.assertEqual(run.stderr, USAGE_LINE)
                self.assertEqual(run.trace, ["bash ~/tmp/src/install.sh " + " ".join(
                    arg.replace(self.h.home, "~") for arg in args)] + SRC_TRACE)
                self.assertEqual(os.path.exists(self.home), False)

    def test_a_folder_that_is_no_repository_is_refused_by_the_loader(self):
        run = self.install("--project", os.path.join(self.h.home, "tmp"), "--profile-ref", "refs/remotes/origin/next")
        self.assertEqual((run.code, run.stdout), (4, ""))
        self.assertIn("profile: ~/tmp is not a git worktree: fatal: not a git repository", run.stderr)
        self.assertEqual(os.path.exists(self.home), False)

    def test_a_project_in_a_path_holding_a_space_or_a_colon_is_refused_by_the_loader_and_no_home_is_made(self):
        """The home takes the project's path: one under a path with whitespace or ':' in it is refused by the loader
        (the scripts pass the home as one word and put its venv on PATH), and install.sh stops with the loader's exit
        code before it makes anything."""
        for name, character in (("with space", "' '"), ("with:colon", "':'")):
            with self.subTest(project=name):
                project = os.path.join(self.h.home, "Projects", name)
                os.mkdir(project)
                self.h.git(project, "init", "-q", "-b", "main")
                shown = "~/Projects/" + name
                run = self.install("--project", project, "--profile-ref", "refs/remotes/origin/next")
                self.assertEqual((run.code, run.stdout), (4, ""))
                self.assertEqual(run.stderr, "profile: home %s/.factory holds %s: a home path holds neither "
                                 "whitespace nor ':' (the scripts pass it as one word and put its venv on PATH); move "
                                 "the project, or set FACTORY_HOME to a path without either\n" % (shown, character))
                self.assertEqual(run.trace, ["bash ~/tmp/src/install.sh --project %s --profile-ref "
                                             "refs/remotes/origin/next" % shown,
                                             *SRC_TRACE, "python3 -I ~/tmp/src/profile.py home --worktree %s" % shown,
                                             "git -C %s rev-parse --path-format=absolute --git-common-dir" % shown])
                self.assertEqual(os.listdir(project), [".git"])

    def copy_in_a_linked_worktree(self, folder="wt-tool"):
        """A copy of install.sh (with profile.py, profile.sh and two scripts to link) under a linked worktree."""
        wt = os.path.join(self.h.root, folder)
        self.h.git(self.h.root, "worktree", "add", "-q", "-b", "tool", wt, "origin/next")
        scripts = os.path.join(wt, "pipeline")
        os.makedirs(scripts)
        for name in COPIES:
            shutil.copy(os.path.join(HERE, name), scripts)
        for name in ("one.sh", "two.py"):
            self.h._write("Projects/example.git/%s/pipeline/%s" % (folder, name), FILES[name])
        return os.path.join(scripts, "install.sh")

    def test_a_git_that_cannot_answer_for_the_scripts_own_folder_is_a_refusal(self):
        """No repository where the script sits is not "not a linked worktree": the script cannot tell, so it refuses,
        in both modes, before anything is made or linked."""
        norepo = os.path.join(self.h.home, "tmp", "norepo")
        os.makedirs(norepo)
        for name in COPIES:
            shutil.copy(os.path.join(HERE, name), norepo)
        bash = os.path.join(self.h.home, "bin", "bash")
        dest = self.h.pipeline
        before = sorted(os.listdir(dest))
        default = os.path.join(self.h.home, DEFAULT)
        for args in (["--project", self.h.root, "--profile-ref", "refs/remotes/origin/next"], []):
            with self.subTest(args=args):
                run = Run(self.h, subprocess.run([bash, os.path.join(norepo, "install.sh"), *args], cwd=self.h.home,
                                                env=self.h.env(), capture_output=True, text=True, timeout=60))
                self.h.forget_trace()
                self.assertEqual((run.code, run.stdout), (2, ""))
                self.assertEqual(run.stderr.startswith("install: cannot tell whether ~/tmp/norepo is a linked worktree: "
                                                    "fatal: not a git repository"), True, run.stderr)  # git names the mount
                self.assertTrue(run.stderr.endswith("; run install.sh from the live checkout\n"), run.stderr)
                self.assertEqual((os.path.exists(self.home), sorted(os.listdir(dest)), os.path.exists(default)),
                                 (False, before, False))

    def test_a_home_that_is_a_symlink_or_owned_by_another_user_is_refused_and_left_alone(self):
        elsewhere = os.path.join(self.h.home, "tmp", "elsewhere")
        os.makedirs(elsewhere)
        self.bare("--profile-ref", "refs/remotes/origin/next")
        # Another account owns the home: `id -u` answers for it, since no test can chown to another user.
        stub = os.path.join(self.h.home, "bin", "id")
        write_executable(stub, "#!/bin/bash\n# Stub id: this is someone else.\necho 4242\n")
        self.addCleanup(lambda: os.path.lexists(stub) and os.remove(stub))
        run = self.bare("--profile-ref", "refs/remotes/origin/next")
        self.assertEqual((run.code, run.stdout), (1, ""))
        self.assertEqual(run.stderr, "install: home %s is owned by uid %d, not 4242: chown it to the account that "
                         "runs it\n" % (SHOWN, os.stat(self.home).st_uid))
        os.remove(stub)
        self.assertIn("ok        home " + SHOWN, self.bare("--profile-ref", "refs/remotes/origin/next").stdout)
        # The home as a link to a folder: refused before anything is written into the folder it points at.
        shutil.rmtree(self.home)
        os.symlink(elsewhere, self.home)
        run = self.bare("--profile-ref", "refs/remotes/origin/next")
        self.assertEqual((run.code, run.stdout), (1, ""))
        self.assertEqual(run.stderr, "install: home %s is a symbolic link: the home is a folder of its own, never a "
                         "link to one\n" % SHOWN)
        self.assertEqual((os.path.islink(self.home), os.listdir(elsewhere)), (True, []))

    def test_a_dangling_symlink_for_the_home_s_files_is_refused_and_nothing_is_written_through_it(self):
        elsewhere = os.path.join(self.h.home, "tmp", "elsewhere")
        os.makedirs(elsewhere)
        self.bare("--profile-ref", "refs/remotes/origin/next")
        whole = {".gitignore": "*\n", "source.toml": 'ref = "refs/remotes/origin/next"\n'}
        for name in (".gitignore", "source.toml"):
            with self.subTest(file=name):
                path, target = os.path.join(self.home, name), os.path.join(elsewhere, name)
                os.remove(path)
                os.symlink(target, path)  # dangling: a write through it would create the target
                run = self.bare("--profile-ref", "refs/remotes/origin/next")
                # The home passed first, and for source.toml so did the restored .gitignore.
                passed = "ok        home %s\n" % SHOWN + ("ok        %s/.gitignore\n" % SHOWN if name == "source.toml" else "")
                self.assertEqual((run.code, run.stdout), (1, passed))
                self.assertEqual(run.stderr, LINK_MESSAGE % name)
                self.assertEqual((os.path.islink(path), os.path.lexists(target)), (True, False))
                os.remove(path)
                self.h._write("Projects/example.git/.factory/" + name, whole[name])
        self.assertEqual(self.bare("--profile-ref", "refs/remotes/origin/next").pin(), HOME_AGAIN)

    def test_a_gitignore_holding_more_than_a_star_is_refused_and_left_alone(self):
        os.mkdir(self.home, 0o700)
        star = os.path.join(self.home, ".gitignore")
        for text in ("*\n!keys\n", "", " *\n", "*\r\n"):
            with self.subTest(gitignore=text):
                self.h._write("Projects/example.git/.factory/.gitignore", text)
                run = self.bare("--profile-ref", "refs/remotes/origin/next")
                self.assertEqual((run.code, run.stdout), (1, "ok        home %s\n" % SHOWN))  # the home passed first
                self.assertEqual(run.stderr, "install: %s/.gitignore exists and does not hold exactly *: the home must "
                                 "ignore itself\n" % SHOWN)
                with open(star, "rb") as handle:  # bytes: a text read would hide the \r
                    self.assertEqual(handle.read(), text.encode("utf-8"))
                self.assertEqual(os.path.exists(os.path.join(self.home, "source.toml")), False)
        for text in ("*\n", "*", "*\n\n"):  # the star alone, with or without trailing newlines: the file it writes
            with self.subTest(gitignore=text):
                self.h._write("Projects/example.git/.factory/.gitignore", text)
                self.assertIn("ok        %s/.gitignore" % SHOWN, self.bare("--profile-ref", "refs/remotes/origin/next").stdout)

    def test_git_dir_or_a_pipeline_dir_naming_the_default_folder_cannot_skip_the_linked_worktree_check(self):
        """Either would let a worktree's copy link into the real destination: the first by answering for another
        repository, the second by naming the very folder the check protects (here made, with a file in it)."""
        script = self.copy_in_a_linked_worktree()
        bash = os.path.join(self.h.home, "bin", "bash")
        dest = os.path.join(self.h.home, DEFAULT)
        self.h._write(DEFAULT + "/notes.txt", "per-delivery state\n")
        before = sorted(os.listdir(dest))
        for extra in ({"GIT_DIR": self.h.root}, {"PIPELINE_DIR": dest}, {"PIPELINE_DIR": dest + os.sep}):
            with self.subTest(**extra):
                run = Run(self.h, subprocess.run([bash, script], cwd=self.h.home, env=self.h.env(**extra),
                                                capture_output=True, text=True, timeout=60))
                self.h.forget_trace()
                self.assertEqual((run.code, run.stdout), (2, ""))
                self.assertEqual(run.stderr, LINKED)
                self.assertEqual(sorted(os.listdir(dest)), before)

    def test_from_a_linked_worktree_the_script_refuses_unless_pipeline_dir_is_set(self):
        script = self.copy_in_a_linked_worktree()
        bash = os.path.join(self.h.home, "bin", "bash")
        default = os.path.join(self.h.home, DEFAULT)
        run = Run(self.h, subprocess.run([bash, script], cwd=self.h.home, env=self.h.env(), capture_output=True,
                                        text=True, timeout=60))
        self.h.forget_trace()
        self.assertEqual((run.code, run.stdout), (2, ""))
        self.assertEqual(run.stderr, LINKED)
        self.assertEqual(run.trace, ["bash ~/Projects/example.git/wt-tool/pipeline/install.sh",
                                     "git -C ~/Projects/example.git/wt-tool/pipeline rev-parse "
                                     "--path-format=absolute --git-common-dir --git-dir"])
        self.assertEqual(os.path.exists(default), False)  # nothing linked, nothing moved to it
        # With PIPELINE_DIR, as the tests of the link mode do, the same copy links into the named folder.
        target = os.path.join(self.h.home, "tmp", "dest-tool")
        process = subprocess.run([bash, script], cwd=self.h.home, env=self.h.env(PIPELINE_DIR=target),
                                 capture_output=True, text=True, timeout=60)
        self.assertEqual((process.returncode, process.stderr), (0, ""), process.stdout)
        self.assertEqual(sorted(os.listdir(target)), ["one.sh", "profile.py", "profile.sh", "two.py"])

    def test_a_worktree_named_live_of_a_plain_repository_is_refused(self):
        """The name alone does not make a live checkout: the owning repository must be bare."""
        plain = os.path.join(self.h.home, "plain")
        os.makedirs(plain)
        self.h.git(plain, "init", "-q", "-b", "main")
        self.h.git(plain, "commit", "-q", "--allow-empty", "-m", "first")
        live = os.path.join(plain, "live")
        self.h.git(plain, "worktree", "add", "-q", "--detach", live)
        scripts = os.path.join(live, "pipeline")
        os.makedirs(scripts)
        for name in COPIES:
            shutil.copy(os.path.join(HERE, name), scripts)
        bash = os.path.join(self.h.home, "bin", "bash")
        run = subprocess.run([bash, os.path.join(scripts, "install.sh")], cwd=self.h.home, env=self.h.env(),
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertIn("is a linked worktree", run.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.h.home, DEFAULT)))

    def test_the_linked_worktree_named_live_of_a_bare_repository_is_the_live_checkout(self):
        """The bare repository's layout keeps its live checkout as the linked worktree `live`: the check lets it
        through, and links into the default folder."""
        script = self.copy_in_a_linked_worktree("live")
        bash = os.path.join(self.h.home, "bin", "bash")
        run = subprocess.run([bash, script], cwd=self.h.home, env=self.h.env(), capture_output=True, text=True,
                             timeout=60)
        self.assertEqual((run.returncode, run.stderr), (0, ""), run.stdout)
        self.assertIn("linked    one.sh", run.stdout)


class InstallMigrationTest(HarnessTest):
    """The one-time move (job project-agnostic): the folder the scripts were linked into before the tool was renamed
    is moved to the default folder and a link is left at the old path, once, when the old one exists, the default
    one does not and PIPELINE_DIR names nothing else. Recorded on a fresh HOME under the temporary one (the
    harness's own holds the links the other tests run through), from the copy in ~/tmp/src, a plain repository."""

    MOVED = record("""\
exit 0
--- stdout
@MOVED@
linked    one.sh
linked    profile.sh
linked    two.py
--- stderr
--- trace
bash ~/tmp/src/install.sh
git -C ~/tmp/src rev-parse --path-format=absolute --git-common-dir --git-dir
""", MOVED=MOVED)

    def setUp(self):
        super().setUp()
        self.src = os.path.join(self.h.home, "tmp", "src")
        os.makedirs(self.src)
        for name in ("install.sh", "profile.sh"):
            shutil.copy(os.path.join(HERE, name), self.src)
        for name in ("one.sh", "two.py"):
            self.h._write("tmp/src/" + name, FILES[name])
        self.h.git(self.src, "init", "-q")
        self.moved = os.path.join(self.h.home, "moved")  # the fresh HOME
        self.h._write("moved/" + OLD + "/notes.txt", "per-delivery state\n")
        self.old = os.path.join(self.moved, OLD)
        self.new = os.path.join(self.moved, DEFAULT)

    def install(self, **extra):
        process = subprocess.run([os.path.join(self.h.home, "bin", "bash"), os.path.join(self.src, "install.sh")],
                                 cwd=self.h.home, env=self.h.env(HOME=self.moved, **extra), capture_output=True,
                                 text=True, timeout=60)
        run = Run(self.h, process)
        self.h.forget_trace()
        return run

    def listing(self, folder):
        return sorted(os.listdir(folder)) if os.path.isdir(folder) else None

    def test_the_old_folder_is_moved_and_a_link_left_at_its_path_once(self):
        self.assertEqual(self.install().pin(), self.MOVED)
        self.assertEqual((os.path.islink(self.old), os.readlink(self.old)), (True, self.new))
        self.assertEqual(self.listing(self.new), ["notes.txt", "one.sh", "profile.sh", "two.py"])  # state came too
        with open(os.path.join(self.new, "notes.txt")) as handle:
            self.assertEqual(handle.read(), "per-delivery state\n")
        again = self.install()  # the old path is a link and the new folder exists: nothing is moved
        self.assertEqual((again.code, again.stdout), (0, "ok        one.sh\nok        profile.sh\nok        two.py\n"))
        self.assertEqual((os.path.islink(self.old), self.listing(self.new)),
                         (True, ["notes.txt", "one.sh", "profile.sh", "two.py"]))

    def test_with_both_folders_present_nothing_is_moved_or_merged(self):
        self.h._write("moved/" + DEFAULT + "/state.json", "{}\n")
        run = self.install()
        self.assertEqual((run.code, run.stdout), (0, "linked    one.sh\nlinked    profile.sh\nlinked    two.py\n"),
                         run.pin())
        self.assertEqual((self.listing(self.old), self.listing(self.new)),
                         (["notes.txt"], ["one.sh", "profile.sh", "state.json", "two.py"]))

    def test_another_folder_named_leaves_the_old_one_where_it_is(self):
        elsewhere = os.path.join(self.moved, "elsewhere")
        run = self.install(PIPELINE_DIR=elsewhere)
        self.assertEqual((run.code, run.stdout), (0, "linked    one.sh\nlinked    profile.sh\nlinked    two.py\n"))
        self.assertEqual((self.listing(self.old), self.listing(elsewhere), os.path.lexists(self.new)),
                         (["notes.txt"], ["one.sh", "profile.sh", "two.py"], False))

    def stub(self, name, refusing, condition):
        """A stub `name` first on PATH that refuses the call whose arguments match the shell test `condition`, with the
        tool's own error on stderr naming the last argument (`$path`); every other call runs the real one. Removed
        with the test."""
        path = os.path.join(self.h.home, "bin", name)
        write_executable(path, "\n".join([
            "#!/bin/bash",
            "# Stub %s: cannot %s; anything else runs the real one." % (name, refusing),
            "path=${*: -1}",
            'if [[ %s ]]; then echo "%s: stub: cannot %s $path" >&2; exit 1; fi' % (condition, name, refusing),
            'exec %s "$@"' % tool(name)]) + "\n")
        self.addCleanup(lambda: os.path.lexists(path) and os.remove(path))
        return path

    def test_a_link_at_the_old_path_that_cannot_be_made_puts_the_folder_back_nothing_lost(self):
        """The move happened, then the link at the old path is refused: the folder is moved back to the old path as it
        was (its state came along), nothing is linked, the script exits 1 and says so. With the link working again the
        next run makes the move and the link, and the state is still there."""
        self.stub("ln", "make a link at the old path", "$1 == -s && $3 == */.cache/software-factory")  # its target
        run = self.install()
        self.assertEqual(run.pin(), PUT_BACK % (OLD, OLD))
        self.assertEqual((os.path.isdir(self.old), os.path.islink(self.old), self.listing(self.old)),
                         (True, False, ["notes.txt"]))
        self.assertEqual(os.path.lexists(self.new), False)
        with open(os.path.join(self.old, "notes.txt")) as handle:
            self.assertEqual(handle.read(), "per-delivery state\n")
        os.remove(os.path.join(self.h.home, "bin", "ln"))
        self.assertEqual(self.install().pin(), self.MOVED)  # the move and the link: nothing of the folder was lost
        self.assertEqual((os.path.islink(self.old), os.readlink(self.old), self.listing(self.new)),
                         (True, self.new, ["notes.txt", "one.sh", "profile.sh", "two.py"]))

    def test_when_the_folder_cannot_be_put_back_either_the_refusal_says_where_it_is_nothing_lost(self):
        """The link is refused and the put-back fails too (a full disk): the script used to exit on the failed mv
        with no word of its own. It exits 1 naming the folder where it is; nothing is linked. With both working again
        the next run links into that folder, and the state is still there."""
        self.stub("ln", "make a link at the old path", "$1 == -s && $3 == */.cache/software-factory")  # its target
        self.stub("mv", "put the folder back", "$1 == -- && $2 == */.cache/software-factory")  # its source
        run = self.install()
        self.assertEqual(run.pin(), NOT_PUT_BACK % (OLD, OLD, OLD, DEFAULT))
        self.assertEqual((os.path.lexists(self.old), self.listing(self.new)), (False, ["notes.txt"]))
        with open(os.path.join(self.new, "notes.txt")) as handle:
            self.assertEqual(handle.read(), "per-delivery state\n")
        os.remove(os.path.join(self.h.home, "bin", "ln"))
        os.remove(os.path.join(self.h.home, "bin", "mv"))
        again = self.install()  # the old path is gone: nothing to move; the links go into the folder as it is
        self.assertEqual((again.code, again.stdout), (0, "linked    one.sh\nlinked    profile.sh\nlinked    two.py\n"))
        self.assertEqual((os.path.lexists(self.old), self.listing(self.new)),
                         (False, ["notes.txt", "one.sh", "profile.sh", "two.py"]))


if __name__ == "__main__":
    unittest.main()
