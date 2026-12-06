"""Finding the transitions in a recording, for the labeling page to stop on.

A transition is a picture change that falls in a short silence. Japanese
broadcasts move between commercials, and in and out of a commercial break, that
way, and so do programs now and then. The labeling page jumps to them so a mark
lands on the right picture without stepping there by hand. A transition says
nothing about what is on air: that stays the labeler's call.

ffmpeg does the measuring, in one pass over the recording: how much each picture
differs from the one before, and where the sound goes silent.
"""

import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

MEASURED_SIZE = (160, 90)
"""Width and height the picture is shrunk to before it is compared."""

SILENCE_BELOW_DB = -50
"""Sound quieter than this, in dB below full scale, counts as silence."""

SILENCE_AT_LEAST_SECONDS = 0.1
"""How long the sound has to stay that quiet to count as a silence."""

SILENCE_SLACK_SECONDS = 0.25
"""How far outside a silence a picture change may sit and still belong to it:
the sound of a commercial often starts or stops a few pictures off its edge."""

TRANSITION_SCORE = 0.05
"""How much a picture has to differ from the one before, from 0 to 1, to be a
transition when it falls in a silence."""

TRANSITIONS_APART_SECONDS = 0.3
"""Picture changes in a silence that follow each other more closely than this
count as one transition, at the strongest of them: a commercial often ends on a
burst of quick cuts, and only its last one is the commercial's edge."""

PICTURE_CHANGE_SCORE = 0.1
"""How much a picture has to differ from the one before to be a picture change
anywhere else."""

_UNREADABLE = "ffmpeg printed a line that can't be read"

MICROSECONDS = 1_000_000
"""ffmpeg is told to count each picture's time in millionths of a second
(``settb=AVTB``), so its time comes as a whole number and is never rounded."""

ROUNDED_BY_MORE_THAN_SECONDS = 0.001
"""A printed time further than this from the whole-number one means ffmpeg
rounds the times it prints, as versions before 7.0 do past 10,000 seconds."""

Silence = tuple[float, float]
"""The start and end of one silence, in seconds from the start of the recording."""


class TransitionError(Exception):
    """A recording's transitions couldn't be found."""


@dataclass(frozen=True)
class Transitions:
    """Where the picture changes in one recording.

    Both lists hold picture numbers, counted from 0, in rising order. Each is
    the first picture after the change.
    """

    transitions: list[int]
    """The picture changes that fall in a silence: of several in quick
    succession, the strongest."""

    picture_changes: list[int]
    """Every picture change, the transitions among them."""


@dataclass(frozen=True)
class Measurements:
    """What ffmpeg measured in one recording."""

    scores: np.ndarray
    """How much each picture differs from the one before, from 0 to 1, by
    picture number."""

    silences: list[Silence]
    """Every silence, in rising order."""


TransitionFinder = Callable[[Path, float], Transitions]
"""Finds the transitions in a recording, given its frame rate."""


def settings() -> dict[str, object]:
    """Return the settings transitions are found with.

    Saved next to found transitions, so they are found again when a setting
    changes.

    Returns
    -------
    dict[str, object]
        Each setting by name.
    """
    return {
        "measured_size": list(MEASURED_SIZE),
        "silence_below_db": SILENCE_BELOW_DB,
        "silence_at_least_seconds": SILENCE_AT_LEAST_SECONDS,
        "silence_slack_seconds": SILENCE_SLACK_SECONDS,
        "transition_score": TRANSITION_SCORE,
        "transitions_apart_seconds": TRANSITIONS_APART_SECONDS,
        "picture_change_score": PICTURE_CHANGE_SCORE,
    }


def ffmpeg_transitions(recording: Path, frame_rate: float) -> Transitions:
    """Find the transitions in a recording, measuring it with ffmpeg.

    Takes about a minute per hour of recording.

    Parameters
    ----------
    recording : Path
        The recording.
    frame_rate : float
        The recording's frame rate, in pictures per second.

    Returns
    -------
    Transitions
        The recording's transitions and picture changes.

    Raises
    ------
    TransitionError
        If ffmpeg can't be run or measures nothing.
    """
    return find_transitions(measure(recording, frame_rate), frame_rate)


