"""The supervisor: projects.toml, the heartbeat kill with token revoke and restart, SIGTERM to every worker, isolation.
Real child processes run the real `serve`/`run_worker` with a scanner that holds a fake token (a marker file) and hangs."""
import os
import subprocess
import sys
import threading
import time
import unittest

from runner.admission.metadata import AdmissionError
from runner.admission.service.fakes import project, scratch
from runner.admission.supervisor import ROOT, Entry, Terminated, serve, Supervisor, heartbeat_path, load_projects, main, touch
from runner.admission.worker import Worker


def child(home, name, hang=True):
    """The body of a test worker process: mint a fake token, hang, revoke in `finally` (as `scan.process` does)."""
    from runner.admission.supervisor import run_worker
    folder = os.path.join(home, "projects", name)

    def scanner(_project, _published):
        with open(os.path.join(home, name + ".log"), "a") as log:
            log.write("minted\n")
        try:
            time.sleep(60)
        finally:
            with open(os.path.join(home, name + ".log"), "a") as log:
                log.write("revoked\n")
    sys.exit(run_worker(Worker(project(folder, name), scanner), threading.Event()))


def entry(name, mode="live"):
    return Entry(name, "example/project", 7, "next", mode, 15)


class Proc:
    """A stand-in child: records the signals it gets and exits when told to (or never, with `stubborn`)."""
    def __init__(self, stubborn=False):
        self.signals, self.stubborn, self.code = [], stubborn, None

    def poll(self):
        return self.code

    def terminate(self):
        self.signals.append("term")
        self.code = None if self.stubborn else 0

    def kill(self):
        self.signals.append("kill")
        self.code = -9


class Table(unittest.TestCase):
    def setUp(self):
        self.home = scratch(self)

    def write(self, text):
        with open(os.path.join(self.home, "projects.toml"), "w") as handle:
            handle.write(text)

    def test_a_shadow_project_polls_at_sixty_and_a_live_one_at_fifteen_seconds(self):
        self.write('[[project]]\nname="a"\nrepository="o/a"\nrepository_id=1\nbranch="next"\nmode="shadow"\n'
                   '[[project]]\nname="b"\nrepository="o/b"\nrepository_id=2\nbranch="next"\nmode="live"\n')
        self.assertEqual([e.poll for e in load_projects(self.home)], [60, 15])

    def test_a_repeated_name_a_bad_mode_and_a_missing_file_are_refused(self):
        row = '[[project]]\nname="a"\nrepository="o/a"\nrepository_id=1\nbranch="next"\nmode="%s"\n'
        for text in (row % "live" + row % "live", row % "on"):
            self.write(text)
            with self.assertRaises(AdmissionError):
                load_projects(self.home)
        os.remove(os.path.join(self.home, "projects.toml"))
        with self.assertRaises(AdmissionError):
            load_projects(self.home)

    def test_a_bad_branch_or_project_name_is_refused(self):
        row = '[[project]]\nname="%s"\nrepository="o/a"\nrepository_id=1\nbranch="%s"\nmode="live"\n'
        for name, branch in (("a", "x..y"), ("a", ""), ("a", "-rf"), ("A", "next"), ("a b", "next"), ("-a", "next")):
            self.write(row % (name, branch))
            with self.assertRaises(AdmissionError, msg=(name, branch)):
                load_projects(self.home)

    def test_a_good_branch_with_a_slash_is_accepted(self):
        self.write('[[project]]\nname="a"\nrepository="o/a"\nrepository_id=1\nbranch="release/1.x"\nmode="live"\n')
        self.assertEqual(load_projects(self.home)[0].branch, "release/1.x")

    def test_terminated_is_not_an_exception_so_a_scan_cannot_swallow_it(self):
        self.assertFalse(issubclass(Terminated, Exception))

    def test_the_heartbeat_is_touched_before_the_first_scan(self):
        class Stub:
            project = type("P", (), {"state": self.home})()

            def step(stub):
                seen.append(os.path.exists(os.path.join(self.home, "heartbeat")))
                stop.set()
                return 0
        seen, stop = [], threading.Event()
        serve(Stub(), stop)
        self.assertEqual(seen, [True])

    def test_a_worker_for_an_unknown_project_exits_two(self):
        self.write("")
        self.assertEqual(main(["worker", "--home", self.home, "--project", "nope"]), 2)


