# 03_open-pr - open the pull request for the pushed branch and start its review

One job: the pull request exists for the branch and a review session runs on its exact head, with everything the
reviewer needs in one prompt file. Command: `pipeline/open-pr.sh [--title TEXT] KEY WORKTREE BUDGET_MINUTES [AGENT]`.
The title of a new pull request is built from the packet's plain title; `--title` is the exception.
It carries the one scope the branch's commits share (`type(scope): words`); with none or two, `--title` is needed.
`PR policy` (`pr-policy.yml`) refuses a title or commit with no scope.

## Inputs
- Arguments: KEY, the prefix of this pull request's files in `paths.work` (`W`); the worktree, clean and pushed
  at its HEAD (after stage 02); the budget in minutes; AGENT, a definition under
  `~/.pi/agent/agents/` (default `review.default_agent`).
- Files in `W`: `$W/$K-body.md`, the pull request's body, written by hand to the pull request template (`templates/body.md`; stage 05 appends its trailer); `pipeline/checks/pr_body.py` refuses a body without every heading and its text, and no pull request is opened;
  `$W/$K-task.txt`, what the reviewer is to check.
- The packet record, at `FACTORY_EVIDENCE_{ROOT,TREE,ATTEMPTS}` / `$K` / `FACTORY_RECORDS_PACKET_FILE`:
  the title builder (`pr_title.py`) builds the title from its `title` and `packet_id` (read with `evidence_store.read_json`),
  using `FACTORY_CHECKS_CHANGE_KINDS` and `FACTORY_CHECKS_COMMIT_POLICY`. A KEY that is not a plain name (letters,
  digits, `.`, `_`, `-`; no `..`) is refused before the path is built. A record that is absent or unreadable, a title or
  packet_id that is not text, or a control character in either refuses the PR for a call without `--title` (exit 1, no
  `gh pr create`); with `--title` the typed text is the title, and it still goes through the plain-name check.
- `--title TEXT` (first, optional): used only when the built title does not fit (none builds, or the plain-name check
  refuses it); it is refused when the built title fits, and an empty or control-character text is refused. A pull
  request that exists keeps its own title, which the review's intro carries; the record is then not read.
- Profile keys (the profile file, by `profile.sh`; braces expand): `FACTORY_REPOSITORY_SLUG`,
  `FACTORY_REPOSITORY_{REMOTE,INTEGRATION_BRANCH}` (the branch the pull request targets, the remote the push is
  read on), `FACTORY_DOCS_BASE_NAME` (how the scope line names the base),
  `FACTORY_PATHS_{LINKS,WORK}`, `FACTORY_NAME`, `FACTORY_REVIEW_{INTRO,RULES,BAR,HUNT,BOT_INTRO,REPORT}`,
  `FACTORY_REVIEW_AGENT_MODEL` (the session's model when the agent file names none), `FACTORY_REVIEW_DEFAULT_AGENT`
  (the agent when none is given), `FACTORY_REVIEW_REVIEW_MODEL`, `FACTORY_REVIEW_REVIEW_TIMEOUT`,
  `FACTORY_REVIEW_THINKING` (`pi-review.sh`), `FACTORY_REVIEW_BOT_REVIEWER` (the bot whose review is waited for;
  empty: none, and the comments file says so).
- Environment: `BOT_WAIT` (120 s here; the old `COPILOT_WAIT` still reads; the bot not reviewing in time is no failure),
  `REVIEW_MODEL` (above both models). `REVIEW_TIMEOUT` is not an input: `open-pr.sh` sets it to
  `review.review_timeout` itself (it is `pi-review.sh`'s variable).

Do NOT load: the profile's prompt texts and the agent definition's body (the script assembles the prompt), other
pull requests' files, `.factory`.

## Process
1. Loads the profile; refuses unless the branch is pushed at `HEAD` and the tree is clean (exit 1, no review).
2. `pipeline/checks/pr_body.py --file $W/$K-body.md` then `gh pr create --base <integration branch> --body-file $W/$K-body.md` when there is no pull request yet; `N` is
   its number.
3. The diff `$W/$K.patch`; the bot reviewer's comments `$W/$K-bot.txt` (`bot_comments.sh`).
4. Builds the prompt `$W/$K-review.txt`: the profile's texts, a scope line, the task file, the bot's comments.
5. A new session id `$W/$K.sid`, the number `$W/$K.num`; `pi-review.sh AGENT WORKTREE $W/$K-review.txt SID`
   starts in the background, its output in `$W/$K-review.out`. Prints `PR #N AGENT review started HH:MM:SS at HEAD`.
   The rules text holds `@CI_RUN@`: `pi-review.sh` swaps it for the finished, green `Test (...)` runs of CI on that
   exact head (their URLs), waiting up to `REVIEW_CI_WAIT` seconds (1500). With none, or one red, or one on another
   head, the review does not start (its `.out` says why). The reviewer cites that run as the full-suite evidence and
   runs only the specs the change touches or mutates.

Toolbox: start from `templates/body.md`.

## Outputs
- The pull request; in `W`: `$K.patch`, `$K-bot.txt`, `$K-review.txt`, `$K.sid`, `$K.num`, `$K-review.out`.
- The job's `timing.md`: this stage appends its line.

## Check
`$K-review.out` holds the reply: `APPROVE` or `REJECT` first, then findings with file:line and evidence. A REJECT
or a finding to fix: change it, stage 02 in `amend` mode, then this again. `review-status.sh KEY` says whether a
slow review is working, `STALLED?` (no activity for 5 minutes) or finished; `pi-review.sh` exits 124 when the
review timed out (`REVIEW TIMED OUT ... See review-status.sh`). Exit 4: no profile.
Another turn (re-review, planner): `pi-review.sh --turn [--slug K] [--role ROLE] AGENT WORKTREE PROMPT` refuses the
wrong worktree (exit 2) or a stray session (exit 5), saves `$W/$K-ROLE.out` and `.session`, prints the next command.
A try that fails on a network fault runs again on the same session, three tries at most (waits of 30 s, then 60 s); a
try that already called a tool runs again only in the roles `review`, `rebase` and `plan-review`. Out of tries, or when
the profile fetch ran out of its own three tries (5 s, then 20 s; every loader waits then, the Python `profile.load`
too), the turn exits 75 and prints `next: rerun: ...`, the command that runs it again as printed.
A stopped turn with a slug also leaves `$W/$K-ROLE.rerun`, its exit and arguments, which a passed turn removes;
`python3 -I pipeline/dispatcher.py list` shows why it stopped, and `python3 -I pipeline/dispatcher.py run K` runs it
again, once a call. `python3 -I pipeline/dispatcher.py ready` lists the packets the next-packet answer calls ready.
