"""Stub harness for the delivery scripts: a temporary HOME, real git on temporary repositories, stubs on PATH.

Nothing here reaches GitHub, the real ~/.cache, a real evidence folder, a key or a unit. The project is the example
of pipeline/testdata/example-profile.toml, a worked profile of the schema that names no real project: the harness
installs it as the fixture project's own (Harness.use_profile), so every script that reads a project finds one, and
every path and name in the records of the script specs is the profile's. What the harness builds under the temporary
HOME, as that profile names it:

| Under HOME | What it is |
|---|---|
| `bin/` | first on PATH: stubs for `gh`, `make`, `npm`, `go`, `systemctl`, `journalctl`, `date`, `sleep`, `nohup` and `pi`, and wrappers for `git`, `bash`, `python3` and `timeout` that log their arguments and run the real one. `STUB_FAIL=make:<target>` or `STUB_FAIL=systemctl` makes that one fail; `GH_PR_NUMBER` is the PR `gh pr view` answers (7; empty: no PR; `GH_PR_CREATE=1`: not there yet, so `gh pr create` runs), `GH_COPILOT_REVIEWS`/`GH_COPILOT_COMMENTS` what Copilot has given a head. The `gh` stub answers any repository: the slug a script asks for is the one the profile gave it, and the trace pins it |
| `.cache/example-pipeline/` | the profile's `paths.links`, `work` and `tools`, as `install.sh` would leave them: every `*.sh` a wrapper that logs its arguments and runs the real script, every `*.py` a link to it, `bin/golangci-lint` a stub where the scripts look for it |
| `.cache/example-scratch/`, `tmp/` | the profile's `paths.scratch`, which the scripts expect to exist, and `$TMPDIR` |
| `.pi/agent/agents/` | one definition per agent in AGENTS, for `pi-review.sh`; `.pi/agent/sessions/` is left to the tests |
| `Projects/origin.git` | the bare `origin`: `main` one commit behind `next` |
| `Projects/example.git` | a bare clone of it with two linked worktrees, `main` and `wt-ship`; the scripts are given `wt-ship` |
| `Projects/example.git/.factory/` | the project's runtime home, as `install.sh --project` and a review leave it: mode 0700, a `.gitignore` holding `*`, a `source.toml` naming the commit that holds `factory.toml` (off every branch, so it is pinned and never fetched), and `venv/bin/python`, a stub that writes the `--out` file. Keys, config and trusted-src are not the harness's to make |
| `Projects/software-factory/` | the tool's checkout, as the links point into it: a copy of `pipeline/` (every script a script finds beside itself, `attest.sh` the signer beside it) |
| `evidence/example/` | the profile's evidence tree: `Metadata/attempts/<slug>/`, a sealed `Dev` pack (the reads and the seal `record_reads.py` checks), `Knowledge/Plans/RELEASE-SETS.json` |
| `.gitconfig` | the commit identity; every commit is dated FIXED_DATE, so SHAs are stable |

Every stub and wrapper appends one line, `NAME ARGS...`, to one log: the trace. The project's own scripts the
pipeline calls under `scripts/` (`security_gate.py`, `check_test_contract.py`, `base_checkers.py`, `release_cli.py`,
`merge_pr.sh`) are stand-ins committed to the fixture, logged through the `python3` and `bash` wrappers. Three stubs
do more than log: `make ai-commit` commits the staged tree, as the real target does, so the chain continues; the
release tool tags and pushes; `nohup` starts nothing, it only records that `attest.sh` tried to (the release gate is
pinned on its own). `Harness.run` returns exit code, output and trace, normalised: HOME as `~`, mktemp names as
`XXXXXX`, a uuid7 session id as UUID, every object name as MAIN, NEXT or HEAD (the fixture's commits) or `<blob>`,
`<tree>`, `<commit>`. An object name that maps to none of these, or a path into the real home or this repository,
fails the test. `Harness.run` returns once nothing of the script is left (it runs in a session of its own), so
a `nohup ... &` child's line is never missing. A `Run` normalises when first read: a test names what the run
made (a patch-id, a commit) in `Harness.names` before it compares.
"""
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCRATCH = "/var/tmp"  # the temporary HOME: ship.sh's 5 GB disk guard must see a real disk, and /tmp is a tmpfs here
FIXED_DATE = "2026-12-07T00:00:00 +0000"
PROFILE = "example-profile.toml"  # the example project's profile (pipeline/testdata): the fixture project's own
SLUG = "fixture-packet"
PACKET = "P/fixture"
MKTEMP = re.compile(r"\b(ship|security|push|carry|precheck|release-tool|tmp)\.[A-Za-z0-9]{6,10}\b")
VALIDATOR = 'PLAN = "P"\nPACKET = "[a-z0-9]+"\n'  # the plan validator the harness installs: it loads, and its patterns name the fixture's packets
UUID7 = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\b")
HEX = re.compile(r"(?<![0-9a-fA-F])([0-9a-f]{7,40})(?![0-9a-fA-F])")

