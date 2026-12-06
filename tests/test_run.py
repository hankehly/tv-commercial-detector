"""Tests for the ``run`` command, driven through the benchmark as a whole.

Each test builds a small recording set in a temporary folder (placeholder
recordings, a list of recordings, label files and a fake media probe), plugs in
fake look-ahead detectors that return scripted reports, and reads the scorecard
the run saves. Expected numbers are worked out by hand in each test.
"""

import hashlib
import json
import re
from pathlib import Path

import pytest
from fake_detectors import FakeDetector
from recording_sets import STARTED_AT, RecordingSet, without_muting

from tv_commercial_detector import cli, settings
from tv_commercial_detector.benchmark import run
from tv_commercial_detector.cli import main
from tv_commercial_detector.detectors import DetectorKind, Recording
from tv_commercial_detector.scorecard import (
    LOOK_AHEAD_MEASURE_LABELS,
    DetectorScorecard,
    Scorecard,
    ScoredRecording,
    format_tables,
)
from tv_commercial_detector.scorer import Measure
from tv_commercial_detector.settings import DATA_FOLDER_VARIABLE


def test_detector_that_finds_every_commercial_break_exactly_misses_none(
    recording_set: RecordingSet,
) -> None:
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")])
    detector = FakeDetector("exact", {"a.mp4": [(60.0, 180.0)]})

    scorecard = recording_set.run(detector)

    [scored] = scorecard["detectors"]
    assert scored["name"] == "exact"
    assert scored["kind"] == "look-ahead"
    assert scored["overall"] == {
        "missed_commercial_breaks": {
            "value": 0,
            "based_on": {"commercial_breaks": 1},
        },
        "false_flips_per_hour": {"value": 0.0, "based_on": {"hours": 1.0}},
        "start_offset_median_size": {
            "value": 0.0,
            "based_on": {"commercial_breaks": 1},
        },
        "start_offset_p95_size": {"value": 0.0, "based_on": {"commercial_breaks": 1}},
        "start_offset_median": {"value": 0.0, "based_on": {"commercial_breaks": 1}},
        "end_offset_median_size": {"value": 0.0, "based_on": {"commercial_breaks": 1}},
        "end_offset_p95_size": {"value": 0.0, "based_on": {"commercial_breaks": 1}},
        "end_offset_median": {"value": 0.0, "based_on": {"commercial_breaks": 1}},
        "program_muted": {"value": 0.0, "based_on": {"seconds": 3480.0}},
        "commercials_heard": {"value": 0.0, "based_on": {"seconds": 120.0}},
        "station_material_heard": {"value": None, "based_on": {"seconds": 0.0}},
    }
    assert scored["errors"] == {}


def test_detector_is_told_the_recording_but_not_its_labels(
    recording_set: RecordingSet,
) -> None:
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")], channel="NTV")
    detector = FakeDetector("exact", {"a.mp4": []})

    recording_set.run(detector)

    assert detector.seen == [
        Recording(
            path=recording_set.data_folder / "recordings" / "a.mp4",
            fingerprint=hashlib.sha256(b"a.mp4").hexdigest(),
            length_seconds=3600.0,
            channel="NTV",
        )
    ]


def test_matching_needs_more_than_half_a_second_of_overlap(
    recording_set: RecordingSet,
) -> None:
    # 179.5 to 300 overlaps 60 to 180 by exactly 0.5 s, so it doesn't match:
    # the labeled one is missed and the reported one is a false flip.
    # 699.4 to 800 overlaps 600 to 700 by 0.6 s, so it matches.
    recording_set.add(
        "a.mp4", 3600.0, [("00:01:00", "00:03:00"), ("00:10:00", "00:11:40")]
    )
    detector = FakeDetector("edge", {"a.mp4": [(179.5, 300.0), (699.4, 800.0)]})

    scorecard = recording_set.run(detector)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["missed_commercial_breaks"] == {
        "value": 1,
        "based_on": {"commercial_breaks": 2},
    }
    assert overall["false_flips_per_hour"] == {"value": 1.0, "based_on": {"hours": 1.0}}
    assert overall["start_offset_median"] == {
        "value": 99.4,
        "based_on": {"commercial_breaks": 1},
    }
    assert overall["end_offset_median"]["value"] == 100.0


