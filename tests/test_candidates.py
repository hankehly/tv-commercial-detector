"""Tests for candidate scoring, driven through the benchmark as a whole.

Each test builds a small recording set in a temporary folder, plugs in fake
candidates that report scripted state changes, and reads the scorecard the run
saves. Expected numbers are worked out by hand in each test.
"""

import json
import re

import pytest
from fake_detectors import FakeCandidate, FakeDetector
from recording_sets import MUTING_MEASURES, RecordingSet, clock

from tv_commercial_detector import cli, settings
from tv_commercial_detector.cli import main
from tv_commercial_detector.detectors import State
from tv_commercial_detector.settings import DATA_FOLDER_VARIABLE

CB = State.COMMERCIAL_BREAK
PROGRAM = State.PROGRAM
UNKNOWN = State.UNKNOWN


def test_worked_example_entry_3_s_and_exit_4_s_are_both_within_the_bar(
    recording_set: RecordingSet,
) -> None:
    # The example from #7: labels 60 to 180 s, the candidate reports a
    # commercial break at 63 s and the program at 184 s. On its two trial
    # runs, one from the middle of the commercial break and one inside the
    # program, it works out what is on air at once.
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")])
    candidate = FakeCandidate(
        "fake", {"a.mp4": [(PROGRAM, 0.0), (CB, 63.0), (PROGRAM, 184.0)]}
    )

    scorecard = recording_set.run(candidate)

    [scored] = scorecard["detectors"]
    assert scored["kind"] == "candidate"
    assert candidate.runs[0] == ("a.mp4", 0.0, 3600.0)
    one = {"commercial_breaks": 1}
    two_starts = {"test_starts": 2}
    assert scored["overall"] == {
        "entry_delay_within_limit": {"value": 1.0, "based_on": one},
        "entry_delay_median": {"value": 3.0, "based_on": one},
        "exit_delay_within_limit": {"value": 1.0, "based_on": one},
        "exit_delay_median": {"value": 4.0, "based_on": one},
        "missed_commercial_breaks": {"value": 0, "based_on": one},
        "startup_delay_within_limit": {"value": 1.0, "based_on": two_starts},
        "startup_delay_median": {"value": 0.0, "based_on": two_starts},
        "false_flips_per_hour": {"value": 0.0, "based_on": {"hours": 1.0}},
        "processing_speed": {"value": 0.0, "based_on": {"hours": 1.0}},
        # Muted for 4 s of the 3480 s of program, after the commercial break;
        # 3 s of its 120 s of commercials heard, before the candidate entered.
        "program_muted": {"value": 4.0, "based_on": {"seconds": 3480.0}},
        "commercials_heard": {"value": 3.0, "based_on": {"seconds": 120.0}},
        "station_material_heard": {"value": None, "based_on": {"seconds": 0.0}},
    }
    assert scored["per_recording"]["a.mp4"] == scored["overall"]
    assert scored["verdicts"] == {
        "entry_delay_within_limit": "pass",
        "exit_delay_within_limit": "pass",
        "missed_commercial_breaks": "pass",
        "startup_delay_within_limit": "pass",
        "false_flips_per_hour": "pass",
        "processing_speed": "pass",
    }
    assert scored["verdict"] == "pass"
    assert scored["errors"] == {}


def test_a_change_up_to_half_a_second_before_a_labeled_start_is_on_time(
    recording_set: RecordingSet,
) -> None:
    # 60 to 180: a commercial break reported 0.5 s early, even briefly, counts
    # as entered on time, delay 0. 300 to 400: one reported 1 s early and
    # dropped 0.6 s before the labeled start is too early, so the commercial
    # break is missed.
    recording_set.add(
        "a.mp4", 3600.0, [("00:01:00", "00:03:00"), ("00:05:00", "00:06:40")]
    )
    candidate = FakeCandidate(
        "early",
        {
            "a.mp4": [
                (PROGRAM, 1.0),
                (CB, 59.5),
                (PROGRAM, 59.9),
                (CB, 299.0),
                (PROGRAM, 299.4),
            ]
        },
    )

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["missed_commercial_breaks"] == {
        "value": 1,
        "based_on": {"commercial_breaks": 2},
    }
    assert overall["entry_delay_within_limit"] == {
        "value": 0.5,
        "based_on": {"commercial_breaks": 2},
    }
    assert overall["entry_delay_median"] == {
        "value": 0.0,
        "based_on": {"commercial_breaks": 1},
    }


def test_a_change_up_to_half_a_second_before_a_labeled_end_is_on_time(
    recording_set: RecordingSet,
) -> None:
    # The program is reported at 179.5 s, 0.5 s before the labeled end, so the
    # exit is on time even though the candidate briefly goes back to the
    # commercial break. At 400 s it is reported 1 s early and dropped 0.6 s
    # early, so the exit counts from the next report of the program, at 410 s.
    recording_set.add(
        "a.mp4", 3600.0, [("00:01:00", "00:03:00"), ("00:05:00", "00:06:40")]
    )
    candidate = FakeCandidate(
        "early",
        {
            "a.mp4": [
                (CB, 60.0),
                (PROGRAM, 179.5),
                (CB, 179.9),
                (PROGRAM, 185.0),
                (CB, 300.0),
                (PROGRAM, 399.0),
                (CB, 399.4),
                (PROGRAM, 410.0),
            ]
        },
    )

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["exit_delay_within_limit"] == {
        "value": 0.5,
        "based_on": {"commercial_breaks": 2},
    }
    assert overall["exit_delay_median"] == {
        "value": 5.0,
        "based_on": {"commercial_breaks": 2},
    }


def test_exit_counts_as_over_the_limit_when_the_next_commercial_break_starts_first(
    recording_set: RecordingSet,
) -> None:
    # The candidate stays in a commercial break from 60 s to 705 s. The first
    # labeled one ends at 180 s, but the program is never reported before the
    # next starts at 600 s: over 5 s, with no delay to measure. The second
    # ends at 700 s and is left 5.0 s later, exactly on the limit.
    recording_set.add(
        "a.mp4", 3600.0, [("00:01:00", "00:03:00"), ("00:10:00", "00:11:40")]
    )
    candidate = FakeCandidate("slow", {"a.mp4": [(CB, 60.0), (PROGRAM, 705.0)]})

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["exit_delay_within_limit"] == {
        "value": 0.5,
        "based_on": {"commercial_breaks": 2},
    }
    assert overall["exit_delay_median"] == {
        "value": 5.0,
        "based_on": {"commercial_breaks": 1},
    }


def test_commercial_break_under_way_at_the_start_has_no_entry_delay(
    recording_set: RecordingSet,
) -> None:
    # a: the first commercial break is already on at 0 s. The candidate reports
    #    it at 4 s, which isn't an entry delay, and leaves it 3 s late. The
    #    second is entered 2 s late and left 1 s late.
    # b: the one under way at 0 s is never reported, so it is missed, and
    #    there is no entry delay to judge.
    recording_set.add(
        "a.mp4", 3600.0, [("00:00:00", "00:01:30"), ("00:05:00", "00:06:40")]
    )
    recording_set.add("b.mp4", 3600.0, [("00:00:00", "00:01:30")])
    candidate = FakeCandidate(
        "fake",
        {
            "a.mp4": [(CB, 4.0), (PROGRAM, 93.0), (CB, 302.0), (PROGRAM, 401.0)],
            "b.mp4": [(PROGRAM, 1.0)],
        },
    )

    scorecard = recording_set.run(candidate)

    [scored] = scorecard["detectors"]
    a, b = scored["per_recording"]["a.mp4"], scored["per_recording"]["b.mp4"]
    assert a["entry_delay_within_limit"] == {
        "value": 1.0,
        "based_on": {"commercial_breaks": 1},
    }
    assert a["entry_delay_median"]["value"] == 2.0
    assert a["exit_delay_within_limit"] == {
        "value": 1.0,
        "based_on": {"commercial_breaks": 2},
    }
    assert a["exit_delay_median"]["value"] == 2.0
    assert b["entry_delay_within_limit"] == {
        "value": None,
        "based_on": {"commercial_breaks": 0},
    }
    assert b["missed_commercial_breaks"] == {
        "value": 1,
        "based_on": {"commercial_breaks": 1},
    }
    assert scored["overall"]["missed_commercial_breaks"] == {
        "value": 1,
        "based_on": {"commercial_breaks": 3},
    }


