import { useRouter } from "expo-router";
import { useState } from "react";
import {
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { Button } from "@/src/components/ui/Button";
import { Input } from "@/src/components/ui/Input";
import { useLocale } from "@/src/store/locale";
import { useAuth } from "@/src/store/auth";
import { colors, spacing, typography } from "@/src/theme";

export default function SignUp() {
  const router = useRouter();
  const { signup } = useAuth();
  const { t } = useLocale();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [accepted, setAccepted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function submit() {
    setErr(null);
    if (password.length < 8) {
      setErr(t("passLength"));
      return;
    }
    if (!accepted) {
      setErr(t("acceptRequired"));
      return;
    }
    setBusy(true);
    try {
      await signup(email.trim().toLowerCase(), password, name.trim(), accepted);
      router.replace("/(tabs)/dashboard");
    } catch (e: any) {
      setErr(t("retry"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <SafeAreaView style={styles.root} edges={["top", "bottom"]}>
      <KeyboardAvoidingView
        behavior={Platform.OS === "ios" ? "padding" : "height"}
        style={{ flex: 1 }}
        keyboardVerticalOffset={Platform.OS === "ios" ? 0 : 24}
      >
        <ScrollView contentContainerStyle={styles.scroll} keyboardShouldPersistTaps="handled">
          <Pressable onPress={() => router.back()} style={styles.back} testID="signup-back">
            <Text style={[typography.body, { color: colors.textMedium }]}>{t("back")}</Text>
          </Pressable>
          <Text style={[typography.h2, { color: colors.textHigh }]} testID="signup-title">
            {t("createAccount")}
          </Text>
          <Text style={[typography.body, { color: colors.textMedium, marginBottom: spacing.xxl }]}>
            {t("beta")}
          </Text>
          <View style={{ gap: spacing.lg }}>
            <Input
              label={t("name")}
              value={name}
              onChangeText={setName}
              autoCapitalize="words"
              autoComplete="name"
              testID="auth-name-input"
              placeholder={t("name")}
            />
            <Input
              label={t("email")}
              value={email}
              onChangeText={setEmail}
              autoCapitalize="none"
              keyboardType="email-address"
              autoComplete="email"
              testID="auth-email-input"
              placeholder="you@example.com"
            />
            <Input
              label={t("password")}
              value={password}
              onChangeText={setPassword}
              secureTextEntry
              autoComplete="new-password"
              testID="auth-password-input"
              placeholder={t("passLength")}
            />

            <View style={styles.consentRow}>
              <Switch
                value={accepted}
                onValueChange={setAccepted}
                testID="signup-terms-switch"
              />
              <Text style={[typography.caption, { color: colors.textMedium, flex: 1 }]}>
                {t("consent")}{" "}
                <Text
                  style={styles.link}
                  onPress={() => router.push("/legal/terms" as any)}
                >
                  {t("terms")}
                </Text>{" · "}
                
                <Text
                  style={styles.link}
                  onPress={() => router.push("/legal/privacy" as any)}
                >
                  {t("privacy")}
                </Text>
                .
              </Text>
            </View>

            {err ? (
              <Text style={[typography.caption, { color: colors.danger }]} testID="signup-error">
                {err}
              </Text>
            ) : null}
            <Button
              label={t("createAccount")}
              onPress={submit}
              loading={busy}
              testID="auth-signup-submit-button"
            />
            <Pressable
              onPress={() => router.replace("/(auth)/sign-in")}
              testID="signup-go-signin"
              style={{ alignSelf: "center", marginTop: spacing.md }}
            >
              <Text style={[typography.body, { color: colors.textMedium }]}>
                {t("haveAccount")} <Text style={{ color: colors.primary }}>{t("signIn")}</Text>
              </Text>
            </Pressable>
          </View>
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bg },
  scroll: { paddingHorizontal: spacing.screenPadding, paddingTop: spacing.lg, paddingBottom: spacing.xxxl },
  back: { paddingVertical: spacing.sm, marginBottom: spacing.lg },
  consentRow: { flexDirection: "row", alignItems: "center", gap: spacing.sm },
  link: { color: colors.aiAccent, textDecorationLine: "underline" },
});
