# Product quality hardening — first implementation batch

This is incremental engineering work, not production certification. Never mark
the product 100% complete from mocked or synthetic tests.

## This batch
- Standard and repurpose plans share measured-speech cut protection and subtitle
  text verification. Partial outer words are excluded; internal gaps that
  intersect measured speech are restored. Coarse segments cannot be arbitrarily
  cut. Original-language caption coverage is checked before translation.
- Each repurposed highlight compacts verified silence, maps captions onto the
  actual edited timeline, and can reframe its retained parts.
- Failed QA previews cannot approve clean exports; a failed final render QA
  cannot publish a new clean file. Diagnostic previews remain available for
  review. Legacy preview records without QA are not retroactively certified.
- Backend CI also runs on direct changes to the local-beta branch.

## Remaining launch gates
- Full regression execution, real retained-audio transcription comparison, ASR
  accuracy across accents, native-script layout and multilingual translation.
- Color fidelity on real HLG/PQ/SDR/mixed media, including transitions,
  single-pass render quality, Dolby Vision handling, and iPhone playback.
- Content-aware visual/audio story planning, recipe/action continuity, continuous
  reframing, creative quality ranking, independent intent compliance.
- Durable conversational history, native voice, safe scoped revisions,
  native upload/resume and Photos/share, local SDK58 capture patch integration.
- Private storage, iOS release-build protection, resource/cost benchmarks,
  account recovery, commercial export entitlement and creator beta acceptance.

Quality gates should report measured evidence, allow intentional exceptions
only through explicit user decisions, and never fabricate missing speech.

## Second implementation batch
- Subtitle and preview watermark burn-in now share the main render filter graph;
  one video encode per render, followed only by audio mastering when enabled.
- ASS smart wrapping and proportional side margins reduce caption clipping.
  Actual native-script layout still needs visual checks.
- Reference color grading defaults to off and requires explicit structured opt-in.
- Added decoded YUV sample comparison for ungraded SDR and HLG fixtures; it is
  not a guarantee of perceived color or fidelity after mixed-space compositing.

## Third implementation batch
- Creation interpretation reuses bounded observed actions and speech excerpts.
- Sequential process edits can now select both spoken and silent visual
  moments, reserve budget across sources, and retain import/source chronology.
  This improves recipe/tutorial continuity without claiming every step was
  detected. Missing source coverage produces an explicit error. Process mode
  avoids automatic internal silence removal and B-roll substitution so silent
  actions are not inadvertently deleted.
- Conversational revisions use bounded persisted history per user and sequence,
  including after reopening the project. This is not full persistent chat UI.

## Fourth implementation batch (CI-driven fixes)
- Keep compatible SDR sources in YUV through compositing rather than forcing
  an RGB conversion; explicitly tag the SDR canvas. The decoded color test
  remains unchanged and must pass on the actual CI FFmpeg build.
- Pre-deduplicate nonoverlapping repeated messages before interval selection;
  retain the better rendition. Live ranking uses a provisional 0.5 model-score
  floor; fewer qualified reels is better than knowingly weak filler. Calibrate
  this threshold against human-reviewed source footage before beta.
- Reject unsupported procedural multi-reel requests instead of silently using
  a speech-only mode.

## Fifth implementation batch
- Preview plans scale canonical pixel offsets and motion keyframes to the
  reduced canvas without changing the full-resolution timeline.
- Reframing interpolates bounded motion between reliable sampled single-
  subject observations. Sparse/ambiguous motion falls back to contain framing;
  this is not dense tracking. Recompute on each retained clip after cuts.
- QA cannot heuristically retime captions with measured speech provenance.

## Sixth implementation batch
- Compatible same-transfer PQ footage now uses native 10-bit HEVC alongside
  HLG. Fade and slide transitions no longer unconditionally force SDR for
  those sources. Mixed spaces, rotation, opacity, and artistic grades remain
  on SDR; HDR mastering/dynamic metadata and physical playback are not certified.
