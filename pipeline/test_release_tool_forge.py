"""A forge for the release tool's end-to-end specs (the Makefile's release target in test_release_config.py and
release_gate.sh in test_release_gate_sh.py): a stub `gh` whose branches, tags and protection live in a local
bare repository, and a post-receive hook on that repository that stands in for the Release workflow. Nothing
reaches GitHub: the tool's `gh api` calls are answered from the local repository and from files under the
harness's state folder, and a push to the release branch gets the `chore(release)` commit and its tag from the
hook, as semantic-release's git and github plugins would give them.

The stub gh (`GH`), first on PATH:
| Call | Answer |
|---|---|
| `api repos/<slug>` | the repository's full name, for any slug asked |
| `api repos/<slug>/branches/<b>` | the commit the local repository's `refs/heads/<b>` points at |
| `api repos/<slug>/branches/<b>/protection` (GET) | the body kept for the branch under `$STUB_STATE/forge/protection/` (a spec's `PROTECTED`, the strict shape, or `LIGHT`, this repository's own: nothing to lift); `403` or `404` in that file is answered as GitHub answers a free private plan or an unprotected branch (gh's own error text on stderr, exit 1); no file is a 404 |
| `api --method PUT repos/<slug>/branches/<b>/protection --input -` | keeps the body for the branch (so the next GET reads it back) and prints it; `GH_FORGE_DROP_PUT=1` keeps nothing, a forge whose read back drifts |
| `api repos/<slug>/commits/<sha>/status` | `GH_STATUS`, else a success with no statuses |
| `api repos/<slug>/commits/<sha>/check-runs` | `GH_PENDING` (0) with `--jq`, `GH_CHECK_RUNS` else an empty list |
| `api "repos/<slug>/actions/runs?head_sha=<sha>"` | `GH_RUNS`, else no runs |
| `api repos/<slug>/git/ref/tags/<t>` | the commit the local tag points at |
| `api repos/<slug>/releases/tags/<t>` | `GH_RELEASE`, else a 404 |
`GH_FORGE_ORIGIN` names the bare repository, `GH_FORGE_GIT` the git it reads it with (the harness's real one, so
the wrapper on PATH is not logged as if gh had called it), `STUB_LOG` the trace every call is logged to.

The hook (`RELEASE_HOOK`, `install` writes it as `hooks/post-receive` of the bare repository): when
`refs/heads/<FORGE_RELEASE_BRANCH>` (main) is pushed, it commits `chore(release): <FORGE_BOT_VERSION> [skip ci]`
(0.1.0) with VERSION on top of the pushed commit, moves the branch to it and tags it `v<FORGE_BOT_VERSION>`, all
dated FORGE_DATE (2026-12-07) so the SHAs are stable. Everything else it ignores.
"""
import json
import os
import stat
import subprocess
import tempfile
import unittest

GH = r"""#!/bin/bash
# Stub gh for the release tool: a forge whose branches, tags and protection live in a local bare repository
# (GH_FORGE_ORIGIN, read with GH_FORGE_GIT), so nothing reaches GitHub. See test_release_tool_forge.py.
NAME=gh
log() { local a="${*}"; a=${a//$'\n'/⏎}; [[ -n $a ]] && a=" $a"; printf '%s%s\n' "$NAME" "$a" >> "$STUB_LOG"; }
log "$@"
refuse() { echo "gh: $1 (HTTP $2)" >&2; exit 1; }
forge_protection() { printf '%s\n' "$STUB_STATE/forge/protection/$1.json"; }
protection_get() {  # the body kept for the branch, or gh's answer to a branch the forge cannot protect
  local file; file=$(forge_protection "$1")
  [[ -e $file ]] || refuse "Branch not protected" 404
  case $(cat "$file") in
    403) printf '{"message":"Upgrade to GitHub Pro or make this repository public to enable this feature.","status":"403"}\n'
         refuse "Upgrade to GitHub Pro or make this repository public to enable this feature." 403;;
    404) printf '{"message":"Branch not protected","status":"404"}\n'; refuse "Branch not protected" 404;;
  esac
  cat "$file"
}
forge_sha() { "$GH_FORGE_GIT" -C "$GH_FORGE_ORIGIN" rev-parse "$1" 2>/dev/null || refuse "Not Found" 404; }
if [[ $1 == api && $2 == --method ]]; then  # gh api --method PUT repos/<slug>/branches/<b>/protection --input -
  branch=${4#repos/*/branches/}; branch=${branch%/protection}; file=$(forge_protection "$branch")
  mkdir -p "$(dirname "$file")"; cat > "$file"
  if [[ ${GH_FORGE_DROP_PUT:-} == 1 ]]; then rm -f "$file"; exit 0; fi  # keeps nothing: a 404 reads back
  cat "$file"; exit 0
fi
p=${2#repos/}; p=${p#*/}; repo=${p%%/*}; rest=${p#"$repo"}
GH_STATUS=${GH_STATUS:-'{"state": "success", "statuses": []}'}
GH_CHECK_RUNS=${GH_CHECK_RUNS:-'{"total_count": 0, "check_runs": []}'}
GH_RUNS=${GH_RUNS:-'{"workflow_runs": []}'}
case "${1:-} ${rest:-}" in
  "api ") printf '{"full_name": "%s"}\n' "${2#repos/}";;
  "api /branches/"*)
    branch=${rest#/branches/}
    if [[ $branch == */protection ]]; then protection_get "${branch%/protection}"
    else sha=$(forge_sha "refs/heads/$branch") || exit $?
         printf '{"name": "%s", "commit": {"sha": "%s"}}\n' "$branch" "$sha"; fi;;
  "api /commits/"*"/status") printf '%s\n' "$GH_STATUS";;
  "api /commits/"*"/check-runs")
    for a in "$@"; do [[ $a == --jq ]] && { echo "${GH_PENDING:-0}"; exit 0; }; done
    printf '%s\n' "$GH_CHECK_RUNS";;
  "api /actions/runs?"*) printf '%s\n' "$GH_RUNS";;
  "api /git/ref/tags/"*) tag=${rest#/git/ref/tags/}
    sha=$(forge_sha "refs/tags/$tag^{commit}") || exit $?
    printf '{"ref": "refs/tags/%s", "object": {"sha": "%s", "type": "commit"}}\n' "$tag" "$sha";;
  "api /releases/tags/"*) [[ -n ${GH_RELEASE:-} ]] || refuse "Not Found" 404; printf '%s\n' "$GH_RELEASE";;
  *) echo "gh stub: no answer for: $*" >&2; exit 1;;
esac
"""

