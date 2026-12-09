"""turntable_scan.py without a terminal (capture-4): started by systemd, cron @reboot, nohup or with
'< /dev/null', the start button is the only control, so an empty or unreadable stdin must not end
the scanner. Piped commands keep working ("scan\\n" then the end of the input: one scan, then quit),
and so does the keyboard in a terminal.

Run from scripts/scripts:  python -m pytest tests/test_turntable_headless.py -v
"""
import os
os.environ["SCAN_WHITE_CARD"] = "/nonexistent/white_balance.json"  # tests never use the Pi's own calibration
import subprocess
import sys
import time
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

    def test_escape_sequences_do_not_quit_but_a_bare_esc_does(self):
        # r5-23: an arrow key, F-key or PageUp sends ESC plus more characters; they are no command
        import pty
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        stdin = os.fdopen(slave, "r", closefd=False)
        self.addCleanup(stdin.close)
        with mock.patch.object(sys, "stdin", stdin):
            reader = ts.KeyReader()
            self.assertIsNotNone(reader.fd)
            with reader:
                for data, expected in ((b"\x1b[A", None), (b"\x1b[23~", None), (b"\x1b[5~", None),
                                       (b"\x1bOQ", None), (b"x", None), (b"q", "q"), (b"\r", "r"), (b"\x1b", "q")):
                    with self.subTest(keys=data):
                        os.write(master, data)
                        time.sleep(0.05)
                        self.assertEqual(reader.poll(), expected)
                        self.assertIsNone(reader.poll(), "nothing is left over")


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
        def hide_model(self): print("MODEL HIDDEN", flush=True)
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
        self.assertLess(output.index("MODEL HIDDEN"), output.index("SCAN STARTED"),
                        "a scan from the button takes the window back from the 3D model first")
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

    def test_sigterm_and_sighup_shut_down_like_ctrl_c(self):
        # r5-24: systemctl stop (SIGTERM) or a closed SSH session (SIGHUP) must switch the stepper off
        import signal
        idle_button = "type('Idle', (), {'description': 'a stand-in pin', 'poll': lambda s: None, " \
                      "'drop_pending': lambda s: None, 'close': lambda s: None})"
        for sig in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=sig.name):
                child = CHILD.format(tests=os.path.join(SCRIPTS, "tests"), button=idle_button, kept=False)
                with open(os.devnull) as devnull:
                    proc = subprocess.Popen([sys.executable, "-c", child], stdin=devnull, stdout=subprocess.PIPE,
                                            stderr=subprocess.STDOUT, text=True, cwd=SCRIPTS)
                self.addCleanup(proc.kill)
                seen = ""
                while "Put the artifact" not in seen:  # the main loop is running
                    line = proc.stdout.readline()
                    self.assertTrue(line, "the scanner ended before it was ready:\n" + seen[-3000:])
                    seen += line
                proc.send_signal(sig)
                rest, _ = proc.communicate(timeout=30)
                output = seen + rest
                self.assertEqual(proc.returncode, 0, output[-3000:])
                self.assertIn("TABLE OFF", output)
                self.assertIn("Done.", output)

    def test_a_signal_ignored_at_the_start_stays_ignored(self):
        # nohup starts the scanner with SIGHUP ignored: closing the SSH session must not stop it
        import signal
        old = {n: signal.getsignal(n) for n in (signal.SIGHUP, signal.SIGTERM)}
        self.addCleanup(lambda: [signal.signal(n, h) for n, h in old.items()])
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        ts.install_stop_signals()
        self.assertEqual(signal.getsignal(signal.SIGHUP), signal.SIG_IGN)
        self.assertEqual(signal.getsignal(signal.SIGTERM), ts.stop_on_signal)

    def test_a_second_signal_does_not_cut_the_cleanup_short(self):
        # A closed terminal sends SIGHUP twice: the second one landed in the finally block and skipped
        # table.off(). After the first signal both stop signals are ignored.
        import signal
        old = {n: signal.getsignal(n) for n in (signal.SIGHUP, signal.SIGTERM)}
        self.addCleanup(lambda: [signal.signal(n, h) for n, h in old.items()])
        signal.signal(signal.SIGHUP, signal.SIG_DFL)
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        ts.install_stop_signals()
        with self.assertRaises(KeyboardInterrupt):
            ts.stop_on_signal(signal.SIGHUP, None)
        self.assertEqual(signal.getsignal(signal.SIGHUP), signal.SIG_IGN)
        self.assertEqual(signal.getsignal(signal.SIGTERM), signal.SIG_IGN)

    def test_without_a_terminal_a_button_or_a_window_it_says_so_and_stops(self):
        # Nothing could ever start a scan: a clear error and exit code 1 instead of waiting for nothing
        done, output = self.run_child("ts.scan_button.NoButton", timeout=60)
        self.assertEqual(done.returncode, 1, output[-3000:])
        self.assertIn("nothing can start a scan", output, output[-3000:])
        self.assertIn("TABLE OFF", output, "the turntable is switched off on the way out")
        self.assertNotIn("SCAN STARTED", output)


if __name__ == "__main__":
    unittest.main()
