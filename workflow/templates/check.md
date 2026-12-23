---
tags: [job-record]
job: <job name>
kind: check
created: <YYYY-MM-DD>
---
pass
Head: <commit checked>
Patch-id: <git diff BASE..HEAD | git patch-id --stable; BASE is HEAD~1>

<!-- The first line of the body, after the front matter block, is `pass` or `fail: <why>`; nothing else may come
first in the body. One line per point of decide.md follows, each with its evidence. Written by an agent that did
not make the change. -->
