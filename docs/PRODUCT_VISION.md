# ShortCut AI: India-first, mobile-first
Anyone should be able to create a video using the language they speak at home. Start with a home cooking creator who records multiple clips and depends on a relative to edit. The desired workflow is language -> account -> select footage -> speak or type optional intent -> watch -> request changes -> save/share. No editing knowledge, compulsory title, or technical settings.
## Non-negotiables
English, Hindi, Telugu, Tamil, Kannada, Malayalam with independent conversational copy reviewed by native speakers, not literal English translation. Respect regional accents, mixed speech and native script. Use familiar words (reel, video, music) when natural. UI, conversation, spoken audio and subtitle languages are independent. No fabricated ingredients, speech, recipe steps or unsupported edits. Preserve source media, versioned plans and explicit review for changes to existing work. Provide a reversible initial draft, real progress, retry and recovery. Optimize data usage and model cost. Never include paid API secrets in mobile code.
## Next engineering priorities
1. Make full local upload/preview/render path reliable on physical iPhone; prove zero-credit quick cut separately from AI.
2. Finish human-reviewed localization, including account, legal, recovery, notifications, and all error states.
3. Add recorded speech recognition and TTS with empirically evaluated Indian languages; configurable server-side reasoning model and structured, validated edit intent. Native keyboard dictation is not equivalent to in-app voice.
4. Visual-first story selection and recipe sequence preservation; no fabricated quantities. Unicode shaping/fonts and actual exported caption checks in all scripts.
5. Durable create jobs, resumable upload and native save/share; measure time to first video, editing effort, export success and costs. Test with mother and five other language groups.


### Reference video (platform-independent)

Creators can optionally upload a video they have rights to analyze, or reuse an uploaded reference. Only a generic style profile guides edits of their own footage. No Instagram link field, scraping, social login, platform API, or source-media reuse. See [REFERENCE_VIDEO.md](REFERENCE_VIDEO.md).


### Long-video repurposing

One original long video may produce multiple independently editable reels from distinct spoken highlights. Analyse the source once, rank grounded hook-led windows, review each protected preview and export approved reels individually. See [LONG_VIDEO_REPURPOSING.md](LONG_VIDEO_REPURPOSING.md).
