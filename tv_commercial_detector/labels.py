"""Label files: one recording's channel and commercial breaks, written by hand.

A label file is TOML, tracked in the repository and named after its recording
for people's convenience. It belongs to its recording by fingerprint::

    recording = "a24b31a34ad5c13200e232abee93f71390f1b71d468464719e85f26221ed91fd"
    channel = "TBS"
    commercial_breaks = [
      { start = "00:12:03.2", end = "00:15:13" },
    ]
    station_material = [
      { start = "00:15:03", end = "00:15:13" },
    ]

A commercial break is a continuous run of commercials and station material.
``station_material`` marks the parts of the commercial breaks that are station
material; the rest of each commercial break is commercials. Times are written
``hh:mm:ss``, optionally with tenths, in any order.
"""

import math
import re
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from operator import attrgetter
from pathlib import Path

_TIME = re.compile(r"(\d{1,2}):([0-5]\d):([0-5]\d)(\.\d)?", re.ASCII)

_FINGERPRINT = re.compile(r"[0-9a-f]{64}")

_TIME_HINT = "write times in quotes as hh:mm:ss or hh:mm:ss.d"

_FIELDS = ("recording", "channel", "commercial_breaks", "station_material")


@dataclass(frozen=True)
class CommercialBreak:
    """One labeled commercial break, as written and in seconds.

    ``number`` is its position in its list in the label file, counting from 1,
    and the ``*_text`` fields are its times as written, so messages can point
    to it.
    """

    number: int
    start_text: str
    end_text: str
    start_seconds: float
    end_seconds: float

    noun = "commercial break"
    """What messages call one of these."""

    plural = "commercial breaks"
    """What messages call several of these."""

    touching = "a commercial break is one continuous run, so join them"
    """What messages say about two of these that touch."""

    example = '[{ start = "00:12:03.2", end = "00:15:03" }]'
    """How the list of these is written, for messages."""

    @property
    def span(self) -> str:
        """Its start and end as written, for messages."""
        return f"{self.start_text} to {self.end_text}"

    @property
    def name(self) -> str:
        """How messages refer to this one."""
        return _describe(self.noun, self.number, self.start_text, self.end_text)


@dataclass(frozen=True)
class StationMaterial(CommercialBreak):
    """One labeled stretch of station material, as written and in seconds.

    It lies inside one commercial break, and may fill it.
    """

    noun = "station material"
    plural = "station material stretches"
    touching = "touching station material is one stretch, so join them"
    example = '[{ start = "00:15:03", end = "00:15:13" }]'


@dataclass(frozen=True)
class LabelFile:
    """A label file that could be read: its recording, channel and labels.

    ``commercial_breaks`` holds the commercial breaks and ``station_material``
    the stretches of station material inside them, each sorted by start.
    """

    path: Path
    recording: str
    channel: str
    commercial_breaks: tuple[CommercialBreak, ...]
    station_material: tuple[StationMaterial, ...] = ()

    def station_material_in(
        self, commercial_break: CommercialBreak
    ) -> tuple[StationMaterial, ...]:
        """Return the station material inside one commercial break.

        Parameters
        ----------
        commercial_break : CommercialBreak
            One of this label file's commercial breaks.

        Returns
        -------
        tuple[StationMaterial, ...]
            The stretches of station material inside it, sorted by start.
        """
        return tuple(
            stretch
            for stretch in self.station_material
            if _inside(stretch, commercial_break)
        )

    def problems_against(self, length_seconds: float) -> list[str]:
        """Check the commercial breaks against the recording's length.

        Parameters
        ----------
        length_seconds : float
            The recording's length, from the list of recordings.

        Returns
        -------
        list[str]
            A message for each commercial break running past the end. A
            commercial break may end at the length rounded up to the next tenth
            of a second, the last time a labeler can write.
        """
        last_tenth = math.ceil(round(length_seconds * 10, 6))
        return [
            f"{commercial_break.name}: runs past the end of the recording at "
            f"{_format_length(length_seconds)}"
            for commercial_break in sorted(
                self.commercial_breaks, key=attrgetter("number")
            )
            if round(commercial_break.end_seconds * 10) > last_tenth
        ]


@dataclass(frozen=True)
class LabelFileReading:
    """What could be read from one label file.

    ``recording`` is the fingerprint whenever it can be read, so the file can
    still be checked against the list of recordings and the other label files
    when something else in it is wrong. ``label_file`` is set only when nothing
    in the file is wrong.
    """

    recording: str | None
    label_file: LabelFile | None
    problems: list[str]


def find_label_files(labels_folder: Path) -> list[Path]:
    """Find the label files: every TOML file directly inside a folder.

    Parameters
    ----------
    labels_folder : Path
        The folder holding the label files.

    Returns
    -------
    list[Path]
        The label files, sorted by name; empty if the folder doesn't exist.
    """
    if not labels_folder.is_dir():
        return []
    return sorted(
        path
        for path in labels_folder.iterdir()
        if path.is_file() and path.suffix.lower() == ".toml"
    )


