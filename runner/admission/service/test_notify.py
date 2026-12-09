"""sd_notify: datagrams on a temp socket (path and abstract), the watchdog rate limit, and the supervise loop."""
import os
import socket
import tempfile
import threading
import unittest
from unittest import mock

from runner.admission.notify import Notifier
from runner.admission.supervisor import supervise


class Listening(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(os.rmdir, self.folder)
        self.path = os.path.join(self.folder, "n.sock")
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.addCleanup(os.remove, self.path)
        self.addCleanup(self.sock.close)
        self.sock.bind(self.path)
        self.sock.setblocking(False)
        self.now = [100.0]

    def notifier(self, usec="120000000", path=None):
        env = {"NOTIFY_SOCKET": path or self.path}
        if usec:
            env["WATCHDOG_USEC"] = usec
        return Notifier(env, lambda: self.now[0])

    def got(self):
        out = []
        while True:
            try:
                out.append(self.sock.recv(64).decode())
            except BlockingIOError:
                return out


class Messages(Listening):
    def test_ready_is_sent_to_the_socket(self):
        self.notifier().ready()
        self.assertEqual(self.got(), ["READY=1"])

    def test_stopping_is_sent_to_the_socket(self):
        self.notifier().stopping()
        self.assertEqual(self.got(), ["STOPPING=1"])

    def test_an_abstract_address_is_supported(self):
        abstract = "\0factory-notify-test-%d" % os.getpid()
        self.sock.close()
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.sock.bind(abstract)
        self.addCleanup(self.sock.close)
        self.sock.setblocking(False)
        self.notifier(path="@" + abstract[1:]).ready()
        self.assertEqual(self.got(), ["READY=1"])

    def test_nothing_is_sent_and_nothing_fails_without_a_notify_socket(self):
        with mock.patch("socket.socket") as made:
            quiet = Notifier({}, lambda: 0)
            quiet.ready()
            quiet.watchdog()
            quiet.stopping()
        self.assertEqual(made.call_count, 0)

    def test_a_dead_socket_is_ignored(self):
        self.notifier(path=os.path.join(self.folder, "gone.sock")).ready()
        self.assertEqual(self.got(), [])


class Watchdog(Listening):
    def test_it_is_sent_at_most_every_half_of_the_interval(self):
        n = self.notifier()
        for step in (0, 30, 59, 60, 61, 120):
            self.now[0] = 100.0 + step
            n.watchdog()
        self.assertEqual(self.got(), ["WATCHDOG=1"] * 3)

    def test_it_is_not_sent_without_watchdog_usec(self):
        self.notifier(usec=None).watchdog()
        self.assertEqual(self.got(), [])


class Boss:
    """A supervisor stand-in: its workers appear on the second tick; it is told to stop on the fourth."""
    def __init__(self, stop):
        self.stop, self.ticks, self.children = stop, 0, {"a": {"proc": None}, "b": {"proc": None}}

    def tick(self):
        self.ticks += 1
        if self.ticks == 2:
            for child in self.children.values():
                child["proc"] = object()
        if self.ticks == 4:
            self.stop.set()
            for child in self.children.values():
                child["proc"] = None

    def running(self):
        return any(child["proc"] for child in self.children.values())


class SlowBoss(Boss):
    """Told to stop on tick 4 (announcing STOPPING like the signal handler), its workers last one more tick."""
    def __init__(self, stop, notifier):
        super().__init__(stop)
        self.notifier = notifier

    def tick(self):
        self.ticks += 1
        if self.ticks == 2:
            for child in self.children.values():
                child["proc"] = object()
        if self.ticks == 4:
            self.stop.set()
            self.notifier.stopping()
        if self.ticks == 5:
            for child in self.children.values():
                child["proc"] = None


class Loop(Listening):
    def run_loop(self, step=40, slow=False):
        stop = threading.Event()
        stop.wait = lambda _seconds: self.now.__setitem__(0, self.now[0] + step)
        notifier = self.notifier()
        supervise(SlowBoss(stop, notifier) if slow else Boss(stop), stop, notifier)
        return self.got()

    def test_no_watchdog_is_sent_after_stopping_even_when_workers_outlive_the_stop(self):
        sent = self.run_loop(step=60, slow=True)
        self.assertEqual(sent[sent.index("STOPPING=1"):], ["STOPPING=1"])

    def test_ready_comes_once_after_every_worker_has_started_then_the_watchdog_only_while_running(self):
        self.assertEqual(self.run_loop(), ["WATCHDOG=1", "READY=1", "WATCHDOG=1"])
