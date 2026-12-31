---
name: muse-podcast
description: Convert long-form fiction into multi-voice podcast-style audio (narrator plus male/female character voices, optional supporting voices) with a resumable, verified pipeline, an accurate per-chapter time index, and silence-marker chapter localisation. Use when the user asks to turn a novel or serialised story into audio, continue converting new chapters, build or repair a chapter time index, or fix a stalled text-to-speech batch. Do not use for short one-off voice notes or for summarising a story instead of reading it verbatim.
license: AGPL-3.0
compatibility: Requires a multi-speaker TTS service or local TTS engine, ffmpeg, and Python 3 for the bundled helper scripts.
---

# Novel Podcast TTS

Convert a long work of fiction into podcast-style audio: narration and
dialogue read by different voices, in order, verbatim, with enough
verification that a multi-hour batch can run unattended and resume after
failures.

## When to use this skill

- The user provides a novel/story (file, link, or new chapters) and asks
  for audio, an audiobook, or a podcast-style reading.
- The user asks to continue an earlier conversion with new chapters.
- A conversion batch is stalled, failing, or producing bad audio and
  needs diagnosis.

Do not use it to summarise, rewrite, or abridge the text. The output is a
verbatim reading.

## Core principles

1. **Verbatim.** Read the source text as written. Do not paraphrase,
   summarise, or drop passages. Only markup and symbol noise may be
   removed, and only from the synthesis script, never from the source.
2. **Consistent voices.** Once a character is assigned a voice, keep it
   for the whole work, across sessions and chapter batches.
3. **Verify before synthesis.** Every segment passes a coverage check
   against its source range before it is sent to TTS.
4. **Never let one segment block the batch.** Deterministic failures go
   to a repair queue; lanes move on.
5. **Report measured numbers.** Progress as completed/total segments and
   percent; speed from observed output, labelled as an estimate when it
   is one.
6. **Chapter times are measured, not estimated.** A chapter index built
   from character-count proportions drifts by minutes and must never be
   presented as accurate. Chapter start times come from accumulated
   measured audio durations, cross-checked with silence markers (see
   Chapter time index).

## Voice model

Default three voices, fixed for the whole work:

- **Narrator** — narration, scene description, speech tags
  ("he said", "she laughed"), chapter titles, unattributable dialogue,
  crowd noise, and dialogue whose speaker cannot be determined.
- **Male lead voice** — dialogue spoken by male characters.
- **Female lead voice** — dialogue spoken by female characters.

Optional: give a small number of high-dialogue supporting characters
(roughly 4–8) their own distinct voices, chosen to fit the character.
Everyone else falls back to the male/female lead voice. Lock every
assignment in the registry (below); new supporting voices may be added
for new characters, existing ones never change silently.

Inner monologue uses the character's own voice when the speaker is
clear, otherwise the narrator.

Pick voices in the language variety the user asks for, and record the
exact voice IDs and language parameter in the registry. If the user
later changes language or audio spec, ask whether already-synthesised
segments should be redone — do not assume either way, and state the
redo cost.

## Character registry

One persistent registry per work, stored in the work directory as
`character-registry.json` (template:
[templates/character-registry.template.json](templates/character-registry.template.json)).
It records at minimum:

- Work title, source identifier, author (as given by the source).
- Converted chapter range and total segment count.
- Voice IDs (narrator / male / female / supporting), language, and any
  series/session identifier the TTS service needs so all segments share
  one voice set and one cover/branding asset.
- Audio spec: speed factor, target bitrate/sample rate, shard size.
- Character table: name, aliases, gender
  (`male` / `female` / `unknown`), assigned voice, and a one-line
  `basis` quoting the textual evidence for the gender call.
- Delivery location the user specified for finished shards.

Rules:

1. Read the registry before annotating new material. Dialogue
   attribution checks the registry first, then the text.
2. New characters: decide gender from textual evidence (pronouns,
   forms of address, explicit description), register them with the
   basis. If it cannot be decided, register `unknown`, assign the
   narrator voice, and flag them in the completion report for the user
   to confirm. Do not guess.
3. The registry stays in the local work directory. It contains no
   source text and no audio.

## Pipeline

### 0. Preflight (before any large batch)

