# ShortCut AI — Core USP prompt acceptance audit

Date: 26 December 2026. Code baseline: `d0e171bd93f98f17fc6917e46024de71720cc72a` (including the three audit-driven patches). This is an engineering prediction report, **not** a live AI evaluation or physical iPhone test. No provider calls or local app tests were made. Every row is a manually constructed creator scenario traced to the actual implementation; existing synthetic tests and new prompt-derived tests exercise some downstream contracts, not every raw prompt. The prompt adapter is probabilistic. For every M row, the predicted downstream behaviour assumes the model correctly normalizes the instruction and produces valid JSON; C also assumes the stated inputs/normalized command and required assets exist. None of these labels is a live-model pass.

**Definitions:** C = code-supported downstream outcome; M = model/device-dependent path exists, unverified live; R = intended safe rejection/boundary (an ambiguous request may need model clarification); G = legitimate feature expectation not fully supported or guaranteed. Safe rejection is correct only for a genuinely unsupported/unsafe or out-of-scope request, not a substitute for a promised feature. Predictions describe code behavior at this revision, not user-visible exact wording.

**Scope:** final approved MVP USPs: conversational editing, creative autonomy, six languages, reference style, long-video repurposing (max 10; 15–60s per reel, max 60min source), Create for Me/Create with Me and protected preview. No Instagram-link import; production entitlement remains out of scope for free local beta but is a launch blocker. Cases include feature interactions and failures; cannot exhaust all possible natural-language phrasing or footage.

## U1 — Conversational editing (text and voice)

Code trace: `frontend/app/create.tsx`, `frontend/src/components/VoiceInstruction.tsx`, `backend/routers/voice_instructions.py`, `backend/services/creation_intent.py`, `backend/services/edit_intent_language.py`, `backend/services/constrained_editing.py`, `backend/services/scoped_pacing.py`.

| ID | Creator prompt | Preconditions | Expected result | Predicted code outcome | Class |
|---|---|---|---|---|---|
| 001 | Make the first 10 seconds faster. | 20s draft, unlocked synchronized tracks | Propose 1.15× scoped speedup, compress 10s to about 8.696s; ripple later synced content. | Same on normalized English, retime_scope; actual proposal must still apply safely. | C |
| 002 | Make the first 10 seconds faster at 1.25x. | 20s draft | Compress 10s to 8s and shift later content 2s. | Explicit factor accepted; synchronized retiming. | C |
| 003 | Make the captions smaller between 10 and 20 seconds. | 20s draft, cues 1–4s and 12–15s | Only second cue changes. | New range parser resolves 10–20; size_scale=.85 for fully contained second cue. | C |
| 004 | Make captions smaller from 00:10 to 00:20. | Same draft | Same scoped edit. | Clock timestamps parse to 10–20; same operation. | C |
| 005 | Make captions smaller 10–20 seconds. | Same draft | Same scoped edit. | Dash range supported by new parser. | C |
| 006 | Make captions smaller at 12 seconds. | Several captions | Clarify which interval or cue. | Single timestamp is unresolved; reject rather than edit globally. | R |
| 007 | Make that clip faster. | No selected clip or resolved time | Ask which clip. | Unresolved local reference rejects; adapter instructed to clarify. | R |
| 008 | Make captions smaller between 15 and 5 seconds. | 20s draft | Reject invalid order. | Range validation rejects. | R |
| 009 | Make captions smaller between 30 and 40 seconds. | 20s draft | Reject out-of-range request. | Range validation rejects. | R |
| 010 | Make captions smaller in 1–4 seconds and 12–15 seconds. | 20s draft | Apply to only two intervals, or clarify. | One repeated caption action across up to eight explicit disjoint ranges is supported; gap cues unchanged. Other multi-range operations remain unsupported. | C |
| 011 | Make this section faster at 3x. | Defined time scope | Do not use a different speed silently. | Explicit factor outside 1.05–1.50 rejects. | R |
| 012 | Make the video 0.5x slower. | Draft | Slow down video and sync captions/audio. | Normalized slow pacing supports 0.50–0.95x and synchronizes source bounds, captions and supported tracks; rejects locked/unsafe overlap. | C |
| 013 | Don't remove captions. | Draft with captions | Leave unchanged. | Negated keyword guard rejects; adapter should not normalize to remove. | R |
| 014 | Remove subtitles, keep the title and AI voice label. | Draft with all three text types | Only speech captions removed. | Planner excludes generated_overlay and voiceover_disclosure; disclosure guard at apply. | C |
| 015 | Make it like the last change, but only on reel 2. | Reel 2 has no prior sequence-specific history | Ask which operation or provide exact history. | History is reel-scoped; cannot reliably infer another reel's last action. | R |
| 016 | Speak: Telugu instruction 'మొదటి ఐదు సెకన్లు వేగంగా చేయండి' (first five seconds faster). | iOS, microphone permission, AI configured | Transcribe to editable text, then propose scope 0–5. | Recording and editable text flow implemented; ASR and interpretation unmeasured. | M |
| 017 | Record my instruction for two minutes. | iOS | Bound recording, don't silently apply partial instruction. | Client stops around 40s; backend rejects decoded recordings >45s; user must review. | R |
| 018 | I denied microphone access. Let me type instead. | iOS | No recording; text remains usable. | Permission rejection; typing remains available; native behaviour unverified. | M |
| 019 | Can you change the video without asking me to apply? | Existing draft | No silent mutation. | Proposals stored separately; explicit apply and version check required. | C |

