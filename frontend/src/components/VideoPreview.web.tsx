import React from "react";
export default function VideoPreview({ url, protectedPreview = false }: { url: string; protectedPreview?: boolean }) {
  // Browsers cannot reliably prevent OS screenshots or screen recording.
  // The server-encoded watermark remains the protection on web.
  return <video data-testid="rendered-video" src={url} controls playsInline preload="metadata"
    controlsList={protectedPreview ? "nodownload nofullscreen noremoteplayback" : undefined}
    disablePictureInPicture={protectedPreview} disableRemotePlayback={protectedPreview}
    onContextMenu={protectedPreview ? e=>e.preventDefault() : undefined}
    style={{width:"100%",height:"100%",objectFit:"contain",background:"#000"}}/>;
}