- Regression tests cover decoded PQ fidelity and post-fade colour retention.

## Seventh implementation batch
- Native creation/reference uploads now use Expo file-based PUT transfers, with
  native byte-progress reporting. The browser path is unchanged. Retry uses the
  same ticket within the screen session; confirm completed binaries before
  retransmission. Pending objects can be confirmed when reopening a project.
- Server rejects incomplete pending uploads whose byte count differs from the
  declared size. This is not a cryptographic integrity check or true multipart
  byte-offset resume; interrupted single-part transfers still restart the file.
- Clean exports can be downloaded to temporary native storage, saved to iOS
  Photos, or shared via the native share sheet. Preview and failed-QA artifacts
  are rejected by the delivery helper; temporary files are cleaned up.
- SDK55 package versions follow Expo's SDK-specific documentation. On the local
  SDK58 branch use expo install for the corresponding package versions; do not
  replace that branch's tested Expo/capture configuration. Device tests pending.

## Eighth implementation batch
- Independent deterministic instruction-compliance checks inspect final proposed
  operations for source audio, caption settings, language provenance, requested
  narration/overlay/music, forbidden grading/reframing and caption bounds.
  Contradictions block plan publication or batch state mutation. Duration
  variance is recorded as a warning, not repaired by padding or cutting speech.
- Process-story evaluation distinguishes visual and transcript evidence IDs.
- These checks validate the interpreted structured requirements, not free-text
  interpretation, linguistic accuracy, perceived quality, or every creative goal.

## Ninth implementation batch
- Explicit opt-in source noise reduction with bounded FFmpeg high-pass and FFT
  denoise filters (light/strong). Applied consistently to standard and batch
  edits, never to music/voiceover tracks. Default is off. Existing global
  loudness mastering remains a separate delivery policy, not noise reduction.
- Intent interpretation and compliance account for the selected mode. Synthetic
  signal tests measure rumble reduction, tone retention and duration; actual
  speech quality, difficult noise and iPhone playback need real fixtures.

## Tenth implementation batch
- Server-owned edit history is exposed per sequence, including QA proposals.
- Simplified editor displays recent reviewable instructions and responses,
  restores a pending proposal only at the exact current version, and restores
  last-change undo only when no subsequent project mutation has occurred.
- Guard against duplicate concurrent prepare/apply/undo requests. History is
  review evidence, not proof that an old instruction is still applied.
- Clarification turns and unsent drafts still need durable conversational state;
  native microphone input and a complete chat workflow remain pending.

## Eleventh implementation batch
- iOS voice instructions are explicitly recorded, stopped, and submitted for
  transcription; recognised text is editable before any plan is requested.
- Raw recording uploads are authenticated, rate/budget limited, at most 4 MB
  and 45 seconds of decoded audio. No project or timeline mutation. Server
  temporary recordings are removed; native recordings are deleted after use.
- Reuses existing metered transcription provider; user-initiated transcription
  consumes API allowance. Tests use synthetic audio and no paid requests.
- Expo SDK55 audio dependency and microphone usage description added. SDK58
  local install and permission, interruption, accent and code-mix device tests
  remain mandatory. Cloud provider retention is governed separately.

## Twelfth implementation batch
- Native files of 16 MiB or more use durable 8 MiB parts when a native file
  hash is available. Re-select the same file in the same project to recover
  its pending session, including after restarting the app. Individual failed
  parts restart, not the whole file. Small files and browser uploads retain
  single-part transfer.
- Owner-authenticated part endpoints enforce exact lengths, immutable part
  checksums, final file MD5 and an assembly lease. No partial upload may
  enter media processing. Existing storage backend supports staging objects;
  final assembly uses temporary disk and requires capacity for the source.
- No direct S3 multipart acceleration or background-app resume is claimed.
  Automatic abandoned-session cleanup, concurrency/load testing, SDK58
  physical validation and cloud storage cost benchmarking remain pending.

