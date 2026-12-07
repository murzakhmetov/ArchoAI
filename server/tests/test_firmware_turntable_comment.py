"""turntable/turntable.ino: the header comment about the quiet profile agrees with the code (finding r5-27).

An old paragraph said 12 rpm with a 0.4 s linear ramp was the quietest and the S-curve louder at every
speed. The code, README.md and the website use the later measurement (2026-11-28): S-curve, 22 rpm,
0.3 s ramp. The test checks that the contradicting paragraph is gone and that the defaults it names are
the ones in the code.

    python3 -m pytest server/tests/test_firmware_turntable_comment.py -v
"""
import pathlib
import re
import unittest

SOURCE = (pathlib.Path(__file__).resolve().parents[2] / "turntable" / "turntable.ino").read_text(encoding="utf-8")


class TurntableComment(unittest.TestCase):

    def test_no_comment_claims_that_12_rpm_linear_is_quietest(self):
        comments = "\n".join(line for line in SOURCE.splitlines() if line.lstrip().startswith("//"))
        self.assertNotIn("12 rpm with a 0.4 s", comments)
        self.assertNotIn("S-curve is louder at every speed", comments)

    def test_the_documented_default_is_the_default_in_the_code(self):
        self.assertIn("S-curve at 22 rpm with a", SOURCE)
        self.assertIn("0.3 s ramp", SOURCE)
        self.assertRegex(SOURCE, r"(?m)^float rpm = 22\.0;")
        self.assertRegex(SOURCE, r"(?m)^float rampSeconds = 0\.3;")
        self.assertRegex(SOURCE, r"(?m)^bool sCurve = true;")

    def test_the_microstepping_note_is_kept(self):
        self.assertTrue(re.search(r"Microstepping jumpers \(then STEPS 3200 / 6400\) make it silent", SOURCE))


if __name__ == "__main__":
    unittest.main()
