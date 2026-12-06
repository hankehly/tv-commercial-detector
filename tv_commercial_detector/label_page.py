"""The labeling page: a local web page for marking commercial breaks by hand.

``prepare`` puts everything the page needs in the data folder's ``label-page/``
folder: the page itself, a small picture of each recording every ten seconds,
each recording's transitions, and a data file naming the recordings. The page
plays the recordings from the ``recordings/`` folder beside it, so it only works
from there.

Nothing here is tracked: the pictures and transitions come from the recordings.
"""

import json
import shutil
import subprocess
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from loguru import logger

from tv_commercial_detector import transitions
from tv_commercial_detector.labels import find_label_files, read_label_file
from tv_commercial_detector.media_probe import MediaProbe, ProbeError
from tv_commercial_detector.recording_set import listed_recordings
from tv_commercial_detector.transitions import (
    TransitionError,
    TransitionFinder,
    Transitions,
    ffmpeg_transitions,
)

PAGE_SOURCE = Path(__file__).with_name("label_page.html")
"""The page, as tracked in the repository."""

FOLDER_NAME = "label-page"
"""The folder inside the data folder that holds the prepared page."""

PICTURE_EVERY_SECONDS = 10
"""How far apart the pictures the page shows are."""

PICTURE_SIZE = (192, 108)
"""Width and height of each picture, in pixels."""

PictureMaker = Callable[[Path, int, Path], None]
"""Saves the picture a recording shows at a number of seconds into a file."""


class PictureError(Exception):
    """A picture couldn't be taken from a recording."""