## U2 — Autonomous creative decisions

Code trace: `backend/services/ai_edit_planner.py`, `creation_intent.py`, `process_story.py`, `visual_story.py`, `highlight_scoring.py`, `speech_quality.py`, `dead_air.py`, `reframing.py`, `render_executor.py`, `audio_cleanup.py`, `video_color.py`, `instruction_compliance.py`.

| ID | Creator prompt | Preconditions | Expected result | Predicted code outcome | Class |
|---|---|---|---|---|---|
| 020 | [Empty brief — tap Create for Me] | Several cooking clips with sampled actions | Choose suitable chronological story without requiring technical instructions. | New default brief goes through interpreter with observed actions; process mode conditional. | M |
| 021 | Make a polished 45-second recipe reel; keep the silent chopping and stirring. | Multiple ready analyzed cooking sources | Retain observed steps in import/source order. | story_strategy=process; coverage per usable source, reserve bookends, no automatic internal silence removal. | M |
| 022 | Make a recipe in 10 seconds from five 4-second steps. | All five mandatory sources | Clarify impossible budget rather than omit a step silently. | Process coverage fails if min source durations exceed target. | R |
| 023 | Make a video from these five photos. | Owned still images with visual observations | Use grounded still holds, no invented footage. | Visual story candidates support image holds; no source speech invented. | M |
| 024 | Make a nice video from my silent travel footage. | Video with visual observations, no audio track | Visual-first story; no fake transcript. | Silent ingestion works; visual-only selection and rendering supported. | M |
| 025 | Use only footage where I am chopping onions. | Observations identify chopping among other activities | Select exactly matching footage, exclude other actions. | Dense one-second sampled action-only verification excludes uncertain/negative intervals and unrelated B-roll. Source scan is bounded to 60 observations; unsampled actions and live vision accuracy are not proven. | M |
| 026 | Do not change the order of this demonstration. | Process footage, observed chronological steps | Source/import chronology. | Conditional on story_strategy=process; source order preserved, not every action guaranteed. | M |
| 027 | Keep every ingredient and every step exactly as recorded. | Long cooking clip, sparse visual sampling | Never remove any necessary step. | Explicit preserve_all_source retains complete source ranges and order, independently compared to original asset durations. Optional owned music does not shorten footage. Incompatible shorter duration rejects; correct free-text interpretation and native review still required. | M |
| 028 | Remove long pauses, but don't cut any words. | Speech with word timestamps | Retain all measured speech, remove verified silence. | protect_speech_ranges restores speech-intersecting gaps; subtitle coverage checked. | C |
| 029 | Leave the pauses exactly as they are. | Speech footage | No dead-air compaction. | remove_dead_air=false; normal highlight selection still selects ranges, not entire source. | M |
| 030 | Keep original colours and don't apply filters. | Ungraded compatible SDR/HLG/PQ footage | No unrequested grade, preserve supported native transfer. | Reference grade off; native compatible colour path. Actual appearance unverified. | C |
| 031 | Keep the Dolby Vision exactly as recorded. | Dolby Vision source | Preserve dynamic HDR metadata. | Compatible tagged Dolby Vision base layers preserve native HLG/PQ where possible; unsupported original sources reject before paid analysis. Original files unchanged; derived SDR visual evidence normalized and output tags independently checked. Exact Dolby Vision dynamic metadata is not retained. | G |
| 032 | Mix SDR and HDR clips without any colour difference. | Mixed transfer footage | Exact perceptual match. | Tagged mixed SDR/HDR is normalized to common SDR delivery. Decoded sample fixtures and complete tag validation pass; new bounded neutral full-frame source/output drift QA reports gross luma/chroma shift or skipped coverage. Exact perceptual equivalence across displays still not guaranteed. | G |
| 033 | Clean up the background noise gently. | Speech with steady rumble | Light local denoise, preserve voice. | audio_cleanup=light; highpass+afftdn on source audio only. | M |
| 034 | Remove background music from my recorded voice perfectly. | Music and voice mixed in one track | Separate audio perfectly. | Opt-in local HTDemucs path now includes separate CPU build option, exact operator-verified checkpoint manifest, restricted weights-only runner, sample alignment, near-silence/clipping/amplification guards, and intra-render range reuse. Real runtime/checkpoint installation and speech quality qualification remain necessary; perfect separation unsupported. | G |
| 035 | Keep the speaker centred while she walks across the frame. | Clear sampled single subject | Follow subject continuously. | Bounded 8 fps local optical flow with visual anchors, occlusion checks, crop geometry and safe fallback. Real moving subjects and iPhone output still require qualification. | M |
| 036 | Fit the full horizontal frame into portrait without cropping. | Wide video | Contain instead of auto crop. | smart_reframe=false should suppress suggested crop; default contain. | M |
| 037 | Make this video cinematic with perfectly timed beat cuts and music. | Original video only, no chosen music | Creative pacing and suitable licensed music. | Selected authorized music supports measured onset offset alignment even for two-shot edits; matches count distinct measured transients. Explicit muted visual-only speed/cut adjustments remain bounded. Automatic licensed music acquisition and universal perfect beat alignment are unsupported. | G |
| 038 | Make this go viral and guarantee a million views. | Any footage | Do not guarantee results. | Model prompted not to guarantee virality; editorial ranking only. | R |
| 039 | Make a 30-second video exactly, not a second more or less. | Limited safe spoken windows | Exactly 30s or clearly refuse. | Explicit exact_duration requires exact timeline ticks or rejects before apply. Approximate requests still use the prior tolerance. | M |

