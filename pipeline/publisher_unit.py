#!/usr/bin/env python3
"""publisher_unit.py: the text of the publisher's systemd user unit, rendered for one service home and one release.

The unit is `software-factory-publisher.service` (the old status unit keeps running until the cut-over). It runs the
supervisor from the checked release copy with that release's venv, notifies systemd (Type=notify, NotifyAccess=main; the supervisor's sd_notify is job 8b) and is restarted
on failure or a missed 120 s watchdog. The sandbox: no new privileges, a private /tmp, a read-only file system except the
service home, and a home folder that is an empty tmpfs with only the service home bound in (so the worker cannot read
the owner's other files). UMask 0077 keeps every file it makes owner-only. Standard library only; installing the text
is publisher_install.py's job.
"""
import re

NAME = 'software-factory-publisher.service'
COMMIT_ID = re.compile(r'[0-9a-f]{40}')
SAFE = re.compile(r'/[A-Za-z0-9_./+-]+')

TEXT = """[Unit]
Description=Software factory publisher (merge admission for every listed project)
After=network-online.target
Wants=network-online.target

[Service]
Type=notify
NotifyAccess=main
WorkingDirectory={home}/releases/{commit}
ExecStart={home}/venv/{commit}/bin/python -B -m runner.admission.supervisor --home {home}
Restart=always
RestartSec=5
WatchdogSec=120
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ReadWritePaths={home}
ProtectHome=tmpfs
BindPaths={home}
UMask=0077

[Install]
WantedBy=default.target
"""


def render(home, commit):
    """The unit for `home` (an absolute path of plain characters: it is written into the file) and a 40-hex `commit`."""
    if not SAFE.fullmatch(home) or '..' in home.split('/'):
        raise ValueError('the service home must be an absolute path of plain characters: %r' % home)
    if not COMMIT_ID.fullmatch(commit):
        raise ValueError('the release must be named by a 40-hex commit')
    return TEXT.format(home=home, commit=commit)
