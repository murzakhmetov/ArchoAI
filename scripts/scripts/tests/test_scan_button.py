"""scan_button.py: the debouncer, and the button with a fake lgpio (chip lookup, pull-up, one scan per
press, fallbacks)."""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scan_button  # noqa: E402


class FakeLgpio:
    SET_PULL_UP = 32

    # The chips of this Pi 5: gpiochip11-14 are brcmstb, gpiochip15 (pinctrl-rp1) is the 40-pin header.
    def __init__(self, labels=("gpio-brcmstb@107d517c00", "gpio-brcmstb@107d517c20", "gpio-brcmstb@107d508500",
                               "gpio-brcmstb@107d508520", "pinctrl-rp1"), first_chip=11, busy=False):
        self.chips = {first_chip + i: label for i, label in enumerate(labels)}
        self.open_handles, self.closed, self.freed, self.claims = set(), [], [], []
        self.busy = busy
        self.level = 1  # pulled up: not pressed

    def gpiochip_open(self, number):
        if number not in self.chips:
            raise OSError("no such chip")
        handle = 100 + number
        self.open_handles.add(handle)
        return handle

    def gpio_get_chip_info(self, handle):
        number = handle - 100
        return [0, 54, f"gpiochip{number}", self.chips[number]]

    def gpiochip_close(self, handle):
        self.open_handles.discard(handle)
        self.closed.append(handle)

    def gpio_claim_input(self, handle, gpio, flags):
        if self.busy:
            raise Exception("GPIO busy")
        self.claims.append((handle, gpio, flags))

    def gpio_read(self, handle, gpio):
        if handle not in self.open_handles:
            raise Exception("bad handle")
        return self.level

    def gpio_free(self, handle, gpio):
        self.freed.append((handle, gpio))


def wait_for(condition, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.005)
    return False


class DebouncerTest(unittest.TestCase):
    def feed(self, levels, stable=3):
        debouncer = scan_button.Debouncer(stable)
        return [debouncer.feed(level) for level in levels]

    def test_a_press_counts_once_after_three_low_samples(self):
        presses = self.feed([1, 1, 1, 0, 0, 0, 0, 0, 0, 0])
        self.assertEqual(presses.count(True), 1)
        self.assertTrue(presses[5])

    def test_short_spikes_and_bounce_start_nothing(self):
        self.assertNotIn(True, self.feed([1, 1, 1, 0, 1, 0, 0, 1, 0, 1, 1, 1]))

    def test_bounce_on_press_and_release_is_one_press(self):
        levels = [1, 1, 1, 0, 1, 0, 1, 0, 0, 0, 0, 1, 0, 1, 1, 1, 1]
        self.assertEqual(self.feed(levels).count(True), 1)

    def test_two_presses(self):
        self.assertEqual(self.feed([1, 1, 1, 0, 0, 0, 1, 1, 1, 0, 0, 0]).count(True), 2)

    def test_held_at_start_or_stuck_low_starts_nothing(self):
        self.assertNotIn(True, self.feed([0] * 50))
        self.assertEqual(self.feed([0] * 10 + [1, 1, 1] + [0] * 3).count(True), 1, "after release it works")

    def test_release_must_be_stable_too(self):
        self.assertEqual(self.feed([1, 1, 1, 0, 0, 0, 1, 1, 0, 0, 0]).count(True), 1)


class ConfiguredPinTest(unittest.TestCase):
    def test_default_is_gpio17(self):
        self.assertEqual(scan_button.configured_pin({}), 17)
        self.assertEqual(scan_button.configured_pin({"SCAN_BUTTON_GPIO": " "}), 17)

    def test_other_pin_and_off(self):
        self.assertEqual(scan_button.configured_pin({"SCAN_BUTTON_GPIO": "27"}), 27)
        for word in ("off", "OFF", "none", "no"):
            self.assertIsNone(scan_button.configured_pin({"SCAN_BUTTON_GPIO": word}))

    def test_bad_values(self):
        for value in ("abc", "1", "28", "-3", "GPIO17"):
            with self.assertRaises(ValueError, msg=value):
                scan_button.configured_pin({"SCAN_BUTTON_GPIO": value})

    def test_physical_pin_names(self):
        self.assertEqual(scan_button.pin_name(17), "GPIO17 (physical pin 11)")
        self.assertEqual(scan_button.pin_name(27), "GPIO27 (physical pin 13)")


class GpioButtonTest(unittest.TestCase):
    def open(self, **fake_args):
        self.lg = FakeLgpio(**fake_args)
        self.messages = []
        button = scan_button.open_button({}, lgpio_module=self.lg, log=self.messages.append)
        self.addCleanup(button.close)
        return button

    def press(self, button, seconds=0.08):
        self.lg.level = 0
        time.sleep(seconds)
        self.lg.level = 1

    def test_finds_the_header_chip_with_pull_up(self):
        button = self.open()
        self.assertIsInstance(button, scan_button.GpioButton)
        self.assertEqual(self.lg.claims, [(115, 17, FakeLgpio.SET_PULL_UP)])
        self.assertEqual(self.lg.open_handles, {115}, "the other chips must be closed again")
        self.assertIn("GPIO17 (physical pin 11) to GND", self.messages[0])

    def test_older_pi_header_chip(self):
        self.assertIsInstance(self.open(labels=("pinctrl-bcm2711",), first_chip=0), scan_button.GpioButton)

    def test_one_scan_per_press(self):
        button = self.open()
        time.sleep(0.06)  # released long enough
        self.assertIsNone(button.poll())
        self.press(button)
        self.assertTrue(wait_for(lambda: button._pressed.is_set()))
        self.assertEqual(button.poll(), "r")
        time.sleep(0.06)
        self.assertIsNone(button.poll())

    def test_presses_during_a_scan_are_dropped(self):
        button = self.open()
        time.sleep(0.06)
        self.press(button)
        self.assertTrue(wait_for(lambda: button._pressed.is_set()))
        button.drop_pending()
        self.assertIsNone(button.poll())

    def test_close_releases_the_pin_and_stops_the_thread(self):
        button = self.open()
        thread = button._thread
        button.close()
        self.assertFalse(thread.is_alive())
        self.assertEqual(self.lg.freed, [(115, 17)])
        self.assertIn(115, self.lg.closed)
        button.close()  # twice is harmless

    def test_not_a_pi_falls_back_to_the_keyboard(self):
        button = self.open(labels=("some-other-gpio",))
        self.assertIsInstance(button, scan_button.NoButton)
        self.assertIsNone(button.poll())
        self.assertIn("keyboard only", self.messages[0])
        self.assertEqual(self.lg.open_handles, set())

    def test_busy_pin_falls_back_and_closes_the_chip(self):
        button = self.open(busy=True)
        self.assertIsInstance(button, scan_button.NoButton)
        self.assertIn("GPIO busy", self.messages[0])
        self.assertEqual(self.lg.open_handles, set())

    def test_switched_off(self):
        messages = []
        button = scan_button.open_button({"SCAN_BUTTON_GPIO": "off"}, lgpio_module=FakeLgpio(), log=messages.append)
        self.assertIsInstance(button, scan_button.NoButton)
        self.assertEqual(messages, [])

    def test_bad_setting_falls_back(self):
        messages = []
        button = scan_button.open_button({"SCAN_BUTTON_GPIO": "99"}, lgpio_module=FakeLgpio(), log=messages.append)
        self.assertIsInstance(button, scan_button.NoButton)
        self.assertIn("SCAN_BUTTON_GPIO", messages[0])


if __name__ == "__main__":
    unittest.main()
