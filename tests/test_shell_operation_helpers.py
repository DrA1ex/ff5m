"""Exercise the actual shell operation helpers, not their source layout."""

from pathlib import Path
import subprocess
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
