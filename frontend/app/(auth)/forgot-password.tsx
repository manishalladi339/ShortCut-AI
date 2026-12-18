import { useRouter } from "expo-router";
import { useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { useLocale } from "@/src/store/locale";
import { authApi } from "@/src/api/auth";
import { Button } from "@/src/components/ui/Button";
import { Input } from "@/src/components/ui/Input";
import { colors, spacing, typography } from "@/src/theme";

export default function ForgotPassword() {
  const router = useRouter();
  const { t } = useLocale();
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);

  async function submit() {
    setBusy(true);
    try {
      await authApi.forgotPassword(email.trim().toLowerCase());
      setSent(true);
    } catch {
      setSent(true); // always show success per security policy
    } finally {
      setBusy(false);
    }
  }

  return (
    <SafeAreaView style={styles.root} edges={["top", "bottom"]}>
      <ScrollView contentContainerStyle={styles.scroll}>
        <Pressable onPress={() => router.back()} style={styles.back} testID="forgot-back">
          <Text style={[typography.body, { color: colors.textMedium }]}>{t("back")}</Text>
        </Pressable>
        <Text style={[typography.h2, { color: colors.textHigh }]} testID="forgot-title">
          {t("reset")}
        </Text>
        <Text style={[typography.body, { color: colors.textMedium, marginBottom: spacing.xxl }]}>
          {t("resetHint")}
        </Text>
        {sent ? (
          <View>
            <Text style={[typography.body, { color: colors.success }]} testID="forgot-success">
              {t("resetSent")}
            </Text>
            <Button
              label={t("signIn")}
              variant="secondary"
              onPress={() => router.replace("/(auth)/sign-in")}
              style={{ marginTop: spacing.xl }}
              testID="forgot-back-to-signin"
            />
          </View>
        ) : (
          <View style={{ gap: spacing.lg }}>
            <Input
              label={t("email")}
              value={email}
              onChangeText={setEmail}
              keyboardType="email-address"
              autoCapitalize="none"
              autoComplete="email"
              testID="forgot-email-input"
              placeholder="you@example.com"
            />
            <Button label={t("sendReset")} onPress={submit} loading={busy} testID="forgot-submit-button" />
          </View>
        )}
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bg },
  scroll: { paddingHorizontal: spacing.screenPadding, paddingTop: spacing.lg, paddingBottom: spacing.xxxl },
  back: { paddingVertical: spacing.sm, marginBottom: spacing.lg },
});
