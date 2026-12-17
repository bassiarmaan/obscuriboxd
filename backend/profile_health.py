"""Passively watch for sustained loss of full profiles, without retaining member data."""
from threading import Lock
from time import monotonic


class ProfileHealth:
    def __init__(self, clock=monotonic):
        self._clock = clock
        self._lock = Lock()  # /ready runs in a thread, callbacks run on the event loop.
        self._hours: dict[int, tuple[int, bool]] = {}

    def _expire(self):
        hour = int(self._clock() // 3600)
        for old in list(self._hours):
            if hour - old >= 24:
                del self._hours[old]
        return hour

    def record(self, *, complete: bool):
        with self._lock:
            hour = self._expire()
            attempts, full = self._hours.get(hour, (0, False))
            self._hours[hour] = (attempts + 1, full or complete)

    def status(self) -> str:
        with self._lock:
            self._expire()
            hours = sorted(self._hours)
            # One short burst of retries or an idle instance proves very little.
            if (sum(n for n, _ in self._hours.values()) < 10
                    or hours[-1] - hours[0] < 2):
                return "insufficient_data"
            if any(full for _, full in self._hours.values()):
                return "full_observed"
            return "degraded"
