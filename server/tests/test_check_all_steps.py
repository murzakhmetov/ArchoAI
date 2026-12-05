"""server/check_all.sh must not report PASS for a test suite in which nothing ran (finding tests-1).

The live suites skip themselves when their server, keys, Docker access or AI packages are missing, and
`python -m unittest` then exits 0 ("OK (skipped=N)"). The test runs the step() function and the unittest
step lines of check_all.sh, unchanged, against fake suites in a temporary repository:
  * every test skipped (in setUpClass, or test by test) -> SKIP with the reason;
  * some tests skipped -> PASS, with the number skipped;
  * a failing test -> FAIL; no test found at all -> FAIL (a skip there would hide a broken step).

    python -m pytest server/tests/test_check_all_steps.py -v
"""
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHECK_ALL = ROOT / "server" / "check_all.sh"

SUITES = {
    # every test skipped in setUpClass, as test_crack_api.py without torch
    "test_crack_api.py": """
        import unittest
        class CrackApiTests(unittest.TestCase):
            @classmethod
            def setUpClass(cls):
                raise unittest.SkipTest("AI dependencies missing: No module named 'torch'")
            def test_one(self):
                pass
            def test_two(self):
                pass
        """,
    # every test skipped one by one
    "test_server_api.py": """
        import unittest
        class ApiTests(unittest.TestCase):
            def setUp(self):
                self.skipTest("ArchoAI server not reachable")
            def test_one(self):
                pass
            def test_two(self):
                pass
        """,
    # one test passes, one is skipped
    "test_backup.py": """
        import unittest
        class BackupTests(unittest.TestCase):
            def test_runs(self):
                pass
            def test_needs_rows(self):
                self.skipTest("the server is empty")
        """,
    "test_scan_pipeline.py": """
        import unittest
        class PipelineTests(unittest.TestCase):
            def test_broken(self):
                self.fail("broken")
        """,
}


def check_all_parts():
    """The helper functions (step() and the ones defined right after it) and the step lines that run a
    unittest suite of server/tests."""
    text = CHECK_ALL.read_text()
    functions = re.search(r"^step\(\) \{.*?\n\n", text, re.S | re.M)
    if not functions:
        raise AssertionError("step() not found in server/check_all.sh")
    lines = [line for line in text.splitlines()
             if line.startswith("step ") and re.search(r"server/tests\S*\"? .*(" + "|".join(map(re.escape, SUITES)) + ")", line)]
    if len(lines) != len(SUITES):
        raise AssertionError(f"expected one step line per live suite, found: {lines}")
    return functions.group(0), lines


class CheckAllStepTests(unittest.TestCase):
    def run_steps(self, extra_lines=()):
        functions, lines = check_all_parts()
        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp)
            tests = repo / "server" / "tests"
            tests.mkdir(parents=True)
            for helper in (ROOT / "server" / "tests").glob("*.py"):
                if not helper.name.startswith("test_"):  # e.g. a runner the step lines call
                    shutil.copy(helper, tests / helper.name)
            for name, source in SUITES.items():
                (tests / name).write_text(textwrap.dedent(source))
            (repo / "logs").mkdir()
            script = "\n".join([f'REPO={tmp!r}', f'PY={sys.executable!r}', f'LOGS={str(repo / "logs")!r}',
                                "results=()", "failed=()", functions, *lines, *extra_lines])
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
            done = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=300, env=env)
        self.assertEqual(done.stderr, "")
        return done.stdout

    def status(self, output, name):
        """What check_all.sh printed after the name of a step (the names are padded to 48 columns)."""
        found = [line for line in output.splitlines() if line.startswith(name)]
        self.assertEqual(len(found), 1, output)
        return found[0][48:].strip()

    def test_a_suite_whose_tests_were_all_skipped_is_not_a_pass(self):
        output = self.run_steps()
        crack = self.status(output, "crack detection API")
        self.assertTrue(crack.startswith("SKIP"), output)
        self.assertIn("No module named 'torch'", crack)
        api = self.status(output, "server API")
        self.assertTrue(api.startswith("SKIP"), output)
        self.assertIn("not reachable", api)

    def test_a_partly_skipped_suite_passes_and_says_how_much_was_skipped(self):
        output = self.run_steps()
        self.assertEqual(self.status(output, "backup and restore"), "PASS (1 skipped)", output)

    def test_a_failing_suite_fails(self):
        self.assertEqual(self.status(self.run_steps(), "scanner end to end"), "FAIL")

    def test_a_suite_that_finds_no_test_fails(self):
        _, lines = check_all_parts()
        [crack] = [line for line in lines if "test_crack_api.py" in line]
        line = crack.replace("test_crack_api.py", "test_no_such_suite.py").replace("crack detection API", "missing suite")
        self.assertEqual(self.status(self.run_steps([line]), "missing suite"), "FAIL")


if __name__ == "__main__":
    unittest.main()
