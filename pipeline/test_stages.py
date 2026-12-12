"""The stage pages and their scripts agree, and the entry file routes to every page.

`stages/` holds one page per delivery step, in order: the contract of a step (Inputs, Process, Outputs, Check and
its Do NOT load line) for an agent that runs it cold. PAGES names them, each with the step scripts it is the
contract of (the first is the page's own). A step script is a `pipeline/*.sh` that loads the worktree's profile
(`factory_load`) and does not define it: that is how the code says it, so a new step script fails here until a
page owns it, and a page cannot own a helper. Every script a page or the entry file names in backticks is a file
of this repository, or the delivering project's own under `scripts/`, which a pipeline script names by literal.
Every glue file a step script names under the work folder (`$W/$K-body.md`, `$P/$k.sid`) is named in its page's
Inputs or Outputs by its suffix (`-body.md`, `.sid`), so a file a script reads is never learned from the last
delivery's leftovers. Every `FACTORY_*` name and every upper-case variable on the Environment line of a page's
Inputs is in that page's script (the page's step scripts, `release_cli.py` and the `Makefile` for page 07, the
signer for 05), or, for a `FACTORY_*` key, in `profile.sh` or `profile.py`; so a page cannot hand the caller a
variable the script sets itself or never reads. Exit codes are out of scope here: this spec does not compare them
with the scripts. The entry file is under 60 lines (test_layout.py holds it shorter still), has the route
and links every page; it links no page that is missing. Nothing here reaches beyond the repository.
"""

import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PIPELINE = os.path.join(ROOT, "pipeline")
STAGES = os.path.join(ROOT, "stages")
ENTRY = os.path.join(ROOT, "AGENTS.md")
# The page (its file stem) and the step scripts it is the contract of; the first is the page's own.
CONTRACT = "00-project-contract"  # what a project supplies: no step script (test_project_contract.py)
PLAN_APPROVAL = "00-plan-approval"  # the steps before a delivery: signers/plan_approval.py, run by approve.sh
UNNUMBERED = (PLAN_APPROVAL, CONTRACT)
PAGES = {
    "00-plan-approval": ("approve.sh",),
    "01-precheck": ("precheck.sh",),
    "02-ship": ("ship.sh", "new-delivery.sh"),
    "03-open-pr": ("open-pr.sh", "pi-review.sh", "review-status.sh"),
    "04-rebase-confirm": ("rebase-confirm.sh",),
    "05-attest": ("attest.sh",),
    "06-wait-merge": ("wait-merge.sh",),
    "07-release": ("release_gate.sh",),
}
HEADINGS = ("## Inputs", "## Process", "## Outputs", "## Check")
ROUTE = "## Route by what just happened"
NAMED = re.compile(r"`([A-Za-z0-9_./-]+\.(?:sh|py))(?=[ `])")  # a script a page names: a backticked span that opens with it
# A file under the work folder a script names by its variable and suffix: $W/$K-body.md, $P/$k.sid.
GLUE = re.compile(r"(?<![A-Za-z0-9_])\$[A-Z]/\$[A-Za-z_][A-Za-z0-9_]*((?:-[A-Za-z0-9_]+)*\.[A-Za-z0-9]+)")
FACTORY_NAME = re.compile(r"`(FACTORY_[A-Z0-9_]*(?:\{[A-Z0-9_,]+\}[A-Z0-9_]*)?)`")
ENV_NAME = re.compile(r"`([A-Z][A-Z0-9_]{2,})(?:=[^`]*)?`")
# Files besides a page's step scripts that may read what its Inputs name.
ALSO = {
    "01-precheck": ("gates.py",),
    "00-plan-approval": ("../signers/plan_approval.py", "../signers/attest.py"),
    "02-ship": ("build_record.py", "docs_precheck.py", "gates.py", "next_red.sh", "record_reads.py"),
    "06-wait-merge": ("gates.py",),
    "05-attest": ("../signers/attest.py", "record_delivery.py", "review_threads.sh"),
    "07-release": ("release_cli.py", "release_gate.py", "release_cut.py", "../Makefile"),
}
PROJECT_OWN = "scripts/"  # the delivering project's own scripts, which a pipeline script names by literal


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def pages():
    """The page stems under stages/, none when the folder is not there."""
    if not os.path.isdir(STAGES):
        return []
    return sorted(name[:-3] for name in os.listdir(STAGES) if name.endswith(".md"))


def page(stem):
    """A page's text; a missing page is a failure naming it, never an error."""
    path = os.path.join(STAGES, stem + ".md")
    if not os.path.isfile(path):
        raise AssertionError("stages/%s.md is missing" % stem)
    return read(path)


def step_scripts():
    """The pipeline's step scripts: the shell scripts that load a worktree's profile and do not define the loader."""
    steps = set()
    for name in sorted(os.listdir(PIPELINE)):
        path = os.path.join(PIPELINE, name)
        if not name.endswith(".sh") or name.startswith("test_") or not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        if "factory_load" in text and "factory_load()" not in text:
            steps.add(name)
    return steps


def expand(name):
    """FACTORY_A_{B,C}_D as its names: FACTORY_A_B_D and FACTORY_A_C_D."""
    match = re.search(r"\{([^}]*)\}", name)
    if not match:
        return [name]
    return [name[:match.start()] + part + name[match.end():] for part in match.group(1).split(",")]


