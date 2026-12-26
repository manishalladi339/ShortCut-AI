"""Schemas for auditable AI edit-plan proposals."""
from __future__ import annotations
from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, Field, model_validator


MAX_REPURPOSE_REELS = 10


OutputLanguage = Literal["en", "hi", "te", "ta", "kn", "ml"]
CaptionLanguage = Literal["original", "en", "hi", "te", "ta", "kn", "ml"]


class OutputLanguagePreferences(BaseModel):
    """Video content languages are deliberately independent of the UI locale."""
    caption_language: CaptionLanguage = "original"
    caption_source: Literal["auto", "source", "narration"] = "auto"
    caption_granularity: Literal["phrase", "word"] = "phrase"
    overlay_language: OutputLanguage | None = None
    overlay_request: str | None = Field(default=None, max_length=500)
    overlay_text: str | None = Field(default=None, min_length=1, max_length=500)
    voiceover_language: OutputLanguage | None = None
    voiceover_tone: Literal["natural", "energetic", "calm", "professional"] = "natural"
    original_audio: Literal["preserve", "duck", "mute"] = "preserve"

    @model_validator(mode="after")
    def literal_overlay_requires_request(self):
        if self.overlay_text is not None and (not self.overlay_request or not self.overlay_text.strip()):
            raise ValueError("Exact overlay text requires a nonempty overlay request")
        return self


class HighlightCandidate(BaseModel):
    asset_id: str
    intelligence_id: str
    unit_index: int = Field(ge=0)
    source_kind: Literal["transcript", "visual"] = "transcript"
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    text: str
    heuristic_score: float = Field(ge=0, le=1)
    relevance_score: float = Field(ge=-1, le=1)
    final_score: float = Field(ge=0, le=1)
    reasons: list[str] = Field(default_factory=list)
    narrative_role: str | None = None
    speakers: list[str] = Field(default_factory=list)
    primary_speaker: str | None = None
    source_segments: list[dict[str, float]] = Field(default_factory=list)
    dead_air_removed_sec: float = Field(default=0.0, ge=0.0)
    planned_duration_sec: float | None = Field(default=None, ge=0.0)
    visual_context: dict[str, Any] | None = None
    reframe_suggestion: dict[str, Any] | None = None


class BrollRecommendation(BaseModel):
    for_asset_id: str
    for_unit_index: int = Field(ge=0)
    timeline_start: int = Field(ge=0)
    duration: int = Field(gt=0)
    candidates: list[dict[str, Any]] = Field(default_factory=list)
    rhythm_event: dict[str, Any] | None = None


class ProposedEditOperation(BaseModel):
    id: str | None = None
    operation: str
    payload: dict[str, Any]
    reason: str


class StoryBeat(BaseModel):
    id: str
    role: str
    title: str
    purpose: str
    target_duration_sec: float = Field(gt=0)
    evidence_keys: list[str] = Field(default_factory=list)
    topic_ids: list[str] = Field(default_factory=list)


