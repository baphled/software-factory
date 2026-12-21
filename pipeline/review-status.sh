#!/bin/bash
# review-status.sh [KEY...] : show what each running review is doing right now, so a slow review can be
# told from a stuck one. KEY is the artefact prefix (e.g. "ev" for ev.sid / ev-review.out); default: all.
# The script takes no worktree: with FACTORY_HOME naming a project's home it reads that profile (profile.sh,
# profile.py) and looks for the files in the profile's paths.work; otherwise in FACTORY_DEFAULT, the folder
# install.sh links the scripts into. With `evidence.deliveries = "store"` the session id of a key is read in the folder
# delivery_dir.sh names for it (open-pr.sh keeps a copy there); the default list of keys is still the .sid files of
# paths.work, which open-pr.sh keeps there for rebase-confirm.sh.
HERE=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
. "$HERE/profile.sh"
[[ -n ${FACTORY_HOME:-} ]] && factory_load
P=${FACTORY_PATHS_WORK:-$FACTORY_DEFAULT}
keys=("$@"); [[ ${#keys[@]} -eq 0 ]] && keys=($(ls $P/*.sid 2>/dev/null | xargs -n1 basename | sed 's/\.sid$//'))
for k in "${keys[@]}"; do
  SD=$P; [[ ${FACTORY_EVIDENCE_DELIVERIES:-work} != store ]] || { SD=$("$HERE/delivery_dir.sh" "$k" 2>/dev/null) || continue; }
  sid=$(cat $SD/$k.sid 2>/dev/null) || continue
  running=no; pgrep -f -- "pi-review.sh .* $sid" >/dev/null && running=yes
  f=$(ls -t ~/.pi/agent/sessions/*/*_"$sid".jsonl 2>/dev/null | head -1)
  [[ $running == no && -z ${ALL:-} ]] && continue
  python3 - "$k" "$running" "$f" << 'PY'
import json, sys, os, time
k, running, f = sys.argv[1:4]
if not f or not os.path.exists(f): print(f"{k}: running={running}, no session file yet"); sys.exit()
last_call, n, first = None, 0, None
for line in open(f):
    try: r = json.loads(line)
    except Exception: continue
    ts = r.get('timestamp'); first = first or ts
    for c in ((r.get('message') or {}).get('content') or []):
        if isinstance(c, dict) and c.get('type') == 'toolCall':
            a = c.get('arguments') or {}; n += 1
            last_call = (ts, (a.get('command') or a.get('path') or str(a))[:160].replace('\n', ' ; '))
idle = int(time.time() - os.path.getmtime(f))
state = 'STALLED?' if running == 'yes' and idle > 300 else ('working' if running == 'yes' else 'finished')
print(f"{k}: {state}; started {first[11:19] if first else '?'} UTC; {n} tool calls; no session activity for {idle}s")
if last_call: print(f"   last command ({last_call[0][11:19]}): {last_call[1]}")
PY
done
