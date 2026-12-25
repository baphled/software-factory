#!/usr/bin/env python3
"""stage_note.py record --stage S --start HH:MM --exit N --worktree W [KEY=VALUE]... -- SLUG...: append the stage's line
to each slug's job (JOBS/SLUG/timing.md), and for a run that merged, installed or met the circuit breaker its finish
line last. The outermost stage of a run alone writes: stage_note.sh's stage_end runs this once a stage, exit 0 always,
one stderr line per gap (`stage_note: no job folder for SLUG`, `stage_note: timing.md not written: WHY`), never an exit
changed. new_packet.py, record_merge.py and plans_install.py call note(values, stage, start, code, **keys) in process:
a child stage (FACTORY_STAGE_OUTER is set), a caller naming no stage and a profile with no `evidence.jobs` write
nothing. A line is `<stage> <HH:MM>-<HH:MM> <ok|failed> exit <N>[ <key>=<value>]...`, keys slug, head, pr, merge, plan
in that order (an empty value, or one with a space or a control character, is dropped; head and merge cut to 12); a
finish line is `merged at HH:MM as PR N (<sha12>)` (FINISH `merged`: exit 0 with pr and merge) or FINISH as given. Every
line is cut to 120 columns at its last space, a stage line losing whole keys first. A slug's job is record_merge's; a
plan's (`plan`, its file's base name, shown as its id) is the one `<date>-plan-NNN-...` folder of its number. O_APPEND.
"""
import argparse
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import plan_list  # noqa: E402
import profile  # noqa: E402

WIDTH = 120  # docs.columns


def cut(line):
    """LINE within WIDTH columns: at its last space at or before column WIDTH, at WIDTH when it holds none."""
    head = line[:WIDTH]
    return head if len(line) <= WIDTH else head[:head.rfind(" ")] if " " in head else head


def text(stage, start, code, keys, finish=None):
    """The stage line, then the finish line (none without one: the job then stays open)."""
    now = time.strftime("%H:%M")
    line = "%s %s-%s %s exit %d" % (stage, start, now, "ok" if code == 0 else "failed", code)
    parts = ["%s=%s" % (key, value[:12] if key in ("head", "merge") else value) for key in ("slug", "head", "pr", "merge", "plan")
             for value in [keys.get(key) or ""] if value and not re.search(r"\s|[\x00-\x1f\x7f]", value)]
    while parts and len(line) + sum(len(part) + 1 for part in parts) > WIDTH:  # a long line loses whole keys
        parts.pop()
    if finish == "merged":
        finish = "merged at %s as PR %s (%s)" % (now, keys["pr"], keys["merge"][:12]) if code == 0 and keys.get("pr") and keys.get("merge") else None
    return "\n".join([cut(" ".join([line] + parts))] + [cut(finish)] if finish else [cut(" ".join([line] + parts))])


def append(folder, text):
    """Append TEXT to FOLDER/timing.md in one write, a newline first when the last byte is none: writers at once
    leave whole lines and no earlier byte changes. A symlink, the folder's or the file's, is refused."""
    if os.path.islink(folder):
        raise ValueError("%s is a symlink" % folder)
    fd = os.open(os.path.join(folder, "timing.md"), os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o644)
    try:
        last = os.pread(fd, 1, max(0, os.fstat(fd).st_size - 1))
        os.write(fd, (b"" if last in (b"", b"\n") else b"\n") + text.encode("utf-8"))
    finally:
        os.close(fd)


def jobs_folder(values):
    """The profile's jobs folder, evidence.root joined with evidence.jobs; None when the key is empty or leaves the root."""
    root, jobs = os.path.expanduser(values["evidence"]["root"]), values["evidence"]["jobs"]
    folder = os.path.normpath(os.path.join(root, jobs))
    return folder if jobs and profile.under(folder, root) else None


def job_of(values, jobs, slug=None, plan=None):
    """The name of the job a run names: a slug's (record_merge's rule), else a plan's (the one folder of its number)."""
    import record_merge  # here, not at the top: record_merge imports this module there
    if slug is not None:
        if re.search(record_merge.CONTROL + r"|/|\.\.|^-", slug) or slug in ("", "."):
            raise ValueError("%r is not a plain slug" % slug)
        attempt = os.path.join(os.path.expanduser(values["evidence"]["root"]), *[values["evidence"][key] for key in ("tree", "attempts")], slug)
        return record_merge._job(jobs, slug, record_merge._packet(attempt, values["records"]) if os.path.isdir(attempt) else None, values)[0]
    found = plan_list.NAME.fullmatch(plan or "")
    names = os.listdir(jobs) if found and os.path.isdir(jobs) else []
    hits = sorted(name for name in names if re.fullmatch(r"(\d{4}-\d{2}-\d{2}-)?plan-%s(-.*)?" % re.escape(found[1].rsplit("-", 1)[-1]), name))
    if len(hits) > 1:
        raise ValueError("%d job folders name the plan %s: %s" % (len(hits), plan, ", ".join(hits)))
    return hits[0] if hits else None


def note(values, stage, start, code, finish=None, folder=None, command=False, **keys):
    """Append the stage's lines to the job's timing.md; nothing for a child stage, a caller naming no stage or a
    profile with no jobs folder (whatever FOLDER says); COMMAND is the outermost stage's own trap, which does not look
    at FACTORY_STAGE_OUTER. One stderr line per gap; the exit is never changed."""
    jobs = jobs_folder(values)
    if stage is None or (not command and os.environ.get("FACTORY_STAGE_OUTER")) or not jobs:
        return 0
    try:
        found = plan_list.NAME.fullmatch(keys.get("plan") or "")  # a plan's job is found by its file; the line names its id
        name = job_of(values, jobs, slug=keys.get("slug"), plan=found and keys["plan"])
        keys["plan"] = found and "PLAN-%s" % found[1]
        if not folder and not name:
            return print("stage_note: no job folder for %s" % (keys.get("slug") or keys.get("plan")), file=sys.stderr) or 0
        append(folder or os.path.join(jobs, name), text(stage, start, code, keys, finish) + "\n")
    except Exception as error:  # the writer never changes an exit code: any fault is one line
        print("stage_note: timing.md not written: %s" % " ".join(str(error).split()), file=sys.stderr)
    return 0


def main(argv=None):
    """Exit status: always 0 (the writer changes no exit); one stderr line per gap."""
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(prog="stage_note.py record")
    for flag in ("--stage", "--start", "--exit", "--worktree"):
        parser.add_argument(flag, required=True)
    try:
        args, words = parser.parse_known_args(argv[:argv.index("--")] if "--" in argv else argv)
        keys = dict(word.split("=", 1) for word in words if "=" in word)
        values = profile.load(args.worktree).values
        for slug in argv[argv.index("--") + 1:] if "--" in argv else []:
            note(values, args.stage, args.start, int(args.exit), "merged", command=True, **dict(keys, slug=slug))
    except (Exception, SystemExit) as error:
        print("stage_note: timing.md not written: %s" % " ".join(str(error).split()), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
