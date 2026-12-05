"""join_logo_scp as a look-ahead detector.

The configured command runs join_logo_scp's whole pipeline on a recording, with
its default command script and settings, given the logo file for the
recording's channel: ``COMMAND RECORDING LOGO``, as ``tools/jlse-docker`` is
called. It writes its results to its working folder. ``obs_cut.avs`` lists the
parts of the recording join_logo_scp keeps, on one line::

    Trim(0,33337) ++ Trim(38284,40320) ++ Trim(43018,160110)

Each ``Trim`` gives a kept part's first and last frames, counted from 0. The
parts it cuts are its commercial breaks. ``obs_chapterexe.txt``, the silences
and scene changes chapter_exe found, ends with the recording's last frame::

    # SCPos:160110 160110
"""

import re
from pathlib import Path
from typing import NamedTuple

from tv_commercial_detector.detectors import DetectorError, Recording
from tv_commercial_detector.external_tool import OutputError, ToolOutput
from tv_commercial_detector.recording_set import logo_file

CUT_FILE_NAME = "obs_cut.avs"
"""The file listing the parts of the recording join_logo_scp keeps."""

CHAPTERS_FILE_NAME = "obs_chapterexe.txt"
"""The file chapter_exe writes, which ends with the recording's last frame."""

TRIM = re.compile(r"Trim\((\d+),(\d+)\)")
"""One kept part: its first and last frames, counted from 0."""

LAST_FRAME = re.compile(r"# SCPos:(\d+) \d+")
"""The chapters file's last line: the recording's last frame, twice."""


class KeptPart(NamedTuple):
    """A part of a recording join_logo_scp keeps, both frames included."""

    first: int
    last: int


class JoinLogoScpAdapter:
    """How to call join_logo_scp's pipeline and read the cut list it writes.

    Parameters
    ----------
    data_folder : Path
        The data folder, which holds each channel's logo file.
    """

    accepted_exit_codes: frozenset[int] = frozenset()
    """Only 0: the pipeline's command exits with an error when a step failed."""

    def __init__(self, data_folder: Path) -> None:
        self.data_folder = data_folder

    def other_inputs(self, recording: Recording) -> dict[str, str]:
        """Name the logo file the pipeline is given, so a change of it is noticed.

        Output saved from looking for one channel's logo says nothing about a
        recording of another channel, for example once a label file's channel
        is corrected. The file is named, not read: after remaking a logo file
        under the same name, ask for a rerun.

        Parameters
        ----------
        recording : Recording
            The recording to analyze.

        Returns
        -------
        dict[str, str]
            The logo file's name, such as ``NTV.lgd``.

        Raises
        ------
        DetectorError
            If the recording's channel has no logo file.
        """
        return {"logo_file": self._logo_file(recording).name}

    def arguments(self, recording: Recording, output_folder: Path) -> list[str]:
        """Return the pipeline's arguments: the recording, then its channel's logo file.

        Parameters
        ----------
        recording : Recording
            The recording to analyze.
        output_folder : Path
            The folder the pipeline runs in and writes its results to; unused.

        Returns
        -------
        list[str]
            The arguments.

        Raises
        ------
        DetectorError
            If the recording's channel has no logo file.
        """
        return [str(recording.path), str(self._logo_file(recording))]

    def _logo_file(self, recording: Recording) -> Path:
        """Return the logo file for a recording's channel.

        Parameters
        ----------
        recording : Recording
            The recording to analyze.

        Returns
        -------
        Path
            The logo file's absolute path, since the pipeline runs in its
            output folder.

        Raises
        ------
        DetectorError
            If the channel has no logo file.
        """
        logo = logo_file(self.data_folder, recording.channel).absolute()
        if not logo.is_file():
            raise DetectorError(
                f"no logo file for the channel {recording.channel}: make one with "
                "the make-logo command"
            )
        return logo

    def read_output(self, recording: Recording, output_folder: Path) -> ToolOutput:
        """Read the commercial breaks from join_logo_scp's cut list.

        A commercial break runs from the frame after one kept part's last frame
        to the next kept part's first frame. Whatever comes before the first
        kept part is a commercial break too, and so is whatever comes after
        the last one, up to the recording's last frame as chapter_exe gives it.

        Parameters
        ----------
        recording : Recording
            The recording join_logo_scp analyzed; unused.
        output_folder : Path
            The folder the pipeline wrote its results to.

        Returns
        -------
        ToolOutput
            The commercial breaks in frames from the start of the recording.
            join_logo_scp reports no frame rate.

        Raises
        ------
        OutputError
            If the cut list keeps nothing or isn't what join_logo_scp writes,
            or the chapters file doesn't end with the recording's last frame.
        OSError
            If either file is missing or can't be opened.
        UnicodeDecodeError
            If either file isn't text.
        """
        kept = _kept_parts(output_folder / CUT_FILE_NAME)
        last_frame = _last_frame(output_folder / CHAPTERS_FILE_NAME)
        if kept[-1].last > last_frame:
            raise OutputError(
                f"{CUT_FILE_NAME} keeps frames up to {kept[-1].last}, past the "
                f"recording's last frame, {last_frame}"
            )
        # Each commercial break as its first frame and the first frame after it.
        starts = [0, *(part.last + 1 for part in kept)]
        ends = [*(part.first for part in kept), last_frame + 1]
        return ToolOutput(
            tuple(
                (start, end)
                for start, end in zip(starts, ends, strict=True)
                if start < end
            )
        )