@dataclass(frozen=True)
class PageRecording:
    """One recording as the page needs to know it."""

    file_name: str
    fingerprint: str
    length_seconds: float
    frame_rate: float
    channel: str
    transitions: Transitions

    @property
    def frame_count(self) -> int:
        """How many pictures the recording holds, from its length."""
        return round(self.length_seconds * self.frame_rate)

    @property
    def picture_count(self) -> int:
        """How many pictures the page shows: the last sits inside the recording."""
        return int((self.length_seconds - 1) // PICTURE_EVERY_SECONDS) + 1

    def as_json(self) -> dict[str, object]:
        """Return the recording under the names the page reads."""
        return {
            "file": self.file_name,
            "fp": self.fingerprint,
            "length": self.length_seconds,
            "fps": self.frame_rate,
            "frames": self.frame_count,
            "thumbs": self.picture_count,
            "channel": self.channel,
            "transitions": self.transitions.transitions,
            "changes": self.transitions.picture_changes,
        }


@dataclass
class PageReport:
    """What preparing the page did."""

    page: Path
    recordings: list[PageRecording] = field(default_factory=list)
    pictures_made: int = 0
    transitions_found: int = 0
    """How many recordings had their transitions found this time."""
    warnings: list[str] = field(default_factory=list)


def ffmpeg_picture(recording: Path, seconds: int, target: Path) -> None:
    """Save the picture a recording shows at ``seconds``, with ffmpeg.

    Parameters
    ----------
    recording : Path
        The recording.
    seconds : int
        The position, in seconds from the start of the recording.
    target : Path
        The JPEG file to write.

    Raises
    ------
    PictureError
        If ffmpeg can't be run or writes no picture.
    """
    width, height = PICTURE_SIZE
    command = [
        "ffmpeg", "-v", "error", "-y",
        "-ss", str(seconds), "-i", str(recording),
        "-frames:v", "1", "-an",
        "-vf", f"scale={width}:{height}",
        "-q:v", "6", str(target),
    ]  # fmt: skip
    try:
        subprocess.run(command, check=True, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.CalledProcessError) as error:
        raise PictureError(str(error)) from error
    if not target.is_file() or not target.stat().st_size:
        raise PictureError(f"ffmpeg wrote no picture for {seconds} s")


def prepare(
    data_folder: Path,
    recording_list: Path,
    labels_folder: Path,
    probe: MediaProbe,
    make_picture: PictureMaker = ffmpeg_picture,
    find_transitions: TransitionFinder = ffmpeg_transitions,
) -> PageReport:
    """Put the labeling page and what it needs in the data folder.

    Every listed recording found in the data folder gets its pictures and has
    its transitions found. What is already there is kept, so a second run only
    makes what is missing.

    Parameters
    ----------
    data_folder : Path
        The data folder; recordings are read from its ``recordings/`` folder.
    recording_list : Path
        The CSV list of recordings.
    labels_folder : Path
        The folder of label files, read for each recording's channel.
    probe : MediaProbe
        Reads each recording's frame rate.
    make_picture : PictureMaker
        Saves one picture of a recording.
    find_transitions : TransitionFinder
        Finds a recording's transitions.

    Returns
    -------
    PageReport
        The page's path, the recordings on it and anything left out.

    Raises
    ------
    ValueError
        If the list of recordings can't be read.
    """
    folder = data_folder / FOLDER_NAME
    report = PageReport(page=folder / "label.html")
    channels = _labeled_channels(labels_folder)
    for entry in listed_recordings(recording_list):
        path = data_folder / "recordings" / entry.file_name
        if not path.is_file():
            report.warnings.append(f"{entry.file_name}: not in the data folder")
            continue
        try:
            frame_rate = probe.probe(path).frame_rate
        except ProbeError as error:
            report.warnings.append(f"{entry.file_name}: {error}")
            continue
        if not frame_rate:
            report.warnings.append(f"{entry.file_name}: no frame rate could be read")
            continue
        saved = folder / "transitions" / f"{path.stem}.json"
        found = _saved_transitions(saved, entry.fingerprint)
        if found is None:
            logger.info(
                f"Finding the transitions in {entry.file_name} "
                "(about a minute per hour of recording)"
            )
            try:
                found = find_transitions(path, frame_rate)
            except TransitionError as error:
                report.warnings.append(
                    f"{entry.file_name}: its transitions couldn't be found, so "
                    f"the page can't jump to them: {error}"
                )
                found = Transitions(transitions=[], picture_changes=[])
            else:
                _save_transitions(saved, entry.fingerprint, found)
                report.transitions_found += 1
        recording = PageRecording(
            file_name=entry.file_name,
            fingerprint=entry.fingerprint,
            length_seconds=entry.length_seconds,
            frame_rate=frame_rate,
            channel=channels.get(entry.fingerprint, ""),
            transitions=found,
        )
        made, failed = _make_pictures(
            path, recording.picture_count, folder / "thumbs" / path.stem, make_picture
        )
        report.pictures_made += made
        if failed:
            report.warnings.append(
                f"{entry.file_name}: {failed} of {recording.picture_count} "
                "pictures couldn't be made"
            )
        report.recordings.append(recording)

    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(PAGE_SOURCE, report.page)
    data = {
        "thumbEvery": PICTURE_EVERY_SECONDS,
        "channels": _known_channels(data_folder, channels),
        "recordings": [recording.as_json() for recording in report.recordings],
    }
    (folder / "recordings.js").write_text(
        f"window.LABEL_PAGE_DATA = {json.dumps(data, ensure_ascii=False, indent=1)};\n",
        encoding="utf-8",
    )
    return report


def _saved_transitions(path: Path, fingerprint: str) -> Transitions | None:
    """Read the transitions found for a recording on an earlier run.

    Parameters
    ----------
    path : Path
        The file they were saved in.
    fingerprint : str
        The recording's fingerprint.

    Returns
    -------
    Transitions | None
        The saved transitions, or ``None`` if there are none, they are for a
        recording with another fingerprint, they were found with other settings,
        or the file can't be read. They are then found again.
    """
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        if (
            saved["recording"] != fingerprint
            or saved["found_with"] != transitions.settings()
        ):
            return None
        found = Transitions(
            transitions=[int(n) for n in saved["transitions"]],
            picture_changes=[int(n) for n in saved["picture_changes"]],
        )
    except OSError, ValueError, KeyError, TypeError:
        return None
    return found


def _save_transitions(path: Path, fingerprint: str, found: Transitions) -> None:
    """Save the transitions found for a recording, for later runs.

    Parameters
    ----------
    path : Path
        The file to save them in.
    fingerprint : str
        The recording's fingerprint.
    found : Transitions
        The transitions.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    saved = {
        "recording": fingerprint,
        "found_with": transitions.settings(),
        "transitions": found.transitions,
        "picture_changes": found.picture_changes,
    }
    path.write_text(json.dumps(saved), encoding="utf-8")


def _make_pictures(
    recording: Path, count: int, folder: Path, make_picture: PictureMaker
) -> tuple[int, int]:
    """Make the pictures of one recording that aren't there yet.

    Parameters
    ----------
    recording : Path
        The recording.
    count : int
        How many pictures it should have.
    folder : Path
        Where its pictures go, named ``0000.jpg`` upwards.
    make_picture : PictureMaker
        Saves one picture.

    Returns
    -------
    tuple[int, int]
        How many pictures were made, and how many couldn't be.
    """
    folder.mkdir(parents=True, exist_ok=True)

    def make(index: int) -> bool | None:
        target = folder / f"{index:04d}.jpg"
        if target.is_file() and target.stat().st_size:
            return None
        try:
            make_picture(recording, index * PICTURE_EVERY_SECONDS, target)
        except PictureError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(make, range(count)))
    return results.count(True), results.count(False)


def _labeled_channels(labels_folder: Path) -> dict[str, str]:
    """Read the channel each label file gives its recording.

    Parameters
    ----------
    labels_folder : Path
        The folder of label files.

    Returns
    -------
    dict[str, str]
        Channel by recording fingerprint, for label files that could be read.
    """
    channels: dict[str, str] = {}
    for path in find_label_files(labels_folder):
        label_file = read_label_file(path).label_file
        if label_file is not None:
            channels[label_file.recording] = label_file.channel
    return channels


def _known_channels(data_folder: Path, labeled: dict[str, str]) -> list[str]:
    """List the channels to suggest: those with a logo file or a label file.

    Parameters
    ----------
    data_folder : Path
        The data folder; logo files are read from its ``logos/`` folder.
    labeled : dict[str, str]
        Channel by recording fingerprint, from the label files.

    Returns
    -------
    list[str]
        The channel names, sorted.
    """
    logos = data_folder / "logos"
    with_logo = {path.stem for path in logos.glob("*.lgd")} if logos.is_dir() else set()
    return sorted(with_logo | set(labeled.values()))