Synthesise one sample segment end to end, including speed adjustment,
and check with real numbers: language/accent, actual bitrate and
sample rate of the output (format ceilings exist — for example 24 kHz
MP3 caps at 160 kbps, so a requested 256 kbps silently becomes
160 kbps; requested value is not actual value), silence check, and
estimated shard size. Show the user the sample and the measured numbers
and get the spec confirmed before batching. Write the confirmed spec
into the registry. If the spec changes mid-batch, state what happens
to finished segments and what redoing them costs.

Preflight must run the **full chain**, not just synthesis: synthesise →
insert chapter markers → detect them one-to-one → trim → speed-adjust
→ record the measured duration → integrity check. New post-processing
logic is exactly where untested bugs live; in one production run a
marker-trimming step referenced an undefined variable, so segment 1
synthesised fine but the speed step failed — preflight caught it on
segment 1 instead of segment 500. The sample must also include a
**short chapter-boundary fragment** (see §2): fragments are naturally
short, and a script-length check with a 5-minute floor will reject a
legitimate ~4-minute fragment. Relax the floor for fragments (for
example 1–15 minutes) and prove a short fragment passes during
preflight. Post-processing errors go to the failure log and stop the
batch for a root-cause fix; never let every segment collide with the
same bug.

### 1. Obtain the source text

Get a clean plain-text copy of the work through whatever route the user
provides or authorises (their file, a source-site export, a downloader
they point to). Verify title, author, and chapter count match what the
user asked for — titles can change on source sites, so cross-check with
the work's identifier and synopsis. Respect the source site's terms and
the user's rights in the text; this skill does not include any
site-specific downloader.

### 2. Segment

Split into segments of roughly 3,600–4,000 spoken characters each,
aligned to chapter boundaries: a chapter title sits at the start of a
segment, and a segment contains whole chapters only (one or several,
accumulating whole chapters up to the size target). Only a single
chapter longer than the cap may be split at a paragraph boundary, and
the manifest must mark that chapter as spanning segments. Never split
mid-sentence. Number segments with zero-padded sequence numbers;
segment order is playback order. Respect the cap strictly — an
oversized segment is a known synthesis-failure trigger (see Failure
prevention). Chapter-aligned segmentation is what makes an accurate
chapter time index possible later.

**Segmentation acceptance check (verify the manifest before any other
work):** segment count should be ≈ total spoken characters ÷ 3,970,
and mean segment length should land in the 3,600–4,000 band. If the
mean deviates by more than ~10%, stop and re-segment before annotating
or synthesising. A real failure mode: segmenting one chapter per
segment when chapters average ~2,200 characters produced 1,459
segments instead of ~794 — double the synthesis requests, double the
time and rate-limit exposure, for no benefit. The manifest check takes
seconds; discovering it mid-batch costs hours.

### 3. Annotate speakers

Label every unit as narrator / male / female / named supporting
character, following the voice model and registry. Annotation can run
in parallel lanes (8–10 works well) and overlap with synthesis:
segments that pass verification go to synthesis immediately instead of
waiting for the whole book.

Token-saving pattern: run a rule-based pre-annotation first
(`scripts/pre_annotate.py`). Narration and dialogue with explicit
speech tags or a single registry candidate are decided by rules; only
genuinely uncertain units go to the model, as compact context, and the
model returns only a unit-to-label map that the script applies. In one
measured sample this cut annotation tokens by roughly half while
keeping deterministic-line agreement above 98%. Coverage verification
(step 4) still applies to every segment.

Validated annotation workflow: fix the two systematic rule-annotator
errors first (short dialogue must never be merged into narration;
quotes spanning segments/lines must be rejoined, not demoted to
narration), run parallel model lanes in up to three rounds over only
the uncertain units, then sample-check about 12 segments from the
front, middle, and back, line by line. **Do not start synthesis until
the sampled speaker-label error rate is below 5%** (measured: 4.9%
over 573 lines with this workflow, versus 35–38% for the earlier
approach). Below the gate, fix annotation first — never synthesise
anyway to save time.

Chat-message formats need explicit boundaries: in
`【Name】: message` / `Name: message` layouts, narration after a
message (timestamps, "a few seconds later, X replied", …) must be
split back to the narrator, anchored on where each message's text
actually ends rather than on a cue-word list. System messages
(task/status panels, counters) are always narration, never a
character voice.

