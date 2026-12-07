"""The Android app declares a permission for every feature its code uses (the counterpart of test_ios_info_plist.py).

Without android.permission.INTERNET in the main manifest a release APK cannot reach any server (the debug
and profile manifests add it by themselves, so a debug run never shows the problem); without CAMERA or the
location permissions the camera and the GPS position of an artifact fail on the phone. The permissions come
from what the Dart code in archoai_app/lib calls (supabase, image_picker, geolocator), so a trimmed manifest
fails here. The manifest must also be valid XML.

    python3 -m pytest server/tests/test_android_manifest.py -v
"""
import pathlib
import re
import unittest
import xml.etree.ElementTree as ET

APP = pathlib.Path(__file__).resolve().parents[2] / "archoai_app"
MANIFEST = APP / "android" / "app" / "src" / "main" / "AndroidManifest.xml"
ANDROID = "{http://schemas.android.com/apk/res/android}"

# (permission, what in lib/ needs it, why); a pattern that always matches means "every build needs it"
RULES = [
    ("android.permission.INTERNET", r"supabase|http", "the app talks to the Pi and the cloud server"),
    ("android.permission.CAMERA", r"ImageSource\.camera", "image_picker takes a photo with the camera"),
    ("android.permission.ACCESS_FINE_LOCATION", r"Geolocator\.", "geolocator reads the phone's GPS position"),
    ("android.permission.ACCESS_COARSE_LOCATION", r"Geolocator\.", "geolocator asks for the approximate position too"),
]


def declared(manifest_path=MANIFEST):
    root = ET.parse(manifest_path).getroot()
    return {element.get(ANDROID + "name") for element in root.findall("uses-permission")}


def missing(permissions, code):
    """Rules whose feature the code uses but whose permission is not declared."""
    return [(name, why) for name, pattern, why in RULES if re.search(pattern, code) and name not in permissions]


class AndroidManifest(unittest.TestCase):
    def test_every_used_feature_has_its_permission(self):
        code = "\n".join(p.read_text(encoding="utf-8") for p in sorted((APP / "lib").rglob("*.dart")))
        self.assertEqual(missing(declared(), code), [])

    def test_a_trimmed_manifest_is_caught(self):
        code = "supabase.from('artifacts'); ImageSource.camera; Geolocator.getCurrentPosition();"
        trimmed = declared() - {"android.permission.INTERNET", "android.permission.CAMERA",
                                "android.permission.ACCESS_FINE_LOCATION"}
        self.assertEqual([name for name, _ in missing(trimmed, code)],
                         ["android.permission.INTERNET", "android.permission.CAMERA", "android.permission.ACCESS_FINE_LOCATION"])
        self.assertEqual(missing(declared(), code), [])


if __name__ == "__main__":
    unittest.main()