class Beat(unittest.TestCase):
    """Fake children and clocks: who is signalled, and when."""
    def setUp(self):
        self.home, self.now, self.procs = scratch(self), [1000.0], {}
        for name in ("hung", "fine"):
            os.makedirs(os.path.dirname(heartbeat_path(self.home, name)))
            touch(heartbeat_path(self.home, name))
            self.beat(name)

    def spawn(self, e):
        self.procs.setdefault(e.name, []).append(Proc(stubborn=e.name == "hung"))
        return self.procs[e.name][-1]

    def boss(self):
        return Supervisor(self.home, [entry("hung"), entry("fine"), entry("idle", "off")], self.spawn,
                          wall=lambda: self.now[0], mono=lambda: self.now[0], silence=300, grace=10, restart=5)

    def beat(self, name):
        os.utime(heartbeat_path(self.home, name), (self.now[0], self.now[0]))

    def test_a_project_that_is_off_is_not_started(self):
        boss = self.boss()
        boss.tick()
        self.assertEqual(sorted(self.procs), ["fine", "hung"])

    def test_a_hung_project_is_signalled_alone_and_the_healthy_one_is_left_running(self):
        boss = self.boss()
        for _ in range(40):
            self.now[0] += 10
            self.beat("fine")
            boss.tick()
        self.assertEqual((self.procs["hung"][0].signals, self.procs["fine"][0].signals), (["term", "kill"], []))

    def test_a_killed_worker_is_started_again_after_the_restart_delay_and_not_before(self):
        boss = self.boss()
        boss.tick()
        self.procs["fine"][0].code = 1
        boss.tick()
        self.now[0] += 4
        boss.tick()
        before = len(self.procs["fine"])
        self.now[0] += 2
        boss.tick()
        self.assertEqual((before, len(self.procs["fine"])), (1, 2))

    def test_stop_signals_every_live_worker_and_starts_none_again(self):
        boss = self.boss()
        boss.tick()
        boss.stop()
        self.now[0] += 20
        boss.tick()
        self.assertEqual((self.procs["fine"][0].signals, len(self.procs["fine"])), (["term"], 1))


class Real(unittest.TestCase):
    """Real child processes running the real worker loop."""
    def setUp(self):
        self.home = scratch(self)
        self.procs = []
        self.addCleanup(lambda: [p.kill() for p in self.procs])

    def spawn(self, e):
        code = "from runner.admission.service.test_supervisor import child; child(%r, %r)" % (self.home, e.name)
        self.procs.append(subprocess.Popen([sys.executable, "-B", "-c", code], cwd=ROOT))
        return self.procs[-1]

    def log(self, name):
        try:
            with open(os.path.join(self.home, name + ".log")) as handle:
                return handle.read().split()
        except OSError:
            return []

    def until(self, boss, done):
        end = time.monotonic() + 30
        while not done() and time.monotonic() < end:
            boss.tick()
            time.sleep(0.1)
        self.assertTrue(done())

    def test_a_worker_silent_past_the_limit_has_its_token_revoked_and_is_restarted(self):
        boss = Supervisor(self.home, [entry("one")], self.spawn, silence=4, grace=10, restart=0.2)
        self.until(boss, lambda: self.log("one").count("minted") >= 2)
        self.assertEqual(self.log("one")[:3], ["minted", "revoked", "minted"])
        boss.stop()
        self.until(boss, lambda: not boss.running())

    def test_sigterm_to_the_supervisor_reaches_every_worker_which_revokes_its_token(self):
        boss = Supervisor(self.home, [entry("one"), entry("two")], self.spawn)
        self.until(boss, lambda: self.log("one") and self.log("two"))
        boss.stop()
        self.until(boss, lambda: not boss.running())
        self.assertEqual((self.log("one"), self.log("two")), (["minted", "revoked"], ["minted", "revoked"]))