def read_label_file(path: Path) -> LabelFileReading:
    """Read a label file, collecting every problem found inside it.

    Parameters
    ----------
    path : Path
        The label file.

    Returns
    -------
    LabelFileReading
        The fingerprint if it can be read, the label file if nothing in it is
        wrong, and a message for each problem found in it.
    """
    try:
        with path.open("rb") as f:
            fields = tomllib.load(f)
    except OSError as e:
        return LabelFileReading(None, None, [f"can't be read: {e.strerror or e}"])
    except UnicodeDecodeError:
        return LabelFileReading(None, None, ["not UTF-8 text; save it as UTF-8"])
    except tomllib.TOMLDecodeError as e:
        return LabelFileReading(None, None, [f"not valid TOML: {e}"])

    known = f"{', '.join(_FIELDS[:-1])} and {_FIELDS[-1]}"
    problems = [
        f"unknown field {name}; the fields are {known}"
        for name in fields
        if name not in _FIELDS
    ]
    recording = _read_recording(fields.get("recording"), problems)
    channel = _read_channel(fields.get("channel"), problems)
    commercial_breaks, all_read = _read_stretches(
        CommercialBreak, fields.get("commercial_breaks", []), problems
    )
    station_material, _ = _read_stretches(
        StationMaterial, fields.get("station_material", []), problems
    )
    if all_read:
        problems.extend(_outside(station_material, commercial_breaks))
    if problems or recording is None or channel is None:
        return LabelFileReading(recording, None, problems)
    label_file = LabelFile(
        path=path,
        recording=recording,
        channel=channel,
        commercial_breaks=tuple(commercial_breaks),
        station_material=tuple(station_material),
    )
    return LabelFileReading(recording, label_file, problems)


def _read_stretches[Stretch: CommercialBreak](
    kind: type[Stretch], entries: object, problems: list[str]
) -> tuple[list[Stretch], bool]:
    """Read one list of a label file: its commercial breaks or station material.

    Parameters
    ----------
    kind : type[Stretch]
        What the list holds.
    entries : object
        The field as TOML gave it, or an empty list if it is missing.
    problems : list[str]
        Receives a message if the field isn't a list, and for each entry that
        can't be read, overlaps another or touches one.

    Returns
    -------
    tuple[list[Stretch], bool]
        The entries that could be read, sorted by start, and whether that is
        all of them.
    """
    field_name = "station_material" if kind is StationMaterial else "commercial_breaks"
    if not isinstance(entries, list):
        problems.append(f"{field_name} must be a list like {kind.example}")
        return [], False
    stretches = []
    for number, entry in enumerate(entries, start=1):
        stretch = _read_stretch(kind, number, entry, problems)
        if stretch is not None:
            stretches.append(stretch)
    stretches.sort(key=attrgetter("start_seconds"))
    problems.extend(_overlaps(stretches))
    return stretches, len(stretches) == len(entries)


def _read_recording(value: object, problems: list[str]) -> str | None:
    """Read the ``recording`` field: the recording's fingerprint.

    Parameters
    ----------
    value : object
        The field as TOML gave it, or ``None`` if it is missing.
    problems : list[str]
        Receives a message if it isn't a fingerprint in quotes: 64 lower-case
        hex digits, as the list of recordings writes it.

    Returns
    -------
    str | None
        The fingerprint, or ``None`` if it can't be read.
    """
    if not isinstance(value, str) or not value:
        problems.append(
            "recording must be the recording's fingerprint, in quotes, copied from "
            "the list of recordings"
        )
        return None
    if not _FINGERPRINT.fullmatch(value):
        problems.append(
            f"recording {value!r} isn't a fingerprint: 64 lower-case hex digits, "
            "copied from the list of recordings"
        )
        return None
    return value


def channel_problem(channel: str) -> str | None:
    """Say why a channel can't be used as written, if it can't.

    A channel names its logo file, so it must work as a file name.

    Parameters
    ----------
    channel : str
        The channel, as written in a label file or given to ``make-logo``.

    Returns
    -------
    str | None
        The problem, or ``None`` if there is none.
    """
    if not channel.strip():
        return "channel must be the channel's name, in quotes"
    if channel != channel.strip():
        return "channel can't start or end with a space"
    if "/" in channel or "\\" in channel:
        return "channel can't contain / or \\, since it names the channel's logo file"
    return None


def _read_channel(value: object, problems: list[str]) -> str | None:
    """Read the ``channel`` field, which also names the channel's logo file.

    Parameters
    ----------
    value : object
        The field as TOML gave it, or ``None`` if it is missing.
    problems : list[str]
        Receives a message if it isn't a name in quotes, starts or ends with a
        space, or can't name a file.

    Returns
    -------
    str | None
        The channel, or ``None`` if it can't be read.
    """
    if not isinstance(value, str):
        problems.append("channel must be the channel's name, in quotes")
        return None
    problem = channel_problem(value)
    if problem:
        problems.append(problem)
        return None
    return value


