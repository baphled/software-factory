"""Specs for front_matter.py. Keys must equal what the Dataview reader gives for every value shape (else the two
readings drift); a missing closing marker is body; `render` raises before any text; `is_job_document` opens no file."""
import builtins
import importlib
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "checks"))

import front_matter  # noqa: E402
import validate_plan  # noqa: E402
from front_matter import first_line, is_job_document, render, split  # noqa: E402

DATAVIEW = importlib.import_module("dataview")

BLOCK = '---\n{}\n---\nbody line\nsecond\n'
SHAPES = ["title: Plain text", "title: \"quoted: with colon\"", "title: 'it''s'", "n: 42", "f: 1.5", "neg: -3", "t: true",
    "f: false", "none:", "tilde: ~", "tags: [a, b, \"c, d\"]", "empty: []", "tags:\n  - one\n  - two",
    "x: value # a comment", "q: \"has # hash\"", "nested:\n  a: 1\n  b: 2", "long: 123456789012345678901234567890123",
    "esc: \"a\\nb\\tc\\\"d\"", "folded: >\n  text\n  more", "map: {a: 1}", "dash-key: v", "colon: a: b", "not a key line",
    "a: 1\n# a comment\nb: 2", "mixed:\n  - a\n  # c\n  - b"]


def dataview_keys(text):
    """What the Python Dataview reader gives for `text`."""
    end = text.find("\n---", 3)
    links = types.SimpleNamespace(front_matter=lambda _t: (text[3:end], text[end + 4:]))
    return DATAVIEW.front(text, links)


def helper_folder(folder):
    """FOLDER as the loop of install.sh leaves it: a link to every top-level pipeline/*.py and *.sh but test_* and
    install.sh; checks/ is not beside them."""
    for name in os.listdir(HERE):
        if name.endswith((".py", ".sh")) and not name.startswith("test_") and name != "install.sh":
            os.symlink(os.path.join(HERE, name), os.path.join(folder, name))
    return folder


class SplitTest(unittest.TestCase):
    def test_block_and_body_or_whole_text(self):
        self.assertEqual(split("---\na: 1\nb: x\n---\nhello\n"), ({"a": 1, "b": "x"}, "hello\n"))
        self.assertEqual(split("hello\n---\na: 1\n---\n"), ({}, "hello\n---\na: 1\n---\n"))

    def test_every_shape_matches_dataview(self):
        for shape in SHAPES:
            with self.subTest(shape=shape):
                text = BLOCK.format(shape)
                self.assertEqual(split(text)[0], dataview_keys(text))
                self.assertEqual(split(text)[1], "body line\nsecond\n")

    def test_known_values(self):
        keys = split(BLOCK.format("a: \"x # y\"\nb: [1, 'two', true]\nc:\n  - p\n  - q\nd: v # note\ne:\n  k: 1\nf:"))[0]
        self.assertEqual(keys, {"a": "x # y", "b": [1, "two", True], "c": ["p", "q"], "d": "v", "e": None, "f": None})

    def test_key_order_is_the_files(self):
        self.assertEqual(list(split(BLOCK.format("e: 1\nb: 2\nd: 3\na: 4\nc: 5"))[0]), list("ebdac"))

    def test_edges(self):
        self.assertEqual(split("---\na: 1\nbody\n"), ({}, "---\na: 1\nbody\n"))
        self.assertEqual(split(""), ({}, ""))
        self.assertEqual(split("---\na: 1\n---"), ({"a": 1}, ""))
        self.assertEqual(split("---\n---\nx\n"), ({}, "x\n"))
        self.assertEqual(split("---"), ({}, "---"))
        self.assertEqual(split("a\n---\nb: 1\n---\n"), ({}, "a\n---\nb: 1\n---\n"))
        self.assertEqual(split("----\na: 1\n---\n"), ({}, "----\na: 1\n---\n"))
        self.assertEqual(split("---\r\na: 1\r\n---\r\nx\r\n"), ({"a": 1}, "x\r\n"))

    def test_repeated_key_last_wins_like_dataview(self):
        text = BLOCK.format("a: 1\na: 2")
        self.assertEqual((split(text)[0], dataview_keys(text)), ({"a": 2}, {"a": 2}))

    def test_breaks_lines_on_newline_only_like_dataview(self):
        for odd in ("\u2028", "\x0c", "\x1c", "\r", "\x85"):
            text = "---\ntitle: a{0}b\n---\nx\n".format(odd)
            with self.subTest(odd=repr(odd)):
                self.assertEqual((split(text)[0], split(text)[1]), (dataview_keys(text), "x\n"))

    def test_first_line_same_for_both_shapes(self):
        self.assertEqual(first_line("---\na: 1\n---\npass\nmore\n"), "pass")
        self.assertEqual(first_line("pass\nmore\n"), "pass")
        self.assertEqual(first_line("---\r\na: 1\r\n---\r\npass\r\n"), "pass")
        self.assertEqual(first_line(""), "")
        self.assertEqual(first_line("---\na: 1\n---\n"), "")
        self.assertEqual(first_line("---\na: 1\nno close\n"), "---")


