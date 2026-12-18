import React from "react";
export default function VideoPreview({ url }: { url: string }) {
  return <video data-testid="rendered-video" src={url} controls playsInline preload="metadata" style={{ width: "100%", height: "100%", objectFit: "contain", background: "#000" }} />;
}