#### Annotation tutorial (how to label, step by step)

**Label set.** One label per turn, `label: text` per line. The
bundled script emits `旁白` (narrator), `男角` (male voice), `女角`
(female voice); a supporting character's label is the exact `voice`
value recorded for them in the registry. Keep one label vocabulary
for the whole work and make sure it matches what the TTS step
expects — do not mix vocabularies between segments.

**Decision order for every dialogue unit:**

1. Explicit speech tag after the quote (`"…," A said`) or before it
   (`A said: "…"`) → that speaker. The tag itself is narration.
2. Pronoun tag (`she laughed`) with exactly one registry character
   of that gender mentioned in the surrounding narration → that
   character.
3. Registry lookup: aliases and forms of address resolve to the
   registered character and their locked voice.
4. Context only (single mention nearby, turn-taking between two
   speakers, continuation of the previous speaker) → a *guess*, not
   a certainty; it goes to model judgement.
5. Still unresolved, crowd noise, or unattributable → narrator.
   Never guess a gender: register new characters from textual
   evidence with a one-line `basis`, or as `unknown` → narrator and
   flagged for the user.

Narration, scene description, speech tags, chapter titles, and
system messages are always narrator. Inner monologue takes the
character's voice only when the speaker is clear.

Worked example (invented text; A = male lead, B = female lead):

```text
Source:  The rain had not stopped all night. "We leave at dawn," A
         said, tightening the strap. B laughed. "You said that
         yesterday." A said nothing.
旁白: The rain had not stopped all night.
男角: We leave at dawn,
旁白: A said, tightening the strap. B laughed.
女角: You said that yesterday.
旁白: A said nothing.
```

**Run the rule annotator first:**

```bash
python3 scripts/pre_annotate.py seg001.txt character-registry.json \
  --out seg001.script.txt --uncertain seg001.uncertain.json
```

It splits narration/dialogue units, decides the certain ones
(narration, explicit tags, single-candidate pronoun tags), and
writes every uncertain unit to the JSON file with its unit index,
dialogue text, ±30 characters of context, and the rule guess.

**Judge only the uncertain units.** Give the model the uncertain
list plus the registry character table (names, aliases, genders,
voices) — not the whole segment — and require a bare unit-to-label
map back, no rewritten text:

```json
{"12": "女角", "13": "男角", "27": "旁白"}
```

Apply it and re-render:

```bash
python3 scripts/pre_annotate.py seg001.txt character-registry.json \
  --apply seg001.map.json --out seg001.script.txt
```

Repeat judgement in up to three rounds over whatever remains
uncertain (parallel lanes each own a segment range and read their
full source range, so turn-taking context is real). Short dialogue
stays a dialogue unit — never merge it into narration to make the
numbers look certain — and quotes spanning lines/segments are
rejoined before labelling.

**Sample-check before synthesis.** Take ~12 segments from front,
middle, and back; compare every dialogue line's label against the
source by hand/model review; error rate = wrong labels ÷ dialogue
lines checked. Below 5% → synthesise. At or above 5% → fix the
annotator/registry, re-label, and re-sample the same segments with
the same counting method. Record the sampled segments, line count,
and error rate in the work's progress notes.

Common labelling mistakes: speech tag read in the character voice;
narration after a chat message swallowed into the sender's turn;
system/status text given to a character; supporting voice assigned
to the wrong person with a similar name; gender flipped on pronoun
tags when two same-gender characters are present (that is an
uncertain unit, not a rule decision).

### 4. Verify coverage

For each segment, compare the spoken text in the annotated script
against the corresponding source range. Character coverage must be at
least 99%; allowed differences are punctuation, whitespace, markup,
and the documented cleanups in Failure prevention. Below threshold:
re-annotate that segment. `scripts/verify_coverage.py` implements
this check.

### 5. Merge turns

Before synthesis, merge adjacent turns by the same speaker into longer
turns. This cuts request count sharply and measurably reduces
rate-limit hits. Keep each merged turn at or below roughly 500
characters (split at sentence boundaries) and merge turns shorter than
about 8 characters into a neighbour — the text is kept, only the turn
boundary goes.

### 6. Synthesise in parallel, with backoff

