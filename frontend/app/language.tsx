import { useRouter } from "expo-router";
import { useState } from "react";
import { Pressable, ScrollView, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { locales, useLocale, type Locale } from "@/src/store/locale";
import { Button } from "@/src/components/ui/Button";
import { colors, spacing, typography } from "@/src/theme";

export default function Language() {
  const router = useRouter();
  const { locale, setLocale } = useLocale();
  const [chosen, setChosen] = useState<Locale>(locale ?? "en");
  const [busy, setBusy] = useState(false);
  const [error,setError]=useState(false);
  return <SafeAreaView style={{ flex: 1, backgroundColor: colors.bg }}>
    <ScrollView contentContainerStyle={{ padding: spacing.screenPadding, gap: 12 }}>
      <Text style={[typography.h1, { color: colors.textHigh }]}>ShortCut AI</Text>
      <Text style={[typography.body, { color: colors.textMedium }]}>Choose your language · अपनी भाषा चुनें · మీ భాష ఎంచుకోండి · உங்கள் மொழி · ನಿಮ್ಮ ಭಾಷೆ · നിങ്ങളുടെ ഭാഷ</Text>
      {locales.map(([id, name]) => <Pressable key={id} testID={"language-"+id} accessibilityRole="radio" accessibilityState={{ checked: chosen === id }} onPress={() => setChosen(id)} style={{ padding: 18, borderRadius: 16, borderWidth: 1, borderColor: chosen === id ? colors.aiAccent : colors.border, backgroundColor: colors.surface1 }}>
        <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between" }}>
          <Text style={[typography.h3, { color: colors.textHigh }]}>{name}</Text>
          <Text style={{ color: colors.aiAccent }}>{chosen === id ? "✓" : "○"}</Text>
        </View>
      </Pressable>)}
      <Button testID="language-continue" label={["Continue","आगे बढ़ें","కొనసాగించండి","தொடரலாம்","ಮುಂದೆ ಹೋಗಿ","തുടരാം"][locales.findIndex(([id]) => id === chosen)]} loading={busy} onPress={async () => { setBusy(true); setError(false); try { await setLocale(chosen); router.replace("/"); } catch { setError(true); } finally { setBusy(false); } }} />
      {error&&<Text style={{color:colors.danger}}>Could not save language. Please try again. / మళ్లీ ప్రయత్నించండి.</Text>}
    </ScrollView>
  </SafeAreaView>;
}
