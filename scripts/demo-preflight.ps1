# Read-only local beta checks. Does not print keys, install software, change
# configuration, call AI providers, start services or modify any projects.
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $failures = @()
    function Say-Check([string]$Name, [bool]$Ok) {
        if ($Ok) { Write-Host "[OK] $Name" -ForegroundColor Green }
        else { Write-Host "[CHECK] $Name" -ForegroundColor Yellow }
    }
    $branch = (git branch --show-current).Trim()
    $commit = (git rev-parse --short HEAD).Trim()
    Write-Host "Local Git: $branch ($commit)"
    $dirty = @(git status --porcelain)
    Say-Check 'No uncommitted tracked/untracked changes (inspect before merging)' ($dirty.Count -eq 0)
    $pkg = Get-Content 'frontend/package.json' -Raw | ConvertFrom-Json
    Write-Host "Local Expo dependency: $($pkg.dependencies.expo)"
    Write-Host "Confirm that Expo Go on the iPhone supports this SDK; never overwrite a working SDK-only branch blindly."

    $running = @(docker compose ps --status running --services)
    if ($LASTEXITCODE -ne 0) { throw 'Docker Compose could not inspect the running stack.' }
    foreach ($name in @('mongo','api','media-worker','intelligence-worker','render-worker')) {
        $ok = $running -contains $name
        Say-Check "$name running" $ok
        if (-not $ok) { $failures += "$name is not running" }
    }
    if ($running -contains 'api') {
        try {
            $ready = Invoke-RestMethod -Uri 'http://127.0.0.1:8001/api/v1/ready' -TimeoutSec 10
            Say-Check 'API, database and storage readiness' ([bool]$ready.ok)
            if (-not $ready.ok) { $failures += 'API readiness check failed' }
        } catch { $failures += 'API readiness request failed' }
        # Print booleans and non-secret configuration only. No external HTTP.
        $py = 'import json; from core.config import settings as s; print(json.dumps(dict(environment=s.ENVIRONMENT, public_url=s.APP_PUBLIC_URL, ai_enabled=s.AI_FEATURES_ENABLED, renders_enabled=s.RENDERS_ENABLED, key_configured=bool(s.OPENAI_API_KEY), project_budget=s.AI_PROJECT_RESERVATION_CENTS, global_budget=s.AI_GLOBAL_RESERVATION_CENTS, transcription_model=s.TRANSCRIPTION_MODEL, vision_model=s.VISION_MODEL, narrative_model=s.NARRATIVE_MODEL)))'
        $raw = docker compose exec -T api python -c $py
        if ($LASTEXITCODE -ne 0) { throw 'Could not read non-secret API configuration.' }
        $cfg = ($raw -join [Environment]::NewLine) | ConvertFrom-Json
        $isLocal = $cfg.environment -in @('development','staging','test')
        Say-Check 'Non-production beta environment' $isLocal
        if (-not $isLocal) { $failures += 'Production clean exports are deliberately disabled' }
        Say-Check 'AI enabled and API key present (not authenticated with provider)' ($cfg.ai_enabled -and $cfg.key_configured)
        if (-not ($cfg.ai_enabled -and $cfg.key_configured)) { $failures += 'AI configuration is missing or disabled' }
        Say-Check 'Rendering enabled' ([bool]$cfg.renders_enabled)
        if (-not $cfg.renders_enabled) { $failures += 'Rendering disabled' }
        $hasCaps = $cfg.project_budget -gt 0 -and $cfg.global_budget -gt 0
        Say-Check 'Positive project and global reservation caps' $hasCaps
        if (-not $hasCaps) { $failures += 'AI budget guard needs configuration' }
        Write-Host "Reservation caps (cents, not actual provider charges): project=$($cfg.project_budget), global=$($cfg.global_budget)"
        Write-Host "Configured model IDs: $($cfg.transcription_model), $($cfg.vision_model), $($cfg.narrative_model)"
        $frontendUrl = ''
        if (Test-Path 'frontend/.env') {
            $line = Get-Content 'frontend/.env' | Where-Object { $_ -match '^\s*EXPO_PUBLIC_BACKEND_URL\s*=' } | Select-Object -Last 1
            if ($line) { $frontendUrl = (($line -split '=',2)[1]).Trim().Trim('"').Trim("'").TrimEnd('/') }
        }
        $publicUrl = ([string]$cfg.public_url).TrimEnd('/')
        $urlsMatch = $frontendUrl -ne '' -and $frontendUrl -eq $publicUrl
        Say-Check 'Frontend backend URL matches server signed-link origin' $urlsMatch
        if (-not $urlsMatch) { $failures += 'Frontend .env and APP_PUBLIC_URL must use the same reachable LAN URL' }
        $uri = $null
        $reachableOrigin = [Uri]::TryCreate($frontendUrl,[UriKind]::Absolute,[ref]$uri) -and
            $uri.Scheme -in @('http','https') -and -not $uri.IsLoopback -and $uri.Host -ne '0.0.0.0'
        Say-Check 'Phone-facing origin is not localhost' $reachableOrigin
        if (-not $reachableOrigin) { $failures += 'Use the computer LAN IP for the iPhone, not localhost' }
        if ($urlsMatch -and $reachableOrigin) {
            try {
                $lan = Invoke-RestMethod -Uri ($frontendUrl + '/api/v1/health') -TimeoutSec 8
                Say-Check 'LAN URL reachable from this computer' ([bool]$lan.ok)
                if (-not $lan.ok) { $failures += 'LAN health check failed' }
            } catch { $failures += 'LAN URL could not be reached from this computer' }
            Write-Host "On the iPhone, open $frontendUrl/api/v1/health in Safari. It must show an OK response."
        }
    }
    if ($failures.Count) {
        Write-Host 'Preflight found blockers:' -ForegroundColor Yellow
        $failures | ForEach-Object { Write-Host " - $_" }
        exit 1
    }
    Write-Host 'Local configuration checks passed. This does NOT prove provider access, native capture protection, editing quality or App Store readiness.' -ForegroundColor Green
    exit 0
} finally { Pop-Location }
