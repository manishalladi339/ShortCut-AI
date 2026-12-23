import { useEffect, useRef, useState } from "react";
import { ActivityIndicator, Text, View } from "react-native";
import { useIsFocused } from "@react-navigation/native";
import { allowScreenCaptureAsync, preventScreenCaptureAsync, isAvailableAsync } from "expo-screen-capture";
import { WebView } from "react-native-webview";

let nextKey = 0;

export default function VideoPreview({ url, protectedPreview = false }: { url: string; protectedPreview?: boolean }) {
  const focused = useIsFocused();
  const key = useRef("");
  if (!key.current) key.current = "shortcut-draft-" + ++nextKey;
  const [protectedReady, setProtectedReady] = useState(false);
  const [protectionFailed, setProtectionFailed] = useState(false);
  useEffect(() => {
    if (!protectedPreview || !focused) return;
    const tag = key.current + "-" + ++nextKey;
    let active = true;
    setProtectedReady(false);
    setProtectionFailed(false);
    const setup = (async () => {
      if (!await isAvailableAsync()) throw new Error("Capture protection unavailable");
      await preventScreenCaptureAsync(tag);
      if (active) setProtectedReady(true);
    })();
    void setup.catch(() => { if (active) setProtectionFailed(true); });
    return () => {
      active = false;
      setProtectedReady(false);
      // Release only after setup settles, including a failed native request.
      void setup.catch(() => {}).then(() => allowScreenCaptureAsync(tag)).catch(() => {});
    };
  }, [protectedPreview, focused]);
  if (protectedPreview && (!focused || !protectedReady)) {
    return <View style={{flex:1,alignItems:"center",justifyContent:"center",backgroundColor:"#000",padding:12}}>
      {protectionFailed ? <Text style={{color:"white",textAlign:"center"}}>Protected playback is unavailable on this device. Open the project on a supported device.</Text> : <ActivityIndicator color="white"/>}
    </View>;
  }
  const escaped = url.replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;");
  const restricted = protectedPreview ? ' controlslist="nodownload nofullscreen noremoteplayback" disablepictureinpicture disableremoteplayback oncontextmenu="return false"' : "";
  return <WebView source={{html:'<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><body style="margin:0;background:black;display:flex;align-items:center;height:100vh"><video controls playsinline'+restricted+' style="width:100%;max-height:100%" src="'+escaped+'"></video></body>'}} originWhitelist={["*"]} allowsInlineMediaPlayback allowsFullscreenVideo={!protectedPreview} mediaPlaybackRequiresUserAction scrollEnabled={false} style={{flex:1,backgroundColor:"#000"}}/>;
}