def test_unmatched_reports_and_extra_pieces_are_both_false_flips(
    recording_set: RecordingSet,
) -> None:
    # 60 to 180 is reported in two pieces: one extra piece. 1000 to 1030 matches
    # nothing. Two false flips in two hours. The pieces together span the
    # labeled commercial break, so both edges are on time.
    recording_set.add("a.mp4", 7200.0, [("00:01:00", "00:03:00")])
    detector = FakeDetector(
        "split", {"a.mp4": [(60.0, 100.0), (100.2, 180.0), (1000.0, 1030.0)]}
    )

    scorecard = recording_set.run(detector)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["missed_commercial_breaks"]["value"] == 0
    assert overall["false_flips_per_hour"] == {"value": 1.0, "based_on": {"hours": 2.0}}
    assert overall["start_offset_median"]["value"] == 0.0
    assert overall["end_offset_median"]["value"] == 0.0


def test_one_reported_commercial_break_spanning_two_labeled_ones_matches_both(
    recording_set: RecordingSet,
) -> None:
    # 50 to 420 overlaps both 60 to 180 and 300 to 400, so neither is missed and
    # it is no false flip. Its start is 10 s early for the first, 250 s early
    # for the second; its end is 240 s late for the first, 20 s late for the
    # second.
    recording_set.add(
        "a.mp4", 3600.0, [("00:01:00", "00:03:00"), ("00:05:00", "00:06:40")]
    )
    detector = FakeDetector("merged", {"a.mp4": [(50.0, 420.0)]})

    scorecard = recording_set.run(detector)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["missed_commercial_breaks"]["value"] == 0
    assert overall["false_flips_per_hour"]["value"] == 0.0
    assert overall["start_offset_median"] == {
        "value": -130.0,
        "based_on": {"commercial_breaks": 2},
    }
    assert overall["end_offset_median"]["value"] == 130.0


def test_edge_offsets_give_median_and_95th_percentile_sizes_and_signed_medians(
    recording_set: RecordingSet,
) -> None:
    # Start offsets -2, +1, +3, -0.5, +4: sizes sorted 0.5, 1, 2, 3, 4, so the
    # median size is 2 and the 95th percentile sits 0.8 of the way from 3 to 4.
    # The signed values sorted are -2, -0.5, 1, 3, 4: median 1.
    # End offsets +1, -3, +2, 0, -6: sizes sorted 0, 1, 2, 3, 6, so the median
    # size is 2 and the 95th percentile is 3 + 0.8 * 3. Signed median 0.
    recording_set.add(
        "a.mp4",
        3600.0,
        [
            ("00:01:40", "00:03:20"),
            ("00:06:40", "00:08:20"),
            ("00:11:40", "00:13:20"),
            ("00:16:40", "00:18:20"),
            ("00:21:40", "00:23:20"),
        ],
    )
    detector = FakeDetector(
        "offsets",
        {
            "a.mp4": [
                (98.0, 201.0),
                (401.0, 497.0),
                (703.0, 802.0),
                (999.5, 1100.0),
                (1304.0, 1394.0),
            ]
        },
    )

    scorecard = recording_set.run(detector)

    overall = scorecard["detectors"][0]["overall"]
    values = {
        name: measure["value"] for name, measure in without_muting(overall).items()
    }
    assert values == {
        "missed_commercial_breaks": 0,
        "false_flips_per_hour": 0.0,
        "start_offset_median_size": 2.0,
        "start_offset_p95_size": pytest.approx(3.8),
        "start_offset_median": 1.0,
        "end_offset_median_size": 2.0,
        "end_offset_p95_size": pytest.approx(5.4),
        "end_offset_median": 0.0,
    }
    assert overall["start_offset_p95_size"]["based_on"] == {"commercial_breaks": 5}