def test_commercial_break_starting_in_the_last_5_s_is_left_out_of_every_measure(
    recording_set: RecordingSet,
) -> None:
    # a is 600 s long. Its commercial break starting at 596 s, 4 s before the
    # end, is left out, so missing it doesn't count. b's starts at 595 s,
    # exactly 5 s before the end, so it counts: entered 1 s late.
    recording_set.add(
        "a.mp4", 600.0, [("00:01:00", "00:02:00"), ("00:09:56", "00:10:00")]
    )
    recording_set.add("b.mp4", 600.0, [("00:09:55", "00:09:58")])
    candidate = FakeCandidate(
        "fake",
        {"a.mp4": [(CB, 60.0), (PROGRAM, 120.0)], "b.mp4": [(CB, 596.0)]},
    )

    scorecard = recording_set.run(candidate)

    [scored] = scorecard["detectors"]
    a, b = scored["per_recording"]["a.mp4"], scored["per_recording"]["b.mp4"]
    one = {"commercial_breaks": 1}
    assert a["missed_commercial_breaks"] == {"value": 0, "based_on": one}
    assert a["entry_delay_within_limit"] == {"value": 1.0, "based_on": one}
    assert a["exit_delay_within_limit"] == {"value": 1.0, "based_on": one}
    assert b["missed_commercial_breaks"] == {"value": 0, "based_on": one}
    assert b["entry_delay_median"] == {"value": 1.0, "based_on": one}


def test_commercial_break_ending_near_the_end_has_an_exit_delay_only_if_left_in_time(
    recording_set: RecordingSet,
) -> None:
    # Every recording is 600 s long, with a commercial break from 500 s.
    # a: it ends at 597 s and the program is reported at 599 s, before the end:
    #    exit delay 2 s.
    # b: it is still running at the end: no exit delay.
    # c: it ends at 597 s and the program is reported only at 601 s, after the
    #    end: no exit delay.
    # d: it ends at 595 s, exactly 5 s before the end, and the program is
    #    never reported: an exit delay over 5 s.
    for name, end in [("a", "00:09:57"), ("b", "00:10:00"), ("c", "00:09:57")]:
        recording_set.add(f"{name}.mp4", 600.0, [("00:08:20", end)])
    recording_set.add("d.mp4", 600.0, [("00:08:20", "00:09:55")])
    candidate = FakeCandidate(
        "fake",
        {
            "a.mp4": [(CB, 500.0), (PROGRAM, 599.0)],
            "b.mp4": [(CB, 500.0)],
            "c.mp4": [(CB, 500.0), (PROGRAM, 601.0)],
            "d.mp4": [(CB, 500.0)],
        },
    )

    scorecard = recording_set.run(candidate)

    [scored] = scorecard["detectors"]
    exits = {
        name: measures["exit_delay_within_limit"]
        for name, measures in scored["per_recording"].items()
    }
    none = {"value": None, "based_on": {"commercial_breaks": 0}}
    assert exits == {
        "a.mp4": {"value": 1.0, "based_on": {"commercial_breaks": 1}},
        "b.mp4": none,
        "c.mp4": none,
        "d.mp4": {"value": 0.0, "based_on": {"commercial_breaks": 1}},
    }
    assert scored["overall"]["exit_delay_median"] == {
        "value": 2.0,
        "based_on": {"commercial_breaks": 1},
    }


@pytest.mark.parametrize(
    ("slow_entries", "verdict"), [(0, "pass"), (1, "pass"), (2, "fail")]
)
def test_entry_delay_passes_when_95_percent_are_within_5_s_counting_5_s_as_within(
    recording_set: RecordingSet, slow_entries: int, verdict: str
) -> None:
    # 20 labeled commercial breaks, each 60 s long and 150 s apart. Each is
    # entered exactly 5.0 s late, which is within, except the first
    # ``slow_entries``, entered 6 s late. 19 of 20 within is 95% and passes;
    # 18 of 20 is 90% and fails. Every exit is 1 s late.
    starts = [100.0 + 150.0 * i for i in range(20)]
    recording_set.add(
        "a.mp4", 3600.0, [(clock(start), clock(start + 60.0)) for start in starts]
    )
    script = [(PROGRAM, 1.0)]
    for i, start in enumerate(starts):
        script += [(CB, start + (6.0 if i < slow_entries else 5.0))]
        script += [(PROGRAM, start + 61.0)]
    candidate = FakeCandidate("fake", {"a.mp4": script})

    scorecard = recording_set.run(candidate)

    [scored] = scorecard["detectors"]
    assert scored["overall"]["entry_delay_within_limit"] == {
        "value": (20 - slow_entries) / 20,
        "based_on": {"commercial_breaks": 20},
    }
    assert scored["verdicts"] == {
        "entry_delay_within_limit": verdict,
        "exit_delay_within_limit": "pass",
        "missed_commercial_breaks": "pass",
        "startup_delay_within_limit": "pass",
        "false_flips_per_hour": "pass",
        "processing_speed": "pass",
    }
    assert scored["verdict"] == verdict


@pytest.mark.parametrize(("missed", "verdict"), [(1, "pass"), (2, "fail")])
def test_missed_commercial_breaks_pass_up_to_2_percent(
    recording_set: RecordingSet, missed: int, verdict: str
) -> None:
    # 50 labeled commercial breaks, each 30 s long and 70 s apart, entered and
    # left on time except the first ``missed``, never reported. 1 of 50 is 2%
    # and passes; 2 of 50 is 4% and fails. Missed ones count as entered over
    # 5 s, but 48 of 50 within is still 96%. Their test starts never settle,
    # but 98 of 100 within is still 98%.
    starts = [10.0 + 70.0 * i for i in range(50)]
    recording_set.add(
        "a.mp4", 3600.0, [(clock(start), clock(start + 30.0)) for start in starts]
    )
    script = [(PROGRAM, 1.0)]
    for start in starts[missed:]:
        script += [(CB, start), (PROGRAM, start + 30.0)]
    candidate = FakeCandidate("fake", {"a.mp4": script})

    scorecard = recording_set.run(candidate)

    [scored] = scorecard["detectors"]
    assert scored["overall"]["missed_commercial_breaks"] == {
        "value": missed,
        "based_on": {"commercial_breaks": 50},
    }
    assert scored["verdicts"] == {
        "entry_delay_within_limit": "pass",
        "exit_delay_within_limit": "pass",
        "missed_commercial_breaks": verdict,
        "startup_delay_within_limit": "pass",
        "false_flips_per_hour": "pass",
        "processing_speed": "pass",
    }
    assert scored["verdict"] == verdict


def test_exit_delay_fails_below_95_percent_of_entered_commercial_breaks(
    recording_set: RecordingSet,
) -> None:
    # Two commercial breaks, both entered on time; the second is left 5.1 s
    # late. 1 of 2 within is 50%.
    recording_set.add(
        "a.mp4", 3600.0, [("00:01:00", "00:03:00"), ("00:05:00", "00:06:40")]
    )
    candidate = FakeCandidate(
        "fake",
        {"a.mp4": [(CB, 60.0), (PROGRAM, 180.0), (CB, 300.0), (PROGRAM, 405.1)]},
    )

    scorecard = recording_set.run(candidate)

    [scored] = scorecard["detectors"]
    assert scored["verdicts"]["exit_delay_within_limit"] == "fail"
    assert scored["verdict"] == "fail"


