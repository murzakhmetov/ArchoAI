"""turntable_scan.py without a terminal (capture-4): started by systemd, cron @reboot, nohup or with
'< /dev/null', the start button is the only control, so an empty or unreadable stdin must not end
the scanner. Piped commands keep working ("scan\\n" then the end of the input: one scan, then quit),
and so does the keyboard in a terminal.

Run from scripts/scripts:  python -m pytest tests/test_turntable_headless.py -v
"""
import os
import subprocess
import sys
import textwrap
import unittest
from unittest import mock

from test_turntable_scan import load_turntable_scan, serial

ts = load_turntable_scan() if serial is not None else None
SCRIPTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def pipe_with(text):
    """A file object reading a pipe that holds text and then ends (the writer has closed it)."""
    read_fd, write_fd = os.pipe()
    os.write(write_fd, text.encode())
    os.close(write_fd)
    return open(read_fd, "r", encoding="utf-8")


@unittest.skipIf(ts is None, "pyserial is not installed")
class KeyReaderTests(unittest.TestCase):

    def polls(self, stdin, count=3):
        with mock.patch.object(sys, "stdin", stdin):
            reader = ts.KeyReader()
            return [reader.poll() for _ in range(count)]

    def test_an_empty_input_means_no_keyboard_not_quit(self):
        # systemd and cron give an empty stdin (/dev/null): only the start button scans
        with open(os.devnull, encoding="utf-8") as devnull:
            self.assertEqual(self.polls(devnull), [None, None, None])
        stdin = pipe_with("")
        self.addCleanup(stdin.close)
        self.assertEqual(self.polls(stdin), [None, None, None])

    def test_an_unreadable_or_missing_input_means_no_keyboard(self):
        # nohup: stdin is /dev/null opened for writing only, every read fails
        unreadable = open(os.open(os.devnull, os.O_WRONLY), "r", encoding="utf-8")
        self.addCleanup(unreadable.close)
        self.assertEqual(self.polls(unreadable), [None, None, None])
        self.assertEqual(self.polls(None), [None, None, None])  # started with stdin closed

    def test_piped_commands_still_work(self):
        # server/tests/test_scan_pipeline.py: "scan\n" starts one scan, the end of the input quits
        for text, expected in (("scan\n", ["r", "q"]), ("q\n", ["q"]), ("\n", ["r", "q"]), ("x\nq\n", ["r", "q"])):
            with self.subTest(text=text):
                stdin = pipe_with(text)
                self.addCleanup(stdin.close)
                self.assertEqual(self.polls(stdin, len(expected)), expected)

    def test_an_open_pipe_without_input_waits(self):
        read_fd, write_fd = os.pipe()
        self.addCleanup(os.close, write_fd)
        stdin = open(read_fd, "r", encoding="utf-8")
        self.addCleanup(stdin.close)
        self.assertEqual(self.polls(stdin), [None, None, None])