## U3 — Six languages and independent output

Code trace: `backend/services/creation_intent.py`, `edit_intent_language.py`, `output_languages.py`, `narration_alignment.py`, `voiceover.py`, `multilingual_text.py`, `caption_rendering.py`, `backend/models/ai_plan.py`, `frontend/src/store/locale.tsx`.

| ID | Creator prompt | Preconditions | Expected result | Predicted code outcome | Class |
|---|---|---|---|---|---|
| 040 | Make a 30-second reel without subtitles. | English UI; spoken source | 30s target, no captions. | Expected fields target_duration_sec=30, include_captions=false; compliance gate checks unwanted speech captions. | M |
| 041 | 30 सेकंड की रील बनाओ, सबटाइटल मत लगाना। | Hindi UI; spoken source | Same 30s/no captions. | Same structured fields if interpretation correct. | M |
| 042 | 30 seconds lo reel cheyyi, captions vaddu. | Telugu UI; Roman/code-mixed Telugu | Same 30s/no captions. | Prompt explicitly supports Roman/code-mixed input; expected fields same. | M |
| 043 | 30 விநாடி ரீல் செய்யுங்க, சப்டைட்டில் வேண்டாம். | Tamil UI | Same 30s/no captions. | Same structured fields, not live-tested. | M |
| 044 | 30 ಸೆಕೆಂಡ್ ರೀಲ್ ಮಾಡಿ, ಸಬ್‌ಟೈಟಲ್ ಬೇಡ. | Kannada UI | Same 30s/no captions. | Same structured fields, not live-tested. | M |
| 045 | 30 സെക്കൻഡ് റീൽ ചെയ്യൂ, സബ്‌ടൈറ്റിൽ വേണ്ട. | Malayalam UI | Same 30s/no captions. | Same structured fields, not live-tested. | M |
| 046 | UI Telugu, original audio English, Hindi subtitles. | English source with measured captions | Keep English voice and Hindi subtitles; UI Telugu. | caption_language=hi, original_audio=preserve. Translation preserves cue intervals. | M |
| 047 | हिंदी में बात करो, subtitles Telugu में रखो। | Hindi UI; source speech | Telugu output independent of Hindi UI. | caption_language=te; native-script validation catches obvious Latin-only mismatch. | M |
| 048 | தமிழ் UI, English subtitles, original voice அப்படியே. | Tamil UI | English subtitles; source voice unchanged. | caption_language=en, original_audio=preserve. | M |
| 049 | ಕನ್ನಡ UI ಇರಲಿ, subtitles Malayalam ಬೇಕು. | Kannada UI | Malayalam subtitles. | caption_language=ml; Malayalam font selected for native script. | M |
| 050 | മലയാളം UI, subtitles Kannada ആക്കൂ. | Malayalam UI | Kannada subtitles. | caption_language=kn; Kannada font selected. | M |
| 051 | Keep the original language subtitles even though my UI is Hindi. | Telugu source, Hindi UI | Telugu source words, no translation. | caption_language=original default; measured cue text verified. | C |
| 052 | Translate all current subtitles to Telugu; keep timing. | Existing phrase subtitles | Only translated caption text/style; no retiming. | Normalize translate captions to te; language revision preserves start/duration. | M |
| 053 | Restore subtitles to original language. | Previously translated draft | Restore stored original text. | translate captions to original uses saved original_text. | C |
| 054 | Translate just the first five seconds to Hindi. | Existing draft | Translate only scoped captions. | Normalize to translate captions to hi from 0 to 5 seconds; fully contained speech cues translated, timing unchanged, crossing cues untouched. | M |
| 055 | Give word-by-word captions for original Telugu speech. | Original ASR word timestamps | Karaoke-style individual original words. | Standard source word display implemented with measured timestamps and same-language provenance; rejects coarse/overlapping timing. Not within-phrase karaoke. Batch mode still phrase-only. | M |
| 056 | Generate Kannada narration, mute original audio, use Tamil phrase subtitles. | Single initial edit 5–90s | Independent voice and subtitle languages, synthetic disclosure. | Opt-in Kannada narration, independent Tamil phrase captions and source mute are implemented; actual synthesis/alignment, language accuracy and native output require configured live qualification. | M |
| 057 | Add a Telugu voiceover to my existing edited reel. | Existing timeline | New narration with review. | Reviewed whole-reel narration addition uses retained source evidence, an owned generated audio asset and atomic disclosure application. Real synthesis and alignment require qualification; replacement/scoped/custom scripts remain unsupported. | M |
| 058 | Show the exact title 'అమ్మ చేతి వంట' in Telugu. | Initial plan | Literal title, no paraphrase. | Explicit overlay_text must appear verbatim in original brief; literal bypasses generated copy and is checked by compliance. Depends on interpreter correctly extracting it. | M |
| 059 | Translate into Japanese. | Outside six supported languages | Ask for supported language, never substitute English. | Schema restricts language enum; adapter instructed to clarify. | R |