class RenderTest(unittest.TestCase):
    ROUND = {"title": "Plain text", "q": "a: b", "hash": "x # y", "n": 4, "neg": -2, "f": 1.25, "t": True, "off": False,
             "none": None, "word": "true", "num": "12", "nul": "null", "empty": "", "br": "[x]", "quote": 'say "hi"',
             "tags": ["a", "b, c", 3, None, "it's", "5\" x", "q'"], "two": ["it's", "b"], "three": ['5" disk', "x"], "nolist": [], "uni": "caf\u00e9", "sp": " pad "}

    def test_round_trip(self):
        text = render(self.ROUND) + "body\n"
        self.assertEqual(split(text), (self.ROUND, "body\n"))
        self.assertEqual(text.count("\n"), len(self.ROUND) + 3)
        self.assertEqual(render({"b": 1, "a": ["x", "y"]}), "---\nb: 1\na: [x, y]\n---\n")

    def test_what_it_writes_passes_the_plan_validators_one_line_rule(self):
        for value in ["?", "? x", ": x", "True", "a: b", "x # y", "", "[x]", "it's", 'say "hi"', "plain"]:
            with self.subTest(value=value):
                validate_plan._yaml("zebra", render({"zebra": value}).split("\n")[1][len("zebra: "):])
        self.assertEqual([render({"zebra": v}).split("\n")[1] for v in ("? x", "?")], ['zebra: "? x"', 'zebra: "?"'])
        items = ["a]b", "x[1]", "{y}", "c"]
        self.assertEqual(render({"zebra": items}), '---\nzebra: ["a]b", "x[1]", "{y}", c]\n---\n')

    def test_refuses_with_the_key_named_and_no_text(self):
        bad = [{"zebra": "a\nb"}, {"zebra": "a\x00b"}, {"zebra": "a\tb"}, {"zebra": "-x"}, {"zebra": ["ok", "a\nb"]}, {"zebra": ["-x"]},
               {"zebra": {"a": 1}}, {"zebra": [[1]]}, {"zebra": float("nan")}, {"zebra": float("inf")}, {"zebra": 1e30}, {"zebra": 10 ** 40},
               {"zebra": ["a,\\", "b"]}, {"zebra": "a\u2028b"}, {"zebra": "a\x85b"}, {"zebra": "a\u2029b"}, {"zebra": 10 ** 5000}, {"zebra": b"x"}, {"zebra": object()}, {"Bad": 1}, {"a_b": 1}, {"a1": 1}, {"": 1}, {"a b": 1}]
        for keys in bad:
            with self.subTest(keys=keys), self.assertRaises(ValueError) as caught:
                render({"first": "fine", **keys, "last": "fine"})
            self.assertIn(next(k for k in keys), str(caught.exception))


