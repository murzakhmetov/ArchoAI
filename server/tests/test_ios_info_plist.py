"""The iOS app declares a usage description for every privacy-sensitive feature its code uses.

iOS ends the app at once when it opens the camera, the photo library, the microphone or the location
without the matching NS...UsageDescription key in archoai_app/ios/Runner/Info.plist, and App Store
review refuses the build. The keys come from what the Dart code in archoai_app/lib calls (image_picker,
geolocator), so a new use without its key fails here. The plist must also be valid XML (plistlib).

    python3 -m pytest server/tests/test_ios_info_plist.py -v
"""
import pathlib
import plistlib
import re
import unittest

APP = pathlib.Path(__file__).resolve().parents[2] / "archoai_app"
PLIST = APP / "ios" / "Runner" / "Info.plist"

# (key, what in lib/ needs it, why)
RULES = [
    ("NSCameraUsageDescription", r"ImageSource\.camera", "image_picker takes a photo with the camera"),
    ("NSPhotoLibraryUsageDescription", r"ImageSource\.gallery|pickMultiImage|pickMedia",
     "image_picker reads the photo library (asked for unless requestFullMetadata is false; App Store review requires the key)"),
    ("NSMicrophoneUsageDescription", r"pickVideo", "image_picker records video with sound"),
    ("NSLocationWhenInUseUsageDescription", r"Geolocator\.", "geolocator reads the phone's position"),
]


class InfoPlist(unittest.TestCase):
    def test_every_used_feature_has_a_usage_description(self):
        with open(PLIST, "rb") as handle:
            plist = plistlib.load(handle)
        code = "\n".join(p.read_text(encoding="utf-8") for p in sorted((APP / "lib").rglob("*.dart")))
        for key, pattern, why in RULES:
            if not re.search(pattern, code):
                continue
            with self.subTest(key):
                text = plist.get(key)
                self.assertIsInstance(text, str, f"Info.plist has no {key}, but {why}")
                self.assertTrue(text.strip(), f"{key} is empty")


if __name__ == "__main__":
    unittest.main()
