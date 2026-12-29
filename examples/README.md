# Examples (de-identified)

All names below are placeholders. "Work X" is any long work of fiction;
characters are called A, B, and C.

## Annotated segment

Source paragraph (invented for this example):

> The rain had not stopped all night. "We leave at dawn," A said,
> tightening the strap on the pack. B laughed. "You said that
> yesterday."

Annotated script (one turn per line, label first):

```text
narrator: The rain had not stopped all night.
male: We leave at dawn,
narrator: A said, tightening the strap on the pack.
narrator: B laughed.
female: You said that yesterday.
```

Notes: narration and speech tags go to the narrator; dialogue goes to
the speaker's registered voice; nothing is reworded.

## Registry excerpt

```json
{
  "work": { "title": "Work X", "author": "<author>", "source": "<source>", "source_id": "<id>" },
  "converted_chapters": { "from": 1, "to": 120 },
  "segments_total": 96,
  "characters": [
    { "name": "A", "aliases": ["Captain"], "gender": "male", "role": "protagonist",
      "voice": "male", "basis": "referred to with he/him throughout chapter 1" },
    { "name": "B", "aliases": [], "gender": "female", "role": "main",
      "voice": "female", "basis": "introduced as A's sister in chapter 2" },
    { "name": "C", "aliases": [], "gender": "unknown", "role": "main",
      "voice": "narrator", "basis": "no clear textual evidence yet; awaiting user confirmation" }
  ]
}
```

## Progress report shape

```text
Work X: 64 / 96 segments (66.7%)
Synthesis: ~38 chars/s per lane, 3 lanes, no rate limiting in the last hour
Shards delivered: 1 (chapters 1-80), checksum verified
ETA at current rate: ~25 min (estimate)
```

## Completion report shape

```text
Work X complete: chapters 1-120, 96 segments, total 21.4 h at 1.25x
Delivery: <location the user specified>, 2 shards, checksums verified
Speed: preparation 6 min / synthesis 74 chars/s aggregate / merge+upload 9 min
Verification: coverage >=99% on all segments; no silence over 2 s
New characters registered: 3 (1 unknown, awaiting confirmation: C)
Local retention: source, scripts, registry kept; segment cache cleaned
```
