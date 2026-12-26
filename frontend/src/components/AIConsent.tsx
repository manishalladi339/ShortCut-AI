import { useEffect, useState } from "react";
import { Text, View } from "react-native";
import { api } from "@/src/api/client";
import { Button } from "@/src/components/ui/Button";
import { useLocale } from "@/src/store/locale";
import { colors, typography } from "@/src/theme";

type Status={version:string;granted:boolean};
export default function AIConsent({userId,onStatus,disabled=false,showGranted=false}:{
  userId:string;onStatus?:(granted:boolean)=>void;disabled?:boolean;showGranted?:boolean;
}){
  const {t}=useLocale();
  const [status,setStatus]=useState<Status|null>(null);
  const [pending,setPending]=useState(false);
  const [error,setError]=useState(false);
  const [revision,setRevision]=useState(0);
  useEffect(()=>{
    let live=true;
    setStatus(null);setError(false);onStatus?.(false);
    void api<Status>("/auth/ai-consent").then(next=>{
      if(live){setStatus(next);onStatus?.(next.granted);}
    }).catch(()=>{if(live)setError(true);});
    return()=>{live=false;};
    // Account changes or explicit retries reload the server-owned permission.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  },[userId,revision]);
  async function choose(granted:boolean){
    if(!status||pending||disabled)return;
    setPending(true);setError(false);
    try{
      const next=await api<Status>("/auth/ai-consent",{method:"PUT",body:{version:status.version,granted}});
      setStatus(next);onStatus?.(next.granted);
    }catch{setError(true);}finally{setPending(false);}
  }
  if(status?.granted&&!showGranted&&!error)return null;
  return <View testID="ai-processing-consent" style={{padding:14,gap:10,borderRadius:12,backgroundColor:colors.surface1}}>
    <Text style={[typography.bodyMed,{color:colors.textHigh}]}>{t("aiPermissionTitle")}</Text>
    <Text style={{color:colors.textMedium}}>{t("aiPermissionNotice")}</Text>
    {status?.granted?<><Text style={{color:colors.textHigh}}>{t("aiPermissionGranted")}</Text><Button label={t("aiPermissionRevoke")} disabled={disabled||pending} variant="secondary" onPress={()=>void choose(false)}/></>:<Button testID="ai-consent-allow" label={t("aiPermissionAllow")} disabled={disabled||pending||!status} onPress={()=>void choose(true)}/>}
    {!status?.granted&&<Text style={{color:colors.textMedium,fontSize:12}}>{t("aiPermissionOptional")}</Text>}
    {error&&<Button label={t("retry")} variant="secondary" disabled={disabled||pending} onPress={()=>setRevision(v=>v+1)}/>}
  </View>;
}
