import { useLocalSearchParams, useRouter, Redirect } from "expo-router";
import * as ImagePicker from "expo-image-picker";
import * as DocumentPicker from "expo-document-picker";
import { useEffect, useState } from "react";
import { ActivityIndicator, Alert, Linking, Pressable, ScrollView, Text, TextInput, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { useAuth } from "@/src/store/auth";
import { useLocale, type CopyKey } from "@/src/store/locale";
import { Button } from "@/src/components/ui/Button";
import { assetsApi, uploadBinary, type Asset } from "@/src/api/assets";
import { projectsApi } from "@/src/api/projects";
import { intelligenceApi, jobsApi } from "@/src/api/intelligence";
import { aiPlansApi } from "@/src/api/aiPlans";
import { projectStateApi, type ProjectState } from "@/src/api/projectState";
import { constrainedEditsApi, type ConstrainedEditProposal } from "@/src/api/constrainedEdits";
import { exportsApi, type ExportArtifact } from "@/src/api/exports";
import { api } from "@/src/api/client";
import { colors, spacing, typography } from "@/src/theme";
import { WebView } from "react-native-webview";

type Picked = { uri: string; name: string; mime: string; size: number; kind: "video" | "image" };
const pause = (ms:number) => new Promise<void>(resolve => setTimeout(resolve,ms));
function activeVideo(state:ProjectState) { return state.sequences.find(s=>s.id===state.active_sequence_id)?.tracks.find(t=>t.kind==="video"); }
function message(error:unknown) { return (error as {message?:string})?.message ?? String(error); }
async function waitJob(id:string) {
  for(let i=0;i<450;i++){ const job=await jobsApi.get(id); if(job.status==="succeeded")return; if(job.status==="failed")throw new Error(job.error_message??"Job failed"); await pause(2000); }
  throw new Error("Job still running; reopen this project to check its status.");
}
export default function CreateVideo() {
  const router=useRouter(); const params=useLocalSearchParams<{id?:string}>(); const { user,loading:authLoading }=useAuth(); const { locale,t,loading:localeLoading }=useLocale();
  const [id,setId]=useState<string|undefined>(params.id);
  const [picked,setPicked]=useState<Picked[]>([]); const [assets,setAssets]=useState<Asset[]>([]);
  const [idea,setIdea]=useState(""); const [change,setChange]=useState("");
  const [proposal,setProposal]=useState<ConstrainedEditProposal|null>(null);
  const [phase,setPhase]=useState<CopyKey|null>(null); const [error,setError]=useState("");
  const [result,setResult]=useState<ExportArtifact|null>(null); const [state,setState]=useState<ProjectState|null>(null);
  const [undoVersion,setUndoVersion]=useState<number|null>(null);
  const [loading,setLoading]=useState(Boolean(params.id));
  const busy=phase!==null||loading;
  useEffect(()=>{if(!params.id||!user)return; let live=true; const projectId=params.id;
    void Promise.all([assetsApi.list({project_id:projectId,limit:100}),projectStateApi.get(projectId),exportsApi.list(projectId),projectsApi.get(projectId)]).then(([a,s,e,p])=>{if(live){setAssets(a.items);setState(s);setIdea(p.prompt??"");setResult(e.find(x=>x.status==="completed"&&x.download_url&&x.project_state_version===s.version)??null);}}).catch(e=>{if(live)setError(message(e));}).finally(()=>{if(live)setLoading(false);});
    return()=>{live=false;};
  },[params.id,user]);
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
  async function render(projectId:string,s:ProjectState){
    setPhase("render"); setState(s); setResult(null);
    const queued=await exportsApi.create(projectId,{sequence_id:s.active_sequence_id,preset:"vertical_1080p"});
    await waitJob(queued.job_id);
    const done=await exportsApi.get(projectId,queued.id);
    if(done.status!=="completed"||!done.download_url)throw new Error("Video completed without a download URL.");
    setResult(done);
  }
  async function create(mode:"ai"|"basic"|"render"){
    if(busy)return;
    setError("");setProposal(null);setPhase("upload");
    try {
      let projectId=id;
      if(!projectId){
        if(!picked.some(x=>x.kind==="video"))throw new Error(t("needVideo"));
        const p=await projectsApi.create({title:t("draft")+" "+new Date().toLocaleDateString(),content_type:"vlog",creation_mode:"create_for_me",prompt:idea.trim()||undefined});
        projectId=p.id;setId(p.id);
      }
      for(const file of picked){
        const response=await fetch(file.uri); const blob=await response.blob();
        const ticket=await assetsApi.presign({filename:file.name,mime_type:file.mime,kind:file.kind,size_bytes:blob.size||file.size,project_id:projectId});
        if(!await uploadBinary(ticket.upload_url,ticket.upload_headers,blob))throw new Error("Upload failed: "+file.name);
        await assetsApi.confirm(ticket.asset_id);
        setPicked(old=>old.filter(x=>x.uri!==file.uri));
      }
      let list=(await assetsApi.list({project_id:projectId,limit:100})).items;
      for(const asset of list.filter(a=>a.processing_status!=="ready")){
        if(asset.processing_job_id)await waitJob(asset.processing_job_id);
      }
      list=(await assetsApi.list({project_id:projectId,limit:100})).items;
      setAssets(list);
      const videos=list.filter(a=>a.kind==="video"&&a.processing_status==="ready").sort((a,b)=>a.created_at.localeCompare(b.created_at));
      if(!videos.length)throw new Error(t("needVideo"));
      if(list.some(a=>a.processing_status!=="ready"&&(a.kind==="video"||a.kind==="image")))throw new Error("One or more media files could not be processed. Open advanced tools to remove failed files and retry.");
      let s=await projectStateApi.get(projectId);
      if(activeVideo(s)?.clips.length){await render(projectId,s);return;}
      if(mode==="render")throw new Error("No edit yet.");
      if(mode==="basic"){
        // Explicitly non-AI: append grounded, owned video clips in import order.
        // Versioned operations validate each asset; snapshots retain undo history.
        setPhase("plan");
        let remaining=45;
        for(let i=0;i<videos.length&&remaining>0;i++){
          const a=videos[i]; const seq=s.sequences.find(x=>x.id===s.active_sequence_id)!;
          const track=activeVideo(s)!;
          const seconds=Math.min(a.duration_sec??0,remaining,Math.max(1,45/videos.length));
          if(seconds<=0)continue;
          const ticks=Math.floor(seconds*seq.timebase.numerator/seq.timebase.denominator);
          if(ticks<1)continue;
          const start=track.clips.reduce((end,c)=>Math.max(end,c.timeline_start+c.duration),0);
          s=await api<ProjectState>("/projects/"+projectId+"/operations",{method:"POST",body:{expected_version:s.version,operation:"add_clip",payload:{sequence_id:seq.id,track_id:track.id,asset_id:a.id,timeline_start:start,duration:ticks,source_start:0,source_duration:ticks,metadata:{local_quick_cut:true}}}});
          setState(s);remaining-=seconds;
        }
      }else{
        setPhase("analyze");
        for(const a of list.filter(x=>x.processing_status==="ready"&&(x.kind==="video"||x.kind==="image"))){
          const existing=await intelligenceApi.get(a.id).catch(()=>null);
          if(existing?.status!=="completed"){const job=await intelligenceApi.analyze(a.id);await waitJob(job.job_id);}
        }
        setPhase("plan");
        const plan=await aiPlansApi.create(projectId,{objective:idea.trim()||undefined,director_mode:videos.length>2?"multi_asset":"standard",target_duration_sec:45,max_clips:12,include_captions:true,remove_dead_air:true,smart_reframe:true,music_ducking:true});
        // The user's Create action authorizes initial draft only. Never replace an existing timeline.
        s=await aiPlansApi.apply(projectId,plan.id,{expected_version:plan.project_state_version,replace_existing_video_clips:false});
        setState(s);
      }
      await render(projectId,s);
    } catch(e){setError(message(e));} finally{setPhase(null);}
  }
  async function prepareChange(){
    if(!id||!change.trim()||busy)return;
    setError("");setPhase("plan");setProposal(null);
    try{setProposal(await constrainedEditsApi.create(id,{instruction:change.trim(),locale:locale??undefined}));}catch(e){setError(message(e));}finally{setPhase(null);}
  }
  async function applyChange(){
    if(!id||!proposal||busy)return;
    setError("");setPhase("plan");
    try{const s=await constrainedEditsApi.apply(id,proposal.id,{expected_version:proposal.project_state_version});setUndoVersion(proposal.project_state_version);setProposal(null);setChange("");await render(id,s);}catch(e){setError(message(e));}finally{setPhase(null);}
  }
  async function undo(){
    if(!id||undoVersion===null||busy||!state)return;
    setError("");setPhase("plan");
    try{const s=await api<ProjectState>("/projects/"+id+"/versions/"+undoVersion+"/restore",{method:"POST",body:{expected_version:state.version}});setUndoVersion(null);await render(id,s);}catch(e){setError(message(e));}finally{setPhase(null);}
  }
  if(authLoading||localeLoading)return <ActivityIndicator/>;
  if(!user)return <Redirect href="/"/>;
  if(!locale)return <Redirect href="/language"/>;
  const hasEdit=Boolean(state&&activeVideo(state)?.clips.length);
  const url=result?.download_url;
  return <SafeAreaView style={{flex:1,backgroundColor:colors.bg}}>
    <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{padding:spacing.screenPadding,gap:16,paddingBottom:40}}>
      <Pressable onPress={()=>router.back()}><Text style={{color:colors.aiAccent}}>‹ {t("back")}</Text></Pressable>
      <Text style={[typography.h1,{color:colors.textHigh}]}>{url?t("ready"):t("newVideo")}</Text>
      {loading?<ActivityIndicator/>:null}
      {!hasEdit&&<>
        <Button testID="create-media-picker" label={t("add")} variant="secondary" disabled={busy} onPress={choose}/>
        <Button label={t("files")} variant="secondary" disabled={busy} onPress={chooseFiles}/>
        {picked.map((p,i)=><View key={p.uri+i} style={{flexDirection:"row",gap:12,alignItems:"center"}}><Text style={{flex:1,color:colors.textHigh}} numberOfLines={1}>{i+1}. {p.name}</Text><Pressable disabled={busy} onPress={()=>setPicked(old=>old.filter((_,index)=>index!==i))}><Text style={{color:colors.aiAccent}}>{t("remove")}</Text></Pressable></View>)}
        {assets.map(a=><Text key={a.id} style={{color:colors.textMedium}}>✓ {a.filename}</Text>)}
        <Text style={[typography.bodyMed,{color:colors.textHigh}]}>{t("idea")}</Text>
        <TextInput testID="create-idea" value={idea} onChangeText={setIdea} editable={!busy} multiline maxLength={1800} placeholder={t("placeholder")} placeholderTextColor={colors.textLow} style={{color:colors.textHigh,backgroundColor:colors.surface1,padding:16,borderRadius:14,minHeight:100,fontSize:17,textAlignVertical:"top"}}/>
        <Button testID="create-ai-button" label={t("automatic")} disabled={busy} onPress={()=>create("ai")}/>
        <Button testID="create-basic-button" label={t("basic")} variant="secondary" disabled={busy} onPress={()=>create("basic")}/>
        <Text style={{color:colors.textMedium}}>{t("basicHelp")}</Text>
      </>}
      {phase&&<View style={{gap:10,alignItems:"center",padding:18}}><ActivityIndicator color={colors.aiAccent}/><Text style={{color:colors.textHigh}}>{t(phase)}</Text></View>}
      {error!==""&&<View style={{padding:14,borderRadius:12,backgroundColor:colors.surface1,gap:6}}><Text style={{color:colors.danger}}>{t("retry")}</Text><Text selectable style={{color:colors.textMedium,fontSize:12}}>{error}</Text></View>}
      {hasEdit&&!url&&!busy&&<Button label={t("preview")} onPress={()=>create("render")}/>}
      {url&&<>
        <View style={{height:360,backgroundColor:"#000",borderRadius:16,overflow:"hidden"}}>
          <WebView source={{html:'<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><body style="margin:0;background:black;display:flex;align-items:center;height:100vh"><video controls playsinline style="width:100%;max-height:100%" src="'+url.replace(/&/g,"&amp;").replace(/"/g,"&quot;").replace(/</g,"&lt;")+'"></video></body>'}} originWhitelist={["*"]} allowsInlineMediaPlayback mediaPlaybackRequiresUserAction scrollEnabled={false} style={{backgroundColor:"#000"}}/>
        </View>
        <Button label={t("watch")} onPress={()=>void Linking.openURL(url).catch(()=>Alert.alert(t("retry")))}/>
        {result?.qa_status==="failed"&&<Text style={{color:colors.danger}}>{t("retry")} (quality check failed)</Text>}
      </>}
      {hasEdit&&<>
        <Text style={[typography.h3,{color:colors.textHigh}]}>{t("change")}</Text>
        <TextInput value={change} onChangeText={setChange} editable={!busy} placeholder={t("change")} placeholderTextColor={colors.textLow} style={{backgroundColor:colors.surface1,color:colors.textHigh,padding:16,borderRadius:12,fontSize:17}}/>
        <Button label={t("proposal")} variant="secondary" disabled={busy||!change.trim()} onPress={prepareChange}/>
        {proposal&&<View style={{gap:10,padding:14,backgroundColor:colors.surface1,borderRadius:12}}>{proposal.localized_interpretation&&<Text style={{color:colors.textHigh,fontSize:16}}>{proposal.localized_interpretation}</Text>}<Text style={{color:colors.textMedium}}>{proposal.summary}</Text><Button label={t("apply")} disabled={busy||!proposal.operations.length} onPress={applyChange}/></View>}
        {undoVersion!==null&&<Button label={t("undo")} variant="secondary" disabled={busy} onPress={undo}/>}
      </>}
      {id&&<Button label={t("advanced")} variant="secondary" disabled={busy} onPress={()=>router.push(("/projects/"+id) as never)}/>}
      <Text style={{color:colors.textLow}}>{t("beta")}</Text>
    </ScrollView>
  </SafeAreaView>;
}
