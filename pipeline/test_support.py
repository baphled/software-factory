"""Stub harness for the delivery scripts: a temporary HOME, real git on temporary repositories, stubs on PATH.

Nothing here reaches GitHub, the real ~/.cache, ~/Dropbox, a key or a unit. What the harness builds under the
temporary HOME, mirroring the paths the scripts hard-code:

| Under HOME | What it is |
|---|---|
| `bin/` | first on PATH: stubs for `gh`, `make`, `npm`, `go`, `systemctl`, `journalctl`, `date`, `sleep`, `nohup` and `pi`, and wrappers for `git`, `bash`, `python3` and `timeout` that log their arguments and run the real one. `STUB_FAIL=make:<target>` or `STUB_FAIL=systemctl` makes that one fail; `GH_PR_NUMBER` is the PR `gh pr view` answers (7; empty: no PR; `GH_PR_CREATE=1`: not there yet, so `gh pr create` runs), `GH_COPILOT_REVIEWS`/`GH_COPILOT_COMMENTS` what Copilot has given a head |
| `.cache/flowstate-pipeline/` | as `install.sh` leaves it: every `*.sh` a wrapper that logs its arguments and runs the real script, every `*.py` a link to it, `bin/golangci-lint` a stub where the scripts look for it |
| `.cache/flowstate-scratch/`, `tmp/` | the scratch folder the scripts expect to exist, and `$TMPDIR` |
| `.pi/agent/agents/` | one definition per agent in AGENTS, for `pi-review.sh`; `.pi/agent/sessions/` is left to the tests |
| `Projects/origin.git` | the bare `origin`: `main` one commit behind `next` |
| `Projects/FlowState.git` | a bare clone of it with two linked worktrees, `main` and `wt-ship`; the scripts are given `wt-ship` |
| `Projects/FlowState.git/.factory/` | FlowState's runtime home, as `install.sh --project` leaves it before the move: `venv/bin/python` is the signer's Python, a stub that writes the `--out` file |
| `Projects/software-factory/` | the tool's checkout, as the links point into it: a copy of `pipeline/` (every script a script finds beside itself, and `attest.sh` the signer beside it) |
| `Dropbox/FlowState/` | a sealed Dev pack (the four reads and the seal `record_reads.py` checks), `Metadata/attempts/<slug>/`, `Knowledge/Plans/RELEASE-SETS.json` |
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
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRATCH = "/var/tmp"  # the temporary HOME: ship.sh's 5 GB disk guard must see a real disk, and /tmp is a tmpfs here
FIXED_DATE = "2026-12-07T00:00:00 +0000"
SLUG = "fixture-packet"
PACKET = "P/fixture"
MKTEMP = re.compile(r"\b(ship|security|push|carry|precheck|release-tool|tmp)\.[A-Za-z0-9]{6,10}\b")
UUID7 = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\b")
HEX = re.compile(r"(?<![0-9a-fA-F])([0-9a-f]{7,40})(?![0-9a-fA-F])")

LOG = r'''log() { local a="${*}"; a=${a//$'\n'/⏎}; [[ -n $a ]] && a=" $a"; printf '%s%s\n' "$NAME" "$a" >> "$STUB_LOG"; }
'''
GH = r'''#!/bin/bash
# Stub gh: answers the calls the pipeline makes from the harness's inputs; a call it has no answer for fails.
NAME=gh
''' + LOG + r'''log "$@"
case "$1 $2" in
  "api graphql") printf '%s' "$GH_THREADS";;
  "api repos/baphled/FlowState/actions/runs?"*)
    runs=${GH_RUNS:-}; [[ -n $runs ]] || runs='{"workflow_runs": []}'; printf '%s' "$runs";;
  "api repos/baphled/FlowState/actions/runs/"*)
    jobs=${GH_JOBS:-}; [[ -n $jobs ]] || jobs='{"jobs": []}'; printf '%s' "$jobs";;
  "api repos/baphled/FlowState/commits/"*)
    case "$*" in
      *"/check-runs"*) echo "${GH_PENDING:-0}";;
      *"[0].description"*) echo "${GH_ADMISSION_DESCRIPTION:-admitted}";;
      *"[0].state"*) echo "${GH_ADMISSION_STATE:-success}";;
    esac;;
  "api repos/baphled/FlowState/pulls/"*)
    case "$2" in
      */reviews) echo "${GH_COPILOT_REVIEWS:-0}";;
      */comments) printf '%s' "${GH_COPILOT_COMMENTS:-}";;
    esac;;
  "pr checks"*) printf 'Lint & Format\tpass\nTest (ubuntu-latest)\tpass\nBuild\tpass\n';;
  "pr create") echo "${GH_PR_URL:-https://github.com/baphled/FlowState/pull/${GH_PR_NUMBER:-7}}";;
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
# Stub golangci-lint. It prints "0 issues.": ship.sh's lint line is a set -e pipeline that ends in grep, which
# stops the script unless some line matches.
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
# trace gets only the count. Prints PI_REPLY; exits with PI_EXIT (default 0).
printf '%s\0' "$@" > "$STUB_STATE/pi.argv"
args=("$@")
for ((i = 1; i < ${#args[@]}; i++)); do
  [[ ${args[i]} == --append-system-prompt && -f ${args[i + 1]} ]] && cp -- "${args[i + 1]}" "$STUB_STATE/pi.system-prompt"
done
printf 'pi %d args; exit %s\n' "$#" "${PI_EXIT:-0}" >> "$STUB_LOG"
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
    def __init__(self):
        self.home = tempfile.mkdtemp(prefix="commit-chain.", dir=SCRATCH)
        self.log = os.path.join(self.home, "stub.log")
        self.state = os.path.join(self.home, "stub-state")
        os.makedirs(self.state)
        self.real = {name: os.path.realpath(tool(name)) for name in ("git", "bash", "timeout")}
        self.path = os.path.join(self.home, "bin") + os.pathsep + base_path()
        self.root = os.path.join(self.home, "Projects", "FlowState.git")
        self.main_wt = os.path.join(self.root, "main")
        self.wt = os.path.join(self.root, "wt-ship")
        self.pipeline = os.path.join(self.home, ".cache", "flowstate-pipeline")
        self.factory = os.path.join(self.root, ".factory")  # FlowState's runtime home
        self.tool = os.path.join(self.home, "Projects", "software-factory")  # the tool's checkout
        self.attempt = os.path.join(self.home, "Dropbox", "FlowState", "Metadata", "attempts", SLUG)
        self.message = os.path.join(self.home, "msg.txt")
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
        for folder in (".cache/flowstate-scratch", "tmp", ".cache/flowstate-pipeline/bin",
                       "Dropbox/FlowState/Metadata/attempts", "Dropbox/FlowState/Knowledge/Plans",
                       "Dropbox/FlowState/Dev/governance"):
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
        self._write("Dropbox/FlowState/Knowledge/Plans/RELEASE-SETS.json",
                    json.dumps({"sets": [{"id": "S1", "packets": [PACKET]}]}) + "\n")
        self._write("Dropbox/FlowState/Metadata/attempts/%s/packet.json" % SLUG,
                    json.dumps({"packet_id": PACKET}) + "\n")
        self._write("Dropbox/FlowState/Metadata/attempts/%s/findings.json" % SLUG, "[]\n")
        self._write("Dropbox/FlowState/Metadata/attempts/%s/body.md" % SLUG, "# Fixture PR\n\nThe body.\n")
        self._write("msg.txt", "test: ship the fixture\n\nA body line.\n")

    def _home(self):
        """FlowState's runtime home in the bare repository, inside no worktree: the virtualenv attest.sh and ship.sh
        name (a stub), nothing else; the real home is made by install.sh --project and the move."""
        os.makedirs(os.path.join(self.factory, "venv", "bin"))
        write_executable(os.path.join(self.factory, "venv", "bin", "python"), SIGNER_PYTHON)
        os.chmod(self.factory, 0o700)  # the mode install.sh --project gives it

    def _seal_pack(self):
        """The Dev pack record_reads.py checks: three files, their manifest, and ACTIVE.json sealing it."""
        for relative in ("00-AGENT-READ-FIRST.md", "AGENTS.md", "governance/OWNER-DECISIONS-AND-OPEN-QUESTIONS.md"):
            self._write("Dropbox/FlowState/Dev/" + relative, "# %s\n\nFixture text.\n" % relative)
        dev = os.path.join(self.home, "Dropbox", "FlowState", "Dev")
        rows = []
        for here, _dirs, names in sorted(os.walk(dev)):
            for name in sorted(names):
                path = os.path.join(here, name)
                with open(path, "rb") as handle:
                    digest = hashlib.sha256(handle.read()).hexdigest()
                rows.append("%s  %s" % (digest, os.path.relpath(path, dev)))
        manifest = "\n".join(rows) + "\n"
        self._write("Dropbox/FlowState/Dev/SHA256SUMS.txt", manifest)
        self._write("Dropbox/FlowState/Metadata/ACTIVE.json", json.dumps(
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
        self.git(seed, "add", "-A")
        self.git(seed, "commit", "-q", "-m", "base")
        main = self.git(seed, "rev-parse", "HEAD")
        self.git(seed, "push", "-q", origin, "main")
        self._write("seed/docs/RULES.md", "# Rules\n\nA short rule.\n\nA second rule, merged to next.\n")
        self.git(seed, "commit", "-q", "-am", "next")
        self.git(seed, "push", "-q", origin, "HEAD:refs/heads/next")
        shutil.rmtree(seed)
        self.git(self.home, "clone", "-q", "--bare", origin, self.root)
        self.git(self.root, "config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*")
        self.git(self.root, "fetch", "-q", "origin")
        next_sha = self.git(self.root, "rev-parse", "origin/next")
        self.git(self.root, "worktree", "add", "-q", self.main_wt, "main")
        self.git(self.root, "worktree", "add", "-q", "-b", "feature/x", self.wt, "origin/next")
        # The change to ship: an edited file and a new one, uncommitted, on feature/x at next.
        with open(os.path.join(self.wt, "README.md"), "a") as handle:
            handle.write("\nAn edit to ship.\n")
        self._write("Projects/FlowState.git/wt-ship/docs/NEW.md", "# New\n\nA new page.\n")
        return main, next_sha

    def git(self, repo, *args):
        """Real git in one repository of the fixture, under the temporary HOME, never in the caller's directory."""
        return subprocess.run([self.real["git"], "-C", repo, *args], env=self.env(), capture_output=True, text=True,
                              check=True).stdout.strip()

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
        names = {"MAIN": self.git(self.root, "rev-parse", "origin/main"),
                 "NEXT": self.git(self.root, "rev-parse", "origin/next")}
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
                       "record_type": "flowstate-packet-delivery-v1"}, handle, indent=2, sort_keys=True)

    def reject_pushes(self):
        """A pre-receive hook on the local origin that refuses every push silently: a real refusal, nothing stubbed."""
        write_executable(os.path.join(self.home, "Projects", "origin.git", "hooks", "pre-receive"),
                         "#!/bin/bash\nexit 1\n")


class HarnessTest(unittest.TestCase):
    """A fresh Harness per test, removed afterwards."""

    def setUp(self):
        self.h = Harness()
        self.addCleanup(self.h.cleanup)
