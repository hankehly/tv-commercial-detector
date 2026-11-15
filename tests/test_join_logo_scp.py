"""Tests for the join_logo_scp adapter, fed real output saved from running it.

A stand-in takes the place of the command that runs join_logo_scp's pipeline:
called as ``RECORDING LOGO``, it writes the files scripted for the recording to
its working folder, as the pipeline writes its results, and exits with the
scripted code. The scripted files in ``fixtures/join_logo_scp/`` are real
output of ``tools/jlse-docker`` (join_logo_scp 4.0.0 with its default command
script and settings): ``obs_cut.avs``, the parts join_logo_scp keeps, and
``obs_chapterexe.txt``, whose last line gives the recording's last frame.

- ``pilot-recording``: the 89-minute pilot recording
  ``2026-11-01_17-01-22.mp4`` with NTV's logo file. It exited with code 0.
- ``cut-at-both-ends``: 15 minutes of the pilot recording
  ``2026-11-02_01-00-51.mp4``, from 1 hour in, with TV Tokyo's logo file,
  which logoframe finds no logo with. It exited with code 0.
- ``nothing-kept``: 30 seconds from inside a commercial break of
  ``2026-11-01_17-01-22.mp4``, from 1130 s in, with NTV's logo file.
  join_logo_scp kept no part of it and wrote a blank line; the jlse script that
  runs it then stopped on that line, so it exited with code 1.
"""

import json
import os
import shlex
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest
from recording_sets import RecordingSet
from stand_in_docker import install_stand_in_docker

from tv_commercial_detector import cli, settings
from tv_commercial_detector.cli import main
from tv_commercial_detector.detectors import DetectorError, Recording
from tv_commercial_detector.external_tool import ExternalTool
from tv_commercial_detector.join_logo_scp import JoinLogoScpAdapter
from tv_commercial_detector.settings import (
    DATA_FOLDER_VARIABLE,
    JOIN_LOGO_SCP_COMMAND_VARIABLE,
)

FIXTURES = Path(__file__).parent / "fixtures" / "join_logo_scp"

STAND_IN = """\
import json
import os
import shlex
import shutil
import sys
from pathlib import Path

answers = Path({answers!r})
recording, logo = sys.argv[1:]
call = {{"arguments": sys.argv[1:], "folder": str(Path.cwd())}}
with (answers / "calls.jsonl").open("a") as f:
    f.write(json.dumps(call) + "\\n")
answer = answers / Path(recording).name
if answer.is_dir():
    for file in answer.iterdir():
        shutil.copy(file, Path.cwd())
exit_code = answers / (Path(recording).name + ".exit")
if exit_code.exists():
    sys.stderr.write("stand-in: exiting as scripted\\n")
    sys.exit(int(exit_code.read_text()))
"""


