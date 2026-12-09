"""sd_notify in the standard library: datagrams to `$NOTIFY_SOCKET` (a path, or an abstract name starting `@`).

Every call is a no-op when the variable is unset, and a send that fails is ignored: the supervisor must not die of
a missing or full notify socket. `watchdog()` sends at most once per half of `$WATCHDOG_USEC`, so calling it on every
loop pass is cheap.
"""
import os
import socket
import time


class Notifier:
    def __init__(self, env=None, monotonic=time.monotonic):
        env = os.environ if env is None else env
        self.address, self.monotonic, self.last = env.get("NOTIFY_SOCKET") or None, monotonic, None
        try:
            self.every = int(env.get("WATCHDOG_USEC", "")) / 2e6
        except ValueError:
            self.every = 0.0

    def send(self, text):
        if not self.address:
            return
        address = "\0" + self.address[1:] if self.address.startswith("@") else self.address
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
                sock.sendto(text.encode(), address)
        except OSError:
            pass

    def ready(self):
        self.send("READY=1")

    def stopping(self):
        self.send("STOPPING=1")

    def watchdog(self):
        """WATCHDOG=1 unless `WATCHDOG_USEC` is unset or less than half of it has passed since the last one."""
        now = self.monotonic()
        if self.every > 0 and (self.last is None or now - self.last >= self.every):
            self.last = now
            self.send("WATCHDOG=1")