## Thirteenth implementation batch
- Export QA distinguishes speech, top overlays and disclosure lanes rather
  than treating intentional simultaneous text as an overlap defect. Measured
  cue timing is not marked eligible for heuristic retiming.
- Simplified UI displays technical quality findings and can request supported
  safe repair proposals, review them, apply and render a new protected draft.
  No automatic creative alteration or unbounded repair loop is introduced.
- Failed clean artifacts cannot be issued a new download URL. Existing URLs
  issued before the fix and earlier artifacts without QA are not recertified.
- Upload staging writers use separate temporary object keys; active assembly
  lease comparisons are made by MongoDB (avoids naive/aware datetime mismatch).

## Fourteenth implementation batch
- Local/staging object URLs now require an HMAC signature bound to the
  exact method, storage key and expiry. An upload URL cannot read media,
  a download URL cannot write media, and unsigned or expired URLs fail.
- Local PUT requires a pending non-resumable asset, bounds bytes to the
  declared size, and rechecks pending status before replacing the object.
  Signed URLs are bearer capabilities, not DRM. Old unsigned URLs must be
  refreshed through the authorized asset/export APIs. S3 is unchanged.
- Concurrent confirmation/PUT races and production access policies need
  additional infrastructure testing. No claims of absolute capture security.

## Fifteenth implementation batch
- Allocate the existing frame budget by temporal coverage, including missing
  scene ranges and longer continuous shots; sample at useful intervals without
  increasing MAX_VISION_FRAMES. Existing cached analyses are not invalidated
  merely to spend credits again. New media benefits from the revised sampler.
- Static reframing rejects crop geometry that would cut the measured subject;
  motion interpolation never crosses a recorded scene boundary. Missing model
  observations are explicitly unknown; malformed frame IDs and duplicate IDs
  cannot create extra evidence. This remains sample-based, not dense tracking.
- Added deterministic sampling and crop safety scenarios. Real procedural
  continuity and moving-subject quality remain device/fixture acceptance gates.

## Sixteenth implementation batch
- Shared Unicode-aware text ranking keeps Indic combining marks, normalizes
  canonical equivalents, recognizes regional/selected Roman-script hook words,
  and respects Indic sentence endings. Hooks are token matches, not arbitrary
  substring matches. Repeated terms contribute to spoken density but not
  distinct-message similarity.
- Regional-language translation rejects obviously untranslated Latin-only
  sentences while allowing short names, numbers and loanwords. Native script
  is the current output default; Romanized output requires a separate policy.
- Added 54 no-credit multilingual contract scenarios, including all 36
  UI/output-language pairs. These do not measure live model understanding,
  pronunciation, naturalness, or rendered font layout. Native speakers and
  actual media remain required for those acceptance gates.

## Seventeenth implementation batch
- Added strict model JSON boundaries: duplicate fields, unknown editing
  fields and nonfinite constants are rejected rather than silently interpreted.
- Added 30 human-authored multilingual creation acceptance cases with expected
  structured requirements and explicit clarification outcomes. Offline scorer
  reports pass/fail/not-run per locale; missing predictions never count as passes.
- Fixture self-tests validate the contract, not the model. Real predictions
  must be collected separately with an approved API budget and representative
  media; subjective editorial review and native-speaker review remain required.

## Eighteenth implementation batch
- A render materializes each unique source only once, while retaining separate
  FFmpeg inputs per clip. This removes repeated cloud downloads and duplicate
  temporary source copies within one export; decoding is not yet deduplicated.
- Record source preparation, encoding, audio finishing, QA and upload duration
  in render performance metadata. No measured production speed-up claimed.
- Each render attempt writes a unique object key. Rejected stale attempts can
  delete only their own object; ambiguous completion failures retain the object
  rather than risk deleting a published export. Old committed keys remain valid.
  Unreferenced object lifecycle cleanup still needs a safe reconciliation policy.

