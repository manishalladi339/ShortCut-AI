import { useRouter, useFocusEffect } from "expo-router";
import { useCallback, useState } from "react";
import { ActivityIndicator, Pressable, ScrollView, Text } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { Button } from "@/src/components/ui/Button";
import { useLocale } from "@/src/store/locale";
import { projectsApi, type Project } from "@/src/api/projects";
import { colors, typography, spacing } from "@/src/theme";
export default function Studio() {
  const router = useRouter(); const { t } = useLocale();
  const [items, setItems] = useState<Project[]>([]); const [loading,setLoading] = useState(true); const [error,setError] = useState(false);
  useFocusEffect(useCallback(() => { let live=true; setLoading(true); setError(false); void projectsApi.list().then(r=>{if(live)setItems(r.items);}).catch(()=>{if(live)setError(true);}).finally(()=>{if(live)setLoading(false);});return()=>{live=false;};},[]));
  return <SafeAreaView style={{flex:1,backgroundColor:colors.bg}}><ScrollView contentContainerStyle={{padding:spacing.screenPadding,paddingBottom:120,gap:16}}>
    <Text style={[typography.h1,{color:colors.textHigh}]}>{t("myVideos")}</Text>
    <Button label={t("newVideo")} onPress={()=>router.push("/create")}/>
    {loading?<ActivityIndicator/>:error?<Text style={{color:colors.danger}}>{t("retry")}</Text>:items.length===0?<Text style={{color:colors.textMedium}}>{t("empty")}</Text>:items.map(p=><Pressable key={p.id} onPress={()=>router.push({pathname:"/create",params:{id:p.id}})} style={{backgroundColor:colors.surface1,padding:18,borderRadius:12}}><Text style={[typography.bodyMed,{color:colors.textHigh}]}>{p.title}</Text></Pressable>)}
  </ScrollView></SafeAreaView>;
}
