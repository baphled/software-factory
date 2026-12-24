"""new-delivery.sh on the stub harness (test_support.py): it copies the four blank templates of templates/ into the
profile's work folder under the names the step scripts read (`<slug>-body.md`, `-task.txt`, `-findings.json`,
`-msg.txt`), refuses a slug that has any of them already, and writes nothing else. The work folder is the profile's
(`paths.work`), found from the worktree or, with none given, from FACTORY_HOME."""
import json
import os
import shutil
import unittest

from test_delivery_dir import store_profile
from test_support import HERE, HarnessTest

NAMES = ("body.md", "task.txt", "findings.json", "msg.txt")
TEMPLATES = os.path.join(os.path.dirname(HERE), "templates")


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


class TemplatesTest(unittest.TestCase):
    def test_the_repository_holds_exactly_the_four_templates_and_the_admission_caller(self):
        self.assertEqual(sorted(n for n in os.listdir(TEMPLATES) if os.path.isfile(os.path.join(TEMPLATES, n))),
                         sorted(NAMES + ('merge-admission-result-caller.yml', 'plan-review-structure.txt')))

    def test_the_findings_template_is_the_empty_list_the_signer_takes(self):
        self.assertEqual(json.loads(read(os.path.join(TEMPLATES, "findings.json"))), [])

    def test_the_message_template_opens_with_a_conventional_subject_line(self):
        self.assertRegex(read(os.path.join(TEMPLATES, "msg.txt")).splitlines()[0], r"^[a-z]+(\([^)]+\))?: ")

    def test_the_body_and_task_templates_say_what_each_step_reads_them_for(self):
        self.assertIn("trailer", read(os.path.join(TEMPLATES, "body.md")))
        self.assertIn("file:line", read(os.path.join(TEMPLATES, "task.txt")))


class NewDeliveryTest(HarnessTest):
    def made(self, slug="fx"):
        return sorted(name for name in os.listdir(self.h.pipeline) if name.startswith(slug + "-"))

    def test_it_copies_the_four_templates_under_the_names_the_scripts_read(self):
        run = self.h.run("new-delivery.sh", "fresh", self.h.wt)
        self.assertEqual((run.code, run.stderr, self.made("fresh")),
                         (0, "", sorted("fresh-" + name for name in NAMES)))
        for name in NAMES:
            self.assertEqual(read(os.path.join(self.h.pipeline, "fresh-" + name)),
                             read(os.path.join(TEMPLATES, name)), name)

    def test_it_names_each_file_it_made_and_the_next_step(self):
        run = self.h.run("new-delivery.sh", "fresh", self.h.wt)
        lines = run.stdout.splitlines()
        self.assertEqual(lines[:4], ["made ~/.cache/example-pipeline/fresh-" + name for name in NAMES])
        self.assertIn("delivery_status.py", lines[-1])

    def test_a_slug_with_a_leading_dot_is_still_made_in_the_work_folder(self):
        run = self.h.run("new-delivery.sh", ".x", self.h.wt)
        self.assertEqual((run.code, self.made(".x")), (0, sorted(".x-" + name for name in NAMES)))

    def test_with_no_worktree_the_home_is_found_from_FACTORY_HOME(self):
        run = self.h.run("new-delivery.sh", "fresh", FACTORY_HOME=self.h.factory)
        self.assertEqual((run.code, self.made("fresh")), (0, sorted("fresh-" + name for name in NAMES)))

    def test_it_refuses_a_slug_that_has_any_of_the_files_and_changes_nothing(self):
        with open(os.path.join(self.h.pipeline, "fresh-task.txt"), "w") as handle:
            handle.write("mine\n")
        run = self.h.run("new-delivery.sh", "fresh", self.h.wt)
        self.assertEqual((run.code, run.stdout, self.made("fresh"), read(os.path.join(self.h.pipeline, "fresh-task.txt"))),
                         (1, "", ["fresh-task.txt"], "mine\n"))
        self.assertIn("fresh-task.txt exists", run.stderr)

    def test_it_refuses_a_slug_that_is_missing_or_is_not_one_word_of_a_file_name(self):
        for args in ((), ("a/b", self.h.wt), (".", self.h.wt), ("..", self.h.wt), ("-x", self.h.wt), ("a b", self.h.wt), ("", self.h.wt)):
            with self.subTest(args=args):
                run = self.h.run("new-delivery.sh", *args)
                self.assertEqual((run.code, run.stdout), (2, ""))
                self.assertIn("usage: new-delivery.sh SLUG [WORKTREE]", run.stderr)
        self.assertEqual(self.made("a"), [])

    def test_a_worktree_with_no_profile_is_refused_by_the_loader(self):
        run = self.h.run("new-delivery.sh", "fresh", self.h.home)
        self.assertEqual((run.code, self.made("fresh")), (4, []))