## Nineteenth implementation batch
- Local media capability signatures now use a randomly generated 32-byte
  secret shared via the persistent storage volume. Atomic publication handles
  concurrent initialization; old media URLs must be refreshed. Internal/hidden
  paths are rejected even if signed. Existing JWT sessions and projects are
  unchanged. The development JWT configuration itself is still unsuitable
  for untrusted/public networks; production requires its own strong secret and S3.

## Twentieth implementation batch
- Existing exports can refresh playback access without re-rendering, using
  an owner-authorized API read. Explicit reload remounts the player, and
  retains preview protection rather than requesting a clean file.
- Browser regression checks unsigned local media access and the protected
  playback refresh flow. Physical iOS capture and reload validation pending.

## Twenty-first implementation batch
- Procedure selection reserves observed opening and ending visual moments when
  feasible without sacrificing required source coverage, then selects distinct
  intermediate moments. This is a grounded bookend heuristic, not recognition
  of every recipe step or a guarantee that the last sample shows the result.
- Repurposing retains some alternative endings for a promising hook inside the
  existing capped ranking budget, preserving temporal bin coverage. Ranking
  responses reject duplicate fields, unknown fields and malformed IDs.
- Added regression scenarios for budget, chronology, source validity, alternate
  endings and ambiguous model responses. No paid provider calls required.

## Twenty-second implementation batch (browser-smoke blocker)
- Investigated failed browser workflow 51914251908. Its media-worker logs show
  showwavespic could not bind an audio input for valid silent MP4 fixtures.
- Derivative generation now uses actual probed stream metadata, skips waveform
  for no-audio video, explicitly maps the audio input when present, and handles
  short thumbnail seeks. Mislabelled files lacking a required stream fail.
- Added real generated-media tests and made browser smoke report creation
  errors directly instead of timing out waiting for a player. Browser test
  footage is unchanged; the complete flow must be rerun before qualification.

## Twenty-fourth implementation batch (USP prompt audit)
- Explicit middle intervals in conversational revisions are recognized and
  invalid/out-of-range or unresolved scopes reject rather than silently applying
  globally. Supports second ranges, clock timestamps and a single first/last
  duration. Compound unresolved ranges require clarification.
- Unsupported speed factors no longer silently use the default speed-up.
- Ordinary subtitle removal/restyling excludes independent title overlays and
  synthetic narration disclosures. The latter cannot be changed via ordinary
  caption proposal operations. Added prompt-derived regression checks.
- Interpretation of free text remains model-dependent; prompt contracts are not
  evidence of actual live provider behaviour.

## Twenty-fifth implementation batch (USP prompt audit)
- Batch reel eligibility now measures retained speech-safe timeline duration
  after silence removal and integer tick rounding. Only 15–60 second reels
  reach paid ranking; shorter/longer candidates are excluded rather than
  padded or arbitrarily cut. Fewer qualified reels may result.
- Regression fixtures cover a long silence shrinking an apparently valid
  window below 15 seconds, disabling compaction, and exact length boundaries.

## Twenty-sixth implementation batch (USP prompt audit)
- A blank Create for Me brief on the conversational client now goes through
  content-aware interpretation using an explicit default request and observed
  source evidence. The UI locale still does not prescribe subtitle language.
- The deterministic revision parser refuses negated mutation phrases instead of
  accidentally treating them as permission to edit. Complex preservation
  clauses still require accurate language-model normalization.

## Twenty-seventh implementation batch (independent reel previews)
- Store SHA-256 fingerprint of complete canonical render inputs except global
  project version before preview scaling. Approvals, reuse and current artifact
  checks now allow an unchanged reel across unrelated project revisions.
- Still bind approval to owner, project, sequence, completed preview and nonfailed
  QA. Changed render content invalidates approval. Legacy exports without a hash
  still require the original global version. Source storage immutability remains
  an assumption; bump fingerprint namespace when renderer policy changes.
