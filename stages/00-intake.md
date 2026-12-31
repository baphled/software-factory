# 00_intake - the front of the line: an idea, a bug or a finding is recorded, bet and routed

One job: an item is recorded once, held for a bet, and sent down the route the bet names; a bug goes to the bug lane,
which prints a one-packet fix plan. Runs in a worktree, in the foreground.
Command: `python3 -I pipeline/intake.py` (`add`, `bet`, `list`); `python3 -I pipeline/fix_plan.py` (the bug lane).

## Inputs
- Arguments: for `add`, KIND (bug, feature, finding or research), TITLE (3 to 100 characters) and each `--link NAME`;
  for `bet`, the item's ID and ROUTE (fix, research, plan or decision); for the fix-plan script, FIELDS, the fields
  file an agent writes from the bet item (one JSON object of eighteen keys), and WORKTREE (default `.`).
- Profile keys: `evidence.root`, `evidence.tree`, `evidence.plans` and `evidence.plan_index`, which place the store,
  its plans folder and the plan index; `FACTORY_PLAN_HOME` takes the place of `evidence.root`.
- Store files, read by name only: the intake folder's item files, the plans folder's file names and the index's title
  cells, and the jobs folder's entry names; the lookup reads no body and no findings file. Before it, when the
  profile's source ref, which the runtime home's source file holds, is a branch, the intake script's profile load
  fetches that branch (a commit id there is never fetched), so every run that reaches the profile load uses the
  network and, offline, exits 2, after three tries for a network fault and at once for a refused fetch; the fix-plan
  script reads the profile at a commit and fetches nothing.
- The fix-plan script also reads the fix-plan template, the profile's `docs.columns` and label kinds, and the
  admission policy's `protected_globs`.

Do NOT load: the plans' bodies, a job folder's contents, a findings file, `.factory`.

## Process
1. Intake: `python3 -I pipeline/intake.py add KIND TITLE [--link NAME]...` records an item once and prints
   `added: <id> <kind> awaiting-bet`. A plan, job or item that matches is printed as an `intake: tracked:` line and
   refused until linked. `python3 -I pipeline/intake.py list` prints the items awaiting a bet.
   An agent turns the owner's inbox page, in the intake folder, into commands with
   `python3 -I pipeline/owner_inbox.py list`, which prints one `run:` line per waiting line, or
   `inbox: nothing waiting`, and writes no file of the store; when the source ref is a branch, its profile load first
   fetches it, so it needs the network and, offline, exits 2.
2. Triage (no command): a change that only makes a landed feature do what its record promised is a bug and goes
   fix first, unless no command shows the fault at the base or the fix needs more than four paths or 200 lines.
   Source: delivery workflow decision 14, "The test at triage". A feature or finding that
   a settled decision entry names by its id goes to the plan route, which the triage command of step 3 bets; the
   rest stay for the owner, a feature for the pitch route. Source: owner actions and bets decision 4.
3. The bet: the owner picks the route, fix, research, plan or decision. An agent runs
   `python3 -I pipeline/intake.py bet ID ROUTE`, which prints `bet: <id> <day> <route>` and the route's `next:` line.
   A bug with evidence needs no sitting. `python3 -I pipeline/triage.py` lists each item awaiting a bet with the
   route a settled decision gives it, or the reason the owner decides it; with `--bet` it bets those, and the owner
   picks the route for the rest.
4. The bug lane: the `next: the bug lane` line says an agent writes FIELDS from the item, then runs
   `python3 -I pipeline/fix_plan.py FIELDS [WORKTREE]`, which prints the plan and writes no file. The plan then takes
   `python3 -I pipeline/plan_lint.py [--ledger FILE]... PLAN [WORKTREE]` and the route of
   [the plan approval page](00-plan-approval.md).
5. The small-job route (no command): a bug bet as a small job goes to
   [the decide page](../workflow/stages/01-decide.md); its limits are the store's. Source: delivery workflow
   decisions 1 and 11, the store entry file, "Small jobs".
6. The pitch route (no command): a feature that a settled decision entry names by its id is bet to the plan route;
   any other is shaped as a pitch on the store's pitch board. Once bet, a planner turn fills
   `templates/evidence/PLAN-TEMPLATE.md`. Source: shaped kanban method decision 13.
7. The betting table (no command): shaped pitches are bet together at a sitting every cycle, 3 days by default, set
   in the store's betting table. A pitch not bet goes back to the board. Source: shaped kanban method decision 14.
8. Held work (no command): held work goes through on its own once its blocker is gone. No command starts it yet:
   `python3 -I pipeline/dispatcher.py ready` lists held work whose blocker B is a job that has landed, or a name
   that a landed job closes with a `Closes: B` line in its `decide.md`, and the dispatcher
   restarts a stalled turn and starts nothing. A job that is claimed, waiting for the owner or changed since the
   landing is not listed. Source: delivery workflow decision 10.

## Outputs
- `add` writes one item file, named by its id, in the intake folder, with `status: awaiting-bet`. `bet` adds
  `status: bet`, `bet:` and `route:` to it, keeping every other line. `list` writes no file of the store. The fetch of
  the profile load is the one write its code makes outside the store: git records it and may move the remote ref.
- The fix-plan script prints the plan on stdout and its code writes no file.
- Refusals: exit 1 with one stderr line per fault (one `intake: tracked:` line per match, then the `intake: refused:`
  line); exit 2 when the command cannot run, a failed fetch of the source branch among those. No file of the store is
  written either way.

## Check
`python3 -I pipeline/intake.py list` exits 0 and prints `awaiting-bet: none` or one `awaiting-bet:` line per item.
