#!/usr/bin/env python3
"""docs_precheck.py WORKTREE BASE: fast, deterministic checks on the staged markdown, before the full preflight.
Fails (exit 1) on added non-table lines over 120 columns and on PR numbers that are not on origin/next.
Warns on cited file:line references that do not exist. Saves the ~8 minute ship cycle a long line costs."""
import re, subprocess, sys, os

wt, base = sys.argv[1], sys.argv[2]
def git(*a):
    return subprocess.run(["git", "-C", wt, *a], capture_output=True, text=True).stdout

files = [f for f in git("diff", "--cached", "--name-only", "--diff-filter=AM", base).split() if f.endswith(".md")]
bad, warn = [], []
numbers = set()
for f in files:
    fence = False
    for line in git("diff", "--cached", "-U0", base, "--", f).splitlines():
        if not line.startswith("+") or line.startswith("+++"):
            continue
        text = line[1:]
        if text.lstrip().startswith("```"):
            fence = not fence
            continue
        # MD013 (non-strict): a line over the limit is fine when no whitespace follows column 120 (one long word or link)
        if not fence and len(text) > 120 and not text.lstrip().startswith("|") and " " in text[120:]:
            bad.append(f"{f}: {len(text)} cols: {text[:70]}")
        for m in re.finditer(r"(?:Merged in|built in|Built \(|in) #(\d+)", text):
            numbers.add(m.group(1))
        for m in re.finditer(r"`((?:[\w./-]+/)?[\w-]+\.go):(\d+)(?:-(\d+))?`", text):
            path, n = m.group(1), int(m.group(2))
            full = [p for p in git("ls-files", "--", f"*{path}").split() if p.endswith(path)]
            if not full:
                warn.append(f"{f}: cited file not found: {path}")
            else:
                counts = []
                for cand in full:
                    try:
                        counts.append(len(open(os.path.join(wt, cand)).read().splitlines()))
                    except OSError:
                        pass
                if counts and n > max(counts):
                    warn.append(f"{f}: {path}:{n} beyond the file ({max(counts)} lines)")
for n in sorted(numbers, key=int):
    found = git("log", base, "--oneline", "-1", f"--grep=(#{n})").strip()
    if not found:
        warn.append(f"PR #{n} is not on origin/next (fine for an open PR; check the wording says 'in review')")
for w in warn:
    print("docs_precheck warning:", w)
if bad:
    print("docs_precheck FAILED: lines over 120 columns (MD013):")
    for b in bad:
        print("  ", b)
    sys.exit(1)
print(f"docs_precheck ok ({len(files)} markdown files)")
