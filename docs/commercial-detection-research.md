# Cheap cues and small models detect commercials live

A survey, written in December 2026, of how to detect commercial breaks live on one laptop, and of the features a detector could use. It replaces an earlier summary of a ChatGPT discussion, which is still in git history. The researchers' working notes are not in the repository.

Nobody has published a detector that does what this project needs, but every part needed to build one exists, is cheap, and fits on the MacBook. The survey found no paper, product or open-source tool that detects commercial breaks live with no look-ahead on Japanese terrestrial TV, none that treats promos and sponsor credits as program, and none that reports entry delay or exit delay at all. What the evidence supports instead is a stack of small things: a **silent hard cut** to find an edge within about half a second, the **channel logo** as a fast "this is program" signal, the **15-second grid** to confirm a commercial break and to know exactly when it can end, a small pretrained picture encoder and sound encoder to judge the first seconds of something never seen before, and a small calibrated classifier with a duration-aware state machine on top. **Jev should not be the live decision layer**: it is hosted only in the United States, cannot learn from our labels, and its own documentation says it is weak at the numbers, durations and counts that our features consist of; it is worth one offline experiment costing about ten cents as a labeling aid. JEPA video encoders are real but are aimed at motion, are estimated to cost 50 to 150 times more than a per-frame image encoder, and are not the first thing to try. The hard problem under our strict rule is not finding edges but telling a third-party commercial from the channel's own promo in its first one to three seconds, and only on-screen text, speech, the logo and a labeled repetition memory can do that. Almost every delay and cost figure in this report is an estimate or a self-reported number, so the first experiment is a measurement on our own labeled recording, not a model.

> **Written under an earlier rule.** This survey was written while [ADR 0002](adr/0002-what-counts-as-a-commercial-break.md) counted only commercials as a commercial break, so it treats promos, sponsor credits and station IDs as program. Since 6 December 2026, [ADR 0005](adr/0005-commercial-breaks-include-station-material.md) counts that station material as part of the commercial break. The evidence and costs below still hold; the table says what to read differently.
>
> | Part of this survey | As written | Read it as |
> |---|---|---|
> | The channel logo | Logo on always means `PROGRAM`, since a promo with the logo on is program | Logo on is evidence for the program, not proof: a promo with the logo on is part of a commercial break |
> | Promo versus commercial, the "hard problem" and experiment 5 | Needed to leave a commercial break on time when a promo follows the last commercial | Not needed for the state. It only feeds the by-kind figures. The hard problem is now telling station material from the program, above all with the logo on or at the start of a commercial break |
> | Exit delay target | A promo after the last commercial needs 1 to 3 s of content evidence | The exit waits for the program itself |
> | The 17% prior for commercial airtime | Matches our definition | A floor: commercial breaks also hold station material, whose share is not measured yet |
> | The open tension about holding `COMMERCIAL_BREAK` through a promo or sponsor credit | To settle with the owner | Settled: holding through station material between two runs of commercials is right, and a Western-style minimum program length is usable |
> | Labeling promos, sponsor credits and the rest as named kinds of program | A recommendation | Done in one step: station material is marked inside each commercial break, as one kind |
> | Tools that count promos as commercial | Differ from our labels | Agree with our labels |

## What success looks like, and the short answers

The detector's job is to say `COMMERCIAL_BREAK` or `PROGRAM` moment by moment, quickly and steadily, on one laptop. The project already scores candidates on six things. No source gives targets for them, because no source measures them, so the table below is a proposal built from the floors the evidence suggests. It is a starting point for the owner to adjust, not a finding.

| Score | Proposed first target | Where the number comes from |
|---|---|---|
| Entry delay | median 3 s or less, 90th percentile 6 s or less | A classifier needs 2 to 5 s of a never-seen commercial; a silent cut is known in 0.3 to 0.5 s; the logo goes off after about 1 s |
| Exit delay | median 2 s or less when the logo returns, 5 s or less otherwise | Logo debounce is about 0.83 s; a promo after the last commercial needs 1 to 3 s of content evidence |
| Startup delay | 5 s or less, always inside the 15 s trial run | Logo on screen settles `PROGRAM` in about 1 s; inside a commercial break the next silent join is at most 15 s away |
| Missed commercial breaks | 0 | Every commercial break lasts at least one 15 s commercial and ends on a silent cut |
| False flips | 1 or fewer per hour of broadcast | Each tenfold cut in false switches costs a fixed number of extra seconds of delay (Appendix A) |
| Processing speed | 0.3 s or less per second of broadcast | The whole recommended stack is estimated at well under this |

The short answers to the owner's questions are in the next table. Each is explained in its own section below.

| Question | Short answer | Confidence |
|---|---|---|
| Can commercial breaks be detected live without sending pictures to a large model? | Yes. Every working system found is built from cheap per-second cues plus a small model and a state machine | High for the design, unmeasured for our delays |
| Which features carry the most weight in Japan? | Silent hard cut, channel logo, 15 s grid, then picture and sound embeddings, then text | High for the first three, which rest on an industry standard and on our own recordings |
| Is Jev worth trying? | Not as the live detector. Yes as a ten-cent offline experiment on promo versus commercial text | High for the first part |
| Are JEPA encoders worth trying? | Later, as an optional extra input. Small per-frame image encoders come first | Medium; nobody has tested either on this task |
| Can it run on the M1 Pro? | Yes. Image encoders cost 1 to 20 ms per frame; the temporal model costs microseconds. Speech recognition and small vision-language models are the only heavy parts and are optional | Medium; no figure was measured on an M1 Pro |
| What will be hard? | The first 1 to 3 s of a never-seen commercial, and a promo that follows the last commercial of a commercial break | High |

## Japanese broadcasts give three strong cues and one hard problem

