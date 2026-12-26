import { api } from "./client";

export type AssetKind = "video" | "audio" | "image";
export type UploadStatus = "pending" | "uploaded" | "failed";

export interface Asset {
  id: string;
  user_id: string;
  project_id: string | null;
  filename: string;
  mime_type: string;
  kind: AssetKind;
  purpose?: "source" | "reference";
  size_bytes: number;
  duration_sec: number | null;
  width: number | null;
  height: number | null;
  media_metadata: Record<string, any>;
  derivatives: Record<string, any>;
  storage_type: string;
  storage_bucket: string;
  storage_key: string;
  download_url: string | null;
  upload_status: UploadStatus;
  processing_status: string;
  processing_job_id: string | null;
  is_watermarked: boolean;
  language: string | null;
  tags: string[];
  created_at: string;
  updated_at: string;
}

export interface PresignResp {
  asset_id: string;
  upload_url: string;
  upload_headers: Record<string, string>;
  storage_key: string;
  expires_at: string;
  resumable?: boolean;
}

export interface AssetListResp {
  items: Asset[];
  next_cursor: string | null;
  has_more: boolean;
}

export const assetsApi = {
  presign: (body: {
    filename: string;
    mime_type: string;
    kind: AssetKind;
    size_bytes: number;
    project_id?: string;
    tags?: string[];
    purpose?: "source" | "reference";
    reference_rights_confirmed?: boolean;
    resume_md5?: string;
  }) => api<PresignResp>("/assets/presign-upload", { method: "POST", body }),
  parts: (id: string) => api<{part_size:number;part_count:number;completed_parts:number[];status:string}>(`/assets/${id}/upload-parts`),
  completeParts: (id:string) => api<{ok:true}>(`/assets/${id}/upload-parts/complete`,{method:"POST",body:{}}),
  confirm: (id: string) =>
    api<Asset>(`/assets/${id}/confirm`, { method: "POST", body: {} }),
  list: (
    opts: {
      kind?: AssetKind;
      project_id?: string;
      q?: string;
      tag?: string;
      limit?: number;
      include_references?: boolean;
      reference_only?: boolean;
    } = {},
  ) => {
    const qs = new URLSearchParams();
    if (opts.kind) qs.set("kind", opts.kind);
    if (opts.project_id) qs.set("project_id", opts.project_id);
    if (opts.q) qs.set("q", opts.q);
    if (opts.tag) qs.set("tag", opts.tag);
    if (opts.include_references) qs.set("include_references", "true");
    if (opts.reference_only) qs.set("reference_only", "true");
    if (opts.limit) qs.set("limit", String(Math.max(1, Math.min(100, opts.limit))));
    const s = qs.toString();
    return api<AssetListResp>(`/assets${s ? `?${s}` : ""}`);
  },
  get: (id: string) => api<Asset>(`/assets/${id}`),
  update: (id: string, body: { filename?: string; tags?: string[] }) =>
    api<Asset>(`/assets/${id}`, { method: "PATCH", body }),
  remove: (id: string) => api<{ ok: true }>(`/assets/${id}`, { method: "DELETE" }),
};

/** Upload a blob/data to the presigned URL. Returns true on success. */
export async function uploadBinary(
  upload_url: string,
  headers: Record<string, string>,
  data: Blob | ArrayBuffer | Uint8Array,
): Promise<boolean> {
  const r = await fetch(upload_url, {
    method: "PUT",
    headers,
    body: data as BodyInit,
  });
  return r.ok;
}