def _kept_parts(path: Path) -> list[KeptPart]:
    """Read the parts of a recording join_logo_scp keeps from its cut list.

    Parameters
    ----------
    path : Path
        The cut list.

    Returns
    -------
    list[KeptPart]
        The kept parts in order, their frames counted from 0. There is at
        least one.

    Raises
    ------
    OutputError
        If the list keeps nothing, isn't one line of ``Trim(first,last)`` parts
        joined by ``++``, or its parts overlap or aren't in order.
    """
    lines = path.read_text().splitlines()
    if not lines or lines == [""]:
        # join_logo_scp writes a blank line when it keeps nothing. Its own
        # pipeline fails on that line, so this isn't read as one long
        # commercial break either.
        raise OutputError(f"{path.name} lists no parts to keep")
    if len(lines) > 1:
        raise OutputError(
            f"{path.name} has {len(lines)} lines, not the one line join_logo_scp writes"
        )
    kept: list[KeptPart] = []
    for number, part in enumerate(lines[0].split(" ++ "), start=1):
        trim = TRIM.fullmatch(part)
        if trim is None:
            raise OutputError(
                f"part {number} of {path.name} isn't a Trim(first,last): {part!r}"
            )
        first, last = int(trim.group(1)), int(trim.group(2))
        if last < first:
            raise OutputError(
                f"part {number} of {path.name} ends before it starts: {part!r}"
            )
        if kept and first <= kept[-1].last:
            raise OutputError(
                f"part {number} of {path.name} starts before part {number - 1} "
                f"has ended: {part!r}"
            )
        kept.append(KeptPart(first, last))
    return kept


def _last_frame(path: Path) -> int:
    """Read a recording's last frame from the end of chapter_exe's output.

    Parameters
    ----------
    path : Path
        The chapters file.

    Returns
    -------
    int
        The last frame, counted from 0.

    Raises
    ------
    OutputError
        If the file is empty or doesn't end with the line chapter_exe writes
        once it has read the whole recording.
    """
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines:
        raise OutputError(f"{path.name} is empty")
    last_line = LAST_FRAME.fullmatch(lines[-1])
    if last_line is None:
        raise OutputError(
            f"{path.name} doesn't end with the recording's last frame: {lines[-1]!r}"
        )
    return int(last_line.group(1))