def test_candidate_failing_on_one_recording_is_an_error_there_and_the_run_carries_on(
    recording_set: RecordingSet,
) -> None:
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")])
    recording_set.add("b.mp4", 3600.0, [("00:01:00", "00:03:00")])
    candidate = FakeCandidate(
        "fake", {"a.mp4": "model file not found", "b.mp4": [(CB, 60.0)]}
    )

    scorecard = recording_set.run(candidate)

    [scored] = scorecard["detectors"]
    assert scored["errors"] == {"a.mp4": "model file not found"}
    assert list(scored["per_recording"]) == ["b.mp4"]
    assert scored["overall"]["missed_commercial_breaks"] == {
        "value": 0,
        "based_on": {"commercial_breaks": 1},
    }


@pytest.mark.parametrize(
    ("changes", "processing_seconds", "error"),
    [
        (
            [(CB, 70.0), (PROGRAM, 65.0)],
            0.0,
            "state change 2 (PROGRAM at 65.0 s) is reported before the one before it",
        ),
        (
            [(CB, -1.0)],
            0.0,
            "state change 1 (COMMERCIAL_BREAK at -1.0 s) is reported before "
            "the run's start at 0.0 s",
        ),
        (
            [(CB, float("nan"))],
            0.0,
            "state change 1 (COMMERCIAL_BREAK at nan s) has a time that isn't "
            "a finite number",
        ),
        (
            [(CB, None)],
            0.0,
            "state change 1 (COMMERCIAL_BREAK at None s) has a time that "
            "isn't a finite number",
        ),
        (
            [("ADVERT", 60.0)],
            0.0,
            "state change 1 (ADVERT at 60.0 s) has a state that isn't "
            "COMMERCIAL_BREAK, PROGRAM or UNKNOWN",
        ),
        (
            [(CB, 60.0)],
            -2.0,
            "processing time -2.0 s isn't a finite number of seconds, 0 or more",
        ),
    ],
)
def test_report_that_cannot_be_scored_is_an_error(
    recording_set: RecordingSet,
    changes: list,
    processing_seconds: float,
    error: str,
) -> None:
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")])
    candidate = FakeCandidate(
        "sloppy", {"a.mp4": changes}, processing_seconds=processing_seconds
    )

    scorecard = recording_set.run(candidate)

    [scored] = scorecard["detectors"]
    assert scored["errors"] == {"a.mp4": error}
    assert scored["per_recording"] == {}


def test_unknown_while_settling_is_covered_by_the_delays(
    recording_set: RecordingSet,
) -> None:
    # Labels 60 to 180 s. The candidate goes from the program to UNKNOWN at
    # 61 s and reports the commercial break at 63 s: entry delay 3 s. It goes
    # to UNKNOWN at 181 s and reports the program at 184 s: exit delay 4 s.
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")])
    candidate = FakeCandidate(
        "fake",
        {
            "a.mp4": [
                (PROGRAM, 1.0),
                (UNKNOWN, 61.0),
                (CB, 63.0),
                (UNKNOWN, 181.0),
                (PROGRAM, 184.0),
            ]
        },
    )

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["entry_delay_median"]["value"] == 3.0
    assert overall["exit_delay_median"]["value"] == 4.0


def test_run_command_prints_candidates_with_pass_or_fail_and_look_ahead_without(
    recording_set: RecordingSet, monkeypatch: pytest.MonkeyPatch, log: list[str]
) -> None:
    # a: entered 3 s late and left 4 s late. b: missed. Overall, 1 of 2
    # entered within 5 s fails, the exit passes, and 1 of 2 missed fails.
    # Each has a test start mid-commercial break and one inside a program,
    # and the candidate settles at once on what its script says. That is
    # wrong for b's commercial break, so 3 of 4 within 10 s fails.
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")])
    recording_set.add("b.mp4", 3600.0, [("00:01:00", "00:03:00")])
    candidate = FakeCandidate(
        "fake",
        {
            "a.mp4": [(PROGRAM, 0.0), (CB, 63.0), (PROGRAM, 184.0)],
            "b.mp4": [(PROGRAM, 0.0)],
        },
    )
    look_ahead = FakeDetector("tool", {"a.mp4": [(60.0, 180.0)], "b.mp4": []})
    monkeypatch.setenv(DATA_FOLDER_VARIABLE, str(recording_set.data_folder))
    monkeypatch.setattr(settings, "RECORDING_LIST", recording_set.recording_list)
    monkeypatch.setattr(settings, "LABELS_FOLDER", recording_set.labels_folder)
    monkeypatch.setattr(cli, "Ffprobe", recording_set.probe)
    monkeypatch.setattr(
        cli, "look_ahead_detectors", lambda data_folder, rerun: [look_ahead]
    )
    monkeypatch.setattr(cli, "candidates", lambda: [candidate])

    exit_code = main(["run"])

    assert exit_code == 0
    [saved] = (recording_set.data_folder / "runs").glob("*/scorecard.json")
    tool_scores, candidate_scores = json.loads(saved.read_text())["detectors"]
    assert "verdicts" not in tool_scores
    assert "verdict" not in tool_scores
    assert candidate_scores["verdict"] == "fail"
    lines = [line.removeprefix("INFO ") for line in log if line.startswith("INFO ")]
    assert "tool (look-ahead)" in lines
    assert "fake (candidate): fail" in lines
    table = lines[lines.index("fake (candidate): fail") + 1 :]
    rows = {
        cells[0]: cells[1:]
        for cells in (re.split(r" {2,}", line) for line in table)
        if len(cells) > 1
    }
    assert rows == {
        "Measure": ["Overall", "Verdict", "a.mp4", "b.mp4"],
        "Entry delay within 5 s": ["50.0% of 2", "fail", "100.0% of 1", "0.0% of 1"],
        "Entry delay, median": ["3.0 s (1)", "-", "3.0 s (1)", "- (0)"],
        "Exit delay within 5 s": ["100.0% of 1", "pass", "100.0% of 1", "- of 0"],
        "Exit delay, median": ["4.0 s (1)", "-", "4.0 s (1)", "- (0)"],
        "Missed commercial breaks": ["1 of 2", "fail", "0 of 1", "1 of 1"],
        "Startup delay within 10 s": [
            "75.0% of 4",
            "fail",
            "100.0% of 2",
            "50.0% of 2",
        ],
        "Startup delay, median": ["0.0 s (3)", "-", "0.0 s (2)", "0.0 s (1)"],
        "False flips per hour": [
            "0.00 in 2.0 h",
            "pass",
            "0.00 in 1.0 h",
            "0.00 in 1.0 h",
        ],
        "Processing speed": [
            "0.000 s/s in 2.0 h",
            "pass",
            "0.000 s/s in 1.0 h",
            "0.000 s/s in 1.0 h",
        ],
        "Program muted": [
            "4.0 s of 1.9 h",
            "-",
            "4.0 s of 58.0 min",
            "0.0 s of 58.0 min",
        ],
        "Commercials heard": [
            "123.0 s of 4.0 min",
            "-",
            "3.0 s of 2.0 min",
            "120.0 s of 2.0 min",
        ],
        "Station material heard": ["- of 0.0 s", "-", "- of 0.0 s", "- of 0.0 s"],
    }
    tool_table = lines[lines.index("tool (look-ahead)") + 1 : lines.index("")]
    assert tool_table[0].split() == ["Measure", "Overall", "a.mp4", "b.mp4"]


def test_already_in_a_commercial_break_at_the_labeled_start_is_delay_0(
    recording_set: RecordingSet,
) -> None:
    # Labels 300 to 400 s and 600 to 700 s. The first is entered at 200 s,
    # well before its start, and the state is still a commercial break at
    # 300 s: delay 0. Before the second, the candidate is in a commercial break
    # from 500 s but drops to UNKNOWN at 599.8 s, so at the labeled start it
    # isn't; it only reports a commercial break again at 607 s: delay 7 s, even
    # though the state 0.5 s before the start was a commercial break.
    recording_set.add(
        "a.mp4", 3600.0, [("00:05:00", "00:06:40"), ("00:10:00", "00:11:40")]
    )
    candidate = FakeCandidate(
        "fake",
        {
            "a.mp4": [
                (CB, 200.0),
                (PROGRAM, 400.0),
                (CB, 500.0),
                (UNKNOWN, 599.8),
                (CB, 607.0),
                (PROGRAM, 700.0),
            ]
        },
    )

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["entry_delay_within_limit"]["value"] == 0.5
    assert overall["entry_delay_median"] == {
        "value": 3.5,
        "based_on": {"commercial_breaks": 2},
    }


