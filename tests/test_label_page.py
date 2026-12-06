"""Tests for preparing the labeling page.

A fake picture maker and a fake transition finder stand in for ffmpeg, so the
tests need neither ffmpeg nor a real recording. They check what ends up in the
data folder's
``label-page/`` folder. The page itself is checked by hand in a browser with
``tools/check-label-page.mjs``.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from recording_sets import RecordingSet

from tv_commercial_detector import cli, transitions
from tv_commercial_detector.cli import main
from tv_commercial_detector.label_page import PAGE_SOURCE, PictureError, prepare
from tv_commercial_detector.settings import DATA_FOLDER_VARIABLE
from tv_commercial_detector.transitions import TransitionError, Transitions


@dataclass
class FakePictures:
    """Stands in for ffmpeg: writes a few bytes and notes what was asked for."""

    asked_for: list[tuple[str, int]] = field(default_factory=list)
    failing_seconds: set[int] = field(default_factory=set)

    def __call__(self, recording: Path, seconds: int, target: Path) -> None:
        """Note the picture asked for and write a placeholder for it."""
        self.asked_for.append((recording.name, seconds))
        if seconds in self.failing_seconds:
            raise PictureError("no picture")
        target.write_bytes(b"a picture")


@dataclass
class FakeTransitions:
    """Stands in for ffmpeg: gives every recording the same transitions."""

    found: Transitions = field(
        default_factory=lambda: Transitions(
            transitions=[450, 900], picture_changes=[120, 450, 900]
        )
    )
    asked_for: list[tuple[str, float]] = field(default_factory=list)
    failing: set[str] = field(default_factory=set)

    def __call__(self, recording: Path, frame_rate: float) -> Transitions:
        """Note the recording asked about and give its transitions."""
        self.asked_for.append((recording.name, frame_rate))
        if recording.name in self.failing:
            raise TransitionError("ffmpeg failed: no sound in it")
        return self.found


def page_data(folder: Path) -> dict:
    """Read the data file written for the page."""
    text = (folder / "recordings.js").read_text(encoding="utf-8")
    prefix = "window.LABEL_PAGE_DATA = "
    assert text.startswith(prefix)
    return json.loads(text.removeprefix(prefix).rstrip().removesuffix(";"))


def prepare_set(
    recording_set: RecordingSet,
    pictures: FakePictures,
    finder: FakeTransitions | None = None,
):
    """Prepare the page for a recording set."""
    return prepare(
        recording_set.data_folder,
        recording_set.recording_list,
        recording_set.labels_folder,
        recording_set.probe(),
        pictures,
        finder or FakeTransitions(),
    )


def test_it_puts_the_page_its_data_and_a_picture_every_ten_seconds_in_the_data_folder(
    recording_set: RecordingSet,
) -> None:
    recording_set.add("ntv.mp4", 95.5, [], channel="NTV", frame_rate=30.0)
    pictures = FakePictures()

    report = prepare_set(recording_set, pictures)

    folder = recording_set.data_folder / "label-page"
    assert report.page == folder / "label.html"
    assert report.page.read_bytes() == PAGE_SOURCE.read_bytes()
    assert report.warnings == []
    assert report.pictures_made == 10
    assert sorted(pictures.asked_for) == [("ntv.mp4", s) for s in range(0, 100, 10)]
    assert sorted(p.name for p in (folder / "thumbs" / "ntv").iterdir()) == [
        f"{i:04d}.jpg" for i in range(10)
    ]
    data = page_data(folder)
    assert data["thumbEvery"] == 10
    assert data["channels"] == ["NTV"]
    [recording] = data["recordings"]
    assert recording["file"] == "ntv.mp4"
    assert len(recording["fp"]) == 64
    assert recording | {"fp": ""} == {
        "file": "ntv.mp4",
        "fp": "",
        "length": 95.5,
        "fps": 30.0,
        "frames": 2865,
        "thumbs": 10,
        "channel": "NTV",
        "transitions": [450, 900],
        "changes": [120, 450, 900],
    }


def test_the_last_picture_sits_a_second_inside_the_recording(
    recording_set: RecordingSet,
) -> None:
    recording_set.add("a.mp4", 90.5, [], frame_rate=30.0)
    pictures = FakePictures()

    prepare_set(recording_set, pictures)

    assert max(seconds for _, seconds in pictures.asked_for) == 80


def test_a_second_run_only_makes_the_pictures_that_are_missing(
    recording_set: RecordingSet,
) -> None:
    recording_set.add("a.mp4", 55.0, [], frame_rate=30.0)
    prepare_set(recording_set, FakePictures())
    (recording_set.data_folder / "label-page" / "thumbs" / "a" / "0003.jpg").unlink()
    again = FakePictures()

    report = prepare_set(recording_set, again)

    assert again.asked_for == [("a.mp4", 30)]
    assert report.pictures_made == 1


def test_a_second_run_keeps_the_transitions_already_found(
    recording_set: RecordingSet,
) -> None:
    recording_set.add("a.mp4", 55.0, [], frame_rate=30.0)
    recording_set.add("b.mp4", 55.0, [], frame_rate=25.0)
    first = FakeTransitions()
    report = prepare_set(recording_set, FakePictures(), first)
    assert first.asked_for == [("a.mp4", 30.0), ("b.mp4", 25.0)]
    assert report.transitions_found == 2
    (recording_set.data_folder / "label-page" / "transitions" / "b.json").unlink()
    again = FakeTransitions()

    report = prepare_set(recording_set, FakePictures(), again)

    assert again.asked_for == [("b.mp4", 25.0)]
    assert report.transitions_found == 1
    data = page_data(recording_set.data_folder / "label-page")
    assert [r["transitions"] for r in data["recordings"]] == [[450, 900], [450, 900]]


def test_transitions_are_found_again_for_a_changed_recording_or_other_settings(
    recording_set: RecordingSet, monkeypatch: pytest.MonkeyPatch
) -> None:
    recording_set.add("a.mp4", 55.0, [], frame_rate=30.0)
    recording_set.add("b.mp4", 55.0, [], frame_rate=30.0)
    prepare_set(recording_set, FakePictures())
    saved = recording_set.data_folder / "label-page" / "transitions" / "a.json"
    saved.write_text(saved.read_text().replace('"recording": "', '"recording": "0'))
    changed = FakeTransitions()

    prepare_set(recording_set, FakePictures(), changed)

    assert changed.asked_for == [("a.mp4", 30.0)]

    monkeypatch.setattr(transitions, "TRANSITION_SCORE", 0.5)
    retuned = FakeTransitions()

    prepare_set(recording_set, FakePictures(), retuned)

    assert retuned.asked_for == [("a.mp4", 30.0), ("b.mp4", 30.0)]


def test_a_recording_whose_transitions_cant_be_found_stays_on_the_page(
    recording_set: RecordingSet,
) -> None:
    recording_set.add("a.mp4", 55.0, [], frame_rate=30.0)

    report = prepare_set(
        recording_set, FakePictures(), FakeTransitions(failing={"a.mp4"})
    )

    assert report.warnings == [
        "a.mp4: its transitions couldn't be found, so the page can't jump to "
        "them: ffmpeg failed: no sound in it"
    ]
    assert report.transitions_found == 0
    [recording] = page_data(recording_set.data_folder / "label-page")["recordings"]
    assert recording["transitions"] == []
    assert recording["changes"] == []
    later = FakeTransitions()

    prepare_set(recording_set, FakePictures(), later)

    assert later.asked_for == [("a.mp4", 30.0)]


def test_an_unlabeled_recording_has_no_channel_and_logo_files_are_suggested(
    recording_set: RecordingSet,
) -> None:
    recording_set.add("a.mp4", 30.0, [], channel="TBS", frame_rate=30.0)
    for label_file in recording_set.labels_folder.iterdir():
        label_file.unlink()
    logos = recording_set.data_folder / "logos"
    logos.mkdir()
    (logos / "TV Asahi.lgd").write_bytes(b"a logo file")
    (logos / "TV Asahi.png").write_bytes(b"a picture of it")

    prepare_set(recording_set, FakePictures())

    data = page_data(recording_set.data_folder / "label-page")
    assert data["recordings"][0]["channel"] == ""
    assert data["channels"] == ["TV Asahi"]


def test_recordings_that_cant_be_shown_are_left_out_with_a_warning(
    recording_set: RecordingSet,
) -> None:
    recording_set.add("gone.mp4", 30.0, [], frame_rate=30.0)
    recording_set.add("no-rate.mp4", 30.0, [])
    recording_set.add("fine.mp4", 30.0, [], frame_rate=30.0)
    (recording_set.data_folder / "recordings" / "gone.mp4").unlink()

    report = prepare_set(recording_set, FakePictures())

    assert [r.file_name for r in report.recordings] == ["fine.mp4"]
    assert report.warnings == [
        "gone.mp4: not in the data folder",
        "no-rate.mp4: no frame rate could be read",
    ]


def test_pictures_that_cant_be_made_are_counted_in_a_warning(
    recording_set: RecordingSet,
) -> None:
    recording_set.add("a.mp4", 55.0, [], frame_rate=30.0)

    report = prepare_set(recording_set, FakePictures(failing_seconds={20, 40}))

    assert report.pictures_made == 4
    assert report.warnings == ["a.mp4: 2 of 6 pictures couldn't be made"]
    assert [r.file_name for r in report.recordings] == ["a.mp4"]


def test_an_unreadable_list_of_recordings_is_an_error(
    recording_set: RecordingSet,
) -> None:
    recording_set.recording_list.write_text("wrong,header\n")

    with pytest.raises(ValueError, match="header must be"):
        prepare_set(recording_set, FakePictures())


def test_the_command_says_which_page_to_open(
    recording_set: RecordingSet, monkeypatch: pytest.MonkeyPatch, log: list[str]
) -> None:
    recording_set.add("a.mp4", 30.0, [], frame_rate=30.0)
    monkeypatch.setenv(DATA_FOLDER_VARIABLE, str(recording_set.data_folder))
    monkeypatch.setattr(cli.settings, "RECORDING_LIST", recording_set.recording_list)
    monkeypatch.setattr(cli.settings, "LABELS_FOLDER", recording_set.labels_folder)
    monkeypatch.setattr(cli, "Ffprobe", recording_set.probe)
    monkeypatch.setattr(cli.label_page, "ffmpeg_picture", FakePictures())
    monkeypatch.setattr(cli.label_page, "ffmpeg_transitions", FakeTransitions())

    exit_code = main(["label-page"])

    page = recording_set.data_folder / "label-page" / "label.html"
    assert exit_code == 0
    assert page.is_file()
    assert "INFO Prepared 1 recording (3 new pictures)" in log
    assert f"INFO Open {page} in Chrome to label them" in log


def test_the_command_fails_when_no_recording_could_be_prepared(
    recording_set: RecordingSet, monkeypatch: pytest.MonkeyPatch, log: list[str]
) -> None:
    recording_set.add("a.mp4", 30.0, [], frame_rate=30.0)
    (recording_set.data_folder / "recordings" / "a.mp4").unlink()
    monkeypatch.setenv(DATA_FOLDER_VARIABLE, str(recording_set.data_folder))
    monkeypatch.setattr(cli.settings, "RECORDING_LIST", recording_set.recording_list)
    monkeypatch.setattr(cli.settings, "LABELS_FOLDER", recording_set.labels_folder)
    monkeypatch.setattr(cli, "Ffprobe", recording_set.probe)

    exit_code = main(["label-page"])

    assert exit_code == 1
    assert "WARNING a.mp4: not in the data folder" in log
    assert "ERROR No listed recording could be prepared, so there is no page" in log
