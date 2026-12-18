import * as Google from "expo-auth-session/providers/google";
import { useRouter } from "expo-router";
import * as WebBrowser from "expo-web-browser";
import { useCallback, useEffect, useState } from "react";
import {
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { Button } from "@/src/components/ui/Button";
import { Input } from "@/src/components/ui/Input";
import { useLocale } from "@/src/store/locale";
import { useAuth } from "@/src/store/auth";
import { colors, spacing, typography } from "@/src/theme";

WebBrowser.maybeCompleteAuthSession();

const GOOGLE_IDS = {
  webClientId: process.env.EXPO_PUBLIC_GOOGLE_WEB_CLIENT_ID,
  iosClientId: process.env.EXPO_PUBLIC_GOOGLE_IOS_CLIENT_ID,
  androidClientId: process.env.EXPO_PUBLIC_GOOGLE_ANDROID_CLIENT_ID,
};

function googleConfigured(): boolean {
  if (Platform.OS === "web") return Boolean(GOOGLE_IDS.webClientId);
  if (Platform.OS === "ios") return Boolean(GOOGLE_IDS.iosClientId);
  if (Platform.OS === "android") return Boolean(GOOGLE_IDS.androidClientId);
  return false;
}

function GoogleButton({
  busy,
  onToken,
  onError,
}: {
  busy: boolean;
  onToken: (token: string) => Promise<void>;
  onError: (message: string) => void;
}) {
  const { t } = useLocale();
  const [request, response, promptAsync] = Google.useIdTokenAuthRequest({
    webClientId: GOOGLE_IDS.webClientId,
    iosClientId: GOOGLE_IDS.iosClientId,
    androidClientId: GOOGLE_IDS.androidClientId,
    selectAccount: true,
  });

  useEffect(() => {
    if (!response) return;
    if (response.type !== "success") {
      if (response.type === "error") onError("Google sign-in failed");
      return;
    }
    const params = response.params as Record<string, string | undefined>;
    const idToken = params.id_token ?? response.authentication?.idToken ?? undefined;
    if (!idToken) {
      onError("Google did not return an identity token");
      return;
    }
    onToken(idToken).catch((e: any) =>
      onError(e?.message ?? "Google sign-in failed"),
    );
  }, [response, onToken, onError]);

  return (
    <Button
      label={t("google")}
      variant="secondary"
      disabled={!request || busy}
      onPress={() => promptAsync()}
      testID="auth-google-login-button"
    />
  );
}

export default function SignIn() {
  const router = useRouter();
  const { signin, google } = useAuth();
  const { t } = useLocale();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function submit() {
    setErr(null);
    setBusy(true);
    try {
      await signin(email.trim().toLowerCase(), password);
      router.replace("/(tabs)/dashboard");
    } catch (e: any) {
      setErr(t("retry"));
    } finally {
      setBusy(false);
    }
  }

  const loginWithGoogle = useCallback(async (idToken: string) => {
    setErr(null);
    setBusy(true);
    try {
      await google(idToken, true);
      router.replace("/(tabs)/dashboard");
    } finally {
      setBusy(false);
    }
  }, [google, router]);

  return (
    <SafeAreaView style={styles.root} edges={["top", "bottom"]}>
      <KeyboardAvoidingView
        behavior={Platform.OS === "ios" ? "padding" : "height"}
        style={{ flex: 1 }}
        keyboardVerticalOffset={Platform.OS === "ios" ? 0 : 24}
      >
        <ScrollView
          contentContainerStyle={styles.scroll}
          keyboardShouldPersistTaps="handled"
          showsVerticalScrollIndicator={false}
        >
          <Pressable onPress={() => router.back()} style={styles.back} testID="signin-back">
            <Text style={[typography.body, { color: colors.textMedium }]}>{t("back")}</Text>
          </Pressable>
          <Text style={[typography.h2, { color: colors.textHigh }]} testID="signin-title">
            {t("signIn")}
          </Text>
          <Text style={[typography.body, { color: colors.textMedium, marginBottom: spacing.xxl }]}>
            {t("subtitle")}
          </Text>
          <View style={{ gap: spacing.lg }}>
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
              autoComplete="password"
              testID="auth-password-input"
              placeholder="••••••••"
            />
            <Pressable
              onPress={() => router.push("/(auth)/forgot-password")}
              testID="signin-forgot-link"
              style={{ alignSelf: "flex-end" }}
            >
              <Text style={[typography.caption, { color: colors.aiAccent }]}>{t("forgot")}</Text>
            </Pressable>
            {err ? (
              <Text style={[typography.caption, { color: colors.danger }]} testID="signin-error">
                {err}
              </Text>
            ) : null}
            <Button label={t("signIn")} onPress={submit} loading={busy} testID="auth-signin-submit-button" />
            {googleConfigured() ? (
              <>
                <View style={styles.divider}>
                  <View style={styles.line} />
                  <Text style={[typography.caption, { color: colors.textLow, marginHorizontal: 12 }]}>
                    or continue with
                  </Text>
                  <View style={styles.line} />
                </View>
                <Text style={[typography.caption, styles.googleConsent]}>
                  By continuing with Google, you agree to the{" "}
                  <Text
                    style={styles.link}
                    onPress={() => router.push("/legal/terms" as any)}
                  >
                    Terms of Service
                  </Text>{" "}
                  and{" "}
                  <Text
                    style={styles.link}
                    onPress={() => router.push("/legal/privacy" as any)}
                  >
                    Privacy Policy
                  </Text>
                  .
                </Text>
                <GoogleButton busy={busy} onToken={loginWithGoogle} onError={setErr} />
              </>
            ) : null}
            <Pressable
              onPress={() => router.replace("/(auth)/sign-up")}
              testID="signin-go-signup"
              style={{ alignSelf: "center", marginTop: spacing.md }}
            >
              <Text style={[typography.body, { color: colors.textMedium }]}>
                <Text style={{ color: colors.primary }}>{t("createAccount")}</Text>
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
  divider: { flexDirection: "row", alignItems: "center", marginVertical: spacing.md },
  line: { flex: 1, height: 1, backgroundColor: colors.surface2 },
  googleConsent: { color: colors.textLow, textAlign: "center", lineHeight: 18 },
  link: { color: colors.aiAccent, textDecorationLine: "underline" },
});