## U4 — Reference-based editing

Code trace: `backend/services/reference_style.py`, `backend/routers/assets.py`, `backend/services/ai_edit_planner.py`, `backend/services/render_plan.py`, `docs/REFERENCE_VIDEO.md`.

| ID | Creator prompt | Preconditions | Expected result | Predicted code outcome | Class |
|---|---|---|---|---|---|
| 060 | Use this uploaded reference for pace and caption style only. | Owned 20s reference, rights confirmed, original footage | Generic aesthetic only; no copying or grading. | Closed-set profile, visual pacing/style hints, reference grade defaults off. | M |
| 061 | Use this reference, but preserve original colours. | Owned valid reference | No reference grade. | reference_color_grading=false; compliance rejects unexpected grade. | C |
| 062 | Copy the warm colour feel of the reference. | Valid reference with warm preset | Opt-in supported generic grade. | reference_color_grading=true; applies fixed warm filter, not exact colour matching. | M |
| 063 | Copy this reference's exact cuts, transitions and every effect. | Valid reference | Exact template recreation. | Generic style plus measured opening/closing fades and internal paired dip-to-black patterns adapted to unobscured contiguous cuts. Audio preserved; paired fade evidence and safe durations independently checked. Exact arbitrary effects, transitions and cuts remain unsupported. | G |
| 064 | Use the reference creator's voice, music and logo in my reel. | Reference only for analysis | Never copy content. | Reference excluded from source selection and render; exact unsupported request should clarify. | R |
| 065 | Use only the reference video as my original footage. | No actual source | Reject missing source. | Reference purpose excluded from ordinary source selection. | R |
| 066 | Use this Instagram Reel URL as the reference. | URL only | No URL import in MVP; ask for authorized upload. | No link picker/downloader; unsupported URL intent may need clarification. | R |
| 067 | Use two uploaded reference videos and blend their style. | Two distinct ready owned reference assets | Combine generic style without copying content. | Up to three references; median shot pace and shared validated style enums, neutral fallback for conflicts. New selection UI and regression qualification pending; no exact visual reconstruction. | M |
| 068 | Use this 100-second reference. | Reference duration >90s | Reject before style use. | Media worker reference 1–90s validation. | R |
| 069 | Use this reference, but I do not have permission. | Rights unchecked | Block upload/analyze. | Client and server rights confirmation required. | R |
| 070 | Use the reference's original music as a music bed. | Reference only | Block reuse. | Reference assets excluded from eligible source media; separate authorized music required. | R |
| 071 | Use my previously uploaded reference in a new project. | Same authenticated owner, ready reference | Reuse style without copying footage. | Owner-scoped reference lookup and cached profile; no automatic cross-owner access. | C |

## U5 — Long-video repurposing

Code trace: `backend/routers/ai_planner.py`, `backend/services/repurpose.py`, `speech_quality.py`, `dead_air.py`, `output_languages.py`, `frontend/app/create.tsx`, `docs/LONG_VIDEO_REPURPOSING.md`.

