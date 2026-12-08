"""Branch-protection payloads for the release tool: build the PUT body from a GET backup, derive the
lift and restore payloads, and compare a restored protection against its backup.

GitHub's branch-protection GET body and PUT body differ in shape. The GET body wraps flags as
``{"enabled": bool}``, carries ``url`` fields, and lists required contexts under both ``contexts`` and a
``checks`` array; the PUT body takes plain booleans, a single ``contexts`` list, and an explicit
``restrictions`` key. ``get_to_put`` converts one to the other, with no rule carried as the PUT's null (a
``required_status_checks`` the GET body omits is a rule that is off; an empty object would turn it on with no
check). ``lift_payload`` relaxes only the two fields the release lift changes (``enforce_admins`` off,
``required_pull_request_reviews`` null); ``restore_payload`` reproduces the backup unchanged. ``restored_matches``
reduces both bodies to the compared fields and names the first that differs. ``require_restorable`` refuses, before
any protection is lifted, a backup that could not be safely restored; a backup with no review rule and admins not
enforced (a branch protected against force pushes and deletion only) has ``nothing_to_lift``: the release puts
nothing for it and reads it back after the release. A body in a shape the tool cannot read (a
``required_status_checks`` or ``required_pull_request_reviews`` that is not an object or null, a ``contexts`` that
is not a list of names, a ``checks`` that is not a list of objects) is a ``ProtectionError`` naming the field from
every reader: the release is refused, naming the branch (release_cut), never a traceback.

The comparison fields are the eight of ``protection_compare.py`` (the standalone comparator) with
``required_linear_history`` appended, and the four newer flags GitHub's GET body carries and no PUT of the tool
sends (``required_signatures``, ``block_creations``, ``lock_branch``, ``allow_fork_syncing``): compared whenever
either body carries them, a body that omits one reading it as off, as for the other flags. So a release that
loses one of them (a locked branch the lift unlocked and the restore did not lock again) is a mismatch, not a
silent exit 0.
"""

# The thirteen fields the restore check compares, in a fixed order so "first differing field" is well defined.
FIELDS = ("enforce_admins", "required_approving_review_count", "dismiss_stale_reviews", "strict",
          "required_contexts", "allow_force_pushes", "allow_deletions", "required_conversation_resolution",
          "required_linear_history", "required_signatures", "block_creations", "lock_branch", "allow_fork_syncing")

# The exact keys a branch-protection PUT body carries, in order.
PUT_KEYS = ("required_status_checks", "enforce_admins", "required_pull_request_reviews", "restrictions",
            "allow_force_pushes", "allow_deletions", "required_conversation_resolution",
            "required_linear_history")

# The review sub-flags a PUT body keeps; the count is carried through, the rest are booleans.
REVIEW_KEYS = ("dismiss_stale_reviews", "require_code_owner_reviews", "require_last_push_approval",
               "required_approving_review_count")

# The one field a backup must carry: the lift decision reads it, and the forge's GET body always has it for a
# protected branch. A required_status_checks or a review rule the body omits is a rule that is off.
REQUIRED_BACKUP_FIELDS = ("enforce_admins",)


class ProtectionError(ValueError):
    """A backup that cannot be turned into a safe restore payload."""


def _flag(value):
    """Reduce a protection flag to a plain boolean, unwrapping the GET body's ``{"enabled": bool}``."""
    if isinstance(value, dict):
        value = value.get("enabled")
    return bool(value)


def _checks(body):
    """The ``required_status_checks`` object of a protection body, or {} when there is none. Anything but null or
    an object is a ProtectionError naming the field: a body the tool cannot read is refused, never guessed at."""
    checks = body.get("required_status_checks")
    if checks is None:
        return {}
    if not isinstance(checks, dict):
        raise ProtectionError("required_status_checks is not an object")
    return checks


def _reviews(body):
    """The ``required_pull_request_reviews`` object of a protection body, or {} when there is none; anything but
    null or an object is a ProtectionError (a restore built without the reviews would drop them)."""
    reviews = body.get("required_pull_request_reviews")
    if reviews is None:
        return {}
    if not isinstance(reviews, dict):
        raise ProtectionError("required_pull_request_reviews is not an object")
    return reviews


def _contexts(checks):
    """The sorted union of the ``contexts`` list and the contexts named in the ``checks`` array; a ``contexts``
    that is not a list of names, or a ``checks`` that is not a list of objects, is a ProtectionError."""
    contexts, listed = checks.get("contexts"), checks.get("checks")
    if contexts is not None and not (isinstance(contexts, list) and all(isinstance(c, str) for c in contexts)):
        raise ProtectionError("required_status_checks.contexts is not a list of context names")
    if listed is not None and not (isinstance(listed, list) and all(isinstance(c, dict) for c in listed)):
        raise ProtectionError("required_status_checks.checks is not a list of checks")
    names = set(contexts or [])
    names |= {c["context"] for c in listed or [] if c.get("context")}
    return sorted(names)


