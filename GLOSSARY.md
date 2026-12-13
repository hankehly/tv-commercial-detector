# TV commercial detection

Telling commercial breaks apart from programs in Japanese TV broadcasts, live or from recordings.

## Language

### Broadcast content

**Program**:
Everything on air that is not a commercial break: the dramas, news, variety and other content listed in the TV guide, with everything a program makes for itself (its opening, ending credits, recaps, teasers and next-episode preview). In-program advertising and shopping programs that fill a whole time slot (通販番組) count as program too.
_Avoid_: show, main content

**Commercial**:
A single advertising spot from an advertiser other than the channel, usually 15 or 30 seconds long. Includes spots from a program's sponsors (タイムCM), from other advertisers (スポットCM) and from public-service campaigns such as ACジャパン. A spot in which the channel advertises itself is a promo, not a commercial.
_Avoid_: ad, advert, CM, spot

**Commercial break**:
A continuous run of commercials and station material, in any mix: everything on air between two stretches of program, from the first picture that is not program to the first picture of the program that follows. It may hold no commercial at all, such as a station ID between two programs.
_Avoid_: break, ad break, CM break, non-program

**Station material**:
What the channel airs for itself around the programs: promos, station IDs, coming-up-next cards and sponsor credits on a full-screen card. It is part of a commercial break, and the labels mark it inside one.
_Avoid_: station content, interstitial, filler

**Promo**:
A spot in which the channel advertises itself: its other programs (番宣), events, campaigns or films. Station material.
_Avoid_: trailer, teaser

**Station ID**:
A short channel identification or jingle. Station material.
_Avoid_: ident, bumper

**Sponsor credit**:
A card naming a program's sponsors (提供クレジット, "この番組は…の提供でお送りします"). Station material when it is on its own full-screen card, with none of the program's footage behind it; program when it is laid over the program's own footage, whatever the sound.
_Avoid_: sponsor card, billboard

**Next-episode preview**:
A short look at the program's next episode (次回予告). Counts as program: the program makes it from its own footage.
_Avoid_: trailer

**Coming-up-next card**:
A short card announcing the program that starts next (「このあとは」). Station material.

**In-program advertising**:
Advertising that is part of the program itself, such as a segment marked「PR」 or product placement. Counts as program.
_Avoid_: tie-up

### Detection

**Detector**:
Anything that watches a recording or broadcast and reports when commercial breaks happen. Comes in two kinds: candidates and look-ahead detectors.
_Avoid_: entrant, model

**State**:
What a detector reports is on air at a given moment: `COMMERCIAL_BREAK`, `PROGRAM`, or `UNKNOWN` when it can't tell yet.
_Avoid_: status, mode

### Benchmark

**Recording**:
A saved broadcast, with its audio and video, used only for testing. The detector reads it exactly as if it were a live broadcast.
_Avoid_: capture, clip

**Fingerprint**:
A hash of a recording file's contents that identifies the recording whatever its file name. A recording that changes after labeling gets a new fingerprint, so its labels no longer match it.
_Avoid_: checksum, hash, recording ID

**Data folder**:
The folder, kept out of version control, that holds the benchmark's local and private files: recordings, logo files and saved tool output.
_Avoid_: data directory, media folder

**Label**:
A human-marked start and end of one commercial break in a recording, or of one stretch of station material inside a commercial break. Between them, a recording's labels say what was really on air at every moment.
_Avoid_: annotation, tag

**Label file**:
The file in the repository holding one recording's labels and its channel. It belongs to its recording by fingerprint, not by file name.
_Avoid_: annotation file

**Transition**:
A picture change that falls in a short silence, found by measuring a recording; of several in quick succession, the strongest. Commercials start and end on one, and so do many moments inside a program, so a transition says where a label's start or end can land and nothing about what is on air.
_Avoid_: cut point, scene change, hint

**Logo file**:
An image of one channel's on-screen logo, measured from our own recordings with a box drawn by hand around the logo, that join_logo_scp uses to tell when the logo is on screen.
_Avoid_: logo data

**Candidate**:
A detector being scored as a possible live detector. It never looks ahead.

**Look-ahead detector**:
A detector, usually an existing tool, that judges each moment using the whole recording, including what comes after that moment. Scored only for comparison and never used live.
_Avoid_: hindsight reference, baseline

**Entry delay**:
The time from a commercial break's labeled start until the detector reports `COMMERCIAL_BREAK`, including all processing and network time.
_Avoid_: start delay

**Exit delay**:
The time from a commercial break's labeled end until the detector reports `PROGRAM`, counted the same way as entry delay.
_Avoid_: end delay

**Startup delay**:
The time from when the detector starts, or its input resumes, until it reports what the labels say is on air at that moment.

**Test start**:
A moment in a recording where the benchmark starts a candidate cold to measure its startup delay: the middle of a long commercial break, or a moment inside a program away from any labeled edge. Every run picks the same ones.
_Avoid_: starting point, probe point

**Trial run**:
A short run of a candidate over the 15 s of broadcast from a test start, as opposed to its full run over the whole recording.

**Processing speed**:
How long the detector takes to process one second of broadcast, wherever it runs.

**Missed commercial break**:
A labeled commercial break during which the detector never reports `COMMERCIAL_BREAK`.

**False flip**:
A switch away from what the labels say, including a switch to `UNKNOWN`, that no labeled start or end caused. For example, reporting `COMMERCIAL_BREAK` in the middle of a program.

**Bridge**:
A stretch of program of 15 s or less between two commercial breaks, such as a program's closing card between two runs of commercials. It is program, not part of either commercial break, and the labels record it as such; the scorer forgives it, so a detector is not marked down for staying in `COMMERCIAL_BREAK` through it, nor for leaving during it and coming back.
_Avoid_: short gap

**Island**:
A commercial break of 15 s or less with no commercial in it, such as a station ID between two programs. It is a commercial break, and the labels record it as one; the scorer forgives it, so a detector is not marked down for staying in `PROGRAM` through it, nor for entering during it and leaving again within 5 s of its end.
_Avoid_: blip, short break

**Program muted**:
How many seconds of program the detector reports as `COMMERCIAL_BREAK`: what a viewer who mutes every reported commercial break would lose. Every second counts, bridges and islands included.

**Commercials heard**:
How many seconds of commercials the detector reports as anything but `COMMERCIAL_BREAK`: what that viewer would still hear. Every second counts.

**Station material heard**:
The same for station material, counted apart from commercials, so the benchmark shows which of the two a detector misses.
