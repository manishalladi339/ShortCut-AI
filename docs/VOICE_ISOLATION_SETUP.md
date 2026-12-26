# Experimental local voice isolation setup

Default remains disabled. This is not a claim of perfect music/speech separation.
The ordinary private-beta stack does not download any model or install PyTorch.
Do not turn it on merely for the first cooking-reel demo.

## Optional CPU runtime

The local Dockerfile has an explicit INSTALL_VOICE_ISOLATION build argument.
When enabled, the API and render worker each use a separate Python environment
with a matched CPU PyTorch/TorchAudio 2.8.0 pair and Demucs 4.0.1. The build
checks the CLI, not real model inference. Review dependency advisories before
provisioning. This is a pinned compatibility candidate, not a production-qualified runtime.

Official upstream information:
- https://pytorch.org/get-started/previous-versions/
- https://github.com/facebookresearch/demucs/blob/main/demucs/remote/htdemucs.yaml
- https://github.com/facebookresearch/demucs/blob/main/demucs/remote/files.txt
- https://docs.pytorch.org/docs/stable/notes/serialization.html

The operator must obtain the trusted official single-model weights and verify
their complete SHA-256 through a trusted distribution or independent provenance
process. The required repository contains exactly:
- 955717e8-8726e21a.th
- htdemucs.yaml with the single line `models: ['955717e8']`.

The filename's short checksum suffix alone is not a trusted full digest.
Never accept a model uploaded by a creator, or use an arbitrary third-party
checkpoint. The runner preserves PyTorch weights-only loading with a narrowly
allowlisted HTDemucs architecture. If compatibility fails, do not disable
weights-only loading. Qualify the model in an isolated environment.

## Enable only after operator review

Provision the vetted files into the model-cache volume at /data/model-cache/demucs.
The render worker mounts the cache read-only. The API must see the same files.
In the local Docker Compose environment set INSTALL_VOICE_ISOLATION=true,
VOICE_ISOLATION_ENABLED=true, VOICE_ISOLATION_MODEL_REPO=/data/model-cache/demucs
and VOICE_ISOLATION_MODEL_SHA256 to the trusted, complete SHA-256.

Rebuild the API and render worker only after checking disk and memory:

```powershell
docker compose build api render-worker
docker compose up -d api render-worker
docker compose exec -T api python -c "from services.voice_isolation import available; print(available())"
docker compose exec -T render-worker python -c "from services.voice_isolation import available; print(available())"
```

Both checks must be true before an isolation request. This verifies the
manifest and executable, not that the model can separate speech. The optional
image and actual checkpoint are not yet qualified; no model download was
performed by the automated code changes.

## Acceptance

Use owned 5–15-second samples with clean voice, voice over music, mixed voices,
and no speech. Verify intelligibility and that removed music does not create
distortion. The local stem checks reject timing changes, near-silence,
introduced clipping and unexpected amplification. They do not measure meaning
or distinguish different speakers. Original media is never overwritten.
Repeat a source range within one render to check reuse. Test actual preview and
approved output, including caption and voice synchronization. Keep disabled
if the selected runtime/weights or real speech quality fail.
