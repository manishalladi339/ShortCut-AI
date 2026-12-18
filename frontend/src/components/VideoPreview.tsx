import { WebView } from "react-native-webview";
export default function VideoPreview({ url }: { url: string }) {
  const escaped = url.replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;");
  return <WebView source={{ html: '<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><body style="margin:0;background:black;display:flex;align-items:center;height:100vh"><video controls playsinline style="width:100%;max-height:100%" src="' + escaped + '"></video></body>' }} originWhitelist={["*"]} allowsInlineMediaPlayback mediaPlaybackRequiresUserAction scrollEnabled={false} style={{ flex: 1, backgroundColor: "#000" }} />;
}
