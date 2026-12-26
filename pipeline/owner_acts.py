#!/usr/bin/env python3
"""owner_acts.py PLANS_DIR ATTEMPTS_DIR JOBS_DIR | --worktree DIR [--jobs DIR]: print every act that waits.

One read-only list, one line per act, from the plans, attempts and jobs folders: the owner's acts, then the agent's:
  - `key: JOB: QUESTION` -- a job's decide.md holds an unanswered `Owner-only:` decision that names a profile key
    of owner_decision.RESERVED (release.auto, release.live_checkout);
  - `job: JOB: KIND: QUESTION` -- any other unanswered `Owner-only:` decision;
  - `agent: plan: NAME` -- the latest revision of a plan file with a reviewer's ACCEPT (a plan-approval.json of any
    attempt, verdict ACCEPT, naming the plan's file and its sha256) and no index row of that name and sha256: an agent
    installs it in a signer turn;
  - `agent: validator: ... run: COMMAND` -- this checkout's validate_plan.py differs from the installed one, which the
    index pins. COMMAND is one `plans_install.py --ack-validator` line naming every plan above (or the placeholder
    PLAN when none waits), with a `--review` and an `--author` placeholder per plan; an agent runs it in a signer turn.
No act at all prints `nothing for the owner`, alone. The installed validator is compared after its PLAN, PACKET,
SECTION and AS_WRITTEN reset.
It never installs, signs or runs the command it prints, and it never reads `.factory`: it opens only the three folders,
the validator beside it and, for --worktree, the profile of the worktree's HEAD commit (profile.load_at: no project
home, no fetch, no network). Exit 0 printed; 2 usage, an unreadable profile or an unlistable folder. Standard library only.
"""
import hashlib
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import profile  # noqa: E402
import plan_list  # noqa: E402
import plans_install  # noqa: E402

USAGE = "usage: owner_acts.py PLANS_DIR ATTEMPTS_DIR JOBS_DIR | --worktree DIR [--jobs DIR]"
NOTHING = "nothing for the owner"
CONSTANTS = re.compile(r"^(PLAN|PACKET|SECTION) = .*$", re.M)
WRITTEN = re.compile(r"^AS_WRITTEN = .*$", re.M)


class Unreadable(Exception):
    """A folder that cannot be listed."""


