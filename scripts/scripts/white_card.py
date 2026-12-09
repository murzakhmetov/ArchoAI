"""White sheet calibration of the scanner's colours, once per place and light.

    ./venv/bin/python white_card.py      (the scanner must not be running: it holds the camera)

Put a plain white sheet of paper (A4) on the turntable, covering its middle, with the light the scans
will have. The camera (fixed white balance, oak_camera.white_balance_kelvin) takes the sheet at a few
exposures; the one where the sheet is light but nothing is clipped gives the gains that make it grey.
They are saved in scans/white_balance.json and every later scan applies them (scan_views.prepare),
before the photos, the Tripo views and the Gemini photo are made. Why: a cool LED light read a white
sheet as B 252 / R 117 even at 6500 K, and a maroon jar came out blue in its photos and its model. The
backdrop estimate (depth_scan.white_balance_gains) is used when there is no calibration, or one made
at another white balance setting. A new place or a new light needs a new calibration.
"""

import json
import os
import sys
import time

import cv2
import numpy as np

SCANS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scans")
EXPOSURES_US = (16000, 8000, 4000, 2000, 1000)  # tried from long to short
SHEET_LEVEL = (120, 210)  # the brightest channel of the sheet in this range: light, nothing clipped
MAX_GAIN = 4.0


def calibration_file():
    return os.getenv("SCAN_WHITE_CARD") or os.path.join(SCANS_DIR, "white_balance.json")


def sheet_colour(image):
    """Mean (B, G, R) of the white sheet: the lighter half of the middle of the picture, or None when
    that part is not one even surface (no sheet there)."""
    h, w = image.shape[:2]
    part = image[int(h * 0.45):int(h * 0.75), int(w * 0.3):int(w * 0.7)].reshape(-1, 3).astype(np.float32)
    light = part.mean(1)
    sheet = part[light >= np.percentile(light, 50)]
    if sheet.size == 0:
        return None
    mean = sheet.mean(0)
    if np.any(sheet.std(0) > 0.12 * mean.max()):
        return None
    return mean


def gains_of(colour):
    """(B, G, R) gains that make colour grey (green stays), or None when one is beyond MAX_GAIN."""
    gains = colour[1] / np.maximum(np.asarray(colour, np.float64), 1.0)
    if gains.max() > MAX_GAIN or gains.min() < 1.0 / MAX_GAIN:
        return None
    return gains


def save(gains, kelvin, colour, exposure_us, path=None):
    data = {"gains_bgr": [round(float(g), 4) for g in gains], "wb_kelvin": kelvin,
            "sheet_bgr": [round(float(c), 1) for c in colour], "exposure_us": exposure_us,
            "made": time.strftime("%Y-%m-%d %H:%M:%S")}
    path = path or calibration_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".part", "w") as f:
        json.dump(data, f, indent=2)
    os.replace(path + ".part", path)
    return data


def load(kelvin, path=None):
    """The saved gains (numpy B, G, R) when they were made at this white balance setting, else None."""
    try:
        with open(path or calibration_file()) as f:
            data = json.load(f)
        gains = np.array(data["gains_bgr"], np.float64)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if data.get("wb_kelvin") != kelvin or gains.shape != (3,) or not np.all(np.isfinite(gains)):
        return None
    if gains.max() > MAX_GAIN or gains.min() < 1.0 / MAX_GAIN:
        return None
    return gains


def calibrate(camera, log=print):
    """(gains, colour, exposure) from the sheet in front of camera (an OakCamera), or None."""
    found = None
    try:
        for exposure in EXPOSURES_US:
            camera.set_exposure(exposure)
            time.sleep(1.5)
            for _ in range(3):  # frames exposed before the setting arrived
                camera.still(timeout=30)
            image = cv2.imdecode(np.frombuffer(camera.still(timeout=30), np.uint8), cv2.IMREAD_COLOR)
            colour = sheet_colour(image)
            if colour is None:
                log(f"  {exposure / 1000:g} ms: no even white surface in the middle of the picture")
                continue
            log(f"  {exposure / 1000:g} ms: sheet B {colour[0]:.0f} G {colour[1]:.0f} R {colour[2]:.0f}")
            if SHEET_LEVEL[0] <= colour.max() <= SHEET_LEVEL[1]:
                found = (colour, exposure)
                break
            if colour.max() < SHEET_LEVEL[0] and found is None:
                found = (colour, exposure)  # too dark already: the best there is
                break
    finally:
        camera.set_exposure(None)
    if found is None:
        return None
    gains = gains_of(found[0])
    return None if gains is None else (gains, found[0], found[1])


def main():
    from oak_camera import OakCamera
    print(__doc__.split("\n\n")[2])
    camera = OakCamera()
    try:
        if camera.wb_kelvin is None:
            print("SCAN_WB_KELVIN=auto: the camera's own white balance changes with the picture, a calibration would not hold.")
            return 1
        time.sleep(3)
        result = calibrate(camera)
        if result is None:
            print("No calibration: put a white sheet in the middle of the turntable and run it again.")
            return 1
        gains, colour, exposure = result
        data = save(gains, camera.wb_kelvin, colour, exposure)
        print(f"Saved {calibration_file()}: red x{data['gains_bgr'][2]:.2f}, blue x{data['gains_bgr'][0]:.2f} "
              f"(white balance {camera.wb_kelvin} K). Every scan uses it from now on.")
        return 0
    finally:
        camera.release()


if __name__ == "__main__":
    sys.exit(main())
