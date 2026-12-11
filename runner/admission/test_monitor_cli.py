"""Specs for the monitor's command line (`--watch HEAD [--shadow]`): off without logins, and the live and shadow watches."""
import io
import os
import re
import tempfile
import unittest
from contextlib import redirect_stderr
from types import SimpleNamespace

from runner.admission import monitor

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HEAD, LOGIN, CONTEXT = '3' * 40, 'example-admission[bot]', 'software-factory/merge-admission'


def project(logins):
    """A folder holding this repository's profile with `admission_bot_logins` set to `logins` (no line when falsy), so
    the specs do not depend on whether this repository itself has a publisher."""
    with open(os.path.join(ROOT, 'factory.toml'), encoding='utf-8') as handle:
        text = handle.read()
    text = re.sub(r'^admission_bot_logins = .*\n', '', text, flags=re.M)
    if logins:
        text = re.sub(r'^(admission_context = .*)$', lambda m: m.group(1) + '\nadmission_bot_logins = ' + repr(logins).replace("'", '"'),
                      text, count=1, flags=re.M)
    folder = tempfile.mkdtemp()
    with open(os.path.join(folder, 'factory.toml'), 'w', encoding='utf-8') as handle:
        handle.write(text)
    return folder


class Reader:
    """Answers every status read with `statuses`, and keeps the repository and token it was built with."""
    def __init__(self, statuses):
        self.statuses, self.seen = statuses, []

    def __call__(self, repository, token):
        self.seen.append((repository, token))
        return SimpleNamespace(request=lambda method, path: self.statuses)


def run(folder, statuses, *argv, **options):
    out, reader = io.StringIO(), Reader(statuses)
    with redirect_stderr(io.StringIO()) as err:
        code = monitor.main(['--watch', HEAD, *argv], cwd=folder, env={'GITHUB_TOKEN': 't'}, out=out, reader=reader,
                            timeout=0, **options)
    return code, out.getvalue(), err.getvalue(), reader


def status(context=CONTEXT, login=LOGIN):
    return {'context': context, 'state': 'success', 'description': 'ok', 'creator': {'login': login}}


class MonitorCommand(unittest.TestCase):
    def test_off_without_logins_it_exits_zero_with_a_notice_and_reads_nothing(self):
        code, out, _, reader = run(project(None), [])
        self.assertEqual((code, 'no admission publisher' in out, reader.seen), (0, True, []))

    def test_with_logins_silence_fails_at_the_deadline(self):
        code, _, err, _ = run(project([LOGIN]), [])
        self.assertEqual((code, 'not reported' in err), (1, True))

    def test_with_logins_a_trusted_status_passes_and_the_reader_gets_the_token(self):
        code, out, _, reader = run(project([LOGIN]), [status()])
        self.assertEqual((code, 'has reported' in out, reader.seen), (0, True, [('baphled/software-factory', 't')]))

    def test_a_wrong_creator_fails(self):
        code, _, err, _ = run(project([LOGIN]), [status(login='other')])
        self.assertEqual((code, 'wrong publisher' in err), (1, True))

    def test_a_trusted_status_on_the_live_or_the_shadow_context_passes_with_or_without_the_shadow_flag(self):
        for context in (CONTEXT, CONTEXT + '-shadow'):
            for argv in ((), ('--shadow',)):
                with self.subTest(context=context, argv=argv):
                    self.assertEqual(run(project([LOGIN]), [status(context)], *argv)[0], 0)

    def test_a_shadow_status_from_another_creator_still_fails(self):
        self.assertEqual(run(project([LOGIN]), [status(CONTEXT + '-shadow', 'other')])[0], 1)

    def test_profile_reads_the_given_file_instead_of_the_working_directory_s(self):
        elsewhere, empty = project([LOGIN]), project(None)
        code, out, _, _ = run(empty, [status()], '--profile', os.path.join(elsewhere, 'factory.toml'))
        self.assertEqual((code, 'has reported' in out), (0, True))

    def test_a_missing_profile_file_fails(self):
        self.assertEqual(run(project(None), [], '--profile', '/nonexistent/factory.toml')[0], 1)

    def test_a_missing_head_is_a_usage_error(self):
        with redirect_stderr(io.StringIO()):
            self.assertEqual(monitor.main([], cwd=project(None)), 2)


if __name__ == '__main__':
    unittest.main()
