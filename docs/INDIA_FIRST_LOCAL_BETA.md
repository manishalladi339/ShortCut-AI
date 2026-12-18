# India-first local beta
This branch is a safe incremental development branch, not a public release. Keep main untouched until validation.
## Local goal
A creator chooses English, Hindi, Telugu, Tamil, Kannada or Malayalam, registers, selects clips in one pass, creates and watches a draft. All six languages need native-speaker review. The simplified UI is localized; legacy advanced tools, legal documents, provider errors and portions of auth/account screens remain English beta. The optional server-side multilingual edit-intent adapter uses a configurable OpenAI-compatible model for non-English editing requests when API credits are available. It interprets only; the existing deterministic planner must still validate the edit. Native-language interpretation quality, expanded editing vocabulary and voice remain unverified. Do not claim full conversational or voice support yet. Keep the app language separate from captions and spoken input.
Quick cut now commits its first timeline atomically after validating all selected video assets. Browser preview uses a real HTML video element; native preview uses WebView. The web smoke server handles deep-link refreshes.\n\nThe AI option uses the existing paid intelligence pipeline and therefore needs working API credits. Quick cut is explicitly non-AI, joins video segments in import order (up to 45 seconds; excludes still images), and does not use paid AI, add captions, music, or interpret the prompt. It exists to prove phone uploads, versioned operations, rendering and playback before paying for model testing. It does not replace the AI vision.
## Windows PC + iPhone over LAN
Install Docker Desktop (Linux containers), Git, Node.js 22 or newer (22 recommended) and Yarn classic; use Expo Go only if it supports the repository's Expo SDK 55, otherwise use an SDK-compatible development build or web preview. Keep PC and iPhone on the same trusted Wi-Fi. Do not expose this development server to the internet or use sensitive videos: local storage is development-only and has unsigned media URLs. Use production S3 and HTTPS for any real-user deployment. In PowerShell from the checkout:
```powershell
git fetch origin
git switch feature/india-first-local-beta
# If branch does not exist locally: git switch --track origin/feature/india-first-local-beta
git pull --ff-only origin feature/india-first-local-beta
ipconfig
# Replace with your PC's active Wi-Fi IPv4 address, not the example.
$env:APP_PUBLIC_URL="http://192.168.1.100:8001"
$env:CORS_ORIGINS="http://localhost:8081,http://192.168.1.100:8081"
# Optional: set OPENAI_API_KEY locally only if you have usable API credit. Never commit secrets.
docker compose up -d --build
docker compose ps
Invoke-RestMethod http://localhost:8001/api/v1/health
Invoke-RestMethod http://localhost:8001/api/v1/ready
cd frontend
if (!(Test-Path .env)) { Copy-Item .env.example .env }
# Set EXPO_PUBLIC_BACKEND_URL=http://192.168.1.100:8001 in frontend/.env (same IP).
yarn install --frozen-lockfile
yarn typecheck
yarn lint
yarn start --lan
```
Do not overwrite an existing frontend/.env; edit its backend URL. Allow Node/Metro and TCP 8001 on private Wi-Fi only if necessary. In iPhone Safari verify http://PC-IP:8001/api/v1/health, then scan the Expo QR with the camera. If Expo Go is incompatible, run yarn web and open the web preview on the PC; that does not validate native behavior. The compose APP_PUBLIC_URL is now configurable because local upload/download URLs must point to the PC, not the phone's localhost.
## Acceptance tests
- Fresh install: first launch shows language choice; change language from home; restart and verify persistence.
- Register using email, import two short videos from Photos, select Quick cut, wait for actual exported MP4 and play it. Confirm no AI credits consumed. Try the AI path separately only with working API credit. Test both spoken footage and silent video footage with usable vision observations. Visual-only planning selects grounded visual moments in upload order, without invented captions or automatic removal of silent sections.
- Try an English supported edit on an AI-generated draft, review before apply, play the new render, try undo. A basic cut may have no caption/music operations to edit.
- Check failures, stale versions, upload retry, and no silent edits to prior videos.
- Check Android and iPhone with native speakers before public release. Voice recording/ASR/TTS, conversational memory, fully localized operation reviews, native download-to-Photos, complete translations, more sophisticated visual storytelling, persistent creation orchestration and real-device verification remain open. Do not merge merely because a branch exists.

The browser CI generates two synthetic MP4 files, runs the media and render workers, and exercises the real no-credit upload-to-export path. Native device testing and paid AI quality testing remain separate.

## Deferred feature
Instagram Reel reference link analysis is deliberately excluded from this beta. Future support must analyze only authorized reference media, extract style characteristics, and never reuse reference footage, music, or branding.
