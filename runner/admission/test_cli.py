"""The glue's own specs: dispatch, usage and a refused profile; the loader and the subcommands have their own."""
import contextlib
import io
import tempfile
import unittest
from unittest import mock

from runner.admission import cli


def run(argv, **options):
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        return cli.main(argv, **options), err.getvalue()


class CliTest(unittest.TestCase):
    def test_an_unknown_or_missing_subcommand_is_usage_and_exit_2(self):
        for argv in ([], ["publish"]):
            with self.subTest(argv=argv), mock.patch.object(cli, "load_project") as load:
                self.assertEqual(run(argv), (2, cli.USAGE + "\n"))
                load.assert_not_called()

    def test_a_folder_with_no_profile_is_refused_with_exit_2_and_the_reason_never_a_pass(self):
        with tempfile.TemporaryDirectory() as folder:
            code, err = run(["gate", "--checkpoint", "session"], cwd=folder)
        self.assertEqual((code, err.startswith("admission refused: ")), (2, True))

    def test_each_subcommand_gets_the_loaded_project_and_its_own_arguments(self):
        loaded = ({"v": 1}, "/home", "rules")
        with mock.patch.object(cli, "load_project", return_value=loaded), mock.patch.object(cli.gate, "main", return_value=1) as gate, \
                mock.patch.object(cli.wiring, "main", return_value=0) as packet, mock.patch.object(cli, "preflight_main", return_value=3) as preflight:
            codes = [cli.main([name, "x"], cwd="/repo") for name in ("gate", "packet", "preflight")]
        self.assertEqual(codes, [1, 0, 3])
        gate.assert_called_once_with(["x"], "rules", {"v": 1}, "/home", "/repo")
        packet.assert_called_once_with(["x"], "rules", "/home", "/repo")
        self.assertEqual(preflight.call_args.args[1], cli.Project({"v": 1}, "rules", "/home"))


if __name__ == "__main__":
    unittest.main()
