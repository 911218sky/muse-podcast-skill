# muse-podcast-skill

An agent skill for converting long-form fiction into multi-voice
podcast-style audio: a narrator plus male/female character voices
(with optional supporting voices), read verbatim, segment by segment,
with coverage verification, rate-limit-aware parallel synthesis,
silence checking, sharded delivery, an accurate per-chapter time
index (measured durations plus silence-marker chapter localisation,
19/19 markers and 0.035–0.048 s error in real-fiction testing), and
incremental continuation when new chapters appear.

The skill is the pipeline and the hard-won operating rules around a
text-to-speech service; bring your own TTS service or local engine.

## What's inside

- `SKILL.md` — the skill itself: trigger conditions, voice model,
  character registry, the full pipeline, failure prevention and
  repair, parameters, and limitations.
- `scripts/pre_annotate.py` — rule-based speaker pre-annotation that
  sends only uncertain dialogue units to a model, cutting annotation
  cost roughly in half in measured use.
- `scripts/verify_coverage.py` — checks that an annotated script
  still covers at least 99% of its source segment before synthesis.
- `templates/character-registry.template.json` — de-identified
  template for the per-work character/voice registry.
- `examples/` — a de-identified walkthrough with sample registry,
  annotated segment, and report shapes.

## Design notes

- **Verbatim, always.** No summarising or rewriting; cleanups apply
  only to the synthesis script, never the source.
- **Voices are locked per work** in a persistent registry, so a serial
  converted over months keeps the same cast.
- **Failures are prevented, not retried.** Most batch-killing TTS
  failures are deterministic and triggered by script shape (oversized
  turns, symbol-only lines, repeated punctuation). The skill lints
  and auto-fixes before synthesis, and a repair queue keeps one bad
  segment from stalling the batch.
- **Measured, not promised.** Speed and progress are reported from
  observed output; estimates are labelled as estimates.
- **Chapter times are exact, not proportioned.** Chapter-aligned
  segmentation, per-segment measured durations, and 3.0 s silence
  markers (trimmed to ~0.8 s in the finished audio) localise every
  chapter to the second; character-count estimates are never passed
  off as accurate.
- **Delivery means visible.** A shard counts as delivered only when
  the destination's own listing shows it with matching size/oid —
  an upload tool's success message is not proof.

## Requirements

- An agent runtime that supports `SKILL.md`-style skills.
- A multi-speaker TTS service or local TTS engine.
- `ffmpeg` for speed adjustment, merging, and silence detection.
- Python 3 for the helper scripts (standard library only).

No site-specific downloader is included: obtaining the source text is
left to the user and whatever route they are authorised to use.

## License

AGPL-3.0. See [LICENSE](LICENSE).

## A note on rights

Converting and distributing a work you do not have rights to may
violate copyright or a source site's terms. Keep output private
unless you have the right to publish it.