**Synthesis is capped at 2 lanes** (measured 2026-12-31: 2 lanes run
stably with no rate limiting at ~98 chars/s combined; 3 lanes hit the
limit again within ~4 minutes). Never raise the lane count on your own;
only raise it when the user explicitly says so or new measurements prove
the ceiling moved. Preflight and probe requests count toward the 2 lanes.
Do not hammer a limited service — more lanes past the ceiling makes the
batch slower, not faster. Record per segment: character count, start/end time, elapsed,
audio duration. Synthesis must be resumable: completed segments are
never redone.

Keep a supervisor/heartbeat on the batch. If no segment completes for
about 10 minutes, inspect lane state and restart stuck lanes
automatically; a runner can stall silently. Resume state is derived
from the completed-audio listing, and the missing-segment list is
recomputed, not trusted from memory.

Long batches need output-based supervision, not process-based: a
watchdog checks every ~60 seconds that completed-segment/file counts
are actually growing (a live process proves nothing — background
runners can be reaped silently with no error), and restarts a stalled
runner idempotently (skip finished segments, recompute the missing
list). Every long-running component takes a single-instance lock
(e.g. non-blocking `flock`), and starting anything requires a
preflight check of same-name process counts, lock state, and current
output count — never start a second copy. The cleaned/completed-segment
set must include every already-delivered shard's segments, or a restarted
runner will redo finished work. On rate limiting (429): back off from
60 seconds, doubling to a 240-second cap plus jitter; move the failed
segment later in priority so lanes keep working on later segments. A
single occasional limit only backs off and retries — it does not trip
the global breaker. When limits repeat with no success in between
(>=3 with 60 s no success, or >=6 with none), declare a global limit:
all lanes stop, and a single probe request tests recovery at
5 -> 10 -> 20 minute intervals (cap 20), never hammering; probe success
resumes 2 lanes and resets the interval. Log the raw error fragment
(`error_raw`) so a true 429/session-slot limit is distinguishable from
a text problem (`language_unsupported`). Work the missing-segment queue
in ascending segment order so the earliest unfinished shard is
completed first instead of leaving a gap behind finished later
segments.

### 7. Speed adjustment (optional, spec-driven)

If the confirmed spec includes a speed factor (1.25x is a common
choice when default narration feels slow), apply it per segment before
merging, pitch-preserving, e.g. `ffmpeg -filter:a atempo=1.25`. When
re-encoding, use a bitrate at or above the source to avoid generation
loss, keep the source sample rate, and remember format ceilings (step
0). Duration estimates divide by the speed factor; note the factor in
the registry and in reports.

Record every segment's *actual* post-speed duration with `ffprobe`
and append it to `logs/sped_durations.jsonl` (segment, duration,
chapter range), kept permanently. Never substitute original
duration ÷ speed factor or a character-count proportion — silence
trimming changes the real duration.

### 7b. Chapter silence markers (multi-chapter segments)

When one segment contains several chapters, per-turn durations are
not available from a TTS service that returns one audio file per
segment, so chapter boundaries inside the segment need a detectable
marker. Punctuation does not work: TTS has no pause markup, and an
ellipsis marker produced only one 0.30 s silence in a 4-chapter test
and none ≥0.65 s in an 8-chapter test. The validated method splices
real silence:

1. Synthesise per chapter (or splice at chapter boundaries).
2. First cap natural silence inside each chapter to ≤1.2 s before
   speed adjustment (`silenceremove`, threshold −50 dB; a planted
   2.5 s natural pause capped to ~1.22 s in testing).
3. Then splice a fixed **3.0 s** silence marker before each chapter
   title. After this point, never run long-silence trimming again —
   it would eat the markers.
4. After 1.25x speed adjustment the marker is ~2.4 s while capped
   natural silence is ≤0.96 s. Detect with `silencedetect`
   (noise=−50 dB) using a >1.5 s threshold. The detected count must
   match the inserted count one-to-one, checked chapter by chapter;
   any mismatch means redo or hand-check that segment. Shorter
   markers (0.8/1.5 s) are detectable in short samples but land too
   close to natural silence after speed-up; 2.5 s works with less
   margin. 3.0 s is the default.
5. Chapter start = marker silence end. Then trim each marker down to
   ~0.8 s so the finished audio has no long chapter-break pause, and
   recompute chapter times from the *trimmed* file's measured
   durations. Duration accumulation is the primary value; markers
   are the verification. Splice in PCM with a single final encode
   where possible to avoid generation loss.

