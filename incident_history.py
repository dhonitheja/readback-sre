"""Bounded in-process samples. Call under the live collector lock."""
from collections import OrderedDict, deque
from datetime import datetime

WINDOW = 300
MAX_KEYS = 256
MAX_SAMPLES = 64
BACKOFF = "CrashLoopBackOff"


def summarize(samples, events, group, name, now):
    current = samples[-1]
    recent = [s for s in samples if s["state"] == BACKOFF]
    first = samples[0]
    elapsed = current["unix"] - first["unix"]
    delta = rate = None
    if elapsed > 0 and all(s["restarts"] is not None for s in samples):
        delta = current["restarts"] - first["restarts"]
        if elapsed >= 5:
            rate = round(60 * delta / elapsed, 3)

    # Repeated polls of one waiting period do not constitute new failures.
    attempts = {s["restarts"] for s in samples if s["state"] in
                (BACKOFF, "Error", "OOMKilled") and s["restarts"] is not None}
    recurring = bool(recent and len(attempts) >= 2)
    matching = []
    for event in events:
        if (event.get("signal") != "BackOff" or not event.get("warning")
                or event.get("container") != name or event.get("group") != group):
            continue
        stamp = datetime.fromisoformat(event["utc"].replace("Z", "+00:00")).timestamp()
        if 0 <= now - stamp <= WINDOW:
            matching.append(event["utc"])
    return dict(samples=list(samples), interval_seconds=round(elapsed, 3),
                restart_delta=delta, restarts_per_minute=rate,
                backoff_unix=recent[-1]["unix"] if recent else None,
                recurring_failure=recurring, backoff_event_utc=sorted(matching))


class History:
    def __init__(self):
        self.series = OrderedDict()

    def record(self, data, config, stamp, now):
        if not 0 <= now - stamp <= 60:
            raise RuntimeError("Invalid sample age")
        ref = data["chain"][0]
        for key, samples in list(self.series.items()):
            while samples and now - samples[0]["unix"] > WINDOW:
                samples.popleft()
            if not samples or samples[-1]["unix"] > stamp:
                del self.series[key]
        for container in data["containers"]:
            group, name = container["group"], container["name"]
            key = (*config, ref["namespace"], ref["name"], ref["uid"], group, name)
            samples = self.series.pop(key, deque(maxlen=MAX_SAMPLES))
            restarts = container["restarts"]
            if samples and samples[-1]["unix"] == stamp:
                samples.pop()
            previous = next((s["restarts"] for s in reversed(samples) if s["restarts"] is not None), None)
            if previous is not None and restarts is not None and restarts < previous:
                samples.clear()
            samples.append(dict(unix=stamp, state=container["state"], restarts=restarts))
            self.series[key] = samples
            if len(self.series) > MAX_KEYS:
                self.series.popitem(last=False)
            container["history"] = summarize(samples, data["timeline"], group, name, now)


history = History()
