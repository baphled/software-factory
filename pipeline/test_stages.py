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
variable the script sets itself or never reads. Every page that hands out a template carries one `Toolbox: start
from` line outside ## Inputs, except stages/05-attest.md, which is exempt: new-delivery.sh copies its findings template,
from the `templates/` page 02's Toolbox line names. The line names the paths TOOLBOX lists (tracked, in the repository); a line inside
## Inputs fails. Exit codes are out of scope here: this spec does not compare them with the scripts. The entry file is
under 60 lines (test_layout.py holds it shorter still), has the route and links every page; it links no page that is
missing and names no step script: its page names it. Stage 05's step (the entry file, the page and the tracked files
its Inputs name) leaves 1,500 bytes of room under the 25,000 bytes test_check_icm.py holds it to, and its Inputs name
no whole profile file, nor does any other stage page's but the project contract's. Every command the pipeline offers is
named on a stage page, or UNPAGED lists it. Nothing here reaches beyond the repository.
"""

import fnmatch
import glob
import os
import re
import subprocess
import sys
import tomllib
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PIPELINE = os.path.join(ROOT, "pipeline")
STAGES = os.path.join(ROOT, "stages")
ENTRY = os.path.join(ROOT, "AGENTS.md")
# The page (its file stem) and the step scripts it is the contract of; the first is the page's own.
CONTRACT = "00-project-contract"  # what a project supplies: no step script (test_project_contract.py)
PLAN_APPROVAL = "00-plan-approval"  # the steps before a delivery: signers/plan_approval.py, run by approve.sh
INTAKE = "00-intake"  # the front of the line: intake, the bet and the bug lane (pipeline/intake.py, fix_plan.py)
DESIGN_REVIEW = "00-design-review"  # a draft ADR walked to accepted: pi-review.sh --turn, adr_accept.py, plan_lint.py
UNNUMBERED = (PLAN_APPROVAL, CONTRACT, INTAKE, DESIGN_REVIEW)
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
# What the intake page must say, and the opening of the entry file's first route row that links it.
WANTED = (
    "1. Intake:", "`python3 -I pipeline/intake.py add KIND TITLE [--link NAME]...`",
    "`python3 -I pipeline/intake.py list`",
    "2. Triage (no command):",
    "3. The bet:", "`python3 -I pipeline/intake.py bet ID ROUTE`",
    "4. The bug lane:", "`next: the bug lane`", "`python3 -I pipeline/fix_plan.py FIELDS [WORKTREE]`",
    "`python3 -I pipeline/plan_lint.py [--ledger FILE]... PLAN [WORKTREE]`", "](00-plan-approval.md)",
    "5. The small-job route (no command):", "](../workflow/stages/01-decide.md)",
    "6. The pitch route (no command):", "`templates/evidence/PLAN-TEMPLATE.md`",
    "7. The betting table (no command):",
    "8. Held work (no command):",
)
FRONT_ROW = ("| an idea, a bug or a finding is found, or bet; a delivery is to start, or where one stands, or a change "
             "sits uncommitted in a worktree | found or bet: [00 the front of the line](stages/00-intake.md); the "
             "decide named a packet: [00 plan approval](stages/00-plan-approval.md)")
# The commands the pipeline offers that no stage page names yet; a page that names one takes it out of this tuple.
UNPAGED = (
    "backfill_merge_records.py", "bundle.py", "decision_register.py", "evidence_imports.py", "evidence_migrate.py",
    "factory.sh", "factory_detect.py", "factory_init.py", "merged_packets.py", "migrate_job_front_matter.py",
    "new_project.py", "open_findings.py", "owner_acts.py", "plan_list.py", "plan_rows.py", "protection_compare.py",
    "publisher_config.py", "release_due.py", "stage_note.py", "stage_note.sh",
)
# What the design-review page must say: the turn, the two verdict lines and KEY, the accept command, the lint.
DESIGN_WANTED = (
    "`pipeline/pi-review.sh --turn --slug JOB --branch BRANCH --role design AGENT WORKTREE PROMPT_FILE`",
    "`KEY: ACCEPT`", "`KEY: STAYS PROPOSED`", "file name without `.md`", "never written by hand",
    "`python3 -I pipeline/adr_accept.py ADR_FILE REPLY [--worktree WORKTREE]`",
    "`python3 -I pipeline/plan_lint.py PLAN WORKTREE`",
)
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
    "06-wait-merge": ("gates.py", "merge_queue.py", "record_merge.py"),
    "05-attest": ("../signers/attest.py", "record_delivery.py", "review_threads.sh", "merge_queue.py"),
    "07-release": ("release_cli.py", "release_gate.py", "release_cut.py", "release_notes.py", "../Makefile"),
}
WORKFLOW = os.path.join(ROOT, "workflow")
DECIDE = os.path.join(WORKFLOW, "templates", "decide.md")
# The closed list of command words a Check's backticked span may open with (plus a script name); a later packet adds one here.
COMMAND_WORDS = ("make", "python3", "python", "git", "systemctl")
SCRIPT_WORD = re.compile(r"^(?:pipeline/|\./)?[A-Za-z0-9_-]+\.(?:sh|py)$")
FILE_SPAN = re.compile(r"^[A-Za-z0-9_./-]+\.[A-Za-z0-9]+$")
EXIT_FORM = re.compile(r"\b(?:Exit|exits) [0-9]+")
SPAN = re.compile(r"`([^`\n]+)`")
FORMS = "a backticked command, an exit code, or a backticked file with 'first line' or a second backticked literal"
PROJECT_OWN = "scripts/"  # the delivering project's own scripts, which a pipeline script names by literal

# The pages that hand out a template, and the paths each must name on its "Toolbox: start from" line.
TOOLBOX = {
    "workflow/stages/01-decide.md": ("workflow/templates/decide.md",),
    "workflow/stages/02-change.md": ("workflow/templates/change.md",),
    "workflow/stages/03-check.md": ("workflow/templates/check.md",),
    "workflow/stages/04-land.md": ("workflow/templates/landed.md",),
    "stages/02-ship.md": ("templates/",),
    "stages/03-open-pr.md": ("templates/body.md",),
    "stages/00-project-contract.md": ("templates/project/", "templates/evidence/README.md"),
}
TOOLBOX_LINE = re.compile(r"(?mi)^[^\n]*?\bToolbox:\s*start from ([^\n]*)$")  # indented, bulleted or mid-sentence too


def tracked_files():
    """The repository's tracked files, one per line of `git ls-files`; None when there is no git work tree."""
    done = subprocess.run(["git", "-C", ROOT, "ls-files"], capture_output=True, text=True, check=False)
    return set(done.stdout.split("\n")) - {""} if done.returncode == 0 else None