def test_program_before_the_labeled_end_that_is_dropped_by_the_end_is_not_an_exit(
    recording_set: RecordingSet,
) -> None:
    # Labels 60 to 180 s. The candidate reports the program early, at 170 s,
    # drops to UNKNOWN at 179.8 s, and reports the program again at 188 s:
    # exit delay 8 s.
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")])
    candidate = FakeCandidate(
        "fake",
        {"a.mp4": [(CB, 60.0), (PROGRAM, 170.0), (UNKNOWN, 179.8), (PROGRAM, 188.0)]},
    )

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["exit_delay_median"]["value"] == 8.0
    assert overall["exit_delay_within_limit"]["value"] == 0.0


def test_recording_without_commercial_breaks_is_scored(
    recording_set: RecordingSet,
) -> None:
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")])
    recording_set.add("b.mp4", 3600.0, [])
    candidate = FakeCandidate(
        "fake",
        {
            "a.mp4": [(PROGRAM, 0.0), (CB, 60.0), (PROGRAM, 180.0)],
            "b.mp4": [(PROGRAM, 0.0)],
        },
    )

    scorecard = recording_set.run(candidate)

    [scored] = scorecard["detectors"]
    assert scored["per_recording"]["b.mp4"]["missed_commercial_breaks"] == {
        "value": 0,
        "based_on": {"commercial_breaks": 0},
    }
    assert scored["verdict"] == "pass"


def test_measure_with_nothing_to_count_fails(recording_set: RecordingSet) -> None:
    # The candidate fails on the only recording, so nothing is measured, and
    # nothing shows it is good enough for live use.
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")])
    candidate = FakeCandidate("fake", {"a.mp4": "model file not found"})

    scorecard = recording_set.run(candidate)

    [scored] = scorecard["detectors"]
    assert scored["verdicts"] == {
        "entry_delay_within_limit": "fail",
        "exit_delay_within_limit": "fail",
        "missed_commercial_breaks": "fail",
        "startup_delay_within_limit": "fail",
        "false_flips_per_hour": "fail",
        "processing_speed": "fail",
    }
    assert scored["verdict"] == "fail"


def test_half_a_second_allowance_holds_at_fractional_label_times(
    recording_set: RecordingSet,
) -> None:
    # Labels 64.4 to 180 s. A commercial break reported at 63.9 s, exactly
    # 0.5 s early, and dropped at 64.0 s is on time: delay 0.
    recording_set.add("a.mp4", 3600.0, [("00:01:04.4", "00:03:00")])
    candidate = FakeCandidate(
        "fake", {"a.mp4": [(CB, 63.9), (PROGRAM, 64.0), (CB, 70.0)]}
    )

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["entry_delay_median"] == {
        "value": 0.0,
        "based_on": {"commercial_breaks": 1},
    }


def test_delay_a_fraction_of_a_millisecond_over_5_s_is_over_the_limit(
    recording_set: RecordingSet,
) -> None:
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")])
    candidate = FakeCandidate("fake", {"a.mp4": [(CB, 65.0004), (PROGRAM, 180.0)]})

    scorecard = recording_set.run(candidate)

    [scored] = scorecard["detectors"]
    assert scored["overall"]["entry_delay_within_limit"]["value"] == 0.0
    assert scored["verdicts"]["entry_delay_within_limit"] == "fail"


def test_exit_near_the_end_counts_only_reports_strictly_before_the_end(
    recording_set: RecordingSet,
) -> None:
    # a: 600 s long, labels 500 to 597 s; the program is reported exactly at
    #    600 s, the end, which isn't before it: no exit delay.
    # b: 599.95 s long, labeled to 600.0 s, the length rounded up to the next
    #    tenth. The program reported at 599.0 s, before the end, is an exit
    #    on time: delay 0.
    recording_set.add("a.mp4", 600.0, [("00:08:20", "00:09:57")])
    recording_set.add("b.mp4", 599.95, [("00:08:20", "00:10:00")])
    candidate = FakeCandidate(
        "fake",
        {
            "a.mp4": [(CB, 500.0), (PROGRAM, 600.0)],
            "b.mp4": [(CB, 500.0), (PROGRAM, 599.0)],
        },
    )

    scorecard = recording_set.run(candidate)

    [scored] = scorecard["detectors"]
    a, b = scored["per_recording"]["a.mp4"], scored["per_recording"]["b.mp4"]
    assert a["exit_delay_within_limit"] == {
        "value": None,
        "based_on": {"commercial_breaks": 0},
    }
    assert b["exit_delay_median"] == {
        "value": 0.0,
        "based_on": {"commercial_breaks": 1},
    }


def test_switch_to_unknown_while_settled_is_a_false_flip(
    recording_set: RecordingSet,
) -> None:
    # Labels 60 to 180 s in an hour. The candidate settles on the program at
    # 1 s. It switches to UNKNOWN at 30 s, a false flip, and back to the
    # program at 31 s, which isn't. After leaving the commercial break at
    # 184 s it switches to UNKNOWN again at 1000 s, a second false flip, and
    # back at 1005 s. 2 in 1 h is over 1 per hour and fails.
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")])
    candidate = FakeCandidate(
        "fake",
        {
            "a.mp4": [
                (PROGRAM, 1.0),
                (UNKNOWN, 30.0),
                (PROGRAM, 31.0),
                (CB, 63.0),
                (PROGRAM, 184.0),
                (UNKNOWN, 1000.0),
                (PROGRAM, 1005.0),
            ]
        },
    )

    scorecard = recording_set.run(candidate)

    [scored] = scorecard["detectors"]
    assert scored["overall"]["false_flips_per_hour"] == {
        "value": 2.0,
        "based_on": {"hours": 1.0},
    }
    assert scored["verdicts"]["false_flips_per_hour"] == "fail"
    assert scored["verdict"] == "fail"


def test_changes_while_settling_are_not_false_flips(
    recording_set: RecordingSet,
) -> None:
    # Labels 60 to 180 s. At the start of the run the candidate reports a
    # commercial break at 2 s and UNKNOWN at 3 s before its first report
    # matching the labels, the program at 5 s. After the labeled start it goes
    # program -> UNKNOWN -> commercial break, and after the labeled end
    # commercial break -> UNKNOWN -> commercial break -> program. All of it
    # is settling, so there are no false flips, and the delays cover it.
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")])
    candidate = FakeCandidate(
        "fake",
        {
            "a.mp4": [
                (CB, 2.0),
                (UNKNOWN, 3.0),
                (PROGRAM, 5.0),
                (UNKNOWN, 61.0),
                (CB, 63.0),
                (UNKNOWN, 180.5),
                (CB, 181.0),
                (PROGRAM, 184.0),
            ]
        },
    )

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["false_flips_per_hour"]["value"] == 0.0
    assert overall["entry_delay_median"]["value"] == 3.0
    assert overall["exit_delay_median"]["value"] == 4.0


def test_settling_starts_half_a_second_before_each_labeled_edge(
    recording_set: RecordingSet,
) -> None:
    # Labels 60 to 180 s. UNKNOWN at 59.4 s, 0.6 s before the labeled start,
    # is a false flip while settled on the program. UNKNOWN at 179.5 s,
    # exactly 0.5 s before the labeled end, is settling.
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")])
    candidate = FakeCandidate(
        "fake",
        {
            "a.mp4": [
                (PROGRAM, 1.0),
                (UNKNOWN, 59.4),
                (CB, 61.0),
                (UNKNOWN, 179.5),
                (PROGRAM, 181.0),
            ]
        },
    )

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["false_flips_per_hour"]["value"] == 1.0


