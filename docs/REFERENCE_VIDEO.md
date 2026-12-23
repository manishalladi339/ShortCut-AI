# Reference video — India-first beta

No Instagram link, social API, login, scraping or downloader. The optional reference picker accepts a video from the user's device after confirmation of rights to upload and analyze it. The beta accepts one selected 1–90 second reference, up to 150 MB, per AI edit. Previously uploaded references can be reused from the picker across the owner's projects; users can remove them. Quick Cut never uses references.

## Analysis and editing

- A distinct immutable asset purpose marks reference videos. Ordinary source asset listings, source analysis, Quick Cut, AI apply, manual add and full timeline replacement, semantic B-roll and render compilation exclude reference assets. A reference must never become video, overlay or audio footage. Existing legacy assets remain source assets.
- FFmpeg estimates scene/cut density, typical shot duration, opening shot duration and audio onset density locally. Onsets are not exact music beats.
- Up to four representative frames may be sent to the configured paid vision provider. Only closed-set generic aesthetics are kept: color preset, framing tendency, opening pattern, caption style and placement. No extracted text, creator identity, branding, music, embeddings or freeform reference descriptions are stored in the profile.
- Temporary analysis audio and frames are removed when the analysis finishes. The authorized original reference upload remains in the owner's storage until removed, allowing reuse. Cached profile is stored on the reference asset and removed with it. Previously made plans retain the generic style profile as audit data.
- Original content retrieval uses the user's creative objective only. Narrative planner receives a bounded style hint. Visual-only footage may use shorter shot ranges, subject to source availability; complete spoken thoughts are not chopped to imitate cut speed. Fixed color presets and caption style/placement are applied to source footage and eligible captions. Explicit user instructions take priority where recognized. Preview and final render use the same canonical timeline.
- No reference footage, audio, original narration, exact titles or logos are copied. No platform API approval needed, but media rights and appropriate AI processing consent are still necessary.

## Limitations and test plan

This is style-guided beta editing, not exact template cloning. Scene thresholds can mistake motion for cuts. Sampled frames cannot reliably establish transition type, precise grade, animation, camera movement, music tempo or voiceover tone. Audio onset density is recorded but not yet used to synchronize cuts. Advanced transitions, detailed music matching with licensed assets, exact effect reconstruction and multi-reference blending remain future development. Reuse currently keeps the uploaded reference file, not a separately named exportable style library. Local stub storage is development only.

Check the picker in six locales, owned reference reuse, reference-only uploads rejected as source, no source clips rejected, Quick Cut unaffected, visual shot length and color grading in actual exports, original text/audio unaffected, and provider costs. Regression tests mock external providers; no live vision requests are run by the tests.