RELEASE_HOOK = r'''#!/bin/bash
# The Release workflow, as a post-receive hook on the bare repository: a push of the release branch gets the
# chore(release): X.Y.Z [skip ci] commit with VERSION and its vX.Y.Z tag (the message of the repository's own
# .releaserc.json), dated FORGE_DATE so the SHAs are stable. See test_release_tool_forge.py.
while read -r old new ref; do
  [[ $ref == refs/heads/${FORGE_RELEASE_BRANCH:-main} ]] || continue
  export GIT_AUTHOR_NAME=release-bot GIT_AUTHOR_EMAIL=bot@example.invalid GIT_COMMITTER_NAME=release-bot
  export GIT_COMMITTER_EMAIL=bot@example.invalid
  export GIT_AUTHOR_DATE="${FORGE_DATE:-2026-12-07T00:00:00 +0000}" GIT_COMMITTER_DATE="${FORGE_DATE:-2026-12-07T00:00:00 +0000}"
  version=${FORGE_BOT_VERSION:-0.1.0}
  export GIT_INDEX_FILE=$(mktemp)
  trap 'rm -f "$GIT_INDEX_FILE"' EXIT
  git read-tree "$new^{tree}"
  git update-index --add --cacheinfo 100644,"$(printf '%s\n' "$version" | git hash-object -w --stdin)",VERSION
  commit=$(git commit-tree "$(git write-tree)" -p "$new" -m "chore(release): $version [skip ci]")
  git update-ref "refs/heads/${FORGE_RELEASE_BRANCH:-main}" "$commit" "$new"
  git update-ref "refs/tags/v$version" "$commit"
done
'''

UPGRADE = "gh: Upgrade to GitHub Pro or make this repository public to enable this feature. (HTTP 403)"
NOT_PROTECTED = "gh: Branch not protected (HTTP 404)"
PROTECTED = {"url": "https://api.github.com/repos/x/y/branches/main/protection",
             "required_status_checks": {"strict": True, "contexts": ["Build"], "checks": [{"context": "Build"}]},
             "required_pull_request_reviews": {"dismiss_stale_reviews": False, "required_approving_review_count": 1},
             "enforce_admins": {"enabled": True}, "required_linear_history": {"enabled": False},
             "allow_force_pushes": {"enabled": False}, "allow_deletions": {"enabled": False},
             "required_conversation_resolution": {"enabled": True}}
# The shape this repository's own main answered on 2026-12-08: no force push and no deletion only. No
# required_status_checks (the rule is off, so the key is absent), no review rule, no restrictions, admins not
# enforced: a release has nothing to lift on it.
LIGHT = {"url": "https://api.github.com/repos/x/y/branches/main/protection",
         "required_signatures": {"url": "https://api.github.com/...", "enabled": False},
         "enforce_admins": {"url": "https://api.github.com/...", "enabled": False},
         "required_linear_history": {"enabled": False}, "allow_force_pushes": {"enabled": False},
         "allow_deletions": {"enabled": False}, "block_creations": {"enabled": False},
         "required_conversation_resolution": {"enabled": False}, "lock_branch": {"enabled": False},
         "allow_fork_syncing": {"enabled": False}}
