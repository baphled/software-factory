#!/usr/bin/env python3
"""subject.py: check commit subjects against a commitlint-style policy file the project names (`checks.commit_policy`).

  subject.py --config FILE [--at COMMIT] [--message-file FILE] [--header SUBJECT ...]

Enforced error-level (level 2) rules: type-enum, scope-enum, scope-empty (`[2, "never"]`: a scope is required;
off by default), subject-case (lower-case), subject-empty,
subject-max-length and header-max-length. A rule the file does not name takes the conventional default; lower levels
are ignored. Merge and Revert headers are accepted, as the conventional parser does. --message-file checks the first
line of a commit message file (a commit-msg hook); --header checks one subject (repeatable).
--at COMMIT (a 40-hex id) reads the policy file from that commit instead of the working tree, so a change cannot
alter the policy that judges it. Standard library only; no home, no network.

Exits: 0 every subject passes; 1 a subject breaks a rule (one `RULE: SUBJECT` line each on stderr); 2 the policy cannot
be used or there is nothing to check: a missing or unreadable file, a malformed or unsupported rule, a rule of level 2
this tool does not enforce in the form given, an unreadable message file, no subject at all. Nothing falls back to a
default policy: a gate that cannot read its policy fails.
"""
import argparse
import json
import re
import subprocess
import sys

HEADER_PARSE = re.compile(
    r"^(?P<type>[a-zA-Z]+)(?:\((?P<scope>[^)]*)\))?(?P<bang>!)?: (?P<subject>.*)$")
MERGE_HEADER = re.compile(r"^Merge (branch|pull request|remote-tracking)?")
REVERT_HEADER = re.compile(r'^Revert ["“]')
COMMIT_ID = re.compile(r'[0-9a-f]{40}')
MAX_BYTES = 1 << 20  # no policy file or message line is read past this

DEFAULT_CONFIG = {
    "type-enum": [2, "always", ["feat", "fix", "docs", "refactor", "test",
                                "chore", "perf", "ci", "build", "revert", "style"]],
    "scope-enum": [2, "always", []],
    "scope-empty": [0, "never"],
    "subject-case": [2, "always", "lower-case"],
    "subject-empty": [2, "never"],
    "subject-max-length": [2, "always", 72],
    "header-max-length": [2, "always", 100],
}
# What each rule's value must be when it is an error: (applicability word, kind of the third item or None).
RULE_FORM = {"type-enum": ("always", list), "scope-enum": ("always", list), "scope-empty": ("never", None),
             "subject-case": ("always", str),
             "subject-empty": ("never", None), "subject-max-length": ("always", int),
             "header-max-length": ("always", int)}


class PolicyError(Exception):
    """The policy cannot be read or used: exit 2."""


def policy_text(path, at, repo=None):
    """The policy file's text: from the working tree, or from commit `at` of `repo` (default: the working directory's)."""
    if at is None:
        try:
            with open(path, encoding="utf-8") as handle:
                text = handle.read(MAX_BYTES + 1)
        except (OSError, ValueError) as error:
            raise PolicyError("cannot read %s: %s" % (path, getattr(error, "strerror", None) or error)) from None
        if len(text) > MAX_BYTES:
            raise PolicyError("%s is larger than %d bytes" % (path, MAX_BYTES))
        return text
    if not COMMIT_ID.fullmatch(at):
        raise PolicyError("--at %r: expected a 40-hex commit id" % at)
    if path.startswith("/") or ".." in path.split("/") or not path:
        raise PolicyError("%r is not a path inside the repository" % path)
    done = subprocess.run(["git", *(["--git-dir", repo] if repo else []), "show", "%s:%s" % (at, path)], capture_output=True, check=False)
    if done.returncode:
        raise PolicyError("cannot read %s at %s: %s" % (path, at, done.stderr.decode("utf-8", "replace").strip()))
    if len(done.stdout) > MAX_BYTES:
        raise PolicyError("%s at %s is larger than %d bytes" % (path, at, MAX_BYTES))
    try:
        return done.stdout.decode("utf-8")
    except UnicodeDecodeError:
        raise PolicyError("%s at %s is not UTF-8" % (path, at)) from None


def error_level(rule):
    """Return the severity of a commitlint rule tuple, or 0 when absent."""
    return rule[0] if isinstance(rule, list) and rule else 0