class StoreNewDeliveryTest(HarnessTest):
    """With evidence.deliveries = "store" the four files are made in the delivery's folder of the store."""

    def setUp(self):
        super().setUp()
        store_profile(self.h)
        self.folder = os.path.join(os.path.realpath(self.h.tree), "Metadata", "attempts", "fresh", "work")

    def test_the_four_files_land_in_the_store_folder_and_nothing_in_the_work_folder(self):
        run = self.h.run("new-delivery.sh", "fresh", self.h.wt)
        self.assertEqual((run.code, run.stderr), (0, ""))
        self.assertEqual(sorted(os.listdir(self.folder)), sorted(NAMES))
        for name in NAMES:
            self.assertEqual(read(os.path.join(self.folder, name)), read(os.path.join(TEMPLATES, name)), name)
        self.assertEqual([n for n in os.listdir(self.h.pipeline) if n.startswith("fresh")], [])
        umask = os.umask(0)
        os.umask(umask)
        self.assertEqual(os.stat(os.path.join(self.folder, "body.md")).st_mode & 0o777, 0o666 & ~umask)

    def test_the_next_line_says_the_step_scripts_still_read_the_work_folder(self):
        run = self.h.run("new-delivery.sh", "fresh", self.h.wt)
        self.assertIn("still read paths.work", run.stdout.splitlines()[-1])

    def test_a_slug_with_a_leading_dot_is_refused_in_the_store(self):
        run = self.h.run("new-delivery.sh", ".x", self.h.wt)
        self.assertEqual((run.code, run.stdout), (2, ""))
        self.assertIn("hidden", run.stderr)

    def test_one_of_the_four_present_means_none_is_written_in_the_store(self):
        os.makedirs(self.folder)
        with open(os.path.join(self.folder, "task.txt"), "w") as handle:
            handle.write("mine\n")
        run = self.h.run("new-delivery.sh", "fresh", self.h.wt)
        self.assertEqual((run.code, run.stdout, os.listdir(self.folder)), (1, "", ["task.txt"]))
        self.assertEqual(read(os.path.join(self.folder, "task.txt")), "mine\n")

    def test_a_slug_that_would_leave_the_tree_or_a_missing_root_writes_nothing(self):
        outside = os.path.join(self.h.home, "outside")
        os.makedirs(outside)
        os.symlink(outside, os.path.join(self.h.tree, "Metadata", "attempts", "fresh"))
        run = self.h.run("new-delivery.sh", "fresh", self.h.wt)
        self.assertEqual((run.code, os.listdir(outside)), (2, []))
        os.unlink(os.path.join(self.h.tree, "Metadata", "attempts", "fresh"))
        shutil.rmtree(os.path.dirname(self.h.tree))
        run = self.h.run("new-delivery.sh", "fresh", self.h.wt)
        self.assertEqual((run.code, os.path.exists(os.path.dirname(self.h.tree))), (2, False))

    def test_a_term_between_two_files_leaves_whole_files_only(self):
        # The second link of a file into place is the stub's: it sends TERM to the script and returns.
        stub = os.path.join(self.h.home, "bin", "ln")
        flag = os.path.join(self.h.home, "ln-seen")
        with open(stub, "w") as handle:
            handle.write('#!/bin/bash\nif [ -e "%s" ]; then kill -TERM $PPID; sleep 0.2; exit 0; fi\n'
                         'touch "%s"; exec %s "$@"\n' % (flag, flag, shutil.which("ln")))
        os.chmod(stub, 0o755)
        run = self.h.run("new-delivery.sh", "fresh", self.h.wt)
        self.assertNotEqual(run.code, 0)
        self.assertEqual(sorted(os.listdir(self.folder)), ["body.md"])
        self.assertEqual(read(os.path.join(self.folder, "body.md")), read(os.path.join(TEMPLATES, "body.md")))


if __name__ == "__main__":
    unittest.main()
