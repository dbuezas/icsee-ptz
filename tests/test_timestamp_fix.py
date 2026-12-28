"""Repair of timestamps that step back."""

import pytest

from custom_components.icsee_ptz.timestamp_fix import TimestampRepair


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ([100, 140, 180, 220], [100, 140, 180, 220]),  # good ones stay as they are
        ([100, 140, 60, 100, 140], [100, 140, 180, 220, 260]),  # stays back
        ([100, 140, 60, 220, 260], [100, 140, 180, 220, 260]),  # one wrong frame
        ([100, 140, 140, 180], [100, 140, 180, 220]),  # the same one twice
        ([100, 140, 300, 340], [100, 140, 300, 340]),  # a real pause stays
        ([100, 140, 9000, 9040], [100, 140, 9000, 9040]),  # left to Home Assistant
        ([9000, 9040, 100, 140], [9000, 9040, 100, 140]),  # left to Home Assistant
    ],
)
def test_repair(raw, expected) -> None:
    repair = TimestampRepair()
    assert [repair.repair(ts, 1000) for ts in raw] == expected
