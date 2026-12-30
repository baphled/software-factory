"""The files that stay in `paths.work` when `evidence.deliveries = "store"`: the keep list, stated once.

KEEP holds one entry per file-name pattern: the pattern, the script that still uses the file, and why it stays.
In a pattern `SLUG` is the delivery's slug or key, `N` is a pull request number and `*` is any text. GATE_LOG is
not a fixed name: matches() reads the `log` names of the gates and commands from the loaded profile it is given,
where a `$FACTORY_SLUG` word is the slug and any other `$WORD` matches any text (`$FACTORY_NAME` included).
A file the list matches is never copied and never deleted by a migration. This module reads and never writes.
"""
import re
from typing import NamedTuple


class Keep(NamedTuple):
    pattern: str
    script: str
    reason: str


GATE_LOG = "<the log name of a gate or command>"
KEEP = (
    Keep("SLUG-queue-msg.txt", "wait-merge.sh", "the message of the head that is in the merge queue"),
    Keep("pr-N-attest.argv", "wait-merge.sh",
         "the arguments the queue runs the attest with (attest.sh writes it); a command line stays out of the store"),
    Keep("*.num", "wait-merge.sh",
         "a pull request's number (open-pr.sh writes it); the queue finds the delivery's key by it"),
    Keep("merge-trial.lock", "wait-merge.sh", "the lock every merge runs under (flock); it holds no data"),
    Keep("SLUG.sid", "rebase-confirm.sh",
         "the reviewer session that confirms a rebased head (open-pr.sh writes it)"),
    Keep("SLUG-ship.log", "rebase-confirm.sh", "the state of a rebase confirmation that is under way"),
    Keep("SLUG-rebase.txt", "rebase-confirm.sh", "the state of a rebase confirmation that is under way"),
    Keep("SLUG-rebase.out", "rebase-confirm.sh", "the state of a rebase confirmation that is under way"),
    Keep(GATE_LOG, "gates.py", "a gate's whole output, named by the profile and not by a delivery"),
)


def _regex(pattern, slug):
    """A fixed pattern as a regular expression for one slug."""
    out = []
    for part in re.split(r"(SLUG|N|\*)", pattern):
        out.append({"SLUG": re.escape(slug), "N": "[0-9]+", "*": ".*"}.get(part) or re.escape(part))
    return "".join(out)


def gate_log_names(profile):
    """The `log` names of the profile's gates and commands; none for a profile (or None) that names no gate."""
    values = profile if isinstance(profile, dict) else getattr(profile, "values", None) or {}
    gates = values.get("gates") or ()
    commands = values.get("commands") or {}
    items = list(gates) + list(commands.values() if hasattr(commands, "values") else commands)
    return [item["log"] for item in items if item.get("log")]


def _log_regex(name, slug):
    out = []
    for part in re.split(r"(\$\{?[A-Za-z_][A-Za-z0-9_]*\}?)", name):
        word = part.strip("${}") if part.startswith("$") else None
        out.append(".*" if word and word != "FACTORY_SLUG" else re.escape(slug) if word else re.escape(part))
    return "".join(out)


def matches(name, slug, profile=None):
    """True when NAME (a file name, no folder) is one the keep list names for SLUG under PROFILE."""
    for entry in KEEP:
        if entry.pattern == GATE_LOG:
            if any(re.fullmatch(_log_regex(log, slug), name) for log in gate_log_names(profile)):
                return True
        elif re.fullmatch(_regex(entry.pattern, slug), name):
            return True
    return False
