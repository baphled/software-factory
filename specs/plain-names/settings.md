# Plain-name settings

Four keys of the profile's `[checks]` table switch and tune the plain-name checks. This page is the one place that
says what they are. `vectors.json` holds the cases `pipeline/test_profile.py` runs against `pipeline/profile.py`.

## The settings

| Setting | Type | Default | Allowed |
|---|---|---|---|
| `checks.plain_names` | word | `on` | `on`, `off` |
| `checks.bare_code_limit` | integer | `0` | 0 to 1000 |
| `checks.not_codes` | words | empty | word tokens |
| `checks.label_kinds` | words | empty (unchanged here) | any string, as today |

- **Where they change.** In the project's `factory.toml`, through a reviewed profile pull request.
- **Where they are read.** From the reviewed commit, as every profile key is: `profile.load` for the scripts,
  `profile.load_at` for hooks and CI. A worktree copy of `factory.toml` is never read.
- **Where they reach a gate.** `gates.py` binds `$FACTORY_CHECKS_PLAIN_NAMES`, `$FACTORY_CHECKS_BARE_CODE_LIMIT` and
  `$FACTORY_CHECKS_NOT_CODES`. Every bound value is text, so the limit reaches a gate as `0`, `12` and so on.

## Rules

1. A missing key takes its default.
2. An unknown value, a wrong type or an unreadable profile is refused by name (exit 4). It is never replaced by a
   default.
3. `checks.plain_names` is the string `on` or `off`. A boolean, a number or any other word is refused.
4. `checks.bare_code_limit` is a TOML integer from 0 to 1000. A string (`"3"`), a boolean, a float and a number
   outside the range are refused. A string is never coerced.
5. `checks.not_codes` is a string of tokens separated by white space. A token starts with a letter or digit and holds
   only letters, digits, dot, underscore and hyphen. An empty string is allowed.
6. A `not_codes` token never names a work code. A token shaped as one of these is refused, in either letter case:
   - a plan id: `PLAN-` then one or more upper-case parts joined by hyphens, then a number (`PLAN-SF-020`);
   - a requirement id: `REQ-`, the same parts, then a number (`REQ-PN-01`);
   - a ledger row: letters, hyphen, letters, hyphen, three digits (`A-B-001`).
7. `checks.label_kinds` keeps today's reading: a string, checked by `new_packet.py` and `plan_labels.py` where it is
   used. Its default and its checks do not change in this packet.
8. No value names a language.

## Vectors

`vectors.json` is a list of cases. Each has a `name`, the `checks` keys to set on the blank profile (as JSON values)
and one outcome:

- `expect`: the settings the profile must load with, for the keys it names;
- `refused`: a text the refusal message must hold, always the dotted key.