LOG = r'''log() { local a="${*}"; a=${a//$'\n'/⏎}; [[ -n $a ]] && a=" $a"; printf '%s%s\n' "$NAME" "$a" >> "$STUB_LOG"; }
'''
GH = r'''#!/bin/bash
# Stub gh: answers the calls the pipeline makes, for any repository the pipeline names (the slug is the profile's
# and the trace pins it), from the harness's inputs; a call it has no answer for fails.
NAME=gh
''' + LOG + r'''log "$@"
# GH_FAIL_TIMES=N: the first N `gh api` runs fail as GitHub unreadable (one line a run in $STUB_STATE/gh.fails).
if [[ $1 == api && -n ${GH_FAIL_TIMES:-} ]] && (( $(wc -l 2>/dev/null < "$STUB_STATE/gh.fails" || echo 0) < GH_FAIL_TIMES )); then
  echo "$2" >> "$STUB_STATE/gh.fails"; echo "HTTP 502: Bad Gateway" >&2; exit 1
fi
case "$1 $2" in
  "api graphql") printf '%s' "$GH_THREADS";;
  "api repos/"*"/actions/runs?"*)
    runs=${GH_RUNS:-}; [[ -n $runs ]] || runs='{"workflow_runs": []}'; printf '%s' "$runs";;
  "api repos/"*"/actions/runs/"*)
    jobs=${GH_JOBS:-}; [[ -n $jobs ]] || jobs='{"jobs": []}'; printf '%s' "$jobs";;
  "api repos/"*"/commits/"*)
    case "$*" in
      *"/check-runs"*) echo "${GH_PENDING:-0}";;
      *"[0].description"*) echo "${GH_ADMISSION_DESCRIPTION:-admitted}";;
      *"[0].state"*) echo "${GH_ADMISSION_STATE:-success}";;
    esac;;
  "api repos/"*"/pulls/"*)
    case "$2" in
      */reviews) echo "${GH_COPILOT_REVIEWS:-0}";;
      */comments) printf '%s' "${GH_COPILOT_COMMENTS:-}";;
    esac;;
  "pr checks"*) printf '%b' "${GH_CHECKS-Lint & Format\tpass\nTest (ubuntu-latest)\tpass\nBuild\tpass\n}";;
  "pr create") echo "${GH_PR_URL:-https://github.com/example/project/pull/${GH_PR_NUMBER:-7}}";;
  "pr edit") ;;
  "pr view")
    case "$*" in
      *"json number --jq .number") echo "${GH_PR_NUMBER-7}";;
      *"json number") [[ ${GH_PR_CREATE:-} != 1 ]]; exit $?;;  # GH_PR_CREATE=1: the PR is not there yet
      *"json state --jq .state") [[ -e $STUB_STATE/merged ]] && echo MERGED || echo OPEN;;
      *"state,mergeCommit"*) [[ -e $STUB_STATE/merged ]] && echo "MERGED $GH_MERGE_SHA" || echo "OPEN null";;
      *"mergeCommit.oid"*) echo "$GH_MERGE_SHA";;
    esac;;
  *) echo "gh stub: no answer for: $*" >&2; exit 1;;
esac
exit 0
'''
MAKE = r'''#!/bin/bash
# Stub make: ai-commit commits the staged tree with FILE, as the real target does; STUB_FAIL=make:<target> fails it.
NAME=make
''' + LOG + r'''log "$@"
target=; for a in "$@"; do [[ $a != -* && $a != *=* ]] && { target=$a; break; }; done
if [[ ${STUB_FAIL:-} == "make:$target" ]]; then echo "$target: FAIL (stub)"; exit 2; fi
case $target in
  ai-commit)
    for a in "$@"; do [[ $a == FILE=* ]] && file=${a#FILE=}; done
    git -c commit.gpgsign=false commit -q -F "$file" && echo "subject: $(head -1 "$file")";;
  check-documentation) echo "check-documentation: PASS";;
  *) echo "$target: ok";;
esac
exit 0
'''
LINT = r'''#!/bin/bash
# Stub golangci-lint. It prints "0 issues.", the line the example profile's lint gates keep.
NAME=golangci-lint
''' + LOG + r'''printf '%s %s (GOTOOLCHAIN=%s)\n' "$NAME" "$*" "${GOTOOLCHAIN:-unset}" >> "$STUB_LOG"
echo "0 issues."
'''
SIGNER_PYTHON = r'''#!/bin/bash
# Stub for the signer's Python (the virtualenv attest.sh names): writes the --out file, prints the signer's line.
NAME=python
''' + LOG + r'''log "$@"
args=("$@"); out=; review=
for ((i = 1; i < ${#args[@]}; i++)); do
  [[ ${args[i]} == --out ]] && out=${args[i + 1]}
  [[ ${args[i]} == --review-file ]] && review=${args[i + 1]}
done
[[ -z $review || -e $review ]] || { echo "signer stub: no review file $review" >&2; exit 1; }
printf '{}\n' > "$out"
echo "wrote $out (3 bytes)"
'''
SIMPLE = {
    "npm": ("does nothing", "exit 0"),
    "go": ("does nothing", 'echo "go: stub"; exit 0'),
    "systemctl": ("says the publisher is active; STUB_FAIL=systemctl: down",
                   'if [[ ${2:-} == is-active && ${STUB_FAIL:-} == systemctl ]]; then echo inactive; exit 3; fi\n'
                   '[[ ${2:-} == is-active ]] && echo active; exit 0'),
    "journalctl": ("does nothing", "exit 0"),
    "sleep": ("never waits", "exit 0"),
    "nohup": ("never starts its command", "exit 0"),
    "date": ("answers a fixed day", "echo 2026-12-07"),
}


def wrapper(name, real, bash=None):
    """A wrapper for a tool on PATH (bash runs the real one), or for a pipeline script as install.sh links it."""
    body = "#!/bin/bash\n# Wrapper %s: logs its arguments, then runs the real one.\nNAME=%s\n%slog \"$@\"\n" % (
        name, name, LOG)
    return body + ("exec %s %s \"$@\"\n" % (bash, real) if bash else "exec %s \"$@\"\n" % real)