@dataclass
class StandIn:
    """A stand-in for join_logo_scp's pipeline and the answers it gives."""

    folder: Path
    data_folder: Path

    @property
    def command(self) -> list[str]:
        """The command that runs the stand-in."""
        return [sys.executable, str(self.folder / "stand_in.py")]

    def answer(
        self, recording: str, files: dict[str, str | bytes], exit_code: int = 0
    ) -> None:
        """Script the files the stand-in writes for a recording, and its exit.

        Parameters
        ----------
        recording : str
            The recording's file name.
        files : dict[str, str | bytes]
            The files it writes to its working folder, by name, and what each
            holds.
        exit_code : int
            The code the stand-in exits with.
        """
        answer = self.folder / recording
        if answer.exists():
            shutil.rmtree(answer)
        answer.mkdir()
        for name, content in files.items():
            data = content.encode() if isinstance(content, str) else content
            (answer / name).write_bytes(data)
        (self.folder / f"{recording}.exit").write_text(str(exit_code))

    def answer_with_fixture(
        self, recording: str, fixture: str, exit_code: int = 0
    ) -> None:
        """Script one of the saved real outputs for a recording.

        Parameters
        ----------
        recording : str
            The recording's file name.
        fixture : str
            The fixture's folder in ``fixtures/join_logo_scp/``.
        exit_code : int
            The code the pipeline exited with when it wrote that output.
        """
        files = {f.name: f.read_bytes() for f in (FIXTURES / fixture).iterdir()}
        self.answer(recording, files, exit_code)

    def add_logo_file(self, channel: str) -> Path:
        """Put a placeholder logo file for a channel in the data folder.

        Parameters
        ----------
        channel : str
            The channel, as written in the label files.

        Returns
        -------
        Path
            The logo file.
        """
        path = self.data_folder / "logos" / f"{channel}.lgd"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"logo")
        return path

    @property
    def calls(self) -> list[dict]:
        """Each call to the stand-in, in order: its arguments and working folder."""
        log = self.folder / "calls.jsonl"
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text().splitlines()]

    def detector(self, rerun: bool = False) -> ExternalTool:
        """Return the join_logo_scp detector, run with the stand-in.

        Parameters
        ----------
        rerun : bool
            Whether to analyze afresh instead of reusing saved output.

        Returns
        -------
        ExternalTool
            The detector.
        """
        return ExternalTool(
            name="join_logo_scp",
            command=self.command,
            adapter=JoinLogoScpAdapter(self.data_folder),
            data_folder=self.data_folder,
            rerun=rerun,
        )

    def analyze(
        self, name: str, channel: str = "NTV", rerun: bool = False
    ) -> list[tuple[float, float]]:
        """Run the join_logo_scp detector on a placeholder recording.

        Parameters
        ----------
        name : str
            The recording's file name.
        channel : str
            The recording's channel.
        rerun : bool
            Whether to analyze afresh instead of reusing saved output.

        Returns
        -------
        list[tuple[float, float]]
            The start and end, in seconds, of each commercial break found.
        """
        path = self.data_folder / "recordings" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(name.encode())
        report = self.detector(rerun).analyze(
            Recording(
                path=path,
                fingerprint="0" * 64,
                length_seconds=3600.0,
                channel=channel,
                frame_rate=30000 / 1001,
            )
        )
        return [(b.start_seconds, b.end_seconds) for b in report.commercial_breaks]


@pytest.fixture
def join_logo_scp(tmp_path: Path) -> StandIn:
    """Return a stand-in for join_logo_scp's pipeline, with NTV's logo file."""
    folder = tmp_path / "stand-in"
    folder.mkdir()
    (folder / "stand_in.py").write_text(STAND_IN.format(answers=str(folder)))
    stand_in = StandIn(folder, tmp_path / "data")
    stand_in.add_logo_file("NTV")
    return stand_in


def seconds(*frames: tuple[int, int]) -> list[tuple[object, object]]:
    """Return commercial breaks given in frames as seconds at 29.97 fps.

    Parameters
    ----------
    *frames : tuple[int, int]
        Each commercial break's first frame and the first frame after it,
        counted from 0.

    Returns
    -------
    list[tuple[object, object]]
        Each commercial break's start and end in seconds, to compare with.
    """
    return [
        (pytest.approx(start * 1001 / 30000), pytest.approx(end * 1001 / 30000))
        for start, end in frames
    ]


def test_the_parts_cut_between_the_parts_kept_are_the_commercial_breaks(
    join_logo_scp: StandIn,
) -> None:
    # join_logo_scp kept Trim(0,33337) ++ Trim(38284,40320) ++ … ++
    # Trim(152405,160110), and 160110 is the recording's last frame. Each Trim
    # includes both its frames, so the first commercial break runs from frame
    # 33338 to frame 38284, where the next kept part starts: 1112.38 s to
    # 1277.41 s at the recording's 29.97 fps.
    join_logo_scp.answer_with_fixture("a.mp4", "pilot-recording")

    commercial_breaks = join_logo_scp.analyze("a.mp4")

    assert commercial_breaks == seconds(
        (33338, 38284),
        (40321, 43018),
        (43378, 51561),
        (52759, 54108),
        (60176, 72419),
        (102809, 105506),
        (122388, 126884),
        (133600, 134501),
        (150605, 152405),
    )
    assert commercial_breaks[0] == (
        pytest.approx(1112.378, abs=1e-3),
        pytest.approx(1277.410, abs=1e-3),
    )


def test_parts_cut_at_the_start_and_the_end_are_commercial_breaks_too(
    join_logo_scp: StandIn,
) -> None:
    # join_logo_scp kept Trim(1,3185) ++ Trim(3630,4093) ++ Trim(4545,4985) ++
    # Trim(5438,24399), and chapter_exe gives the recording's last frame as
    # 27014. So it cut frame 0 alone, and everything from frame 24400 to the
    # end of the recording.
    join_logo_scp.answer_with_fixture("a.mp4", "cut-at-both-ends")

    commercial_breaks = join_logo_scp.analyze("a.mp4")

    assert commercial_breaks == seconds(
        (0, 1), (3186, 3630), (4094, 4545), (4986, 5438), (24400, 27015)
    )
    assert commercial_breaks[-1] == (
        pytest.approx(814.147, abs=1e-3),
        pytest.approx(901.401, abs=1e-3),
    )