def measure(recording: Path, frame_rate: float) -> Measurements:
    """Measure a recording's picture changes and silences with ffmpeg.

    Parameters
    ----------
    recording : Path
        The recording.
    frame_rate : float
        The recording's frame rate, in pictures per second.

    Returns
    -------
    Measurements
        Every picture's score and every silence.

    Raises
    ------
    TransitionError
        If ffmpeg can't be run or measures nothing.
    """
    width, height = MEASURED_SIZE
    # ffmpeg writes its measurements to two files, named without a folder so no
    # path has to be escaped inside the filter: it runs in a folder of its own.
    filters = (
        f"[0:v:0]settb=AVTB,scale={width}:{height}:flags=fast_bilinear,"
        "select='gte(scene,0)',metadata=print:file=pictures.txt[pictures];"
        f"[0:a:0]silencedetect=noise={SILENCE_BELOW_DB}dB:"
        f"d={SILENCE_AT_LEAST_SECONDS},ametadata=print:file=sound.txt[sound]"
    )
    command = [
        "ffmpeg", "-v", "error", "-nostdin",
        "-i", str(recording.resolve()),
        "-filter_complex", filters,
        "-map", "[pictures]", "-f", "null", "-",
        "-map", "[sound]", "-f", "null", "-",
    ]  # fmt: skip
    with tempfile.TemporaryDirectory() as folder:
        try:
            subprocess.run(
                command,
                check=True,
                cwd=folder,
                stdin=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
        except OSError as error:
            raise TransitionError(f"ffmpeg couldn't be run: {error}") from error
        except subprocess.CalledProcessError as error:
            said = error.stderr.decode(errors="replace").strip().splitlines()
            raise TransitionError(
                f"ffmpeg failed: {said[-1] if said else error}"
            ) from error
        pictures = Path(folder, "pictures.txt").read_text(encoding="utf-8")
        sound = Path(folder, "sound.txt").read_text(encoding="utf-8")
    scores = read_scores(pictures, frame_rate)
    if not len(scores):
        raise TransitionError("ffmpeg measured no pictures")
    return Measurements(scores=scores, silences=read_silences(sound))


def read_scores(text: str, frame_rate: float) -> np.ndarray:
    """Read every picture's score from what ffmpeg's ``metadata`` filter printed.

    A picture is numbered by its time, as the labeling page numbers it, not by
    its place in the file, so a recording that skips a picture stays in step.
    The time is read from the whole number of millionths of a second, not from
    the seconds printed beside it, which an older ffmpeg rounds.

    Parameters
    ----------
    text : str
        Pairs of lines such as ``frame:2 pts:66733 pts_time:0.066733`` and
        ``lavfi.scene_score=0.002417``, with ``pts`` in millionths of a second.
    frame_rate : float
        The recording's frame rate, in pictures per second.

    Returns
    -------
    np.ndarray
        The score of each picture, by picture number; 0 for a skipped one. Of
        two pictures that land on one number, the higher score is kept.

    Raises
    ------
    TransitionError
        If a line can't be read, or the printed seconds show that ffmpeg rounds
        the times it prints. It prints silences the same way, and those have no
        whole-number time to fall back on, so they would be off by up to 0.05 s.
    """
    numbers: list[int] = []
    values: list[float] = []
    pts: int | None = None
    try:
        for line in text.splitlines():
            if line.startswith("frame:"):
                pts = int(line.split("pts:", 1)[1].split()[0])
                printed = float(line.rsplit("pts_time:", 1)[1])
                if abs(printed - pts / MICROSECONDS) > ROUNDED_BY_MORE_THAN_SECONDS:
                    raise TransitionError(
                        f"this ffmpeg rounds the times it prints ({printed} s "
                        f"for {pts / MICROSECONDS} s), so silences past 10,000 "
                        "s would be found in the wrong place: use ffmpeg 7.0 "
                        "or later"
                    )
            elif line.startswith("lavfi.scene_score=") and pts is not None:
                numbers.append(round(pts * frame_rate / MICROSECONDS))
                values.append(float(line.split("=", 1)[1]))
                pts = None
    except (IndexError, ValueError) as error:
        raise TransitionError(f"{_UNREADABLE}: {line}") from error
    if not numbers or min(numbers) < 0:
        return np.zeros(0)
    scores = np.zeros(max(numbers) + 1)
    np.maximum.at(scores, numbers, values)
    return scores


def read_silences(text: str) -> list[Silence]:
    """Read the silences from what ffmpeg's ``ametadata`` filter printed.

    Parameters
    ----------
    text : str
        Lines such as ``lavfi.silence_start=19.988729`` and
        ``lavfi.silence_end=20.216125``, among others.

    Returns
    -------
    list[Silence]
        Every silence, in rising order. One still running when the recording
        stops has no end in the text, and ends at infinity here.

    Raises
    ------
    TransitionError
        If a line can't be read.
    """
    silences: list[Silence] = []
    start: float | None = None
    try:
        for line in text.splitlines():
            if line.startswith("lavfi.silence_start="):
                start = float(line.split("=", 1)[1])
            elif line.startswith("lavfi.silence_end=") and start is not None:
                silences.append((start, float(line.split("=", 1)[1])))
                start = None
    except ValueError as error:
        raise TransitionError(f"{_UNREADABLE}: {line}") from error
    if start is not None:
        silences.append((start, float("inf")))
    return sorted(silences)


def find_transitions(measurements: Measurements, frame_rate: float) -> Transitions:
    """Pick the transitions and picture changes out of a recording's measurements.

    Parameters
    ----------
    measurements : Measurements
        Every picture's score and every silence.
    frame_rate : float
        The recording's frame rate, in pictures per second.

    Returns
    -------
    Transitions
        The recording's transitions and picture changes.
    """
    scores = measurements.scores
    quiet = np.zeros(len(scores), dtype=bool)
    slack = SILENCE_SLACK_SECONDS
    for start, end in measurements.silences:
        first = max(0, int(np.ceil((start - slack) * frame_rate)))
        last = min(len(scores) - 1.0, np.floor((end + slack) * frame_rate))
        quiet[first : int(last) + 1] = True
    in_silence = _peaks(np.where(quiet, scores, 0.0), TRANSITION_SCORE)
    transitions = _strongest_of_each_burst(
        in_silence, scores, TRANSITIONS_APART_SECONDS * frame_rate
    )
    changes = sorted(set(in_silence) | set(_peaks(scores, PICTURE_CHANGE_SCORE)))
    return Transitions(transitions=transitions, picture_changes=changes)


def _strongest_of_each_burst(
    pictures: list[int], scores: np.ndarray, apart: float
) -> list[int]:
    """Keep one picture of every burst: the one with the highest score.

    Parameters
    ----------
    pictures : list[int]
        Picture numbers, in rising order.
    scores : np.ndarray
        The score of each picture, by picture number.
    apart : float
        Pictures that follow each other by this many pictures or fewer are in
        the same burst.

    Returns
    -------
    list[int]
        The picture numbers kept, in rising order; the first of a burst's
        pictures if several tie.
    """
    if not pictures:
        return []
    numbers = np.array(pictures)
    bursts = np.split(numbers, np.flatnonzero(np.diff(numbers) > apart) + 1)
    return [int(burst[np.argmax(scores[burst])]) for burst in bursts]


def _peaks(scores: np.ndarray, at_least: float) -> list[int]:
    """List the pictures where the score peaks at or above a level.

    A run of pictures in a row at or above the level, as a fade or a camera
    flash makes, counts once: at its highest score, the first if several tie.

    Parameters
    ----------
    scores : np.ndarray
        The score of each picture, by picture number.
    at_least : float
        The level.

    Returns
    -------
    list[int]
        The picture numbers, in rising order.
    """
    high = np.flatnonzero(scores >= at_least)
    if not len(high):
        return []
    runs = np.split(high, np.flatnonzero(np.diff(high) > 1) + 1)
    return [int(run[np.argmax(scores[run])]) for run in runs]