def test_overall_figures_pool_recordings_instead_of_averaging_them(
    recording_set: RecordingSet,
) -> None:
    # a: 1 hour, its one commercial break found 2 s late and 1 s late, plus one
    #    false flip.
    # b: 3 hours, all three commercial breaks missed.
    # c: 1 hour and commercial-free, with one false flip.
    # Overall: 3 of 4 missed, and 2 false flips in 5 hours is 0.4 per hour (the
    # average of the per-recording rates would be 0.67).
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")])
    recording_set.add(
        "b.mp4",
        10800.0,
        [
            ("00:10:00", "00:12:00"),
            ("01:10:00", "01:12:00"),
            ("02:10:00", "02:12:00"),
        ],
    )
    recording_set.add("c.mp4", 3600.0, [])
    detector = FakeDetector(
        "pooled",
        {
            "a.mp4": [(62.0, 181.0), (2000.0, 2030.0)],
            "b.mp4": [],
            "c.mp4": [(500.0, 530.0)],
        },
    )

    scorecard = recording_set.run(detector)

    [scored] = scorecard["detectors"]
    a, b, c = (scored["per_recording"][name] for name in ("a.mp4", "b.mp4", "c.mp4"))
    assert a["missed_commercial_breaks"] == {
        "value": 0,
        "based_on": {"commercial_breaks": 1},
    }
    assert a["false_flips_per_hour"] == {"value": 1.0, "based_on": {"hours": 1.0}}
    assert a["start_offset_median"]["value"] == 2.0
    assert a["end_offset_median"]["value"] == 1.0
    assert b["missed_commercial_breaks"] == {
        "value": 3,
        "based_on": {"commercial_breaks": 3},
    }
    assert b["false_flips_per_hour"] == {"value": 0.0, "based_on": {"hours": 3.0}}
    assert b["start_offset_median"] == {
        "value": None,
        "based_on": {"commercial_breaks": 0},
    }
    assert c["missed_commercial_breaks"] == {
        "value": 0,
        "based_on": {"commercial_breaks": 0},
    }
    assert c["false_flips_per_hour"]["value"] == 1.0
    overall = scored["overall"]
    assert overall["missed_commercial_breaks"] == {
        "value": 3,
        "based_on": {"commercial_breaks": 4},
    }
    assert overall["false_flips_per_hour"] == {
        "value": pytest.approx(0.4),
        "based_on": {"hours": 5.0},
    }
    assert overall["start_offset_median"] == {
        "value": 2.0,
        "based_on": {"commercial_breaks": 1},
    }
    assert [r["file_name"] for r in scorecard["recordings"]] == [
        "a.mp4",
        "b.mp4",
        "c.mp4",
    ]


def test_detector_failing_on_one_recording_is_an_error_there_and_the_run_carries_on(
    recording_set: RecordingSet,
) -> None:
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")])
    recording_set.add("b.mp4", 3600.0, [("00:01:00", "00:03:00")])
    broken = FakeDetector(
        "broken", {"a.mp4": [(60.0, 180.0)], "b.mp4": "comskip not found"}
    )
    fine = FakeDetector("fine", {"a.mp4": [], "b.mp4": [(60.0, 180.0)]})

    scorecard = recording_set.run(broken, fine)

    broken_scores, fine_scores = scorecard["detectors"]
    assert broken_scores["errors"] == {"b.mp4": "comskip not found"}
    assert list(broken_scores["per_recording"]) == ["a.mp4"]
    assert broken_scores["overall"]["missed_commercial_breaks"] == {
        "value": 0,
        "based_on": {"commercial_breaks": 1},
    }
    assert broken_scores["overall"]["false_flips_per_hour"]["based_on"] == {
        "hours": 1.0
    }
    assert fine_scores["errors"] == {}
    assert fine_scores["overall"]["missed_commercial_breaks"] == {
        "value": 1,
        "based_on": {"commercial_breaks": 2},
    }


def test_report_with_a_commercial_break_that_does_not_end_after_it_starts_is_an_error(
    recording_set: RecordingSet,
) -> None:
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")])
    detector = FakeDetector("backwards", {"a.mp4": [(60.0, 180.0), (300.0, 290.0)]})

    scorecard = recording_set.run(detector)

    [scored] = scorecard["detectors"]
    assert scored["errors"] == {
        "a.mp4": "reported commercial break 300.0 to 290.0 s doesn't end after "
        "it starts"
    }
    assert scored["per_recording"] == {}
    assert scored["overall"]["missed_commercial_breaks"] == {
        "value": 0,
        "based_on": {"commercial_breaks": 0},
    }
    assert scored["overall"]["false_flips_per_hour"] == {
        "value": None,
        "based_on": {"hours": 0.0},
    }


@pytest.mark.parametrize("bad_time", [None, "60", float("nan"), True])
def test_report_with_a_time_that_is_not_a_finite_number_is_an_error(
    recording_set: RecordingSet, bad_time: object
) -> None:
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")])
    recording_set.add("b.mp4", 3600.0, [("00:01:00", "00:03:00")])
    detector = FakeDetector(
        "sloppy",
        {"a.mp4": [(bad_time, 180.0)], "b.mp4": [(60.0, 180.0)]},  # ty: ignore[invalid-argument-type]
    )

    scorecard = recording_set.run(detector)

    [scored] = scorecard["detectors"]
    assert scored["errors"] == {
        "a.mp4": f"reported commercial break {bad_time} to 180.0 s has a time "
        "that isn't a finite number"
    }
    assert list(scored["per_recording"]) == ["b.mp4"]


