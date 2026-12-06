"""Tests for finding transitions in what ffmpeg measured.

They work on the text ffmpeg prints and on made-up measurements, so they need
neither ffmpeg nor a real recording.
"""

from pathlib import Path

import numpy as np
import pytest

from tv_commercial_detector import transitions
from tv_commercial_detector.transitions import (
    Measurements,
    TransitionError,
    find_transitions,
    measure,
    read_scores,
    read_silences,
)

FRAME_RATE = 30000 / 1001


def measurements(
    scores: dict[int, float], silences: list[tuple[float, float]], pictures: int = 300
) -> Measurements:
    """Make measurements that are 0 everywhere but at the pictures given."""
    values = np.zeros(pictures)
    for number, score in scores.items():
        values[number] = score
    return Measurements(scores=values, silences=silences)


def test_it_reads_each_pictures_score_by_its_time() -> None:
    text = (
        "frame:0    pts:0       pts_time:0\n"
        "lavfi.scene_score=0.000000\n"
        "frame:1    pts:33367   pts_time:0.033367\n"
        "lavfi.scene_score=0.105574\n"
        # The recording skips picture 2: the next one printed is picture 3.
        "frame:2    pts:100100  pts_time:0.1001\n"
        "lavfi.scene_score=0.5\n"
    )

    scores = read_scores(text, FRAME_RATE)

    assert scores.tolist() == [0.0, 0.105574, 0.0, 0.5]


def test_pictures_past_10000_seconds_keep_their_own_numbers() -> None:
    # Pictures 299711 to 299713, which an ffmpeg that rounds would all print
    # as 10000.4 s.
    text = (
        "frame:299711 pts:10000356967 pts_time:10000.356967\n"
        "lavfi.scene_score=0.01\n"
        "frame:299712 pts:10000390333 pts_time:10000.390333\n"
        "lavfi.scene_score=0.9\n"
        "frame:299713 pts:10000423700 pts_time:10000.4237\n"
        "lavfi.scene_score=0.02\n"
    )

    scores = read_scores(text, FRAME_RATE)

    assert len(scores) == 299714
    assert scores[299711:].tolist() == [0.01, 0.9, 0.02]


def test_an_ffmpeg_that_rounds_the_times_it_prints_is_an_error() -> None:
    text = "frame:299712 pts:10000390333 pts_time:10000.4\nlavfi.scene_score=0.9\n"

    with pytest.raises(TransitionError, match="use ffmpeg 7.0 or later"):
        read_scores(text, FRAME_RATE)


def test_two_pictures_on_one_number_keep_the_higher_score() -> None:
    text = (
        "frame:0 pts:0 pts_time:0\nlavfi.scene_score=0.8\n"
        "frame:1 pts:1000 pts_time:0.001\nlavfi.scene_score=0.1\n"
    )

    assert read_scores(text, FRAME_RATE).tolist() == [0.8]


def test_no_printed_pictures_gives_no_scores() -> None:
    assert len(read_scores("", FRAME_RATE)) == 0


def test_a_score_line_that_cant_be_read_is_an_error() -> None:
    text = "frame:0 pts:0 pts_time:0\nlavfi.scene_score=high\n"

    with pytest.raises(TransitionError, match="lavfi.scene_score=high"):
        read_scores(text, FRAME_RATE)


def test_it_reads_the_silences_and_lets_the_last_one_run_on() -> None:
    text = (
        "frame:941  pts:963520  pts_time:20.073333\n"
        "lavfi.silence_start=19.988729\n"
        "frame:947  pts:969664  pts_time:20.201333\n"
        "lavfi.silence_end=20.216125\n"
        "lavfi.silence_duration=0.227396\n"
        "frame:8663 pts:8870848 pts_time:184.809333\n"
        "lavfi.silence_start=184.718\n"
    )

    assert read_silences(text) == [(19.988729, 20.216125), (184.718, float("inf"))]


def test_a_picture_change_in_a_silence_is_a_transition() -> None:
    found = find_transitions(
        measurements({90: 0.8, 200: 0.8}, [(2.9, 3.4)]), frame_rate=30.0
    )

    assert found.transitions == [90]
    assert found.picture_changes == [90, 200]


def test_a_faint_picture_change_counts_only_in_a_silence() -> None:
    found = find_transitions(
        measurements({90: 0.07, 200: 0.07}, [(2.9, 3.4)]), frame_rate=30.0
    )

    assert found.transitions == [90]
    assert found.picture_changes == [90]


def test_a_picture_change_just_outside_a_silence_still_belongs_to_it() -> None:
    # The silence runs from picture 90 to picture 105, and the slack is 0.25 s:
    # 7 pictures at 30 a second, so 8 pictures off is too far.
    found = find_transitions(
        measurements(
            {82: 0.8, 83: 0.0, 84: 0.8, 112: 0.8, 113: 0.0, 114: 0.8}, [(3.0, 3.5)]
        ),
        frame_rate=30.0,
    )

    assert found.transitions == [84, 112]
    assert found.picture_changes == [82, 84, 112, 114]


def test_a_run_of_changing_pictures_counts_once_at_its_strongest() -> None:
    fade = {100: 0.2, 101: 0.3, 102: 0.6, 103: 0.3, 105: 0.4}

    found = find_transitions(measurements(fade, [(3.5, 3.6)]), frame_rate=30.0)

    assert found.picture_changes == [102, 105]


def test_a_burst_of_picture_changes_in_a_silence_is_one_transition() -> None:
    # Quick cuts in the last half second of a commercial, then its edge at 120.
    burst = {100: 0.2, 104: 0.08, 111: 0.14, 120: 0.76}

    found = find_transitions(measurements(burst, [(3.2, 4.2)]), frame_rate=30.0)

    assert found.transitions == [120]
    assert found.picture_changes == [100, 104, 111, 120]


def test_picture_changes_a_little_further_apart_are_transitions_of_their_own() -> None:
    # 0.3 s is 9 pictures at 30 a second: 10 pictures apart is two transitions.
    found = find_transitions(
        measurements({120: 0.76, 130: 0.98}, [(3.8, 4.5)]), frame_rate=30.0
    )

    assert found.transitions == [120, 130]


def test_a_silence_running_past_the_end_reaches_the_last_picture() -> None:
    found = find_transitions(
        measurements({299: 0.8}, [(9.0, float("inf"))]), frame_rate=30.0
    )

    assert found.transitions == [299]


def test_no_silences_means_no_transitions() -> None:
    found = find_transitions(measurements({90: 0.8}, []), frame_rate=30.0)

    assert found.transitions == []
    assert found.picture_changes == [90]


def test_measuring_fails_clearly_when_ffmpeg_cant_be_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def no_ffmpeg(*args: object, **kwargs: object) -> None:
        raise FileNotFoundError("ffmpeg")

    monkeypatch.setattr(transitions.subprocess, "run", no_ffmpeg)

    with pytest.raises(TransitionError, match="ffmpeg couldn't be run"):
        measure(tmp_path / "a.mp4", FRAME_RATE)