def toolbox_problem(name, text, wanted, tracked):
    """None when no Toolbox line sits inside ## Inputs and every line's paths, with those in wanted, are safe and
    tracked.

    wanted is None for a page that need not carry the line; one that does carry it is still checked.
    """
    inputs = re.search(r"(?m)^## Inputs\s*$", text)
    end = text.find("\n## ", inputs.end()) if inputs else -1
    inside = "" if not inputs else text[inputs.end():] if end < 0 else text[inputs.end():end]
    outside = text if not inputs else text[:inputs.start()] + ("" if end < 0 else text[end:])
    if TOOLBOX_LINE.search(inside):
        return "%s has a 'Toolbox: start from' line inside ## Inputs" % name
    lines = TOOLBOX_LINE.findall(outside)
    if not lines and wanted is None:
        return None
    if not lines:
        return "%s has no 'Toolbox: start from' line outside ## Inputs" % name
    paths = SPAN.findall(" ".join(lines))
    for path in wanted or ():
        if path not in paths:
            return "%s: its Toolbox line does not name %s" % (name, path)
    for path in paths:
        if path.startswith("/") or ".." in path.split("/"):
            return "%s: the Toolbox path %s is absolute or leaves the repository" % (name, path)
        found = any(item.startswith(path) for item in tracked) if path.endswith("/") else path in tracked
        if not found:
            return "%s: the Toolbox path %s is not tracked" % (name, path)
    return None


def stage_pages(root=ROOT):
    """Every stages/*.md and workflow/stages/*.md under root, as repository-relative names."""
    names = glob.glob(os.path.join(root, "stages", "*.md"))
    names += glob.glob(os.path.join(root, "workflow", "stages", "*.md"))
    return sorted(os.path.relpath(path, root) for path in names)