LAST_FRAME_27014 = "CHAPTER01=00:00:13.513\n# SCPos:27014 27014\n"
"""A chapters file as chapter_exe ends one: with the recording's last frame."""


@pytest.mark.parametrize("cut_list", ["", "\n"], ids=["no bytes", "blank line"])
def test_a_cut_list_that_keeps_nothing_is_an_error(
    join_logo_scp: StandIn, cut_list: str
) -> None:
    # join_logo_scp writes a blank line when it keeps no part of a recording.
    # Its own pipeline then fails (see the next test), so a blank cut list from
    # a command that exited with 0 isn't read as one long commercial break.
    join_logo_scp.answer(
        "a.mp4", {"obs_cut.avs": cut_list, "obs_chapterexe.txt": LAST_FRAME_27014}
    )

    with pytest.raises(DetectorError) as error:
        join_logo_scp.analyze("a.mp4")

    assert str(error.value) == (
        "could not read the output of join_logo_scp: obs_cut.avs lists no parts to keep"
    )


def test_the_pipeline_failing_on_a_recording_it_keeps_nothing_of_is_an_error(
    join_logo_scp: StandIn,
) -> None:
    # The real pipeline's files and exit code for 30 seconds of commercials.
    join_logo_scp.answer_with_fixture("a.mp4", "nothing-kept", exit_code=1)

    with pytest.raises(DetectorError) as error:
        join_logo_scp.analyze("a.mp4")

    assert str(error.value) == (
        "join_logo_scp exited with code 1: stand-in: exiting as scripted"
    )


@pytest.mark.parametrize(
    ("cut_list", "chapters", "reason"),
    [
        (
            "Trim(0,33337) ++ Trim(38284,\n",
            LAST_FRAME_27014,
            "part 2 of obs_cut.avs isn't a Trim(first,last): 'Trim(38284,'",
        ),
        (
            "Commercials were not found.\n",
            LAST_FRAME_27014,
            "part 1 of obs_cut.avs isn't a Trim(first,last): "
            "'Commercials were not found.'",
        ),
        (
            "Trim(0,3185)\nTrim(3630,4093)\n",
            LAST_FRAME_27014,
            "obs_cut.avs has 2 lines, not the one line join_logo_scp writes",
        ),
        (
            "Trim(3630,3185)\n",
            LAST_FRAME_27014,
            "part 1 of obs_cut.avs ends before it starts: 'Trim(3630,3185)'",
        ),
        (
            "Trim(0,3185) ++ Trim(3000,4093)\n",
            LAST_FRAME_27014,
            "part 2 of obs_cut.avs starts before part 1 has ended: 'Trim(3000,4093)'",
        ),
        (
            "Trim(0,3185) ++ Trim(3630,27015)\n",
            LAST_FRAME_27014,
            "obs_cut.avs keeps frames up to 27015, past the recording's last "
            "frame, 27014",
        ),
        (
            "Trim(0,3185)\n",
            "",
            "obs_chapterexe.txt is empty",
        ),
        (
            "Trim(0,3185)\n",
            "CHAPTER01=00:00:13.513\nCHAPTER01NAME=12フレーム ＿ SCPos:406 405\n",
            "obs_chapterexe.txt doesn't end with the recording's last frame: "
            "'CHAPTER01NAME=12フレーム ＿ SCPos:406 405'",
        ),
    ],
    ids=[
        "cut short",
        "not a cut list",
        "two lines",
        "part ends before it starts",
        "parts overlap",
        "part past the last frame",
        "empty chapters file",
        "chapters file cut short",
    ],
)
def test_malformed_output_is_an_error(
    join_logo_scp: StandIn, cut_list: str, chapters: str, reason: str
) -> None:
    join_logo_scp.answer(
        "a.mp4", {"obs_cut.avs": cut_list, "obs_chapterexe.txt": chapters}
    )

    with pytest.raises(DetectorError) as error:
        join_logo_scp.analyze("a.mp4")

    assert str(error.value) == f"could not read the output of join_logo_scp: {reason}"