SECURITY_GATE = '''"""Stand-in for the project's security gate: creates the report path, reports no new findings."""
import argparse

parser = argparse.ArgumentParser()
parser.add_argument("--base", required=True)
parser.add_argument("--output", required=True)
args = parser.parse_args()
open(args.output, "x").write("report\\n")
print("New findings: 0")
'''
TEST_CONTRACT = '''"""Stand-in for the project's test-contract check."""
import argparse

parser = argparse.ArgumentParser()
parser.add_argument("--base", required=True)
parser.add_argument("--worktree", action="store_true")
parser.parse_args()
print("check_test_contract: ok")
'''
BASE_CHECKERS = '''"""Stand-in for the project's checker config export: writes the file it is asked for."""
import argparse

parser = argparse.ArgumentParser()
parser.add_argument("command")
parser.add_argument("--base", required=True)
parser.add_argument("--dest", required=True)
args = parser.parse_args()
open(args.dest, "w").write("linters: {}\\n")
'''
RELEASE_CLI = '''"""Stand-in for the project's release tool: says what it was asked for, tags and pushes on a real release,
and exits with RELEASE_CLI_RC (default 0)."""
import os
import subprocess
import sys

worktree = sys.argv[sys.argv.index("--worktree") + 1]
dry = "--dry-run" in sys.argv
print("release_cli: %s of %s" % ("dry run" if dry else "release", worktree))
if not dry:
    subprocess.run(["git", "-C", worktree, "tag", "v0.1.0"], check=True)
    subprocess.run(["git", "-C", worktree, "push", "-q", "origin", "v0.1.0"], check=True)
sys.exit(int(os.environ.get("RELEASE_CLI_RC", "0")))
'''
MERGE_PR = """#!/bin/bash
# Stand-in for the project's merge script: the PR is merged from here on.
touch "$STUB_STATE/merged"
echo merged
"""
PI = r'''#!/bin/bash
# Stub pi: records its exact argv, NUL-separated, in $STUB_STATE/pi.argv (the prompt is the last argument), and
# the text of the file named after --append-system-prompt, when there is one, in $STUB_STATE/pi.system-prompt; the
# trace gets only the count. Prints PI_REPLY; exits with PI_EXIT (default 0). PI_FAIL_TIMES=N: the first N runs are a network
# fault instead: the session file, PI_FAIL_TEXT (default `Request timed out.`; empty: no line) on stderr, PI_FAIL_EXIT
# (default 1), no reply; PI_FAIL_TOOLCALL=1 leaves a tool call in the file. One id a line in $STUB_STATE/pi.tries.
printf '%s\0' "$@" > "$STUB_STATE/pi.argv"
args=("$@")
for ((i = 1; i < ${#args[@]}; i++)); do
  [[ ${args[i]} == --append-system-prompt && -f ${args[i + 1]} ]] && cp -- "${args[i + 1]}" "$STUB_STATE/pi.system-prompt"
done
for ((i = 0; i < ${#args[@]} - 1; i++)); do [[ ${args[i]} == --session-id ]] && sid=${args[i + 1]}; done
tries=$STUB_STATE/pi.tries; fail=0
if (( ${PI_FAIL_TIMES:-0} > $(wc -l 2>/dev/null < "$tries" || echo 0) )); then
  fail=1; echo "$sid" >> "$tries"; code=${PI_FAIL_EXIT:-1}; text=${PI_FAIL_TEXT-Request timed out.}
  [[ -n $text ]] && printf '%s\n' "$text" >&2
fi
printf 'pi %d args; exit %s\n' "$#" "${code:-${PI_EXIT:-0}}" >> "$STUB_LOG"
# Like the real pi, a session file under ~/.pi/agent/sessions/<cwd folder>/ with the header (id, cwd) and one assistant
# turn: when PI_SESSION=here (the cwd it ran in), PI_SESSION_CWD names another cwd (a stray session), or it is a fault
# and PI_SESSION is not `none`.
if [[ -n ${sid:-} && ( $fail == 1 && ${PI_SESSION:-} != none || ${PI_SESSION:-} == here || -n ${PI_SESSION_CWD:-}) ]]; then
  there=${PI_SESSION_CWD:-$PWD}; dir=$HOME/.pi/agent/sessions/--${there//\//-}--; mkdir -p "$dir"
  printf '{"type":"session","version":3,"id":"%s","cwd":"%s"}\n' "$sid" "$there" > "$dir/2026-12-08T00-00-00-000Z_$sid.jsonl"
  [[ $fail == 1 && ${PI_FAIL_TOOLCALL:-} == 1 ]] && printf '{"type":"message","message":{"role":"assistant","provider":"router","model":"smart","content":[{"type":"toolCall","id":"call_1","name":"read","arguments":{}}]}}\n' >> "$dir/2026-12-08T00-00-00-000Z_$sid.jsonl"
  [[ ${PI_SESSION_TURN:-} == none ]] || printf '{"type":"message","message":{"role":"assistant","provider":"router","model":"smart"}}\n' \
    >> "$dir/2026-12-08T00-00-00-000Z_$sid.jsonl"
fi
[[ $fail == 1 ]] && exit "$code"
[[ -n ${PI_REPLY:-} ]] && printf '%s\n' "$PI_REPLY"
exit "${PI_EXIT:-0}"
'''
# The agent definitions pi-review.sh reads: tools as a list (the real files' shape), as a string, or none.
AGENTS = {
    "QA-Engineer": "---\nname: QA-Engineer\ndescription: The fixture's reviewer\ntools:\n- read\n- grep\n- bash\n"
                  "model: router/smart\n---\n\n# QA-Engineer (fixture)\n\nYou review the fixture's change. "
                  "Read the evidence, then answer.\n",
    "reader": "---\nname: reader\ntools: read, grep\n---\n\n# Reader (fixture)\n\nYou only read.\n",
    "minimal": "---\nname: minimal\n---\n\n# Minimal (fixture)\n\nNo model, no tools.\n",
}


def fixture_text(name):
    """A profile of pipeline/testdata, as text: the example project's (PROFILE) or the blank one."""
    with open(os.path.join(HERE, "testdata", name), encoding="utf-8") as handle:
        return handle.read()


