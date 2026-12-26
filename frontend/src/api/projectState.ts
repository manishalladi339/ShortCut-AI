import { api } from "./client";

export type TrackKind = "video" | "overlay" | "audio" | "caption";

export interface TransformKeyframe {
  at: number;
  scale: number;
  position_x: number;
  position_y: number;
  easing: "linear" | "ease_in" | "ease_out" | "ease_in_out";
}

export interface ClipTransform {
  scale: number;
  position_x: number;
  position_y: number;
  rotation_deg: number;
  opacity: number;
  keyframes: TransformKeyframe[];
}

export type TransitionKind =
  | "fade"
  | "slide_left"
  | "slide_right"
  | "slide_up"
  | "slide_down";

export interface ClipTransition {
  kind: TransitionKind;
  duration: number;
}

export interface ProjectClip {
  id: string;
  asset_id: string;
  timeline_start: number;
  duration: number;
  source_start: number;
  source_duration: number;
  playback_rate: number;
  volume: number;
  enabled?: boolean;
  transform?: ClipTransform;
  transition_in?: ClipTransition | null;
  transition_out?: ClipTransition | null;
  ducking?: Record<string, any> | null;
  metadata: Record<string, any>;
}

export interface ProjectCaptionCue {
  id: string;
  start: number;
  duration: number;
  text: string;
  style: Record<string, any>;
}

export interface ProjectTrack {
  id: string;
  kind: TrackKind;
  name: string;
  locked: boolean;
  muted: boolean;
  clips: ProjectClip[];
}

export interface ProjectSequence {
  id: string;
  name: string;
  width: number;
  height: number;
  timebase: { numerator: number; denominator: number };
  tracks: ProjectTrack[];
  captions: ProjectCaptionCue[];
  metadata?: { repurpose?: boolean; rank?: number; requested_count?: number; hook?: string; editorial_score?: number; source_start_sec?: number; source_end_sec?: number; edited_duration_sec?: number; source_asset_id?: string; [key: string]: unknown };
}

export interface ProjectState {
  project_id: string;
  user_id: string;
  version: number;
  active_sequence_id: string;
  sequences: ProjectSequence[];
  created_at: string;
  updated_at: string;
}

export const projectStateApi = {
  get: (projectId: string) => api<ProjectState>(`/projects/${projectId}/state`),
  navigation: (projectId:string,sequenceId:string) => api<{version:number;undo_version:number|null;redo_version:number|null}>(
    `/projects/${projectId}/edit-navigation?sequence_id=${encodeURIComponent(sequenceId)}`),
};
