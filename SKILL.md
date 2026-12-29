---
name: muse-podcast
description: Convert long-form fiction into multi-voice podcast-style audio (narrator plus male/female character voices, optional supporting voices) with a resumable, verified pipeline. Use when the user asks to turn a novel or serialised story into audio, continue converting new chapters, or fix a stalled text-to-speech batch. Do not use for short one-off voice notes or for summarising a story instead of reading it verbatim.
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

### 1. Obtain the source text

Get a clean plain-text copy of the work through whatever route the user
provides or authorises (their file, a source-site export, a downloader
they point to). Verify title, author, and chapter count match what the
user asked for — titles can change on source sites, so cross-check with
the work's identifier and synopsis. Respect the source site's terms and
the user's rights in the text; this skill does not include any
site-specific downloader.

### 2. Segment

Split into segments of roughly 3,600–4,000 spoken characters each.
Prefer chapter boundaries, then paragraph boundaries; never split
mid-sentence. Number segments with zero-padded sequence numbers;
segment order is playback order. Respect the cap strictly — an
oversized segment is a known synthesis-failure trigger (see Failure
prevention).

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

Run parallel lanes up to what the TTS service tolerates, and find that
ceiling empirically: start at 3 lanes; if rate-limit or session-limit
errors appear, back off to the previous stable level and wait before
retrying (about 90 seconds for rate limits). Do not hammer a limited
service — more lanes past the ceiling makes the batch slower, not
faster. Record per segment: character count, start/end time, elapsed,
audio duration. Synthesis must be resumable: completed segments are
never redone.

Keep a supervisor/heartbeat on the batch. If no segment completes for
about 10 minutes, inspect lane state and restart stuck lanes
automatically; a runner can stall silently. Resume state is derived
from the completed-audio listing, and the missing-segment list is
recomputed, not trusted from memory.

### 7. Speed adjustment (optional, spec-driven)

If the confirmed spec includes a speed factor (1.25x is a common
choice when default narration feels slow), apply it per segment before
merging, pitch-preserving, e.g. `ffmpeg -filter:a atempo=1.25`. When
re-encoding, use a bitrate at or above the source to avoid generation
loss, keep the source sample rate, and remember format ceilings (step
0). Duration estimates divide by the speed factor; note the factor in
the registry and in reports.

### 8. Merge into shards

Concatenate segments in order with stream copy (no re-encode), unified
sample rate/channels, no added silence between segments. Accumulate
from the start into shards of a target size (roughly 900 MB–1 GB is a
practical default; only the final shard may be smaller) and deliver
each shard as soon as it fills instead of waiting for the whole work.
Name shards with sequence and chapter range.

Before delivery, run a silence detection pass on each shard: no silent
stretch longer than about 2 seconds may ship. If one is found, locate
the segment, repair or re-synthesise it, and re-merge. Decode-check
the full shard and confirm total duration equals the sum of segment
durations (after speed adjustment).

### 9. Deliver and verify

Upload or copy shards to the location the user specified, all shards of
one work together, and verify each shard after transfer (checksum
comparison). Report one delivery reference for the whole work where the
destination supports it.

### 10. Report

Report: delivery reference, shard list, total duration, per-stage
speed (preparation / synthesis equivalent characters per second /
merge+upload / total elapsed), verification results, local retention
location and size, newly registered characters, and any `unknown`
characters awaiting confirmation. During long batches, report
progress as completed/total and percent, per work if several run
together.

### 11. Retention and cleanup

Keep source text, scripts, and registry for incremental continuation.
Intermediate audio (per-segment synthesis cache, pre-merge pieces) may
be deleted after the delivered shards are verified, if that is the
user's standing preference; never delete the only copy of finished
audio before delivery is verified, and never touch segments currently
being synthesised.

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
| Synthesis lanes | 3 | Raise only if no rate limiting; back off on limits |
| Coverage threshold | 99% | Per segment, before synthesis |
| Max turn length | ~500 chars | After merging same-speaker turns |
| Min turn length | ~8 chars | Shorter turns merge into neighbours |
| Speed factor | 1.0 (1.25 common) | Only if confirmed in preflight spec |
| Shard target | 900 MB–1 GB | Only the last shard may be smaller |
| Max silence | 2 s | Longer silence must be repaired before delivery |
| Rate-limit backoff | ~90 s | Then retry; reduce lanes if it recurs |
| Stall detection | ~10 min | No completions → inspect and restart lanes |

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

## Limitations

- Voice quality, language coverage, and rate limits depend entirely on
  the TTS service or engine used; this skill is the pipeline around it.
- Speaker attribution for untagged dialogue is judgement, not
  certainty; the registry and `unknown` flag exist to keep errors
  visible and correctable.
- Converting and distributing a work you do not have rights to may
  violate copyright or the source site's terms. Keep output private
  unless you have the right to publish it.
