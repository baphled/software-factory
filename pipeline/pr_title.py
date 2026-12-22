#!/usr/bin/env python3
"""pr_title.py: build a pull request title from a packet record's plain title (the plain-names plan, section 5).

    <type>(<scope>): <words> (<plan id> <packet id>)

Pure functions of the record's `title` and `packet_id`, the change kinds (`checks.change_kinds`) and the commit policy
(`checks.commit_policy`, read through checks/subject.py, the policy the subject check enforces).

The type comes from the kind word K of the title's label (`feature` of `feature-parallel-delivery-scheduler`), by the
first of four steps: the type of the change kind whose branch prefix is K; K, when a change kind's type is K; K, when
the policy's `type-enum` lists it; the fallback (`feature` is `feat`, `research` is `docs`). The type must be in the
`type-enum` when the policy enforces one. A kind no step covers is refused, naming it.

The words are the first that fit of: the text after `: ` (the whole title when it has none), then the label's words.
Nothing is cut: when neither fits, building is refused and the caller needs `--title TEXT`. The limits are the policy's
`header-max-length` (the whole title) and `subject-max-length` (the text after `: `); with no policy, 72 columns for
the whole title. A level 2 `subject-case` of `lower-case` lower-cases the whole text after `: `, bracket included;
the fit is measured on the text as sent. Standard library only; the checks are imported by path.

    pr_title.py [--kinds TEXT] [--policy PATH] [--scope TEXT] RECORD
    pr_title.py --scope-of-stdin

The second form prints the scope the commit subjects on stdin share. The scope is the one scope every commit of
the branch carries (scope_of; a subject with no scope is skipped); `--scope ""` means they give none, which is
refused.
Without `--scope` the title has no scope.

prints the title built from the packet record RECORD (read with evidence_store.read_json) and exits 0. It exits 1,
printing one line to stderr, for a record that is absent or unreadable, a `title` or `packet_id` that is missing or
not text, a `packet_id` or built title holding a control character, or a title no rule lets it build; 2 for a bad call.
open-pr.sh refuses the PR on these for a call without `--title`; with `--title` the typed text is the title.
"""
import importlib.util
import os
import re
import sys
from collections import namedtuple

HERE = os.path.dirname(os.path.abspath(__file__))
FALLBACK = {"feature": "feat", "research": "docs"}
LABEL = re.compile(r"[a-z][a-z0-9]*(?:-[a-z][a-z0-9]*)+")
CONTROL = re.compile("[\x00-\x1f\x7f\ud800-\udfff]")  # control characters and lone surrogates (no UTF-8 form)
LOADED = {}

# the type-enum list and whether it is enforced; the header and subject column limits or None; whether to lower-case
Rules = namedtuple("Rules", "types enforce_types header_max subject_max lower")


class TitleError(ValueError):
    """No title can be built; the message says why."""


