import { useEffect, useRef, useState } from "react";
import { AppState, Platform, Text, View } from "react-native";
import { AudioModule, RecordingPresets, setAudioModeAsync, useAudioRecorder } from "expo-audio";
import * as fs from "expo-file-system/legacy";
import { Button } from "@/src/components/ui/Button";
import { useLocale } from "@/src/store/locale";
import { colors } from "@/src/theme";
import { transcribeVoiceFile } from "@/src/api/client";

type Props={projectId?:string;disabled:boolean;onText:(text:string)=>void;onBusy:(busy:boolean)=>void};
export default function VoiceInstruction({projectId,disabled,onText,onBusy}:Props){
  const {t}=useLocale();
  const recorder=useAudioRecorder(RecordingPresets.HIGH_QUALITY);
  const [phase,setPhase]=useState<"idle"|"recording"|"ready"|"transcribing">("idle");
  const [error,setError]=useState("");
  const busyRef=useRef(false);
  const uri=useRef<string|null>(null);
  const recording=useRef(false);
  const live=useRef(true);
  const timer=useRef<ReturnType<typeof setTimeout>|null>(null);
  const busyCallback=useRef(onBusy);
  busyCallback.current=onBusy;
  function clearTimer(){if(timer.current){clearTimeout(timer.current);timer.current=null;}}
  async function stop(discard=false){
    if(!recording.current)return;
    recording.current=false;clearTimer();
    try{
      await recorder.stop();
      uri.current=recorder.uri;
      if(discard||!live.current){if(uri.current)await fs.deleteAsync(uri.current,{idempotent:true});uri.current=null;}
      if(live.current)setPhase(uri.current?"ready":"idle");
    }catch(e){if(live.current){setError(String(e));setPhase("idle");}}
    finally{await setAudioModeAsync({allowsRecording:false}).catch(()=>{});busyRef.current=false;if(live.current)busyCallback.current(false);}
  }
  useEffect(()=>{
    live.current=true;
    const listener=AppState.addEventListener("change",state=>{if(state!=="active"&&recording.current)void stop(true);});
    return()=>{live.current=false;listener.remove();clearTimer();if(recording.current)void stop(true);
      else if(uri.current)void fs.deleteAsync(uri.current,{idempotent:true}).catch(()=>{});
      busyCallback.current(false);};
    // Native recorder is stable for this mounted component.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  },[]);
  async function start(){
    if(disabled||busyRef.current)return;
    busyRef.current=true;onBusy(true);setError("");
    try{
      if(!(await AudioModule.requestRecordingPermissionsAsync()).granted)throw new Error(t("micDenied"));
      if(!live.current||AppState.currentState!=="active")throw new Error(t("retry"));
      await setAudioModeAsync({allowsRecording:true,playsInSilentMode:true});
      await recorder.prepareToRecordAsync();
      if(!live.current||AppState.currentState!=="active")throw new Error(t("retry"));
      recorder.record();recording.current=true;setPhase("recording");
      timer.current=setTimeout(()=>void stop(),40000);
    }catch(e){await setAudioModeAsync({allowsRecording:false}).catch(()=>{});busyRef.current=false;if(live.current){setPhase("idle");onBusy(false);setError((e as Error).message??String(e));}}
  }
  async function discard(){
    if(uri.current)await fs.deleteAsync(uri.current,{idempotent:true}).catch(()=>{});
    uri.current=null;setPhase("idle");
  }
  async function transcribe(){
    if(!uri.current||busyRef.current||disabled)return;
    busyRef.current=true;onBusy(true);setPhase("transcribing");setError("");
    const file=uri.current;
    try{
      const result=await transcribeVoiceFile(file,projectId);
      if(live.current)onText(result.text);
    }catch(e){if(live.current)setError((e as Error).message??String(e));}
    finally{await fs.deleteAsync(file,{idempotent:true}).catch(()=>{});uri.current=null;busyRef.current=false;if(live.current){setPhase("idle");onBusy(false);}}
  }
  if(Platform.OS!=="ios")return null;
  return <View style={{gap:6}}>
    {phase==="idle"&&<Button label={t("recordInstruction")} variant="secondary" disabled={disabled} onPress={()=>void start()}/>}
    {phase==="recording"&&<Button label={t("stopRecording")} onPress={()=>void stop()}/>}
    {phase==="ready"&&<><Button label={t("transcribeRecording")} disabled={disabled} onPress={()=>void transcribe()}/><Button label={t("discardRecording")} variant="secondary" disabled={disabled} onPress={()=>void discard()}/></>}
    {phase==="transcribing"&&<Text style={{color:colors.textMedium}}>{t("transcribingVoice")}</Text>}
    {error!==""&&<Text style={{color:colors.danger}}>{error}</Text>}
    {phase==="ready"&&<Text style={{color:colors.textMedium}}>{t("voiceReviewHelp")}</Text>}
  </View>;
}