def test_dropping_the_labeled_state_after_reaching_it_early_is_a_false_flip(
    recording_set: RecordingSet,
) -> None:
    # Labels 60 to 180 s. The commercial break reported at 59.5 s is on time,
    # so the candidate is settled there. Going back to the program at 59.9 s
    # is a false flip: the 0.5 s allowance moved the edge, not the candidate.
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")])
    candidate = FakeCandidate(
        "fake",
        {"a.mp4": [(PROGRAM, 1.0), (CB, 59.5), (PROGRAM, 59.9), (CB, 62.0)]},
    )

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["entry_delay_median"]["value"] == 0.0
    assert overall["false_flips_per_hour"]["value"] == 1.0


def test_commercial_free_recording_counts_towards_false_flips(
    recording_set: RecordingSet,
) -> None:
    # a: an hour with a commercial break entered and left on time, no false
    #    flips. b: an hour with no commercial breaks, where the candidate
    #    reports a commercial break at 1000 s: one false flip. Pooled, 1 in
    #    2 h is 0.5 per hour. Adding c, a commercial-free half hour with one
    #    false flip, makes 2 in 2.5 h: 0.8 per hour. Within 1 per hour, both
    #    pass.
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")])
    recording_set.add("b.mp4", 3600.0, [])
    recording_set.add("c.mp4", 1800.0, [])
    candidate = FakeCandidate(
        "fake",
        {
            "a.mp4": [(PROGRAM, 1.0), (CB, 60.0), (PROGRAM, 180.0)],
            "b.mp4": [(PROGRAM, 1.0), (CB, 1000.0), (PROGRAM, 1010.0)],
            "c.mp4": [(PROGRAM, 1.0), (UNKNOWN, 900.0)],
        },
    )

    scorecard = recording_set.run(candidate)

    [scored] = scorecard["detectors"]
    flips = {
        name: measures["false_flips_per_hour"]
        for name, measures in scored["per_recording"].items()
    }
    assert flips == {
        "a.mp4": {"value": 0.0, "based_on": {"hours": 1.0}},
        "b.mp4": {"value": 1.0, "based_on": {"hours": 1.0}},
        "c.mp4": {"value": 2.0, "based_on": {"hours": 0.5}},
    }
    assert scored["overall"]["false_flips_per_hour"] == {
        "value": 0.8,
        "based_on": {"hours": 2.5},
    }
    assert scored["verdicts"]["false_flips_per_hour"] == "pass"


@pytest.mark.parametrize(
    ("length", "verdict"), [(10800.0, "pass"), (10799.999, "fail")]
)
def test_one_false_flip_per_hour_is_within_the_bar(
    recording_set: RecordingSet, length: float, verdict: str
) -> None:
    # Three hours, no commercial breaks, three false flips: exactly 1 per hour
    # passes. 1 ms less recording makes it 1.0000001 per hour, over the limit.
    recording_set.add("a.mp4", length, [])
    script = [(PROGRAM, 1.0)]
    for at in [1000.0, 5000.0, 9000.0]:
        script += [(CB, at), (PROGRAM, at + 10.0)]
    candidate = FakeCandidate("fake", {"a.mp4": script})

    scorecard = recording_set.run(candidate)

    [scored] = scorecard["detectors"]
    assert scored["overall"]["false_flips_per_hour"]["value"] == pytest.approx(1.0)
    assert scored["verdicts"]["false_flips_per_hour"] == verdict


@pytest.mark.parametrize(
    ("processing_seconds", "speed", "verdict"),
    [(1800.0, 0.5, "pass"), (1800.36, 0.5001, "fail"), (1800.001, 0.5000003, "fail")],
)
def test_processing_speed_passes_up_to_half_a_second_per_second_of_broadcast(
    recording_set: RecordingSet, processing_seconds: float, speed: float, verdict: str
) -> None:
    # An hour processed in 1800 s is exactly 0.5 s per second of broadcast,
    # on the limit; 1800.36 s is 0.5001 s and over it, and so is 1800.001 s,
    # 0.0000003 s over: only float noise is forgiven, not a real excess.
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")])
    candidate = FakeCandidate(
        "fake",
        {"a.mp4": [(PROGRAM, 1.0), (CB, 60.0), (PROGRAM, 180.0)]},
        processing_seconds=processing_seconds,
    )

    scorecard = recording_set.run(candidate)

    [scored] = scorecard["detectors"]
    assert scored["overall"]["processing_speed"] == {
        "value": pytest.approx(speed),
        "based_on": {"hours": 1.0},
    }
    assert scored["verdicts"]["processing_speed"] == verdict
    assert scored["verdict"] == verdict


def test_processing_speed_pools_every_recording(
    recording_set: RecordingSet,
) -> None:
    # Each full run takes 900 s: a, an hour, at 0.25 s per second and b, half
    # an hour, at 0.5 s per second. Pooled, 1800 s for 5400 s of broadcast is
    # a third of a second per second, not the average of the two.
    recording_set.add("a.mp4", 3600.0, [])
    recording_set.add("b.mp4", 1800.0, [])
    candidate = FakeCandidate(
        "fake",
        {"a.mp4": [(PROGRAM, 1.0)], "b.mp4": [(PROGRAM, 1.0)]},
        processing_seconds=900.0,
    )

    scorecard = recording_set.run(candidate)

    [scored] = scorecard["detectors"]
    speeds = {
        name: measures["processing_speed"]["value"]
        for name, measures in scored["per_recording"].items()
    }
    assert speeds == {"a.mp4": 0.25, "b.mp4": 0.5}
    assert scored["overall"]["processing_speed"] == {
        "value": pytest.approx(1 / 3),
        "based_on": {"hours": 1.5},
    }


@pytest.mark.parametrize("back_at", [59.9, 60.1])
def test_flicker_after_first_reporting_the_new_labeled_state_is_a_false_flip(
    recording_set: RecordingSet, back_at: float
) -> None:
    # Labels 60 to 180 s. The candidate first reports the commercial break at
    # 59.5 s, which ends settling. Dropping to the program at 59.7 s is a
    # false flip, whether it comes back before the labeled start or after.
    recording_set.add("a.mp4", 3600.0, [("00:01:00", "00:03:00")])
    candidate = FakeCandidate(
        "fake",
        {
            "a.mp4": [
                (PROGRAM, 1.0),
                (CB, 59.5),
                (PROGRAM, 59.7),
                (CB, back_at),
                (PROGRAM, 180.0),
            ]
        },
    )

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["false_flips_per_hour"]["value"] == 1.0


def test_changes_reported_after_the_recording_ends_are_not_false_flips(
    recording_set: RecordingSet,
) -> None:
    # An hour with no commercial breaks. UNKNOWN reported at 3600.3 s, after
    # the end, falls outside the hour scored, like a late exit near the end.
    recording_set.add("a.mp4", 3600.0, [])
    candidate = FakeCandidate("fake", {"a.mp4": [(PROGRAM, 1.0), (UNKNOWN, 3600.3)]})

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["false_flips_per_hour"]["value"] == 0.0


def test_reporting_the_same_state_again_is_not_another_false_flip(
    recording_set: RecordingSet,
) -> None:
    # An hour with no commercial breaks. The commercial break reported at
    # 30 s is a false flip; reporting it again at 40 s changes nothing.
    recording_set.add("a.mp4", 3600.0, [])
    candidate = FakeCandidate(
        "fake",
        {"a.mp4": [(PROGRAM, 1.0), (CB, 30.0), (CB, 40.0), (PROGRAM, 60.0)]},
    )

    scorecard = recording_set.run(candidate)

    [scored] = scorecard["detectors"]
    assert scored["overall"]["false_flips_per_hour"]["value"] == 1.0
    assert scored["verdicts"]["false_flips_per_hour"] == "pass"


