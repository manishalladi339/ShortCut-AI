/** File-based native transfers. Web retains its existing browser Blob path. */
import { Platform, Linking } from "react-native";
import { assetsApi, uploadBinary, type Asset, type PresignResp } from "./assets";
import type { ExportArtifact } from "./exports";
import { sendUploadPart } from "./client";

type LocalFile = { uri: string; name: string; mime: string; kind: "video" | "image" | "audio" };
type PreparedFile = { size: number; resumeMD5?: string; put: (ticket: PresignResp, progress?: (fraction: number) => void) => Promise<void> };
export async function prepareMedia(file: LocalFile): Promise<PreparedFile> {
  if (Platform.OS === "web") {
    const response = await fetch(file.uri);
    const blob = await response.blob();
    if (!blob.size) throw new Error("Empty media file");
    return { size: blob.size, put: async ticket => {
      if (!await uploadBinary(ticket.upload_url,ticket.upload_headers,blob)) throw new Error("Upload failed");
    }};
  }
  const fs = await import("expo-file-system/legacy");
  // ImagePicker and DocumentPicker (copyToCacheDirectory) provide local files.
  // Refuse unsupported URIs rather than reading gigabytes into JS memory.
  if (!file.uri.startsWith("file://")) throw new Error("Choose the file from Photos or Files again.");
  const info = await fs.getInfoAsync(file.uri);
  if (!info.exists || info.isDirectory || !info.size) throw new Error("Media file is missing or empty");
  const size = info.size;
  const modern=await import("expo-file-system");
  const source=new modern.File(file.uri);
  const resumeMD5=size>=16*1024*1024?source.md5?.toLowerCase():undefined;
  return {size, resumeMD5:resumeMD5??undefined, put: async (ticket,progress) => {
    if(ticket.resumable){
      await uploadParts(source,ticket,size,progress);
      return;
    }
    const task = fs.createUploadTask(ticket.upload_url,file.uri,{
      httpMethod:"PUT",uploadType:fs.FileSystemUploadType.BINARY_CONTENT,
      headers:ticket.upload_headers,sessionType:fs.FileSystemSessionType.BACKGROUND,
    }, event => progress?.(Math.max(0,Math.min(1,event.totalBytesSent/size))));
    const result = await task.uploadAsync();
    if (!result || result.status < 200 || result.status >= 300) {
      throw new Error("Upload did not complete. Please retry.");
    }
  }};
}

async function uploadParts(source:import("expo-file-system").File,ticket:PresignResp,size:number,
  progress?: (fraction:number)=>void){
  const modern=await import("expo-file-system");
  const status=await assetsApi.parts(ticket.asset_id);
  if(status.status==="ready"){progress?.(1);return;}
  if(status.status==="assembling"){await assetsApi.completeParts(ticket.asset_id);progress?.(1);return;}
  if(status.part_size<1||status.part_size>16*1024*1024||status.part_count!==Math.ceil(size/status.part_size))
    throw new Error("Invalid upload session.");
  const done=new Set(status.completed_parts);
  const length=(i:number)=>Math.min(status.part_size,size-i*status.part_size);
  let sent=[...done].reduce((n,i)=>n+length(i),0);
  progress?.(sent/size);
  const handle=source.open();
  try{
    for(let i=0;i<status.part_count;i++){
      if(done.has(i))continue;
      const count=length(i);
      handle.offset=i*status.part_size;
      const bytes=handle.readBytes(count);
      if(bytes.length!==count)throw new Error("The selected file changed during upload.");
      const part=new modern.File(modern.Paths.cache,"shortcut-part-"+ticket.asset_id+"-"+i+"-"+Date.now());
      try{
        part.create({overwrite:true});
        part.write(bytes);
        await sendUploadPart(ticket.asset_id,i,part.uri);
      }finally{try{if(part.exists)part.delete();}catch{}}
      sent+=count;progress?.(sent/size);
    }
  }finally{handle.close();}
  await assetsApi.completeParts(ticket.asset_id);
}

/** Recover a successful PUT even if the response or confirmation was lost. */
export async function uploadAndConfirm(file: PreparedFile, ticket: PresignResp,
  progress?: (fraction:number)=>void): Promise<Asset> {
  try {
    await file.put(ticket,progress);
  } catch (error) {
    const recovered = await assetsApi.confirm(ticket.asset_id).catch(()=>null);
    if (recovered?.upload_status === "uploaded") return recovered;
    throw error;
  }
  try {
    return await assetsApi.confirm(ticket.asset_id);
  } catch (error) {
    const recovered = await assetsApi.get(ticket.asset_id).catch(()=>null);
    if (recovered?.upload_status === "uploaded") return recovered;
    // Confirm is idempotent after completion. Avoid a second full upload.
    return await assetsApi.confirm(ticket.asset_id).catch(()=>{ throw error; });
  }
}

export function cleanExportURL(artifact: ExportArtifact): string {
  if (artifact.status !== "completed" || artifact.preset === "preview_480p" ||
      artifact.qa_status === "failed" || !artifact.download_url || artifact.preview_url) {
    throw new Error("Only an approved finished export can be saved or shared.");
  }
  return artifact.download_url;
}

export async function deliverExport(artifact: ExportArtifact, action: "save" | "share"): Promise<void> {
  const url = cleanExportURL(artifact);
  if (Platform.OS === "web") {
    await Linking.openURL(url);
    return;
  }
  const fs = await import("expo-file-system/legacy");
  if (!fs.cacheDirectory) throw new Error("Temporary storage is unavailable.");
  const name = artifact.id.replace(/[^a-zA-Z0-9-]/g,"");
  const path = fs.cacheDirectory + "shortcut-export-" + name + "-" + Date.now() + ".mp4";
  try {
    const result = await fs.downloadAsync(url,path);
    const info = await fs.getInfoAsync(path);
    if (result.status < 200 || result.status >= 300 || !info.exists || info.isDirectory || !info.size) {
      throw new Error("Video download failed. Please try again.");
    }
    if (action === "share") {
      const sharing = await import("expo-sharing");
      if (!await sharing.isAvailableAsync()) throw new Error("Sharing is unavailable.");
      await sharing.shareAsync(path,{mimeType:"video/mp4",UTI:"public.mpeg-4"});
    } else {
      const media = await import("expo-media-library");
      // SDK 55 exposes the legacy save function; newer SDKs expose Asset.create.
      const library = media as unknown as {
        Asset?: {create?: (uri:string)=>Promise<unknown>};
        saveToLibraryAsync?: (uri:string)=>Promise<void>;
      };
      if (typeof library.Asset?.create === "function") await library.Asset.create(path);
      else if (typeof library.saveToLibraryAsync === "function") await library.saveToLibraryAsync(path);
      else throw new Error("Photo library saving is unavailable.");
    }
  } finally {
    await fs.deleteAsync(path,{idempotent:true}).catch(()=>{});
  }
}