- The simplified UI uses the server-verified current project version for playback,
  QA repair, approval and delivery. Global optimistic state concurrency is unchanged.

## Twenty-eighth implementation batch (source words and exact titles)
- Standard single-video plans support original-language individual word cues only
  with measured source word timing. Coarse, overlapping or translated word timing
  rejects safely instead of fabricating alignment. This is individual cue display,
  not within-phrase karaoke highlighting. Batch word mode remains unsupported.
- Exact literal overlay text is a separate structured field, checked against the
  original user brief and emitted without rewriting. A title-only literal does not
  need a generated-copy call. Same-language measured subtitles avoid unnecessary
  translation when source language metadata is known. ASR/model accuracy and
  native-script layout remain live acceptance gates.

## Twenty-ninth implementation batch
- Explicit exact duration/cut-count requirements now survive interpretation and have independent compliance gates. The planner can try selecting the specified number of primary clips; it refuses infeasible exact requirements rather than padding or splitting speech to manufacture compliance.
- Single-interval subtitle language revisions operate on fully contained spoken cues only, preserving timing and independent overlays. Crossing cues remain unchanged; no partial text translation without timing evidence.

## Thirtieth implementation batch
- Scoped slow-motion revisions support 0.50–0.95x. Existing synchronized source ranges remain bounded; overlapping AI B-roll and music are time-stretched with explicit proposal disclosure. Unsupported user/narration overlap and partial motion paths refuse. No generated intermediate frames or guaranteed natural slow-motion appearance.
- Scoped music volume now splits only an existing music bed into contiguous source ranges, adjusting the requested interval while retaining original timing and other volume. A split across an existing fade is rejected. Partial removal is a non-destructive mute.

- Follow-up: include scoped music operation in API schema and client type; expose every proposal reason in simplified review (including time-stretch disclosure). Complete the scoped-translation fixture with required canonical state fields; unchanged assertions verify applied text/timing.

## Thirty-first implementation batch
- One supported caption action over up to eight disjoint numeric intervals now produces a single reviewed proposal. Fully contained cues only; intervening captions and other tracks remain unchanged. Overlapping ranges or mixed actions remain unsupported and are rejected.

## Thirty-second implementation batch
- Reviewed create-variant command opens an independent empty sequence in the same project, preserving all prior sequences and source references. The creator supplies an alternate brief and runs the normal creation path into the empty draft. UI supports choosing original/alternate drafts and prevents removal of shared in-use assets. Existing render fingerprints retain unrelated approvals. No automatic creative difference guarantee; the alternate brief/selection still requires model qualification.

## Thirty-third implementation batch
- Reconstruct immediate undo and redo targets from immutable project snapshots and sequence-scoped applied proposals. A new intervening mutation removes navigation availability rather than overwriting work. UI checks server targets again before restoring with optimistic concurrency, and supports an explicit redo button plus direct English redo request with review. This is immediate undo/redo, not arbitrary multi-step branch navigation.

## Thirty-fourth implementation batch
- Explicit no-omissions mode preserves complete ready visual sources in import order with measured source timing and optional measured captions. No internal trimming, dead-air removal, inferred action omission or automatic crop. It refuses missing source analysis, unsupported duration or conflict with explicit shorter duration; no claim to recognize all procedural actions while shortening. Images use a four-second hold.

## Thirty-fifth implementation batch
- Visual-first batch repurposing selects bounded, distinct chronological source passages using multiple sampled observations; it never removes silent visual actions just because audio is silent. Visual evidence is labeled distinctly from transcript evidence in ranking. Sparse/repeated observations reject, no invented captions. Actual duration and exact cut constraints checked before ranking. Complete recipe coverage in each short reel is not guaranteed.

