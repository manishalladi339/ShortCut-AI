# Independent output languages (India-first beta)

The app locale controls the conversational interface, not the video. English, Hindi, Telugu, Tamil, Kannada and Malayalam are independently selectable for translated source subtitles, generated title/CTA text, and AI narration. No output language is inferred solely from the app locale.

- Default: preserve source audio, copy source transcript captions when available, and do not add synthetic speech or new title text unless requested.
- Explicit translation keeps caption start/duration and original text. A whole-draft caption translation or restoration to the original language can be requested as a conversational revision. Existing output copy is reusable for identical owned requests.
- An opening title or closing CTA can be generated independently of caption language in the initial plan. The text is grounded in the selected content.
- Voiceover is a **disabled-by-default experimental feature**. Set VOICEOVER_ENABLED=true on a trusted development backend after configuring the API key. Uses the configurable Realtime speech model and voice; defaults are gpt-realtime-2.1-mini and marin. This path has not been live-tested. Only 5–90 second initial edits, with bounded synthesis, duration checks, metering, owned audio reuse and visible synthetic voice disclosure.
- Explicit mute/duck modifies only the primary video clips. Otherwise original audio is preserved; a mixed-language narration may overlap original speech. For narration-first edits, request lowering or muting the original audio. Duck here means a fixed volume reduction, not dynamic speech separation.
- Subtitles default to generated narration when it exists; otherwise source speech. Explicit source captions remain available. The narration timestamping path uses local faster-whisper; see [NARRATION_SUBTITLES.md](NARRATION_SUBTITLES.md). Freeform overlay placement, post-draft voiceover/overlay revisions, arbitrary language support, native voice input and native-speaker quality evaluation remain follow-up work.
- Validation catches malformed responses, missing captions, obvious script mismatches, and gross narration transcript mismatches. It cannot guarantee semantic translation, pronunciation or per-word alignment.
- The paid synthesis adapter stores usage records; the Realtime cost is unpriced in the local meter until verified against actual billing. No production quality or cost claims follow from mocked tests.
- This feature does not change the existing preview/approval flow or payment policy. Live calls consume provider credits; the user controls when those tests occur.

Example: Telugu UI, English original footage, Hindi source subtitles, Tamil opening title, Kannada narration (opt-in). Ask in any supported conversational language.