def toolbox_problems(root, tracked):
    """Every problem across the stage pages under root: a required page missing, or a bad Toolbox line on any page."""
    found = stage_pages(root)
    problems = ["%s is missing" % name for name in TOOLBOX if name not in found]
    for name in found:
        with open(os.path.join(root, name), encoding="utf-8") as handle:
            problems.append(toolbox_problem(name, handle.read(), TOOLBOX.get(name), tracked))
    return [problem for problem in problems if problem]


def whole_profile_pages(root):
    """The stage pages (the profile's icm stage_globs matched on the index as icm.py matches them, each read from the
    folder) whose Inputs resolve to factory.toml."""
    sys.path[:0] = [PIPELINE, os.path.join(PIPELINE, "checks")]
    import icm
    with open(os.path.join(root, "factory.toml"), "rb") as handle:
        globs = tomllib.load(handle)["icm"]["stage_globs"]
    names, regular = icm.index_files(root)
    links = icm.load_links()
    return {name for name in names if any(fnmatch.fnmatchcase(name, glob) for glob in globs) and any(
        "factory.toml" in icm.resolve_input(name, item, names, regular)
        for item in icm.input_paths(read(os.path.join(root, name)), links))}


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


def commands():
    """The commands the pipeline offers: a pipeline/*.sh, or a pipeline/*.py with a main block, not a test_* file."""
    main = re.compile(r"(?m)^if __name__ == [\"']__main__[\"']:")
    return sorted(name for name in os.listdir(PIPELINE) if not name.startswith("test_") and (
        name.endswith(".sh") or name.endswith(".py") and main.search(read(os.path.join(PIPELINE, name)))))


def names_command(command, text):
    """True when text has the file name, after `pipeline/` or a character that is no word, `-` or `/`, then no word."""
    return re.search(r"(?:(?<=pipeline/)|(?<![\w/-]))%s(?!\w)" % re.escape(command), text) is not None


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


def check_section(text):
    """The text from `## Check` to the next `## ` heading, or to the end of the file; None when there is none."""
    match = re.search(r"^## Check\s*$", text, re.M)
    if not match:
        return None
    end = text.find("\n## ", match.end())
    return text[match.end():] if end < 0 else text[match.end():end]


def is_checkable(check):
    """True when a Check holds a command span, an exit code, or a file span with 'first line' or a second span."""
    spans = SPAN.findall(check)
    for span in spans:
        words = span.split()
        if words and (words[0] in COMMAND_WORDS or SCRIPT_WORD.match(words[0])):
            return True
    if EXIT_FORM.search(check):
        return True
    files = [span for span in spans if FILE_SPAN.match(span)]
    return bool(files) and ("first line" in check.lower() or len(spans) >= 2)