# The scanner's main() in a child process whose stdin is /dev/null, as under systemd. The turntable,
# the camera, the window and the scan itself are stand-ins; the button ({button}) is FakeButton, which
# presses once at its 3rd poll and "quits" (only this stand-in can) at its 6th, so the test ends, or
# the real NoButton (no button: lgpio missing, pin busy or SCAN_BUTTON_GPIO=off). With kept=True the
# outbox holds a scan that no server took; starting a process and sending in the scanner process
# only print what they would do.
CHILD = textwrap.dedent("""
    import os, sys, tempfile, time, types
    sys.path.insert(0, {tests!r})
    from test_turntable_scan import load_turntable_scan
    ts = load_turntable_scan()

    class FakeTable:
        port, hello = "/dev/fake", "ARCHOAI-TURNTABLE 1 steps=200"
        def __enter__(self): return self
        def __exit__(self, *exc): pass
        def off(self): print("TABLE OFF", flush=True)

    class FakeCamera:
        def release(self): pass

    class FakeView:
        window_open = False
        def __init__(self, *args, **kwargs): pass
        def update(self): time.sleep(0.01)
        def poll_key(self): return None
        def set_status(self, text): pass
        def drop_keys(self): pass
        def close(self): pass

    class FakeButton:
        description = "a stand-in pin"
        polls = 0
        def poll(self):
            FakeButton.polls += 1
            return {{3: "r"}}.get(FakeButton.polls, "q" if FakeButton.polls >= 6 else None)
        def drop_pending(self): pass
        def close(self): pass

    ts.Turntable = FakeTable
    ts.open_camera = FakeCamera
    ts.CameraView = FakeView
    ts.preview_wanted = lambda: False
    ts.scan_button.open_button = {button}
    ts.run_scan = lambda table, view, camera=None: print("SCAN STARTED", flush=True)
    outbox = tempfile.TemporaryDirectory()  # an empty outbox: nothing to send at the start
    ts.OUTBOX_DIR = outbox.name
    if {kept}:
        os.makedirs(os.path.join(outbox.name, "20261205_101010_abcdef"))
        with open(os.path.join(outbox.name, "20261205_101010_abcdef", "scan.json"), "w") as f:
            f.write("{{}}")

    def popen(args, **kwargs):
        print("SENDER STARTED:", os.path.basename(args[1]), args[2], args[0] == sys.executable, flush=True)

    ts.subprocess = types.SimpleNamespace(Popen=popen, DEVNULL=-3)
    ts.send_outbox = lambda: print("SENT IN THE SCANNER PROCESS", flush=True) or 0
    try:
        ts.main()
    except RuntimeError as exc:  # as at the end of turntable_scan.py
        print(f"Error: {{exc}}", flush=True)
        sys.exit(1)
    print(f"button polled {{FakeButton.polls}} times", flush=True)
""")


@unittest.skipIf(ts is None, "pyserial is not installed")
class HeadlessStartTests(unittest.TestCase):

    def run_child(self, button, timeout=120, kept=False):
        child = CHILD.format(tests=os.path.join(SCRIPTS, "tests"), button=button, kept=kept)
        with open(os.devnull) as devnull:
            done = subprocess.run([sys.executable, "-c", child], stdin=devnull, capture_output=True, text=True,
                                  cwd=SCRIPTS, timeout=timeout)
        return done, done.stdout + done.stderr

    def test_started_without_a_terminal_the_button_scans(self):
        done, output = self.run_child("FakeButton")
        self.assertEqual(done.returncode, 0, output[-3000:])
        self.assertIn("SCAN STARTED", output, "the start button must work without a terminal:\n" + output[-3000:])
        self.assertIn("button polled 6 times", output, output[-3000:])
        self.assertIn("TABLE OFF", output)
        self.assertNotIn("SENDER STARTED", output, "an empty outbox starts no process")

    def test_kept_scans_are_sent_by_a_separate_process(self):
        # The live tests run the scanner in server/tests/scan_harness.py, which reports every artifact row
        # the scanner process writes, and then delete those rows. Kept scans are real: they must not be
        # sent from the scanner process.
        done, output = self.run_child("FakeButton", kept=True)
        self.assertEqual(done.returncode, 0, output[-3000:])
        self.assertIn("SENDER STARTED: turntable_scan.py --send-outbox True", output, output[-3000:])
        self.assertNotIn("SENT IN THE SCANNER PROCESS", output)
        self.assertIn("SCAN STARTED", output, "the scanner is ready at once")

    def test_without_a_terminal_a_button_or_a_window_it_says_so_and_stops(self):
        # Nothing could ever start a scan: a clear error and exit code 1 instead of waiting for nothing
        done, output = self.run_child("ts.scan_button.NoButton", timeout=60)
        self.assertEqual(done.returncode, 1, output[-3000:])
        self.assertIn("nothing can start a scan", output, output[-3000:])
        self.assertIn("TABLE OFF", output, "the turntable is switched off on the way out")
        self.assertNotIn("SCAN STARTED", output)


if __name__ == "__main__":
    unittest.main()