class JobDocumentTest(unittest.TestCase):
    YES = ["decide.md", "change.md", "check.md", "landed.md", "stopped.md", "superseded.md", "change-il1.md",
           "landed-il1.md", "plan-review-r2.md", "review-round1.md", "plan.md", "plan-r3.md", "qualification.md",
           "RUNBOOK.md", "Decide.MD"]
    NO = ["claim.md", "pr-body.md", "body.md", "attest-prompt.md", "plan-review-prompt-r2.md", "implementer-brief.md",
          "plan-brief.md", "ATTEST-PROMPT.md", "CLAIM.md", "notes/decide.md", "planner.log", "packet.json",
          "decide.md.bak", "", ".md", "a/../decide.md", "..", "../decide.md", "a\\decide.md", "dec\x00ide.md", "d\nx.md",
          "d\x7f.md", "dec..ide.md", "/decide.md", "decide.md/", "decide", "md"]

    def test_yes_and_no(self):
        for name, want in [(n, True) for n in self.YES] + [(n, False) for n in self.NO]:
            with self.subTest(name=name):
                self.assertIs(is_job_document(name), want)

    def test_raises_nothing_and_opens_nothing(self):
        def refuse(*_a, **_k):
            raise AssertionError("opened a file")
        with mock.patch.object(builtins, "open", refuse), mock.patch("io.open", refuse), mock.patch("os.open", refuse), \
                mock.patch("os.scandir", refuse), mock.patch("os.stat", refuse):
            for name in self.YES + self.NO + ["\ud800.md", "x" * 100000 + ".md", None, 7, b"a.md"]:
                self.assertIn(is_job_document(name), (True, False))


class LinkedTest(unittest.TestCase):
    """The module loaded from its link in a helper folder, as the writer of a merge record loads it."""

    def test_through_its_link_the_reader_is_loaded_beside_the_real_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(helper_folder(tmp), "front_matter.py")
            spec = importlib.util.spec_from_file_location("linked_front_matter", path)
            linked = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(linked)
            self.assertEqual(linked.split("---\nstatus: open\n---\nbody\n"), ({"status": "open"}, "body\n"))
            self.assertEqual(linked.split(linked.render({"status": "open"})), ({"status": "open"}, ""))


class NegativeTest(unittest.TestCase):
    def test_imports_only_the_standard_library(self):
        real = builtins.__import__

        def only_stdlib(name, *args, **kwargs):
            if name.split(".")[0] not in sys.stdlib_module_names | {"icm", "profile"}:
                raise ImportError("unavailable dependency: " + name)
            return real(name, *args, **kwargs)
        with mock.patch.object(builtins, "__import__", only_stdlib):
            module = importlib.reload(front_matter)
            self.assertEqual(module.split("---\na: 1\n---\n")[0], {"a": 1})

    def test_a_reader_that_cannot_load_gives_the_same_named_error_each_time(self):
        module = importlib.reload(front_matter)
        load = "importlib.machinery.SourceFileLoader.exec_module"
        for error in (SystemExit(2), ImportError("gone"), OSError("gone")):
            with mock.patch(load, side_effect=error):
                for _ in range(2):
                    with self.assertRaisesRegex(RuntimeError, "Dataview reader cannot be loaded"):
                        module.split("---\na: 1\n---\n")
        self.assertEqual(module.split("---\na: 1\n---\n")[0], {"a": 1})

    def test_a_real_file_with_no_checks_beside_it_gives_the_named_error_and_renders_no_text(self):
        module = importlib.reload(front_matter)
        with tempfile.TemporaryDirectory() as tmp:
            alone = os.path.join(tmp, "front_matter.py")
            shutil.copy(front_matter.__file__, alone)  # a real file, not a link: the realpath of a link leads back to checks/
            with mock.patch.object(module, "__file__", alone):
                for call in (lambda: module.split("---\na: 1\n---\n"), lambda: module.render({"a": 1})):
                    with self.assertRaisesRegex(RuntimeError, "Dataview reader cannot be loaded"):
                        call()
        self.assertEqual(module.split("---\na: 1\n---\n")[0], {"a": 1})

    def test_starts_no_process_and_no_thread(self):
        def refuse(*_a, **_k):
            raise AssertionError("started something")
        with mock.patch.object(subprocess, "Popen", refuse), mock.patch.object(subprocess, "run", refuse), \
                mock.patch("os.system", refuse), mock.patch("os.fork", refuse), mock.patch.object(threading.Thread, "start", refuse):
            split("---\na: 1\n---\nx")
            render({"a": 1})
            first_line("x")
            is_job_document("decide.md")

    def test_no_state_between_calls(self):
        text = "---\na: [1, 2]\nb:\n  - x\n---\nbody\n"
        calls = lambda: (split(text), render({"a": [1]}), is_job_document("claim.md"), first_line(text))  # noqa: E731
        first = calls()
        render({"z": "q"}), is_job_document("decide.md"), split("---\nz: 1\n---\n")
        self.assertEqual(calls(), first)


if __name__ == "__main__":
    unittest.main()