def check_problem(name, text):
    """None when the page's Check is checkable, else a message naming the page, the three forms and the command words."""
    check = check_section(text)
    if check is None:
        return "%s has no ## Check section" % name
    if is_checkable(check):
        return None
    return "%s: its ## Check names none of %s; command words: %s, or a script name ending .sh or .py" % (
        name, FORMS, ", ".join(COMMAND_WORDS))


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

    def test_the_plan_approval_page_names_each_planning_step_its_agent_file_its_pin_and_the_429_rule(self):
        text = section(page(PLAN_APPROVAL), "### Who writes a plan").split("\n### ")[0]
        for wanted in ("`analyst.md`", "`planner.md`", "`plan-reviewer.md`", "`anthropic/claude-fable-5-2`, no failover",
                       "never a lane", "429", "pi auth check --provider anthropic", "never retry on another model",
                       "read, grep, find, ls, graphify, write", "bash", "read-only",
                       "validate_plan.py", "plan_labels.py", "plan_sources.py", "write scope",
                       "`anthropic/claude-sonnet-5-5`", "`anthropic-account-2/claude-sonnet-5-5`", "--kinds WORDS", "--plain-names on --policy POLICY", "`approve.sh` loop", "no subagent"):
            self.assertIn(wanted, text, "the part 'Who writes a plan' does not name %s" % wanted)

    def test_the_release_page_names_the_plan_mode_and_says_the_commit_types_decide(self):
        text = " ".join(page("07-release").split())
        for wanted in ("`plan`", "commit types alone", "neither the plan's nor a packet's kind decides",
                       "`factory software release-due`", "needs no recovery", "`policy: <mode>: go|no (<why>)`",
                       "`rides along:`", "`pipeline/release_explain.py`"):
            self.assertIn(wanted, text, "stages/07-release.md does not say %s" % wanted)
        self.assertNotRegex(text, r"(?i)release by hand for a (kind )?disagree")

    def test_the_entry_file_routes_by_what_just_happened_and_links_every_page(self):
        entry = read(ENTRY)
        self.assertLess(len(entry.splitlines()), 60)
        self.assertIn(ROUTE, entry)
        linked = set(re.findall(r"\]\(stages/([0-9]{2}-[a-z-]+)\.md\)", entry))
        self.assertEqual(linked, set(pages()), "the entry file links a missing page, or misses one")

    def test_the_attest_step_loads_no_whole_profile_and_leaves_1500_bytes_of_room(self):
        """Stage 05's step is sized as icm.py sizes it, the entry file, the page and the tracked files its Inputs name,
        but from the folder, so an uncommitted edit counts: test_check_icm.py holds it under 25,000 bytes, and a page
        that names the whole profile file loads every table of it, used or not."""
        sys.path[:0] = [PIPELINE, os.path.join(PIPELINE, "checks")]
        import icm
        attest = "stages/05-attest.md"
        names, regular = icm.index_files(ROOT)
        files = {attest} | ({"AGENTS.md"} & set(regular))
        for path in icm.input_paths(page("05-attest"), icm.load_links()):
            files |= icm.resolve_input(attest, path, names, regular)
        size = sum(os.path.getsize(os.path.join(ROOT, name)) for name in files)
        with self.subTest(inputs="no whole profile file"):
            self.assertNotIn("factory.toml", files, "stages/05-attest.md names factory.toml in its Inputs")
        with self.subTest(step="1,500 bytes of room under 25,000"):
            self.assertLessEqual(size, 25000 - 1500, "the stage 05 step, in bytes")

    def test_no_stage_step_but_the_project_contract_loads_the_whole_profile_file(self):
        """A step's Inputs name the profile keys it reads, never the profile file: icm.py counts a named file whole,
        so each new profile row grew every such step and put stage 07's over the 32,000 bytes test_check_icm.py
        holds. The contract's topic is the file itself. The fixture holds the page choice: each folder of the profile's
        stage_globs counts; a folder outside them, a page only in the folder or a Process mention does not."""
        import tempfile
        self.assertEqual(whole_profile_pages(ROOT), {"stages/00-project-contract.md"}, "stage pages name the profile")
        files = {"factory.toml": '[icm]\nstage_globs = ["x/stages/*.md", "z/*.md"]\n',
                 "x/stages/09-new.md": "## Inputs\n\n- `a.txt`\n- `../../factory.toml`\n",
                 "z/13-second.md": "## Inputs\n\n- `./factory.toml`\n",
                 "x/stages/10-process.md": "## Inputs\n\n- `a.txt`\n\n## Process\n\nRead `factory.toml`.\n",
                 "y/stages/11-other.md": "## Inputs\n\n- `factory.toml`\n"}
        with tempfile.TemporaryDirectory() as root:
            for name, text in files.items():
                os.makedirs(os.path.join(root, os.path.dirname(name)), exist_ok=True)
                with open(os.path.join(root, name), "w", encoding="utf-8") as handle:
                    handle.write(text)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            subprocess.run(["git", "add", "-A"], cwd=root, check=True)
            with open(os.path.join(root, "x", "stages", "12-untracked.md"), "w", encoding="utf-8") as handle:
                handle.write(files["y/stages/11-other.md"])
            self.assertEqual(whole_profile_pages(root), {"x/stages/09-new.md", "z/13-second.md"})
            os.remove(os.path.join(root, "x", "stages", "10-process.md"))
            self.assertRaises(FileNotFoundError, whole_profile_pages, root)

    def test_the_entry_file_names_no_step_script_its_page_names(self):
        """The entry file names no step script, in backticks or out: its page names it, and the entry file is part of
        the size of every stage step (test_check_icm.py)."""
        entry = read(ENTRY)
        named = sorted(script for script in step_scripts()
                       if re.search(r"(?<![\w.-])%s(?![\w-])" % re.escape(script), entry))
        self.assertEqual(named, [], "AGENTS.md names step scripts that their pages name")

    def test_the_intake_page_names_each_command_of_the_front_of_the_line(self):
        text = page(INTAKE)
        for wanted in WANTED:
            self.assertIn(wanted, text, "stages/%s.md does not name %s" % (INTAKE, wanted))
        self.assertIn("next: the bug lane", read(os.path.join(PIPELINE, "intake.py")))
        for script in ("intake.py", "fix_plan.py", "plan_lint.py"):
            self.assertTrue(os.path.isfile(os.path.join(PIPELINE, script)), "pipeline/%s is not a file" % script)
        self.assertIn(FRONT_ROW, read(ENTRY), "the first route row of AGENTS.md lost its trigger or the intake link")

    def test_the_design_review_page_names_the_turn_the_verdict_lines_the_command_and_the_lint(self):
        text = page(DESIGN_REVIEW)
        for wanted in DESIGN_WANTED:
            self.assertIn(wanted, text, "stages/%s.md does not say %s" % (DESIGN_REVIEW, wanted))

    def test_every_command_the_pipeline_offers_is_named_on_a_stage_page(self):
        self.assertFalse(names_command("bundle.py", "pipeline/checks/bundle.py"))
        self.assertTrue(names_command("bundle.py", "pipeline/bundle.py"))
        self.assertTrue(names_command("bundle.py", "bundle.py"))
        self.assertFalse(names_command("profile.py", "test_profile.py"))
        text = "\n".join(read(os.path.join(ROOT, name)) for name in stage_pages())
        bare = {name for name in commands() if not names_command(name, text)}
        self.assertEqual(sorted(bare - set(UNPAGED)), [], "commands on no stage page: name each on a page")
        self.assertEqual(sorted(set(UNPAGED) - bare), [], "UNPAGED lists a command a page names, or none: drop it")

    def test_every_check_names_something_a_script_or_a_cold_agent_can_check(self):
        paths = sorted(glob.glob(os.path.join(STAGES, "*.md")) + glob.glob(os.path.join(WORKFLOW, "stages", "*.md")))
        self.assertTrue(paths)
        problems = [check_problem(os.path.relpath(path, ROOT), read(path)) for path in paths]
        self.assertEqual([problem for problem in problems if problem], [])

    def test_a_check_with_none_of_the_three_forms_fails(self):
        problem = check_problem("fixture.md", "## Check\nThe pull request merged. An example: `jobs/2026-12-08/`.\n")
        self.assertIn("fixture.md", problem)
        self.assertIn("exit code", problem)
        self.assertIn("make", problem)

    def test_a_span_opening_with_a_word_off_the_list_fails(self):
        self.assertIsNotNone(check_problem("fixture.md", "## Check\nRun `cat landed.md` and read it.\n"))
        self.assertIsNone(check_problem("fixture.md", "## Check\nRun `git status --porcelain`.\n"))

    def test_a_whitespace_only_span_is_no_command_and_does_not_crash(self):
        text = "## Check\nIt holds ` ` here.\n"
        self.assertIn("fixture.md", check_problem("fixture.md", text))
        self.assertIsNone(check_problem("fixture.md", text + "Exit 0.\n"))

    def test_a_lone_file_span_fails_but_first_line_or_a_script_passes(self):
        self.assertIsNotNone(check_problem("fixture.md", "## Check\nSee `landed.md`.\n"))
        self.assertIsNone(check_problem("fixture.md", "## Check\nThe first line of `check.md` reads ok.\n"))
        self.assertIsNone(check_problem("fixture.md", "## Check\nRun `pipeline/ship.sh`.\n"))

    def test_a_pass_only_in_process_does_not_count(self):
        text = "## Process\nIt exits 0 and `make check` passes.\n\n## Check\nIt looks fine.\n"
        self.assertIsNotNone(check_problem("fixture.md", text))

    def test_a_check_that_is_the_last_section_reads_to_the_end_of_the_file(self):
        self.assertIsNone(check_problem("fixture.md", "## Process\nDo it.\n\n## Check\nLine one.\n\nExit 0 at the end.\n"))

    def test_a_page_with_no_check_fails_naming_it(self):
        self.assertIn("fixture.md", check_problem("fixture.md", "## Process\nExit 0.\n"))

    def test_the_decide_template_asks_for_one_of_the_three_forms(self):
        self.assertIn("How it is checked: a backticked command, an exit code, or a backticked file with its first line "
                      "or a literal it must hold", read(DECIDE))

    def test_the_fix_line_is_in_the_template_and_named_by_stages_01_and_03(self):
        template = read(DECIDE)
        self.assertRegex(template, r"(?m)^How it is checked:.*\n\nFixes: none")
        for page in ("01-decide.md", "03-check.md"):
            path = os.path.join(WORKFLOW, "stages", page)
            self.assertTrue(os.path.isfile(path), path + " is missing")
            self.assertIn("Fixes:", read(path), page + " does not name Fixes:")

    def test_the_rule_and_pages_02_and_06_name_the_merge_queue(self):
        rule = " ".join(read(ENTRY).split("## The rules")[1].split("\n- ")[1].split())
        for wanted in ("merge_queue.py", "specs/merge-queue/README.md", "arrival order",
                       "nothing lands without a passing check recorded in the job folder"):
            self.assertIn(wanted, rule)
        for page in ("02-ship.md", "06-wait-merge.md"):
            self.assertIn("merge_queue.py", read(os.path.join(STAGES, page)), page)
        import merge_queue
        self.assertEqual(merge_queue.EJECTING, (2, 5, 6, 7))
        self.assertIn("exit 3 or 4 leaves the entry at the head", " ".join(read(os.path.join(STAGES, "06-wait-merge.md")).split()))

    def test_page_06_names_the_writer_that_records_a_merge(self):
        """The ALSO map lists what may read a page's Inputs and requires nothing of the page: the page itself names the writer."""
        self.assertIn("record_merge.py", page("06-wait-merge"))

    def test_the_seven_required_pages_each_carry_a_toolbox_line_naming_a_tracked_template(self):
        """Seven pages must carry the line (all in TOOLBOX); stages/05-attest.md is exempt, any other is checked."""
        tracked = tracked_files()
        if tracked is None:
            self.skipTest("no git work tree: tracked files cannot be listed")
        self.assertEqual(toolbox_problems(ROOT, tracked), [])

    def test_toolbox_lists_exactly_seven_pages_and_omits_the_exempt_attest_page(self):
        self.assertEqual(len(TOOLBOX), 7)
        self.assertEqual(sorted(TOOLBOX), sorted((
            "workflow/stages/01-decide.md", "workflow/stages/02-change.md", "workflow/stages/03-check.md",
            "workflow/stages/04-land.md", "stages/02-ship.md", "stages/03-open-pr.md",
            "stages/00-project-contract.md")))
        self.assertNotIn("stages/05-attest.md", TOOLBOX)

    def test_a_toolbox_fixture_fails_on_an_untracked_missing_or_unsafe_path(self):
        tracked = {"templates/body.md", "templates/project/AGENTS.md"}
        good = "## Inputs\n- x\n\n## Process\n1. Do.\n\nToolbox: start from `templates/body.md`.\n\n## Outputs\n"
        self.assertIsNone(toolbox_problem("f.md", good, ("templates/body.md",), tracked))
        untracked = good.replace("body.md", "nope.md")
        self.assertIn("not tracked", toolbox_problem("f.md", untracked, ("templates/nope.md",), tracked))
        self.assertIn("f.md", toolbox_problem("f.md", untracked, ("templates/nope.md",), tracked))
        self.assertIn("no 'Toolbox", toolbox_problem("f.md", "## Process\nDo.\n", ("a",), tracked))
        self.assertIn("does not name", toolbox_problem("f.md", good, ("templates/other.md",), tracked))
        for bad in ("../templates/body.md", "/etc/passwd", "templates/../templates/body.md"):
            text = good.replace("templates/body.md", bad)
            self.assertIn("absolute or leaves", toolbox_problem("f.md", text, (bad,), tracked | {bad}))

    def test_no_git_work_tree_gives_no_tracked_list_so_the_spec_skips(self):
        import unittest.mock
        failed = subprocess.CompletedProcess([], 128, "", "not a git repository")
        with unittest.mock.patch.object(subprocess, "run", return_value=failed):
            self.assertIsNone(tracked_files())

    def test_a_toolbox_line_inside_inputs_does_not_count(self):
        tracked = {"templates/body.md"}
        text = "## Inputs\nToolbox: start from `templates/body.md`.\n\n## Process\nDo.\n"
        self.assertIn("inside ## Inputs", toolbox_problem("f.md", text, ("templates/body.md",), tracked))
        last = "## Process\nDo.\n\n## Inputs\nToolbox: start from `templates/body.md`."
        self.assertIn("inside ## Inputs", toolbox_problem("f.md", last, ("templates/body.md",), tracked))

    def test_an_indented_bulleted_or_prose_toolbox_line_is_scanned(self):
        tracked = {"templates/body.md"}
        for line in ("  Toolbox: start from `templates/body.md`.", "- Toolbox: start from `templates/body.md`.",
                     "> toolbox:  start from `templates/body.md`.", "Note: Toolbox: start from `templates/body.md`."):
            inside = "## Inputs\n%s\n\n## Process\nDo.\n" % line
            self.assertIn("inside ## Inputs", toolbox_problem("f.md", inside, ("templates/body.md",), tracked))
            outside = "## Process\nDo.\n\n%s\n" % line.replace("body.md", "gone.md")
            self.assertIn("not tracked", toolbox_problem("f.md", outside, None, tracked))

    def test_a_page_with_lines_both_inside_and_outside_inputs_fails(self):
        tracked = {"templates/body.md"}
        text = ("## Inputs\nToolbox: start from `templates/gone.md`.\n\n## Process\nDo.\n\n"
                "Toolbox: start from `templates/body.md`.\n")
        self.assertIn("inside ## Inputs", toolbox_problem("f.md", text, ("templates/body.md",), tracked))

    def test_the_scan_reads_unlisted_pages_and_needs_the_seven_listed_ones(self):
        import tempfile
        with tempfile.TemporaryDirectory() as root:
            for name in TOOLBOX:
                os.makedirs(os.path.join(root, os.path.dirname(name)), exist_ok=True)
                with open(os.path.join(root, name), "w", encoding="utf-8") as handle:
                    named = ", ".join("`%s`" % path for path in TOOLBOX[name])
                    handle.write("## Process\nDo.\n\nToolbox: start from %s.\n" % named)
            tracked = {path for paths in TOOLBOX.values() for path in paths}
            self.assertEqual(toolbox_problems(root, tracked), [])
            with open(os.path.join(root, "stages", "99-extra.md"), "w", encoding="utf-8") as handle:
                handle.write("## Process\nDo.\n\nToolbox: start from `templates/gone.md`.\n")
            self.assertEqual(len(toolbox_problems(root, tracked)), 1)
            self.assertIn("99-extra.md", toolbox_problems(root, tracked)[0])
            os.remove(os.path.join(root, "stages", "02-ship.md"))
            self.assertIn("stages/02-ship.md is missing", toolbox_problems(root, tracked))

    def test_a_stale_path_on_an_unlisted_page_fails_and_a_page_without_a_line_passes(self):
        tracked = {"templates/body.md"}
        stale = "## Process\nDo.\n\nToolbox: start from `templates/gone.md`.\n"
        self.assertIn("not tracked", toolbox_problem("other.md", stale, TOOLBOX.get("other.md"), tracked))
        self.assertIsNone(toolbox_problem("other.md", "## Process\nDo.\n", None, tracked))

    def test_a_toolbox_folder_passes_only_when_it_holds_a_tracked_file(self):
        text = "## Process\nDo.\n\nToolbox: start from `templates/project/`.\n"
        self.assertIsNone(toolbox_problem("f.md", text, ("templates/project/",), {"templates/project/AGENTS.md"}))
        other = {"templates/projects.md", "templates/x"}
        self.assertIn("not tracked", toolbox_problem("f.md", text, ("templates/project/",), other))


if __name__ == "__main__":
    unittest.main()
