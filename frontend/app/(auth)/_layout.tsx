import { Redirect, Stack } from "expo-router";
import { useLocale } from "@/src/store/locale";
export default function AuthLayout() {
  const { locale, loading } = useLocale();
  if (loading) return null;
  if (!locale) return <Redirect href="/language" />;
  return <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: "#09090B" } }} />;
}