def test_settling_boundary_holds_at_fractional_label_times(
    recording_set: RecordingSet,
) -> None:
    # Labels 64.1 to 180 s. UNKNOWN reported at 64.1 - 0.5 s, which float
    # arithmetic makes 63.599999999999994 s, is exactly 0.5 s before the
    # labeled start, so it is settling, not a false flip.
    recording_set.add("a.mp4", 3600.0, [("00:01:04.1", "00:03:00")])
    candidate = FakeCandidate(
        "fake",
        {
            "a.mp4": [
                (PROGRAM, 1.0),
                (UNKNOWN, 64.1 - 0.5),
                (CB, 66.0),
                (PROGRAM, 180.0),
            ]
        },
    )

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["false_flips_per_hour"]["value"] == 0.0


@pytest.mark.parametrize(
    ("script", "entry_median"),
    [
        # Stays in the commercial break through the bridge.
        ([(PROGRAM, 1.0), (CB, 60.0), (PROGRAM, 300.0)], 0.0),
        # Leaves 7 s after the first one ends, back 2 s after the second
        # starts: entry delays 0 and 2 s, median 1 s.
        (
            [
                (PROGRAM, 1.0),
                (CB, 60.0),
                (PROGRAM, 187.0),
                (CB, 192.0),
                (PROGRAM, 300.0),
            ],
            1.0,
        ),
    ],
)
def test_exit_before_a_bridge_is_not_measured(
    recording_set: RecordingSet,
    script: list[tuple[State, float]],
    entry_median: float,
) -> None:
    # Labels 60 to 180 s and 190 to 300 s: a 10 s bridge.
    # Whatever the candidate does after 180 s, the first commercial break has
    # no exit delay and is left out of the exit count; the second is left on
    # time at 300 s. Entry into the second is still measured from 190 s.
    recording_set.add(
        "a.mp4", 3600.0, [("00:01:00", "00:03:00"), ("00:03:10", "00:05:00")]
    )
    candidate = FakeCandidate("fake", {"a.mp4": script})

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["exit_delay_within_limit"] == {
        "value": 1.0,
        "based_on": {"commercial_breaks": 1},
    }
    assert overall["exit_delay_median"] == {
        "value": 0.0,
        "based_on": {"commercial_breaks": 1},
    }
    assert overall["entry_delay_within_limit"] == {
        "value": 1.0,
        "based_on": {"commercial_breaks": 2},
    }
    assert overall["entry_delay_median"] == {
        "value": entry_median,
        "based_on": {"commercial_breaks": 2},
    }
    assert overall["missed_commercial_breaks"] == {
        "value": 0,
        "based_on": {"commercial_breaks": 2},
    }
    assert overall["false_flips_per_hour"]["value"] == 0.0


def test_changes_of_state_during_a_bridge_are_not_false_flips(
    recording_set: RecordingSet,
) -> None:
    # Labels 60 to 180 s and 190 to 300 s: a 10 s bridge. In the bridge the candidate
    # reports the program at 182 s, UNKNOWN at 184 s, a commercial break again
    # at 187 s (3 s before the next one starts), the program at 189.8 s and
    # the commercial break at 190.5 s. None of that is a false flip. The
    # UNKNOWN at 1000 s, long after the bridge, still is: 1 in 1 h.
    # Entry into the second commercial break is measured from 190 s, where
    # the state is the program: 0.5 s. With 0 s for the first, median 0.25 s.
    recording_set.add(
        "a.mp4", 3600.0, [("00:01:00", "00:03:00"), ("00:03:10", "00:05:00")]
    )
    candidate = FakeCandidate(
        "fake",
        {
            "a.mp4": [
                (PROGRAM, 1.0),
                (CB, 60.0),
                (PROGRAM, 182.0),
                (UNKNOWN, 184.0),
                (CB, 187.0),
                (PROGRAM, 189.8),
                (CB, 190.5),
                (PROGRAM, 300.0),
                (UNKNOWN, 1000.0),
                (PROGRAM, 1001.0),
            ]
        },
    )

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["false_flips_per_hour"] == {
        "value": 1.0,
        "based_on": {"hours": 1.0},
    }
    assert overall["entry_delay_median"] == {
        "value": 0.25,
        "based_on": {"commercial_breaks": 2},
    }
    assert overall["missed_commercial_breaks"]["value"] == 0


@pytest.mark.parametrize(
    ("next_start", "exits_counted", "false_flips"),
    [("00:01:15.4", 1, 0.0), ("00:01:15.5", 2, 1.0)],
)
def test_15_s_between_commercial_breaks_is_a_bridge_and_15_1_s_is_not(
    recording_set: RecordingSet,
    next_start: str,
    exits_counted: int,
    false_flips: float,
) -> None:
    # The first commercial break ends at 60.4 s. The candidate reports the
    # program at 62.4 s and a commercial break again at 72.4 s.
    # Next one at 75.4 s: 15.0 s of program between them, though float
    # arithmetic makes 75.4 - 60.4 a hair more. It is a bridge, forgiven:
    # only the second exit counts, and coming back early is no false flip.
    # Next one at 75.5 s: 15.1 s between them is no bridge, scored as ever.
    # Both exits count, and coming back 3.1 s early is a false flip.
    recording_set.add(
        "a.mp4", 3600.0, [("00:00:30", "00:01:00.4"), (next_start, "00:03:00")]
    )
    candidate = FakeCandidate(
        "fake",
        {
            "a.mp4": [
                (PROGRAM, 1.0),
                (CB, 30.0),
                (PROGRAM, 62.4),
                (CB, 72.4),
                (PROGRAM, 180.0),
            ]
        },
    )

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["exit_delay_within_limit"] == {
        "value": 1.0,
        "based_on": {"commercial_breaks": exits_counted},
    }
    assert overall["false_flips_per_hour"]["value"] == false_flips


def test_candidate_that_leaves_in_a_bridge_and_never_comes_back_misses_the_next(
    recording_set: RecordingSet,
) -> None:
    # Labels 60 to 180 s and 190 to 300 s: a 10 s bridge. The candidate reports
    # the program at 182 s and nothing after. Forgiving the bridge doesn't excuse
    # the second commercial break: it is missed, which counts as an entry
    # delay over 5 s. No exit is left to count: the first isn't measured and
    # the second was never entered.
    recording_set.add(
        "a.mp4", 3600.0, [("00:01:00", "00:03:00"), ("00:03:10", "00:05:00")]
    )
    candidate = FakeCandidate(
        "fake", {"a.mp4": [(PROGRAM, 1.0), (CB, 60.0), (PROGRAM, 182.0)]}
    )

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["missed_commercial_breaks"] == {
        "value": 1,
        "based_on": {"commercial_breaks": 2},
    }
    assert overall["entry_delay_within_limit"] == {
        "value": 0.5,
        "based_on": {"commercial_breaks": 2},
    }
    assert overall["exit_delay_within_limit"] == {
        "value": None,
        "based_on": {"commercial_breaks": 0},
    }
    assert overall["false_flips_per_hour"]["value"] == 0.0


def test_forgiving_a_bridge_stops_where_the_bridge_ends(
    recording_set: RecordingSet,
) -> None:
    # Labels 60 to 180 s and 190 to 300 s: a 10 s bridge. The candidate reports
    # the program at 182 s, then a commercial break at 189.7 s, which is
    # within 0.5 s of the labeled start and so on time: entry delay 0, and
    # settled from there. Dropping back to the program at 189.9 s is still in
    # the bridge and forgiven. UNKNOWN at 191 s is after the bridge: a false flip.
    recording_set.add(
        "a.mp4", 3600.0, [("00:01:00", "00:03:00"), ("00:03:10", "00:05:00")]
    )
    candidate = FakeCandidate(
        "fake",
        {
            "a.mp4": [
                (PROGRAM, 1.0),
                (CB, 60.0),
                (PROGRAM, 182.0),
                (CB, 189.7),
                (PROGRAM, 189.9),
                (UNKNOWN, 191.0),
                (CB, 192.0),
                (PROGRAM, 300.0),
            ]
        },
    )

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["false_flips_per_hour"]["value"] == 1.0
    assert overall["entry_delay_median"] == {
        "value": 0.0,
        "based_on": {"commercial_breaks": 2},
    }


