"""The recording set: recordings in the data folder and the list that describes them.

The list of recordings is a CSV file in the repository with one row per
recording: its file name, size in bytes, fingerprint (the SHA-256 hash of the
file, in hex) and length in seconds. The recordings themselves are every MP4
file directly inside the data folder's ``recordings/`` folder.
"""

import csv
import hashlib
import io
import math
from dataclasses import dataclass, field
from pathlib import Path

from tv_commercial_detector.labels import LabelFile, find_label_files, read_label_file
from tv_commercial_detector.media_probe import MediaProbe, ProbeError, ProbeResult

LIST_COLUMNS = ("file_name", "size_bytes", "fingerprint", "length_seconds")

LOGO_SUFFIX = ".lgd"
"""The extension of logo files, which live in the data folder's ``logos/`` folder."""

LENGTH_TOLERANCE_SECONDS = 1.0
"""How far a listed length may be from the probed length before it's an error."""


@dataclass(frozen=True)
class ListEntry:
    """One row of the list of recordings."""

    file_name: str
    size_bytes: int
    fingerprint: str
    length_seconds: float

    def as_row(self) -> str:
        """Write this entry as a row of the list of recordings.

        Returns
        -------
        str
            The row, without a line ending, with the length to milliseconds.
        """
        row = io.StringIO()
        csv.writer(row, lineterminator="").writerow(
            [
                self.file_name,
                self.size_bytes,
                self.fingerprint,
                f"{self.length_seconds:.3f}",
            ]
        )
        return row.getvalue()


@dataclass(frozen=True)
class LabeledRecording:
    """A listed recording found in the recordings folder, with a usable label file.

    ``frame_rate`` is its video's frames per second as the media probe
    reported it, or ``None`` when the probe couldn't tell.
    """

    path: Path
    entry: ListEntry
    label_file: LabelFile
    frame_rate: float | None = None

    @property
    def hours(self) -> float:
        """The recording's length in hours, from the list of recordings."""
        return self.entry.length_seconds / 3600


@dataclass(frozen=True)
class Problem:
    """One error or warning, naming what it is about."""

    subject: str
    message: str


@dataclass
class ValidationReport:
    """The outcome of validating a recording set.

    ``recording_count`` and ``total_length_seconds`` cover the listed recordings
    found in the data folder; ``skipped_count`` counts the recordings skipped for
    not being listed, and ``unlabeled_count`` those skipped for having no usable
    label file. ``channels``, ``commercial_break_count`` and
    ``station_material_count`` cover the
    label files without errors; ``channels_without_logo`` lists those channels
    with no logo file. ``labeled`` holds the listed recordings found in the
    recordings folder that have a usable label file, sorted by file name.
    """

    errors: list[Problem] = field(default_factory=list)
    warnings: list[Problem] = field(default_factory=list)
    recording_count: int = 0
    skipped_count: int = 0
    unlabeled_count: int = 0
    total_length_seconds: float = 0.0
    channels: list[str] = field(default_factory=list)
    commercial_break_count: int = 0
    station_material_count: int = 0
    channels_without_logo: list[str] = field(default_factory=list)
    labeled: list[LabeledRecording] = field(default_factory=list)

    @property
    def hours(self) -> float:
        """Total length of the checked recordings, in hours."""
        return self.total_length_seconds / 3600


class _ListError(Exception):
    """The list of recordings cannot be read."""


