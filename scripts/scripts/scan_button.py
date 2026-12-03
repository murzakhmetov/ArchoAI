"""Start button for turntable_scan.py on a Raspberry Pi GPIO pin.

Wiring: a push button between GPIO17 (physical pin 11) and GND (physical pin 9). No resistor: the
pin's internal pull-up keeps it high, a press pulls it to GND.

The pin is read every 10 ms by a small thread. A press counts when the pin has been low for 30 ms
after it had been high for 30 ms: contact bounce and short spikes start nothing, a held button starts
one scan only, and a pin that is stuck low (wired to GND by mistake) starts none. (The kernel's own
debounce was tried first: on the Pi 5 it still reported 1 ms spikes as presses.)

SCAN_BUTTON_GPIO (BCM number, default 17) picks another pin; "off" switches the button off. The
pin is read through the Linux GPIO device (lgpio), the same on a Pi 5 (RP1) and on older Pis. Where
there is no such pin (not a Pi, lgpio missing, pin busy) the scanner just uses the keyboard.
"""
import os
import threading

DEFAULT_PIN = 17
SAMPLE_SECONDS = 0.01
STABLE_SAMPLES = 3  # 30 ms
# The chip that drives the 40-pin header: Pi 5 (RP1), Pi 4, Pi 3 and older.
HEADER_CHIP_LABELS = ("pinctrl-rp1", "pinctrl-bcm2711", "pinctrl-bcm2835")
# Physical header pin of each BCM GPIO number, for the messages.
PHYSICAL_PIN = {2: 3, 3: 5, 4: 7, 5: 29, 6: 31, 7: 26, 8: 24, 9: 21, 10: 19, 11: 23, 12: 32, 13: 33,
                14: 8, 15: 10, 16: 36, 17: 11, 18: 12, 19: 35, 20: 38, 21: 40, 22: 15, 23: 16, 24: 18,
                25: 22, 26: 37, 27: 13}
OFF_WORDS = ("off", "none", "no", "-")


class Debouncer:
    """Pin levels in, presses out: True once when the level is low for ``stable`` samples in a row
    after it was high for ``stable`` samples in a row."""

    def __init__(self, stable=STABLE_SAMPLES):
        self.stable = stable
        self.released = False  # seen high long enough: the next stable low is a press
        self.run_level = None
        self.run_length = 0

    def feed(self, level):
        level = 1 if level else 0
        if level == self.run_level:
            self.run_length += 1
        else:
            self.run_level, self.run_length = level, 1
        if self.run_length < self.stable:
            return False
        if level == 1:
            self.released = True
            return False
        if self.released:
            self.released = False
            return True
        return False


def configured_pin(environ=os.environ):
    """The BCM pin from SCAN_BUTTON_GPIO (default 17), or None when the button is switched off."""
    value = environ.get("SCAN_BUTTON_GPIO", "").strip().lower()
    if not value:
        return DEFAULT_PIN
    if value in OFF_WORDS:
        return None
    if not value.isdigit() or int(value) not in PHYSICAL_PIN:
        raise ValueError(f"SCAN_BUTTON_GPIO={value!r}: use a GPIO number 2-27 (e.g. 17) or 'off'")
    return int(value)


def pin_name(pin):
    return f"GPIO{pin} (physical pin {PHYSICAL_PIN[pin]})"


class NoButton:
    """Stands in when there is no button: never pressed."""
    description = None

    def poll(self):
        return None

    def drop_pending(self):
        pass

    def close(self):
        pass


class GpioButton:
    """A push button from the pin to GND. ``poll()`` gives 'r' once per press; presses are seen by the
    sampling thread, so a short press is not missed while the main loop is busy."""

    def __init__(self, pin, lgpio_module=None, sample_seconds=SAMPLE_SECONDS):
        self.pin = pin
        self.lgpio = lgpio_module
        self.sample_seconds = sample_seconds
        self.handle = None
        self._pressed = threading.Event()
        self._stop = threading.Event()
        self._thread = None
        self.description = f"{pin_name(pin)} to GND"

    def open(self):
        if self.lgpio is None:
            import lgpio  # only needed on a Pi; raises ImportError elsewhere
            self.lgpio = lgpio
        lg = self.lgpio
        self.handle = self._open_header_chip()
        try:
            lg.gpio_claim_input(self.handle, self.pin, lg.SET_PULL_UP)
            lg.gpio_read(self.handle, self.pin)  # fails now, not in the thread, if the pin cannot be read
        except Exception:
            self.close()
            raise
        self._thread = threading.Thread(target=self._sample, name="scan-button", daemon=True)
        self._thread.start()
        return self

    def _open_header_chip(self):
        lg = self.lgpio
        for number in range(64):
            try:
                handle = lg.gpiochip_open(number)
            except Exception:
                continue
            try:
                label = lg.gpio_get_chip_info(handle)[3]
            except Exception:
                label = ""
            if label in HEADER_CHIP_LABELS:
                return handle
            lg.gpiochip_close(handle)
        raise RuntimeError("no Raspberry Pi GPIO header found")

    def _sample(self):
        debouncer = Debouncer()
        while not self._stop.wait(self.sample_seconds):
            try:
                level = self.lgpio.gpio_read(self.handle, self.pin)
            except Exception:
                continue  # closed meanwhile, or a passing error: the next sample tries again
            if debouncer.feed(level):
                self._pressed.set()

    def poll(self):
        if self._pressed.is_set():
            self._pressed.clear()
            return "r"
        return None

    def drop_pending(self):
        self._pressed.clear()

    def close(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1)
            self._thread = None
        lg, handle = self.lgpio, self.handle
        self.handle = None
        if handle is not None:
            for release in (lambda: lg.gpio_free(handle, self.pin), lambda: lg.gpiochip_close(handle)):
                try:
                    release()
                except Exception:
                    pass


def open_button(environ=os.environ, lgpio_module=None, log=print):
    """The start button from SCAN_BUTTON_GPIO, or a NoButton (with a message) when it cannot be used."""
    try:
        pin = configured_pin(environ)
    except ValueError as exc:
        log(f"Start button off: {exc}")
        return NoButton()
    if pin is None:
        return NoButton()
    try:
        button = GpioButton(pin, lgpio_module).open()
    except ImportError:
        log("Start button off: the lgpio module is missing (./venv/bin/pip install lgpio); keyboard only.")
        return NoButton()
    except Exception as exc:
        log(f"Start button off: {pin_name(pin)} cannot be used ({exc}); keyboard only.")
        return NoButton()
    log(f"Start button: {button.description} (physical pin 9 is GND).")
    return button