def check_rule(name, rule):
    """Raise PolicyError when an error-level rule is not in the form this tool enforces."""
    level = rule[0] if isinstance(rule, list) and rule else None
    if isinstance(level, bool) or not isinstance(level, int) or level not in (0, 1, 2):
        raise PolicyError("rule %s: expected [level, applicable, value] with level 0, 1 or 2" % name)
    if level < 2:
        return
    applicable, kind = RULE_FORM[name]
    wanted = 2 if kind is None else 3
    if len(rule) != wanted or rule[1] != applicable:
        raise PolicyError("rule %s: only the form [2, %r%s] is enforced" % (name, applicable, "" if kind is None
                                                                           else ", value"))
    if kind is not None and (not isinstance(rule[2], kind) or isinstance(rule[2], bool)):
        raise PolicyError("rule %s: the value must be a%s %s" % (name, "n" if kind is int else "", kind.__name__))
    if kind is list and not all(isinstance(item, str) for item in rule[2]):
        raise PolicyError("rule %s: the value must list strings" % name)
    if kind is int and rule[2] < 0:
        raise PolicyError("rule %s: the length cannot be negative" % name)
    if name == "subject-case" and rule[2] != "lower-case":
        raise PolicyError("rule subject-case: only lower-case is enforced, not %r" % rule[2])


def load_config(path, at=None, repo=None):
    """The policy: defaults for the rules the file does not name, then the file's own. Raises PolicyError."""
    try:
        data = json.loads(policy_text(path, at, repo))
    except ValueError as error:
        raise PolicyError("%s is not JSON: %s" % (path, error)) from None
    rules = data.get("rules", {}) if isinstance(data, dict) else None
    if not isinstance(rules, dict):
        raise PolicyError("%s: expected an object with a `rules` object" % path)
    config = {**DEFAULT_CONFIG, **rules}
    for name in RULE_FORM:
        check_rule(name, config[name])
    return config


def type_violation(parts, config):
    """Return the type-enum violation, or None."""
    allowed = config.get("type-enum", [])
    if error_level(allowed) >= 2 and parts["type"] not in allowed[2]:
        return f"type must be one of {allowed[2]}"
    return None


def scope_violation(parts, config):
    """Return the scope-enum violation, or None."""
    allowed = config.get("scope-enum", [])
    if parts["scope"] is not None and error_level(allowed) >= 2 \
            and allowed[2] and parts["scope"] not in allowed[2]:
        return f"scope must be one of {allowed[2]}"
    return None


def scope_empty_violation(parts, config):
    """Return the scope-empty violation (a scope is required), or None."""
    if error_level(config.get("scope-empty", [])) >= 2 and not (parts["scope"] or "").strip():
        return "scope may not be empty"
    return None


def empty_violation(subject, config):
    """Return the subject-empty violation, or None."""
    if error_level(config.get("subject-empty", [])) >= 2 and not subject.strip():
        return "subject may not be empty"
    return None


def subject_length_violation(subject, config):
    """Return the subject-max-length violation, or None."""
    max_subject = config.get("subject-max-length", [])
    if error_level(max_subject) >= 2 and len(subject) > max_subject[2]:
        return f"subject must be at most {max_subject[2]} characters"
    return None


def header_length_violation(header, config):
    """Return the header-max-length violation, or None."""
    max_header = config.get("header-max-length", [])
    if error_level(max_header) >= 2 and len(header) > max_header[2]:
        return f"header must be at most {max_header[2]} characters"
    return None


def case_violation(parts, config):
    """Return the lower-case violation, or None."""
    case_rule = config.get("subject-case", [])
    if error_level(case_rule) >= 2 and parts["subject"] != parts["subject"].lower():
        return "subject must be lower-case"
    return None


def validate_header(header, config):
    """Return the list of violations for one commit subject header."""
    if MERGE_HEADER.match(header) or REVERT_HEADER.match(header):
        return []
    match = HEADER_PARSE.match(header)
    if match is None:
        return ["subject may not be empty"]
    parts = match.groupdict()
    found = (type_violation(parts, config), scope_violation(parts, config),
             scope_empty_violation(parts, config), case_violation(parts, config),
             empty_violation(parts["subject"], config), subject_length_violation(parts["subject"], config),
             header_length_violation(header, config))
    return [violation for violation in found if violation]


def first_line(path):
    """The first line of a commit message file."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.readline(MAX_BYTES).rstrip("\n")
    except (OSError, ValueError) as error:
        raise PolicyError("cannot read %s: %s" % (path, getattr(error, "strerror", None) or error)) from None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    parser.add_argument("--message-file", help="git commit-msg message file")
    parser.add_argument("--header", action="append", default=[], help="one commit subject to validate")
    parser.add_argument("--config", required=True, help="the policy file (checks.commit_policy)")
    parser.add_argument("--at", help="read the policy file from this commit (40-hex)")
    arguments = parser.parse_args(argv)
    try:
        headers = list(arguments.header)
        if arguments.message_file:
            headers.insert(0, first_line(arguments.message_file))
        if not headers:
            raise PolicyError("nothing to check: give --message-file or --header")
        config = load_config(arguments.config, arguments.at)
    except PolicyError as error:
        print("commit subject check: %s" % error, file=sys.stderr)
        return 2
    failed = False
    for header in headers:
        for violation in validate_header(header, config):
            failed = True
            print(f"{violation}: {header}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
