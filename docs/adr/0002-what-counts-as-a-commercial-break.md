# Only commercials make a commercial break

> **Superseded on 6 December 2026 by [ADR 0005](0005-commercial-breaks-include-station-material.md):** a commercial break is now a run of commercials and station material. This file is kept as the record of the earlier rule.

A commercial break is a continuous run of commercials: advertising spots from someone other than the channel. Everything the channel airs itself counts as program, wherever it sits: promos, the channel's own campaign spots, sponsor credits (full-screen or laid over the program), station IDs, next-episode previews and coming-up-next cards. There is no exception, so one of these between two commercials ends one commercial break and starts another. In-program advertising (「PR」 segments, product placement) and whole-slot shopping programs (通販番組) count as program, as before.

The rule comes from labeling the first pilot recording (NTV, recorded 1 November 2026, labeled 5 December 2026). The promos, sponsor credits and coming-up-next card around its commercials felt like watching the channel's own programming, not a third party's commercial, so the labels left them out. That reading replaced the rule below, which had been written before any recording was labeled.

## Considered options

- **Everything around the main program is a commercial break.** The previous rule, drawn from watching 20 examples from the pilot recordings: program meant the main program only, and promos, sponsor credits, station IDs, previews and coming-up-next cards all belonged to the commercial break, even a sponsor credit laid over the program. Dropped because it did not match how the first full recording felt to label: 7 of its 24 commercial break edges would have moved 5 to 15 seconds into what looked like the channel's programming.
- **Commercials only, except that the channel's own material between two commercials belongs to the commercial break.** It would keep each commercial break in one piece. Dropped because a live detector cannot follow it: when a promo starts after a commercial, whether it counts as commercial break or program would depend on what airs after it, and a candidate never looks ahead ([ADR 0004](0004-no-look-ahead.md)).

## Consequences

- Every label depends on this rule, so changing it later means relabeling every recording. One recording was labeled when it changed.
- What is on air at a moment never depends on what comes later, so a detector that does not look ahead can get every moment right.
- The labeler has to tell the channel's own spots from commercials. A promo for a program is easy to spot; a campaign spot can look like any commercial (NTV's KARADA WEEK spot opens a run of commercials in the first recording, and counts as program).
- Two commercial breaks can be a few seconds apart: in the first recording a sponsor credit separates two runs of commercials twice, for 4.9 s and for 10 s. That is too short to be worth reacting to, so the scorer forgives a bridge, as it calls program of 15 s or less between two commercial breaks ([#42](https://github.com/hankehly/tv-commercial-detector/issues/42)). The labels still record them.
- A detector has to tell a promo from a commercial as it starts, to leave a commercial break on time when a promo follows its last commercial.
- Tools that cut promos or sponsor credits together with the commercials next to them will show edge offsets of 5 to 30 seconds against our labels. The [join_logo_scp comparison](../join-logo-scp-commercial-breaks.md) was written against the previous rule.
