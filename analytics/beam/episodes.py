"""Fault episode tracking for one observed vehicle and session history."""

from decimal import Decimal
from fractions import Fraction

from ditto.mqtt_ingress import timestamp_key


# V2-C2 maximum observation gap and V2-C4 continuous recovery window.
MAX_RECOVERY_GAP = Fraction(1, 2)
MIN_RECOVERY_WINDOW = 2


def utc_instant(value):
    second, fraction = timestamp_key(value)
    return second, Fraction(Decimal(f"0.{fraction}")) if fraction else Fraction(0)


def utc_delta(end, start):
    delta = end[0] - start[0]
    return delta.days * 86_400 + delta.seconds + end[1] - start[1]


class EpisodeHistory:
    def __init__(self, scope):
        self.identity = dict(zip(("vehicleId", "sessionId", "sessionGeneration"), scope, strict=True))
        self.active = {}
        self.episodes = []
        self.recovery_windows = []
        self.previous = None
        self.recovery_start = None

    def interrupt_recovery(self):
        self.recovery_start = None

    def mark_uncertain(self):
        for fault in sorted(self.active):
            self._finish(fault, "GAP")
        self.interrupt_recovery()
        self.previous = None

    def _finish(self, fault, state, *, completed=None):
        onset = self.active.pop(fault)
        duration = None
        if completed is not None:
            end = utc_instant(completed)
            if onset is not None:
                duration = float(utc_delta(end, utc_instant(onset)))
            self.recovery_windows.append({
                **self.identity,
                "faultCode": fault,
                "onsetSourceTimestamp": onset,
                "recoveryStartedAt": self.recovery_start,
                "completedSourceTimestamp": completed,
                "recoveryWindowSeconds": float(utc_delta(end, utc_instant(self.recovery_start))),
            })
        self.episodes.append({
            **self.identity,
            "faultCode": fault,
            "onsetSourceTimestamp": _summary_timestamp(onset),
            "completedSourceTimestamp": _summary_timestamp(completed),
            "observedDurationSeconds": duration,
            "confirmedDurationSeconds": None,
            "clearToRecoverySeconds": None,
            "state": state,
        })

    def observe(self, event, observer_elapsed):
        source = event["sourceTimestamp"]
        now = utc_instant(source)
        elapsed = None if observer_elapsed is None else Fraction(str(observer_elapsed))
        contiguous = False
        if self.previous is not None:
            previous_source, previous_elapsed = self.previous
            contiguous = (
                utc_delta(now, previous_source) <= MAX_RECOVERY_GAP
                and elapsed is not None and previous_elapsed is not None
                and 0 <= elapsed - previous_elapsed <= MAX_RECOVERY_GAP
            )
        if self.previous is not None and not contiguous:
            self.mark_uncertain()

        faults = set(event["faults"])
        recovered = (
            self.recovery_start is not None
            and event["health"] == "HEALTHY" and not faults
            and not event["sourceSilent"]
            and utc_delta(now, utc_instant(self.recovery_start)) >= MIN_RECOVERY_WINDOW
        )
        previous_faults = set(self.active)
        for fault in previous_faults - faults:
            if recovered:
                state = "LEFT_CENSORED" if self.active[fault] is None else "COMPLETED"
                self._finish(fault, state, completed=source)
            else:
                self._finish(fault, "GAP")

        for fault in faults - self.active.keys():
            self.active[fault] = source if self.previous is not None and contiguous else None

        if faults != previous_faults:
            self.interrupt_recovery()

        if event["recoveryState"] == "IN_PROGRESS" and not event["sourceSilent"]:
            start = event["recoveryStartedAt"]
            if utc_instant(start) == now:
                self.recovery_start = start
            elif self.recovery_start != start:
                self.interrupt_recovery()
        else:
            self.interrupt_recovery()

        self.previous = (now, elapsed)

    def finish(self):
        for fault in sorted(self.active):
            state = "BOTH_CENSORED" if self.active[fault] is None else "RIGHT_CENSORED"
            self._finish(fault, state)


def _summary_timestamp(value):
    if value is not None and value.endswith("+00:00"):
        return value[:-6] + "Z"
    return value


def _optional_instant(value):
    return (value is not None, utc_instant(value) if value is not None else None)


def ordered_episodes(episodes):
    return sorted(episodes, key=lambda item: (
        item["vehicleId"], item["sessionGeneration"], item["sessionId"], item["faultCode"],
        _optional_instant(item["onsetSourceTimestamp"]), _optional_instant(item["completedSourceTimestamp"]),
    ))