def test_each_run_saves_its_scorecard_in_a_new_folder_named_after_its_start(
    recording_set: RecordingSet,
) -> None:
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")])
    runs = recording_set.data_folder / "runs"

    def run_once(detector: FakeDetector) -> Path | None:
        return run(
            recording_set.data_folder,
            recording_set.recording_list,
            recording_set.labels_folder,
            recording_set.probe(),
            [detector],
            STARTED_AT,
        ).scorecard_path

    first = run_once(FakeDetector("first", {"a.mp4": []}))
    first_content = first.read_text() if first else ""
    second = run_once(FakeDetector("second", {"a.mp4": []}))

    assert first == runs / "2026-11-08_14-03-22" / "scorecard.json"
    assert second == runs / "2026-11-08_14-03-22_2" / "scorecard.json"
    assert first.read_text() == first_content
    assert json.loads(first_content)["started_at"] == "2026-11-08T14:03:22+09:00"
    assert json.loads(second.read_text())["detectors"][0]["name"] == "second"


def test_run_with_validation_errors_scores_nothing_and_saves_nothing(
    recording_set: RecordingSet,
) -> None:
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")])
    (recording_set.labels_folder / "a.toml").write_text("not = [valid")
    detector = FakeDetector("never", {"a.mp4": []})

    result = run(
        recording_set.data_folder,
        recording_set.recording_list,
        recording_set.labels_folder,
        recording_set.probe(),
        [detector],
        STARTED_AT,
    )

    assert [e.subject for e in result.validation.errors] == ["a.toml"]
    assert result.scorecard is None
    assert result.scorecard_path is None
    assert detector.seen == []
    assert not (recording_set.data_folder / "runs").exists()


def test_run_command_prints_the_scorecard_as_a_table_and_reports_errors(
    recording_set: RecordingSet, monkeypatch: pytest.MonkeyPatch, log: list[str]
) -> None:
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")])
    recording_set.add("b.mp4", 7200.0, [("00:01:00", "00:03:00")])
    detector = FakeDetector(
        "fake", {"a.mp4": [(62.0, 179.0), (900.0, 930.0)], "b.mp4": "tool exited 1"}
    )
    monkeypatch.setenv(DATA_FOLDER_VARIABLE, str(recording_set.data_folder))
    monkeypatch.setattr(settings, "RECORDING_LIST", recording_set.recording_list)
    monkeypatch.setattr(settings, "LABELS_FOLDER", recording_set.labels_folder)
    monkeypatch.setattr(cli, "Ffprobe", recording_set.probe)
    monkeypatch.setattr(
        cli, "look_ahead_detectors", lambda data_folder, rerun: [detector]
    )

    exit_code = main(["run"])

    assert exit_code == 1
    saved = sorted((recording_set.data_folder / "runs").glob("*/scorecard.json"))
    assert len(saved) == 1
    table = [line.removeprefix("INFO ") for line in log if line.startswith("INFO ")]
    assert "Scored 2 recordings: 3.0 hours, 2 labeled commercial breaks" in table
    assert f"Saved the scorecard to {saved[0]}" in table
    assert "fake (look-ahead)" in table
    rows = {
        cells[0]: cells[1:]
        for cells in (re.split(r" {2,}", line) for line in table)
        if len(cells) > 1
    }
    assert rows == {
        "Measure": ["Overall", "a.mp4", "b.mp4"],
        "Missed commercial breaks": ["0 of 1", "0 of 1", "error"],
        "False flips per hour": ["1.00 in 1.0 h", "1.00 in 1.0 h", "error"],
        "Start offset, median size": ["2.0 s (1)", "2.0 s (1)", "error"],
        "Start offset, 95th percentile size": ["2.0 s (1)", "2.0 s (1)", "error"],
        "Start offset, median": ["+2.0 s (1)", "+2.0 s (1)", "error"],
        "End offset, median size": ["1.0 s (1)", "1.0 s (1)", "error"],
        "End offset, 95th percentile size": ["1.0 s (1)", "1.0 s (1)", "error"],
        "End offset, median": ["-1.0 s (1)", "-1.0 s (1)", "error"],
        # a.mp4: the 30 s reported from 900 s are program; the 2 s before 62 s
        # and the 1 s after 179 s are commercials.
        "Program muted": ["30.0 s of 58.0 min", "30.0 s of 58.0 min", "error"],
        "Commercials heard": ["3.0 s of 2.0 min", "3.0 s of 2.0 min", "error"],
        "Station material heard": ["- of 0.0 s", "- of 0.0 s", "error"],
    }
    assert "ERROR fake on b.mp4: tool exited 1" in log