# The review rule this repository's own next answered the same day: a pull request is required, no approval is.
PR_REQUIRED = {"url": "https://api.github.com/...", "dismiss_stale_reviews": False, "require_code_owner_reviews": False,
               "require_last_push_approval": False, "required_approving_review_count": 0}
RUN_DONE = json.dumps({"workflow_runs": [{"name": "Release", "status": "completed", "conclusion": "success"}]})


def protection_dir(state):
    return os.path.join(state, "forge", "protection")


def install(bin_dir, state, protection=None):
    """Write the stub gh first on PATH (bin_dir, which must come first) and the protection body of every branch
    named in `protection`: a dict body, or '403' or '404' for a branch the forge cannot protect. Without one a
    branch is unprotected (a 404). The caller's environment names GH_FORGE_ORIGIN and GH_FORGE_GIT."""
    path = os.path.join(bin_dir, "gh")
    os.makedirs(bin_dir, exist_ok=True)
    with open(path, "w") as handle:
        handle.write(GH)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    os.makedirs(protection_dir(state), exist_ok=True)
    for branch, body in (protection or {}).items():
        write_protection(state, branch, body)


def write_protection(state, branch, body):
    """The body a GET of the branch's protection answers: a dict, or '403' or '404'."""
    path = os.path.join(protection_dir(state), branch + ".json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write(body if isinstance(body, str) else json.dumps(body))


def read_protection(state, branch):
    """The body the last PUT for the branch left (what a real forge would read back)."""
    with open(os.path.join(protection_dir(state), branch + ".json")) as handle:
        return json.load(handle)


def install_hook(origin):
    """The Release hook as the bare repository's hooks/post-receive."""
    path = os.path.join(origin, "hooks", "post-receive")
    with open(path, "w") as handle:
        handle.write(RELEASE_HOOK)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    return path


class ForgeTest(unittest.TestCase):
    """The forge itself, on which the end-to-end specs rely: a bare repository with a main and a next."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="forge."))
        self.addCleanup(subprocess.run, ["rm", "-rf", self.tmp])
        self.bin = os.path.join(self.tmp, "bin")
        self.state = os.path.join(self.tmp, "state")
        self.log = os.path.join(self.tmp, "trace")
        self.origin = os.path.join(self.tmp, "origin.git")
        os.makedirs(self.bin)
        os.makedirs(self.state)
        self.env = {"HOME": self.tmp, "PATH": self.bin + os.pathsep + os.environ["PATH"], "STUB_LOG": self.log,
                    "STUB_STATE": self.state, "GH_FORGE_ORIGIN": self.origin, "GH_FORGE_GIT": "git",
                    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                    "GIT_COMMITTER_EMAIL": "t@t", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}
        self.git(None, "init", "-q", "--bare", "-b", "main", self.origin)
        seed = os.path.join(self.tmp, "seed")
        self.git(None, "init", "-q", "-b", "main", seed)
        self._commit(seed, "base")
        self.git(seed, "push", "-q", self.origin, "main")
        self.git(seed, "switch", "-q", "-c", "next")
        self._commit(seed, "feat: a thing")
        self.git(seed, "push", "-q", self.origin, "next")
        self.main = self.git(self.origin, "rev-parse", "refs/heads/main")
        self.next = self.git(self.origin, "rev-parse", "refs/heads/next")
        install(self.bin, self.state, {"main": PROTECTED, "next": "403"})
        install_hook(self.origin)

    def _commit(self, seed, message):
        with open(os.path.join(seed, "file"), "w") as handle:
            handle.write(message)
        self.git(seed, "add", "-A")
        self.git(seed, "commit", "-q", "-m", message)

    def git(self, cwd, *args):
        command = ["git"] + (["-C", cwd] if cwd else []) + list(args)
        return subprocess.run(command, env=self.env, capture_output=True, text=True, check=True).stdout.strip()

    def gh(self, *args, stdin=None, **extra):
        done = subprocess.run(["gh", *args], env={**self.env, **extra}, input=stdin, capture_output=True, text=True)
        return done.returncode, done.stdout, done.stderr.strip()

    def test_the_repository_and_its_branches_are_answered_from_the_local_repository(self):
        self.assertEqual(self.gh("api", "repos/x/y")[1], '{"full_name": "x/y"}\n')
        self.assertEqual(json.loads(self.gh("api", "repos/x/y/branches/next")[1]),
                         {"name": "next", "commit": {"sha": self.next}})
        self.assertEqual(self.gh("api", "repos/x/y/branches/nope")[:1], (1,))

    def test_a_protected_branch_is_read_and_a_put_is_read_back_and_logged_never_with_its_body(self):
        self.assertEqual(json.loads(self.gh("api", "repos/x/y/branches/main/protection")[1]), PROTECTED)
        code, out, _ = self.gh("api", "--method", "PUT", "repos/x/y/branches/main/protection", "--input", "-",
                              stdin=json.dumps(PROTECTED))
        self.assertEqual((code, json.loads(out)), (0, PROTECTED))
        self.assertEqual(read_protection(self.state, "main"), PROTECTED)
        with open(self.log) as handle:
            self.assertEqual(handle.read().splitlines()[-1],
                             "gh api --method PUT repos/x/y/branches/main/protection --input -")

    def test_a_branch_the_forge_cannot_protect_is_answered_as_gh_answers_it(self):
        code, out, err = self.gh("api", "repos/x/y/branches/next/protection")
        self.assertEqual((code, err), (1, UPGRADE))
        self.assertEqual(json.loads(out)["status"], "403")
        write_protection(self.state, "main", "404")
        code, out, err = self.gh("api", "repos/x/y/branches/main/protection")
        self.assertEqual((code, err), (1, NOT_PROTECTED))
        self.assertIn('"Branch not protected"', out)
        write_protection(self.state, "main", "403")
        self.assertEqual(self.gh("api", "repos/x/y/branches/main/protection")[2], UPGRADE)

    def test_statuses_check_runs_runs_tags_and_releases(self):
        self.assertEqual(json.loads(self.gh("api", "repos/x/y/commits/abc/status")[1]),
                         {"state": "success", "statuses": []})
        self.assertEqual(self.gh("api", "repos/x/y/commits/abc/status", GH_STATUS='{"statuses": [1]}')[1],
                         '{"statuses": [1]}\n')
        self.assertEqual(self.gh("api", "repos/x/y/commits/abc/check-runs")[1], '{"total_count": 0, "check_runs": []}\n')
        self.assertEqual(self.gh("api", "repos/x/y/commits/abc/check-runs", "--jq", ".x")[1], "0\n")
        self.assertEqual(self.gh("api", "repos/x/y/commits/abc/check-runs", "--jq", ".x", GH_PENDING="2")[1], "2\n")
        self.assertEqual(self.gh("api", "repos/x/y/actions/runs?head_sha=abc")[1], '{"workflow_runs": []}\n')
        self.assertEqual(self.gh("api", "repos/x/y/actions/runs?head_sha=abc", GH_RUNS=RUN_DONE)[1], RUN_DONE + "\n")
        self.assertEqual(self.gh("api", "repos/x/y/git/ref/tags/v9.9.9")[::2], (1, "gh: Not Found (HTTP 404)"))
        self.assertEqual(self.gh("api", "repos/x/y/releases/tags/v9.9.9")[:1], (1,))

    def test_a_push_of_the_release_branch_gets_the_bot_commit_and_its_tag_and_nothing_else_is_touched(self):
        seed = os.path.join(self.tmp, "seed")
        self.git(seed, "switch", "-q", "main")
        self.git(seed, "merge", "-q", "--no-ff", "-m", "Merge branch 'next' into main for release", "next")
        merge = self.git(seed, "rev-parse", "HEAD")
        self.git(seed, "push", "-q", self.origin, "main")
        bot = self.git(self.origin, "rev-parse", "refs/heads/main")
        self.assertEqual((self.git(self.origin, "rev-parse", "refs/heads/main^"),
                          self.git(self.origin, "rev-parse", "refs/tags/v0.1.0^{commit}"),
                          self.git(self.origin, "log", "-1", "--format=%s", "main"),
                          self.git(self.origin, "show", "main:VERSION"), self.git(self.origin, "rev-parse", "refs/heads/next")),
                         (merge, bot, "chore(release): 0.1.0 [skip ci]", "0.1.0", self.next))
        self.assertEqual(self.git(self.origin, "show", "-s", "--format=%an <%ae> %ad", "main"),
                         "release-bot <bot@example.invalid> Mon Dec 7 00:00:00 2026 +0000")
        self.assertEqual(self.git(seed, "rev-parse", "HEAD"), merge)  # the pusher's own main is as it pushed it

    def test_a_push_of_another_branch_changes_nothing(self):
        seed = os.path.join(self.tmp, "seed")
        self.git(seed, "switch", "-q", "next")
        self._commit(seed, "feat: another")
        self.git(seed, "push", "-q", self.origin, "next")
        self.assertEqual((self.git(self.origin, "rev-parse", "refs/heads/main"), self.git(self.origin, "tag", "-l")),
                         (self.main, ""))

    def test_a_call_the_stub_has_no_answer_for_fails_loudly(self):
        self.assertEqual(self.gh("pr", "merge"), (1, "", "gh stub: no answer for: pr merge"))


if __name__ == "__main__":
    unittest.main()