Measured accuracy: short sample 4 chapters 3/3 markers, long sample
8 chapters 7/7, error +0.065 to +0.101 s; on real fiction in three
groups (dialogue-heavy 6 chapters, narration-heavy 10, mixed 6 —
22 chapters total) 19/19 markers detected, no misses or false
positives, chapter-start error +0.035 to +0.048 s, longest natural
silence 0.960 s against 2.366–2.413 s markers after speed-up. After
trimming to ~0.8 s, the longest remaining silence in the finished
files measured 0.928–0.958 s (natural pauses).
The same sequence was also validated end to end on a second,
locally hosted voice-clone TTS engine (4 real chapters, ~3,700
characters): longest natural silence 0.428 s before capping,
markers 3/3, chapter-start error −0.020 to −0.024 s, trimmed
silence exactly 0.800 s, duration accounting exact. The marker
step is post-processing and engine-agnostic; without the 1.25x
speed-up the tag stays 3.0 s and the detection threshold moves
to roughly >1.8 s.

#### Marker tutorial (tagging a pause so you can find it later)

Think of each marker as a tag planted in the audio at a known
position: you insert a pause that is far longer than any natural
pause, then scan the finished file for long silences — every hit is
a chapter boundary, and the hit's end time is where that chapter
starts. Natural pauses are capped first so they can never be
mistaken for tags.

```text
chapter N audio ── [3.0s silence tag] ── chapter N+1 audio ── [3.0s tag] ── chapter N+2
                        ▲ silence_start        ▲ silence_end = chapter N+1 start
```

Step by step, per segment (example: 3 chapters in one segment, so
2 tags; the first chapter needs no tag, it starts at the segment
start):

1. **Cap natural pauses** in each chapter file before splicing
   (pre-speed):

   ```bash
   ffmpeg -i chN.mp3 -af "silenceremove=stop_periods=-1:stop_duration=1.2:stop_threshold=-50dB" chN_capped.mp3
   ```

2. **Splice the tags in.** Generate one 3.0 s silence file at the
   same sample rate/channels, then concatenate in order
   `ch1, tag, ch2, tag, ch3` (PCM intermediate, single final
   encode). Record how many tags you inserted — that count is the
   expected detection count.
3. **Speed up** the spliced segment (e.g. `atempo=1.25`). Tags are
   now ~2.4 s; capped natural pauses are ≤0.96 s.
4. **Scan for the tags** and read where each pause is:

   ```bash
   ffmpeg -i seg_sped.mp3 -af silencedetect=noise=-50dB:d=0.5 -f null - 2>&1 | grep silence_
   # silence_start: 160.198
   # silence_end: 162.590 | silence_duration: 2.392   <- tag: chapter starts at 162.590
   # silence_start: 200.110
   # silence_end: 200.870 | silence_duration: 0.760   <- natural pause, ignore
   ```

   Keep only silences longer than 1.5 s — those are tags. Check the
   count matches the inserted count exactly, in order; the k-th tag
   belongs to the k-th following chapter. A count mismatch means
   that segment is redone or hand-checked, never indexed by guessing.
5. **Trim each tag to ~0.8 s** (cut the excess silence inside the
   tag, e.g. remove `duration − 0.8` seconds starting at
   `silence_start`), so listeners hear a normal chapter break.
6. **Recompute chapter starts in the finished file.** Each chapter
   after a trimmed tag shifts earlier by the total trimmed excess
   before it:

   ```text
   final_start(chapter) = silence_end(tag)
                          − Σ (tag_duration − 0.8) for all tags up to and including its own
   Example: silence_end 162.590, tag 2.392 → final_start = 162.590 − 1.592 = 160.998
   ```

   Cross-check with measured durations: finished duration must equal
   sped duration − Σ trimmed excess (within ~0.05 s), chapter starts
   must increase monotonically, and a re-scan of the finished file
   must show a ~0.8 s silence ending at each computed start with
   speech right after it (title not clipped).
7. **Write the index row** for each chapter: shard, `HH:MM:SS` of
   `final_start` inside the shard (segment offset within the shard
   plus `final_start`), and segment number.

### 8. Merge into shards