def validate(
    data_folder: Path, recording_list: Path, labels_folder: Path, probe: MediaProbe
) -> ValidationReport:
    """Check the recordings in ``data_folder`` and their labels.

    The label files are checked against the list of recordings even when the
    data folder is missing or holds no recordings, for example while the drive
    holding it is unplugged.

    Parameters
    ----------
    data_folder : Path
        The data folder; its ``recordings/`` folder holds the recordings.
    recording_list : Path
        The CSV list of recordings.
    labels_folder : Path
        The folder holding the label files.
    probe : MediaProbe
        Reports each recording's tracks and length.

    Returns
    -------
    ValidationReport
        Every error and warning found, with a summary of the recordings.
    """
    report = ValidationReport()
    recordings: list[Path] = []
    recordings_folder = data_folder / "recordings"
    if not data_folder.is_dir():
        report.errors.append(Problem(str(data_folder), "data folder does not exist"))
    else:
        recordings = _find_recordings(recordings_folder)
        if not recordings:
            report.errors.append(
                Problem(str(recordings_folder), "no MP4 recordings found")
            )

    try:
        rows = _read_list(recording_list)
    except _ListError as e:
        report.errors.append(Problem(str(recording_list), str(e)))
        return report
    entries = _unique_entries(rows, report)

    found = {path.name: path for path in recordings}
    if recordings:
        for name in entries:
            if name not in found:
                report.errors.append(
                    Problem(name, "listed but missing from the recordings folder")
                )

    frame_rates: dict[str, float | None] = {}
    for path in recordings:
        entry = entries.get(path.name)
        if entry is None:
            _warn_unlisted(path, entries, probe, report)
        else:
            frame_rates[path.name] = _check_listed(path, entry, probe, report)

    _check_labels(labels_folder, list(entries.values()), found, frame_rates, report)
    report.channels_without_logo = [
        channel
        for channel in report.channels
        if not logo_file(data_folder, channel).is_file()
    ]
    return report


def listed_recordings(recording_list: Path) -> list[ListEntry]:
    """Read the list of recordings, for commands that only need its rows.

    Parameters
    ----------
    recording_list : Path
        The CSV list of recordings.

    Returns
    -------
    list[ListEntry]
        Every row, in order.

    Raises
    ------
    ValueError
        If the file is missing, its header is wrong, or a row can't be read.
    """
    try:
        return _read_list(recording_list)
    except _ListError as error:
        raise ValueError(str(error)) from error


def logo_file(data_folder: Path, channel: str) -> Path:
    """Return where a channel's logo file belongs for join_logo_scp.

    Parameters
    ----------
    data_folder : Path
        The data folder.
    channel : str
        The channel, as written in the label files.

    Returns
    -------
    Path
        ``logos/<channel>.lgd`` inside the data folder.
    """
    return data_folder / "logos" / f"{channel}{LOGO_SUFFIX}"


def _check_labels(
    labels_folder: Path,
    listed: list[ListEntry],
    found: dict[str, Path],
    frame_rates: dict[str, float | None],
    report: ValidationReport,
) -> None:
    """Check every label file against the list and summarise the usable ones.

    Only label files without errors count towards the channels and commercial
    breaks in the summary, and neither of two label files for one recording
    counts. A listed recording in the recordings folder without a
    label file is skipped with a warning; one with a usable label file is
    labeled.

    Parameters
    ----------
    labels_folder : Path
        The folder holding the label files.
    listed : list[ListEntry]
        Every listed recording.
    found : dict[str, Path]
        The recordings in the recordings folder, keyed by file name.
    frame_rates : dict[str, float | None]
        The probed frame rate of each listed recording in the recordings
        folder, keyed by file name.
    report : ValidationReport
        Receives any errors and warnings, the channels, the commercial break
        count and the labeled recordings.
    """
    by_fingerprint = {entry.fingerprint: entry for entry in listed}
    first_file_by_fingerprint: dict[str, str] = {}
    claimed_twice: set[str] = set()
    usable: dict[str, LabelFile] = {}
    for path in find_label_files(labels_folder):
        reading = read_label_file(path)
        problems = list(reading.problems)
        if reading.recording is not None:
            first_file = first_file_by_fingerprint.setdefault(
                reading.recording, path.name
            )
            entry = by_fingerprint.get(reading.recording)
            if first_file != path.name:
                claimed_twice.add(reading.recording)
                problems.append(
                    f"same recording as {first_file}; a recording has one label file"
                )
            elif entry is None:
                problems.append(
                    f"recording {reading.recording} is not in the list of recordings"
                )
            elif reading.label_file is not None:
                problems.extend(
                    reading.label_file.problems_against(entry.length_seconds)
                )
        report.errors.extend(Problem(path.name, message) for message in problems)
        if reading.label_file is not None and not problems:
            usable[reading.label_file.recording] = reading.label_file
    for fingerprint in claimed_twice:
        usable.pop(fingerprint, None)
    report.channels = sorted({label_file.channel for label_file in usable.values()})
    report.commercial_break_count = sum(
        len(label_file.commercial_breaks) for label_file in usable.values()
    )
    report.station_material_count = sum(
        len(label_file.station_material) for label_file in usable.values()
    )

    for entry in sorted(listed, key=lambda e: e.file_name):
        path = found.get(entry.file_name)
        if path is None:
            continue
        label_file = usable.get(entry.fingerprint)
        if label_file is not None:
            report.labeled.append(
                LabeledRecording(
                    path, entry, label_file, frame_rates.get(entry.file_name)
                )
            )
        else:
            report.unlabeled_count += 1
            report.warnings.append(
                Problem(
                    entry.file_name,
                    f"no usable label file, so skipped; looked in {labels_folder}",
                )
            )


