"""Exercise the actual shell operation helpers, not their source layout."""

from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest

COMMON = Path(__file__).resolve().parents[1] / ".shell" / "common.sh"


class ShellOperationHelpersTest(unittest.TestCase):
    def run_shell(self, script, errexit=False):
        command = ["bash"]
        if errexit:
            command.append("-e")
        command.extend(["-c", 'source "$1"\n' + script, "helper-test", str(COMMON)])
        return subprocess.run(command, capture_output=True, text=True, timeout=10)

    def test_required_stops_after_nested_failure(self):
        for errexit in (False, True):
            with self.subTest(errexit=errexit):
                result = self.run_shell("""
                    fail() { return 17; }
                    stage() {
                        fail
                        printf '1\\n'
                    }
                    required stage
                    printf '2\\n'
                """, errexit=errexit)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertRegex(result.stderr, r"\b17\b")

    def test_optional_failure_returns_success_and_continues(self):
        for errexit in (False, True):
            with self.subTest(errexit=errexit):
                result = self.run_shell("""
                    fail() { return 17; }
                    optional fail
                    printf '%s\\n' "$?"
                    printf '2\\n'
                """, errexit=errexit)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.splitlines(), ["0", "2"])
                self.assertRegex(result.stderr, r"\b17\b")

    def test_success_preserves_arguments_and_continues(self):
        for helper in ("required", "optional"):
            with self.subTest(helper=helper):
                result = self.run_shell(f"""
                    stage() {{ printf '%s\\n' "$#:$1:$2"; }}
                    {helper} stage 'two words' ''
                    printf '%s\\n' "$?"
                """, errexit=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.splitlines(), ["2:two words:", "0"])
                self.assertEqual(result.stderr, "")

    def test_logger_exit_does_not_interrupt_producer(self):
        for logger_body, expected_status in (
                ("exit 17", 17), ("read -r line; exit 23", 23), ("exit 0", 0)):
            with self.subTest(logger=logger_body), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                logger = root / "logged"
                logger.write_text("#!/bin/sh\n" + logger_body + "\n")
                logger.chmod(0o755)
                result = self.run_shell(f"""
                    BINS={shlex.quote(directory)}
                    VAR_PATH="$BINS/missing.cfg"
                    stage() {{
                        echo begin
                        printf '%262144s\\n' x
                        echo end
                        touch "$BINS/completed"
                        return 37
                    }}
                    stage | logged "$BINS/output.log" --no-print
                    statuses=("${{PIPESTATUS[@]}}")
                    printf '%s:%s\\n' "${{statuses[0]}}" "${{statuses[1]}}"
                """, errexit=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), "37:0")
                self.assertTrue((root / "completed").exists())
                if expected_status:
                    self.assertRegex(result.stderr, rf"\b{expected_status}\b")
                    output = (root / "output.log").read_text()
                    self.assertRegex(output.splitlines()[0], rf"\b{expected_status}\b")
                    self.assertTrue(output.endswith("end\n"))

    def test_logger_and_fallback_write_failure_do_not_interrupt_producer(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            logger = root / "logged"
            logger.write_text("#!/bin/sh\nexit 17\n")
            logger.chmod(0o755)
            result = self.run_shell(f"""
                BINS={shlex.quote(directory)}
                VAR_PATH="$BINS/missing.cfg"
                stage() {{
                    printf '%262144s\\n' x
                    touch "$BINS/completed"
                }}
                stage | logged "$BINS/missing/output.log" --no-print
                statuses=("${{PIPESTATUS[@]}}")
                printf '%s:%s\\n' "${{statuses[0]}}" "${{statuses[1]}}"
            """, errexit=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "0:0")
            self.assertTrue((root / "completed").exists())

    def test_required_does_not_publish_stage_variables(self):
        result = self.run_shell("""
            value=1
            stage() { value=2; }
            required stage
            printf '%s\\n' "$value"
        """)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "1")


if __name__ == "__main__":
    unittest.main()
