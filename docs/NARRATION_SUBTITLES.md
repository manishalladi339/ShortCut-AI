# Narration-synchronised subtitles — beta

## Behaviour

- UI language remains independent. When captions are enabled and a generated voiceover exists, subtitles default to narration rather than source speech. Explicit source captions remain available.
- Local faster-whisper (multilingual Whisper, CPU INT8) transcribes the **actual generated WAV** with estimated word timestamps. This is local ASR timestamping, not phoneme-level forced alignment. No OpenAI transcription API request is needed for this step.
- The timestamped text is checked against the intended script; malformed, badly mismatched or out-of-bounds timestamps fail rather than fabricate timing.
- Phrase subtitles group measured words across natural pauses. Same-language word-by-word subtitles are available on explicit request. Translated captions retain phrase boundaries, not imaginary translated-word timestamps.
- Source-to-timeline mapping accounts for narration playback speed and start position. Language-only revisions keep timing, do not regenerate audio, and reuse stored translations on identical requests. Word-by-word captions must be generated as phrases before switching to a different language.
- Timing records are stored on the owned immutable audio asset, keyed by model, script and asset identity. Changing a title or caption language need not transcribe the narration again. Draft and full-quality export use the same canonical timeline.
- Granular review refuses narration captions without their voiceover; render refuses detached/out-of-sync narration cues. Existing structural editing protections refuse unsafe retiming of overlapping narration. QA does not heuristically move or split measured narration cues.

## Enable on local beta after the normal branch merge

The optional dependency is not installed in the default image. Build the API with `INSTALL_NARRATION_ALIGNMENT=true` and enable `VOICEOVER_ENABLED=true` only when ready to use paid voice synthesis. Keep the existing API key server-side. For example, in the repo's PowerShell (retain existing APP_PUBLIC_URL configuration):

```powershell
$env:INSTALL_NARRATION_ALIGNMENT="true"
$env:VOICEOVER_ENABLED="true"
docker compose up -d --build api
```

The multilingual `small` model downloads on first timestamping and is cached in a dedicated Docker volume; `NARRATION_ALIGNMENT_MODEL` and `NARRATION_ALIGNMENT_CPU_THREADS` are configurable. This consumes disk space, CPU and RAM; it is not zero infrastructure cost. Use a provisioned model path and `NARRATION_ALIGNMENT_LOCAL_FILES_ONLY=true` in offline deployments. No model download or paid calls are necessary for the deterministic tests.

## Validation and limitations

Automated tests use representative mocked word timestamps. Actual six-language recognition accuracy, pronunciation, rendering, word timing precision, performance and voiceover cost remain unmeasured. The voiceover provider itself remains opt-in and unverified live. Phrase translation can incur API charges; generating the narration also incurs charges. Existing post-draft voiceover replacement and overlay editing are still limited; a new narration requires new timing. Production readiness requires real audio tests, including regional languages, short pauses, long words, translated captions and low-quality source audio.
