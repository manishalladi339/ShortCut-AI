import { useRouter } from "expo-router";
import { Pressable, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { Button } from "@/src/components/ui/Button";
import { useLocale } from "@/src/store/locale";
import { colors, spacing, typography } from "@/src/theme";
export default function Welcome() {
  const router = useRouter();
  const { t } = useLocale();
  return <SafeAreaView style={{ flex: 1, backgroundColor: colors.bg, padding: spacing.screenPadding }}>
    <Pressable onPress={() => router.push("/language")}><Text style={{ color: colors.aiAccent, textAlign: "right" }}>{t("language")}</Text></Pressable>
    <View style={{ flex: 1, justifyContent: "center", gap: spacing.lg }}>
      <Text style={[typography.h1, { color: colors.textHigh }]}>ShortCut AI</Text>
      <Text style={[typography.h2, { color: colors.textHigh }]} testID="welcome-title">{t("welcome")}</Text>
      <Text style={[typography.body, { color: colors.textMedium }]} testID="welcome-subtitle">{t("subtitle")}</Text>
    </View>
    <View style={{ gap: spacing.md }}>
      <Button label={t("createAccount")} onPress={() => router.push("/(auth)/sign-up")} testID="welcome-signup-button" />
      <Button label={t("haveAccount")} variant="secondary" onPress={() => router.push("/(auth)/sign-in")} testID="welcome-signin-button" />
      <Text style={{ color: colors.textLow }}>{t("beta")}</Text>
    </View>
  </SafeAreaView>;
}
