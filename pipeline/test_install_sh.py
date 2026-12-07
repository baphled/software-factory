"""install.sh as it runs today, recorded not designed (7 December 2026): the commands it runs in order, what it
prints and how it exits, for a fresh directory, a second run, a target it must refuse, --force, and a bad argument,
on the stub harness in test_support.py. No real link is touched: the script runs from a copy in a temporary source
(the links point there) against PIPELINE_DIR, a temporary destination; the real ~/.cache/flowstate-pipeline is never
named. A change to install.sh changes these records on purpose.

What the fixture gives it: `~/tmp/src/` with a copy of install.sh, `one.sh`, `two.py`, a `test_skip.py` it must skip
and a `notes.txt` it never looks at; `~/tmp/dest/` as the destination. The `date` stub answers 2026-12-07, so the
backup folder's name is the same every run. `readlink`, `cmp`, `mkdir`, `cp` and `ln` are the real ones and leave no
trace line.
"""
import os
import shutil
import subprocess
import unittest

from test_support import HERE, HarnessTest, Run, record

FILES = {"one.sh": "#!/bin/bash\necho one\n", "two.py": "print('two')\n", "test_skip.py": "# a test\n",
         "notes.txt": "not a script\n"}
REFUSAL = ("REFUSED   %s: ~/tmp/dest/%s exists and is neither the expected symlink nor identical to the repo copy "
           "(use --force)\ninstall: some targets were refused; nothing was overwritten for them")

FRESH = record("""\
exit 0
--- stdout
linked    one.sh
linked    two.py
--- stderr
--- trace
bash ~/tmp/src/install.sh
""")
AGAIN = record("""\
exit 0
--- stdout
ok        one.sh
ok        two.py
--- stderr
--- trace
bash ~/tmp/src/install.sh
""")
REFUSED = record("""\
exit 1
--- stdout
ok        two.py
--- stderr
@REFUSAL@
--- trace
bash ~/tmp/src/install.sh
""", REFUSAL=REFUSAL % ("one.sh", "one.sh"))
FORCED = record("""\
exit 0
--- stdout
backed up one.sh -> ~/tmp/dest/backup-install-2026-12-07/
linked    one.sh
ok        two.py
--- stderr
--- trace
bash ~/tmp/src/install.sh --force
date -u +%Y%m%dT%H%M%SZ
""")
IDENTICAL_COPY = record("""\
exit 0
--- stdout
ok        one.sh
linked    two.py
--- stderr
--- trace
bash ~/tmp/src/install.sh
""")
FOREIGN_LINK = record("""\
exit 1
--- stdout
ok        one.sh
--- stderr
@REFUSAL@
--- trace
bash ~/tmp/src/install.sh
""", REFUSAL=REFUSAL % ("two.py", "two.py"))
USAGE = record("""\
exit 2
--- stdout
--- stderr
usage: install.sh [--force]
--- trace
bash ~/tmp/src/install.sh --bogus
""")


class InstallTest(HarnessTest):
    def setUp(self):
        super().setUp()
        self.src = os.path.join(self.h.home, "tmp", "src")
        self.dest = os.path.join(self.h.home, "tmp", "dest")
        os.makedirs(self.src)
        shutil.copy(os.path.join(HERE, "install.sh"), self.src)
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
        self.assertEqual(self.targets(), {"one.sh": "~/tmp/src/one.sh", "two.py": "~/tmp/src/two.py"})
        self.assertEqual(self.install().pin(), AGAIN)

    def test_a_differing_file_is_refused_and_left_as_it_is_while_the_rest_are_linked(self):
        self.install()
        self.put("one.sh", "#!/bin/bash\necho something else\n")
        self.assertEqual(self.install().pin(), REFUSED)
        self.assertEqual((self.targets()["one.sh"], sorted(os.listdir(self.dest))),
                         ("NOT A LINK", ["one.sh", "two.py"]))
        with open(os.path.join(self.dest, "one.sh")) as handle:
            self.assertEqual(handle.read(), "#!/bin/bash\necho something else\n")

    def test_force_backs_the_differing_file_up_under_the_destination_and_links_over_it(self):
        self.install()
        self.put("one.sh", "#!/bin/bash\necho something else\n")
        self.assertEqual(self.install("--force").pin(), FORCED)
        backup = os.path.join(self.dest, "backup-install-2026-12-07")
        self.assertEqual((self.targets(), sorted(os.listdir(backup))),
                         ({"one.sh": "~/tmp/src/one.sh", "two.py": "~/tmp/src/two.py"}, ["one.sh"]))
        with open(os.path.join(backup, "one.sh")) as handle:
            self.assertEqual(handle.read(), "#!/bin/bash\necho something else\n")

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


if __name__ == "__main__":
    unittest.main()
