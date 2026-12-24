"""Which installed plans have finished and what level their unreleased commits earn. Read-only; nothing calls it yet.
A packet is delivered when its attempt holds delivery.json; its commit is on the integration ref when an ancestor of it,
unreleased when also not an ancestor of the release ref. A plan is finished when every packet is on the integration
ref, due when finished with an unreleased one, and waits when unfinished with one. Its level is the highest
`release_due.level_of` of those commits, never a kind. Unusable input is `release_due.Cannot`, one line."""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import next_packet  # noqa: E402
import pr_title  # noqa: E402
import release_cut as rc  # noqa: E402
import release_due as due  # noqa: E402

COMMIT = re.compile(r"[0-9a-f]{40}")
UNCHECKED = (OSError, SyntaxError, ImportError, ValueError, KeyError, TypeError, AttributeError)


def kind_of(title):
    """The kind word of a packet title: the first word of its label, `` when it has no label."""
    return pr_title.split(title)[0].split("-")[0]


def levels(where, ref):
    """(levels by commit type, the breaking level) of the rules at REF; Cannot when the rule file cannot be read."""
    types, breaking, why = due.release_rules(where, ref)
    if why:
        raise due.Cannot(why)
    return types, breaking


def _unreadable(call, *args):
    try:
        return call(*args)
    except next_packet.Unreadable as error:
        raise due.Cannot(due.line(error)) from None


def _files(folder, evidence, named):
    """The plan file names, by this reader's own reading of the index: its backticked names and the recorded ones."""
    indexed = re.findall(r"`([^`/ ]+\.md)`", _unreadable(next_packet.read, os.path.join(folder, evidence["plan_index"])))
    return sorted(n for n in set(indexed) | named if n != evidence["plan_index"]
                  and (n in indexed or os.path.isfile(os.path.join(folder, n))))


def _newest(folder, evidence, named):
    """{plan id: (revision number, [(packet id, title)])} of the newest revision of each installed plan."""
    path = os.path.join(folder, evidence["plan_validator"])
    try:
        validator = next_packet.load(path, "release_plans_validator")
    except Exception as error:  # noqa: BLE001  a module under exec may raise anything
        raise due.Cannot("%s does not load: %s" % (path, due.line(error))) from None
    found = {}
    for name in _files(folder, evidence, named):
        text = _unreadable(next_packet.read, os.path.join(folder, name))
        ident = re.search(r"(?m)^id: (%s)$" % validator.PLAN, text)
        revision = re.search(r"(?m)^revision: r(\d+)$", text)
        if not (ident and revision):
            raise due.Cannot("%s has no plan %s" % (name, "id" if not ident else "revision"))
        try:
            packets = [(item[0], item[1]) for item in validator.packets(text)]
        except (ValueError, AttributeError, TypeError, KeyError) as error:
            raise due.Cannot("%s: %s" % (name, due.line(error))) from None
        if ident[1] not in found or int(revision[1]) > found[ident[1]][0]:
            found[ident[1]] = (int(revision[1]), packets)
    return found


def _commit_of(folder, name):
    """The commit a delivery record names; Cannot unless it is a 40-hex id."""
    path = os.path.join(folder, name)
    try:
        with open(path, encoding="utf-8") as handle:
            commit = json.load(handle)["commit"]
        if COMMIT.fullmatch(commit):
            return commit
        error = "%r is not 40 hex" % commit
    except (OSError, ValueError, KeyError, TypeError) as caught:
        error = due.line(caught)
    raise due.Cannot("%s has no usable commit: %s" % (path, error))


def _ancestor(where, commit, ref):
    """Whether COMMIT is an ancestor of REF; Cannot when git answers anything but yes or no."""
    _, err, code = due.git(where, "merge-base", "--is-ancestor", commit, ref)
    if code not in (0, 1):
        raise due.Cannot("git merge-base %s %s failed: %s" % (commit[:12], ref, due.line(err)))
    return code == 0