def reads_key(key, haystack, keys):
    """A FACTORY_* name is read when a script spells it, or spells its profile key (FACTORY_RECORDS_DELIVERY_FILE is
    records.delivery_file, which profile.py declares) as a word of its own, not a part of another."""
    if key in haystack:
        return True
    parts = key[len("FACTORY_"):].lower().split("_", 1)
    if len(parts) < 2:
        return key in keys
    return parts[1] in keys and re.search(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])" % parts[1], haystack) is not None


def section(text, heading):
    """A page's text under one `## ` heading, up to the next one; a heading the page lacks is a failure naming it."""
    if heading not in text:
        raise AssertionError("a page has no %s heading" % heading)
    start = text.index(heading)
    end = text.find("\n## ", start + len(heading))
    return text[start:] if end < 0 else text[start:end]


class StagesTest(unittest.TestCase):
    def test_the_pages_are_the_numbered_steps_in_order(self):
        found = [stem for stem in pages() if stem not in UNNUMBERED]
        self.assertEqual(found, sorted(stem for stem in PAGES if stem not in UNNUMBERED),
                         "stages/ holds a page PAGES does not name, or lacks one")
        self.assertEqual([stem[:2] for stem in found], ["%02d" % number for number in range(1, len(found) + 1)])

    def test_every_step_script_has_a_page_and_every_page_names_its_scripts(self):
        owned = {script for scripts in PAGES.values() for script in scripts}
        self.assertEqual(owned, step_scripts(), "a step script without a page, or a page owning what is not a step")
        for stem, scripts in PAGES.items():
            named = {os.path.basename(script) for script in NAMED.findall(page(stem))}
            for script in scripts:
                self.assertTrue(os.path.isfile(os.path.join(PIPELINE, script)),
                               "%s, the contract of stages/%s.md, is not a file of pipeline/" % (script, stem))
                self.assertIn(script, named, "stages/%s.md does not name %s" % (stem, script))

    def test_every_script_a_page_or_the_entry_file_names_exists(self):
        for path in [ENTRY] + [os.path.join(STAGES, stem + ".md") for stem in pages()]:
            for named in NAMED.findall(read(path)):
                if named.startswith(PROJECT_OWN):
                    continue
                target = os.path.join(ROOT, named) if "/" in named else os.path.join(PIPELINE, named)
                if not os.path.isfile(target):  # a bare name may be one of the root files (app_manifest_flow.py)
                    target = os.path.join(ROOT, named)
                self.assertTrue(os.path.isfile(target), "%s names %s, which is not a file" % (
                    os.path.relpath(path, ROOT), named))

    def test_every_glue_file_a_step_script_names_is_in_its_page(self):
        for stem, scripts in PAGES.items():
            contract = section(page(stem), "## Inputs") + section(page(stem), "## Outputs")
            for script in scripts:
                for suffix in set(GLUE.findall(read(os.path.join(PIPELINE, script)))):
                    self.assertIn(suffix, contract, "%s names a work file ending %s; stages/%s.md does not, under "
                                                    "Inputs or Outputs" % (script, suffix, stem))

    def test_every_factory_key_and_environment_variable_a_page_names_is_read_by_its_script(self):
        for stem, scripts in PAGES.items():
            inputs = section(page(stem), "## Inputs")
            haystack = "".join(read(os.path.join(PIPELINE, name)) for name in scripts + ALSO.get(stem, ()))
            keys = "".join(read(os.path.join(PIPELINE, name)) for name in ("profile.sh", "profile.py"))
            for name in FACTORY_NAME.findall(inputs):
                for key in expand(name):
                    self.assertTrue(reads_key(key, haystack, keys), "stages/%s.md names %s; no script reads it" % (stem, key))
            for line in inputs.splitlines():
                if line.startswith("- Environment:"):
                    for name in ENV_NAME.findall(line):
                        self.assertTrue(name in haystack, "stages/%s.md names %s as an input; its script never reads it" % (stem, name))

    def test_every_page_has_the_contract_headings_and_its_do_not_load_line(self):
        for stem in pages():
            text = page(stem)
            found = [text.find(heading) for heading in HEADINGS]
            self.assertNotIn(-1, found, "stages/%s.md lacks a heading of %s" % (stem, HEADINGS))
            self.assertEqual(found, sorted(found), "stages/%s.md: the headings are out of order" % stem)
            self.assertIn("\nDo NOT load: ", text, "stages/%s.md has no Do NOT load line" % stem)

    def test_the_plan_approval_page_names_the_three_commands_the_trust_and_the_signer(self):
        text = page(PLAN_APPROVAL)
        for wanted in ("source.packet_ids", "source.load_packet", "source.check_approval", "`signers/plan_approval.py`",
                       "--source-worktree", "FACTORY_SOURCE_WORKTREE", "-I -B", "60 seconds", "plan approval is off"):
            self.assertIn(wanted, text, "stages/%s.md does not name %s" % (PLAN_APPROVAL, wanted))

    def test_the_entry_file_routes_by_what_just_happened_and_links_every_page(self):
        entry = read(ENTRY)
        self.assertLess(len(entry.splitlines()), 60)
        self.assertIn(ROUTE, entry)
        linked = set(re.findall(r"\]\(stages/([0-9]{2}-[a-z-]+)\.md\)", entry))
        self.assertEqual(linked, set(pages()), "the entry file links a missing page, or misses one")


if __name__ == "__main__":
    unittest.main()
