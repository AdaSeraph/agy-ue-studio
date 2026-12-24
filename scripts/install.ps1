param(
  [string]$Channel = "stable",
  [string]$Ref = "",
  [string]$InstallDir = "$env:USERPROFILE\.gemini\config\plugins\agy-ue-studio"
)

$ErrorActionPreference = "Stop"
$Repo = "AdaSeraph/agy-ue-studio"

if ($Ref -ne "") {
  $FeedUrl = "https://github.com/$Repo/releases/download/$Ref/update-feed.json"
} elseif ($Channel -eq "canary") {
  $FeedUrl = "https://raw.githubusercontent.com/$Repo/update-feed/update-feed.json"
} else {
  $FeedUrl = "https://github.com/$Repo/releases/latest/download/update-feed.json"
}

Write-Host "[agy-ue-studio] Fetching feed: $FeedUrl"
$Feed = Invoke-RestMethod -Uri $FeedUrl
$TmpDir = Join-Path ([System.IO.Path]::GetTempPath()) ("agy-ue-studio-install-" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $TmpDir | Out-Null

try {
  $ZipPath = Join-Path $TmpDir "agy-ue-studio.zip"
  Write-Host "[agy-ue-studio] Downloading $($Feed.zipUrl)"
  Invoke-WebRequest -Uri $Feed.zipUrl -OutFile $ZipPath

  if ($Feed.sha256.zip) {
    $Actual = (Get-FileHash -Path $ZipPath -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($Actual -ne $Feed.sha256.zip.ToLowerInvariant()) {
      throw "SHA-256 mismatch! Expected $($Feed.sha256.zip), got $Actual"
    }
    Write-Host "[agy-ue-studio] SHA-256 verified."
  }

  $ExtractDir = Join-Path $TmpDir "extract"
  Expand-Archive -Path $ZipPath -DestinationPath $ExtractDir -Force

  $Parent = Split-Path -Parent $InstallDir
  if (-not (Test-Path $Parent)) {
    New-Item -ItemType Directory -Path $Parent -Force | Out-Null
  }
  if (Test-Path $InstallDir) {
    Remove-Item -Path $InstallDir -Recurse -Force
  }
  Move-Item -Path (Join-Path $ExtractDir "agy-ue-studio") -Destination $InstallDir

  Write-Host "[agy-ue-studio] Running doctor..."
  & node (Join-Path $InstallDir "cli\agy-ue-studio.mjs") doctor --strict
  Write-Host "[agy-ue-studio] Installed v$($Feed.version) to $InstallDir"
} finally {
  if (Test-Path $TmpDir) {
    Remove-Item -Path $TmpDir -Recurse -Force
  }
}
