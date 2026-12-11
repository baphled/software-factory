"""new-delivery.sh on the stub harness (test_support.py): it copies the four blank templates of templates/ into the
profile's work folder under the names the step scripts read (`<slug>-body.md`, `-task.txt`, `-findings.json`,
`-msg.txt`), refuses a slug that has any of them already, and writes nothing else. The work folder is the profile's
(`paths.work`), found from the worktree or, with none given, from FACTORY_HOME."""
import json
import os
import unittest

from test_support import HERE, HarnessTest

NAMES = ("body.md", "task.txt", "findings.json", "msg.txt")
TEMPLATES = os.path.join(os.path.dirname(HERE), "templates")


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


class TemplatesTest(unittest.TestCase):
    def test_the_repository_holds_exactly_the_four_templates_and_the_admission_caller(self):
        self.assertEqual(sorted(n for n in os.listdir(TEMPLATES) if os.path.isfile(os.path.join(TEMPLATES, n))),
                         sorted(NAMES + ('merge-admission-result-caller.yml',)))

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


if __name__ == "__main__":
    unittest.main()