def test_change_in_a_bridge_is_forgiven_even_before_a_very_short_commercial_break(
    recording_set: RecordingSet,
) -> None:
    # Labels 60 to 180 s and 190 to 190.3 s. The candidate leaves at 182 s and
    # reports a commercial break at 189.9 s, in the last moments of the bridge.
    # That is no false flip, even though 0.5 s before the second labeled end
    # is already past.
    recording_set.add(
        "a.mp4", 3600.0, [("00:01:00", "00:03:00"), ("00:03:10", "00:03:10.3")]
    )
    candidate = FakeCandidate(
        "fake",
        {
            "a.mp4": [
                (PROGRAM, 1.0),
                (CB, 60.0),
                (PROGRAM, 182.0),
                (CB, 189.9),
                (PROGRAM, 190.3),
            ]
        },
    )

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["false_flips_per_hour"]["value"] == 0.0


def test_two_bridges_in_a_row_are_both_forgiven(
    recording_set: RecordingSet,
) -> None:
    # Labels 60 to 120 s, 130 to 200 s and 210 to 300 s, with a 10 s bridge after
    # each of the first two. The candidate stays in the commercial break from
    # 60 s until 303 s. Only the last exit is measured: 3 s. All three are
    # entered on time.
    recording_set.add(
        "a.mp4",
        3600.0,
        [("00:01:00", "00:02:00"), ("00:02:10", "00:03:20"), ("00:03:30", "00:05:00")],
    )
    candidate = FakeCandidate(
        "fake", {"a.mp4": [(PROGRAM, 1.0), (CB, 60.0), (PROGRAM, 303.0)]}
    )

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["exit_delay_median"] == {
        "value": 3.0,
        "based_on": {"commercial_breaks": 1},
    }
    assert overall["entry_delay_median"] == {
        "value": 0.0,
        "based_on": {"commercial_breaks": 3},
    }
    assert overall["missed_commercial_breaks"]["value"] == 0
    assert overall["false_flips_per_hour"]["value"] == 0.0


def test_bridge_after_a_commercial_break_under_way_at_the_start(
    recording_set: RecordingSet,
) -> None:
    # Labels 0 to 60 s and 70 to 180 s. The candidate reports a commercial
    # break from 0 s and the program at 181 s. The first one has no entry
    # delay, being under way, and no exit delay, being before a bridge.
    # The second is entered at once and left 1 s late.
    recording_set.add(
        "a.mp4", 3600.0, [("00:00:00", "00:01:00"), ("00:01:10", "00:03:00")]
    )
    candidate = FakeCandidate("fake", {"a.mp4": [(CB, 0.0), (PROGRAM, 181.0)]})

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    one = {"commercial_breaks": 1}
    assert overall["entry_delay_median"] == {"value": 0.0, "based_on": one}
    assert overall["exit_delay_median"] == {"value": 1.0, "based_on": one}
    assert overall["missed_commercial_breaks"] == {
        "value": 0,
        "based_on": {"commercial_breaks": 2},
    }
    assert overall["false_flips_per_hour"]["value"] == 0.0


def test_bridge_comes_before_the_exit_rule_for_the_end_of_the_recording(
    recording_set: RecordingSet,
) -> None:
    # A 200 s recording labeled 60 to 196 s and 198 to 200 s. The first ends
    # in the last 5 s, where an exit counts only if the program is reported
    # before the recording ends, as it is here at 196.5 s. But a 2 s bridge
    # follows it, so its exit isn't counted at all. The second starts in the
    # last 5 s and is left out of every measure.
    recording_set.add(
        "a.mp4", 200.0, [("00:01:00", "00:03:16"), ("00:03:18", "00:03:20")]
    )
    candidate = FakeCandidate(
        "fake", {"a.mp4": [(PROGRAM, 1.0), (CB, 60.0), (PROGRAM, 196.5)]}
    )

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["exit_delay_within_limit"] == {
        "value": None,
        "based_on": {"commercial_breaks": 0},
    }
    assert overall["missed_commercial_breaks"] == {
        "value": 0,
        "based_on": {"commercial_breaks": 1},
    }


def test_commercial_break_missed_before_a_bridge_stays_missed(
    recording_set: RecordingSet,
) -> None:
    # Labels 60 to 180 s and 190 to 300 s. The candidate reports nothing but
    # the program until 192 s, so the first commercial break is missed. The
    # second is entered 2 s late and left on time; it is the only exit.
    recording_set.add(
        "a.mp4", 3600.0, [("00:01:00", "00:03:00"), ("00:03:10", "00:05:00")]
    )
    candidate = FakeCandidate(
        "fake", {"a.mp4": [(PROGRAM, 1.0), (CB, 192.0), (PROGRAM, 300.0)]}
    )

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["missed_commercial_breaks"] == {
        "value": 1,
        "based_on": {"commercial_breaks": 2},
    }
    assert overall["entry_delay_median"] == {
        "value": 2.0,
        "based_on": {"commercial_breaks": 1},
    }
    assert overall["exit_delay_median"] == {
        "value": 0.0,
        "based_on": {"commercial_breaks": 1},
    }
    assert overall["false_flips_per_hour"]["value"] == 0.0


def test_muting_measures_count_every_second_by_what_the_labels_say(
    recording_set: RecordingSet,
) -> None:
    # One commercial break, 60 to 180 s: station material from 60 to 70 s and
    # from 170 to 180 s, so commercials from 70 to 170 s. The rest, 3480 s, is
    # program.
    # The candidate reports the commercial break from 66 to 172 s, and again
    # from 200 to 203.5 s.
    # Station material heard: 60 to 66 s and 172 to 180 s, where UNKNOWN counts
    # like the program: 14 s of 20 s. Commercials heard: none of 100 s.
    # Program muted: 200 to 203.5 s.
    recording_set.add(
        "a.mp4",
        3600.0,
        [("00:01:00", "00:03:00")],
        station_material=[("00:01:00", "00:01:10"), ("00:02:50", "00:03:00")],
    )
    candidate = FakeCandidate(
        "fake",
        {
            "a.mp4": [
                (PROGRAM, 0.0),
                (CB, 66.0),
                (UNKNOWN, 172.0),
                (PROGRAM, 174.0),
                (CB, 200.0),
                (PROGRAM, 203.5),
            ]
        },
    )

    scorecard = recording_set.run(candidate)

    [scored] = scorecard["detectors"]
    overall = scored["overall"]
    assert overall["program_muted"] == {"value": 3.5, "based_on": {"seconds": 3480.0}}
    assert overall["commercials_heard"] == {
        "value": 0.0,
        "based_on": {"seconds": 100.0},
    }
    assert overall["station_material_heard"] == {
        "value": 14.0,
        "based_on": {"seconds": 20.0},
    }
    assert not set(MUTING_MEASURES) & set(scored["verdicts"])


def test_muting_measures_forgive_nothing_at_a_bridge(
    recording_set: RecordingSet,
) -> None:
    # Labels 60 to 180 s and 190 to 300 s: a 10 s bridge. The candidate stays
    # in the commercial break through it, which costs no delay and no false
    # flip, but the 10 s of program are muted all the same.
    recording_set.add(
        "a.mp4", 3600.0, [("00:01:00", "00:03:00"), ("00:03:10", "00:05:00")]
    )
    candidate = FakeCandidate(
        "fake", {"a.mp4": [(PROGRAM, 0.0), (CB, 60.0), (PROGRAM, 300.0)]}
    )

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["false_flips_per_hour"]["value"] == 0.0
    assert overall["program_muted"] == {"value": 10.0, "based_on": {"seconds": 3370.0}}
    assert overall["commercials_heard"] == {
        "value": 0.0,
        "based_on": {"seconds": 230.0},
    }


def test_muting_measures_stop_at_the_end_of_the_recording(
    recording_set: RecordingSet,
) -> None:
    # A 100.25 s recording whose label runs to 100.3 s, the length rounded up
    # to the next tenth: 40.25 s of commercials after 60 s of program. The
    # candidate enters at 61 s and never leaves.
    recording_set.add("a.mp4", 100.25, [("00:01:00", "00:01:40.3")])
    candidate = FakeCandidate("fake", {"a.mp4": [(PROGRAM, 0.0), (CB, 61.0)]})

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["program_muted"] == {"value": 0.0, "based_on": {"seconds": 60.0}}
    assert overall["commercials_heard"] == {
        "value": 1.0,
        "based_on": {"seconds": 40.25},
    }