Japanese commercials are delivered to the stations under a written standard, and that standard hands a detector its best signals. The joint standard of the commercial broadcasters' association and the advertising agencies' association requires every commercial to be **silent for at least its first 0.5 s and its last 0.5 s**, to start on an exact frame with **no black lead-in**, and to be a fixed length that the metadata states in seconds ([delivery standard, July 2022 revision](https://www.bs11.jp/sales/%E3%83%86%E3%83%AC%E3%83%93%EF%BC%A3%EF%BC%AD%E7%B4%A0%E6%9D%90%E6%90%AC%E5%85%A5%E5%9F%BA%E6%BA%96%E3%80%902022%E5%B9%B47%E6%9C%88%E6%94%B9%E8%A8%82%E7%89%88%E3%80%91%20.pdf)). Two commercials back to back are therefore separated by about one second of silence and a hard picture cut. Commercials are sold in 15-second units, and a media buyer states the current practice as 15 seconds and multiples of it ([Programmatica](https://www.programmatica.co.jp/ume-blog001/)). This was the one document the researchers read in full text, so these are the firmest numbers in the report.

The third cue is the channel logo. Japanese stations basically never show their logo during commercials ([Wikipedia: コマーシャルメッセージ](https://ja.wikipedia.org/wiki/%E3%82%B3%E3%83%9E%E3%83%BC%E3%82%B7%E3%83%A3%E3%83%AB%E3%83%A1%E3%83%83%E3%82%BB%E3%83%BC%E3%82%B8)), and our own pilot recordings agree: on four of five Tokyo channels the logo was on for 67 to 158 minutes of each recording and went away 9 to 29 times, mostly for stretches of 30 to 180 s ([Making logo files](making-logo-files.md)). TV Tokyo is the exception. Its logo is only 10% opaque in our recordings and the classical detector finds nothing ([Making logo files](making-logo-files.md)).

Three cues that Western tools rely on do not hold here. The delivery standard forbids black at the head of a commercial, and no Japanese tool or patent found uses black separator frames; no source measures them on air, so this is cheap to confirm on our recordings. "Commercials are louder" was removed on purpose: since 1 October 2012 programs and commercials share the same target of minus 24.0 LKFS, and commercials outside the rule are not aired ([JAAA briefing](https://www.jaaa.ne.jp/wp-content/uploads/2018/09/705e4a578fad74eafd3fabe482b4e15d1.pdf)). The old recorder trick of watching for a switch between bilingual or mono program sound and stereo commercial sound only works when the program itself is not plain stereo, and a 2004 test already found a recorder using it set no chapters at all on two stereo dramas ([ITmedia, 2004](https://www.itmedia.co.jp/news/article/0410/19/1041019109/)).

The prior is useful too. An industry survey of the five Tokyo key stations over one week in October 2025 counted 144 h 37 min of commercial airtime, excluding promos ([caption council release, November 2025](https://www.jaaa.ne.jp/wp-content/uploads/2025/11/jimakucm_251111.pdf)). Divided by five stations and 168 hours that is about **17% of airtime**, which matches our definition because promos are left out. The division is the researchers' arithmetic and assumes 24-hour broadcasting.

The hard problem is everything the channel airs itself. Promos, sponsor credits, station IDs and coming-up-next cards share the commercials' timing: they last 5, 10, 15 or 30 s, they sit between silent hard cuts, and they often have no logo. One hobby project that labeled 24 recordings states plainly that a promo with the logo on cannot be detected from the logo alone, and found logo-less next-episode previews, sponsor credits and openings marked as commercials in several recordings ([kotatsu issue #2168](https://github.com/SlashNephy/kotatsu/issues/2168)). In our first labeled NTV recording, 7 of 24 commercial break edges had a promo, sponsor credit or coming-up-next card within 5 to 15 s ([ADR 0002](adr/0002-what-counts-as-a-commercial-break.md)). Every existing tool wants these items removed along with the commercials, so no tool has ever tried to keep them apart the way our rule requires.

## The feature catalogue: what each signal tells us, what it costs, how fast it speaks

A feature is useful for one of two jobs. An **edge** cue says "something changed right here" within about a second but usually cannot say which side is the commercial. A **state** cue says "this has been a commercial for a while" and needs several seconds to tens of seconds of evidence. The classic literature is blunt about why both are needed: with only a few seconds and no context, even a person finds it hard to tell a commercial from a program ([Hua, Lu and Zhang, 2005](https://www.cecs.uci.edu/~papers/icme05/defevent/papers/cr1105.pdf)), and Amazon's team found the same below about 3 s ([Liu et al., WACV 2023](https://cdn.amazon.science/3f/1a/d55611204b2791cb2ef97e3f98b5/a-deep-neural-framework-to-detect-individual-advertisement-ad-from-videos.pdf)).

In the six tables that follow, costs and delays are the researchers' estimates unless a source is linked in the text around the table. Nothing in them was measured on our recordings or on an M1 Pro.

### Audio: silence marks the edge, everything else needs seconds

Only three sound cues can place an edge within about a second: the silent gap, an abrupt change in the sound, and a switch in the audio channel layout when the program is not plain stereo. The Japanese cutting tools confirm that the silence survives to air: chapter_exe, as our tool chain runs it, treats a silence as at least 8 frames (0.27 s) with every sample at or below about minus 56 dBFS and looks for a scene change within 4 frames ([join_logo_scp comparison](join-logo-scp-commercial-breaks.md)). Whether the silence is still that deep after the tuner app, the loopback device and our recording codec is unmeasured.

| Feature | What it tells us | Cost on the laptop | Delay it adds | Edge or state | Expected on Japanese TV under our rule |
|---|---|---|---|---|---|
| True-silence gap of 0.3 to 0.5 s | A boundary may be here, timed to a frame or two | Negligible | 0.3 to 0.5 s | Edge, no direction | Strong. Guaranteed on the commercial side by the delivery standard; about 1 s wide between two commercials. Also fires at speech pauses |
| Silence spacing on the 15 s grid | We are inside a commercial break | Negligible | One commercial length (15 s) | State | Strong for commercials. Promos sit on the same grid |
| Loudness level (0.4 s and 3 s windows) | The level changed | Very low | 0.4 s or 3 s | Weak edge | Weak. Same loudness target on both sides since 2012 |
| Loudness range, crest factor, density | The mix is dense and flat | Very low | 3 to 10 s | State | Unknown. A hypothesis with no Japanese measurement |
| Spectral statistics (MFCC, centroid, flux) | A music bed and a bright mix | Low | 1 to 5 s | State | Medium. Variety programs with music and sound effects look similar |
| Audio break (sudden change between the last few seconds and the ones before) | The content changed | Low | 1.5 to 3 s | Edge, no direction | Medium to high for edges. Fires at ordinary scene changes too |
| Speech, music and speech-over-music ratios | A voice-over on a music bed | Low | 0.5 to 1 s per score, 5 to 10 s for a ratio | State | Medium. Supporting evidence only |
| Stereo width, or a switch from bilingual or 5.1 to stereo | Left the main program | Negligible | Under 0.5 s | Edge with direction, when it applies | Situational. Works only on bilingual, mono or surround programs; promos are stereo too; may not survive our recording chain (untested) |
| Jingle or sound logo | A commercial is ending | Medium | 1 to 3 s, and it comes at the end | Event | Unknown. The public training class is small and not Japanese |
| Speaker changes, speech rate | Slow supporting evidence | Medium to high | 5 to 30 s | State | Unknown. Panel programs change speaker constantly |

Loudness windows are defined by the broadcast metering standard ([EBU Tech 3341](https://tech.ebu.ch/docs/tech/tech3341.pdf)). For speech and music ratios, Silero VAD costs under 1 ms per 30 ms chunk on one CPU thread ([Silero VAD](https://github.com/snakers4/silero-vad)), but it answers "is someone speaking", not "is there silence", so the plain energy gate stays the edge detector. The one audio-only study built on silences (Portugal, 2018) did worst on the channel whose commercial breaks contained the channel's own promos "without clear silence boundaries" ([Ramires et al.](https://arxiv.org/abs/1811.02411)). For us that would be good news, because promos are program, but whether Japanese promos lack the silence is disputed between the notes (Appendix B) and must be measured.

### Picture: the logo is a fast "this is program" signal, not a commercial signal

Only three picture cues have ever carried a detector alone: separator frames, the channel logo, and cut rate. The first fails in Japan and the third is slow, which leaves the logo. Under our rule the logo is more useful than it is for the cutting tools, because a promo with the logo on is program for us anyway.

| Feature | What it tells us | Cost on the laptop | Delay it adds | Edge or state | Expected on Japanese TV under our rule |
|---|---|---|---|---|---|
| Hard cut (histogram or frame difference) | A new shot starts on this frame | Negligible | 1 frame | Edge, no direction | Strong when paired with silence. Commercials start on an exact frame with no black |
| Black or single-color separator frames | A separator between items | Negligible | 0 to 0.4 s | Edge | Fails as a main cue. The delivery standard forbids black at the head; no Japanese tool uses it |
| Channel logo, template prepared per channel | Program is on air when the logo is on | Low (edge map in one corner) | About 1 s (25-frame debounce) to 3 s | Fast state, both directions | Strong one way: "logo on means program". "Logo off" is weak. Does not work on TV Tokyo with a classical detector |
| Channel logo, learned on the fly | Same | Low | 50 s to several minutes before any evidence exists | Not usable at startup | Not for live use. Ship templates instead |
| Cut rate, shot length | Editing pace | Negligible | 10 to 30 s | State | Unknown. Japanese variety programs are densely edited |
| Motion, edge change ratio, frame difference | "Action" | Low at thumbnail size | Seconds to tens of seconds | State | Unknown. A guard against false flips at best |
| On-screen text layout (share of each grid cell covered by text, and how fast it changes) | Text-heavy, fast-changing picture | Medium (a text detector per frame) | A few seconds | State | Unknown, and may be reversed: Japanese programs carry heavy on-screen text |
| End card or still product picture | A commercial is ending | Medium | At the end of the item | Event | Untested |
| Aspect ratio, letterbox, resolution change | The picture format changed | Negligible | 1 frame | Edge | Little value expected on all-16:9 HD channels (an inference, no source) |

The logo debounce comes from logoframe, which declares the logo on or off only after 25 frames ([logoframe readme](https://github.com/sogaani/JoinLogoScp/blob/master/logoframe/readme.txt)). Tools that learn the logo from the footage need 50 samples at one per second ([Comskip source](https://github.com/erikkaashoek/Comskip/blob/master/comskip.c)) or about 3,000 frames ([noad README](https://github.com/madmartin/noad/blob/master/README.en)), which is why a live detector should ship a logo file per channel. Lienhart measured 20.9 strong hard cuts per minute in commercials against 3.7 elsewhere on 1996 German TV, but advised margins of 10 to 30 s at each end of a detected block ([Lienhart et al.](https://madoc.bib.uni-mannheim.de/800/1/TR-96-016.pdf)), which is the size of delay to expect from pace features used alone. A later German study found a hard-cut feature fired in 59 of 98 commercial windows but also in 45 of 105 music-video windows ([Glasberg et al., 2006](https://www.cecs.uci.edu/~papers/icme06/pdfs/0001481.pdf)).

How to read the logo is a decision rule, so it belongs in a table. The thresholds come from the tools and from hobby measurements, and all need tuning on our labels.

| Observation | What it supports | Confidence | Why |
|---|---|---|---|
| Logo clearly on for 25 frames (0.83 s) in a plain corner | `PROGRAM` | High | Commercials basically never carry the logo; logo-bearing promos are program under our rule |
| Logo turns on during a commercial break | Exit, at once | High, but the logo returned 5.9 s late in one measured case | Nothing third-party carries it |
| Logo off for a few seconds | Weak evidence for a commercial | Low alone | Promos, sponsor credits, station IDs, openings and some whole programs also drop it |
| Logo off, plus a silent hard cut, plus a first 15 s unit completed on the grid | `COMMERCIAL_BREAK` | High | The join_logo_scp recipe |
| Logo off for more than about 180 s with no 15 s structure | Probably a program that hides or covers the logo | Medium | TBS's Sunday programs cover the corner with captions for minutes at a time |
| Corner filled by a large, changing graphic | Logo state unknown; use other cues | n/a | A banner is large and its text changes; a logo is small and fixed |

The late-return figure, and a case where the logo faded out 4.1 s before a sponsor credit began, come from two hobby projects' own recordings ([kotatsu issue #2168](https://github.com/SlashNephy/kotatsu/issues/2168); [denpa PR #1193](https://github.com/danything/denpa/pull/1193)). The banner rule comes from the same project ([kotatsu issue #1883](https://github.com/SlashNephy/kotatsu/issues/1883)).

### Timing and structure: the 15-second grid confirms and predicts, it never opens

Every working tool leans on timing rules at least as hard as on picture features. Used live, each rule pays off only after the thing it measures has ended, so a 15 s commercial is recognised by its length 15 s after it starts. The grid therefore cannot give a fast entry. Its live value is different: once one edge is known, the next ones are predictable, so the detector knows the exact frame at which an exit can happen.

| Feature | What it tells us | Cost | Delay it adds | Edge or state | Expected on Japanese TV under our rule |
|---|---|---|---|---|---|
| Next edge due at +15, +30 or +60 s (within about 0.5 s) | Entry was right; where to look for the exit; where a missed edge must be | Negligible | 15 s for the first confirmation, none for predicted edges | State, plus edge prediction | Strong for commercials. Cannot separate promos, which are 15 or 30 s too |
| No edge by +30 s (or +60 s) after an entry | The entry was false; retreat | Negligible | 30 to 60 s | State | Useful as a safety net |
| An item that ends off the grid (5 or 10 s) | A sponsor credit, promo or coming-up-next card, so program | Negligible | Known only when the item ends | State | Useful. Sponsor credits are most often about 10 s; 5 s items are mostly station material |
| Commercial break length so far | The chance that the next edge is the exit | Negligible | None | Prior | Our recordings show stretches of 30 to 180 s |
| Minimum time in a state | Short blips are not real | Negligible | Adds its own length to the delay | Rule | Time in `PROGRAM` must stay short, because two commercial breaks can be 5 to 10 s apart |
| Clock time and program guide slot edges | Mixed station material is likely near slot edges | Negligible | None | Prior | No published statistics. Measure from our labels |
| A sponsor credit or "after the commercials" announcement just before | Commercials are about to start | Depends on the detector for it | It comes before the edge | Prior | Plausible, unquantified |

The tolerance for "on the grid" is set by the tools: a JVC recorder patent uses about 300 ms per 15 s ([JP4547678B2](https://patents.google.com/patent/JP4547678B2/en)), join_logo_scp treats a match within 0.4 s as strongest ([join_logo_scp comparison](join-logo-scp-commercial-breaks.md)), and a hobby dynamic-programming detector gives zero credit at 0.6 s off ([denpa PR #1193](https://github.com/danything/denpa/pull/1193)). An NTT system that picks the series of silent cuts best matching 15, 30 and 60 s lengths reports precision 93.9% and recall 99.0% on 742 commercials in 17 hours, and infers a missing edge from the previous edge plus the defined length ([NTT, US20210241324A1](https://patents.google.com/patent/US20210241324A1/en)). All three work with hindsight over the whole recording. No source uses the grid live to anticipate the end of a commercial break; that is our own design step.

Two cautions apply. Long shopping commercials of 90 to 120 s with no silence inside broke detectors capped at 60 s per commercial, although the measured cases are on satellite channels, not terrestrial ([kotatsu issue #1958](https://github.com/SlashNephy/kotatsu/issues/1958)). And the prime-time rules cap commercials per program (for example 3 minutes in a 30-minute program) but leave the slots between programs out of the count ([民放連放送基準](https://www.tv-tokyo.co.jp/main/yoriyoi/nab.html), read through a summariser), so the densest and most mixed stretches sit around the top and bottom of the hour.

### Text from OCR and speech: slow, but the best hope for promo versus commercial

Text is the only family of features aimed at what an item says, not how it is packaged. That makes it slow for catching edges and valuable for the one distinction the timing cues cannot make. A sponsor credit carries a near-fixed phrase, "…の提供でお送りします", and smaller sponsors get the generic "ご覧のスポンサーの提供でお送りします" with names on screen only ([Wikipedia: 提供クレジット](https://ja.wikipedia.org/wiki/%E6%8F%90%E4%BE%9B%E3%82%AF%E3%83%AC%E3%82%B8%E3%83%83%E3%83%88)).

| Feature | What it tells us | Cost on the laptop | Delay it adds | Edge or state | Expected on Japanese TV under our rule |
|---|---|---|---|---|---|
| The word 提供 on screen (OCR) or spoken (keyword spotting) | This item is a sponsor credit, so program; commercials often follow or have just ended | OCR at about 1 frame per second is affordable; speech recognition is the heaviest audio part | 1 to 3 s by OCR, 2 to 5 s or more by speech | Item label | Strong hypothesis. How often the phrase is spoken was not quantified |
| Promo text: a program title, "今夜", "このあと", "毎週", an air time | This item is a promo, so program | Same | 1 to 3 s | Item label | Hypothesis. The best available cue for a logo-less 15 or 30 s promo |
| Commercial text: "検索", "新発売", "税込", a phone number, a URL | This item is a commercial | Same | 1 to 3 s by OCR, 5 to 15 s by speech | State | Hypothesis. The word lists are unsourced guesses to test |
| Text classifier on a rolling transcript | The speech sounds like a commercial | High | 5 to 15 s | Slow state | Unknown in Japanese. Speech over music is where recognisers do worst |
| Closed captions and other stream data | Captions go quiet around every edge | Needs the transport stream, which we do not have | Immediate | Edge | Not available from decoded picture and sound. About 22% of commercial airtime carries its own captions |

The timings rest on thin evidence. Apple's Vision OCR is reported at 131 to 207 ms per image by a Python wrapper's README, self-reported and with the hardware not stated ([ocrmac](https://github.com/straussmaximilian/ocrmac)). The only study that detects commercials from transcripts alone (Spanish radio) used 10 to 40 s windows and reached its best F1 of 87.76 at 40 s ([RADIA](https://arxiv.org/abs/2403.03538)). Whisper small transcribed a 39-minute file 31 times faster than real time on an M4 MacBook, which is whole-file throughput, not streaming delay ([Classmethod](https://dev.classmethod.jp/articles/20260506-macscribe-mlx-whisper/)). Japanese-tuned options exist, such as Kotoba-Whisper v2.0 ([model card](https://huggingface.co/kotoba-tech/kotoba-whisper-v2.0)) and Moonshine ([repository](https://github.com/moonshine-ai/moonshine)), but no streaming delay figure for Japanese on Apple Silicon was found. The caption share is from the same industry survey cited earlier.

One piece of outside evidence says the promo distinction is learnable from words when labels exist: a transcript model for YouTube separates paid sponsorships from "self/unpaid promotions" ([sponsorblock-ml](https://github.com/xenova/sponsorblock-ml)). No paper or project measures it for TV, in any language.

### Learned embeddings: millisecond-cheap per frame, untested for this job

A pretrained encoder turns a frame or a second of sound into a list of numbers that a small classifier, trained on our labels, can read. This is the practical way to judge something never seen before. The costs are small; the unknown is accuracy, because no published work tests any of these encoders on commercial versus program, let alone on commercial versus promo.

| Feature | What it tells us | Cost on the laptop | Delay it adds | Edge or state | Expected on Japanese TV under our rule |
|---|---|---|---|---|---|
| Per-frame image encoder at 2 to 5 frames per second, with a small trained classifier | This looks like a commercial, or like a program | 3 to 50 ms per second of broadcast | 0.2 to 0.5 s per frame; a usable guess in 1 to 3 s | Fast state | Untested. Must be trained on our labels; promos look "produced" too |
| Difference between consecutive frame embeddings | A cut, and the editing pace | Free once the encoder runs | One frame interval | Edge | Fine |
| Similarity to text prompts ("a product on a plain background", "a news studio") | Sub-cues, fed to the classifier as extra inputs | Free once the encoder runs | Same | State | Untested. "Commercial" is not a visual category, so prompts for the label itself are risky |
| Extra encoder pass on a corner crop | Logo and corner overlays that a 224-pixel downscale destroys | 1.5 to 10 ms each | Same | State | Plausible route for TV Tokyo's faint logo; untested |
| Sound tagger embedding and its speech, music and jingle scores | This sounds like a commercial | Very low | 1 to 2 s for a quick guess, 5 to 10 s to be reliable | State | No tagger has a commercial class. Train a classifier on the embedding |
| Streaming video encoder (MoViNet-Stream) | Causal video features, frame in, state carried | 5 to 76 ms per frame on a 2019 phone CPU | 0.2 s at 5 frames per second | State | Untested; needs conversion work on macOS |
| V-JEPA 2.1 ViT-B on a 16-frame window | Motion and dynamics | Estimated 0.1 to 0.85 s per window, on the GPU | 0.5 to 1.5 s built-in lag, plus stride, plus compute | State | Not the first choice (see the JEPA section) |
| Small vision-language model answering yes or no on one frame | Reads the frame like a person would | Estimated 1.5 to 3 s per call for a 3 to 4 billion parameter model | 1 to 3 s | Slow second opinion | Untested on Japanese on-screen text |

Measured anchors exist for a few rows. A SigLIP 2 ViT-B/16 image encoder runs at about 133 images per second through Core ML on an unnamed M-series Mac ([model card](https://huggingface.co/batmac/ViT-B-16-SigLIP2-Image-CoreML)). MobileCLIP-S2 takes 3.6 ms per image on an iPhone 12 Pro Max ([apple/ml-mobileclip](https://github.com/apple/ml-mobileclip)). MoViNet-Stream's figures are from a Pixel 4 ([TensorFlow blog](https://blog.tensorflow.org/2022/04/video-classification-on-edge-devices.html)). For sound, YAMNet has 3.7 million weights and a 0.96 s window ([YAMNet README](https://github.com/tensorflow/models/blob/master/research/audioset/yamnet/README.md)), and the EfficientAT taggers start at under 1 million parameters ([EfficientAT](https://github.com/fschmid56/EfficientAT)); no Apple Silicon timing was found for either. The nearest thing to field evidence is a German hobby tool that pairs a frozen MobileNetV2 embedding with a tiny head and runs far faster than real time on Apple Silicon, but its accuracy is self-reported ([tv-detect](https://github.com/simonchrz/tv-detect)). In the one study with a clean comparison (Indonesian TV, per shot), picture alone reached 91.54% and adding sound raised it to 93.26%, and without pretraining sound alone managed 72.46% against 85.59% for picture; Amazon, meanwhile, found that sound alone located 584 of 621 commercials against 609 with picture added ([Wardana and Wibowo, 2023](https://journal.ugm.ac.id/ijccs/article/download/76058/36987); [Liu et al., WACV 2023](https://cdn.amazon.science/3f/1a/d55611204b2791cb2ef97e3f98b5/a-deep-neural-framework-to-detect-individual-advertisement-ad-from-videos.pdf)). So the working split is sound to time the edges, picture to decide what is on.

### Repetition memory: a second airing is recognised in 2 to 5 s

Most commercials repeat, so a memory of what has aired can recognise a commercial the second time. The project dropped identification as its goal ([ADR 0001](adr/0001-detection-not-identification.md)), and that stands: a memory answers "has this aired before", not "is this a commercial", and first airings are invisible to it. As one feature among several it is cheap and precise. This report calls the stored items "audio signatures"; the literature calls them fingerprints, a word our glossary reserves for the hash of a recording file.

| Feature | What it tells us | Cost | Delay it adds | Edge or state | Expected on Japanese TV under our rule |
|---|---|---|---|---|---|
| Audio signature match against earlier broadcasts | This exact item aired before, and how long it is, so when it will end | Tiny: an estimated 30 MB per channel-day | 2 to 5 s | State, plus a known end time | Strong for repeats. Promos repeat too, so each stored item needs a label |
| The same item seen on two channels | It is not a channel's own promo | Same | Same | Item label | Promising way to label repeats without a person (an inference, untested) |
| Labeled memory of station material (sponsor-credit jingles, station IDs, promos) | Program | Tiny | 2 to 5 s | Item label | One human decision is reused for every later airing |
| List of items the classifier got wrong | Override the classifier next time | Tiny | 2 to 5 s | Override | Borrowed from a live radio detector |
| Memory of the last seconds before the commercial break | The scene replayed after the commercial break, so exit confirmed | Small | 1 to 3 s | Exit confirmation | Japan-specific practice; unquantified |

A 2006 Google study matched 5-second sound snippets and verified by picture, reaching about 99% precision and 95% recall for repeated commercials on four days of TV; 12.5% of commercials aired only once in that sample and were out of reach, and 487 minutes of program material repeated as well ([Covell, Baluja and Fink](https://storage.googleapis.com/gweb-research2023-media/pubtools/pdf/55.pdf)). The Japanese academic line does the same in bulk: NII's method reports 97 to 98% accuracy mining repeats from archives, with no training data ([NII poster, 2012](https://www.nii.ac.jp/userimg/openhouse/2012/111.pdf)). The override list comes from Adblock Radio, which keeps signatures only for the training samples its network gets wrong ([design write-up](https://www.adblockradio.com/blog/2018/11/15/designing-audio-ad-block-radio-podcast/)). The share of first airings on Japanese TV is unknown. A candidate that uses a memory must be scored with the memory empty as well, and the memory may hold only what aired before the moment being judged, or it becomes look-ahead.

## What sits on top: a small calibrated score and a duration-aware state machine

Features do not decide anything alone. Something has to turn them into a steady state with small delays and few false flips. The evidence here is consistent: this layer can be very small, and what matters is the decision rule and how honestly it is trained and tested.

**Rules and state machines** are what every practical system ends with. The Japanese tools are ready-made rule sets, and the dynamic-programming version runs in 0.7 s for a three-hour recording ([denpa PR #1193](https://github.com/danything/denpa/pull/1193)), cheap enough to re-solve over a sliding window every second. Their rules use hindsight ("between two runs of commercials", "a multiple of 15 s" checked after the section ends), so a live version must turn each into a prediction: if this is a commercial, a silent cut is due at +15.0 s. One live muting project gives a useful shape, although its claims are self-reported: no single ordinary cue may switch the state alone, two that agree may, and positive program evidence such as the logo returning ends a hold early ([AdHush](https://github.com/socrtwo/adhush)).

**Duration-aware models** write the 15/30/60 s lengths down instead of asking a network to learn them from a handful of recordings. An explicit-duration (semi-Markov) filter gives each state a length distribution ([Yu, 2010](https://www.cs.ubc.ca/~murphyk/Teaching/CS540-Spring10/projects/Yu-hsmm09.pdf)); by the researchers' arithmetic from that paper's cost formula, its forward pass needs on the order of a thousand multiplications per step at our scale. Bayesian online change-point detection tracks exactly the quantity we need, the time since the last edge, with a prior on when the next change can happen ([Adams and MacKay, 2007](https://arxiv.org/pdf/0710.3742)). The researchers found no published explicit-duration model for commercial detection, so this is a well-founded design, not a proven one.

**Small causal sequence models** are the evidence-backed way to learn from a stream of features. In online action detection, a single GRU on frozen features (MiniROAD) matched heavy streaming transformers at about 0.4% of their compute, and the gain from better frozen features (3 to 5 points) was larger than the gain from two years of fancier architectures (1.4 points) ([MiniROAD](https://openaccess.thecvf.com/content/ICCV2023/papers/An_MiniROAD_Minimal_RNN_Framework_for_Online_Action_Detection_ICCV_2023_paper.pdf); [CMeRT](https://arxiv.org/html/2503.18359v1)). Amazon saw the same on commercials: LSTM, transformer and plain average pooling all landed between 96.2% and 97.1% ([Liu et al., WACV 2023](https://cdn.amazon.science/3f/1a/d55611204b2791cb2ef97e3f98b5/a-deep-neural-framework-to-detect-individual-advertisement-ad-from-videos.pdf)). The same literature carries a warning: the best method for detecting the start of an action scored only 19.5% within a 1 s tolerance, and all earlier methods were under 4% ([StartNet](https://ar5iv.labs.arxiv.org/html/1903.09868)). Entry delay will be the hard score.

**Calibrated classifiers** are what the owner admired in Jev, available locally. Logistic regression is well calibrated by itself; boosted trees need a calibration step fitted on held-out data, with the simpler sigmoid method preferred below about 1,000 samples ([scikit-learn calibration guide](https://scikit-learn.org/stable/modules/calibration.html)). A large 2024 benchmark of "decide early" methods found a plain probability threshold on a good classifier among the best performers, with the sophisticated methods suffering badly without calibration ([ECTS benchmark](https://arxiv.org/html/2406.18332v6)). Boosted trees on windowed features plus hand-made "seconds since the last silent cut" inputs are a sensible first learned candidate, but no study compares them with a GRU for this task.

**Fast-slow two-tier designs** let a cheap always-on tier decide while an expensive tier checks in the background. Working examples are a logo match followed by a local vision model only on doubt ([tv-commercial-detection](https://github.com/PushItToProd/tv-commercial-detection)) and a neural classifier with a signature override list ([Adblock Radio](https://www.adblockradio.com/blog/2018/11/15/designing-audio-ad-block-radio-podcast/)). The rule that follows is strict: the fast tier must never wait for the slow one, or the slow tier's delay becomes entry and exit delay. A reversal from the slow tier is itself a false flip, so the slow tier must be judged by how many flips it prevents against how many it causes. Nobody has measured that for commercial detection.

The recommended starting values for the decision layer are below. They are the researchers' proposals, to be tuned on labeled recordings, not values from the literature.

| Rule | Starting value | Protects against | Cost in delay |
|---|---|---|---|
| Enter `COMMERCIAL_BREAK` when evidence accumulated since the last silent cut crosses the upper threshold | 4.5 (about 1 false switch in 100 tests) | False flips inside programs | About 2 to 4 s of entry delay |
| Exit to `PROGRAM`, testing afresh at every predicted edge | 3.0 at an on-grid edge once the commercial break has lasted 60 s or more; 4.5 otherwise | Leaving in the middle of a commercial break; staying too long | About 2 to 3 s at a real end |
| Exit at once when the logo is on | 25 frames (0.83 s) | Late exits | About 1 s |
| Two thresholds on a smoothed probability, if no evidence test is used | On at 0.8 or more, off at 0.4 or less | Chatter | Small |
| Minimum time in `COMMERCIAL_BREAK` | 10 to 13 s | Blips of 1 to 3 s | None at real edges; the shortest commercial is 15 s |
| Minimum time in `PROGRAM` | 3 to 5 s | Chatter after an exit | Must stay short |
| Retreat if no on-grid edge follows an entry | By +30 s, or +60 s at the latest | A false entry that sticks | None |
| Report `UNKNOWN` | Only at startup, and when undecided for more than about 2 s after a detected edge | Confident wrong states | Counts as a false flip away from an edge |

There is one open tension to settle with the owner. Western tools require a program segment of 60 to 120 s before they will accept a new commercial break, and under our rule that would be wrong, because a 15 s promo between two runs of commercials is program. At the same time the planned scorer forgives gaps of 15 s or less (issue #42), so holding `COMMERCIAL_BREAK` through a 5 or 10 s sponsor credit will not be penalised, while holding through a 15 or 30 s promo will.

## Jev is a hosted text judge, not a live detector for this laptop

The straight answer: **do not build the live detector on Jev, and do not expect it to beat a small local model on our features.** Run one small offline experiment to see whether it can label the promo-versus-commercial distinction from text. The reasons are structural and mostly come from the vendor's own pages.

Jev is a closed, hosted model from TypeSafe AI, launched on 15 September 2026. You send it a description of a situation plus fixed questions (yes or no, pick one, rate on a scale) and it returns probabilities; it does not write text ([TypeSafe blog](https://typesafe.ai/blog/introducing-system-one-models-and-jev); [docs](https://docs.typesafe.ai/introduction)). The "System One" name borrows Kahneman's fast, intuitive thinking. The low latency the owner heard about is real and independently confirmed: about 0.14 s on the server and 0.25 to 0.85 s end to end depending on the route, as measured by a reseller and by community tests ([AI/ML API](https://aimlapi.com/blog/what-is-jev); [Laya model card](https://huggingface.co/convaiinnovations/laya)). The vendor's own "193.6x faster" headline is a vendor claim that the post itself calls the high end.

Five facts decide the question for us.

| Fact | Source | What it means for a live detector |
|---|---|---|
| Hosted in the United States only; no download, no on-device option | [privacy policy](https://typesafe.ai/legal/privacy-policy); [models page](https://docs.typesafe.ai/models.md) | Every decision is a round trip across the Pacific, landing exactly on the edges we are scored on. The estimate is 0.3 to 0.5 s typical with a longer tail. Nobody has measured it from Japan |
| "Not fine-tuned or LoRA-adapted with customer data" | [models page](https://docs.typesafe.ai/models.md) | It cannot learn from our labels. Where labels exist, a trained model wins: an open look-alike went from 44% to 69% with 2,380 labels |
| It "can't reliably judge closeness between numeric values"; counting, durations and time windows are listed weak points | [model jaggedness page](https://docs.typesafe.ai/model-jaggedness.md) | Our features are numbers, durations and counts. The vendor's fix is to turn them into named buckets in code, at which point the remaining decision is a small rule |
| No audio or video input; still images are experimental and off by default | [models page](https://docs.typesafe.ai/models.md); [images page](https://docs.typesafe.ai/images.md) | It cannot watch the broadcast. Something local must first produce the text or a frame |
| No service-level commitment; overload is a documented response; the default alias moved from version 1.13 to 1.14 within a month | [legal page](https://docs.typesafe.ai/legal.md); [errors page](https://docs.typesafe.ai/api/errors.md); [models page](https://docs.typesafe.ai/models.md) | A stuck or slow call becomes a stuck state. The benchmark replays recordings exactly, which a moving hosted model breaks unless every response is cached |

The 44% to 69% figure is for the open Laya model on labeled search results, where Jev scored 74% with no training, as relayed by a third-party write-up ([Firecrawl](https://www.firecrawl.dev/blog/what-is-jev)). The round-trip estimate is the researchers' sum of a measured server time and typical trans-Pacific network time.

Accuracy is mid-tier, not magic. On the vendor's own four workflow tests Jev scores 67.8% against 73 to 74% for frontier models, and "accuracy" there means agreement with two other models ([evals page](https://evals.typesafe.ai)). Independent tests found it below top models on routing (78.3% against about 85%), well calibrated on ordinary English classification and poorly on rating tasks ([AI/ML API](https://aimlapi.com/blog/what-is-jev)). An academic replication concluded that unless researchers need speed, its only clear advantage is easy access to probabilities ([arXiv 2610.06625](https://arxiv.org/abs/2610.06625)). No source says anything about Japanese text. Cost is not a concern at any call rate we would use: the price is $0.042 per million input tokens ([models page](https://docs.typesafe.ai/models.md)), which the researchers work out to about 15 cents per hour at one call per second (Appendix A).

What Jev offers that a local model lacks is zero-shot judgement of meaning: "is this a third-party commercial, the channel's own promo, or a sponsor credit?", asked of on-screen text or a frame, with no labels. That is exactly our hard problem, and it is the right shape of question for it. The vendor itself recommends "training a downstream classical model on Jev's outputs" ([models page](https://docs.typesafe.ai/models.md)). So the fitting roles are an offline labeling aid, and at most a non-blocking second opinion.

| Role | Verdict | Why |
|---|---|---|
| Live decision layer, called every second | No | Weak on numbers by its own documentation; cannot learn from labels; network round trip on every edge; no offline use |
| Second opinion at uncertain edges | Only if the experiment below passes | Must have a hard timeout and must never overturn a state already reported |
| Offline labeling aid for promo versus commercial | Yes, try it | Delay and network do not matter offline; the result is a local classifier with no runtime dependency |

The experiment is small: 300 to 500 labeled items, three yes-or-no questions each, text only, pinned to `jev-1.14.0`, compared against keyword rules and a small Japanese text classifier. Expected spend is about ten cents. The thresholds below are proposals.

| Measurement | Use as a live second opinion | Use as an offline labeling aid only | Drop it |
|---|---|---|---|
| Round trip from Japan, 95th percentile | 400 ms or less | Any | n/a |
| Round trip from Japan, 99th percentile | 800 ms or less | Any | n/a |
| Balanced accuracy on commercial, promo, sponsor credit (text only) | 90% or more, and 5 points above the best local method | 85% or more | Under 85%, or no better than keyword rules |
| Precision when its probability is 0.9 or more | 97% or more | 93% or more | Under 93% |
| Calibration error on our items | 0.05 or less | 0.10 or less | Over 0.10 |
| Identical answers on 20 exact repeats | Required | Not required | n/a |

Two things need the owner. The research did not sign up for anything, and whether direct sign-up is open today is unconfirmed (it was reportedly paused in late September; gateways such as Vercel and OpenRouter sell access, according to [Firecrawl](https://www.firecrawl.dev/blog/what-is-jev)). And sending frames, not only text, to a US-hosted third party is a decision for the owner to make consciously.

The property the owner liked, a typed answer with a trustworthy probability fast enough to act on, is what any calibrated classifier gives. A tiny local network with the same "yes/no, pick one with an explicit unknown, score" outputs runs at 0.7 to 1.7 ms per decision on a CPU in a network-security study ([VX-One](https://arxiv.org/abs/2610.30090)). Open look-alikes also exist if we want Jev's question format locally: Laya (Apache 2.0, a multilingual checkpoint, 193 to 464 ms per question on a CPU, near chance without fine-tuning by its own card) and jevmlx for Apple Silicon ([Laya model card](https://huggingface.co/convaiinnovations/laya); [jevmlx](https://github.com/bnsd55/jevmlx/wiki)). For the text part, small Japanese encoders exist at 30 to 310 million parameters ([modernbert-ja](https://huggingface.co/sbintuitions/modernbert-ja-30m)).

## JEPA is real but is not the first encoder to try

JEPA is a different thing from Jev and from "System One models". It is a way of pre-training a picture or video encoder by predicting hidden features of masked or future parts of the input. The survey included it on its merits, as the most prominent family of pretrained video encoders.

The practical state of things in December 2026: the only checkpoint small enough for a laptop is the distilled V-JEPA 2.1 ViT-B at 80 million parameters, released in March 2026; everything else official is 300 million to 2 billion ([vjepa2 README](https://raw.githubusercontent.com/facebookresearch/vjepa2/main/README.md); [V-JEPA 2.1 paper](https://arxiv.org/html/2603.14482)). No measured time per window on Apple Silicon exists in text form. The researchers estimate 0.1 to 0.3 s per 16-frame window at 256 pixels on the GPU, which makes one window per second feasible, and they estimate the larger models are not live-capable on this laptop. Those are estimates from operation counts, not measurements; an MLX port exists and a ten-minute local run would replace them ([vjepa2.1-mlx](https://github.com/lukasugar/vjepa2.1-mlx)).

The fit to our task is the weaker point. V-JEPA's advantage over image encoders is on motion-heavy tasks (21 points on one motion benchmark), while image encoders stay competitive on appearance ([V-JEPA paper](https://arxiv.org/pdf/2404.08471)). What separates a commercial from a program is mostly appearance and meaning: product pictures, logos, on-screen text, production style. JEPA encoders are trained without text, so they cannot be prompted. A window encoder also summarises about 2 s of video, which builds in 0.5 to 1.5 s of lag where a per-frame encoder has one frame interval. And no published work uses JEPA features for commercial detection, shot boundaries or online detection of any kind. One family member, LeVJEPA, is trained with causal attention so each frame sees only earlier frames, which matches our no-look-ahead rule by design, but it is larger and its checkpoint is non-commercial ([LeVJEPA README](https://raw.githubusercontent.com/MLO-lab/LeVJEPA/main/README.md)).

| Encoder | Size | Cost | Text prompts | License | Role |
|---|---|---|---|---|---|
| SigLIP 2 ViT-B/16, per frame | About 86 M | About 7.5 ms per frame (measured, unnamed M-series) | Yes, multilingual | Apache 2.0 | First choice; cleanest license |
| MobileCLIP-S2, per frame | 35.7 M | 3.6 ms per frame (measured on an iPhone 12 Pro Max) | Yes | Apple model terms, to verify | Faster alternative |
| DINOv2 ViT-S/14, per frame | 21 M | Estimated 5 to 10 ms per frame | No | Apache 2.0 (recalled, not re-checked) | If only a trained classifier is wanted |
| YAMNet or EfficientAT mn04/mn10, sound | 1 to 5 M | Very low; no Apple timing found | No | EfficientAT is MIT | Sound side |
| MoViNet-A0-Stream | About 4 M | 5 to 17 ms per frame on a 2019 phone | No | Apache 2.0 (recalled) | Causal video experiment |
| V-JEPA 2.1 ViT-B | 80 M | Estimated 0.1 to 0.85 s per window | No | Code MIT; weights not stated | Optional later experiment |
| V-JEPA 2 ViT-L and larger | 300 M to 1 B | Estimated 0.3 to 15 s per window | No | Same | Not suitable live on this laptop |
| PE-AV small (joint sound and picture) | Not found | Not found | Yes | Apache 2.0 | Only if separate encoders disappoint |

Sizes, timings and licenses are from the encoders' own pages ([apple/ml-mobileclip](https://github.com/apple/ml-mobileclip); [SigLIP 2 Core ML card](https://huggingface.co/batmac/ViT-B-16-SigLIP2-Image-CoreML); [pe-av-small](https://huggingface.co/facebook/pe-av-small/blob/main/README.md)). Separate picture and sound encoders are the lower-risk default over a joint one: each runs at its natural rate, either can be swapped, and at an edge the picture and the sound often change at slightly different moments, which a fused embedding hides. Large streaming video-language models are out of reach: the published ones reach 8 to 10 frames per second only on data-centre GPUs ([StreamingVLM](https://arxiv.org/abs/2510.09608)), and the fastest managed cloud video AI quotes 6 to 10 s of latency ([AWS Elemental Inference](https://aws.amazon.com/elemental-inference/faqs)).

## Labels can come cheaply from look-ahead teachers, repeats and splicing

One labeled recording exists. Hand-labeling is the scarce resource, so the plan should spend it only where nothing else works. Four cheap sources of labels were found, and each has a known bias.

**Look-ahead detectors as teachers.** A detector that may look ahead can label many unlabeled recordings, and a live candidate can learn from it. This is an established technique in online action detection: a student trained by teachers that see the future gained 2.8 points on one benchmark ([Privileged Knowledge Distillation](https://ar5iv.labs.arxiv.org/html/2011.09158)). We already run join_logo_scp and Comskip as look-ahead detectors. Their errors are not random, though: they call promos commercials and can call logo-less program parts commercials, so a student trained only on them inherits the wrong rule. The hand labels should be used to correct exactly those cases. No paper has distilled these tools into a live detector; the plan is an analogy.

**Slow large models as offline teachers.** A small local vision-language model answers a question about four frames in about 2.4 s on an M4 Max ([vllm-mlx paper](https://arxiv.org/html/2601.19139)); the researchers estimate one to two hours of compute per recorded hour on the M1 Pro, which works overnight. Jev or a larger hosted model can do the same for text. Their labels need auditing: on Spanish radio transcripts, a small fine-tuned classifier beat GPT-4 by 87.76 to 79.12 ([RADIA](https://arxiv.org/abs/2403.03538)). The safe use is to propose items for quick human confirmation on the existing label page, not to replace the labels.

**Repetition mining.** Commercials repeat across days and channels; programs mostly do not. Mining repeats from a pile of unlabeled recordings finds commercials with no training data, at 97 to 98% in the NII work ([NII poster](https://www.nii.ac.jp/userimg/openhouse/2012/111.pdf)). Promos repeat too, but a promo does not air on a rival channel, so cross-channel repeats are commercials. That last step is the researchers' inference and is untested. Once a repeated item has a label, the repetition memory spreads that one decision to every airing.

**Splicing.** Cutting whole commercials into program footage with a hard cut and a short silence makes unlimited training edges. The precedent is strong: the standard shot-boundary network trained only on synthetic joins beat training on real ones on two of three test sets and came within about a point on the third ([TransNet V2](https://arxiv.org/pdf/2008.04838)). No paper has tried it for commercials.

| Rule for honest training and testing | Value | Why |
|---|---|---|
| Split by whole recording, held out by day and by channel | Never by random frame, shot or window | Only 12.5% of commercials aired once in a four-day sample; a random split tests memory |
| Normalise features with running statistics only | No whole-recording averages | Whole-recording normalisation is look-ahead |
| Train the sequence model on long excerpts with the loss weighted to the end, plus separate cold-start excerpts | Tens of seconds to minutes | Loss weighting alone moved a GRU from 66.4 to 71.8 on its benchmark |
| Keep only teacher labels where teachers agree; mask a few seconds around disagreements | Leave doubtful stretches unlabeled | Incomplete but clean labels beat complete noisy ones |
| Label promo, sponsor credit, station ID, next-episode preview and coming-up-next card as named kinds of program | In every new label file | No public data has this split, and errors on it must be measured separately |
| Spend new hand labels at edges and on the candidate's most uncertain 15 to 30 s items | Not on long stretches of obvious program | Edges, not frames, are the sample size: roughly 8 to 16 per hour (a rough guess, to be replaced by our labels) |

The repeat rate is from [Covell et al.](https://storage.googleapis.com/gweb-research2023-media/pubtools/pdf/55.pdf) and the loss-weighting result from [MiniROAD](https://openaccess.thecvf.com/content/ICCV2023/papers/An_MiniROAD_Minimal_RNN_Framework_for_Online_Action_Detection_ICCV_2023_paper.pdf). There is no public dataset to lean on: none contains raw video of full broadcasts with labels, and none is Japanese. Amazon's authors wrote that they could not find any dataset for the task and built a private one ([Liu et al., WACV 2023](https://cdn.amazon.science/3f/1a/d55611204b2791cb2ef97e3f98b5/a-deep-neural-framework-to-detect-individual-advertisement-ad-from-videos.pdf)).

## Published numbers of 93 to 99% do not transfer to our scores

The published accuracy figures look excellent and say almost nothing about what a live candidate will score. Each fails on at least one of three counts: it looks ahead, it uses a different definition of a commercial break, or it reports no delay.

| System | Reported result | Looks ahead? | Counts promos as | Delay reported? | Evidence quality |
|---|---|---|---|---|---|
| [Comskip](https://github.com/erikkaashoek/Comskip/blob/master/comskip.c), live setting | No figures. Reading the code suggests 20 to 60 s entry delay | Marks a commercial only after both its ends are seen; recalculates every 15 s | Commercial | No | Code reading, not measured |
| [join_logo_scp](https://github.com/sogaani/JoinLogoScp/blob/master/join_logo_scp/readme.txt) | No accuracy published | Whole file | Removes logo-less ones, keeps logo-bearing ones | No | Author calls it feasibility research |
| [pycommflag](https://github.com/b-pass/pycommflag) | No test accuracy published | 60 s each side | Commercial | Author: live use would lag "a couple minutes" | Self-reported |
| [noad](https://github.com/madmartin/noad/blob/master/README.en), online | Marks "might be not so good" | Wakes every 15 s; advises watching 15 to 30 minutes behind | Commercial | No | README |
| Japanese recorders, [2004](https://www.itmedia.co.jp/news/article/0410/19/1041019109/) to [2006](https://www.itmedia.co.jp/news/article/0606/07/1060607096/3) | Boundaries within 0.5 to 1 s, plus extra marks inside programs | Processed with delay | Not stated | Boundary error only | Press reviews |
| [NTT patent](https://patents.google.com/patent/US20210241324A1/en) | Precision 93.9%, recall 99.0% per commercial | Whole recording | Any item of commercial length | No | Patent text |
| [Amazon, WACV 2023](https://cdn.amazon.science/3f/1a/d55611204b2791cb2ef97e3f98b5/a-deep-neural-framework-to-detect-individual-advertisement-ad-from-videos.pdf) | 97.1% of commercials correct | Whole file, several passes | Not stated; false positives came from openings and credits | No | Measured, private streaming data |
| [Kannao and Guha, 2015](https://arxiv.org/abs/1507.01209) | F-measure 0.99 per shot | Needs the whole shot | Not stated | No | Random split of shots; 63% of the data is commercials |
| [Indonesian TV, 2023](https://journal.ugm.ac.id/ijccs/article/download/76058/36987) | 96.42% per shot after clean-up | Shot plus segment clean-up | Not stated | No | Measured |
| [Hua et al., 2005](https://www.cecs.uci.edu/~papers/icme05/defevent/papers/cr1105.pdf) | 95.84% | Neighbouring shots on both sides | Not stated | No | Measured, 10.6 hours of US TV |
| [Glasberg et al., 2006](https://www.cecs.uci.edu/~papers/icme06/pdfs/0001481.pdf) | 93% of commercial windows | No, by design | Not stated | Window size only | Measured on German TV, where separators and logo removal both hold |
| [Ramires et al., 2018](https://arxiv.org/abs/1811.02411) | Correlation 0.874, sound only | 6 s after each silence, then a 150 s window | Did worst where promos sit in commercial breaks | No | Measured, Portugal |
| [IEEE ICCE 2025](https://ieeexplore.ieee.org/abstract/document/10929855) | 99.79% accuracy claimed, sound only | Unknown; its public code decides per 30 s interval | Unknown | No | Unverified; paper not readable |
| [NII repeat mining](https://www.nii.ac.jp/userimg/openhouse/2012/111.pdf) | 97 to 98% | Needs a second airing; batch | Unknown | No | Measured, abstract and poster only |
| [Adblock Radio](https://www.adblockradio.com/blog/2018/11/15/designing-audio-ad-block-radio-podcast/) | About 95% in training | 4 future seconds, hidden behind a 4 to 30 s buffer | Dropped its own-promo class | No | Self-reported, radio |
| [tv-detect](https://github.com/simonchrz/tv-detect) | 98.5% on 35 recordings | Recordings | Commercial | No | Self-reported, German TV |
| [kotatsu](https://github.com/SlashNephy/kotatsu/issues/2168) | 86 s missed and 177 s wrongly marked of 8,036 s | Whole recording | Commercial | No | Tuned and checked on the same recordings, by the author's own statement |

One existing design is directly reusable. pycommflag's per-second feature list (logo present, blank frame, picture change, volume, silence, speech or music, and "time since" values) can nearly all be computed live; only the 60 s of future context in its window and its whole-recording logo search break our no-look-ahead rule ([pycommflag](https://github.com/b-pass/pycommflag)).

Three lessons survive the caveats. First, the design that recurs everywhere is "find the silences, then decide from context", which is what this report recommends in live form. Second, the items other systems get wrong are our hard class: Amazon's false positives were openings and credits, and Google's repetition work notes that the channel's own promotion "typically cannot be detected using standard heuristics (duration, black frames, cut rate, volume)" ([Covell et al.](https://storage.googleapis.com/gweb-research2023-media/pubtools/pdf/55.pdf)). Third, industry does not trust a classifier alone either: iSpot's catalogue uses software to flag candidates and human editors to review more than 20,000 raw segments a week ([iSpot](https://www.ispot.tv/hub/a-day-in-the-life-of-editorial-how-the-industrys-only-comprehensive-tv-ad-catalog-comes-to-life)).

The earlier version of this file, a summary of a ChatGPT discussion from October 2026 that is still in git history, should be read with three corrections. It describes pycommflag as feeding an LSTM, but the current README describes a temporal convolutional network over a window of 60 s each side. It cites the 99.79% paper as encouraging, but that figure could not be verified by either researcher who looked. And it lists black frames and loudness as candidate features, which do not hold on Japanese TV.

## What to try first: seven experiments in order

The order goes from cheapest and most certain to most speculative. Each step adds one thing to a candidate and is scored on the six project scores, so its worth is visible. The "keep it if" thresholds are proposals.

| Order | Experiment | What it adds | Effort | Keep it if | Rethink if |
|---|---|---|---|---|---|
| 1 | Measure, no detector. On the labeled recording, tabulate silence depth and length, cut timing, logo timing and deviation from the 15 s grid at four kinds of place: commercial break edges, joins between commercials, joins with promos and sponsor credits, and pauses inside programs. Time the candidate encoders on the laptop | The thresholds every later step needs, and answers to half the open questions | Hours | A silent hard cut is found within 0.5 s at 90% or more of labeled edges | Under 70%: the recording chain is masking the silence, and edges must come from sound change plus cuts |
| 2 | Rules candidate. Silent hard cut, logo file per channel, and a live 15 s grid state machine using the starting values in the decision table above | A first live candidate with no training | Days | Missed commercial breaks 0; false flips 3 or fewer per hour; median exit delay 2 s or less on logo channels | Entry delay over 15 s means it is waiting for the grid; move to step 3 |
| 3 | Calibrated classifier on cheap features. Logistic regression and boosted trees on trailing-window features plus "seconds since the last silent cut" and "on the grid now", feeding the same state machine | A learned score in place of hand thresholds | Days | Median entry delay improves by 2 s or more over step 2 at equal or fewer false flips | No gain: the cheap features lack the information; go to step 4 |
| 4 | Frozen embeddings. One image encoder at 2 to 5 frames per second with a corner crop, one sound tagger, a linear classifier, then a small GRU | Judgement of never-seen commercials in 1 to 3 s | One to two weeks | Median entry delay 3 s or less with false flips 1 or fewer per hour, on recordings held out by day; processing 0.3 s or less per second of broadcast | Gains vanish on held-out days: the classifier memorised specific commercials |
| 5 | Promo versus commercial. The word 提供 by OCR at about 1 frame per second, promo text cues, and the Jev offline trial as a labeling aid | Correct exits when a promo or sponsor credit follows the last commercial | One to two weeks | Exit delay at promo-adjacent edges 5 s or less; no added false flips | OCR too slow or wrong on Japanese broadcast text: fall back to a trained crop classifier |
| 6 | Repetition memory. Audio signatures of everything aired, with labels spread from one human decision; scored with the memory empty and filled | Faster entry on repeats; instant recognition of labeled promos | One week | Median entry delay on repeated commercials 3 s or less with no new false flips | Coincidental matches on silence or stock music cause false flips |
| 7 | Teachers and extras. Train the step 4 sequence model on teacher labels from look-ahead detectors over many unlabeled recordings; then, only if scores have stalled, V-JEPA 2.1 ViT-B features or a small local vision-language model as a background second opinion | Scale without hand labels | Open-ended | Any score improves on held-out recordings without another getting worse | The student copies the teachers' promo mistakes |

Three choices about the benchmark should be made before step 2, because they change every later number. Report entry and exit delay as a spread (median, 90th percentile, worst, and the share of edges caught within 1, 2, 3, 5 and 10 s), as the action-start literature does, because a mean hides the tail. Decide in advance whether a flip a moment before the labeled edge, made because the grid predicted it, counts as zero delay or as a false flip. And plot delay against false flips per hour over a sweep of the threshold, since a single threshold picked on test recordings overstates performance, a caveat the shot-boundary authors make about their own results ([TransNet V2](https://arxiv.org/pdf/2008.04838)).

## Open questions only our recordings can answer

Most of the uncertainty in this report is not about techniques. It is about facts of our channels and our recording chain that no source states.

| Question | Why it matters | Which step answers it |
|---|---|---|
| How deep and how long is the silence at each kind of join after the tuner app, loopback and codec? | Decides how far the silence rule carries the detector | 1 |
| Do promos, sponsor credits and station IDs have the same 0.5 s silences as commercials? | If not, silence width separates commercials from station material | 1 |
| On each channel, is the logo on during promos, sponsor credits, station IDs and coming-up-next cards, and how far does it lag the cut? | Decides exit delay when station material follows the last commercial | 1 |
| How often does the program side of an entry edge lack a clean silence (music or applause up to the cut)? | Sets the floor for missed or late entries | 1 |
| How well does a 1 to 3 s classifier separate never-seen commercials from program? | This number governs entry delay | 4 |
| What share of commercials on a given day are first airings, and how fast does the mix turn over? | Sets the value of the memory and the gap needed between training and test recordings | 6 |
| Where in the clock hour do commercial breaks start, by channel and kind of program? | A free prior | 1, from labels |
| Does heavy on-screen text in Japanese programs reverse the "text means commercial" cue? | Decides whether text layout helps or hurts | 4 |
| Does the bilingual or surround audio layout survive as a measurable stereo-width change? | A near-instant cue on some programs | 1 |
| How fast and how accurate are OCR and speech recognition on Japanese broadcast frames and sound on this laptop? | Decides whether text can run live | 5 |
| What do the encoders really cost on the M1 Pro, including decoding? | Every timing in this report is an estimate or from other hardware | 1 |
| What is the round trip to Jev from Japan, and are its answers repeatable? | Decides whether it can ever be more than an offline aid | 5 |
| Do terrestrial channels air 90 to 120 s shopping commercials with no silence inside? | They break the grid | Labels over more recordings |
| Is 15 s on air exactly 450 frames, or do stations trim joins? | Sets the grid tolerance | 1 |

## Conclusion

The survey changes the picture of the project in one important way. The earlier version of this file framed the task as training a classifier to recognise what commercials look and sound like. The evidence says Japan's delivery rules have already done most of that work: a commercial break is a chain of fixed-length items joined by one-second silences on hard cuts with the logo off, and a detector that reads that structure live needs very little learning to find and hold a commercial break. Learning is needed in two narrow places: the first seconds of an entry, before any structure exists, and the content of a 15 or 30 s item that could be a commercial or a promo. That narrows where labels, encoders and any outside model are worth spending.

It also reframes the owner's question about fast models. Speed of the deciding model was never the constraint: a local classifier answers in microseconds. The delay comes from the world, from how many seconds of a new item must pass before anyone, person or machine, can tell what it is. The way to cut it is not a faster judge but earlier evidence: a logo that has just gone, a sponsor credit that has just been read, a signature that matched two seconds in, a grid that says an edge is due on this frame. Because no one has published entry delay, exit delay or false flips for any detector, the project's own benchmark, run on a few more labeled recordings, will be the first real evidence on this problem.

## Appendix A: decision math and cost detail

**Evidence thresholds.** The sequential probability ratio test adds up, step by step, the log of how much more likely the current evidence is under "commercial" than under "program", and decides when the sum crosses an upper or lower threshold. Wald's formulas set the thresholds from the error rates accepted ([SPRT](https://en.wikipedia.org/wiki/Sequential_probability_ratio_test)). The arithmetic below is the researchers'.

| Accepted false-switch rate | Accepted miss rate | Upper threshold (declare) | Lower threshold (reject) |
|---|---|---|---|
| 0.05 | 0.05 | +2.94 | minus 2.94 |
| 0.01 | 0.05 | +4.55 | minus 2.99 |
| 0.001 | 0.05 | +6.86 | minus 2.99 |

Expected delay is roughly the threshold divided by the evidence gained per second. If good features give about 1.5 units per second just after a commercial break starts (an assumed figure, not a measurement), a false-switch rate of 0.01 costs about 3 s of entry delay and 0.001 about 4.6 s. Each tenfold cut in false switches costs 2.3 divided by the evidence rate in extra seconds. Scores from a neural network at successive steps are strongly correlated, so adding them up naively overstates the evidence; they must be calibrated on held-out recordings first.

**Laptop budget per second of broadcast (estimates).**

| Stage | Estimated cost | Where it runs |
|---|---|---|
| Decode and resize 2 to 5 frames | A few percent of one core | CPU and media engine |
| Image encoder, 2 to 5 frames | 3 to 50 ms | Neural Engine or GPU |
| Silence, cut, logo, loudness features | Negligible | CPU |
| Sound tagger | One core or less | CPU or Neural Engine |
| Classifier, sequence model, state machine | Microseconds to about 2 ms | CPU |
| OCR on one frame (optional) | About 130 to 210 ms, self-reported on unstated hardware | CPU and Neural Engine |
| V-JEPA 2.1 ViT-B, one window (optional) | 100 to 850 ms | GPU; would dominate the budget |
| Small vision-language model call (optional, occasional) | 1 to 3 s | GPU |

One measured warning applies to the image encoders: decoding images in Python, not the encoder, was the bottleneck in the one published Core ML test, and the choice of compute unit changed latency 2.7 times for one Apple model ([SigLIP 2 Core ML card](https://huggingface.co/batmac/ViT-B-16-SigLIP2-Image-CoreML); [Apple Core ML models](https://developer.apple.com/machine-learning/models/)). Each encoder should be timed per compute unit on the M1 Pro.

**Jev cost at the published price (arithmetic, assuming about 1,000 tokens per call).**

| Call rate | Per hour | Per 30-day month of continuous use |
|---|---|---|
| 1 per second | $0.15 | $109 |
| 1 per 5 seconds | $0.03 | $22 |
| Candidate edges only (assume 60 per hour) | $0.0025 | $1.80 |

Token counts for Japanese text and for images are unpublished, so these are rough.

**Getting more from the broadcast stream.** Some cues exist only in the transport stream, which our tuner app does not expose: the declared audio layout, closed captions, and program-map updates at slot edges. None of them separates a promo from a commercial. Reading the stream on a Mac needs different hardware; one developer received the full terrestrial stream with a software radio on an Apple Silicon MacBook at about 0.3 CPU cores, a single report ([Zenn, October 2026](https://zenn.dev/saikou_kunisaki/articles/f52cdeee5e7a9b)). This is not recommended as a first step.

## Appendix B: where the notes disagree or the evidence is thin

| Topic | What the notes say | How this report treats it |
|---|---|---|
| Do promos have the 0.5 s silences? | The delivery standard covers commercials only. The sound and picture notes treat a difference as possible and useful. The Japan note says community tools find silences around promos too, so silence and length alone cannot separate them | Open question; measured in experiment 1 |
| The 99.79% sound-only paper | One note read the claim in an abstract summary. Another could not confirm the figure and found its public code decides per 30 s interval from 3 s segments | Unverified; not relied on |
| pycommflag's network | The earlier version of this file says LSTM. The current README says temporal convolutional network | README wins |
| chapter_exe silence setting | One note found no defaults. One gives the tool's defaults (10 consecutive frames). The project's own doc gives the values as our tool chain runs it (8 frames) | The as-run values are quoted |
| Share of airtime that is commercials | 17% (industry survey, promos excluded, our arithmetic), 20% (NII poster, no method), 20.8% (one program, promos and sponsor credits counted) | 17% used as the prior; the others include station material |
| Minimum program time between commercial breaks | Western tools use 60 to 120 s. The decision-logic note says 3 to 5 s under our rule | 3 to 5 s, with the scorer's 15 s forgiveness noted |
| Entry delay floor | 1 to 3 s (sound note, fast state cue), 2 to 5 s (modern systems note), about 3 s (worked evidence-test example on an assumed evidence rate) | Presented as a 2 to 5 s expectation; all are estimates |
| Jev latency | Vendor: 70 to 500 ms. Reseller: 0.83 s end to end. Community: 236 to 276 ms. From Japan: not measured | Estimate of 0.3 to 0.5 s flagged as such |
| Jev and images | The launch blog says text only. The current docs say still images are accepted, experimental and off by default | Docs win |
| Black frames in Japan | The delivery standard forbids black in the file leader (read in full). No source measures black frames on air | Treated as absent; cheap to confirm in experiment 1 |
| Logo behaviour during station material | Wikipedia snippets, tool settings and hobby measurements disagree by channel and by program | Per-channel measurement needed |
| Encoder facts marked as recalled | Several sizes and licenses in the encoder note were recalled from sources, not re-read | Marked in the encoder table; verify before relying on a license |
| Sources read through a summariser | The broadcasters' standard (18% rule, prime-time table) and several forum pages | Quoted with that caveat; not load-bearing |
| Self-reported numbers | tv-detect, AdHush, Adblock Radio, kotatsu, denpa, ocrmac, and all Jev vendor figures | Flagged where used |
