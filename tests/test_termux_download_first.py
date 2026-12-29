"""Termux runner safety and batch-limit regression tests."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "termux_download_first.sh"


class TermuxDownloadFirstTests(unittest.TestCase):
    def test_termux_shell_entrypoints_have_valid_bash_syntax(self):
        for script in (RUNNER, ROOT / "termux_install.sh"):
            with self.subTest(script=script.name):
                completed = subprocess.run(
                    ["bash", "-n", str(script)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_runner_rejects_batch_limit_above_ten_before_accessing_media(self):
        with tempfile.TemporaryDirectory() as directory:
            env = os.environ.copy()
            env["HOME"] = directory
            env["PREFIX"] = str(Path(directory) / "prefix")
            completed = subprocess.run(
                ["bash", str(RUNNER), "--limit", "11"],
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            self.assertEqual(completed.returncode, 2)
            self.assertIn("--limit may not exceed 10 episodes per batch",
                          completed.stdout + completed.stderr)
            self.assertFalse((Path(directory) / "podcast").exists())

    def test_runner_routes_confirmation_to_terminal_when_script_is_piped(self):
        content = RUNNER.read_text(encoding="utf-8")
        self.assertIn(" < /dev/tty", content)
        self.assertIn("interactive terminal unavailable", content)


if __name__ == "__main__":
    unittest.main()
