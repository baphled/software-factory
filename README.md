# flowstate-admission

The local half of FlowState's merge admission: the attestation signer and its session observation, the
legacy runner helpers, and the GitHub App manifest flow.

| Path | Purpose |
|---|---|
| `signers/attest.py` | Signs review and execution records for a pull request (`attest.sh` in the pipeline calls it). |
| `signers/session_observation.py` | Observes Pi sessions by uuid7 id (the Pi backend); rejects an id present in two session files. |
| `signers/test_session_observation.py` | Specs for the observation; run with the virtualenv Python. |
| `runner/` | Earlier runner helpers (`admit`, `common`, `watchdog`); the live publisher is `scripts/admission_runner.py` in FlowState. |
| `app_manifest_flow.py` | One-off flow that registers the GitHub App. |

## Not in this repository

`keys/`, `state/`, `app-credentials.json`, `config.json`, `server.log`, the virtualenvs, `trusted-src/` (a checkout of
FlowState) and the `backup-*` directories stay on the machine and are ignored by an allowlist `.gitignore`. Check
`git status` shows nothing else before every commit.

## Tests

```sh
python -m unittest discover -s signers -p 'test_*.py'
```