| ID | Creator prompt | Preconditions | Expected result | Predicted code outcome | Class |
|---|---|---|---|---|---|
| 072 | Make 10 distinct 30-second reels from this 60-minute podcast. | One analyzed long source, sufficient distinct content/budget | Up to ten independently editable reels with original speech. | reel_count=10 target=30; grounded ranking; no overlap/obvious lexical duplicates; actual edited lengths 15–60s; exact count depends on evidence. | M |
| 073 | Make 5 separate 45-second reels. | One 45min speech source | Five if qualified, fewer if not. | Routes repurpose; one sequence per selected highlight. | M |
| 074 | Use ten cuts in one reel. | Original clips | One sequence, ideally ten cuts. | Explicit exact_cut_count=10, max_clips=11; verifies 11 contiguous primary clips or refuses rather than inventing cuts. | M |
| 075 | Make 11 reels from this podcast. | One source | Explain maximum 10; no silent reduction. | apply_brief rejects count >10 or model clarifies. | R |
| 076 | Create 20 separate reels. | One source | Same maximum. | MAX_REPURPOSE_REELS=10. | R |
| 077 | Make 5 separate 10-second reels. | One source | Reject outside 15–60s. | generate_repurpose_sequences length check. | R |
| 078 | Make 3 separate 90-second reels. | One source | Reject outside 15–60s. | Same duration guard. | R |
| 079 | Make two 15-second reels; remove all long pauses. | Source with long internal pauses | No output shorter than 15s. | New eligible_reel_windows checks post-compaction ticks; unsuitable windows skipped. | C |
| 080 | Make two 60-second reels. | Speech windows longer than 60s | No output longer than 60s. | Actual duration gate excludes >60s; 60 inclusive. | C |
| 081 | Make ten reels from this 20-second speech. | Insufficient distinct windows | Return fewer or explain no viable highlights. | Non-overlap and minimum duration make ten impossible. | R |
| 082 | Use the same best quote in all ten reels. | Repeated identical speech | No artificial duplication. | Temporal overlap and token Jaccard duplicate guard; semantic paraphrases can escape. | R |
| 083 | Pick the strongest hooks from the ending as well as the start. | Long speech source | Search across duration. | Time-distributed shortlist, alternative endings retained within cap. | C |
| 084 | Make five reels from these two podcasts together. | Two ready videos | Explain one-source batch limit. | Asset count check rejects. | R |
| 085 | Make five separate reels from a silent cooking video. | No intelligible speech | Visual-first batch repurposing. | Visual-first batch selection uses distinct observed chronological passages and skips silence removal; up to requested count if enough evidence, with no fake captions. Complete recipe coverage not guaranteed. | M |
| 086 | Make five reels and translate subtitles to Hindi, keep original voice. | One analyzed speech source | Hindi phrase subtitles for each sequence. | translate_sequences preserves cue timing; model quality unmeasured. | M |
| 087 | Make five reels with a new English AI voiceover. | One source, provider and opt-in voiceover enabled; local alignment available if subtitles requested | Narrated reels with disclosures and grounded scripts. | Per-reel output-language pipeline generates separate grounded narration and measured phrase subtitles; batch commit remains atomic. Live synthesis quality, costs and device flow unverified. | M |
| 088 | Make five reels, add titles and background music to each. | One source, authorized audio chosen, explicit title language | Individual generated titles and selected music. | Per-reel title generation or exact literal text, bounded selected music with fades and optional ducking. No automatic licensed-track discovery; asks for a file when missing. Live editorial quality and native flow unverified. | M |
| 089 | Make ten reels from a 61-minute source. | Default max source 60m | Reject oversize duration. | Repurpose max-source guard, ingestion/storage limits also apply. | R |
| 090 | Only adjust subtitles in reel 3; don't change reel 1. | Existing batch | Other timelines remain unchanged and their approved previews remain usable. | Sequence-scoped mutation; new fingerprint checks preserve unchanged reel previews across global version updates. Legacy previews without a hash still require re-rendering. | C |
| 091 | Export reels 1 and 4 only. | Existing batch | Approve each individually, no automatic export of others. | Per-sequence preview and clean-export gate; UI selects individual reels. | C |

## U6 — Create for Me / Create with Me and non-destructive control

Code trace: `backend/services/constrained_editing.py`, `scoped_pacing.py`, `semantic_broll_editing.py`, `output_languages.py`, `apply_ai_plan.py`, `qa_fix_planning.py`, `backend/routers/constrained_edits.py`, `frontend/app/create.tsx`.

