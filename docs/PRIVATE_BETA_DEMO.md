# Private iPhone demo — local launch and acceptance

Purpose: demonstrate the real creator journey, not claim production readiness. Use a short cooking video with audible Telugu speech first. Keep the original file untouched; do not use a reference or a new model download on the first run. Avoid a 60-minute source until one short AI edit works.

## 1. Preserve the existing working Windows / Expo Go checkout

The developer previously ran a local Expo SDK 58 branch while the GitHub beta branch uses SDK 55. Check the actual local state before merging. Do not hard reset, force push, delete Docker volumes, replace local environment files, or downgrade the installed SDK to match GitHub.

In PowerShell:

```powershell
cd "$HOME\ShortCut-AI"
git status --short
git branch --show-current
git log -1 --oneline
git fetch origin
git log --oneline --left-right HEAD...origin/feature/india-first-local-beta | Select-Object -First 20
```

If there are uncommitted changes or local commits, inspect them before integrating. Preserve the local SDK migration and any native playback compatibility fixes. Take a local Git backup branch before merging clean committed changes. Resolve dependency/lockfile conflicts deliberately rather than taking either complete file indiscriminately. Never commit API keys or local .env files.

## 2. Start the existing local stack

Use the existing, non-production Docker Compose environment. Both the server APP_PUBLIC_URL and frontend/.env EXPO_PUBLIC_BACKEND_URL need the Windows computer's current reachable LAN address (port 8001). The same Wi-Fi network and permitted local network access are required. Do not assume the last IP is still correct. Keep the existing API key private and do not paste it into chat or into the frontend.

```powershell
docker compose up -d --build
docker compose ps
Invoke-RestMethod http://localhost:8001/api/v1/ready
```

After integration, run the read-only `scripts/demo-preflight.ps1` in PowerShell. It checks service status, SDK, local readiness, non-secret configuration, budget caps and URL consistency. It does not contact OpenAI or prove that the key/model is valid. Open the phone-facing /api/v1/health URL on the iPhone in Safari first.

If the local SDK-compatible dependencies are already installed, start Expo from frontend:

```powershell
cd frontend
npx.cmd expo start --clear --lan
```

Open the QR code in the compatible Expo Go build. If SDK mismatch appears, stop and inspect the installed SDK and local branch instead of changing dependencies blindly.

## 3. First offline/low-cost acceptance

- Confirm sign-in, Telugu language selection, original file upload, basic Quick Cut, protected preview playback, and approval-only clean export on a disposable short clip.
- Verify screenshot and recording protection while playing inline, including attempted fullscreen playback. The earlier device checkpoint is not proof for the new build.
- Do not use Quick Cut as evidence that AI understands a creative brief.
- Do not run live AI tests with a missing key, depleted account allowance, incompatible input or unhealthy stack. Reservation caps are conservative limits, not actual provider invoices.

## 4. Actual AI demonstration candidate

Start with a 30–90 second source, good lighting, clear speech, standard SDR if possible. In Telugu UI try:

> ఈ వీడియో నుంచి 30 సెకన్ల వంట రీల్ చేయండి. అవసరం లేని విరామాలు తీసేయండి, కానీ మాటలు మధ్యలో కట్ చేయొద్దు. ముఖ్యమైన వంట స్టెప్స్ ఉంచండి. మాట్లాడిన మాటలకు తెలుగు క్యాప్షన్లు పెట్టండి. అసలు రంగులు, అసలు వాయిస్ అలాగే ఉంచండి.

Equivalent English: Make a 30-second cooking reel. Remove unnecessary pauses without cutting through speech. Keep important cooking steps. Add Telugu captions for the spoken words. Preserve original colours and source voice.

Check actual selected ingredients/steps, intelligibility, caption completeness and timing, colour fidelity, audio synchronization, portrait crop, and the watermark. Confirm what is missing rather than calling a plausible-looking output a pass.

For a precise inexpensive revision use:

> క్యాప్షన్లు చిన్నగా చేయండి

Review the proposal, apply, and confirm the new preview changes caption size without changing the words or timing. If music was explicitly selected, `మ్యూజిక్ తగ్గించండి` is another exact local revision. No provider call for these exact instructions; rendering still costs local compute. Other casual or scoped commands may use the paid language adapter.

Only after reviewing the latest preview, approve and save/share the clean output. Never bypass the watermark, capture protection, approval or QA checks.

## 5. Demonstration versus production

A successful local demonstration does not require production purchase integration, automatic music licensing, arbitrary effect cloning, perfect vocal separation or exact Dolby Vision dynamic metadata reconstruction. Do not advertise those unsupported guarantees. Native HDR appearance, ASR/translation fidelity and real creative quality remain subject to sample/device review. Existing experimental voice isolation and narration features remain opt-in until model/runtime qualification.

If any acceptance item fails, record the actual prompt, source duration/format, project/version, visible error and observed result. Do not repeatedly spend credits on an unchanged failing operation. Never share signed URLs or API keys.