def test_run_command_stops_when_the_recording_set_has_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, log: list[str]
) -> None:
    missing = tmp_path / "elsewhere"
    monkeypatch.setenv(DATA_FOLDER_VARIABLE, str(missing))

    exit_code = main(["run"])

    assert exit_code == 1
    assert f"ERROR {missing}: data folder does not exist" in log
    assert "ERROR Fix the errors above before running the benchmark." in log
    assert not missing.exists()


@pytest.mark.parametrize(
    "reported",
    [
        # One commercial break across the bridge.
        [(60.0, 300.0)],
        # Two pieces split inside the bridge: the first ends 4 s into it, the
        # second starts 3 s before it ends.
        [(60.0, 184.0), (187.0, 300.0)],
        # Two pieces that match the labels exactly.
        [(60.0, 180.0), (190.0, 300.0)],
    ],
)
def test_edges_a_look_ahead_detector_puts_in_or_across_a_bridge_are_not_measured(
    recording_set: RecordingSet, reported: list[tuple[float, float]]
) -> None:
    # Labels 60 to 180 s and 190 to 300 s: a 10 s bridge.
    # Only the outer edges are measured: the start of the first labeled
    # commercial break and the end of the second, both exact. Nothing is
    # missed and nothing is a false flip.
    recording_set.add(
        "a.mp4", 3600.0, [("00:01:00", "00:03:00"), ("00:03:10", "00:05:00")]
    )
    detector = FakeDetector("fake", {"a.mp4": reported})

    scorecard = recording_set.run(detector)

    overall = without_muting(scorecard["detectors"][0]["overall"])
    one = {"commercial_breaks": 1}
    assert overall == {
        "missed_commercial_breaks": {"value": 0, "based_on": {"commercial_breaks": 2}},
        "false_flips_per_hour": {"value": 0.0, "based_on": {"hours": 1.0}},
        "start_offset_median_size": {"value": 0.0, "based_on": one},
        "start_offset_p95_size": {"value": 0.0, "based_on": one},
        "start_offset_median": {"value": 0.0, "based_on": one},
        "end_offset_median_size": {"value": 0.0, "based_on": one},
        "end_offset_p95_size": {"value": 0.0, "based_on": one},
        "end_offset_median": {"value": 0.0, "based_on": one},
    }


def test_edge_reported_well_before_a_bridge_is_still_measured(
    recording_set: RecordingSet,
) -> None:
    # Labels 60 to 180 s and 190 to 300 s: a 10 s bridge. The first reported
    # piece ends at 175 s, 5 s before the labeled end and outside the bridge, so
    # that end offset counts: -5 s. The second starts at 190 s, where the bridge
    # ends, so its start isn't measured.
    # Start offsets: 0 for the first labeled one only. End offsets: -5 and 0,
    # so sizes 0 and 5: median 2.5, 95th percentile 0.95 of the way to 5.
    recording_set.add(
        "a.mp4", 3600.0, [("00:01:00", "00:03:00"), ("00:03:10", "00:05:00")]
    )
    detector = FakeDetector("fake", {"a.mp4": [(60.0, 175.0), (190.0, 300.0)]})

    scorecard = recording_set.run(detector)

    overall = without_muting(scorecard["detectors"][0]["overall"])
    one, two = {"commercial_breaks": 1}, {"commercial_breaks": 2}
    assert overall == {
        "missed_commercial_breaks": {"value": 0, "based_on": two},
        "false_flips_per_hour": {"value": 0.0, "based_on": {"hours": 1.0}},
        "start_offset_median_size": {"value": 0.0, "based_on": one},
        "start_offset_p95_size": {"value": 0.0, "based_on": one},
        "start_offset_median": {"value": 0.0, "based_on": one},
        "end_offset_median_size": {"value": 2.5, "based_on": two},
        "end_offset_p95_size": {"value": pytest.approx(4.75), "based_on": two},
        "end_offset_median": {"value": -2.5, "based_on": two},
    }