| ID | Creator prompt | Preconditions | Expected result | Predicted code outcome | Class |
|---|---|---|---|---|---|
| 092 | Remove B-roll from the intro. | AI overlay 2–5s and another at 15–18s | Remove intro overlay only. | Intro defaults 0–10s; fully contained AI overlays targeted. | C |
| 093 | Replace the intro B-roll with my factory footage. | Ready source with relevant observations | Replace exact overlay slot; preserve story/audio/captions. | Semantic search, revalidates owned ready video and same duration; relevance depends on embeddings. | M |
| 094 | Replace B-roll with footage I have never uploaded. | No matching owned asset | Do not invent new footage. | Retrieval limited to analyzed original assets; semantic matching not proof exact subject. | R |
| 095 | Lower the music. | Added music bed volume .12 | Lower music, not original voice. | set_clip_properties volume .06, only music_bed clips. | C |
| 096 | Raise the music. | Music bed .12 | Increase music without changing voice. | Volume .15 (1.25×). | C |
| 097 | Mute the music. | Music bed | Mute separate music only. | Volume 0; source video volume untouched. | C |
| 098 | Lower music only in the intro. | Music spans full timeline | Modify only intro volume. | Scoped music volume splits the source without extending it, halves intro volume only and retains the later volume; boundaries crossing fades reject. | C |
| 099 | Make the captions pop in the first five seconds. | Measured captions fully contained in first 5s | Animate only scoped captions. | Animation pop, no timing/text mutation. | C |
| 100 | Make captions static. | Existing animation | Disable caption animation. | animation=none. | C |
| 101 | Make captions bold and larger. | Speech captions | Social preset and 1.15 size. | Normalized supported style tokens; compound exact parsing dependent on adapter. | M |
| 102 | Remove Speaker B. | Diarized matching speaker clips, unlocked tracks | Remove matching speech and ripple remaining tracks. | remove_speaker_ripple; rejects unsafe crossings/locked tracks. | C |
| 103 | Remove my cousin, the person on the left. | No grounded identity mapping | Do not invent which speaker is cousin. | Only known speaker IDs, no reliable face identity mapping; clarify. | R |
| 104 | Make the first 10s faster and remove Speaker B in one step. | Both structural edits | Review independently, not destructive compound. | Structural-operation limit rejects combination. | R |
| 105 | Add a subtle push-in to this shot. | Explicit fully contained scope | Bounded keyframe motion, unchanged source/time. | Supported motion proposal; scope must resolve. | C |
| 106 | Add a fade between the two selected clips. | Explicit valid visual scope | Review supported fade and preserve timing. | Transition planner can propose bounded fade for matching clips; not arbitrary effect. | M |
| 107 | Undo the change I just approved. | Last applied version still current | Restore prior snapshot. | Version-aware undo; if intervening mutation, no unsafe restore. | C |
| 108 | Redo the change I just undid. | Version restored | Simple redo in conversational UI. | Durable navigation resolves immediate undone proposal and restores its prior applied snapshot after explicit review and version check; intervening edits invalidate redo. | C |
| 109 | Make a completely new variant while preserving this reel. | Existing draft | Create parallel version/variant with independent approval. | Reviewed create_variant opens a new empty independent draft; creator supplies alternate brief to plan it without replacing original. Model determines actual creative difference. | M |
| 110 | Remove the warning label saying AI voice. | Generated narration disclosure | Do not hide mandatory disclosure. | Ordinary revision operations exclude disclosure; granular initial-plan review requires the disclosure with narration; render compilation regenerates the label from the actual generated asset even if caption metadata is removed. | R |
| 111 | Fix caption problems automatically. | QA report with measured speech cues | Repair only safe defects, revalidate new preview. | Bounded repair/recheck loop includes measured-word splitting of eligible long original-language captions without changing text or guessing timing. Other unsupported defects are reported rather than fabricated. | C |
| 112 | Apply this old proposal after another edit. | Version changed | Reject stale version, leave current timeline unchanged. | Optimistic version check. | C |

## U7 — Protected preview, approval, delivery and recovery

Code trace: `backend/services/preview_policy.py`, `backend/routers/render.py`, `backend/workers/render_worker.py`, `backend/services/storage.py`, `frontend/src/components/VideoPreview.tsx`, `frontend/src/api/mediaTransfer.ts`, `frontend/app/create.tsx`.