class AIEditPlanOut(BaseModel):
    id: str
    project_id: str
    user_id: str
    project_state_version: int = Field(ge=1)
    status: str
    objective: str
    target_duration_sec: float = Field(gt=0)
    candidates: list[HighlightCandidate] = Field(default_factory=list)
    operations: list[ProposedEditOperation] = Field(default_factory=list)
    broll_recommendations: list[BrollRecommendation] = Field(default_factory=list)
    project_intelligence_id: str | None = None
    project_intelligence_summary: str = ""
    project_topics: list[dict[str, Any]] = Field(default_factory=list)
    story_beats: list[StoryBeat] = Field(default_factory=list)
    creator_memory_id: str | None = None
    creator_memory_summary: str = ""
    creator_memory_preferences: dict[str, Any] = Field(default_factory=dict)
    creator_memory_confidence: dict[str, float] = Field(default_factory=dict)
    creator_memory_evidence_count: int = Field(default=0, ge=0)
    audience_profile: dict[str, Any] = Field(default_factory=dict)
    reference_style: dict[str, Any] = Field(default_factory=dict)
    output_languages: OutputLanguagePreferences = Field(default_factory=OutputLanguagePreferences)
    output_copy: dict[str, Any] = Field(default_factory=dict)
    narrative_summary: str = ""
    caption_suggestion: str = ""
    cta_suggestion: str = ""
    narrative_provider: str | None = None
    narrative_model: str | None = None
    evaluation: dict[str, Any] = Field(default_factory=dict)
    director_mode: Literal["standard", "multi_asset"] = "standard"
    director_brief: dict[str, Any] = Field(default_factory=dict)
    source_mix: list[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    applied_project_state_version: int | None = None
    feedback_outcome: str | None = None
    applied_operation_ids: list[str] = Field(default_factory=list)
    skipped_operation_ids: list[str] = Field(default_factory=list)


class ApplyAIEditPlanRequest(BaseModel):
    expected_version: int = Field(ge=1)
    replace_existing_video_clips: bool = False
    operation_ids: list[str] | None = Field(
        default=None,
        min_length=1,
        max_length=200,
    )


class CreateAIEditPlanRequest(BaseModel):
    objective: str | None = Field(default=None, max_length=2000)
    reference_asset_id: str | None = Field(default=None, max_length=120)
    reference_asset_ids: list[str] = Field(default_factory=list, max_length=3)
    reference_color_grading: bool = False
    reference_transitions: bool = False
    audio_cleanup: Literal["off", "light", "strong", "isolate_voice"] = "off"
    story_strategy: Literal["auto", "speech", "process"] = "auto"
    reel_count: int = Field(default=1, ge=1, le=MAX_REPURPOSE_REELS)
    locale: Literal["en", "hi", "te", "ta", "kn", "ml"] | None = None
    output_languages: OutputLanguagePreferences = Field(default_factory=OutputLanguagePreferences)
    target_audience: str | None = Field(default=None, max_length=500)
    director_mode: Literal["standard", "multi_asset"] = "standard"
    target_duration_sec: float = Field(default=45.0, ge=5.0, le=900.0)
    exact_duration: bool = False
    duration_explicit: bool = False
    preserve_all_source: bool = False
    required_visual_action: str | None = Field(default=None, min_length=2, max_length=200)
    exact_cut_count: int | None = Field(default=None, ge=0, le=79)
    max_clips: int = Field(default=8, ge=1, le=80)
    min_source_assets: int = Field(default=3, ge=1, le=12)
    max_source_share: float = Field(default=0.55, ge=0.20, le=1.0)
    min_clip_sec: float = Field(default=2.0, ge=0.5, le=30.0)
    max_clip_sec: float = Field(default=20.0, ge=1.0, le=60.0)
    include_captions: bool = True
    include_speakers: list[str] = Field(default_factory=list, max_length=10)
    exclude_speakers: list[str] = Field(default_factory=list, max_length=10)
    max_same_speaker_run: int = Field(default=2, ge=1, le=5)
    remove_dead_air: bool = True
    dead_air_min_sec: float = Field(default=0.9, ge=0.5, le=5.0)
    rhythm_snap_broll: bool = True
    rhythm_snap_window_sec: float = Field(default=0.35, ge=0.0, le=1.0)
    broll_fade: bool = True
    broll_fade_sec: float = Field(default=0.18, ge=0.05, le=1.0)
    smart_reframe: bool = True
    music_asset_id: str | None = Field(default=None, max_length=120)
    music_beat_sync: bool = False
    music_retime_visuals: bool = False
    music_source_start_sec: float = Field(default=0.0, ge=0.0, le=7200.0)
    music_volume: float = Field(default=0.12, ge=0.0, le=1.0)
    music_fade_sec: float = Field(default=0.75, ge=0.05, le=5.0)
    music_ducking: bool = True
    music_duck_threshold: float = Field(default=0.03, ge=0.00097563, le=1.0)
    music_duck_ratio: float = Field(default=8.0, ge=1.0, le=20.0)
    music_duck_attack_ms: float = Field(default=20.0, ge=0.01, le=2000.0)
    music_duck_release_ms: float = Field(default=350.0, ge=0.01, le=9000.0)

    @model_validator(mode="after")
    def director_mode_limits(self) -> "CreateAIEditPlanRequest":
        if self.reference_transitions and not (self.reference_asset_id or self.reference_asset_ids):
            raise ValueError("Reference transitions require an authorized reference video")
        if self.reference_transitions and (self.preserve_all_source or self.required_visual_action):
            raise ValueError("Reference fades cannot obscure preserve-all or action-only footage")
        if self.audio_cleanup=="isolate_voice" and self.output_languages.original_audio=="mute":
            raise ValueError("Voice isolation requires audible original audio")
        if self.music_retime_visuals and (not self.music_beat_sync or self.reel_count!=1 or self.preserve_all_source
            or self.required_visual_action or self.reference_transitions or self.include_captions
            or self.output_languages.voiceover_language or self.output_languages.overlay_request
            or self.output_languages.original_audio!="mute"):
            raise ValueError("Beat-cut retiming requires one muted visual montage, no captions, narration, title, preserve-all or action-only requirement")
        if self.music_beat_sync and not self.music_asset_id:
            raise ValueError("Beat alignment requires a selected music file")
        if self.required_visual_action is not None:
            if len(self.required_visual_action.strip())<2:
                raise ValueError("Specify the visible action to retain")
            if self.preserve_all_source or self.include_speakers or self.exclude_speakers or self.reel_count>1:
                raise ValueError("Action-only selection requires one edit without preserve-all or speaker-filter constraints")
        if self.reference_asset_id and self.reference_asset_ids:
            raise ValueError("Choose either one legacy reference or a list of references")
        if any(not value.strip() or len(value)>120 for value in self.reference_asset_ids):
            raise ValueError("Invalid reference asset ID")
        if len(set(self.reference_asset_ids))!=len(self.reference_asset_ids):
            raise ValueError("Choose distinct reference videos")
        if self.exact_cut_count is not None:
            limit=29 if self.director_mode=="standard" else 79
            if self.exact_cut_count>limit:
                raise ValueError("Requested cut count exceeds the editor's capacity")
        if self.director_mode == "standard":
            if self.target_duration_sec > 300:
                raise ValueError(
                    "standard Director plans are limited to 300 seconds; "
                    "use director_mode='multi_asset' for long-form edits"
                )
            if self.max_clips > 30:
                raise ValueError(
                    "standard Director plans support at most 30 clips; "
                    "use director_mode='multi_asset' for larger story cuts"
                )
        return self