def _overlaps(stretches: Sequence[CommercialBreak]) -> list[str]:
    """Find commercial breaks, or stretches of station material, that overlap or touch.

    Parameters
    ----------
    stretches : Sequence[CommercialBreak]
        The commercial breaks or the station material, sorted by start.

    Returns
    -------
    list[str]
        A message for each one that overlaps or touches an earlier one, naming
        the earlier one that ends last.
    """
    problems = []
    latest: CommercialBreak | None = None
    for stretch in stretches:
        if latest is not None and stretch.start_seconds <= latest.end_seconds:
            pair = (
                f"{stretch.plural} {latest.number} ({latest.span}) and "
                f"{stretch.number} ({stretch.span})"
            )
            if stretch.start_seconds < latest.end_seconds:
                problems.append(f"{pair} overlap")
            else:
                problems.append(f"{pair} touch; {stretch.touching}")
        if latest is None or stretch.end_seconds > latest.end_seconds:
            latest = stretch
    return problems


def _inside(stretch: StationMaterial, commercial_break: CommercialBreak) -> bool:
    """Tell whether station material lies inside a commercial break.

    Parameters
    ----------
    stretch : StationMaterial
        The station material.
    commercial_break : CommercialBreak
        The commercial break.

    Returns
    -------
    bool
        ``True`` if it starts no earlier and ends no later, to the microsecond
        so float noise can't push a shared edge outside.
    """
    return (
        round(stretch.start_seconds - commercial_break.start_seconds, 6) >= 0
        and round(commercial_break.end_seconds - stretch.end_seconds, 6) >= 0
    )


def _outside(
    station_material: Sequence[StationMaterial],
    commercial_breaks: Sequence[CommercialBreak],
) -> list[str]:
    """Find station material that isn't inside a commercial break.

    Parameters
    ----------
    station_material : Sequence[StationMaterial]
        The station material.
    commercial_breaks : Sequence[CommercialBreak]
        Every commercial break in the label file.

    Returns
    -------
    list[str]
        A message for each stretch no commercial break holds, in the order
        the label file lists them.
    """
    return [
        f"{stretch.name}: isn't inside a commercial break; station material is "
        "part of a commercial break, so mark the commercial break around it"
        for stretch in sorted(station_material, key=attrgetter("number"))
        if not any(
            _inside(stretch, commercial_break) for commercial_break in commercial_breaks
        )
    ]


def _read_stretch[Stretch: CommercialBreak](
    kind: type[Stretch], number: int, entry: object, problems: list[str]
) -> Stretch | None:
    """Read one commercial break or stretch of station material from a label file.

    Parameters
    ----------
    kind : type[Stretch]
        Which of the two it is.
    number : int
        Its position in its list in the label file, counting from 1.
    entry : object
        Its fields as TOML gave them; anything but a table with a start and an
        end is a problem.
    problems : list[str]
        Receives a message for each time that can't be read, or for an end
        that isn't after the start.

    Returns
    -------
    Stretch | None
        The commercial break or station material, or ``None`` if it has a
        problem.
    """
    if not isinstance(entry, dict) or set(entry) != {"start", "end"}:
        problems.append(
            f"{kind.noun} {number} must have a start and an end, and nothing else"
        )
        return None
    start, end = entry["start"], entry["end"]
    start_text, end_text = str(start), str(end)
    name = _describe(kind.noun, number, start_text, end_text)
    seconds = {}
    for field_name, value in (("start", start), ("end", end)):
        seconds[field_name] = _seconds(value)
        if seconds[field_name] is None:
            problems.append(
                f"{name}: can't read the {field_name} {value}; {_TIME_HINT}"
            )
    if seconds["start"] is None or seconds["end"] is None:
        return None
    if seconds["end"] <= seconds["start"]:
        problems.append(f"{name}: doesn't end after it starts")
        return None
    return kind(number, start_text, end_text, seconds["start"], seconds["end"])


def _seconds(value: object) -> float | None:
    """Turn a time written ``hh:mm:ss`` or ``hh:mm:ss.d`` into seconds.

    Parameters
    ----------
    value : object
        The time as TOML gave it; only a string can be read.

    Returns
    -------
    float | None
        The time in seconds, or ``None`` if it can't be read.
    """
    match = _TIME.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        return None
    hours, minutes, seconds, tenths = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + int(seconds) + float(tenths or 0)


def _describe(noun: str, number: int, start_text: str, end_text: str) -> str:
    """Name a labeled stretch for messages, by its number and times as written.

    Parameters
    ----------
    noun : str
        What it is: ``commercial break`` or ``station material``.
    number : int
        Its position in its list in the label file, counting from 1.
    start_text : str
        Its start as written.
    end_text : str
        Its end as written.

    Returns
    -------
    str
        For example ``commercial break 2 (00:12:03.2 to 00:15:03)``.
    """
    return f"{noun} {number} ({start_text} to {end_text})"


def _format_length(seconds: float) -> str:
    """Write a length in seconds as ``hh:mm:ss.fff``.

    Parameters
    ----------
    seconds : float
        The length in seconds.

    Returns
    -------
    str
        The length, to the millisecond.
    """
    milliseconds = round(seconds * 1000)
    hours, rest = divmod(milliseconds, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    return f"{hours:02d}:{minutes:02d}:{rest / 1000:06.3f}"