def _unique_entries(
    rows: list[ListEntry], report: ValidationReport
) -> dict[str, ListEntry]:
    """Index rows by file name, reporting duplicate names and fingerprints.

    A row repeating an earlier file name is reported and ignored.

    Parameters
    ----------
    rows : list[ListEntry]
        Every row of the list of recordings, in order.
    report : ValidationReport
        Receives an error for each duplicate.

    Returns
    -------
    dict[str, ListEntry]
        The first row for each file name, keyed by file name.
    """
    entries: dict[str, ListEntry] = {}
    names_by_fingerprint: dict[str, str] = {}
    for entry in rows:
        if entry.file_name in entries:
            report.errors.append(
                Problem(
                    entry.file_name,
                    "file name listed more than once in the list of recordings",
                )
            )
            continue
        if entry.fingerprint in names_by_fingerprint:
            first = names_by_fingerprint[entry.fingerprint]
            report.errors.append(
                Problem(
                    entry.file_name,
                    f"same fingerprint as {first} in the list of recordings",
                )
            )
        else:
            names_by_fingerprint[entry.fingerprint] = entry.file_name
        entries[entry.file_name] = entry
    return entries


def _check_listed(
    path: Path, entry: ListEntry, probe: MediaProbe, report: ValidationReport
) -> float | None:
    """Check a listed recording's size and tracks, and count it in the summary.

    Parameters
    ----------
    path : Path
        The recording.
    entry : ListEntry
        Its row in the list of recordings.
    probe : MediaProbe
        Reports the recording's tracks and length.
    report : ValidationReport
        Receives any errors and the recording's length.

    Returns
    -------
    float | None
        The recording's frame rate, as the media probe reported it, or
        ``None`` if the probe failed or couldn't tell.
    """
    report.recording_count += 1
    report.total_length_seconds += entry.length_seconds

    size = path.stat().st_size
    if size != entry.size_bytes:
        report.errors.append(
            Problem(
                path.name,
                f"size changed: listed as {entry.size_bytes} bytes, now {size} bytes",
            )
        )

    result = _probe(path, probe, report)
    if result is None:
        return None
    if not result.has_video:
        report.errors.append(Problem(path.name, "no video track"))
    if not result.has_audio:
        report.errors.append(Problem(path.name, "no audio track"))
    if abs(result.length_seconds - entry.length_seconds) > LENGTH_TOLERANCE_SECONDS:
        report.errors.append(
            Problem(
                path.name,
                f"length changed: listed as {entry.length_seconds:.3f} s, "
                f"media probe says {result.length_seconds:.3f} s",
            )
        )
    return result.frame_rate


