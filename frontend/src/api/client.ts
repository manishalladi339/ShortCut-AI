/** Minimal API client. Bearer token attached when present. */
import { storage } from "@/src/utils/storage";

const BACKEND_ORIGIN = (process.env.EXPO_PUBLIC_BACKEND_URL ?? "").replace(/\/$/, "");
const BASE = `${BACKEND_ORIGIN}/api/v1`;

export const TOKEN_KEY = "shortcut.access_token";
export const REFRESH_KEY = "shortcut.refresh_token";

export type ApiError = { code: string; message: string };

async function getToken(): Promise<string | null> {
  return await storage.secureGet(TOKEN_KEY, null as string | null);
}

export async function setTokens(access: string, refresh: string): Promise<void> {
  await storage.secureSet(TOKEN_KEY, access);
  await storage.secureSet(REFRESH_KEY, refresh);
}

export async function clearTokens(): Promise<void> {
  await storage.secureRemove(TOKEN_KEY);
  await storage.secureRemove(REFRESH_KEY);
}

async function refreshOnce(): Promise<boolean> {
  const refresh = await storage.secureGet(REFRESH_KEY, null as string | null);
  if (!refresh) return false;
  try {
    const r = await fetch(`${BASE}/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: refresh }),
    });
    if (!r.ok) return false;
    const data = await r.json();
    await setTokens(data.access_token, data.refresh_token);
    return true;
  } catch {
    return false;
  }
}

export async function api<T>(
  path: string,
  opts: { method?: string; body?: any; auth?: boolean; raw?: boolean } = {},
): Promise<T> {
  const { method = "GET", body, auth = true, raw = false } = opts;
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (auth) {
    const token = await getToken();
    if (token) headers["Authorization"] = `Bearer ${token}`;
  }
  const init: RequestInit = {
    method,
    headers,
    body: body ? JSON.stringify(body) : undefined,
  };
  let r = await fetch(`${BASE}${path}`, init);

  if (r.status === 401 && auth) {
    const ok = await refreshOnce();
    if (ok) {
      const token = await getToken();
      if (token) headers["Authorization"] = `Bearer ${token}`;
      r = await fetch(`${BASE}${path}`, { ...init, headers });
    }
  }

  if (raw) return (await r.text()) as unknown as T;

  const text = await r.text();
  const data = text ? JSON.parse(text) : {};
  if (!r.ok) {
    const err: ApiError = data?.error ?? data?.detail?.error ?? { code: "http_error", message: typeof data?.detail === "string" ? data.detail : r.statusText || `HTTP ${r.status}` };
    throw err;
  }
  return data as T;
}

export const apiBase = BASE;

/** Only explicit user-approved voice recordings use this bounded native upload. */
export async function transcribeVoiceFile(uri:string,projectId?:string):Promise<{text:string;language?:string}>{
  const fs=await import("expo-file-system/legacy");
  const info=await fs.getInfoAsync(uri);
  if(!info.exists||info.isDirectory||!info.size||info.size>4*1024*1024)throw new Error("Recording is missing or too large.");
  const url=BASE+"/voice-instructions/transcribe"+(projectId?"?project_id="+encodeURIComponent(projectId):"");
  const send=async()=>{
    const token=await getToken();
    if(!token)throw new Error("Sign in to use voice instructions.");
    return fs.uploadAsync(url,uri,{httpMethod:"POST",uploadType:fs.FileSystemUploadType.BINARY_CONTENT,
      headers:{"Authorization":"Bearer "+token,"Content-Type":"audio/mp4"}});
  };
  let result=await send();
  if(result.status===401&&await refreshOnce())result=await send();
  if(result.status<200||result.status>=300){
    let message="Voice transcription failed.";
    try{const body=JSON.parse(result.body);message=body?.error?.message??body?.detail?.error?.message??(typeof body?.detail==="string"?body.detail:message);}catch{}
    throw new Error(message);
  }
  const data=JSON.parse(result.body);
  if(typeof data.text!=="string"||!data.text.trim())throw new Error("No instruction was recognised.");
  return data;
}

/** Authenticated, bounded native upload part; only retry a rejected auth token. */
export async function sendUploadPart(assetId:string,index:number,uri:string):Promise<void>{
  const fs=await import("expo-file-system/legacy");
  const url=BASE+"/assets/"+encodeURIComponent(assetId)+"/upload-parts/"+index;
  const send=async()=>{
    const token=await getToken();
    if(!token)throw new Error("Sign in before uploading.");
    return fs.uploadAsync(url,uri,{httpMethod:"PUT",uploadType:fs.FileSystemUploadType.BINARY_CONTENT,
      headers:{"Authorization":"Bearer "+token,"Content-Type":"application/octet-stream"}});
  };
  let response=await send();
  if(response.status===401&&await refreshOnce())response=await send();
  if(response.status<200||response.status>=300)throw new Error("Upload part failed. Retry to continue from completed parts.");
}