def _module(name):
    if name not in LOADED:
        spec = importlib.util.spec_from_file_location("pr_title_" + name, os.path.join(HERE, "checks", name + ".py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        LOADED[name] = module
    return LOADED[name]


def subject():
    return _module("subject")


def change_kinds(text):
    """{type: branch prefix} of `checks.change_kinds` text, as the budget check reads it; ValueError if malformed."""
    return _module("budget").parse_kinds(text) if text.strip() else {}


def _limit(rule):
    return rule[2] if subject().error_level(rule) >= 2 else None


def rules_of(config):
    """The rules of a loaded policy (subject.load_config's dict); None: the default types, 72 columns, case kept."""
    if config is None:
        types = tuple(subject().DEFAULT_CONFIG["type-enum"][2])
        return Rules(types, False, 72, None, False)
    enum, case = config["type-enum"], config["subject-case"]
    return Rules(tuple(enum[2]), subject().error_level(enum) >= 2, _limit(config["header-max-length"]),
                 _limit(config["subject-max-length"]), subject().error_level(case) >= 2 and case[2] == "lower-case")


def load_rules(path):
    """The rules of the policy file at PATH (the working tree's); '' is no policy. Raises subject.PolicyError."""
    return rules_of(subject().load_config(path) if path else None)


def longest_type(rules):
    """The longest allowed type: what a fit decided before the type is known is measured with. ValueError when the
    policy lists no type, or one that is not text."""
    if not rules.types or not all(isinstance(type_, str) for type_ in rules.types):
        raise ValueError("type-enum lists no commit type, or one that is not text")
    return max(rules.types, key=len)


def type_for(kind, kinds, rules):
    """The commit type of the label kind word KIND, by the four steps of the module docstring; TitleError otherwise."""
    steps = (next((type_ for type_, prefix in kinds.items() if prefix == kind), None), kind if kind in kinds else None,
             kind if kind in rules.types else None, FALLBACK.get(kind))
    reached = next((step for step in steps if step), None)
    if reached is None:
        raise TitleError("no commit type for the kind %r: give the title with --title TEXT" % kind)
    if rules.enforce_types and reached not in rules.types:
        raise TitleError("the commit type %r for the kind %r is not allowed by the commit policy: give the title with "
                         "--title TEXT" % (reached, kind))
    return reached


def split(title):
    """(label, heading text): the label is '' when the title has none; the text is that after `: `, else the title."""
    head, colon, rest = title.partition(": ")
    if colon:
        return (head if LABEL.fullmatch(head) else ""), rest
    return (title if LABEL.fullmatch(title) else ""), title


def plain(text):
    """TEXT with every control character and lone surrogate a space, so it stays on one line."""
    return CONTROL.sub(" ", text)


def _tidy(text):
    return " ".join(plain(text).split())


def sent(words, packet_id, rules):
    """The text after `: ` as sent: the words and the bracket, lower-cased when the policy asks."""
    text = "%s (%s)" % (words, packet_id.replace("/", " "))
    return text.lower() if rules.lower else text


def fit(title, packet_id, rules, type_name):
    """The text after `: ` for the first of the heading text and the label words that fits under the rules with the
    type TYPE_NAME, or None when neither does. Nothing is cut."""
    label, heading = split(title)
    for words in (_tidy(text) for text in [heading] + ([" ".join(label.split("-")[1:])] if label else [])):
        text = sent(words, packet_id, rules)
        header = len(type_name) + 2 + len(text)
        if words and (rules.header_max is None or header <= rules.header_max) and (
                rules.subject_max is None or len(text) <= rules.subject_max):
            return text
    return None


def scope_of(subjects):
    """The one scope every commit subject in SUBJECTS carries, or '' when none carries one or they differ. A merge or
    other subject without a `type(scope): ` header is skipped."""
    scopes = set()
    for line in subjects:
        found = subject().HEADER_PARSE.match(line)
        if found and found.group("scope"):
            scopes.add(found.group("scope"))
    return scopes.pop() if len(scopes) == 1 else ""


def build(title, packet_id, kinds, rules, scope=None):
    """The whole PR title; TitleError when the title has no label (so no kind), the kind has no type, or no words fit."""
    label = split(title)[0]
    if not label:
        raise TitleError("the packet title %r has no label, so no commit type: give the title with --title TEXT"
                         % title)
    type_name = type_for(label.split("-")[0], kinds, rules)
    text = fit(title, packet_id, rules, type_name + ("(%s)" % scope if scope else ""))
    if text is None:
        raise TitleError("neither the heading words nor the label words fit the title limit: give the title with "
                         "--title TEXT")
    return "%s%s: %s" % (type_name, "(%s)" % scope if scope else "", text)


def advice(policy_path, title, packet_id):
    """None when the title fits with the longest type, else one line saying why the PR needs `open-pr.sh --title TEXT`.
    POLICY_PATH is the working tree's commit policy ('' for none). A policy that cannot be used is the answer."""
    try:
        rules = load_rules(policy_path)
        fits = fit(title, packet_id, rules, longest_type(rules)) is not None
    except (subject().PolicyError, OSError, ValueError, KeyError, TypeError, IndexError) as error:
        reason = "the commit policy cannot be used: " + " ".join(str(error).split())
    else:
        if fits:
            return None
        reason = "neither the heading words nor the label words fit the title limit"
    return "the PR needs open-pr.sh --title TEXT: " + reason


def title_of(record, kinds_text, policy, scope=None):
    """The title built from the packet record's fields; TitleError (or a policy or kinds error) when none can be."""
    title, packet_id = record.get("title"), record.get("packet_id")
    if not isinstance(title, str) or not title.strip():
        raise TitleError("the packet record has no title that is text")
    if not isinstance(packet_id, str) or not packet_id.strip():
        raise TitleError("the packet record has no packet_id that is text")
    if CONTROL.search(packet_id) or CONTROL.search(title):
        raise TitleError("the title or packet_id holds a control character")
    if scope is not None and (not scope.strip() or CONTROL.search(scope)):
        raise TitleError("the branch's commits share no one scope: give the title with --title TEXT")
    built = build(title, packet_id, change_kinds(kinds_text), load_rules(policy), scope)
    if CONTROL.search(built):
        raise TitleError("the built title holds a control character")
    return built


def main(argv):
    """Print the title built from the record named last; the options are --kinds TEXT and --policy PATH."""
    kinds, policy, scope, rest = "", "", None, list(argv)
    if rest[:1] == ["--scope-of-stdin"]:  # the scope the commit subjects on stdin share ('' when none)
        print(scope_of(sys.stdin.read().splitlines()))
        return 0
    while len(rest) > 1 and rest[0] in ("--kinds", "--policy", "--scope"):
        if rest[0] == "--kinds":
            kinds = rest[1]
        elif rest[0] == "--scope":
            scope = rest[1]
        else:
            policy = rest[1]
        rest = rest[2:]
    if len(rest) != 1 or rest[0].startswith("--"):
        print("usage: pr_title.py [--kinds TEXT] [--policy PATH] [--scope TEXT] RECORD", file=sys.stderr)
        return 2
    sys.path.insert(0, HERE)  # evidence_store: the record reader every script shares
    import evidence_store
    record = evidence_store.read_json(rest[0])
    if record is None:
        print("the packet record %s is absent, unreadable, over 64 KiB or not a JSON object" % plain(rest[0]),
              file=sys.stderr)
        return 1
    try:
        print(title_of(record, kinds, policy, scope))
    except (TitleError, subject().PolicyError, OSError, ValueError, KeyError, TypeError, IndexError) as error:
        print(" ".join(plain(str(error)).split()), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