def _warn_unlisted(
    path: Path,
    listed: dict[str, ListEntry],
    probe: MediaProbe,
    report: ValidationReport,
) -> None:
    """Skip an unlisted recording with a warning showing the row to add.

    If the recording has the same fingerprint as a listed one, that is an error
    instead, since its row could never be added.

    Parameters
    ----------
    path : Path
        The recording.
    listed : dict[str, ListEntry]
        The listed recordings, keyed by file name.
    probe : MediaProbe
        Reports the recording's length for the row.
    report : ValidationReport
        Receives the warning, or an error if the probe fails or the recording
        duplicates a listed one.
    """
    report.skipped_count += 1
    result = _probe(path, probe, report)
    if result is None:
        return
    entry = ListEntry(
        file_name=path.name,
        size_bytes=path.stat().st_size,
        fingerprint=_fingerprint(path),
        length_seconds=result.length_seconds,
    )
    same = [e.file_name for e in listed.values() if e.fingerprint == entry.fingerprint]
    if same:
        report.errors.append(
            Problem(
                path.name,
                "not in the list of recordings, but has the same fingerprint as "
                f"{same[0]}",
            )
        )
        return
    report.warnings.append(
        Problem(
            path.name,
            "not in the list of recordings, so skipped; "
            f"add this row: {entry.as_row()}",
        )
    )


def _probe(
    path: Path, probe: MediaProbe, report: ValidationReport
) -> ProbeResult | None:
    """Probe a recording, reporting an error if the probe can't read it.

    Parameters
    ----------
    path : Path
        The recording.
    probe : MediaProbe
        The media probe to ask.
    report : ValidationReport
        Receives an error if the probe fails.

    Returns
    -------
    ProbeResult | None
        The probe's answer, or ``None`` if it failed.
    """
    try:
        return probe.probe(path)
    except ProbeError as e:
        report.errors.append(Problem(path.name, f"media probe failed: {e}"))
        return None


def _fingerprint(path: Path) -> str:
    """Return the SHA-256 hash of a file, in hex.

    Parameters
    ----------
    path : Path
        The file to hash.

    Returns
    -------
    str
        The SHA-256 hash, as 64 hex digits.
    """
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _read_list(recording_list: Path) -> list[ListEntry]:
    """Read every row of the list of recordings.

    Parameters
    ----------
    recording_list : Path
        The CSV list of recordings.

    Returns
    -------
    list[ListEntry]
        Every row, in order; blank lines are ignored.

    Raises
    ------
    _ListError
        If the file is missing, its header is wrong, or a row can't be read.
    """
    if not recording_list.is_file():
        raise _ListError("list of recordings does not exist")
    with recording_list.open(newline="") as f:
        reader = csv.reader(f)
        header = next(reader, None)
        if tuple(header or ()) != LIST_COLUMNS:
            raise _ListError(f"header must be: {','.join(LIST_COLUMNS)}")
        return [_parse_row(values, reader.line_num) for values in reader if values]


def _parse_row(values: list[str], line: int) -> ListEntry:
    """Turn one CSV row into a list entry.

    Parameters
    ----------
    values : list[str]
        The row's values.
    line : int
        The row's line number, for error messages.

    Returns
    -------
    ListEntry
        The parsed row.

    Raises
    ------
    _ListError
        If the row has the wrong number of values or a value can't be read.
    """
    if len(values) != len(LIST_COLUMNS):
        raise _ListError(
            f"line {line}: expected {len(LIST_COLUMNS)} values, found {len(values)}"
        )
    file_name, size_bytes, fingerprint, length_seconds = values
    try:
        size = int(size_bytes)
    except ValueError:
        raise _ListError(
            f"line {line}: size_bytes {size_bytes!r} is not a whole number"
        ) from None
    try:
        length = float(length_seconds)
    except ValueError:
        raise _ListError(
            f"line {line}: length_seconds {length_seconds!r} is not a number"
        ) from None
    if not (math.isfinite(length) and length > 0):
        raise _ListError(
            f"line {line}: length_seconds {length_seconds!r} is not a positive number"
        )
    return ListEntry(file_name, size, fingerprint, length)


def _find_recordings(recordings_folder: Path) -> list[Path]:
    """Find the recordings: every MP4 file directly inside a folder.

    Parameters
    ----------
    recordings_folder : Path
        The data folder's ``recordings/`` folder.

    Returns
    -------
    list[Path]
        The recordings, sorted by name; empty if the folder doesn't exist.
    """
    if not recordings_folder.is_dir():
        return []
    return sorted(
        path
        for path in recordings_folder.iterdir()
        if path.is_file() and path.suffix.lower() == ".mp4"
    )
