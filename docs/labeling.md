# Labeling a recording

How to write the label file for one recording, so the benchmark ([#7](https://github.com/hankehly/tv-commercial-detector/issues/7)) knows where its commercial breaks are. What counts as a commercial break is set by the [glossary](../GLOSSARY.md) and [ADR 0005](adr/0005-commercial-breaks-include-station-material.md): a run of commercials and station material, which is everything on air between two stretches of program.

Label two things: each commercial break, and the station material inside it. Whatever is left of a commercial break is commercials.

| On air | Label it as |
|---|---|
| Commercials, including public-service spots such as ACジャパン | Commercial break |
| Promos, the channel's own campaign spots, station IDs, coming-up-next cards | Commercial break, and station material |
| Sponsor credit on its own full-screen card, with none of the program's footage behind it | Commercial break, and station material |
| Sponsor credit laid over the program's own footage (its studio, scenes, news footage or a preview of what comes next), whatever the sound | Program |
| Next-episode previews, and anything else the program makes for itself: opening, ending credits, recaps, teasers | Program |
| In-program advertising, whole-slot shopping programs, short programs listed in the TV guide | Program |

| Case | What to do |
|---|---|
| Station material next to commercials | One commercial break covers both; mark the station material inside it |
| Station material with program on both sides, such as a station ID between two programs | Mark it as a commercial break, then mark all of it as station material |
| Program between two commercial breaks, however short | End one commercial break before it and start the next after it |
| A campaign spot that could be a commercial or the channel's own | Station material if the channel made it for itself; either way it is inside the commercial break, so a wrong guess changes little |

## The labeling page

The quickest way to write a label file is the labeling page: a web page that runs on this machine only and plays the recordings from the data folder.

1. Run `uv run tv-commercial-detector label-page`. It puts the page in the data folder's `label-page/` folder, with a small picture of every listed recording every ten seconds and each recording's transitions, and says where the page is. The first run takes about a minute per hour of recording; later runs only make what is missing.
2. Open the page it names in Chrome. It has to stay where the command put it, next to the `recordings/` folder.
3. Watch the recording at 16×, or look through the pictures on the right, until a commercial break shows up. Press `↑` to go back one transition at a time until the first picture of the commercial break is showing, and press `S`. Press `↓` to go forward through it until the first picture of the program that follows is showing, and press `E`.
4. For each stretch of station material inside it, stop on its first picture and press `Shift`+`S`; stop on the first picture after it and press `Shift`+`E`. The page's "How to label" box lists the other keys.
5. Download the label file, move it into `benchmark/labels/`, and run `validate`.

| The page | What it does |
|---|---|
| Times | Marks land on a whole picture and are written to the tenth of a second |
| Transitions | `↑` and `↓` stop on the transition before or after: a picture change that falls in a short silence, which is how a commercial starts and ends. With `Shift` they stop on any picture change, for an edge with no silence; `,` and `.` still step one picture |
| The picture before | Shown beside the video while it is stopped, so a transition's two sides can be compared without stepping back and forth |
| Corrections | Pressing `S` or `E` within 10 s of a start or end moves it there. `E` in the program after a commercial break moves its end there from any distance. `S` on an earlier picture followed by `E` inside the commercial break joins the two, which moves its start earlier. "Start here" and "End here" on a row move a start or end any distance |
| Problems | Shows what `validate` would reject (no end, overlapping or touching commercial breaks, station material outside a commercial break, no channel) before the file can be downloaded |
| Saving | Keeps your work in the browser as you go; "Download a backup of everything" saves all of it to a file |
| Notes | Times your labeling per recording and asks whether the channel's logo disappears during commercial breaks; "Labeling notes…" turns that into a table to paste into an issue |
| Hints | None about what is on air. Transitions only say where the picture and sound change, inside programs as much as around commercials, and are found by ffmpeg, not by Comskip or join_logo_scp, so the labels stay independent of the tools they score |

Nothing the command makes is tracked: the pictures and transitions come from the recordings. The page's source is `tv_commercial_detector/label_page.html`; after changing it, run the command again and check the page with `node tools/check-label-page.mjs` (see the top of that file).

## Steps

The same by hand, without the page:


1. Run `uv run tv-commercial-detector validate`. If the recording isn't in the list of recordings yet, the warning shows the row to add to `benchmark/recordings.csv`. Add it.
2. Create `benchmark/labels/<recording name>.toml`, for example `benchmark/labels/2026-11-01_10-56-55.toml`. The name is only for people. The benchmark matches the file to its recording by fingerprint.
3. Copy the recording's fingerprint from `benchmark/recordings.csv` into `recording`, write the channel, and list each commercial break's start and end while scrubbing through the video. List the start and end of each stretch of station material under `station_material`.
4. Run `validate` again and fix anything it reports.

## Example

```toml
recording = "a24b31a34ad5c13200e232abee93f71390f1b71d468464719e85f26221ed91fd"
channel = "TBS"
commercial_breaks = [
  { start = "00:12:03.2", end = "00:15:13" },
  { start = "00:27:45", end = "00:30:15.5" },
  { start = "00:41:00", end = "00:41:05" },
]
station_material = [
  { start = "00:15:03", end = "00:15:13" },
  { start = "00:41:00", end = "00:41:05" },
]
```

Here the first commercial break ends with a 10 s promo, the second is commercials only, and the third is a station ID on its own. A recording with no commercial breaks is written `commercial_breaks = []`.

| Field | Required | What to write |
|---|---|---|
| `recording` | Yes | The recording's fingerprint, copied from the list of recordings |
| `channel` | Yes | The channel's name, written the same way in every label file (for example `TBS`, `TV Asahi`, `NTV`, `Fuji TV`, `TV Tokyo`). It also names the channel's logo file |
| `commercial_breaks` | No (empty when left out) | One `{ start = "…", end = "…" }` per commercial break, in any order |
| `station_material` | No (empty when left out) | One `{ start = "…", end = "…" }` per stretch of station material, in any order. Each lies inside one commercial break and may share its edges or fill it |

Times are written `hh:mm:ss`, optionally with tenths (`00:12:03.2`), in quotes, counted from the start of the recording as a video player shows them. A commercial break still running when the recording ends ends at the recording's length, rounded up to the next tenth. Save the file as UTF-8, the default in most editors.

## What `validate` rejects

Each error names the label file and the commercial break (its number in the file and its times as written).

| Problem | Example |
|---|---|
| A time that can't be read | `"00:61:00"`, `"12:03"`, `"00:12:03.25"`, or a time without quotes |
| An end that isn't after its start | `{ start = "00:15:00", end = "00:15:00" }` |
| Commercial breaks that overlap, or touch (one ends exactly where the next starts) | Touching ones are one commercial break: join them |
| Station material that overlaps or touches other station material | Touching stretches are one stretch: join them |
| Station material that isn't inside a commercial break | A promo marked where no commercial break is, or one that runs past the commercial break's end |
| A time past the end of the recording | Checked against the length in the list of recordings, rounded up to the next tenth |
| A fingerprint that isn't 64 lower-case hex digits, or isn't in the list of recordings | Usually a copying mistake |
| Two label files with the same fingerprint | A recording has one label file |
| A missing or misspelled field | `commercial_break = [...]` instead of `commercial_breaks` |

A recording without a usable label file is skipped with a warning, so `validate` and `run` still work on a partly labeled set. Label files are checked even when the data folder is missing, for example while its drive is unplugged.

## Logo files

join_logo_scp needs one logo file per channel, made by hand from our own recordings with the `make-logo` command: see [Making a logo file](making-logo-files.md). The command saves each in the data folder's `logos/` folder, named after the channel exactly as the label files write it, with the `.lgd` extension:

```
data/
├── recordings/
│   └── 2026-11-01_10-56-55.mp4
└── logos/
    ├── TBS.lgd
    └── TV Asahi.lgd
```

`validate` lists every labeled channel that has no logo file yet. A channel name can't contain `/` or `\`, or start or end with a space, since it is part of a file name.
