"""delivery_dir.sh SLUG: the folder of one delivery's files. With `evidence.deliveries = "store"` it is
`<root>/<tree>/<attempts>/SLUG/work`, made with the default mode (never the evidence root); otherwise `paths.work`.
The mode is read from the exported key at each call, so a caller that sets the variable for one call gets the other
folder. One line and exit 2 for a slug that is not one plain word, a root that is not a folder, a folder that
resolves outside the tree, and a call with no profile loaded. The profile is the caller's to load (factory_load)."""
import os
import shutil
import subprocess
import unittest
from unittest import mock

import test_support
from test_support import HarnessTest

LOAD = '. "$1/profile.sh"; factory_load "$2"; shift 2; exec "$@"'


def store_profile(harness, line='deliveries = "store"'):
    """The example profile with one more key in its [evidence] table, as the pinned profile of the fixture project."""
    real = test_support.fixture_text

    def text(name):
        return real(name).replace('attempts = "Metadata/attempts"', 'attempts = "Metadata/attempts"\n' + line, 1)

    with mock.patch.object(test_support, "fixture_text", text):
        harness.use_profile()


class DeliveryDirTest(HarnessTest):
    def call(self, *args, env=(), **extra):
        """The helper with the profile loaded as a step script loads it; `env` is NAME=VALUE for this call alone."""
        h = self.h
        argv = [h.real["bash"], "-c", LOAD, "x", os.path.join(h.tool, "pipeline"), h.wt, "env", *env,
                os.path.join(h.tool, "pipeline", "delivery_dir.sh"), *args]
        return subprocess.run(argv, cwd=h.home, env=h.env(**extra), capture_output=True, text=True, check=False)

    def folder(self, slug="fx"):
        return os.path.join(os.path.realpath(self.h.tree), "Metadata", "attempts", slug, "work")

    def test_the_store_mode_prints_and_makes_the_work_folder_of_the_attempt(self):
        store_profile(self.h)
        run = self.call("fx")
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, self.folder() + "\n", ""))
        self.assertTrue(os.path.isdir(self.folder()))

    def test_the_default_mode_prints_paths_work_and_makes_nothing(self):
        run = self.call("fx")
        self.assertEqual((run.returncode, run.stdout, os.path.exists(self.folder())),
                         (0, self.h.pipeline + "\n", False))

    def test_the_exported_key_set_for_one_call_wins_over_the_profile(self):
        run = self.call("fx", env=("FACTORY_EVIDENCE_DELIVERIES=store",))
        self.assertEqual((run.returncode, run.stdout), (0, self.folder() + "\n"))
        store_profile(self.h)
        run = self.call("fx", env=("FACTORY_EVIDENCE_DELIVERIES=work",))
        self.assertEqual((run.returncode, run.stdout), (0, self.h.pipeline + "\n"))

    def test_the_folder_gets_the_default_mode_of_the_caller(self):
        store_profile(self.h)
        self.call("fx", env=("FACTORY_EVIDENCE_DELIVERIES=store",))
        umask = os.umask(0)
        os.umask(umask)
        self.assertEqual(os.stat(self.folder()).st_mode & 0o777, 0o777 & ~umask)

    def test_a_second_call_finds_the_folder_and_prints_the_same_path(self):
        store_profile(self.h)
        self.assertEqual(self.call("fx").stdout, self.call("fx").stdout)

    def refused(self, run, word):
        self.assertEqual((run.returncode, run.stdout), (2, ""))
        self.assertEqual(len(run.stderr.splitlines()), 1, run.stderr)
        self.assertIn(word, run.stderr)

    def test_a_slug_that_is_not_one_plain_word_is_refused_and_nothing_is_made(self):
        store_profile(self.h)
        attempts = os.path.join(self.h.tree, "Metadata", "attempts")
        before = sorted(os.listdir(attempts))
        for slug in ("..", ".", ".x", "a/b", "../x", "/abs", "", "-x", "a b", "a\nb"):
            with self.subTest(slug=slug):
                self.refused(self.call(slug), "delivery_dir:")
        self.assertEqual(sorted(os.listdir(attempts)), before)
        self.assertEqual(os.listdir(os.path.dirname(self.h.tree)), ["example"])

    def test_the_default_mode_takes_a_slug_with_a_leading_dot_as_new_delivery_does(self):
        run = self.call(".x")
        self.assertEqual((run.returncode, run.stdout.strip()), (0, self.h.pipeline))
        store_profile(self.h)
        self.assertEqual(self.call("x.y_z-1").returncode, 0)

    def test_a_missing_evidence_root_is_refused_and_not_made(self):
        store_profile(self.h)
        shutil.rmtree(os.path.dirname(self.h.tree))
        self.refused(self.call("fx"), "evidence root")
        self.assertFalse(os.path.exists(os.path.dirname(self.h.tree)))

    def test_an_evidence_root_that_is_a_file_is_refused(self):
        store_profile(self.h)
        root = os.path.dirname(self.h.tree)
        shutil.rmtree(root)
        with open(root, "w"):
            pass
        self.refused(self.call("fx"), "evidence root")

    def test_a_delivery_folder_that_is_a_link_out_of_the_tree_is_refused_and_the_outside_is_untouched(self):
        store_profile(self.h)
        outside = os.path.join(self.h.home, "outside")
        os.makedirs(outside)
        os.symlink(outside, os.path.join(self.h.tree, "Metadata", "attempts", "evil"))
        self.refused(self.call("evil"), "outside")
        self.assertEqual(os.listdir(outside), [])
        os.makedirs(os.path.join(self.h.tree, "Metadata", "attempts", "half"))
        os.symlink(outside, os.path.join(self.h.tree, "Metadata", "attempts", "half", "work"))
        self.refused(self.call("half"), "outside")
        self.assertEqual(os.listdir(outside), [])

    def test_a_bad_mode_value_or_no_profile_is_refused(self):
        self.refused(self.call("fx", env=("FACTORY_EVIDENCE_DELIVERIES=elsewhere",)), "evidence.deliveries")
        bare = subprocess.run([os.path.join(self.h.tool, "pipeline", "delivery_dir.sh"), "fx"], cwd=self.h.home,
                              env=self.h.env(), capture_output=True, text=True, check=False)
        self.refused(bare, "profile")

    def test_the_wrong_number_of_arguments_is_refused(self):
        self.refused(self.call(), "usage")
        self.refused(self.call("a", "b"), "usage")


if __name__ == "__main__":
    unittest.main()