def test_island_is_not_scored_as_a_commercial_break(
    recording_set: RecordingSet,
) -> None:
    # A commercial break from 60 to 180 s, and from 600 to 610 s a station ID
    # with program on both sides: an island. The candidate never reacts to
    # the island. That is no missed commercial break and no late entry, but
    # its 10 s of station material are heard.
    recording_set.add(
        "a.mp4",
        3600.0,
        [("00:01:00", "00:03:00"), ("00:10:00", "00:10:10")],
        station_material=[("00:10:00", "00:10:10")],
    )
    candidate = FakeCandidate(
        "fake", {"a.mp4": [(PROGRAM, 0.0), (CB, 60.0), (PROGRAM, 180.0)]}
    )

    scorecard = recording_set.run(candidate)

    [scored] = scorecard["detectors"]
    overall = scored["overall"]
    one = {"commercial_breaks": 1}
    assert overall["missed_commercial_breaks"] == {"value": 0, "based_on": one}
    assert overall["entry_delay_within_limit"] == {"value": 1.0, "based_on": one}
    assert overall["exit_delay_within_limit"] == {"value": 1.0, "based_on": one}
    assert overall["false_flips_per_hour"]["value"] == 0.0
    assert overall["station_material_heard"] == {
        "value": 10.0,
        "based_on": {"seconds": 10.0},
    }
    assert scored["verdict"] == "pass"


@pytest.mark.parametrize(
    ("script", "false_flips"),
    [
        # Enters 3 s into the island and is back 3 s after it ends.
        ([(PROGRAM, 0.0), (CB, 603.0), (PROGRAM, 613.0)], 0),
        # Enters 0.5 s before it starts and is back exactly 5 s after it ends.
        ([(PROGRAM, 0.0), (CB, 599.5), (PROGRAM, 615.0)], 0),
        # Passes through UNKNOWN on the way in: both changes are forgiven.
        ([(PROGRAM, 0.0), (UNKNOWN, 602.0), (CB, 603.0), (PROGRAM, 611.0)], 0),
        # Back 5.1 s after it ends: too late, so the change at 603 s counts.
        ([(PROGRAM, 0.0), (CB, 603.0), (PROGRAM, 615.1)], 1),
        # Never comes back.
        ([(PROGRAM, 0.0), (CB, 603.0)], 1),
        # Back 0.3 s before it ends, and still back at its end.
        ([(PROGRAM, 0.0), (CB, 603.0), (PROGRAM, 609.7)], 0),
        # Back 0.4 s before it ends, but in again 0.1 s before and stays in:
        # no way back, so both changes into it count.
        ([(PROGRAM, 0.0), (CB, 603.0), (PROGRAM, 609.6), (CB, 609.9)], 2),
        # Enters 0.6 s before it starts, outside the island.
        ([(PROGRAM, 0.0), (CB, 599.4), (PROGRAM, 613.0)], 1),
        # Enters 1 s after it has ended.
        ([(PROGRAM, 0.0), (CB, 611.0), (PROGRAM, 613.0)], 1),
    ],
)
def test_changes_during_an_island_are_forgiven_if_the_candidate_comes_back(
    recording_set: RecordingSet, script: list[tuple[State, float]], false_flips: int
) -> None:
    # An island from 600 to 610 s in an hour with no other commercial break.
    recording_set.add(
        "a.mp4",
        3600.0,
        [("00:10:00", "00:10:10")],
        station_material=[("00:10:00", "00:10:10")],
    )
    candidate = FakeCandidate("fake", {"a.mp4": script})

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["false_flips_per_hour"]["value"] == false_flips
    assert overall["missed_commercial_breaks"] == {
        "value": 0,
        "based_on": {"commercial_breaks": 0},
    }


def test_island_in_the_last_5_s_is_forgiven_without_coming_back(
    recording_set: RecordingSet,
) -> None:
    # The island runs from 3590 to 3597 s of 3600 s: there is no time left to
    # judge the way back on.
    recording_set.add(
        "a.mp4",
        3600.0,
        [("00:59:50", "00:59:57")],
        station_material=[("00:59:50", "00:59:57")],
    )
    candidate = FakeCandidate("fake", {"a.mp4": [(PROGRAM, 0.0), (CB, 3592.0)]})

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["false_flips_per_hour"]["value"] == 0.0


@pytest.mark.parametrize(
    ("end", "station_material", "scored"),
    [
        # 15 s of station material alone is an island.
        ("00:10:15", [("00:10:00", "00:10:15")], 0),
        # Two pieces can't touch, so they leave a commercial between them.
        ("00:10:15", [("00:10:00", "00:10:07"), ("00:10:07.1", "00:10:15")], 1),
        # 15.1 s is too long.
        ("00:10:15.1", [("00:10:00", "00:10:15.1")], 1),
        # 10 s with a commercial in it is a commercial break like any other.
        ("00:10:10", [("00:10:00", "00:10:05")], 1),
        ("00:10:10", [], 1),
    ],
)
def test_island_is_at_most_15_s_of_station_material_and_nothing_else(
    recording_set: RecordingSet,
    end: str,
    station_material: list[tuple[str, str]],
    scored: int,
) -> None:
    recording_set.add(
        "a.mp4", 3600.0, [("00:10:00", end)], station_material=station_material
    )
    candidate = FakeCandidate("fake", {"a.mp4": [(PROGRAM, 0.0)]})

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    assert overall["missed_commercial_breaks"] == {
        "value": scored,
        "based_on": {"commercial_breaks": scored},
    }


def test_program_between_a_commercial_break_and_an_island_is_not_a_bridge(
    recording_set: RecordingSet,
) -> None:
    # A commercial break from 60 to 180 s, 10 s of program, then an island
    # from 190 to 200 s. The candidate stays in the commercial break through
    # both and leaves at 201 s. With no scored commercial break after it, the
    # program is no bridge, so the exit is measured: 21 s late.
    recording_set.add(
        "a.mp4",
        3600.0,
        [("00:01:00", "00:03:00"), ("00:03:10", "00:03:20")],
        station_material=[("00:03:10", "00:03:20")],
    )
    candidate = FakeCandidate(
        "fake", {"a.mp4": [(PROGRAM, 0.0), (CB, 60.0), (PROGRAM, 201.0)]}
    )

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    one = {"commercial_breaks": 1}
    assert overall["exit_delay_within_limit"] == {"value": 0.0, "based_on": one}
    assert overall["exit_delay_median"] == {"value": 21.0, "based_on": one}
    assert overall["missed_commercial_breaks"] == {"value": 0, "based_on": one}


def test_program_on_both_sides_of_an_island_is_not_a_bridge(
    recording_set: RecordingSet,
) -> None:
    # Commercial breaks from 60 to 180 s and 195 to 300 s, with an island
    # from 185 to 190 s between them: 15 s from one to the other, but the
    # island splits it, so neither side is a bridge. The candidate stays in
    # from 60 to 301 s, so it is still in when the second one starts: the
    # first one's exit is measured, and over 5 s.
    recording_set.add(
        "a.mp4",
        3600.0,
        [("00:01:00", "00:03:00"), ("00:03:05", "00:03:10"), ("00:03:15", "00:05:00")],
        station_material=[("00:03:05", "00:03:10")],
    )
    candidate = FakeCandidate(
        "fake", {"a.mp4": [(PROGRAM, 0.0), (CB, 60.0), (PROGRAM, 301.0)]}
    )

    scorecard = recording_set.run(candidate)

    overall = scorecard["detectors"][0]["overall"]
    two = {"commercial_breaks": 2}
    assert overall["exit_delay_within_limit"] == {"value": 0.5, "based_on": two}
    assert overall["missed_commercial_breaks"] == {"value": 0, "based_on": two}