Concatenate segments in order with stream copy (no re-encode), unified
sample rate/channels, no added silence between segments. Accumulate
from the start into shards of a target size (roughly 900 MB–1 GB is a
practical default; only the final shard may be smaller) and deliver
each shard as soon as it fills instead of waiting for the whole work.
Name shards with sequence and chapter range.

Trim long silence at segment level during speed adjustment
(keep ~1.5 s), not after merging — scanning a 12-hour shard to repair
silence is far more expensive. Segment-level trimming happens before
marker splicing (step 7b); a segment that cannot be repaired is
re-synthesised.

Before delivery, every shard must pass a four-part integrity gate;
failing any part blocks delivery:

1. **Segment count** — every segment belonging to the shard exists;
   missing segments are re-synthesised first.
2. **Duration match** — shard duration equals the sum of its
   segments' post-speed durations within a few seconds; a
   minutes-level gap means truncation.
3. **Tail segment present** — the shard's last segment is really in.
4. **Chapter coverage** — the filename's chapter range matches the
   actual first/last chapters, through the shard's final chapter.

A silence check or a filename/manifest glance is not an integrity
check — a truncated shard passes silence detection. Separately, no
silent stretch longer than about 2 seconds may ship (markers already
trimmed per step 7b); decode-check the full shard.

### 9. Deliver and verify

Upload or copy shards to the location the user specified, all shards of
one work together. Delivery is only complete after reading back the
destination's own listing: the work's folder exists, every shard is
visible in the listing, and each size (and LFS oid, where applicable)
matches local. An upload tool reporting success, or a single-file
checksum matching, does not prove the file landed where the user can
see it. Report upload progress per shard — uploaded amount, total,
percent, measured speed, estimated time remaining — separately from
"visible in the remote listing"; if the upload tool reports no
progress, measure it (progress callback, or the uploading process's
open-file offset) instead of reporting that progress is unavailable.
Report one delivery reference for the whole work where the
destination supports it.

### 10. Report

Report: delivery reference, shard list, total duration, per-stage
speed (preparation / synthesis equivalent characters per second /
merge+upload / total elapsed), verification results, local retention
location and size, newly registered characters, and any `unknown`
characters awaiting confirmation. During long batches, report
progress as completed/total and percent, per work if several run
together.

**Pipeline parallelism — never serialise what can overlap.**
Annotation, synthesis, merging/uploading, verification, and index
preparation run as a pipeline: whichever stage finishes a unit hands
it to the next immediately. Report intermediate results as soon as
they exist — annotation sample accuracy when the spot-check finishes,
first-shard verification when it lands — instead of waiting for the
whole book; finish with one summary report at the end.

**First-shard stability verification.** As soon as shard 1 is uploaded
and visible in the destination listing, verify the *uploaded artefact
itself* (pull it back from the destination, ideally on a second
machine, while synthesis of later shards continues): marker detection
matches inserted markers one-to-one; ASR spot-checks of chapter-title
onset times against the computed index seconds; chapter order and
coverage complete with no truncation; maximum silence and trimmed
marker length (~0.8 s); annotation accuracy reported alongside. The
verdict answers "is this method stable?" — if not, stop and fix the
root cause rather than running a whole book on a broken method.
Repeat a lighter spot-check per shard, and delete pulled audio and
temporary files on the verification machine as soon as each check
finishes, keeping only the numbers.

### 11. Retention and cleanup

Keep for incremental continuation and index recomputation, and never
delete: source text, segmentation manifest, annotation scripts,
`shards.json`, character registry, progress notes,
`logs/timing.jsonl`, and `logs/sped_durations.jsonl`. The chapter
time index is recomputed from these records; deleting them makes
accurate seconds unrecoverable. Cleanup deletes audio only.
Intermediate audio (per-segment synthesis cache, pre-merge pieces) may
be deleted after the delivered shards are verified in the remote
listing, if that is the user's standing preference; never delete the
only copy of finished audio before delivery is verified, and never
touch segments currently being synthesised.

## Chapter time index

Every work gets a chapter time index (for example in the work's
README at the delivery location): one row per chapter with shard,
start time inside that shard as `HH:MM:SS`, and segment number,
grouped by shard. A chapter spanning two shards is listed in both,
the second as continuing at `00:00:00`.

Accurate seconds, never ± estimates:

