---
description: Load the software factory into this session and run a factory software verb
argument-hint: "[resume|detect|init|status|next|plans|index|jobs|delivery|project|check|install]"
---
Use the software-factory skill. The argument is the verb alone (`/factory detect`, `/factory status --all`); none means
`resume`. You were given: `${@:-resume}`. If that starts with `software`, drop it: `software` is the command's own
word, not a verb. Run `factory software VERB [ARGS]` from the worktree this work belongs to.
For `resume`: read the files it lists, in order, then, if it printed a `question:` line, ask it once and write
nothing before a yes; then report each job's and delivery's stage and its next command, run
`factory software next` and carry on with the packet it prints; run it after each packet and on every restart.
To read a project's plan index, run `factory software index`: it prints the block's rows, one JSON object per plan
(`--format md` for a table). Read the index that way, never by opening the page.
For any other verb, report its output and stop.
