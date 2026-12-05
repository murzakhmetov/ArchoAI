"""Runs one unittest suite for server/check_all.sh and tells "passed" apart from "nothing ran".

    python3 server/tests/run_suite.py <start directory> <file pattern>

Like `python -m unittest discover -s <dir> -p <pattern> -v`, with these exit codes:
  0   at least one test passed and none failed; the last line says how many were skipped;
  77  every test was skipped (check_all.sh shows SKIP and the last line: the reason);
  1   a test failed or could not be loaded, or the pattern found no test at all.

The live suites skip themselves when their server, keys, Docker access or AI packages are missing,
and `python -m unittest` then exits 0, which check_all.sh used to show as PASS.
"""
import sys
import unittest


class CountingResult(unittest.TextTestResult):
    passed = 0

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed += 1


def main(argv):
    if len(argv) != 3:
        print("usage: run_suite.py <start directory> <file pattern>")
        return 2
    suite = unittest.defaultTestLoader.discover(argv[1], pattern=argv[2])
    result = unittest.TextTestRunner(verbosity=2, resultclass=CountingResult).run(suite)
    sys.stderr.flush()
    reasons = list(dict.fromkeys(reason for _, reason in result.skipped))
    if not result.wasSuccessful():
        return 1
    if result.passed == 0 and not reasons:
        print(f"no test found for {argv[2]} in {argv[1]}", flush=True)
        return 1
    if result.passed == 0:
        print(f"every test skipped: {reasons[0]}", flush=True)
        return 77
    print(f"{result.passed} passed" + (f", {len(result.skipped)} skipped ({reasons[0]})" if reasons else ""), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
