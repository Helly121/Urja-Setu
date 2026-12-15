"""Fast-forward throughput and topic-convention tests for sensors/runner.py."""

import time

from sensors.runner import run_fast_forward
from sensors.schemas import parse_telemetry_topic


def test_one_hour_fast_forward_under_ten_seconds() -> None:
    t0 = time.perf_counter()
    sink = run_fast_forward(duration_s=3600.0, step_s=60.0, seed=42)
    elapsed = time.perf_counter() - t0

    # 60 ticks * (20 energy + 9 industrial + 12 civic = 41 devices) = 2,460 messages
    assert elapsed < 10.0
    assert len(sink.messages) == 60 * 41

    verticals_seen = set()
    for topic, reading in sink.messages[:100]:
        parsed = parse_telemetry_topic(topic)
        verticals_seen.add(parsed["vertical"])
        assert reading.is_simulated is True

    assert verticals_seen == {"energy", "industrial", "civic"}