def _entry(where, ctx, rules, folder, record, packet_id, kind):
    """One packet's entry and level."""
    entry = {"id": packet_id, "kind": kind, "commit": "", "on_integration": False, "unreleased": False, "type": ""}
    if record is None:
        return entry, "none"
    commit = entry["commit"] = _commit_of(folder, record)
    _, err, code = due.git(where, "cat-file", "-e", commit + "^{commit}")
    if code:
        raise due.Cannot("delivery commit %s of %s is not in the repository: %s" % (commit[:12], packet_id,
                                                                                   due.line(err)))
    entry["on_integration"] = _ancestor(where, commit, ctx.integration_ref)
    entry["unreleased"] = entry["on_integration"] and not _ancestor(where, commit, ctx.release_ref)
    if not entry["unreleased"]:
        return entry, "none"
    message, err, code = due.git(where, "log", "-1", "--format=%B", commit)
    if code:
        raise due.Cannot("git log %s failed: %s" % (commit[:12], due.line(err)))
    match = rc.HEADER.match(message.strip())
    entry["type"] = match.group(1) if match else ""
    return entry, due.level_of(message.strip(), *rules)


def plans(loaded, where, ctx):
    """Each installed plan's newest revision: `{id, revision, level, packets, missing, finished, due, waits}`, a packet
    `{id, kind, commit, on_integration, unreleased, type}`."""
    evidence, records = loaded["evidence"], loaded["records"]
    folder = os.path.join(os.path.expanduser(evidence["root"]), evidence["tree"], evidence["plans"])
    attempts = os.path.expanduser(ctx.attempts)
    states, named = _unreadable(next_packet.attempts_of, attempts, records)
    newest = _newest(folder, evidence, named)
    rules = levels(where, ctx.integration_ref)
    found = []
    for plan_id, (revision, items) in sorted(newest.items()):
        packets, earned = [], []
        for ident, title in items:
            full = "%s/%s" % (plan_id, ident)
            state, slug = states.get(full, (0, ""))
            entry, level = _entry(where, ctx, rules, os.path.join(attempts, slug),
                                  records["delivery_file"] if state == 3 else None, full, kind_of(title))
            packets.append(entry)
            if entry["unreleased"]:
                earned.append(level)
        missing = [p["id"] for p in packets if not p["on_integration"]]
        finished = bool(packets) and not missing
        found.append({"id": plan_id, "revision": "r%d" % revision, "packets": packets, "missing": missing,
                      "level": max(earned, key=due.LEVELS.index, default="none"), "finished": finished,
                      "due": finished and bool(earned), "waits": not finished and bool(earned)})
    return found


def disagreements(plan_list, loaded):
    """The `kind disagrees: <packet> says <kind>, commit says <type>` and `kind unchecked: <why>` lines for PLAN_LIST's
    unreleased commits: `pr_title.type_for` of the kind (profile `checks.change_kinds`) against the commit's type.
    Pure: no git, and nothing is raised."""
    try:
        todo = [p for plan in plan_list for p in plan["packets"] if p["unreleased"] and p["kind"]]
        if not todo:
            return []
        try:
            kinds = pr_title.change_kinds(loaded["checks"]["change_kinds"])
        except UNCHECKED as error:
            return ["kind unchecked: checks.change_kinds %s" % due.line(error)]
        lines, rules = [], pr_title.rules_of(None)
        for packet in todo:
            try:
                wanted = pr_title.type_for(packet["kind"], kinds, rules)
            except ValueError as error:  # pr_title.TitleError
                lines.append("kind unchecked: %s %s" % (packet["id"], due.line(error)))
                continue
            if wanted != packet["type"]:
                lines.append("kind disagrees: %s says %s, commit says %s" % (
                    packet["id"], packet["kind"], packet["type"] or "no type"))
        return lines
    except UNCHECKED as error:
        return ["kind unchecked: the plans cannot be compared: %s" % due.line(error)]