def required_contexts(body):
    """The contexts a protection's ``required_status_checks`` names: what the integration branch requires. A body
    in a shape the tool cannot read, or not an object at all, is a ProtectionError."""
    if not isinstance(body, dict):
        raise ProtectionError("the protection is not an object")
    return _contexts(_checks(body))


def _checks_put(body):
    """The PUT ``required_status_checks`` object, or None when the body has no such rule: the PUT's null keeps it
    off, where an empty object would turn it on with no check."""
    checks = _checks(body)
    if body.get("required_status_checks") is None:
        return None
    return {"strict": _flag(checks.get("strict")), "contexts": _contexts(checks)}


def _reviews_put(body):
    """The PUT ``required_pull_request_reviews`` object, or None; booleans are unwrapped, the count kept."""
    if body.get("required_pull_request_reviews") is None:
        return None
    reviews = _reviews(body)
    out = {key: reviews[key] for key in REVIEW_KEYS if key in reviews}
    for key in ("dismiss_stale_reviews", "require_code_owner_reviews", "require_last_push_approval"):
        if key in out:
            out[key] = _flag(out[key])
    return out


def get_to_put(backup):
    """Build a branch-protection PUT body from a GET backup: plain booleans, explicit restrictions, no urls."""
    return {
        "required_status_checks": _checks_put(backup),
        "enforce_admins": _flag(backup.get("enforce_admins")),
        "required_pull_request_reviews": _reviews_put(backup),
        "restrictions": None,
        "allow_force_pushes": _flag(backup.get("allow_force_pushes")),
        "allow_deletions": _flag(backup.get("allow_deletions")),
        "required_conversation_resolution": _flag(backup.get("required_conversation_resolution")),
        "required_linear_history": _flag(backup.get("required_linear_history")),
    }


def lift_payload(backup):
    """The PUT body that relaxes the release branch for a release: the restore body with admin and review dropped."""
    payload = get_to_put(backup)
    payload["enforce_admins"] = False
    payload["required_pull_request_reviews"] = None
    return payload


def restore_payload(backup):
    """The PUT body that restores the release branch to its backed-up protection, unchanged from the backup."""
    return get_to_put(backup)


def nothing_to_lift(backup):
    """True iff the backup holds nothing the lift would relax: no pull-request review rule and admins not enforced
    (a branch protected against force pushes and deletion only). The release puts nothing for it, and reads it
    back after the release and compares it with the backup, as it does after a restore. A review rule, even one
    that asks for no approval, or enforced admins keeps the strict model."""
    if not isinstance(backup, dict):
        raise ProtectionError("the protection is not an object")
    return not _reviews(backup) and not _flag(backup.get("enforce_admins"))


def _reduce(body):
    """Reduce either protection shape to the compared fields; the four newer flags are read as the others are."""
    checks, reviews = _checks(body), _reviews(body)
    return {
        "enforce_admins": _flag(body.get("enforce_admins")),
        "required_approving_review_count": reviews.get("required_approving_review_count"),
        "dismiss_stale_reviews": _flag(reviews.get("dismiss_stale_reviews")),
        "strict": _flag(checks.get("strict")),
        "required_contexts": _contexts(checks),
        "allow_force_pushes": _flag(body.get("allow_force_pushes")),
        "allow_deletions": _flag(body.get("allow_deletions")),
        "required_conversation_resolution": _flag(body.get("required_conversation_resolution")),
        "required_linear_history": _flag(body.get("required_linear_history")),
        "required_signatures": _flag(body.get("required_signatures")),
        "block_creations": _flag(body.get("block_creations")),
        "lock_branch": _flag(body.get("lock_branch")),
        "allow_fork_syncing": _flag(body.get("allow_fork_syncing")),
    }


def restored_matches(backup, after):
    """Compare the restored protection with its backup; return (True, '') or (False, first differing field). A body
    that is not a protection object differs in every field: 'body' is named; one in a shape the tool cannot read
    differs in the field it cannot read."""
    if not isinstance(backup, dict) or not isinstance(after, dict):
        return (False, "body")
    try:
        want, got = _reduce(backup), _reduce(after)
    except ProtectionError as error:
        return (False, str(error))
    for field in FIELDS:
        if want[field] != got[field]:
            return (False, field)
    return (True, "")


def require_restorable(backup):
    """Refuse, before any protection is lifted, a backup that could not be safely restored; else its payload. A
    required_status_checks or a review rule the backup omits is no rule, not a missing field; a backup with
    neither a review rule nor enforced admins has nothing to lift (``nothing_to_lift``) and is accepted the same."""
    if not isinstance(backup, dict):
        raise ProtectionError("backup is not an object")
    if not backup:
        raise ProtectionError("backup is empty")
    for field in REQUIRED_BACKUP_FIELDS:
        if field not in backup:
            raise ProtectionError("backup is missing " + field)
    if backup.get("restrictions") is not None:
        raise ProtectionError("backup carries non-null restrictions")
    return restore_payload(backup)
