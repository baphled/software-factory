# The merge queue: a contract with vectors

The first-in, first-out merge queue of PLAN-SF-022 r2 (section 6) as a language-neutral contract, written before any
code: a pure step, the events that reach it and the actions it returns. `vectors.json` holds at least one case for every
rule, and each case carries the output of a queue that gets the rule wrong.
The queue reference (FQ2) reproduces every case.
Nothing reads this folder yet.

## The step

    step(settings, state, event) -> (state, actions)

The step is pure: the same settings, state and event give the same state and actions, and time comes only from the
event. The step never calls the forge. The caller reads the facts, reports them as events and runs the actions.

One event is one transition. The actions come in a fixed order: the head's action, then `record`, then `speculate`.
A merge or an ejection ends the step, and the entry behind becomes the head at the next observation. A result for an
entry that left, or that is no longer the head, changes nothing.

**Settings.** `head_timeout_minutes` is `queue.head_timeout_minutes`, an integer of 1 or more and 60 by default.
`depth` is `queue.speculative_depth`, an integer of 0 or more and 0 by default. The profile at the base supplies
both, and a malformed value is refused by name. `qualified` and `mode` are settled before the step (see
Qualification).

**State.** Each target branch has one state, `<attempts>/merge-queue/<target>/state.json`, with `target`, `tip` (the
target's tip as last observed) and `entries` in arrival order. The hold file is `holds.json` beside it,
a list of pull requests that `hold` and `release` write and nothing else does. An entry has these fields:

| Field | Meaning |
|---|---|
| `pr`, `head`, `base` | The pull request, the head its attest names, and the tip that attest was written on or that the queue rebases it onto |
| `arrived` | When the attest record was written; the order key, with ties by `pr` |
| `phase` | `q` waiting behind the head; `r` the queue's own rebase is in flight; `a` rebased and confirmed, its attest awaited; `c` at the head, under check |
| `since` | When the entry last became the head at this head; its clock starts here, and it is null in phase `q` |
| `new` | The head of the queue's own rebase, from its result until its attest |
| `held` | Whether the pull request was in the hold file at the last observation |
| `paths` | The paths the entry changes, or null when unknown |
| `spec` | A speculative result: `of`, its projection, and `result` |

**Events.** The caller reports:
- `enqueue` with `pr`, `head`, `base` and `at`, and `paths` when known: an attest record was written.
- `observe` with `tip`, `now` and `branch`, and with `ci`, `admission`, `holds`, `stale` and `lock` when they are not
  empty. `branch` names the branch head of every entry. `ci` names the heads whose required checks are green.
  `admission` lists each `[pr, head, tip]` whose admission status is `success`. `holds` lists the pull requests in
  the hold file. `stale` lists the entries whose record is missing or unlike the state. `lock` is `held` when
  another writer holds the queue (rule 15).
- `rebased` with `pr`, `exit`, `head` and `line`: the queue's own rebase of the head ended. It is `ship.sh` in
  `amend` mode and then `rebase-confirm.sh` (stage 04), and `head` is the head it pushed.
- `merged` with `pr` and `commit`: the pull request merged. Its entry leaves wherever it sits; the tip becomes
  `commit` only when the entry was the head. `failed` with `pr`, `exit` and `line`: the
  check ended without a merge.
- `speculated` with `pr`, `of`, `result` (`pass` or `fail`) and `line`: a speculative run ended. The `speculate`
  command reports one for each `speculate` action it ran.

**Actions.** The step returns:
- `wait`: nothing to do until the next observation.
- `rebase pr`: the queue rebases the head. The head's own wait may merge it as it is instead, when stage 06's
  behind-head check passes; the queue is then told `merged`.
- `re-attest pr head`: stage 05 runs on the new head, again at each observation until that attest arrives.
- `merge pr head tip`: the merge command runs with the head pinned.
- `eject pr reason`: the entry leaves the queue with the reason.
- `record pr`: the entry's record is rewritten from the state.
- `speculate pr of`: the local gates run on the projection `of`.
- `refused reason`: nothing changed. It is the only action that exits 1.

## The rules

1. `arrival`: an attest written joins the back. `enqueue` for a pull request with no live entry appends one at the
   back, keyed on `pr`, `head`, `base` and `arrived`. An attest that repeats the entry's `head` changes nothing.
2. `order`: only the head acts. The head is the first entry that is not held. The entries behind it wait, and an
   entry that becomes the head moves to phase `c`. A merged head leaves and the tip becomes its merge commit; a
   merged entry behind it leaves and the tip stays.
3. `tip`: the head stands on the live tip or is rebased onto it. A head whose `base` is not the observed tip is
   rebased by the queue and never merged on the queue's word. `rebase` sets its `base` to that tip. The head's own wait
   may merge a head whose `base` is behind the tip, with no rebase, when the forge calls it mergeable and no file the
   tip gained is one the change touches and the tip plus the head pass (`stages/06-wait-merge.md`).
4. `admit`: `merge` needs the evidence. The step returns it only for a head whose `base` is the live tip, whose
   required checks are green on its exact `head`, and whose admission status is `success` for that head on that
   tip. Anything else waits. The caller runs the merge command at once and reads the tip again first. A moved tip
   voids the word.
5. `own-rebase`: the queue's own rebase keeps the entry. From `rebase` until its result, the entry's branch is the
   queue's to push. After the result, a branch head equal to `new` is the entry's own.
6. `confirm`: the exit of stage 04 decides. `rebased` with exit 0 moves the entry to phase `a` and returns
   `re-attest`. Exit 1, 2, 3 or 4 ejects it with the exit and its line. Exit 2 means the patch changed and needs a
   full re-review (stage 03). Exit 3 means the reviewer did not confirm (`stages/04-rebase-confirm.md`).
7. `re-attest`: the attest after the queue's rebase keeps the place. `enqueue` whose `pr` is in phase `a` and whose
   `head` is `new` rewrites that entry: the new head, the clock started again, and `arrived` and the place kept.
8. `void`: a push by anyone else voids the entry. A branch head that is neither `head` nor `new` ejects the entry
   with that head as the reason, in any phase but `r`. An `enqueue` for a live entry with another head voids it
   too: the old entry leaves and the new one joins at the back. An ejected or voided pull request rejoins only on
   its next attest.
9. `fail`: one failure ejects. `failed` with exit 2, 5, 6 or 7 ejects the head with the exit and its line
   (`stages/06-wait-merge.md`). Exit 3 or 4 leaves it at the head. The entries behind keep their order.
10. `timeout`: a head at or past `head_timeout_minutes` is ejected, in any phase. The clock starts when the entry
    becomes the head, again when it is rebased, again on its re-attest, and again when its hold is released.
11. `hold`: only the owner holds. A pull request in the hold file keeps its place and is skipped: nothing is
    rebased, attested or merged for it, and no other entry changes place. `hold` and `release` write the hold file
    alone.
12. `speculation`: a speculative result is advisory. With `depth` d, the entries in places 2 to d+1 whose `paths`
    are disjoint from every entry ahead are speculated on their projected tree: the tip with the entries ahead
    applied, written `of`. A result is kept only while its projection is the queue's. It admits, merges, pushes and
    reorders nothing. Overlapping or unknown paths are never speculated. A failed run ejects its entry with the run's
    last line, and every projection that held it is void. The `speculate` command builds `of` and the entry's head in a
    scratch worktree, on a throwaway branch removed afterwards, and runs the profile's pre-push gates there.
13. `qualification`: nothing new without the record. Unless the queue is qualified, `enqueue` refuses a second live
    entry, and any `depth` above 0 is refused before anything is read. In `mode` both are accepted as if the record
    existed.
14. `record`: one record per entry. Each entry has a `queue-entry.json` in its delivery's attempt folder. It holds
    the entry's fields and its last state: `queued`, `rebasing`, `re-attesting`, `checking`, `merged` or `ejected`
    with its reason. Every step writes the state first (`prune` writes its records first and the state
    last). It then writes the records of the entries that joined, changed or left, and of those that `stale` names.
15. `writer`: one writer per target branch. Every command holds an exclusive `flock` on
    `<attempts>/merge-queue/<target>/lock` from before it reads the state until the records are written, as
    `pipeline/release_cli.py` does for a release. A command that finds the lock held changes nothing and is refused.

    The `prune` command (`python3 -B pipeline/merge_queue.py prune`) reads each entry's pull request state with
    `gh pr view N --json state` and drops every entry that is merged or closed. It takes the lock and refuses, without
    waiting, when another writer holds it. It writes one record per dropped entry that has an
    attempt folder on disk (`merged`, or `ejected` for a closed pull request) and the state last.
    An entry whose state cannot be read stays, and the command says so. With nothing to drop it prints
    `nothing to prune`.
    The refusal of a second entry without the qualification record names the head pull request and this command.

## Qualification

The record is at `evidence.queue_qualification`, `Knowledge/Plans/QUEUE-QUALIFICATION.json` by default. It is JSON
with the fields of the scheduler qualification record (PLAN-SF-020 PD1 step 3), with `queue_digest` in place of
`scheduler_digest` and `kind` set to `queue-qualification`. The queue is qualified only when `result` is `pass` and
`queue_digest` is the sha256 of the running `pipeline/merge_queue.py`. A record that is missing a field, cannot be
read or has another kind is refused by name and is never read as none. `mode` is the fixture-only qualification mode
of PD1 step 7. It is never a profile key, and no record is written in it. It is on only in a pilot run:
`FACTORY_QUEUE_PILOT_RUN` is `1`,
`repository.slug` is `fixture/queue-pilot`, no forge token is set and a stand-in `gh` is first on PATH.

A state file that cannot be read is refused by name too (exit 2) and is never reset.

## The vectors

`vectors.json` holds cases under `settings`, the defaults that a case's own `settings` override. A case has a `name`,
the `rule` it guards, a `state` and an `event`. It has two outputs: `expect` with `actions`, which the step returns,
and `without`, which a queue that gets the rule wrong returns. A state is `"unchanged"` or the whole state after the
step. In the vectors, an entry is `[pr, head, base, arrived]`, then `phase` and `since` unless the phase is `q`,
then an object of the other fields when it has any. Times are minutes.

## The vector-shape check

Run from the repository root:

```
python3 -I -c '
import json, re, sys
with open("specs/merge-queue/vectors.json") as f, open("specs/merge-queue/README.md") as g:
    v, text = json.load(f), g.read()
rules = set(re.findall(r"(?m)^\d+\. `([a-z-]+)`", text))
faults = [] if v.get("schema") == "merge-queue-vectors-v1" else ["schema"]
named = set()
for c in v["cases"]:
    name = c.get("name", "?")
    if not {"name", "rule", "state", "event", "expect", "actions", "without"} <= set(c):
        faults.append(name + ": a field is missing")
        continue
    named.add(c["rule"])
    if c["rule"] not in rules:
        faults.append(name + ": its rule is not in the README")
    # "unchanged" names the state before the step, in either output: resolve it before comparing.
    val = lambda s: c["state"] if s == "unchanged" else s
    if val(c["expect"]) == val(c["without"]["state"]) and c["actions"] == c["without"]["actions"]:
        faults.append(name + ": without repeats the expected output")
    for s in (c["state"], c["expect"], c["without"]["state"]):
        if s != "unchanged" and not ({"tip", "entries"} <= set(s) and all(len(e) >= 4 for e in s["entries"])):
            faults.append(name + ": a state is not tip and entries")
faults += ["no case for " + r for r in sorted(rules - named)]
print("\n".join(faults) or "vectors OK: %d cases, %d rules" % (len(v["cases"]), len(rules)))
sys.exit(bool(faults))
'
```

It exits 0 when every case is complete, every rule above has a case, each `without` differs from the expected
output, and no case names another rule.