1. Chapter-aligned segmentation (step 2) puts each chapter title at a
   segment start, or silence markers (step 7b) localise it inside a
   multi-chapter segment.
2. Chapter start = accumulated measured post-speed, post-trim
   segment durations before it (steps 7/7b), exact to the second.
3. Verify: segment durations sum to shard duration within seconds,
   times increase monotonically, the last chapter starts before the
   shard ends, and shard first/last chapters match the filename.
4. After any continuation or tail-shard merge, recompute the affected
   shards' index in the same run and update the delivered index.

For older works converted before this discipline, backfill with ASR
instead of estimating: a small model (e.g. faster-whisper `small`, cuda int8_float16, 4 workers — measured ~93x realtime, a ~14 h shard in ~9 min)
is enough to locate spoken chapter titles in standard narration.
Split audio into ~600 s chunks, run many workers over one shared
chunk pool across all works, fill missed chapters by fuzzy-matching
the script title plus opening text against the ASR transcript, and
only then interpolate between anchors, marking the method in the
record. Title matching must tolerate ASR digit dropout and homophones
(lesson 2026-12-31: chapter 1002 recognised as "102", 1020 with a
thousands comma, the word for "chapter" misheard) — cross-check
position, order, and chars-per-second before declaring a chapter
missing or leaked; an exact-string miss alone is not evidence. Use anonymised numbered directories/filenames on shared
machines, delete each shard's audio after recognition, and keep only
the per-chapter times. New works never use ASR for this — measured
durations and markers are exact by construction.

## Incremental continuation (new chapters only)

When new chapters appear for a work already converted:

1. Read the registry: converted range, voice IDs, spec, character
   table, delivery location.
2. Take only chapters after the converted range; check the seam —
   no overlap, no gap.
3. Segment, annotate, verify, synthesise only the new material,
   reusing registered voices; register new characters as they appear.
4. Apply the same spec (speed, shard target), append shards to the
   same delivery location, verify checksums.
5. Update the registry range and segment total; report new shards,
   speed, and any `unknown` characters.

Old chapters are not reconverted and assigned voices do not change
unless the user explicitly asks.

Tail-shard rule: before continuing, measure the last shard. Under
the ~900 MB floor it is unfilled; at or over it, it is full.

- Unfilled: fetch the old shard back, verify its hash against the
  delivered copy, and merge the new segments onto it — never open a
  small tail shard. If the total stays within ~1 GB it all goes into
  the same shard number with an expanded chapter-range filename.