def test_pieces_far_from_a_bridge_get_their_inner_edges_measured(
    recording_set: RecordingSet,
) -> None:
    # Labels 60 to 180 s and 190 to 300 s: a 10 s bridge. The detector reports
    # only the first 10 s of the first commercial break and the last 10 s of
    # the second. Forgiving the bridge doesn't hide that: the first ends 110 s
    # early and the second starts 100 s late.
    # Start offsets 0 and +100: median +50. End offsets -110 and 0: median -55.
    recording_set.add(
        "a.mp4", 3600.0, [("00:01:00", "00:03:00"), ("00:03:10", "00:05:00")]
    )
    detector = FakeDetector("fake", {"a.mp4": [(60.0, 70.0), (290.0, 300.0)]})

    scorecard = recording_set.run(detector)

    overall = scorecard["detectors"][0]["overall"]
    two = {"commercial_breaks": 2}
    assert overall["start_offset_median"] == {"value": 50.0, "based_on": two}
    assert overall["end_offset_median"] == {"value": -55.0, "based_on": two}
    assert overall["missed_commercial_breaks"]["value"] == 0
    assert overall["false_flips_per_hour"]["value"] == 0.0


@pytest.mark.parametrize(
    ("labels", "reported", "measured"),
    [
        # The first piece ends exactly 0.5 s before the bridge starts at 64.4 s:
        # still in the bridge, though float arithmetic makes 63.9 - 64.4 a hair
        # more than 0.5 s early.
        (
            [("00:00:30", "00:01:04.4"), ("00:01:14.4", "00:03:00")],
            [(30.0, 63.9), (74.4, 180.0)],
            1,
        ),
        # The second piece starts exactly 0.5 s after the bridge ends at 127.8 s:
        # still in the bridge, though float arithmetic makes 128.3 - 127.8 a hair
        # more than 0.5 s late.
        (
            [("00:01:00", "00:02:00"), ("00:02:07.8", "00:04:00")],
            [(60.0, 120.0), (128.3, 240.0)],
            1,
        ),
        # 0.6 s outside the bridge on each side: measured, -0.6 s and +0.6 s.
        (
            [("00:00:30", "00:01:04.4"), ("00:01:14.4", "00:03:00")],
            [(30.0, 63.8), (75.0, 180.0)],
            2,
        ),
    ],
)
def test_bridge_reaches_half_a_second_past_each_of_its_ends_for_edge_offsets(
    recording_set: RecordingSet,
    labels: list[tuple[str, str]],
    reported: list[tuple[float, float]],
    measured: int,
) -> None:
    recording_set.add("a.mp4", 3600.0, labels)
    detector = FakeDetector("fake", {"a.mp4": reported})

    scorecard = recording_set.run(detector)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["start_offset_median"]["based_on"] == {"commercial_breaks": measured}
    assert overall["end_offset_median"]["based_on"] == {"commercial_breaks": measured}
    assert overall["false_flips_per_hour"]["value"] == 0.0


@pytest.mark.parametrize(
    ("next_start", "measured", "start_median", "end_median"),
    [
        # 15.0 s between them is a bridge: only the outer edges count, both
        # exact.
        ("00:01:15.4", 1, 0.0, 0.0),
        # 15.1 s between them is no bridge, scored as ever. Starts 0 and
        # 30 - 75.5: median -22.75. Ends 180 - 60.4 and 0: median 59.8.
        ("00:01:15.5", 2, -22.75, 59.8),
    ],
)
def test_look_ahead_15_s_between_commercial_breaks_is_a_bridge_and_15_1_s_is_not(
    recording_set: RecordingSet,
    next_start: str,
    measured: int,
    start_median: float,
    end_median: float,
) -> None:
    # The first commercial break is labeled 30 to 60.4 s and the detector
    # reports one commercial break from 30 to 180 s, across the bridge.
    recording_set.add(
        "a.mp4", 3600.0, [("00:00:30", "00:01:00.4"), (next_start, "00:03:00")]
    )
    detector = FakeDetector("fake", {"a.mp4": [(30.0, 180.0)]})

    scorecard = recording_set.run(detector)

    overall = scorecard["detectors"][0]["overall"]
    based_on = {"commercial_breaks": measured}
    assert overall["start_offset_median"] == {
        "value": start_median,
        "based_on": based_on,
    }
    assert overall["end_offset_median"] == {"value": end_median, "based_on": based_on}