def test_kept_parts_that_touch_have_no_commercial_break_between_them(
    join_logo_scp: StandIn,
) -> None:
    join_logo_scp.answer(
        "a.mp4",
        {
            "obs_cut.avs": "Trim(0,3185) ++ Trim(3186,27014)\n",
            "obs_chapterexe.txt": LAST_FRAME_27014,
        },
    )

    assert join_logo_scp.analyze("a.mp4") == []


def test_the_pipeline_is_given_the_recording_and_its_channels_logo_file(
    join_logo_scp: StandIn,
) -> None:
    # Called as tools/jlse-docker is: RECORDING LOGO, from the folder it
    # writes its results to.
    join_logo_scp.add_logo_file("TV Asahi")
    join_logo_scp.answer_with_fixture("a.mp4", "pilot-recording")

    join_logo_scp.analyze("a.mp4", channel="TV Asahi")

    data_folder = join_logo_scp.data_folder
    output_folder = data_folder / "tool-output" / "join_logo_scp" / "a"
    assert join_logo_scp.calls == [
        {
            "arguments": [
                str(data_folder / "recordings" / "a.mp4"),
                str(data_folder / "logos" / "TV Asahi.lgd"),
            ],
            "folder": str(output_folder.resolve()),
        }
    ]


def test_a_relative_data_folder_gives_the_pipeline_a_logo_file_it_can_find(
    join_logo_scp: StandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The pipeline runs in its output folder, not where the run started.
    absolute = join_logo_scp.data_folder
    monkeypatch.chdir(absolute.parent)
    join_logo_scp.data_folder = Path(absolute.name)
    join_logo_scp.answer_with_fixture("a.mp4", "pilot-recording")

    join_logo_scp.analyze("a.mp4")

    [call] = join_logo_scp.calls
    assert call["arguments"][1] == str(absolute / "logos" / "NTV.lgd")


ONE_COMMERCIAL_BREAK = {
    "obs_cut.avs": "Trim(0,1799) ++ Trim(5400,107999)\n",
    "obs_chapterexe.txt": "# SCPos:107999 107999\n",
}
"""Output for an hour at 30 fps with one commercial break, from 60 s to 180 s."""


def test_a_recording_whose_channel_has_no_logo_file_is_an_error_and_the_run_carries_on(
    recording_set: RecordingSet, join_logo_scp: StandIn
) -> None:
    labels = [("00:01:00", "00:03:00")]
    recording_set.add("a.mp4", 3600.0, labels, channel="TV Osaka", frame_rate=30.0)
    recording_set.add("b.mp4", 3600.0, labels, channel="NTV", frame_rate=30.0)
    join_logo_scp.answer("a.mp4", ONE_COMMERCIAL_BREAK)
    join_logo_scp.answer("b.mp4", ONE_COMMERCIAL_BREAK)

    scorecard = recording_set.run(join_logo_scp.detector())

    [scored] = scorecard["detectors"]
    assert scored["errors"] == {
        "a.mp4": "no logo file for the channel TV Osaka: make one with the "
        "make-logo command"
    }
    b = scored["per_recording"]["b.mp4"]
    assert b["start_offset_median"]["value"] == 0.0
    assert b["end_offset_median"]["value"] == 0.0
    assert [Path(call["arguments"][0]).name for call in join_logo_scp.calls] == [
        "b.mp4"
    ]


def test_saved_output_is_reused_while_the_recording_keeps_its_channel(
    join_logo_scp: StandIn,
) -> None:
    join_logo_scp.answer_with_fixture("a.mp4", "cut-at-both-ends")
    first = join_logo_scp.analyze("a.mp4", channel="NTV")
    join_logo_scp.answer_with_fixture("a.mp4", "pilot-recording")

    second = join_logo_scp.analyze("a.mp4", channel="NTV")

    assert len(join_logo_scp.calls) == 1
    assert second == first


def test_saved_output_is_not_reused_once_the_recording_is_given_another_logo_file(
    join_logo_scp: StandIn,
) -> None:
    # A label file's channel was corrected, so the output saved earlier came
    # from looking for another channel's logo.
    join_logo_scp.add_logo_file("TV Tokyo")
    join_logo_scp.answer_with_fixture("a.mp4", "pilot-recording")
    join_logo_scp.analyze("a.mp4", channel="NTV")
    join_logo_scp.answer_with_fixture("a.mp4", "cut-at-both-ends")

    commercial_breaks = join_logo_scp.analyze("a.mp4", channel="TV Tokyo")

    logos = [Path(call["arguments"][1]).name for call in join_logo_scp.calls]
    assert logos == ["NTV.lgd", "TV Tokyo.lgd"]
    assert commercial_breaks == seconds(
        (0, 1), (3186, 3630), (4094, 4545), (4986, 5438), (24400, 27015)
    )


def test_a_channel_with_no_logo_file_is_an_error_even_with_output_saved(
    join_logo_scp: StandIn,
) -> None:
    join_logo_scp.answer_with_fixture("a.mp4", "pilot-recording")
    join_logo_scp.analyze("a.mp4", channel="NTV")
    (join_logo_scp.data_folder / "logos" / "NTV.lgd").unlink()

    with pytest.raises(DetectorError) as error:
        join_logo_scp.analyze("a.mp4", channel="NTV")

    assert str(error.value) == (
        "no logo file for the channel NTV: make one with the make-logo command"
    )


def run_command_scores(
    recording_set: RecordingSet, monkeypatch: pytest.MonkeyPatch
) -> dict:
    """Run the ``run`` command on a recording set and return join_logo_scp's scores.

    Parameters
    ----------
    recording_set : RecordingSet
        The recording set the command's settings are pointed at.
    monkeypatch : pytest.MonkeyPatch
        Pytest's patcher, to point them.

    Returns
    -------
    dict
        join_logo_scp's part of the saved scorecard.
    """
    monkeypatch.setenv(DATA_FOLDER_VARIABLE, str(recording_set.data_folder))
    monkeypatch.setattr(settings, "RECORDING_LIST", recording_set.recording_list)
    monkeypatch.setattr(settings, "LABELS_FOLDER", recording_set.labels_folder)
    monkeypatch.setattr(cli, "Ffprobe", recording_set.probe)

    main(["run"])

    [saved] = (recording_set.data_folder / "runs").glob("*/scorecard.json")
    detectors = {d["name"]: d for d in json.loads(saved.read_text())["detectors"]}
    return detectors["join_logo_scp"]


def test_run_scores_join_logo_scp_with_the_command_its_setting_names(
    recording_set: RecordingSet,
    join_logo_scp: StandIn,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # join_logo_scp's first commercial break in the pilot recording runs from
    # 1112.378 s to 1277.409 s, labeled here as 18:30 to 21:17 (1110 s to
    # 1277 s). The scorecard keeps offsets to the millisecond.
    recording_set.add(
        "a.mp4",
        5342.37,
        [("00:18:30", "00:21:17")],
        channel="NTV",
        frame_rate=30000 / 1001,
    )
    join_logo_scp.answer_with_fixture("a.mp4", "pilot-recording")
    monkeypatch.setenv(
        JOIN_LOGO_SCP_COMMAND_VARIABLE, shlex.join(join_logo_scp.command)
    )

    scored = run_command_scores(recording_set, monkeypatch)

    assert scored["kind"] == "look-ahead"
    assert scored["errors"] == {}
    a = scored["per_recording"]["a.mp4"]
    assert a["start_offset_median"]["value"] == 2.378
    assert a["end_offset_median"]["value"] == 0.409


def test_run_uses_the_repositorys_jlse_docker_when_no_command_is_set(
    recording_set: RecordingSet,
    join_logo_scp: StandIn,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The real tools/jlse-docker runs, with a stand-in docker command that
    # writes the pilot recording's results where jlse would.
    recording_set.add(
        "a.mp4",
        5342.37,
        [("00:18:30", "00:21:17")],
        channel="NTV",
        frame_rate=30000 / 1001,
    )
    programs = tmp_path / "programs"
    programs.mkdir()
    install_stand_in_docker(programs)
    results = tmp_path / "jlse-results"
    shutil.copytree(FIXTURES / "pilot-recording", results)
    (results / "obs_logoframe.txt").write_text("(logoframe's output)\n")
    (results / "obs_jlscp.txt").write_text("(join_logo_scp's output)\n")
    monkeypatch.setenv("PATH", f"{programs}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("JLSE_OUTPUTS", str(results))
    monkeypatch.setenv("JLSE_EXIT", "0")
    monkeypatch.delenv(JOIN_LOGO_SCP_COMMAND_VARIABLE, raising=False)

    scored = run_command_scores(recording_set, monkeypatch)

    assert scored["errors"] == {}
    a = scored["per_recording"]["a.mp4"]
    assert a["start_offset_median"]["value"] == 2.378
    assert a["end_offset_median"]["value"] == 0.409
