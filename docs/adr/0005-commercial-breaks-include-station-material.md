# A commercial break is everything that is not the program

The detector exists so that everything except the program can be muted. So a commercial break is a continuous run of commercials and station material, in any mix: everything on air between two stretches of program. A commercial is still advertising from someone other than the channel. Station material is what the channel airs for itself around the programs. The labels record both: each commercial break, and which parts of it are station material.

This replaces [ADR 0002](0002-what-counts-as-a-commercial-break.md), which counted only commercials. The owner decided on 6 December 2026 that station material should be silenced along with commercials. A spot such as NTV's KARADA WEEK is not a commercial, since no third party paid for it, but it is not the program either, and under ADR 0002 a detector had to report `PROGRAM` for it.

## What each thing is

| On air | Kind | Detector should report |
|---|---|---|
| Sponsor and spot commercials, public-service spots such as ACジャパン | Commercial | `COMMERCIAL_BREAK` |
| Promos (番宣) and the channel's own campaign spots | Station material | `COMMERCIAL_BREAK` |
| Station IDs and jingles | Station material | `COMMERCIAL_BREAK` |
| Coming-up-next cards for the next program | Station material | `COMMERCIAL_BREAK` |
| Sponsor credit on its own full-screen card, with none of the program's footage behind it | Station material | `COMMERCIAL_BREAK` |
| Sponsor credit laid over the program's own footage (its studio, scenes, news footage or a preview of what comes next), whatever the sound | Program | `PROGRAM` |
| Next-episode preview (次回予告), and anything else the program makes for itself: opening, ending credits, recaps, teasers | Program | `PROGRAM` |
| In-program advertising, whole-slot shopping programs (通販番組), short programs listed in the TV guide | Program | `PROGRAM` |

Two of these rows were judgement calls. A next-episode preview is program because the program makes it from its own footage, join_logo_scp keeps it, and it is the hardest item to tell from the program as it starts. An overlaid sponsor credit is program because muting it would cut the program's own sound. The line between the two sponsor-credit rows is the footage behind the credit, not the sound (settled on 13 December 2026). The rule first written also asked whether only an announcer and music could be heard, but whether the music under an announcer is the program's own cannot be told reliably, and it split two alike credits in the NTV pilot recording: each lasts 5 to 10 s between two runs of commercials, over the program's footage. Where a credit follows the program, the sound runs on into it without a break, while every commercial and promo in that recording starts and ends in silence.

## How it is scored

The detector still reports two states. It never has to say whether it is seeing a commercial or station material.

| Labeled stretch | Detector must report |
|---|---|
| Program | `PROGRAM` |
| Commercial or station material | `COMMERCIAL_BREAK` |
| Bridge: program of 15 s or less between two commercial breaks | Either |
| Island: a commercial break of 15 s or less with no commercial in it | Either |

A bridge and an island are too short to react to: with an entry delay near 3 s and an exit delay of 2 to 5 s, reacting to a 5 s station ID mutes the start of the next program for longer than the station ID lasted. The benchmark still shows what they cost. Three measures count every second with nothing forgiven: program muted, commercials heard and station material heard. They are not part of the pass bar.

## Considered options

- **Only commercials make a commercial break** (ADR 0002). Dropped because it does not match what the detector is for, and because it made the hardest problem in the [research](../commercial-detection-research.md) mandatory: telling a promo from a commercial as it starts.
- **A third state for station material.** Dropped because nothing reacts to a promo differently from a commercial, so the detector would take on that same hardest problem to produce an answer nobody uses. The labels allow it later without relabeling.
- **Either answer accepted for all station material.** The right rule while the owner did not mind which; dropped once muting it became the goal.
- **Station material merged into the commercial breaks without being marked.** Less labeling, but the rule has now moved twice. With station material marked, the next change is a scorer setting, and the benchmark can say whether a detector's misses are commercials or station material.

The line follows common practice outside the project. Regulators and measurement firms count only third-party advertising as commercials (the EU's 20% limit exempts a broadcaster's announcements about its own programmes, [AVMSD Article 23](https://www.legislation.gov.uk/eudr/2010/13/article/23)). Tools that cut or skip remove everything that is not the program. [SponsorBlock](https://wiki.sponsor.ajay.app/w/Guidelines) does what the labels now do: it names each kind (paid sponsor, self promotion, preview) and leaves the reaction to the viewer.

## Consequences

- Every recording labeled under ADR 0002 has to be relabeled: its commercial breaks grow to take in the station material next to them, and the station material is marked. One recording was labeled when the rule changed.
- What is on air at a moment still never depends on what comes later, so a detector that does not look ahead ([ADR 0004](0004-no-look-ahead.md)) can get every moment right.
- The channel logo is no longer a clean sign of the program: a promo shown with the logo on is part of a commercial break.
- A commercial break can open with a promo or a sponsor credit, which lacks the silence and missing logo that announce a commercial.
- A labeler's doubt about a campaign spot now costs little. Whether it is a commercial or station material changes only the by-kind figures, not what the detector must report.
- Bridges stay. Both bridges in the first recording, at 00:30:05.4 and 01:14:47.9, are sponsor credits laid over the program between two runs of commercials, so they are still program, and the scorer accepts either answer for them.
- Tools that cut promos and sponsor credits together with commercials agree with the labels again, so they are fairer comparisons and better teachers. The [join_logo_scp comparison](../join-logo-scp-commercial-breaks.md) and the research survey were written under earlier rules; each says at its top what changed.