def test_one_reported_commercial_break_across_two_bridges_in_a_row(
    recording_set: RecordingSet,
) -> None:
    # Labels 60 to 120 s, 130 to 200 s and 210 to 300 s, with a 10 s bridge after
    # each of the first two. One reported commercial break from 58 to 301 s
    # matches all three. Only its outer edges are measured: 2 s early against
    # the first labeled start, 1 s late against the last labeled end.
    recording_set.add(
        "a.mp4",
        3600.0,
        [("00:01:00", "00:02:00"), ("00:02:10", "00:03:20"), ("00:03:30", "00:05:00")],
    )
    detector = FakeDetector("fake", {"a.mp4": [(58.0, 301.0)]})

    scorecard = recording_set.run(detector)

    overall = scorecard["detectors"][0]["overall"]
    one = {"commercial_breaks": 1}
    assert overall["start_offset_median"] == {"value": -2.0, "based_on": one}
    assert overall["end_offset_median"] == {"value": 1.0, "based_on": one}
    assert overall["missed_commercial_breaks"] == {
        "value": 0,
        "based_on": {"commercial_breaks": 3},
    }
    assert overall["false_flips_per_hour"]["value"] == 0.0


def test_commercial_break_a_look_ahead_detector_misses_before_a_bridge(
    recording_set: RecordingSet,
) -> None:
    # Labels 60 to 180 s and 190 to 300 s. The detector reports only 187 to
    # 300 s. The first labeled commercial break is missed. The reported start
    # is in the bridge, so it isn't measured; the end is exact.
    recording_set.add(
        "a.mp4", 3600.0, [("00:01:00", "00:03:00"), ("00:03:10", "00:05:00")]
    )
    detector = FakeDetector("fake", {"a.mp4": [(187.0, 300.0)]})

    scorecard = recording_set.run(detector)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["missed_commercial_breaks"] == {
        "value": 1,
        "based_on": {"commercial_breaks": 2},
    }
    assert overall["start_offset_median"] == {
        "value": None,
        "based_on": {"commercial_breaks": 0},
    }
    assert overall["end_offset_median"] == {
        "value": 0.0,
        "based_on": {"commercial_breaks": 1},
    }
    assert overall["false_flips_per_hour"]["value"] == 0.0


@pytest.mark.parametrize(
    ("reported", "station_material_heard", "program_muted"),
    [
        # The island isn't reported at all.
        ([(60.0, 180.0)], 10.0, 0.0),
        # It is reported, 2 s too long.
        ([(60.0, 180.0), (600.0, 612.0)], 0.0, 2.0),
        # It is reported in two pieces.
        ([(60.0, 180.0), (600.0, 604.0), (605.0, 610.0)], 1.0, 0.0),
    ],
)
def test_island_is_left_out_of_a_look_ahead_detectors_counts(
    recording_set: RecordingSet,
    reported: list[tuple[float, float]],
    station_material_heard: float,
    program_muted: float,
) -> None:
    # A commercial break from 60 to 180 s, and from 600 to 610 s a station ID
    # with program on both sides: an island. Reported or not, it is neither a
    # missed commercial break nor a false flip, and its edges aren't measured.
    # What muting would lose and leave is counted all the same.
    recording_set.add(
        "a.mp4",
        3600.0,
        [("00:01:00", "00:03:00"), ("00:10:00", "00:10:10")],
        station_material=[("00:10:00", "00:10:10")],
    )
    detector = FakeDetector("fake", {"a.mp4": reported})

    scorecard = recording_set.run(detector)

    overall = scorecard["detectors"][0]["overall"]
    one = {"commercial_breaks": 1}
    assert without_muting(overall) == {
        "missed_commercial_breaks": {"value": 0, "based_on": one},
        "false_flips_per_hour": {"value": 0.0, "based_on": {"hours": 1.0}},
        "start_offset_median_size": {"value": 0.0, "based_on": one},
        "start_offset_p95_size": {"value": 0.0, "based_on": one},
        "start_offset_median": {"value": 0.0, "based_on": one},
        "end_offset_median_size": {"value": 0.0, "based_on": one},
        "end_offset_p95_size": {"value": 0.0, "based_on": one},
        "end_offset_median": {"value": 0.0, "based_on": one},
    }
    assert overall["program_muted"] == {
        "value": program_muted,
        "based_on": {"seconds": 3470.0},
    }
    assert overall["commercials_heard"] == {
        "value": 0.0,
        "based_on": {"seconds": 120.0},
    }
    assert overall["station_material_heard"] == {
        "value": station_material_heard,
        "based_on": {"seconds": 10.0},
    }