def logged(*args):
    """The trace line for one call to a wrapper or stub: the arguments as bash's "${*}" prints them, every newline
    as the ⏎ the log uses."""
    return " ".join(args).replace("\n", "⏎")


def agent_body(agent):
    """The system prompt pi-review.sh appends for an agent: its definition's text after the front matter."""
    return AGENTS[agent].split("---", 2)[2].lstrip()


def yaml_path():
    """The site-packages of the system python3, where PyYAML is. pi-review.sh imports yaml; the virtualenv's
    python, which runs every other script here, does not have it. Passed as PYTHONPATH to pi-review.sh alone."""
    found = shutil.which("python3", path=os.defpath)
    if not found:
        raise RuntimeError("python3 is not in %s; pi-review.sh cannot run here" % os.defpath)
    out = subprocess.run([found, "-c", "import os, yaml; print(os.path.dirname(os.path.dirname(yaml.__file__)))"],
                         capture_output=True, text=True)
    if out.returncode:
        raise RuntimeError("the system python3 has no PyYAML, so pi-review.sh cannot run here: " + out.stderr.strip())
    return out.stdout.strip()


def write_executable(path, body):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write(body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)


# The loader, stood in for a test by spaced_home(): the real module (real_profile.py beside it) with its home lookup
# answering SPACED_HOME, a home whose path holds a space. The real lookup refuses such a home (test_profile.py), so
# without the stand-in no script could be run against one; what runs is the script's own handling of a home path that
# is not one word. Run as a script (profile.sh) or imported (a helper), it is the loader for every consumer alike.
LOADER_STAND_IN = '''#!/usr/bin/env python3
import importlib.util, os, sys
HERE = os.path.dirname(os.path.realpath(__file__))
_spec = importlib.util.spec_from_file_location("profile", os.path.join(HERE, "real_profile.py"))
profile = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(profile)
SPACED = os.environ["SPACED_HOME"]
_locate = profile.locate


def locate(worktree=None, home=None):
    saved = os.environ.pop("FACTORY_HOME", None)  # the spaced home a script exported: the real lookup refuses it
    try:
        return (SPACED,) + _locate(worktree, home)[1:]
    finally:
        if saved is not None:
            os.environ["FACTORY_HOME"] = saved


def home_path(worktree=None, home=None):
    return SPACED


profile.locate, profile.home_path = locate, home_path
globals().update({name: value for name, value in vars(profile).items() if not name.startswith("_")})
if __name__ == "__main__":
    sys.exit(profile.main(sys.argv[1:]))
'''


def spaced_home(harness, folder="fac tory"):
    """A second home whose path holds a space, complete as the fixture's (mode 0700, its .gitignore, its source.toml,
    the virtualenv stub), and the tool's copy of the loader stood in to answer it to every script and helper: the
    harness's own home is then found by none. Returns the home's path; pass it to Harness.run as SPACED_HOME."""
    home = os.path.join(harness.root, folder)
    os.mkdir(home, 0o700)
    shutil.copytree(os.path.join(harness.factory, "venv"), os.path.join(home, "venv"))
    for name in (".gitignore", "source.toml"):
        shutil.copy2(os.path.join(harness.factory, name), os.path.join(home, name))
    loader = os.path.join(harness.tool, "pipeline", "profile.py")
    os.rename(loader, os.path.join(os.path.dirname(loader), "real_profile.py"))
    with open(loader, "w") as handle:
        handle.write(LOADER_STAND_IN)
    return home


def base_path():
    """/bin:/usr/bin, then whatever else the current PATH has for the tools the scripts use unwrapped."""
    tools = ("git bash timeout date mktemp df tar xargs sed awk grep cut paste wc head tail tr seq rm ln mv cp"
             " mkdir cat").split()
    directories = [d for d in os.defpath.split(os.pathsep) if os.path.isdir(d)]
    for tool in tools:
        if not any(os.path.exists(os.path.join(d, tool)) for d in directories):
            found = shutil.which(tool)
            if found:
                directories.append(os.path.dirname(found))
    seen, unique = set(), []
    for directory in directories:
        if directory not in seen:
            seen.add(directory)
            unique.append(directory)
    return os.pathsep.join(unique)


def tool(name):
    """Where a real tool is, or a clear error: the wrappers and the fixture cannot run without it."""
    found = shutil.which(name)
    if not found:
        raise RuntimeError("%s is not on PATH; the harness runs the real one" % name)
    return found


def record(text, **long_lines):
    """A pinned record. `@NAME@`, on a line of its own, stands for one line held in long_lines: an argv too long
    for the page, or one whose trailing space the page would not show. A marker left behind had no line: an error."""
    for name, line in long_lines.items():
        text = text.replace("@%s@\n" % name, line + "\n")
    left = re.findall(r"@[A-Z_]+@", text)
    if left:
        raise ValueError("no line given for %s" % ", ".join(sorted(set(left))))
    return text


class Run:
    """One script run: exit code, output and the trace; pin() is the three as one text. The raw texts are read
    when the script exits and normalised when first asked for, so a test can name what the run made
    (Harness.names) before comparing."""

    def __init__(self, harness, process):
        self.harness = harness
        self.process = process
        self.code = process.returncode
        self.raw_trace = harness.trace()
        self.table = None

    def normalised(self, text):
        if self.table is None:
            self.table = self.harness.table()
        return self.harness.normalise(text, self.table)

    @property
    def stdout(self):
        return self.normalised(self.process.stdout)

    @property
    def stderr(self):
        return self.normalised(self.process.stderr)

    @property
    def trace(self):
        return self.normalised(self.raw_trace).splitlines()

    def pin(self):
        trace = "\n".join(self.trace) + "\n" if self.trace else ""
        return "exit %d\n--- stdout\n%s--- stderr\n%s--- trace\n%s" % (self.code, self.stdout, self.stderr, trace)


