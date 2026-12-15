---
description: Load the software factory into this session and run a factory software verb
argument-hint: "[resume|detect|init|status|jobs|delivery|project|check|install]"
---
Use the software-factory skill. Run `factory software ${1:-resume} ${@:2}` from the worktree this work belongs to.
For `resume`: read the files it lists, in order, then, if it printed a `question:` line, ask it once and write
nothing before a yes; then report each job's and delivery's stage and its next command, and
stop. For any other verb, report its output and stop.
