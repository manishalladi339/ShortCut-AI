import { useRouter, useFocusEffect } from "expo-router";
import { useCallback, useState } from "react";
import { Pressable, ScrollView, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { Ionicons } from "@expo/vector-icons";
import { useLocale } from "@/src/store/locale";
import { projectsApi, type Project } from "@/src/api/projects";
import { colors, typography, spacing } from "@/src/theme";
export default function Dashboard() {
  const router = useRouter();
  const { t } = useLocale();
  const [items, setItems] = useState<Project[]>([]);
  useFocusEffect(useCallback(() => { let live = true; void projectsApi.recent().then(p => { if (live) setItems(p); }).catch(() => {}); return () => { live = false; }; }, []));
  return <SafeAreaView style={{ flex: 1, backgroundColor: colors.bg }}>
    <ScrollView contentContainerStyle={{ padding: spacing.screenPadding, paddingBottom: 120, gap: 18 }}>
      <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center" }}>
        <Text style={[typography.h2, { color: colors.textHigh }]}>ShortCut AI</Text>
        <Pressable onPress={() => router.push("/language")} accessibilityLabel={t("language")}><Ionicons name="globe-outline" size={26} color={colors.aiAccent} /></Pressable>
      </View>
      <Text style={[typography.h1, { color: colors.textHigh }]}>{t("greeting")}</Text>
      <Pressable onPress={() => router.push("/create")} style={{ padding: 28, borderRadius: 22, gap: 14, alignItems: "center", backgroundColor: colors.surface1, borderWidth: 1, borderColor: colors.aiAccent }} testID="dashboard-new-project">
        <Ionicons name="add-circle" size={56} color={colors.aiAccent} />
        <Text style={[typography.h2, { color: colors.textHigh, textAlign: "center" }]}>{t("newVideo")}</Text>
        <Text style={[typography.body, { color: colors.textMedium, textAlign: "center" }]}>{t("add")}</Text>
      </Pressable>
      <Text style={[typography.h3, { color: colors.textHigh }]}>{t("myVideos")}</Text>
      {items.length === 0 && <Text style={{ color: colors.textMedium }}>{t("empty")}</Text>}
      {items.map(p => <Pressable key={p.id} onPress={() => router.push({ pathname: "/create", params: { id: p.id } })} style={{ padding: 16, borderRadius: 14, backgroundColor: colors.surface1, flexDirection: "row", alignItems: "center", gap: 12 }}>
        <Ionicons name="film-outline" size={26} color={colors.aiAccent} /><Text style={{ color: colors.textHigh, flex: 1, fontSize: 16 }}>{p.title}</Text><Ionicons name="chevron-forward" color={colors.textMedium} size={20} />
      </Pressable>)}
      <Text style={{ color: colors.textLow }}>{t("beta")}</Text>
    </ScrollView>
  </SafeAreaView>;
}