def checker():
    """pipeline/checks/owner_decision.py, loaded by path."""
    spec = importlib.util.spec_from_file_location("owner_decision", os.path.join(HERE, "checks", "owner_decision.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def names_of(folder):
    try:
        return sorted(os.listdir(folder))
    except OSError as error:
        raise Unreadable("cannot list %s: %s" % (folder, error.strerror)) from None


def bare(raw):
    """A validator's text with the constants an install fills in reset."""
    return WRITTEN.sub("AS_WRITTEN = ()", CONSTANTS.sub(lambda m: "%s = None" % m[1], raw.decode("utf-8", "replace")))


def tidy(text):  # control characters as spaces: a folder or question cannot move the terminal
    return plan_list.UNSAFE.sub(" ", text)


def accepted(plans, attempts):
    """Names of the plan files a reviewer accepted (a plan-approval.json verdict ACCEPT) that have no index row."""
    listing = names_of(plans)
    index = plans_install.read_or_none(os.path.join(plans, "PLAN-INDEX.md")) or b""
    matches = (plans_install.ROW.match(line) for line in index.decode("utf-8", "replace").splitlines())
    rows = {m.groups() for m in matches if m}
    found = set()
    for slug in names_of(attempts):
        raw = plans_install.read_or_none(os.path.join(attempts, slug, "plan-approval.json"))
        try:
            record = json.loads(raw)
            name, sha = os.path.basename(record["plan_ref"]), record["plan_sha256"]
            ok = record["verdict"] == "ACCEPT" and isinstance(sha, str)
            there = plans_install.read_or_none(os.path.join(plans, name))  # ValueError: a NUL in the name
        except (TypeError, ValueError, KeyError, AttributeError, RecursionError):
            continue
        if ok and there is not None and (name, sha) not in rows and hashlib.sha256(there).hexdigest() == sha:
            found.add(name)
    return sorted(name for name in found if not superseded(name, listing))


def superseded(name, folder_names):
    """True when the folder holds a later revision of NAME's plan."""
    here = plan_list.NAME.fullmatch(name)
    for other in folder_names:
        later = plan_list.NAME.fullmatch(other)
        if here and later and later[1] == here[1] and int(later[2]) > int(here[2]):
            return True
    return False


def held_jobs(jobs):
    """[(folder, kind, question)] of the jobs whose decide.md holds an unanswered Owner-only: decision."""
    module, held = checker(), []
    for folder in names_of(jobs):
        raw = plans_install.read_or_none(os.path.join(jobs, folder, "decide.md"))
        if raw is None:
            continue
        lines = raw.decode("utf-8", "replace").splitlines()
        for number, message in module.faults_of(lines, True):
            if not message.startswith("an owner-only decision waits"):
                continue
            start = number - 1  # the decision's `Owner decision:` line
            body = lines[start + 1:]
            end = next((i for i, line in enumerate(body) if line.startswith("Owner decision:")), len(body))
            kind = next((x.split(":", 1)[1].strip() for x in body[:end] if x.startswith("Owner-only:")), "")
            held.append((folder, kind, lines[start].split(":", 1)[1].strip()))
    return held


def acts(plans, attempts, jobs, validator_raw, worktree="WORKTREE"):
    """The list's lines; every folder is read first, so an unreadable one raises Unreadable before any line."""
    waiting = accepted(plans, attempts)
    held = held_jobs(jobs)
    agent = ["agent: plan: %s" % tidy(name) for name in waiting]
    installed = plans_install.read_or_none(os.path.join(plans, "validate_plan.py"))
    if installed is not None and bare(installed) != bare(validator_raw):
        names = waiting or ["PLAN"]
        command = "python3 -I pipeline/plans_install.py %s %s %s %s --ack-validator" % (
            shlex.quote(worktree), " ".join(shlex.quote(os.path.join(plans, n)) for n in names),
            " ".join("--review %s=REVIEWER_SESSION" % shlex.quote(n) for n in names),
            " ".join("--author %s=AUTHOR_SESSION" % shlex.quote(n) for n in names))
        agent.append(tidy("agent: validator: this checkout's validate_plan.py differs from the installed one; run: "
                          + command))
    keys = set(re.findall(r"\b[a-z]+\.[a-z_]+\b", " ".join(checker().RESERVED)))
    lines = []
    for folder, kind, question in held:
        if keys & set(re.findall(r"\b[a-z]+\.[a-z_]+\b", question)):
            lines.append("key: %s: %s" % (tidy(folder), tidy(question)))
        else:
            lines.append("job: %s: %s: %s" % (tidy(folder), tidy(kind), tidy(question)))
    return lines + agent or [NOTHING]


def home_less_profile(worktree):
    """The profile at the worktree's HEAD commit, by profile.load_at: no project home, no fetch, no network."""
    run = subprocess.run(["git", "-C", worktree, "rev-parse", "HEAD"], capture_output=True, text=True, check=False)
    return profile.load_at(worktree, run.stdout.strip())[0]


def main(argv):
    try:
        if len(argv) == 3 and not argv[0].startswith("-"):
            plans, attempts, jobs, worktree = argv[0], argv[1], argv[2], "WORKTREE"
        elif argv[:1] == ["--worktree"] and len(argv) in (2, 4) and (len(argv) == 2 or argv[2] == "--jobs"):
            values = home_less_profile(argv[1])
            evidence = values["evidence"]
            root = os.path.expanduser(evidence["root"])
            base = os.path.join(root, evidence["tree"])
            plans, attempts = os.path.join(base, evidence["plans"]), os.path.join(base, evidence["attempts"])
            jobs, worktree = (argv[3] if len(argv) == 4 else os.path.join(root, "jobs")), argv[1]
        else:
            sys.stderr.write(USAGE + "\n")
            return 2
        with open(os.path.join(HERE, "validate_plan.py"), "rb") as handle:
            source = handle.read()
        out = acts(plans, attempts, jobs, source, worktree)
    except (profile.Refusal, Unreadable, OSError) as error:
        sys.stderr.write("owner_acts: " + " ".join(str(error).split()) + "\n")
        return 2
    sys.stdout.write("\n".join(out) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
