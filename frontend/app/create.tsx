import { useLocalSearchParams, useRouter, Redirect } from "expo-router";
import * as ImagePicker from "expo-image-picker";
import * as DocumentPicker from "expo-document-picker";
import { useEffect, useRef, useState } from "react";
import { ActivityIndicator, Alert, Platform, Pressable, ScrollView, Text, TextInput, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { useAuth } from "@/src/store/auth";
import { useLocale, type CopyKey } from "@/src/store/locale";
import { Button } from "@/src/components/ui/Button";
import { assetsApi, type Asset, type PresignResp } from "@/src/api/assets";
import { prepareMedia, uploadAndConfirm, deliverExport } from "@/src/api/mediaTransfer";
import { projectsApi } from "@/src/api/projects";
import { intelligenceApi, jobsApi } from "@/src/api/intelligence";
import { aiPlansApi } from "@/src/api/aiPlans";
import { projectStateApi, type ProjectState } from "@/src/api/projectState";
import { constrainedEditsApi, type ConstrainedEditProposal } from "@/src/api/constrainedEdits";
import { exportsApi, type ExportArtifact } from "@/src/api/exports";
import { api } from "@/src/api/client";
import { colors, spacing, typography } from "@/src/theme";
import VideoPreview from "@/src/components/VideoPreview";
import VoiceInstruction from "@/src/components/VoiceInstruction";
import AIConsent from "@/src/components/AIConsent";

type Picked = { uri: string; name: string; mime: string; size: number; kind: "video" | "image" | "audio" };
const pause = (ms:number) => new Promise<void>(resolve => setTimeout(resolve,ms));
function activeVideo(state:ProjectState,sequenceId=state.active_sequence_id) { return state.sequences.find(s=>s.id===sequenceId)?.tracks.find(t=>t.kind==="video"); }
function isCurrentArtifact(artifact:ExportArtifact,state:ProjectState) {
  return (artifact.current_project_state_version===undefined
    ? artifact.project_state_version
    : artifact.current_project_state_version)===state.version;
}
function findArtifact(rows:ExportArtifact[],state:ProjectState,sequenceId:string) {
  const current=rows.filter(x=>x.sequence_id===sequenceId&&isCurrentArtifact(x,state)&&x.status==="completed"&&(x.preview_url||x.download_url));
  return current.find(x=>Boolean(x.download_url))??current.find(x=>Boolean(x.preview_url))??null;
}
function message(error:unknown) { return (error as {message?:string})?.message ?? String(error); }
async function waitJob(id:string) {
  for(let i=0;i<450;i++){ const job=await jobsApi.get(id); if(job.status==="succeeded")return; if(job.status==="failed")throw new Error(job.error_message??"Job failed"); await pause(2000); }
  throw new Error("Job still running; reopen this project to check its status.");
}
export default function CreateVideo() {
  const router=useRouter(); const params=useLocalSearchParams<{id?:string}>(); const { user,loading:authLoading }=useAuth(); const { locale,t,loading:localeLoading }=useLocale();
  const [id,setId]=useState<string|undefined>(params.id);
  const [picked,setPicked]=useState<Picked[]>([]); const [assets,setAssets]=useState<Asset[]>([]);
  const [musicId,setMusicId]=useState<string|null>(null);
  const [references,setReferences]=useState<Picked[]>([]);
  const [referenceIds,setReferenceIds]=useState<string[]>([]);
  const [referenceRights,setReferenceRights]=useState(false);
  const [savedReferences,setSavedReferences]=useState<Asset[]>([]);
  const [idea,setIdea]=useState(""); const [change,setChange]=useState("");
  const [proposal,setProposal]=useState<ConstrainedEditProposal|null>(null);
  const [phase,setPhase]=useState<CopyKey|null>(null); const [error,setError]=useState("");
  const [clarification,setClarification]=useState<{kind:"create"|"change",question:string}|null>(null);
  const [answer,setAnswer]=useState("");
  const [showAllQuality,setShowAllQuality]=useState(false);
  const [result,setResult]=useState<ExportArtifact|null>(null); const [state,setState]=useState<ProjectState|null>(null);
  useEffect(()=>{setShowAllQuality(false);},[result?.id]);
  const [selectedSequenceId,setSelectedSequenceId]=useState<string|null>(null);
  const [artifacts,setArtifacts]=useState<ExportArtifact[]>([]);
  const [batchProgress,setBatchProgress]=useState<string|null>(null);
  const [undoVersion,setUndoVersion]=useState<number|null>(null);
  const [redoVersion,setRedoVersion]=useState<number|null>(null);
  const [redoReview,setRedoReview]=useState(false);
  const [repairReview,setRepairReview]=useState(false);
  const [history,setHistory]=useState<ConstrainedEditProposal[]>([]);
  const [loading,setLoading]=useState(Boolean(params.id));
  const [playbackRevision,setPlaybackRevision]=useState(0);
  const inFlight=useRef(false);
  const uploadTickets=useRef(new Map<string,PresignResp>());
  const [uploadProgress,setUploadProgress]=useState<number|null>(null);
  const [voiceBusy,setVoiceBusy]=useState(false);
  const [aiGranted,setAiGranted]=useState(false);
  const busy=phase!==null||loading||voiceBusy;
  useEffect(()=>{if(!params.id||!user)return; let live=true; const projectId=params.id;
    void Promise.all([assetsApi.list({project_id:projectId,limit:100,include_references:true}),projectStateApi.get(projectId),exportsApi.list(projectId),projectsApi.get(projectId)]).then(([a,s,e,p])=>{if(live){setAssets(a.items);setReferenceIds([]);setState(s);setSelectedSequenceId(s.active_sequence_id);setArtifacts(e);setIdea(p.prompt??"");setResult(findArtifact(e,s,s.active_sequence_id));}}).catch(e=>{if(live)setError(message(e));}).finally(()=>{if(live)setLoading(false);});
    return()=>{live=false;};
  },[params.id,user]);
  useEffect(()=>{if(!user)return;let live=true;
    void assetsApi.list({reference_only:true,limit:100}).then(r=>{if(live)setSavedReferences(r.items.filter(a=>a.processing_status==="ready"));}).catch(()=>{});
    return()=>{live=false;};
  },[user]);
  // The server stores reviewed instructions. Reopen only proposals that
  // target the exact current project version and selected reel. Never replay
  // a stale proposal or undo across an intervening edit to another reel.
  useEffect(()=>{
    const sid=selectedSequenceId??state?.active_sequence_id;
    const version=state?.version;
    if(!id||!user||!sid||version===undefined)return;
    let live=true;
    setHistory([]);setProposal(null);setUndoVersion(null);setRedoVersion(null);setRedoReview(false);setRepairReview(false);
    void constrainedEditsApi.list(id,sid).then(rows=>{
      if(!live)return;
      setHistory(rows);
      const pending=rows.find(p=>p.status==="proposed"&&p.project_state_version===version);
      if(pending){setProposal(pending);setChange(pending.instruction);}
      const last=rows.find(p=>p.status==="applied"&&p.applied_project_state_version===version);
      if(last)setUndoVersion(last.project_state_version);
    }).catch(()=>{});
    void projectStateApi.navigation(id,sid).then(nav=>{
      if(live&&nav.version===version){setUndoVersion(nav.undo_version);setRedoVersion(nav.redo_version);}
    }).catch(()=>{});
    return()=>{live=false;};
  },[id,user,selectedSequenceId,state?.active_sequence_id,state?.version]);
  async function choose() {
    try {
      setError("");
      const r=await ImagePicker.launchImageLibraryAsync({mediaTypes:["images","videos"],allowsMultipleSelection:true,orderedSelection:true,selectionLimit:12,quality:1});
      if(r.canceled)return;
      setPicked(old=>[...old,...r.assets.map(a=>({uri:a.uri,name:a.fileName??a.uri.split("/").pop()??"media",mime:a.mimeType??(a.type==="video"?"video/mp4":"image/jpeg"),size:a.fileSize??0,kind:a.type==="video"?"video" as const:"image" as const}))].slice(0,12));
    }catch(e){setError(message(e));}
  }
  async function chooseFiles() {
    try { const r=await DocumentPicker.getDocumentAsync({type:["video/*","image/*"],multiple:true,copyToCacheDirectory:true});
      if(r.canceled)return;
      setPicked(old=>[...old,...r.assets.map(a=>({uri:a.uri,name:a.name,mime:a.mimeType??"application/octet-stream",size:a.size??0,kind:(a.mimeType?.startsWith("video/")||/\.(mp4|mov|m4v|webm)$/i.test(a.name))?"video" as const:"image" as const}))].slice(0,12));
    }catch(e){setError(message(e));}
  }
  async function chooseMusic(){
    try{
      setError("");
      const r=await DocumentPicker.getDocumentAsync({type:["audio/*"],multiple:false,copyToCacheDirectory:true});
      if(r.canceled||!r.assets[0])return;
      const a=r.assets[0];
      const extension=a.name.split(".").pop()?.toLowerCase();
      const mime=a.mimeType?.startsWith("audio/")?a.mimeType:({mp3:"audio/mpeg",wav:"audio/wav",m4a:"audio/mp4",aac:"audio/aac",flac:"audio/flac",ogg:"audio/ogg"} as Record<string,string>)[extension??""];
      if(!mime){setError(t("musicUnavailable"));return;}
      setPicked(old=>[...old.filter(p=>p.kind!=="audio"),{uri:a.uri,name:a.name,mime,size:a.size??0,kind:"audio"}]);
      setMusicId(null);
    }catch(e){setError(message(e));}
  }
  async function chooseReference(){
    try{
      setError("");
      const r=await DocumentPicker.getDocumentAsync({type:["video/*"],multiple:true,copyToCacheDirectory:true});
      if(r.canceled)return;
      if(r.assets.some(a=>(a.size??0)>150*1024*1024)){setError(t("referenceSize"));return;}
      const additions=r.assets.filter(a=>!references.some(p=>p.uri===a.uri)).map(a=>({uri:a.uri,name:a.name,mime:a.mimeType??"video/mp4",size:a.size??0,kind:"video" as const}));
      if(referenceIds.length+references.length+additions.length>3){setError(t("referenceLimit"));return;}
      setReferences(old=>[...old,...additions]);setReferenceRights(false);
    }catch(e){setError(message(e));}
  }
  async function uploadReference(projectId:string,file:Picked){
    const prepared=await prepareMedia(file);
    if(prepared.size>150*1024*1024)throw new Error(t("referenceSize"));
    const ticket=await assetsApi.presign({filename:file.name,mime_type:file.mime,kind:"video",
      size_bytes:prepared.size,project_id:projectId,purpose:"reference",reference_rights_confirmed:true,resume_md5:prepared.resumeMD5});
    try{
      const asset=await uploadAndConfirm(prepared,ticket,setUploadProgress);
      if(asset.processing_job_id)await waitJob(asset.processing_job_id);
      const ready=await assetsApi.get(ticket.asset_id);
      if(ready.processing_status!=="ready")throw new Error(t("referenceSize"));
      setReferences(old=>old.filter(p=>p.uri!==file.uri));setReferenceIds(old=>[...new Set([...old,ready.id])]);setSavedReferences(old=>[ready,...old.filter(a=>a.id!==ready.id)]);
      return ready.id;
    }catch(e){
      // Do not delete a reference whose confirmation succeeded before a
      // network interruption; it remains in the library for recovery.
      const recovered=await assetsApi.get(ticket.asset_id).catch(()=>null);
      if(recovered?.upload_status==="pending"&&!ticket.resumable)await assetsApi.remove(ticket.asset_id).catch(()=>{});
      throw e;
    }
  }
  async function render(projectId:string,s:ProjectState,approvedPreviewId?:string,sequenceId?:string,show=true){
    const target=sequenceId??selectedSequenceId??s.active_sequence_id;
    setPhase("render");setState(s);
    if(show){setSelectedSequenceId(target);if(!approvedPreviewId)setResult(null);}
    const queued=await exportsApi.create(projectId,{sequence_id:target,preset:approvedPreviewId?"vertical_1080p":"preview_480p",approved_preview_id:approvedPreviewId});
    if(queued.status!=="completed")await waitJob(queued.job_id);
    const done=await exportsApi.get(projectId,queued.id);
    if(done.status!=="completed"||!(done.preview_url||done.download_url))throw new Error("Video completed without a playback URL.");
    if(!isCurrentArtifact(done,s))throw new Error("The edit changed during rendering. Reopen the project.");
    const refreshed=await exportsApi.list(projectId).catch(()=>null);
    if(refreshed)setArtifacts(refreshed);
    else setArtifacts(old=>[done,...old.filter(a=>a.id!==done.id)]);
    if(show)setResult(done);
    return done;
  }
  async function selectReel(sequenceId:string){
    if(!id||!state||busy||inFlight.current)return;
    setSelectedSequenceId(sequenceId);setProposal(null);setClarification(null);setUndoVersion(null);setChange("");setError("");
    setResult(findArtifact(artifacts,state,sequenceId));
    inFlight.current=true;setLoading(true);
    try{
      const rows=await exportsApi.list(id);
      setArtifacts(rows);setResult(findArtifact(rows,state,sequenceId));
    }catch(e){setError(message(e));}finally{inFlight.current=false;setLoading(false);}
  }
  async function renderAllPreviews(){
    if(!id||!state||busy||inFlight.current)return;
    const reels=state.sequences.filter(s=>s.metadata?.repurpose);
    if(!reels.length)return;
    inFlight.current=true;setError("");setPhase("render");
    try{
      const rows=await exportsApi.list(id);
      setArtifacts(rows);
      for(let i=0;i<reels.length;i++){
        const seq=reels[i];
        setBatchProgress((i+1)+" / "+reels.length);
        if(!findArtifact(rows,state,seq.id))await render(id,state,undefined,seq.id,seq.id===(selectedSequenceId??state.active_sequence_id));
      }
    }catch(e){setError(message(e));}finally{inFlight.current=false;setBatchProgress(null);setPhase(null);}
  }
  async function approveExport(){
    if(!id||!state||!result?.preview_url||!isCurrentArtifact(result,state)||busy||inFlight.current)return;
    inFlight.current=true;setError("");
    try{await render(id,state,result.id,result.sequence_id);}catch(e){setError(message(e));}finally{inFlight.current=false;setPhase(null);}
  }
  async function create(mode:"ai"|"basic"|"render", briefOverride?:string){
    const brief=briefOverride??idea;
    if(busy||inFlight.current)return;
    if(mode==="ai"&&!aiGranted){setError(t("aiPermissionOptional"));return;}
    if(mode==="ai"&&references.length&&!referenceRights){setError(t("referenceRights"));return;}
    inFlight.current=true;
    setError("");setProposal(null);setClarification(null);setAnswer("");setPhase("upload");
    let projectId=id;
    try {
      if(!projectId){
        if(!picked.some(p=>p.kind!=="audio"))throw new Error(t("needMedia"));
        if(mode==="basic"&&!picked.some(x=>x.kind==="video"))throw new Error(t("needVideo"));
        const p=await projectsApi.create({title:t("draft")+" "+new Date().toLocaleDateString(),content_type:"vlog",creation_mode:"create_for_me",prompt:brief.trim()||undefined});
        projectId=p.id;setId(p.id);
      }
      // Recover any completed binary from an interrupted previous session.
      const pending=(await assetsApi.list({project_id:projectId,limit:100})).items.filter(x=>x.upload_status==="pending");
      for(const asset of pending){
        await assetsApi.confirm(asset.id).catch(()=>null);
      }
      let selectedMusicId=musicId;
      for(const file of picked){
        if(file.kind==="audio"&&mode!=="ai")continue;
        setUploadProgress(0);
        const prepared=await prepareMedia(file);
        const key=projectId+":"+file.uri+":"+prepared.size;
        let ticket=uploadTickets.current.get(key);
        if(ticket){
          const recovered=await assetsApi.confirm(ticket.asset_id).catch(()=>null);
          if(recovered?.upload_status==="uploaded"){
            uploadTickets.current.delete(key);
            if(file.kind==="audio"){selectedMusicId=recovered.id;setMusicId(recovered.id);}
            setPicked(old=>old.filter(x=>x.uri!==file.uri));
            continue;
          }
          if(!ticket.resumable&&Date.parse(ticket.expires_at)<=Date.now()){
            // Expired single-part ticket: restart this file, not all files.
            const old=await assetsApi.get(ticket.asset_id).catch(()=>null);
            if(old?.upload_status==="pending")await assetsApi.remove(ticket.asset_id);
            uploadTickets.current.delete(key);
            ticket=undefined;
          }
        }
        if(!ticket){
          ticket=await assetsApi.presign({filename:file.name,mime_type:file.mime,kind:file.kind,size_bytes:prepared.size,project_id:projectId,resume_md5:prepared.resumeMD5});
          uploadTickets.current.set(key,ticket);
        }
        const uploaded=await uploadAndConfirm(prepared,ticket,setUploadProgress);
        if(file.kind==="audio"){selectedMusicId=uploaded.id;setMusicId(uploaded.id);}
        uploadTickets.current.delete(key);
        setPicked(old=>old.filter(x=>x.uri!==file.uri));
      }
      setUploadProgress(null);
      const selectedReferenceIds=[...referenceIds];
      if(mode==="ai")for(const file of references){const rid=await uploadReference(projectId,file);if(!selectedReferenceIds.includes(rid))selectedReferenceIds.push(rid);}
      let list=(await assetsApi.list({project_id:projectId,limit:100,include_references:true})).items;
      for(const asset of list.filter(a=>a.purpose!=="reference"&&a.processing_status!=="ready"&&a.upload_status==="uploaded")){
        if(asset.processing_job_id)await waitJob(asset.processing_job_id);
      }
      list=(await assetsApi.list({project_id:projectId,limit:100,include_references:true})).items;
      setAssets(list);
      const videos=list.filter(a=>a.purpose!=="reference"&&a.kind==="video"&&a.processing_status==="ready").sort((a,b)=>a.created_at.localeCompare(b.created_at));
      const visuals=list.filter(a=>a.purpose!=="reference"&&(a.kind==="video"||a.kind==="image")&&a.processing_status==="ready");
      if(mode==="basic"&&!videos.length)throw new Error(t("needVideo"));
      if(!visuals.length)throw new Error(t("needMedia"));
      if(mode==="ai"&&selectedMusicId&&!list.some(a=>a.id===selectedMusicId&&a.kind==="audio"&&a.purpose!=="reference"&&a.upload_status==="uploaded"&&a.processing_status==="ready"&&!a.media_metadata?.generated_voiceover))throw new Error(t("musicUnavailable"));
      if(list.some(a=>a.purpose!=="reference"&&a.upload_status==="uploaded"&&a.processing_status!=="ready"&&(a.kind==="video"||a.kind==="image")))throw new Error("One or more media files could not be processed. Open advanced tools to remove failed files and retry.");
      let s=await projectStateApi.get(projectId);
      const target=selectedSequenceId??s.active_sequence_id;
      if(activeVideo(s,target)?.clips.length){await render(projectId,s,undefined,target);return;}
      if(target!==s.active_sequence_id){
        s=await api<ProjectState>("/projects/"+projectId+"/operations",{method:"POST",body:{
          expected_version:s.version,operation:"set_active_sequence",payload:{sequence_id:target}}});
        setState(s);
      }
      if(mode==="render")throw new Error("No edit yet.");
      if(mode==="basic"){
        setPhase("plan");
        s=await api<ProjectState>("/projects/"+projectId+"/quick-cut",{method:"POST",body:{expected_version:s.version,asset_ids:videos.map(a=>a.id)}});
        setState(s);
      }else{
        setPhase("analyze");
        for(const a of visuals){
          const existing=await intelligenceApi.get(a.id).catch(()=>null);
          if(existing?.status!=="completed"){const job=await intelligenceApi.analyze(a.id);await waitJob(job.job_id);}
        }
        setPhase("plan");
        const request={reference_asset_ids:selectedReferenceIds,music_asset_id:selectedMusicId??undefined,objective:brief.trim()||undefined,locale:locale??undefined,director_mode:visuals.length>2?"multi_asset" as const:"standard" as const,target_duration_sec:45,max_clips:12,include_captions:true,remove_dead_air:true,smart_reframe:true,music_ducking:true};
        try{
          const plan=await aiPlansApi.create(projectId,request);
          // The user's Create action authorizes initial draft only. Never replace an existing timeline.
          s=await aiPlansApi.apply(projectId,plan.id,{expected_version:plan.project_state_version,replace_existing_video_clips:false});
        }catch(e){
          const requested=e as {code?:string;reel_count?:number;repurpose_request?:Record<string,unknown>};
          if(requested.code!=="planner.repurpose_requested"||!requested.repurpose_request)throw e;
          s=await api<ProjectState>("/projects/"+projectId+"/repurpose",{method:"POST",body:requested.repurpose_request});
        }
        setState(s);setSelectedSequenceId(s.active_sequence_id);
      }
      await render(projectId,s,undefined,s.active_sequence_id);
    } catch(e){if((e as {code?:string})?.code==="ai.clarification_required")setClarification({kind:"create",question:message(e)});else setError(message(e)); if(projectId)void assetsApi.list({project_id:projectId,limit:100,include_references:true}).then(r=>setAssets(r.items)).catch(()=>{});} finally{inFlight.current=false;setPhase(null);setUploadProgress(null);}
  }
  async function prepareChange(override?:string){
    const request=override??change;
    if(!id||!request.trim()||busy||inFlight.current)return;
    if(["redo","redo last change","redo the change i just undid"].includes(request.trim().toLowerCase().replace(/[.!]$/,""))){
      setError(redoVersion===null?t("redoUnavailable"):"");setRedoReview(redoVersion!==null);setProposal(null);return;
    }
    if(["fix caption problems automatically","automatically repair captions"].includes(request.trim().toLowerCase().replace(/[.!]$/,""))){
      const supported=result?.preset==="preview_480p"&&result.qa_report?.issues.some(issue=>issue.auto_fixable);
      setError(supported?"":t("noSafeRepairs"));setRepairReview(Boolean(supported));setProposal(null);return;
    }
    setRepairReview(false);setRedoReview(false);
    inFlight.current=true;
    setError("");setClarification(null);setAnswer("");setPhase("plan");setProposal(null);
    try{
      const next=await constrainedEditsApi.create(id,{instruction:request.trim(),locale:aiGranted?locale??undefined:undefined,sequence_id:selectedSequenceId??state?.active_sequence_id});
      setProposal(next);setHistory(old=>[next,...old.filter(p=>p.id!==next.id)]);
    }catch(e){if((e as {code?:string})?.code==="ai.clarification_required")setClarification({kind:"change",question:message(e)});else setError(message(e));}finally{inFlight.current=false;setPhase(null);}
  }
  async function answerQuestion(){
    if(!clarification||!answer.trim()||busy)return;
    const original=clarification.kind==="create"?idea:change;
    const combined=original+"\n"+clarification.question+"\n"+answer.trim();
    if(combined.length>(clarification.kind==="create"?1800:1200)){setError(t("replyTooLong"));return;}
    if(clarification.kind==="create"){setIdea(combined);await create("ai",combined);}
    else{setChange(combined);await prepareChange(combined);}
  }
  async function prepareQualityRepair(){
    if(!id||!state||!result||busy||inFlight.current||!isCurrentArtifact(result,state))return;
    if(!result.qa_report?.issues.some(issue=>issue.auto_fixable))return;
    inFlight.current=true;setError("");setPhase("plan");setProposal(null);
    try{
      const next=await constrainedEditsApi.createQaFixProposal(id,result.id);
      setProposal(next);setHistory(old=>[next,...old.filter(p=>p.id!==next.id)]);
    }catch(e){setError(message(e));}finally{inFlight.current=false;setPhase(null);}
  }
  async function repairAndRecheck(){
    if(!id||!state||!result||busy||inFlight.current||result.preset!=="preview_480p"||!isCurrentArtifact(result,state))return;
    inFlight.current=true;setError("");setPhase("plan");setProposal(null);setRepairReview(false);setChange("");
    let currentState=state;
    let currentArtifact=result;
    const sid=result.sequence_id;
    const fixable=(a:ExportArtifact)=>a.qa_report?.issues.filter(issue=>issue.auto_fixable).length??0;
    try{
      // Explicit button consent covers a maximum of two caption-only
      // repair/preview cycles. Never approve/export automatically.
      for(let round=0;round<2;round++){
        const before=fixable(currentArtifact);
        if(!before)break;
        const next=await constrainedEditsApi.createQaFixProposal(id,currentArtifact.id);
        if(next.project_state_version!==currentState.version||next.sequence_id!==sid||
          !next.operations.length||next.operations.some(op=>op.operation!=="repair_caption"||op.component!=="captions"))throw new Error(t("noSafeRepairs"));
        const updated=await constrainedEditsApi.apply(id,next.id,{expected_version:currentState.version});
        setUndoVersion(currentState.version);
        currentState=updated;
        currentArtifact=await render(id,currentState,undefined,sid);
        if(fixable(currentArtifact)>=before)break;
      }
      if(fixable(currentArtifact)>0)setError(t("repairRemaining"));
    }catch(e){setError(message(e));}finally{inFlight.current=false;setPhase(null);}
  }
  async function applyChange(){
    if(!id||!proposal||busy||inFlight.current||proposal.project_state_version!==state?.version)return;
    inFlight.current=true;setError("");setPhase("plan");
    try{
      const s=await constrainedEditsApi.apply(id,proposal.id,{expected_version:proposal.project_state_version});
      setUndoVersion(proposal.project_state_version);setProposal(null);setChange("");
      if(proposal.operations.some(op=>op.operation==="create_variant")){
        setState(s);setSelectedSequenceId(s.active_sequence_id);setResult(null);setIdea("");
        const rows=await exportsApi.list(id);setArtifacts(rows);
      }else await render(id,s);
    }catch(e){setError(message(e));}finally{inFlight.current=false;setPhase(null);}
  }
  async function restoreReviewed(direction:"undo"|"redo"){
    const version=direction==="undo"?undoVersion:redoVersion;
    if(!id||version===null||busy||!state||inFlight.current)return;
    const sid=selectedSequenceId??state.active_sequence_id;
    inFlight.current=true;setError("");setPhase("plan");
    try{
      const nav=await projectStateApi.navigation(id,sid);
      if(nav.version!==state.version||(direction==="undo"?nav.undo_version:nav.redo_version)!==version)throw new Error(t("retry"));
      const s=await api<ProjectState>("/projects/"+id+"/versions/"+version+"/restore",{method:"POST",body:{expected_version:state.version}});
      setUndoVersion(null);setRedoVersion(null);setRedoReview(false);setChange("");setProposal(null);
      const target=s.sequences.some(seq=>seq.id===sid)?sid:s.active_sequence_id;
      setState(s);setSelectedSequenceId(target);setResult(null);
      if(activeVideo(s,target)?.clips.length)await render(id,s,undefined,target);
      else setArtifacts(await exportsApi.list(id));
    }catch(e){setError(message(e));}finally{inFlight.current=false;setPhase(null);}
  }
  async function refreshPlayback(){
    if(!id||!state||!result||busy||inFlight.current||!isCurrentArtifact(result,state))return;
    inFlight.current=true;setError("");setPhase("refreshPlayback");
    try{
      // Refresh an existing owner-authorized capability; no render, upload
      // or AI request. Remount the player even if the URL is unchanged.
      const fresh=await exportsApi.get(id,result.id);
      if(!isCurrentArtifact(fresh,state)||fresh.sequence_id!==result.sequence_id||
          fresh.status!=="completed"||!(fresh.preview_url||fresh.download_url)){
        setResult(null);throw new Error(t("retry"));
      }
      setArtifacts(old=>[fresh,...old.filter(a=>a.id!==fresh.id)]);
      setResult(fresh);setPlaybackRevision(n=>n+1);
    }catch(e){setError(message(e));}finally{inFlight.current=false;setPhase(null);}
  }
  async function saveOrShare(action:"save"|"share"){
    if(!id||!state||!result||busy||inFlight.current||!isCurrentArtifact(result,state))return;
    inFlight.current=true;setError("");setPhase("downloadExport");
    try{
      const fresh=await exportsApi.get(id,result.id);
      if(!isCurrentArtifact(fresh,state)||fresh.sequence_id!==result.sequence_id)throw new Error(t("retry"));
      await deliverExport(fresh,action);
      if(action==="save"&&Platform.OS!=="web")Alert.alert(t("savedPhotos"));
    }catch(e){setError(message(e));}finally{inFlight.current=false;setPhase(null);}
  }
  if(authLoading||localeLoading)return <ActivityIndicator/>;
  if(!user)return <Redirect href="/"/>;
  if(!locale)return <Redirect href="/language"/>;
  const hasEdit=Boolean(state&&activeVideo(state,selectedSequenceId??state.active_sequence_id)?.clips.length);
  const variants=state?.sequences.filter(s=>Boolean(s.metadata?.variant_of))??[];
  const protectedAssets=new Set(state?.sequences.flatMap(s=>s.tracks.flatMap(t=>t.clips.map(c=>c.asset_id)))??[]);
  const reels=state?.sequences.filter(s=>s.metadata?.repurpose)??[];
  const currentSequenceId=selectedSequenceId??state?.active_sequence_id;
  const initialCompliance=state?.sequences.find(s=>s.id===currentSequenceId)?.metadata?.instruction_compliance as {issues?:Array<{code:string;message:string;severity:string}>}|undefined;
  const initialNotes=Array.isArray(initialCompliance?.issues)?initialCompliance.issues.filter(i=>i.severity==="warning"):[];
  const initialNoteKeys={
    "intent.duration_variance":"editNoteDuration",
    "intent.missing_captions":"editNoteCaptions",
    "intent.music_alignment":"editNoteMusic",
    "intent.visual_retime_unavailable":"editNoteRetime",
    "intent.reference_transitions":"editNoteReference",
  } as const;
  const isPreview=result?.preset==="preview_480p";
  const url=isPreview?result?.preview_url:result?.download_url;
  return <SafeAreaView style={{flex:1,backgroundColor:colors.bg}}>
    <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{padding:spacing.screenPadding,gap:16,paddingBottom:40}}>
      <Pressable disabled={busy} onPress={()=>router.back()}><Text style={{color:colors.aiAccent}}>‹ {t("back")}</Text></Pressable>
      <Text style={[typography.h1,{color:colors.textHigh}]}>{url?t(isPreview?"previewReady":"ready"):t("newVideo")}</Text>
      {loading?<ActivityIndicator/>:null}
      <AIConsent userId={user.id} onStatus={setAiGranted} disabled={busy}/>
      {!hasEdit&&<>
        <Button testID="create-media-picker" label={t("add")} variant="secondary" disabled={busy} onPress={choose}/>
        <Button testID="create-file-picker" label={t("files")} variant="secondary" disabled={busy} onPress={chooseFiles}/>
        {picked.filter(p=>p.kind!=="audio").map((p,i)=><View key={p.uri+i} style={{flexDirection:"row",gap:12,alignItems:"center"}}><Text style={{flex:1,color:colors.textHigh}} numberOfLines={1}>{i+1}. {p.name}</Text><Pressable disabled={busy} onPress={()=>setPicked(old=>old.filter(x=>x!==p))}><Text style={{color:colors.aiAccent}}>{t("remove")}</Text></Pressable></View>)}
        {assets.filter(a=>a.purpose!=="reference"&&a.kind!=="audio").map(a=><View key={a.id} style={{flexDirection:"row",alignItems:"center",gap:12}}><Text style={{flex:1,color:colors.textMedium}}>{a.processing_status==="ready"?"✓":"·"} {a.filename}</Text>{!protectedAssets.has(a.id)&&<Pressable disabled={busy} onPress={async()=>{try{await assetsApi.remove(a.id);setAssets(old=>old.filter(x=>x.id!==a.id));}catch(e){setError(message(e));}}}><Text style={{color:colors.aiAccent}}>{t("remove")}</Text></Pressable>}</View>)}
        <View style={{backgroundColor:colors.surface1,padding:14,borderRadius:14,gap:10}}>
          <Text style={[typography.bodyMed,{color:colors.textHigh}]}>{t("musicTitle")}</Text>
          <Text style={{color:colors.textMedium}}>{t("musicHelp")}</Text>
          <Button testID="music-picker" label={t("musicChoose")} variant="secondary" disabled={busy} onPress={chooseMusic}/>
          {picked.filter(p=>p.kind==="audio").map(p=><Text key={p.uri} style={{color:colors.textHigh}} numberOfLines={1}>● {p.name}</Text>)}
          {assets.filter(a=>a.kind==="audio"&&a.purpose!=="reference"&&a.upload_status==="uploaded"&&!a.media_metadata?.generated_voiceover).map(a=>
            <Pressable key={a.id} accessibilityRole="radio" accessibilityState={{checked:musicId===a.id}} disabled={busy} onPress={()=>{setMusicId(a.id);setPicked(old=>old.filter(p=>p.kind!=="audio"));}}>
              <Text style={{color:colors.textHigh}}>{musicId===a.id?"●":"○"} {a.filename}</Text>
            </Pressable>)}
          {(musicId||picked.some(p=>p.kind==="audio"))&&<Button label={t("musicClear")} variant="secondary" disabled={busy} onPress={()=>{setMusicId(null);setPicked(old=>old.filter(p=>p.kind!=="audio"));}}/>}
        </View>
        <View style={{backgroundColor:colors.surface1,padding:14,borderRadius:14,gap:10}}>
          <Text style={[typography.bodyMed,{color:colors.textHigh}]}>{t("referenceTitle")}</Text>
          <Text style={{color:colors.textMedium}}>{t("referenceHelp")}</Text>
          <Button testID="reference-picker" label={t("referenceChoose")} variant="secondary" disabled={busy} onPress={chooseReference}/>
          {references.map(p=><View key={p.uri} style={{flexDirection:"row",gap:8}}>
            <Text style={{flex:1,color:colors.textHigh}} numberOfLines={1}>{p.name}</Text>
            <Pressable disabled={busy} onPress={()=>{setReferences(old=>old.filter(x=>x.uri!==p.uri));setReferenceRights(false);}}><Text style={{color:colors.aiAccent}}>{t("remove")}</Text></Pressable>
          </View>)}
          {references.length>0&&<Pressable accessibilityRole="checkbox" accessibilityState={{checked:referenceRights}} disabled={busy}
              onPress={()=>setReferenceRights(x=>!x)}>
              <Text style={{color:colors.textHigh}}>{referenceRights?"☑":"☐"} {t("referenceRights")}</Text>
            </Pressable>}
          {savedReferences.map(a=>
            <View key={a.id} style={{gap:6}}>
              <Pressable accessibilityRole="checkbox" accessibilityState={{checked:referenceIds.includes(a.id)}} disabled={busy} onPress={()=>{
                if(referenceIds.includes(a.id))setReferenceIds(old=>old.filter(x=>x!==a.id));
                else if(referenceIds.length+references.length>=3)setError(t("referenceLimit"));
                else setReferenceIds(old=>[...old,a.id]);
              }}>
                <Text style={{color:colors.textHigh}}>{referenceIds.includes(a.id)?"☑":"☐"} {a.filename}</Text>
              </Pressable>
              <Pressable disabled={busy} onPress={async()=>{try{await assetsApi.remove(a.id);setAssets(old=>old.filter(x=>x.id!==a.id));setSavedReferences(old=>old.filter(x=>x.id!==a.id));setReferenceIds(old=>old.filter(x=>x!==a.id));}catch(e){setError(message(e));}}}>
                <Text style={{color:colors.aiAccent}}>{t("remove")}</Text>
              </Pressable>
            </View>)}
          {(referenceIds.length>0||references.length>0)&&<Button label={t("referenceClear")} variant="secondary" disabled={busy} onPress={()=>{setReferenceIds([]);setReferences([]);setReferenceRights(false);}}/>}
        </View>
        <Text style={[typography.bodyMed,{color:colors.textHigh}]}>{t("idea")}</Text>
        <TextInput testID="create-idea" value={idea} onChangeText={setIdea} editable={!busy} multiline maxLength={1800} placeholder={t("placeholder")} placeholderTextColor={colors.textLow} style={{color:colors.textHigh,backgroundColor:colors.surface1,padding:16,borderRadius:14,minHeight:100,fontSize:17,textAlignVertical:"top"}}/>
        {Platform.OS==="ios"&&<VoiceInstruction projectId={id} disabled={!aiGranted||phase!==null||loading} onBusy={setVoiceBusy} onText={text=>setIdea(old=>(old.trim()?old.trim()+" "+text:text).slice(0,1800))}/>}
        <Text style={{color:colors.textMedium}}>{t("repurposeHint")}</Text>
        {clarification?.kind==="create"&&<View style={{padding:14,borderRadius:12,backgroundColor:colors.surface1,gap:6}}><Text style={{color:colors.textHigh,fontSize:16}}>{clarification.question}</Text><TextInput value={answer} onChangeText={setAnswer} editable={!busy} placeholder={t("answer")} placeholderTextColor={colors.textLow} style={{color:colors.textHigh,padding:12,fontSize:16,borderRadius:8,backgroundColor:colors.bg}}/><Button label={t("reply")} disabled={busy||!answer.trim()} onPress={()=>void answerQuestion()}/></View>}
        <Button testID="create-ai-button" label={t("automatic")} disabled={!aiGranted||busy||Boolean(references.length&&!referenceRights)} onPress={()=>create("ai")}/>
        <Button testID="create-basic-button" label={t("basic")} variant="secondary" disabled={busy} onPress={()=>create("basic")}/>
        <Text style={{color:colors.textMedium}}>{t("basicHelp")}</Text>
      </>}
      {variants.length>0&&<View style={{gap:8,padding:14,backgroundColor:colors.surface1,borderRadius:14}}>
        <Text style={{color:colors.textHigh,fontWeight:"600"}}>{t("alternateDrafts")}</Text>
        {state?.sequences.map(seq=><Pressable key={seq.id} disabled={busy} accessibilityRole="radio" accessibilityState={{checked:seq.id===currentSequenceId}} onPress={()=>void selectReel(seq.id)}>
          <Text style={{color:colors.textHigh,padding:8}}>{seq.id===currentSequenceId?"●":"○"} {seq.name}</Text>
        </Pressable>)}
      </View>}
      {reels.length>0&&<View style={{gap:10,padding:14,backgroundColor:colors.surface1,borderRadius:14}}>
        <Text style={[typography.h3,{color:colors.textHigh}]}>{t("repurposeReels")} ({reels.length}/{reels[0].metadata?.requested_count??reels.length})</Text>
        {reels.length<(reels[0].metadata?.requested_count??reels.length)&&<Text style={{color:colors.textMedium}}>{t("repurposeFewer")}</Text>}
        {reels.map(seq=>{const a=state?findArtifact(artifacts,state,seq.id):null;return <Pressable key={seq.id} disabled={busy} accessibilityRole="radio" accessibilityState={{checked:seq.id===currentSequenceId}} onPress={()=>void selectReel(seq.id)} style={{padding:12,borderRadius:10,backgroundColor:colors.bg,gap:4}}>
          <Text style={{color:colors.textHigh,fontWeight:"600"}}>{seq.id===currentSequenceId?"●":"○"} {t("repurposeReel")} {seq.metadata?.rank} {a?.download_url?"✓":a?.preview_url?"▶":""}</Text>
          <Text style={{color:colors.textMedium}} numberOfLines={3}>{seq.metadata?.hook}</Text>
          <Text style={{color:colors.textLow}}>{Math.round(seq.metadata?.edited_duration_sec??((seq.metadata?.source_end_sec??0)-(seq.metadata?.source_start_sec??0)))}s · {t("repurposeScore")} {seq.metadata?.editorial_score??0}/100</Text>
        </Pressable>;})}
        <Button label={t("repurposePreviewAll")} variant="secondary" disabled={busy} onPress={()=>void renderAllPreviews()}/>
        {batchProgress&&<Text style={{color:colors.textMedium}}>{batchProgress}</Text>}
      </View>}
      {phase&&<View style={{gap:10,alignItems:"center",padding:18}}><ActivityIndicator color={colors.aiAccent}/><Text style={{color:colors.textHigh}}>{t(phase)}{phase==="upload"&&uploadProgress!==null?" · "+Math.round(uploadProgress*100)+"%":""}</Text></View>}
      {error!==""&&<View testID="create-error" style={{padding:14,borderRadius:12,backgroundColor:colors.surface1,gap:6}}><Text style={{color:colors.danger}}>{t("retry")}</Text><Text selectable style={{color:colors.textMedium,fontSize:12}}>{error}</Text></View>}
      {hasEdit&&initialNotes.length>0&&<View testID="initial-edit-notes" style={{padding:12,gap:6,borderRadius:12,backgroundColor:colors.surface1}}>
        <Text style={[typography.bodyMed,{color:colors.textHigh}]}>{t("initialEditNotes")}</Text>
        {initialNotes.map((note,i)=>{const key=initialNoteKeys[note.code as keyof typeof initialNoteKeys];return <Text key={note.code+i} style={{color:colors.textMedium}}>{key?t(key):note.message}</Text>;})}
      </View>}
      {hasEdit&&!url&&!busy&&<Button label={t("preview")} onPress={()=>create("render")}/>}
      {url&&<>
        <View style={{height:360,backgroundColor:"#000",borderRadius:16,overflow:"hidden"}}>
          <VideoPreview key={`${result?.id}:${playbackRevision}`} url={url} protectedPreview={isPreview} />
        </View>
        <Button testID="refresh-playback" label={t("refreshPlayback")} variant="secondary" disabled={busy} onPress={()=>void refreshPlayback()}/>
        {isPreview?<><Text style={{color:colors.textMedium}}>{t("previewHelp")}</Text><Button testID="approve-final-export" label={t("approveExport")} disabled={busy||result?.qa_status==="failed"} onPress={()=>void approveExport()}/></>:<>{Platform.OS==="ios"&&<Button label={t("savePhotos")} disabled={busy||result?.qa_status==="failed"} onPress={()=>void saveOrShare("save")}/>}<Button label={t(Platform.OS==="web"?"watch":"shareVideo")} disabled={busy||result?.qa_status==="failed"} onPress={()=>void saveOrShare("share")}/></>}
        {result?.qa_report&&<View style={{padding:12,gap:8,borderRadius:12,backgroundColor:colors.surface1}}>
          <Text style={[typography.bodyMed,{color:result.qa_status==="failed"?colors.danger:colors.textHigh}]}>{t(result.qa_status==="passed"?"qualityPassed":result.qa_status==="failed"?"qualityFailed":"qualityReview")}</Text>
          {[...result.qa_report.issues].sort((a,b)=>Number(b.severity==="error")-Number(a.severity==="error")).slice(0,showAllQuality?undefined:8).map((issue,i)=>{
            const key=({"color.sample_shift":"colorDriftWarning","color.dolby_base_only":"colorDolbyWarning","color.hdr_normalized":"colorHdrWarning","color.source_tags_unknown":"colorUnknownWarning"} as Record<string,CopyKey>)[issue.code];
            return <View key={issue.code+i} style={{gap:3}}><Text style={{color:issue.severity==="error"?colors.danger:colors.textMedium}}>{key?t(key):issue.message}</Text>{!key&&issue.suggested_action&&<Text style={{color:colors.textLow,fontSize:12}}>{issue.suggested_action}</Text>}</View>;
          })}
          {isPreview&&result.qa_report.issues.some(issue=>issue.auto_fixable)&&<>
            <Button label={t("qualityRepair")} variant="secondary" disabled={busy} onPress={()=>void prepareQualityRepair()}/>
            <Text style={{color:colors.textMedium,fontSize:12}}>{t("repairConsent")}</Text>
            <Button label={t("autoRepair")} variant="secondary" disabled={busy} onPress={()=>void repairAndRecheck()}/>
          </>}
          {result.qa_report.issues.length>8&&<Button label={t(showAllQuality?"qualityShowLess":"qualityShowAll")} variant="secondary" onPress={()=>setShowAllQuality(v=>!v)}/>}

        </View>}
      </>}
      {hasEdit&&<>
        {history.length>0&&<View style={{gap:10,padding:14,borderRadius:12,backgroundColor:colors.surface1}}>
          <Text style={[typography.bodyMed,{color:colors.textHigh}]}>{t("editHistory")}</Text>
          {[...history].slice(0,8).reverse().map(item=><View key={item.id} style={{gap:6}}>
            <View style={{alignSelf:"flex-end",maxWidth:"90%",backgroundColor:colors.bg,padding:10,borderRadius:10}}>
              <Text style={{color:colors.textHigh}}>{item.instruction}</Text>
            </View>
            <View style={{alignSelf:"flex-start",maxWidth:"90%",padding:10,borderRadius:10}}>
              <Text style={{color:colors.textMedium}}>{item.localized_interpretation??item.summary}</Text>
              <Text style={{color:colors.textLow,fontSize:12}}>{item.status==="applied"?t("historyApplied"):item.status==="rejected"?t("historyRejected"):item.project_state_version===state?.version?t("historyReview"):t("historyStale")}</Text>
            </View>
          </View>)}
        </View>}
        <Text style={[typography.h3,{color:colors.textHigh}]}>{t("change")}</Text>
        <TextInput value={change} onChangeText={setChange} editable={!busy} placeholder={t("change")} placeholderTextColor={colors.textLow} style={{backgroundColor:colors.surface1,color:colors.textHigh,padding:16,borderRadius:12,fontSize:17}}/>
        {Platform.OS==="ios"&&<VoiceInstruction projectId={id} disabled={!aiGranted||phase!==null||loading} onBusy={setVoiceBusy} onText={text=>setChange(old=>(old.trim()?old.trim()+" "+text:text).slice(0,1200))}/>}
        {clarification?.kind==="change"&&<View style={{padding:14,borderRadius:12,backgroundColor:colors.surface1}}><Text style={{color:colors.textHigh,fontSize:16}}>{clarification.question}</Text><TextInput value={answer} onChangeText={setAnswer} editable={!busy} placeholder={t("answer")} placeholderTextColor={colors.textLow} style={{color:colors.textHigh,padding:12,fontSize:16,borderRadius:8,backgroundColor:colors.bg}}/><Button label={t("reply")} disabled={busy||!answer.trim()} onPress={()=>void answerQuestion()}/></View>}
        <Button label={t("proposal")} variant="secondary" disabled={busy||!change.trim()} onPress={()=>void prepareChange()}/>
        {proposal&&<View style={{gap:10,padding:14,backgroundColor:colors.surface1,borderRadius:12}}>{proposal.localized_interpretation&&<Text style={{color:colors.textHigh,fontSize:16}}>{proposal.localized_interpretation}</Text>}<Text style={{color:colors.textMedium}}>{proposal.summary}</Text>{proposal.operations.map(op=><Text key={op.id} style={{color:colors.textMedium,fontSize:13}}>{op.reason}</Text>)}<Button label={t("apply")} disabled={busy||!proposal.operations.length} onPress={applyChange}/></View>}
        <Button label={t("newVariant")} variant="secondary" disabled={busy} onPress={()=>void prepareChange("create new variant")}/>
        {undoVersion!==null&&<Button label={t("undo")} variant="secondary" disabled={busy} onPress={()=>void restoreReviewed("undo")}/>}
        {repairReview&&<><Text style={{color:colors.textMedium}}>{t("repairConsent")}</Text><Button label={t("autoRepair")} variant="secondary" disabled={busy} onPress={()=>void repairAndRecheck()}/></>}
        {redoReview&&<Text style={{color:colors.textMedium}}>{t("redoReview")}</Text>}
        {redoVersion!==null&&<Button label={t("redo")} variant="secondary" disabled={busy} onPress={()=>void restoreReviewed("redo")}/>}
      </>}
      {id&&<Button label={t("advanced")} variant="secondary" disabled={busy} onPress={()=>router.push(("/projects/"+id) as never)}/>}
      <Text style={{color:colors.textLow}}>{t("beta")}</Text>
    </ScrollView>
  </SafeAreaView>;
}