@pytest.mark.parametrize(
    ("reported", "false_flips"),
    [
        # Starts 0.5 s early and ends 5 s late: the leeway a candidate gets.
        ((599.5, 615.0), 0),
        # Ends 20 s late: the program after the island is muted too long.
        ((600.0, 630.0), 1),
        # Starts 0.6 s early.
        ((599.4, 610.0), 1),
        # Starts a minute early.
        ((540.0, 610.0), 1),
    ],
)
def test_report_of_an_island_is_forgiven_only_near_its_edges(
    recording_set: RecordingSet, reported: tuple[float, float], false_flips: int
) -> None:
    # An island from 600 to 610 s in an hour with no other commercial break.
    recording_set.add(
        "a.mp4",
        3600.0,
        [("00:10:00", "00:10:10")],
        station_material=[("00:10:00", "00:10:10")],
    )
    detector = FakeDetector("fake", {"a.mp4": [reported]})

    scorecard = recording_set.run(detector)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["false_flips_per_hour"]["value"] == false_flips


def test_program_on_both_sides_of_an_island_is_not_a_bridge_for_a_look_ahead_detector(
    recording_set: RecordingSet,
) -> None:
    # Commercial breaks from 60 to 180 s and 195 to 300 s, with an island
    # from 185 to 190 s between them. The island splits the 15 s between
    # them, so neither side is a bridge, and the one report from 60 to 300 s
    # has every edge measured: 120 s late at the first end, 135 s early at
    # the second start.
    recording_set.add(
        "a.mp4",
        3600.0,
        [("00:01:00", "00:03:00"), ("00:03:05", "00:03:10"), ("00:03:15", "00:05:00")],
        station_material=[("00:03:05", "00:03:10")],
    )
    detector = FakeDetector("fake", {"a.mp4": [(60.0, 300.0)]})

    scorecard = recording_set.run(detector)

    overall = scorecard["detectors"][0]["overall"]
    two = {"commercial_breaks": 2}
    assert overall["start_offset_median"] == {"value": -67.5, "based_on": two}
    assert overall["end_offset_median"] == {"value": 60.0, "based_on": two}


def test_report_covering_an_island_too_short_to_overlap_is_forgiven(
    recording_set: RecordingSet,
) -> None:
    # An island of 0.4 s can't be overlapped by more than 0.5 s, so a report
    # that covers all of it is forgiven instead.
    recording_set.add(
        "a.mp4",
        3600.0,
        [("00:10:00", "00:10:00.4")],
        station_material=[("00:10:00", "00:10:00.4")],
    )
    detector = FakeDetector("fake", {"a.mp4": [(600.0, 600.4)]})

    scorecard = recording_set.run(detector)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["false_flips_per_hour"]["value"] == 0.0


def test_reported_commercial_breaks_that_overlap_are_muted_once(
    recording_set: RecordingSet,
) -> None:
    # Labels 60 to 180 s. The two reported pieces share 100 to 120 s, and the
    # second runs 5 s past the labeled end.
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")])
    detector = FakeDetector("fake", {"a.mp4": [(60.0, 120.0), (100.0, 185.0)]})

    scorecard = recording_set.run(detector)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["program_muted"]["value"] == 5.0
    assert overall["commercials_heard"]["value"] == 0.0


def test_short_muting_totals_keep_their_tenths_in_the_printed_table() -> None:
    # 0.4 s of station material, all of it heard: the table must not say
    # "0.4 s of 0 s".
    measures = {
        name: Measure(0, {"commercial_breaks": 0}) for name in LOOK_AHEAD_MEASURE_LABELS
    }
    measures["false_flips_per_hour"] = Measure(0.0, {"hours": 1.0})
    measures["program_muted"] = Measure(0.0, {"seconds": 3599.6})
    measures["commercials_heard"] = Measure(None, {"seconds": 0.0})
    measures["station_material_heard"] = Measure(0.4, {"seconds": 0.4})
    scorecard = Scorecard(
        started_at=STARTED_AT,
        recordings=[ScoredRecording("a.mp4", "NTV", 1.0, 0)],
        detectors=[
            DetectorScorecard(
                "fake",
                DetectorKind.LOOK_AHEAD,
                overall=measures,
                per_recording={"a.mp4": measures},
            )
        ],
    )

    lines = format_tables(scorecard)

    [row] = [line for line in lines if line.startswith("Station material heard")]
    assert re.split(r" {2,}", row)[1:] == ["0.4 s of 0.4 s", "0.4 s of 0.4 s"]
