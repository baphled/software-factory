"""The effective protected set: a generic minimum plus the policy's additions; no policy can drop or exempt from it.

`minimum(profile_file, policy_file)` is the set every project gets: its profile file, the file `admission.policy`
names (left out when the project has no policy), `.github/**` and `.githooks/**` (the fallback: the profile has no
hooks-path key). The two files are the project's own repository paths, passed in; nothing here names a project.
`effective_globs(configured, profile_file, policy_file)` returns the minimum and then the policy's additions without
duplicates. A policy that lists fewer entries is read with the minimum added. A policy that is not a list, tries to
exempt a path (an entry starting with `!`) or holds a pattern outside the path grammar raises `ReconcileError`;
there is no fallback. `protects(globs, path, work)` says whether one grammatical literal path falls under any of the
globs, case-folded through `glob.match_ci` so a case-insensitive checkout cannot expose `Docs/x` where `docs/**` is
protected; it spends the caller's `Work` meter and raises `WorkExceeded` instead of running long.
"""
from runner.admission.reconcile.config import ReconcileError
from runner.admission.reconcile.glob import match_ci
from runner.admission.reconcile.paths import is_literal_path, is_pattern

WORKFLOWS, HOOKS = ".github/**", ".githooks/**"


def minimum(profile_file, policy_file=""):
    """The built-in protected set for a project; both files must be grammatical literal repository paths."""
    files = [profile_file] + ([policy_file] if policy_file else [])
    for name in files:
        if not is_literal_path(name):
            raise ReconcileError("protected file is not a literal repository path: " + repr(name))
    return tuple(dict.fromkeys(files + [WORKFLOWS, HOOKS]))


def effective_globs(configured, profile_file, policy_file=""):
    """Return the minimum and then the configured additions, without duplicates; refuse anything else."""
    base = minimum(profile_file, policy_file)
    if not isinstance(configured, (list, tuple)):
        raise ReconcileError("protected_globs must be a list of patterns")
    exempting = [entry for entry in configured if isinstance(entry, str) and entry.startswith("!")]
    if exempting:
        raise ReconcileError("protected_globs may only add: it cannot exempt " + repr(exempting[0]))
    malformed = [entry for entry in configured if not is_pattern(entry)]
    if malformed:
        raise ReconcileError("protected_globs holds a pattern outside the path grammar: " + repr(malformed[0]))
    return tuple(dict.fromkeys(base + tuple(configured)))


def protects(globs, path, work=None):
    """True iff the literal `path` falls under any of the `globs`; ungrammatical input is never protected."""
    return any(match_ci(glob, path, work) for glob in globs)