class Harness:
    # What a second project (test_second_profile.py) changes: the integration branch and the remote it is fetched
    # from, and files it adds to the repository's first commit (path -> text; a path under tools/ is executable).
    INTEGRATION = "next"
    REMOTE = "origin"
    SEED = {}

    def __init__(self):
        self.home = tempfile.mkdtemp(prefix="commit-chain.", dir=SCRATCH)
        self.log = os.path.join(self.home, "stub.log")
        self.state = os.path.join(self.home, "stub-state")
        os.makedirs(self.state)
        self.real = {name: os.path.realpath(tool(name)) for name in ("git", "bash", "timeout")}
        self.path = os.path.join(self.home, "bin") + os.pathsep + base_path()
        self.root = os.path.join(self.home, "Projects", "example.git")  # the project's bare repository
        self.main_wt = os.path.join(self.root, "main")
        self.wt = os.path.join(self.root, "wt-ship")
        self.factory = os.path.join(self.root, ".factory")  # the project's runtime home
        self.tool = os.path.join(self.home, "Projects", "software-factory")  # the tool's checkout
        self.pipeline = os.path.join(self.home, ".cache", "example-pipeline")  # the profile's links, work and tools
        self.scratch = os.path.join(self.home, ".cache", "example-scratch")
        self.tree = os.path.join(self.home, "evidence", "example")  # the profile's evidence tree
        self.attempt = os.path.join(self.tree, "Metadata", "attempts", SLUG)  # this delivery's folder
        self.message = os.path.join(self.home, "msg.txt")
        self.profile_commit = ""  # the commit holding factory.toml, set by use_profile
        self.names = {}  # more object names a test names after the run: label -> sha (a patch-id, a commit made)
        try:
            self._build()
            self.main_sha, self.next_sha = self._repository()
            self._home()
        except BaseException:
            self.cleanup()
            raise

    def cleanup(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def _write(self, relative, text):
        path = os.path.join(self.home, relative)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            handle.write(text)
        return path

    def _build(self):
        for folder in (".cache/example-scratch", "tmp", ".cache/example-pipeline/bin",
                       "evidence/example/Metadata/attempts", "evidence/example/Knowledge/Plans",
                       "evidence/example/Dev/governance"):
            os.makedirs(os.path.join(self.home, folder))
        self._write(".gitconfig", "[user]\n\tname = Fixture\n\temail = fixture@example.invalid\n"
                                  "[init]\n\tdefaultBranch = main\n")
        for name, (what, body) in SIMPLE.items():
            write_executable(os.path.join(self.home, "bin", name),
                             "#!/bin/bash\n# Stub %s: logs its arguments and %s.\nNAME=%s\n%slog \"$@\"\n%s\n"
                             % (name, what, name, LOG, body))
        write_executable(os.path.join(self.home, "bin", "gh"), GH)
        write_executable(os.path.join(self.home, "bin", "make"), MAKE)
        for name in ("git", "bash", "python3", "timeout"):
            real = sys.executable if name == "python3" else self.real[name]
            write_executable(os.path.join(self.home, "bin", name), wrapper(name, real))
        write_executable(os.path.join(self.home, "bin", "pi"), PI)
        for agent, text in AGENTS.items():
            self._write(".pi/agent/agents/%s.md" % agent, text)
        # The tool's checkout is a copy, so that a script which finds a sibling or the signer beside its own real
        # folder finds it under the temporary HOME, never in this repository.
        scripts = os.path.join(self.tool, "pipeline")
        os.makedirs(scripts)
        shutil.copytree(os.path.join(HERE, "testdata"), os.path.join(scripts, "testdata"))
        shutil.copytree(os.path.join(HERE, "checks"), os.path.join(scripts, "checks"),
                        ignore=shutil.ignore_patterns("test_*", "__pycache__"))
        shutil.copytree(os.path.join(os.path.dirname(HERE), "templates"), os.path.join(self.tool, "templates"))
        shutil.copytree(os.path.join(os.path.dirname(HERE), "signers"), os.path.join(self.tool, "signers"),
                        ignore=shutil.ignore_patterns("test_*", "__pycache__"))
        for name in sorted(os.listdir(HERE)):
            if name.startswith("test_") or name in ("testdata", "__pycache__"):
                continue
            if name.endswith(".sh") and name != "install.sh":
                shutil.copy2(os.path.join(HERE, name), os.path.join(scripts, name))
                write_executable(os.path.join(self.pipeline, name),
                                 wrapper(name, os.path.join(scripts, name), self.real["bash"]))
            elif name.endswith((".py", ".sh")):
                shutil.copy2(os.path.join(HERE, name), os.path.join(scripts, name))
                if name.endswith(".py"):
                    os.symlink(os.path.join(scripts, name), os.path.join(self.pipeline, name))
        write_executable(os.path.join(self.pipeline, "bin", "golangci-lint"), LINT)
        self._seal_pack()
        self._write("evidence/example/Knowledge/Plans/RELEASE-SETS.json",
                    json.dumps({"sets": [{"id": "S1", "packets": [PACKET]}]}) + "\n")
        # The plan validator where the profile's evidence.plan_validator names it, as new_packet.py leaves a store the
        # pipeline fills: the writer of a merge (record_merge.py) exits 2 without one that loads.
        self._write("evidence/example/Knowledge/Plans/" + tomllib.loads(fixture_text(PROFILE))["evidence"]["plan_validator"],
                    VALIDATOR)
        self._write("evidence/example/Metadata/attempts/%s/packet.json" % SLUG,
                    json.dumps({"packet_id": PACKET}) + "\n")
        self._write("evidence/example/Metadata/attempts/%s/findings.json" % SLUG, "[]\n")
        self._write("evidence/example/Metadata/attempts/%s/body.md" % SLUG, "# Fixture PR\n\nThe body.\n")
        self._write("msg.txt", "test: ship the fixture\n\nA body line.\n")

    def _home(self):
        """The project's runtime home in the bare repository, inside no worktree: what install.sh --project makes
        (mode 0700, a .gitignore holding *), the profile a review merged (use_profile), and the virtualenv attest.sh
        and ship.sh name (a stub)."""
        os.makedirs(os.path.join(self.factory, "venv", "bin"))
        write_executable(os.path.join(self.factory, "venv", "bin", "python"), SIGNER_PYTHON)
        os.chmod(self.factory, 0o700)  # the mode install.sh --project gives it
        self._write(os.path.relpath(os.path.join(self.factory, ".gitignore"), self.home), "*\n")
        self.use_profile()

    def use_profile(self, name=PROFILE, extra=""):
        """Give the fixture project a profile, as a project that has one: a commit of its repository holding
        factory.toml (a file of pipeline/testdata), made off every branch (a pinned id is never fetched), so the
        worktrees and their heads stay as the fixture made them; the home's source.toml names it. The harness does
        this for the example profile; a test may put another in its place, or add `extra` (TOML) to the end of it."""
        path = self._write("tmp/factory.toml", fixture_text(name) + extra)
        blob = self.git(self.root, "hash-object", "-w", path)
        os.remove(path)
        tree = self.git(self.root, "mktree", text="100644 blob %s\tfactory.toml\n" % blob)
        self.profile_commit = self.git(self.root, "commit-tree", tree, "-m", "factory.toml")
        self._write(os.path.relpath(os.path.join(self.factory, "source.toml"), self.home),
                    'ref = "%s"\n' % self.profile_commit)

    def _seal_pack(self):
        """The Dev pack record_reads.py checks: the profile's three reads, their manifest, and ACTIVE.json sealing
        it."""
        for relative in ("00-START-HERE.md", "AGENTS.md", "governance/CHANGE-LEDGER.md"):
            self._write("evidence/example/Dev/" + relative, "# %s\n\nFixture text.\n" % relative)
        dev = os.path.join(self.tree, "Dev")
        rows = []
        for here, _dirs, names in sorted(os.walk(dev)):
            for name in sorted(names):
                path = os.path.join(here, name)
                with open(path, "rb") as handle:
                    digest = hashlib.sha256(handle.read()).hexdigest()
                rows.append("%s  %s" % (digest, os.path.relpath(path, dev)))
        manifest = "\n".join(rows) + "\n"
        self._write("evidence/example/Dev/SHA256SUMS.txt", manifest)
        self._write("evidence/example/Metadata/ACTIVE.json", json.dumps(
            {"docs_pack_manifest_sha256": hashlib.sha256(manifest.encode()).hexdigest()}) + "\n")

    def _repository(self):
        origin = os.path.join(self.home, "Projects", "origin.git")
        seed = os.path.join(self.home, "seed")
        self.git(self.home, "init", "-q", "--bare", "-b", "main", origin)
        self.git(self.home, "init", "-q", "-b", "main", seed)
        self._write("seed/go.mod", "module example/fixture\n\ngo 1.23.0\n")
        self._write("seed/README.md", "# Fixture\n\nRead me.\n")
        self._write("seed/docs/RULES.md", "# Rules\n\nA short rule.\n")
        self._write("seed/.github/workflows/ci-next.yml", "name: ci-next\non: [push]\n")
        for name, body in (("security_gate.py", SECURITY_GATE), ("check_test_contract.py", TEST_CONTRACT),
                           ("base_checkers.py", BASE_CHECKERS), ("release_cli.py", RELEASE_CLI)):
            self._write("seed/scripts/" + name, body)
        write_executable(os.path.join(seed, "scripts", "merge_pr.sh"), MERGE_PR)
        for path, text in self.SEED.items():
            self._write("seed/" + path, text)
            if path.startswith("tools/"):
                os.chmod(os.path.join(seed, path), 0o755)
        self.git(seed, "add", "-A")
        self.git(seed, "commit", "-q", "-m", "base")
        main = self.git(seed, "rev-parse", "HEAD")
        self.git(seed, "push", "-q", origin, "main")
        self._write("seed/docs/RULES.md", "# Rules\n\nA short rule.\n\nA second rule, merged to next.\n")
        self.git(seed, "commit", "-q", "-am", "next")
        self.git(seed, "push", "-q", origin, "HEAD:refs/heads/" + self.INTEGRATION)
        shutil.rmtree(seed)
        self.git(self.home, "clone", "-q", "--bare", origin, self.root)
        if self.REMOTE != "origin":
            self.git(self.root, "remote", "rename", "origin", self.REMOTE)
        self.git(self.root, "config", "remote.%s.fetch" % self.REMOTE, "+refs/heads/*:refs/remotes/%s/*" % self.REMOTE)
        self.git(self.root, "fetch", "-q", self.REMOTE)
        next_sha = self.git(self.root, "rev-parse", "%s/%s" % (self.REMOTE, self.INTEGRATION))
        self.git(self.root, "worktree", "add", "-q", self.main_wt, "main")
        self.git(self.root, "worktree", "add", "-q", "-b", "feature/x", self.wt,
                 "%s/%s" % (self.REMOTE, self.INTEGRATION))
        # The change to ship: an edited file and a new one, uncommitted, on feature/x at next.
        with open(os.path.join(self.wt, "README.md"), "a") as handle:
            handle.write("\nAn edit to ship.\n")
        self._write("Projects/example.git/wt-ship/docs/NEW.md", "# New\n\nA new page.\n")
        return main, next_sha

    def git(self, repo, *args, text=None):
        """Real git in one repository of the fixture, under the temporary HOME, never in the caller's directory;
        `text` is the command's standard input."""
        return subprocess.run([self.real["git"], "-C", repo, *args], env=self.env(), capture_output=True, text=True,
                              check=True, input=text).stdout.strip()

    def env(self, **extra):
        """What a script gets: nothing of this process's environment, the stubs first on PATH, the temp HOME."""
        env = {"HOME": self.home, "PATH": self.path, "TMPDIR": os.path.join(self.home, "tmp"),
               "XDG_CONFIG_HOME": os.path.join(self.home, ".config"), "LC_ALL": "C.UTF-8",
               "GIT_AUTHOR_DATE": FIXED_DATE, "GIT_COMMITTER_DATE": FIXED_DATE, "PYTHONDONTWRITEBYTECODE": "1",
               "STUB_LOG": self.log, "STUB_STATE": self.state, "PI_SESSION_ID": "implementer-session-0001"}
        env.update(extra)
        return env

    def run(self, script, *args, **extra):
        """Run one pipeline script as its installed wrapper; the PR's merge commit is the fixture's next tip.
        The script gets a session of its own, and the run is not returned until nothing of it is left, so a
        `nohup ... &` child has logged its line."""
        extra.setdefault("GH_MERGE_SHA", self.next_sha)
        argv = [os.path.join(self.pipeline, script), *args]
        with subprocess.Popen(argv, cwd=self.home, env=self.env(**extra), stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, start_new_session=True) as child:
            try:
                out, err = child.communicate(timeout=300)
            except subprocess.TimeoutExpired:
                child.kill()
                child.communicate()
                raise
            pgid, code = child.pid, child.returncode
        self.settle(pgid)
        return Run(self, subprocess.CompletedProcess(argv, code, out, err))

    def settle(self, pgid, wait=30):
        """Wait until the script's process group is empty. The script ran as a session leader, so its group holds
        exactly what it left behind: a `nohup ... &` child, which the stub runs to its log line and exit."""
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            try:
                os.killpg(pgid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.005)
        raise RuntimeError("a process the script started is still running after %ss" % wait)

    def trace(self):
        if not os.path.exists(self.log):
            return ""
        with open(self.log) as handle:
            return handle.read()

    def forget_trace(self):
        """Empty the trace, before a second run in one test whose record must be that run's alone."""
        with open(self.log, "w"):
            pass

    def table(self):
        """Object names a run may print, and what to call each: the fixture's commits, then every object's type."""
        names = {"MAIN": self.git(self.root, "rev-parse", "%s/main" % self.REMOTE),
                 "NEXT": self.git(self.root, "rev-parse", "%s/%s" % (self.REMOTE, self.INTEGRATION))}
        names.update(self.names)
        head = self.git(self.wt, "rev-parse", "HEAD")
        if head not in names.values():
            names["HEAD"] = head
        objects = self.git(self.root, "cat-file", "--batch-all-objects", "--batch-check=%(objectname) %(objecttype)")
        return names, dict(line.split() for line in objects.splitlines())

    def normalise(self, text, table, allow=()):
        """HOME as ~, mktemp names, uuid7s and object names replaced. A name that maps to nothing, or the real home or
        this repository in the text, fails the test unless the path is in `allow` (a prompt that names a skill file
        under the real home on purpose)."""
        names, objects = table
        unmapped = []

        def name(match):
            token = match.group(1)
            for label, sha in names.items():
                if sha.startswith(token):
                    return label if len(token) == 40 else "%s[:%d]" % (label, len(token))
            for sha, kind in objects.items():
                if sha.startswith(token):
                    return "<%s>" % kind
            unmapped.append(token)
            return token

        text = HEX.sub(name, MKTEMP.sub(r"\1.XXXXXX", UUID7.sub("UUID", text.replace(self.home, "~"))))
        leaks = [p for p in (os.path.expanduser("~"), HERE) if p in text and p not in allow]
        if unmapped or leaks:
            raise AssertionError("unmapped object names %s; paths that must not appear %s" % (unmapped, leaks))
        return text

    def deliver(self, commit):
        """The delivery note record_delivery.py writes, for a packet already merged."""
        with open(os.path.join(self.attempt, "delivery.json"), "w") as handle:
            json.dump({"commit": commit, "packet_id": PACKET, "packet_sha256": "0" * 64,
                       "record_type": "example-packet-delivery-v1"}, handle, indent=2, sort_keys=True)

    def reject_pushes(self):
        """A pre-receive hook on the local origin that refuses every push silently: a real refusal, nothing stubbed."""
        write_executable(os.path.join(self.home, "Projects", "origin.git", "hooks", "pre-receive"),
                         "#!/bin/bash\nexit 1\n")


class HarnessTest(unittest.TestCase):
    """A fresh Harness per test, removed afterwards."""

    def setUp(self):
        self.h = Harness()
        self.addCleanup(self.h.cleanup)


class HarnessFixtureTest(HarnessTest):
    """The fixture itself, on which every script spec relies: the example project has its profile, and the harness
    built what that profile names."""

    def check(self):
        """`profile.py check --worktree wt-ship`: the tool's copy of the loader, run as the scripts run it, under
        the harness's environment. Its lines, or the failure."""
        result = subprocess.run([sys.executable, "-I", os.path.join(self.h.tool, "pipeline", "profile.py"), "check",
                                 "--worktree", self.h.wt], env=self.h.env(), capture_output=True, text=True, timeout=60)
        self.assertEqual((result.returncode, result.stderr), (0, ""), result.stdout)
        return result.stdout.splitlines()

    def loaded(self):
        """The fixture project's profile as the loader returns it, read in-process with the temporary HOME, so
        that a path written with ~ expands under it as it does for a script."""
        import profile
        with mock.patch.dict(os.environ, {"HOME": self.h.home}):
            return profile.load(self.h.wt, self.h.factory)

    def test_the_project_has_its_profile_in_its_home_and_the_loader_reads_it_from_a_pinned_commit(self):
        """The home is what install.sh --project makes and a review completes: mode 0700, ignored by itself, inside
        no worktree, its source.toml naming a commit that holds factory.toml. The commit is off every branch, so
        the loader neither fetches nor moves anything, and no worktree holds a copy of the profile."""
        h, home, commit = self.h, self.h.factory, self.h.profile_commit
        self.assertEqual(self.check(), [
            "home: " + home,
            "layout: bare (%s), common dir %s" % (h.root, h.root),
            "source: %s (pinned commit), path factory.toml" % commit,
            "commit: " + commit,
            "factory.toml: sha256 " + hashlib.sha256(fixture_text(PROFILE).encode()).hexdigest(),
            "evidence: root %s, tree example, attempts Metadata/attempts, plans Knowledge/Plans"
            % os.path.dirname(h.tree),
            "paths: links %s, work %s, scratch %s, tools %s" % (h.pipeline, h.pipeline, h.scratch, h.pipeline),
            "keys: %s (missing)" % os.path.join(home, "keys")])
        # The file the commit was made from is gone, and the commit is in no branch: the worktrees are as the
        # fixture made them (main clean; wt-ship at next, holding the change to ship and nothing else).
        self.assertEqual((os.listdir(os.path.join(h.home, "tmp")), h.git(h.root, "branch", "-a", "--contains", commit)),
                         ([], ""))
        self.assertEqual((h.git(h.wt, "ls-files", "--", "factory.toml"),
                          os.path.exists(os.path.join(h.wt, "factory.toml"))), ("", False))
        self.assertEqual((h.git(h.wt, "rev-parse", "HEAD"), h.git(h.root, "rev-parse", "origin/next"),
                          h.git(h.root, "rev-parse", "origin/main")), (h.next_sha, h.next_sha, h.main_sha))
        self.assertEqual((h.git(h.main_wt, "status", "--porcelain"), h.git(h.wt, "status", "--porcelain")),
                         ("", "M README.md\n?? docs/NEW.md"))
        self.assertEqual(stat.S_IMODE(os.stat(home).st_mode), 0o700)
        with open(os.path.join(home, ".gitignore")) as handle:
            self.assertEqual(handle.read(), "*\n")

    def test_another_profile_of_testdata_takes_the_example_one_s_place_the_same_way(self):
        """A test may put another profile of pipeline/testdata in the home: a pinned commit again, read the same,
        its paths (the blank profile's) expanded under the temporary HOME."""
        self.h.use_profile("blank-profile.toml")
        home, links = self.h.home, os.path.join(self.h.home, ".cache", "factory")
        self.assertEqual(self.check(), [
            "home: " + self.h.factory,
            "layout: bare (%s), common dir %s" % (self.h.root, self.h.root),
            "source: %s (pinned commit), path factory.toml" % self.h.profile_commit,
            "commit: " + self.h.profile_commit,
            "factory.toml: sha256 " + hashlib.sha256(fixture_text("blank-profile.toml").encode()).hexdigest(),
            "evidence: root %s, tree blank, attempts Metadata/attempts, plans Knowledge/Plans"
            % os.path.join(home, "factory", "evidence"),
            "paths: links %s, work %s, scratch %s, tools %s"
            % (links, links, os.path.join(home, ".cache", "factory-scratch"), links),
            "keys: %s (missing)" % os.path.join(self.h.factory, "keys")])

    def test_the_harness_built_what_the_profile_names_and_the_pack_is_sealed(self):
        """Every folder the harness built is where the profile's tables put it (so a change to one without the
        other fails here, not in a script's record), and the pack is sealed as record_reads.py checks it: every
        script that builds a record reads it there."""
        import record_reads
        loaded = self.loaded()
        evidence, paths = loaded.values["evidence"], loaded.values["paths"]
        tree = os.path.join(evidence["root"], evidence["tree"])
        self.assertEqual((loaded["name"], loaded["repository.slug"], evidence["root"], tree),
                         ("Example", "example/project", os.path.dirname(self.h.tree), self.h.tree))
        for key in ("attempts", "plans", "pack", "active"):  # under the tree; the manifest, inside the pack
            self.assertTrue(os.path.exists(os.path.join(tree, evidence[key])), key)
        self.assertTrue(os.path.exists(os.path.join(tree, evidence["pack"], evidence["pack_manifest"])),
                        "pack_manifest")
        self.assertEqual((os.path.join(tree, evidence["attempts"], SLUG), loaded["repository.release_worktree"],
                          paths["links"], paths["work"], paths["tools"], paths["scratch"]),
                         (self.h.attempt, self.h.main_wt, self.h.pipeline, self.h.pipeline, self.h.pipeline,
                          self.h.scratch))
        with open(os.path.join(tree, evidence["active"])) as handle:
            self.assertEqual(json.load(handle)["docs_pack_manifest_sha256"], record_reads.check_pack(evidence))
        self.assertEqual([read["path"] for read in record_reads.required_reads(evidence)],
                         list(evidence["required_reads"]))

    def test_the_gh_stub_answers_any_repository_and_fails_a_call_it_has_no_answer_for(self):
        """The slug a script asks for is the profile's and the trace pins it: the stub itself asks for none."""
        gh = os.path.join(self.h.home, "bin", "gh")
        for slug in ("example/project", "someone/else"):
            answered = subprocess.run([gh, "api", "repos/%s/actions/runs?head_sha=x&event=push" % slug],
                                      env=self.h.env(), capture_output=True, text=True, timeout=60)
            self.assertEqual((answered.returncode, answered.stdout), (0, '{"workflow_runs": []}'), slug)
        refused = subprocess.run([gh, "pr", "merge"], env=self.h.env(), capture_output=True, text=True, timeout=60)
        self.assertEqual((refused.returncode, refused.stdout, refused.stderr),
                         (1, "", "gh stub: no answer for: pr merge\n"))