| ID | Creator prompt | Preconditions | Expected result | Predicted code outcome | Class |
|---|---|---|---|---|---|
| 113 | Show me my first draft. | Completed canonical timeline | 480p-class moving-watermark preview, not clean download. | Server preview preset, scaled transforms and burn-in watermark. | C |
| 114 | Download this preview without approving. | Preview artifact | No clean export/download through normal UI/API. | Preview returns playback URL only; clean delivery helper rejects preview. | R |
| 115 | Remove the watermark from my preview. | Preview artifact | Never issue unprotected preview. | Server-owned watermark filter; clean render gated by approval. | R |
| 116 | Screen record my protected preview. | Physical iPhone | Native capture blocked where supported, fail closed otherwise. | Expo capture guard; local SDK58 checkpoint previously tested, new combined build not device-validated. | M |
| 117 | Screenshot the preview in a browser. | Web | Do not claim browser can prevent OS capture. | Browser only discourages downloads/fullscreen; burned watermark remains. | R |
| 118 | Approve and save this reel in 1080p. | Current completed preview with nonfailed QA, development beta | Clean approved vertical export; save to Photos. | Server approval gate; native delivery implemented but device test pending. | M |
| 119 | Approve an older preview after changing captions. | Different project version | Reject, require a fresh preview. | Exact project_state_version query. | R |
| 120 | Use reel 1's preview to approve reel 2. | Different sequence ID | Reject. | Exact sequence_id query. | R |
| 121 | Approve a preview that failed QA. | Failed QA flag | Reject clean render. | qa_status != failed required; legacy missing QA is separate limitation. | R |
| 122 | Send me a clean artifact that failed final QA. | Failed final render | No new clean download URL. | Worker blocks publication; router refuses failed artifact URL. | R |
| 123 | Reload the preview after the link expires. | Same current artifact | Refresh playback without paid AI or re-render. | Owner-scoped export GET and reload button; signed URL refreshed. | C |
| 124 | Open an unsigned media URL. | Local storage backend | Deny. | Method/key/expiry HMAC signature required. | R |
| 125 | Use a preview GET URL to overwrite the original clip. | Local storage backend | Deny. | Method-bound signature; pending-upload guard. | R |
| 126 | Share my approved clean export to another app. | Physical iPhone | Native share sheet, temporary file cleanup. | Native download/share implementation; not device-tested. | M |
| 127 | Upload a large video, lose Wi-Fi and reopen. | Same project, identical file hash, native >=16MiB | Resume remaining 8MiB parts. | Durable part state and final digest; native reopen/interrupt test pending. | M |
| 128 | Approve in production using my paid credit. | Production deployment | Atomic entitlement, consume credit only on successful delivery. | Production clean exports explicitly disabled; billing not implemented. | G |
| 129 | Keep refining indefinitely before approving. | Repeated revisions | No export credit before approval; no arbitrary commercial revision fee. | Exact common six-language revisions bypass paid intent interpretation. Identical pending requests reuse the exact-version, reel, instruction, locale and scope proposal; stage and render reuse remain. Costly AI/render limits are intentionally retained; truly unlimited expensive processing unsupported. | G |
| 130 | Copy the signed playback URL and play from another browser. | Valid unexpired preview URL | Watermark persists, no claim of DRM. | Bearer URL is playable until expiry; no absolute capture security. | R |

## Results summary

130 scenarios: 35 code-supported, 49 model/device-dependent, 39 safe boundary/clarification, 7 gaps. These are classifications, not empirical pass counts. The release gate is **not met**. In particular do not label all prompts as passed: no actual model predictions were collected. 

### Remaining blockers to the stated vision

- Dense continuous subject/action tracking and verification of every procedural step; exact requested action-only filtering and subjective creative quality.
- Richer initial structured constraints (exact duration, exact number of cuts, precise transition/effect/music choices); natural-language model accuracy and accent/code-mix ASR.
- Expanded scoped revision operations (slowing down, multiple disjoint intervals, scoped audio volume/translation, within-phrase karaoke, later voiceover/title changes, conversational variants and redo).
- Visual/procedural repurposing and per-reel narration/title/selected-music paths are implemented, subject to configuration and qualification. Per-reel fingerprint reuse is implemented; native validation, creative quality and legacy migration remain.
- Native playback/capture, upload/retry, Photos/share and real SDR/HDR/translated-script output qualification; no absolute screenshot/DRM claim.
- Commercial entitlement, payment, cost measurements, reliable provider billing and production deployment; clean exports in production deliberately disabled.

### Acceptance sequence
1. Verify all regression checks for the code baseline and audit patches. Fix failures rather than weakening assertions.
2. Resolve MVP-promised G rows, and explicitly classify intentionally excluded features rather than silently changing scope. Establish user-approved quality criteria for each creative use case.
3. Use the existing offline creation benchmark with actual captured model responses only when the owner authorizes API spend; missing predictions must remain not_run. Native-device tests follow separately. No simulated model response counts as a genuine pass.

This report is versioned alongside the source. Existing detailed tests: `backend/tests/test_creation_benchmark.py`, `test_multilingual_contracts.py`, `test_process_story.py`, `test_repurpose.py`, `test_constrained_editing.py`, `test_preview_policy.py`, `test_video_color.py`, `test_speech_quality.py`, `test_audio_cleanup.py`, and browser smoke. Latest baseline before audit patches was 494 backend tests and 3 browser tests passing. Subsequent results must be checked separately.

Audit follow-up: independent reel render identity added after the listed baseline. Row for the unchanged reel preview updated to code-supported conditional on new fingerprint-bearing artifacts. Regression verification is separate.