## Thirty-sixth implementation batch
- Explicit automatic caption-repair action runs at most two server-validated repair/preview cycles. Only caption repair proposals are allowed; exact sequence and current version are checked, and the loop stops if the number of fixable findings does not improve. Never auto-approves a clean export. Measured timing, generated titles and disclosure captions remain protected from guessed retiming. This does not guarantee all caption issues can be repaired; native loop behaviour and real-output QA require validation.


## Thirty-seventh implementation batch
- Batch reels can now generate independent titles and opt-in narration using the standard grounded output-language and measured narration-alignment paths. Narration captions are timed from actual generated audio, not distributed across arbitrary intervals. Original audio preservation/duck/mute and disclosure use the same policy as single edits.
- An authorized selected audio asset can be applied to each reel with bounded source range, fades and speech-responsive ducking. Recheck ownership, processing status and source bounds before the atomic batch state write. Short tracks reject before per-reel generation; no automatic music search or licensing promise.
- Six-language conversational creator includes audio file selection; explicit no-music instruction clears the selected asset. No new paid calls made during regression tests. Voiceover remains opt-in; provider, alignment, real audio quality, native-device validation and retry cost measurements are still required.
- Intermediate checkpoint 03bd80f: 525 backend tests and three browser tests passed; frontend and release checks also green. Later combined changes require separate verification.

## Thirty-eighth implementation batch
- Select one to three ready, distinct reference videos in the conversational creator. Explicit permission covers the pending uploads; legacy single-reference API remains supported. Verify ownership of every selected reference before analysis.
- Blend median shot pace with equal weight per reference and shared generic aesthetic enums. Conflicting categorical descriptors fall back to neutral/unknown; explicit color opt-in still required. No copying of reference content or exact effect reconstruction. Tests cover schema limits, conflict handling, order independence and ownership preflight.
- Full regression and physical device checks remain necessary; no claim of exact cinematic style matching or live-model quality.


## Batches 39–47: bounded feature completion and regression qualification

- Reviewed whole-reel AI voiceover additions, with source-evidence grounding, atomic disclosure and measured narration subtitles.
- Action-only selection uses bounded dense sampled vision evidence and rejects uncertain, missing or negative observations. This is not continuous action verification.
- Long-caption repair uses original measured word spans only; no guessed subtitle timings.
- Compatible HLG/PQ delivery, tagged SDR conversion, mixed-space normalization and explicit Dolby Vision base-layer warnings. Dynamic Dolby Vision metadata is not reproduced.
- Local 8 fps optical flow for single-subject reframing, with bounded keyframes, occlusion checks and fallback. It is not identity recognition.
- Selected authorized music can shift its source offset by at most one second for measured onset alignment. No claim that every primary cut matches a beat; no automatic music licensing.
- Experimental voice/accompaniment separation is disabled by default. Requires a vetted local Demucs runtime and model repository visible to both API and render worker. Tests simulate the separator contract; no runtime/model weights or real vocal quality have been qualified. Do not enable on a beta server before provisioning and timing/resource testing.
- Opt-in reference opening/closing fade detection, supported visual-only fades, explicit compliance checks and a synthetic FFmpeg fixture. Arbitrary reference effects are not reconstructed.
- Batch repurposing supports measured original-language individual word captions (including matching-language generated narration), rejects fabricated translated word timing and avoids same-language translation. Independent instruction checks reject unverified word timing, overlaps and incorrect granularity.
- Last fully verified implementation checkpoint: 3961146 (565 backend tests, 55 warnings; backend, frontend, browser E2E and release CI all green). Later combined changes need separate regression results; do not describe queued CI as passed.
- Updated the 130-row acceptance audit: 35 code-supported, 49 model/device-dependent, 39 safe boundary/clarification, 7 unresolved original expectations. These are code-review categories, not live-model success rates. No live provider use or physical iPhone validation was performed.

