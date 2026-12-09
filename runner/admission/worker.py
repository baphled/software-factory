"""The per-project admission worker: one long-lived loop over `scan.scan`, with the project's publish records in memory.

`PublishedRecords` lives as long as the worker, so a head that is not admitted is published once and not again at every
poll (a fresh process per scan would republish each time and spend the 800-status budget in hours). A failed scan is
retried after 15 s, doubling to 300 s; after 20 failed scans in a row the project is `down`, and it goes on scanning at
the cap and is `up` again on its first good scan, unaided. A GitHub rate limit waits for the reset (at most an hour), a
permission error is an ordinary failure, and a clock skew over 60 s marks the project `down` at once. Every scan, good
or failed, rewrites `state/health.json` (project, status, timestamp, remaining, skew, policy_unacknowledged, failures,
reason) atomically with mode 0600; it holds no secret. One project's failures touch no other project's worker.
"""
import json
import os
import time

from runner.admission.github import RateLimited
from runner.admission.publish import PublishedRecords
from runner.admission.scan import ClockSkew, reason, scan

DOWN_AFTER = 20
FIRST, CAP, RATE_CEILING = 15, 300, 3600
HEALTH = "health.json"


def backoff(failures):
    """Seconds to wait after the `failures`-th failed scan in a row: 15, 30, 60 ... never more than 300."""
    return min(CAP, FIRST * 2 ** (failures - 1))


class Worker:
    """One project's loop. `scanner(project, published)` returns a `Result` or raises; `clock` is epoch seconds."""

    def __init__(self, project, scanner=scan, clock=time.time):
        self.project, self.scanner, self.clock = project, scanner, clock
        self.published, self.failures, self.down, self.reason = PublishedRecords(), 0, False, ""
        self.facts = {"remaining": None, "skew": None, "policy_unacknowledged": None}
        os.makedirs(project.state, mode=0o700, exist_ok=True)

    def step(self):
        """Run one scan, rewrite the health file and return the seconds to wait before the next."""
        wait = self.project.poll
        try:
            result = self.scanner(self.project, self.published)
        except Exception as error:
            self.failures += 1
            self.reason = reason(error)
            wait = backoff(self.failures)
            if isinstance(error, RateLimited):
                wait = max(FIRST, min(error.wait, RATE_CEILING))
            if isinstance(error, ClockSkew):
                self.down, self.facts["skew"] = True, round(error.skew, 1)
            self.down = self.down or self.failures >= DOWN_AFTER
        else:
            self.failures, self.down, self.reason = 0, False, ""
            self.facts = {"remaining": result.remaining, "skew": round(result.skew, 1),
                          "policy_unacknowledged": result.unacknowledged}
        self.write()
        return wait

    def write(self):
        """Replace `state/health.json` atomically."""
        health = dict(self.facts, project=self.project.name, status="down" if self.down else "up",
                      timestamp=int(self.clock()), failures=self.failures, reason=self.reason)
        path = os.path.join(self.project.state, HEALTH)
        with os.fdopen(os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600), "w") as handle:
            json.dump(health, handle, sort_keys=True)
        os.replace(path + ".tmp", path)

    def run(self, stop):
        """Scan until `stop.is_set()`; `stop.wait(seconds)` is the sleep, so a stop ends it at once."""
        while not stop.is_set():
            stop.wait(self.step())