- Over ~1 GB combined: split at a segment boundary, fill the old
  shard first, and put the remainder in the next shard (only the
  work's final shard may be undersized). Record the split point in
  the work's index/README.
- Full: start at the next shard number; add nothing to the old one.
- The rebuilt shard passes full decode, silence, duration, and
  integrity checks; upload and read back size/oid *before* deleting
  the old filename (same commit where the destination supports it,
  never delete first). Verify chapter continuity, then update the
  chapter index, the work README (last shard name/size/continuation
  state), and any catalogue listing in the same run.
- Only one worker touches a work's tail shard at a time; announce
  before starting, never upload in parallel to the same range.

Splitting work across multiple workers: the coordinator first emits a
shard manifest fixing, per shard, shard number, filename, segment
range, chapter range, and responsible worker. Divide by whole
shards with boundaries on shard edges — no half shards, no
supplementary shard numbers. Changing a boundary means recomputing
the manifest and notifying everyone; each shard is merged and
uploaded by its assigned worker only, and completion is verified
against the remote listing (shard count, filenames, chapter
continuity, size/oid).

## Failure prevention

Some synthesis failures are deterministic: the same script will fail
again on retry (a language-detection error on one chunk is the classic
example). Observed triggers: many very short turns, a single turn far
over the length cap, repeated laughter/exclamation strings,
symbol-only lines (a line that is only an ellipsis or question marks),
and foreign abbreviations inside very short dialogue. The fix is
prevention at segmentation/annotation time, not retries.

### Lint and auto-fix before synthesis

1. Segment cap is strict (step 2).
2. Turn length is bounded both ways (step 5).
3. Pre-clean the synthesis script only (source text untouched):
   remove emoji and markdown markup; drop symbol-only turns entirely
   (they can trigger a "nothing speakable" rejection); collapse
   repeated punctuation to one; collapse repeated laughter/shouting
   strings to about 4–6 characters without deleting spoken content;
   keep foreign words/abbreviations to be read aloud; remove
   characters from scripts the TTS language cannot read.
4. Lint every segment before sending: total characters, turn count,
   short-turn count, longest turn, symbol-only turns, unreadable
   characters, repeated-character runs. Anything over threshold is
   auto-fixed first.

### When synthesis still fails

1. Deterministic errors: retry the identical script at most twice,
   then move the segment to a repair queue and let the lane continue
   with the next segment. Rate-limit errors are the exception: back
   off and retry the same segment.
2. Repair ladder: first merge short turns more aggressively and clear
   any cached result for that segment, retry; then stronger cleanup
   (merge all very short turns, strip brackets/quotes/symbols and
   unreadable characters, split long turns, collapse repeats), retry;
   still failing, bisect to find the triggering turn, fix that turn,
   and synthesise the segment whole — do not split the official
   segment numbering.
3. Log every failure to `logs/failures.jsonl` in the work directory:
   segment number, observed features, which repair round worked. When
   a new trigger or fix appears, update this section so the next run
   avoids it.

## Parameters

| Parameter | Default | Notes |
|---|---|---|
| Segment size | 3,600–4,000 chars | Hard cap; chapter/paragraph boundaries preferred |
| Annotation lanes | 8–10 | Overlap with synthesis |
| Synthesis lanes | 2 (hard cap) | Measured stable ~98 chars/s; 3 lanes re-trigger limits within minutes; raise only on explicit user instruction or new measurements |
| Coverage threshold | 99% | Per segment, before synthesis |
| Max turn length | ~500 chars | After merging same-speaker turns |
| Min turn length | ~8 chars | Shorter turns merge into neighbours |
| Speed factor | 1.0 (1.25 common) | Only if confirmed in preflight spec |
| Shard target | 900 MB–1 GB | Only the last shard may be smaller |
| Max silence | 2 s | Longer silence must be repaired before delivery |
| Rate-limit backoff | 60 s doubling, 240 s cap + jitter | Failed segment yields priority; global limit -> single probe at 5/10/20 min |
| Stall detection | ~10 min | No completions → inspect and restart lanes |
| Annotation error gate | <5% sampled | 12 segments front/middle/back before synthesis |
| Natural silence cap | ≤1.2 s pre-speed | Before marker splicing, −50 dB |
| Chapter marker | 3.0 s pre-speed | ~2.4 s at 1.25x; detect >1.5 s, count one-to-one |
| Marker trim | ~0.8 s in finished audio | Then recompute chapter times from measured durations |

## Helper scripts

- `scripts/pre_annotate.py` — rule-based speaker pre-annotation;
  uncertain units are exported for model judgement and the returned
  label map is applied by the script. Also has an `--eval` mode to
  measure agreement against hand-labelled scripts.
- `scripts/verify_coverage.py` — per-segment coverage check of an
  annotated script against its source segment.

Both are plain Python 3 with no third-party dependencies and no
embedded paths, accounts, or credentials.

## Examples

See [examples/](examples/) for a de-identified walkthrough: a sample
registry, an annotated segment, and the expected progress/completion
report shapes.

## Lessons log (self-improvement loop)

Every production run that surfaces a new problem updates this skill
before the next run. Record each lesson in the work's progress notes
and, when it generalises, here — in this shape: date, pipeline step,
symptom with numbers, root cause, fix applied, and the preventive gate
added (manifest acceptance check, preflight case, lint rule, or
verification step). Keep only reusable gates and checks; one-off
chronology does not belong in the skill. The segmentation acceptance
check (§2), the short-fragment preflight case (§0), full-chain
preflight (§0), and first-shard stability verification (§10) all
entered the skill this way, from a single run where each failure was
caught early precisely because a gate existed — or added because one
didn't.

## Limitations

- Voice quality, language coverage, and rate limits depend entirely on
  the TTS service or engine used; this skill is the pipeline around it.
- Speaker attribution for untagged dialogue is judgement, not
  certainty; the registry and `unknown` flag exist to keep errors
  visible and correctable.
- Converting and distributing a work you do not have rights to may
  violate copyright or the source site's terms. Keep output private
  unless you have the right to publish it.