The seven unresolved expectations include exact Dolby Vision dynamic metadata, exact mixed SDR/HDR appearance, perfect voice isolation, perfectly timed beat edits with automatic licensed music, arbitrary reference effect reconstruction, production purchase entitlements, and truly unlimited revisions. Production paid exports remain disabled; private beta behavior and budget guards must not be bypassed.


## Batches 48–49: consistency and explicit beat-cut retiming
- Full-source preservation now permits a ready, owned project audio track with enough remaining duration for the complete original footage. Video source ranges and caption timing remain unchanged. Optional measured music phase alignment and existing ducking apply without retiming the footage.
- Granular AI-plan approval now requires matching narration and synthetic disclosure, including full-plan approval. Removing narration while source speech would remain attenuated is rejected. An older test fixture lacked the mandatory disclosure; it was updated to represent a valid proposal and retains negative dependency tests.
- Explicitly authorized muted, visual-only single montages may retime existing primary cuts by at most 150 ms and each clip speed to 0.95–1.05x. The bounded optimizer preserves all source ranges, total duration and cut count, uses measured onsets and only changes timing if the number of tightly matched cuts improves. It refuses speech, captions, overlays, existing transitions, existing speed edits, non-contiguous timelines and preservation/action-only constraints. Automatic licensing and universal beat alignment remain unsupported.
- Last fully green checkpoint before these changes: 1da2a4a, 572 backend tests (55 warnings), three browser smoke tests, all four CI workflows passed. Batch 48 intermediate run had 578 passing and one failing legacy test fixture; correction committed. Combined verification of batch 49 and the correction remains pending at time of writing. No provider credits or physical iPhone tests used.


## Batches 50–51: independent accuracy and creator-visible limitations
- Fixed the actual-duration reporting variable being overwritten by local retime/fade durations.
- Compare the no-omissions plan against a separately assembled manifest of original assets and measured durations. Check order, contiguous timeline, source start, full source duration, playback speed, duplicate sources and unwanted fades/overlays.
- Persist full initial-plan compliance notes on the affected sequence only. Partial plan review clears old notes instead of attaching inaccurate findings. Batch repurposing already stores a separate report per reel.
- Creator UI presents historical initial-edit warnings in all six languages for duration variance, missing subtitles, unavailable beat alignment, unavailable cut retiming and missing reference fades. These are not current render QA findings or claims of live model correctness.
- Batch 49 checkpoint c9e329e: all four CI workflows green, 588 backend tests. Batch 50 backend checkpoint 38cac04: 591 tests passed (55 warnings); combined frontend/browser/release checks for the later batches still pending.
- Seven original exact/commercial audit gaps remain. Payment and unlimited usage policies are deferred for private beta; no entitlement or spending guard removed. Real audio/model/HDR/device quality requires qualification, not additional claims based on mocked fixtures.


## Further private-beta hardening (26 December)
- Last completely green checkpoint fd93417: 607 backend tests (55 warnings) and all four CI workflows. New decoded-colour test initially failed because the generated fixture carried matrix/range but omitted transfer/primaries despite encoder flags. A local FFmpeg reproduction confirmed the tags were present only after applying setparams at frame level. Fixture corrected at 8620f8c; retain full metadata eligibility, actual drift assertion and deliberate grade exclusion. Latest combined CI not yet confirmed.
- Added bounded decoded sample QA, normalized HDR-derived JPEG and proxy evidence, complete delivery tag validation, one-to-one beat matching, measured internal paired dip transitions, voice stem guards and optional trusted model setup. Perfect Dolby Vision metadata, arbitrary effect replication, automatic music licensing and unlimited expensive processing remain unsupported.
- Cache compatible owned-reference transition measurements by immutable storage identity and analysis version; invalidate older style caches after HDR analysis changes.
- Reuse identical pending edit proposals and fence same-version identical concurrent preparations via token-scoped database leases. Stale timeline results reject before proposal publication.
- Show all QA findings (errors first) and localized colour warnings in six UI languages.
- No paid provider call, native device test, model weight installation, production deployment or payment change in this round.
