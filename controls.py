"""Debounced Mini PiTFT controls, independent of network and rendering."""
import math


class ButtonControls:
    def __init__(self, now, shutdown_enabled=False):
        self.shutdown_enabled = shutdown_enabled
        self.raw = (False, False)
        self.stable = (False, False)
        self.changed_at = now
        self.wake_until = now + 300
        self.hold_started = None
        self.armed = False
        self.shutdown_sent = False

    def update(self, a_pressed, b_pressed, now):
        raw = (bool(a_pressed), bool(b_pressed))
        if raw != self.raw:
            self.raw, self.changed_at = raw, now
        previous = self.stable
        if now - self.changed_at >= 0.05:
            self.stable = self.raw
        a, b = self.stable
        events = []
        for name, old, new in zip(("A", "B"), previous, self.stable):
            if old != new:
                events.append("Button %s %s" % (name, "pressed" if new else "released"))
        # A button held during startup must be released before shutdown can arm.
        if not self.raw[0] and not a:
            self.armed = True
        if b:
            self.wake_until = now + 5
        if a and self.armed and not b and self.shutdown_enabled:
            if self.hold_started is None:
                self.hold_started = now
            self.wake_until = now + 5
        else:
            self.hold_started = None
        if a and not self.shutdown_enabled:
            self.wake_until = now + 5
        countdown = None
        shutdown = False
        if self.hold_started is not None:
            countdown = max(0, math.ceil(5 - (now - self.hold_started)))
            if now - self.hold_started >= 5 and not self.shutdown_sent:
                shutdown = self.shutdown_sent = True
        return dict(backlight=now < self.wake_until, countdown=countdown,
                    shutdown=shutdown, events=events)