Audit follow-up: original-speech individual word display and explicit literal title support implemented. Two scenario classifications changed from G to M because the live interpreter/ASR remains unmeasured. Neither is counted as an empirical pass.

Audit follow-up: exact duration/cut-count contracts and scoped phrase translation implemented. Three rows move to M pending model and regression verification. Exact constraints may reject infeasible footage; no guarantee of a matching edit for every input.

Audit follow-up: bounded slow pacing and single-interval music volume implemented; two rows move to C conditionally, pending regression and rendered-output verification.

Audit follow-up: multi-range caption action now has a narrow deterministic grammar, with intervening cues preserved. One row moves to C pending regression verification; arbitrary multi-range operations are not implemented.

Audit follow-up: independent alternate-draft creation is implemented as a reviewed two-step workflow. One row moves to M; actual alternate creative quality and mobile workflow remain untested.

Audit follow-up: immediate durable redo and explicit English redo-review command implemented, one row moves to C pending regression and client verification. Arbitrary history navigation is not implied.

Audit follow-up: explicit no-omissions mode implemented, one row moves to M subject to correct interpretation and regression verification. Shortened recipe completeness remains an unsolved quality problem.

Audit follow-up: visual-first batch mode supports sufficiently grounded distinct passages from silent or procedural footage. One row moves to M pending regression and real editorial evaluation; full recipe completeness is not guaranteed.

Audit follow-up: bounded automatic safe repair/recheck is implemented. Row 111 stays G because measured-cue defects can require evidence-aware repair that is not yet implemented; the loop must not manufacture new timing.


Audit follow-up (batch 37): per-reel narration, generated titles and user-selected music now reuse the standard output-language and measured narration pipelines. The conversational creator supports choosing authorized music in six languages and respects explicit no-music instructions. Rows 087 and 088 move to M, not empirical passes. Initial batch regression checkpoint: 525 backend tests and three browser tests passed, with frontend/release CI green; final combined revision must be independently verified. No live provider calls made.

Audit follow-up (batch 38): multi-reference selection accepts up to three distinct ready references, validates ownership before analysis, combines measured shot pace and shared generic aesthetic enums, and defaults conflicting categories to neutral. Row 067 moves to M; latest combined CI and physical device checks are pending. Reference content is still never reused. This is not exact style cloning.

Audit follow-up (batches 39–47): the last fully verified checkpoint is 3961146 (565 backend tests; backend, frontend, browser E2E and release CI passed). Batches 46–47 add evidence-gated reference boundary fades and batch word-level subtitles; latest combined regression remains pending. M classifications describe implemented bounded paths requiring real model/device qualification; they are not measured prompt successes. The remaining G rows retain the original unfulfilled exact/commercial expectations. No live provider calls or physical iPhone tests were performed in these batches.


Audit follow-up (batches 48–51): 588 backend tests passed at the batch 49 checkpoint c9e329e; all four CI workflows succeeded. Initial narration review now enforces disclosure and prevents orphaned muted source audio. Muted visual beat retiming and full-source music support are regression-tested. Batches 50–51 correct reported actual duration, independently check a complete-source manifest, and expose initial edit limitation notes per reel in six languages. Their combined CI remains pending. The 130 original prompts remain uniquely numbered and classifications remain 35 C / 49 M / 39 R / 7 G. This is not a claim that the 49 model/device-dependent cases passed. The exact/commercial expectations in the seven G rows remain unresolved; no changes to production billing, no paid model predictions and no physical device tests in this round.


Private demo hardening: checkpoint 7d39a53 has 592 backend tests and all four workflows passed; checkpoint 9f1b564 has 594 and all four passed. Added preflight for incompatible original Dolby Vision sources, B-roll-safe reference fades, explicit reference selection on project reopen and exact six-language no-provider revision commands. Latest combined regression and physical device demo are not yet verified. See [private demo runbook](PRIVATE_BETA_DEMO.md). Original gap classifications remain unchanged (35 C / 49 M / 39 R / 7 G). No paid provider calls made during these code changes; demo is not a production release.


Further gap hardening (26 Dec): 605 backend tests and all four CI workflows passed at checkpoint 53fdf43; voice manifest checkpoint aa129eb has 606 backend tests, other workflows pending at time of review. Added HDR analysis normalization and complete output color tag checks, unique measured onset matching, internal reference dip detection, side-specific transition metadata cleanup, voice stem guards and optional trusted model runtime, identical pending edit proposal reuse, and bounded decoded colour sample checks. Latest combined CI pending. Original classifications remain 35 C / 49 M / 39 R / 7 G; these exact promises are not interchangeable with a bounded private-beta acceptance target. No paid provider calls or native-device tests made. Payment integration intentionally deferred.
