"""Property tests for build_sleep_stages (get_sleep_stages) in whoop_mcp/summary.py.

For Hypothesis-generated sleep records (the strategies in test_summary_properties.py: nights and
naps, scored and unscored, with any stage total missing or null), the summary shows the newest
scored main sleeps oldest first, counts every nap and unscored sleep in their span once, works
out each night's minutes and shares from the raw milliseconds, and averages only the nights
that have time in bed and every stage. Like the rest of tests_property/, these need Hypothesis:

    python -m pip install -r requirements.txt hypothesis
    python -m unittest discover -s tests_property -v
"""
from __future__ import annotations

from typing import Any

from hypothesis import example, given
from hypothesis import strategies as st
from test_summary_properties import PropertyTestCase, is_number, is_scored, sleep_records

from whoop_mcp.summary import build_sleep_stages

MS_PER_MINUTE = 60_000
STAGES = {
    "light": "total_light_sleep_time_milli",
    "deep": "total_slow_wave_sleep_time_milli",
    "rem": "total_rem_sleep_time_milli",
    "awake": "total_awake_time_milli",
}


def newest_main(sleep: list[dict[str, Any]], nights: int) -> list[dict[str, Any]]:
    """The newest `nights` scored main sleeps, oldest first (ties keep their order in the list)."""
    main = [r for r in sleep if is_scored(r) and not r.get("nap")]
    return sorted(main, key=lambda r: r["start"])[-nights:]


def stage_summary(record: dict[str, Any]) -> dict[str, Any]:
    stages = record["score"].get("stage_summary")
    return stages if isinstance(stages, dict) else {}


def complete(record: dict[str, Any]) -> bool:
    """Time in bed above zero and every stage a number, worked out from the raw record."""
    stages = stage_summary(record)
    in_bed = stages.get("total_in_bed_time_milli")
    return (
        is_number(in_bed)
        and in_bed > 0
        and all(is_number(stages.get(field)) for field in STAGES.values())
    )


class SleepStageProperties(PropertyTestCase):
    @given(st.lists(sleep_records(), max_size=30), st.integers(1, 90))
    @example([], 14)
    def test_newest_main_sleeps_and_counts(self, sleep: list[dict[str, Any]], nights: int):
        out = build_sleep_stages(nights, sleep)
        self.assert_finite(out)
        main = newest_main(sleep, nights)
        self.assertEqual(out["nights_requested"], nights)
        self.assertEqual([row["sleep_id"] for row in out["nights"]], [r["id"] for r in main])

        # Naps and unscored main sleeps from the oldest night shown onwards (all of them when
        # no night is shown) are each counted once.
        since = main[0]["start"] if main else ""
        span = [r for r in sleep if r["start"] >= since]
        self.assertEqual(out["naps_left_out"], sum(1 for r in span if r.get("nap")))
        self.assertEqual(
            out["unscored_skipped"],
            sum(1 for r in span if not r.get("nap") and not is_scored(r)),
        )

        full = [r for r in main if complete(r)]
        self.assertEqual(out["nights_with_data"], len(full))
        self.assertEqual(out["average"] is None, not full)
        self.assertEqual(out["message"] is None, bool(full))

    @given(st.lists(sleep_records(), max_size=30), st.integers(1, 90))
    def test_minutes_and_shares_come_from_the_raw_totals(
        self, sleep: list[dict[str, Any]], nights: int
    ):
        out = build_sleep_stages(nights, sleep)
        for row, record in zip(out["nights"], newest_main(sleep, nights), strict=True):
            stages = stage_summary(record)
            in_bed = stages.get("total_in_bed_time_milli")
            self.assert_rounded(
                row["in_bed_minutes"], in_bed / MS_PER_MINUTE if is_number(in_bed) else None
            )
            for name, field in STAGES.items():
                value = stages.get(field)
                self.assert_rounded(
                    row[f"{name}_minutes"], value / MS_PER_MINUTE if is_number(value) else None
                )
                share = (
                    100 * value / in_bed
                    if is_number(value) and is_number(in_bed) and in_bed > 0
                    else None
                )
                self.assert_rounded(row[f"{name}_pct"], share)

    @given(st.lists(sleep_records(), max_size=30), st.integers(1, 90))
    def test_average_covers_the_complete_nights(self, sleep: list[dict[str, Any]], nights: int):
        out = build_sleep_stages(nights, sleep)
        pairs = [
            (row, record)
            for row, record in zip(out["nights"], newest_main(sleep, nights), strict=True)
            if complete(record)
        ]
        average = out["average"]
        if not pairs:
            self.assertIsNone(average)
            return
        full = [stage_summary(record) for _, record in pairs]
        in_bed = sum(stages["total_in_bed_time_milli"] for stages in full)
        self.assert_rounded(average["in_bed_minutes"], in_bed / MS_PER_MINUTE / len(full))
        for name, field in STAGES.items():
            total = sum(stages[field] for stages in full)
            self.assert_rounded(average[f"{name}_minutes"], total / MS_PER_MINUTE / len(full))
            self.assert_rounded(average[f"{name}_pct"], 100 * total / in_bed)
            # The average lies between the nights' own (rounded) values.
            values = [row[f"{name}_minutes"] for row, _ in pairs]
            self.assertLessEqual(min(values) - 0.1, average[f"{name}_minutes"])
            self.assertLessEqual(average[f"{name}_minutes"], max(values) + 0.1)
        efficiencies = [
            record["score"]["sleep_efficiency_percentage"]
            for _, record in pairs
            if is_number(record["score"].get("sleep_efficiency_percentage"))
        ]
        self.assert_rounded(
            average["sleep_efficiency_percentage"],
            sum(efficiencies) / len(efficiencies) if efficiencies else None,
        )
