# Install MilkMan Code and optionally save MILKMAN_API_KEY.
#Requires -Version 5.1
$ErrorActionPreference = "Stop"

$Repo = if ($env:MILKMAN_REPO) { $env:MILKMAN_REPO } else { "dev55acc-ai/milkman-code" }
$InstallDir = if ($env:MILKMAN_INSTALL_DIR) { $env:MILKMAN_INSTALL_DIR } else { Join-Path $env:USERPROFILE ".milkman\bin" }

function Show-Usage {
  @"
MilkMan Code installer

Usage: .\install.ps1 [-Version <tag>] [-Binary <path>] [-ApiKey <key>] [-NoModifyPath]

Installs milkman.exe and opencode.exe into $InstallDir and adds that directory to the user PATH.
"@
}

$Version = ""
$Binary = ""
$ApiKey = if ($env:MILKMAN_API_KEY) { $env:MILKMAN_API_KEY } else { "" }
$NoModifyPath = $false

for ($i = 0; $i -lt $args.Count; $i++) {
  switch ($args[$i]) {
    "-h" { Show-Usage; exit 0 }
    "--help" { Show-Usage; exit 0 }
    "-Help" { Show-Usage; exit 0 }
    "-Version" { $Version = $args[++$i] }
    "-Binary" { $Binary = $args[++$i] }
    "-ApiKey" { $ApiKey = $args[++$i] }
    "-NoModifyPath" { $NoModifyPath = $true }
    default { Write-Error "Unknown option: $($args[$i])" }
  }
}

$arch = if ($env:PROCESSOR_ARCHITECTURE -eq "ARM64") { "arm64" } else { "x64" }
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null

if ($Binary) {
  if (-not (Test-Path -LiteralPath $Binary)) { Write-Error "Binary not found: $Binary" }
  Copy-Item -LiteralPath $Binary -Destination (Join-Path $InstallDir "milkman.exe") -Force
  Copy-Item -LiteralPath $Binary -Destination (Join-Path $InstallDir "opencode.exe") -Force
} else {
  if (-not $Version) {
    $latest = Invoke-RestMethod -Uri "https://api.github.com/repos/$Repo/releases/latest" -Headers @{ "User-Agent" = "milkman-install" }
    $Version = $latest.tag_name
    if (-not $Version) { Write-Error "Could not read the latest MilkMan Code release from $Repo" }
  }
  if ($Version -notlike "v*") { $Version = "v$Version" }
  $asset = "milkman-windows-$arch.zip"
  $url = "https://github.com/$Repo/releases/download/$Version/$asset"
  $zip = Join-Path ([System.IO.Path]::GetTempPath()) $asset
  Write-Host "Downloading $url"
  Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
  $extract = Join-Path ([System.IO.Path]::GetTempPath()) ("milkman-" + [guid]::NewGuid().ToString("n"))
  Expand-Archive -LiteralPath $zip -DestinationPath $extract -Force
  $milkman = Join-Path $extract "milkman.exe"
  $opencode = Join-Path $extract "opencode.exe"
  if (-not (Test-Path $milkman) -or -not (Test-Path $opencode)) {
    Write-Error "Release archive $asset did not contain milkman.exe and opencode.exe"
  }
  Move-Item -LiteralPath $milkman -Destination (Join-Path $InstallDir "milkman.exe") -Force
  Move-Item -LiteralPath $opencode -Destination (Join-Path $InstallDir "opencode.exe") -Force
  Remove-Item -LiteralPath $zip -Force -ErrorAction SilentlyContinue
  Remove-Item -LiteralPath $extract -Recurse -Force -ErrorAction SilentlyContinue
}

if (-not $ApiKey -and [Environment]::UserInteractive) {
  $secure = Read-Host "MilkMan API key (leave blank to skip)" -AsSecureString
  $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
  try { $ApiKey = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
  finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
}

if ($ApiKey) {
  [Environment]::SetEnvironmentVariable("MILKMAN_API_KEY", $ApiKey, "User")
  $env:MILKMAN_API_KEY = $ApiKey
  Write-Host "Saved MILKMAN_API_KEY for the current user."
}

if (-not $NoModifyPath) {
  $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
  if (-not $userPath) { $userPath = "" }
  $parts = $userPath.Split(";") | Where-Object { $_ -and ($_.TrimEnd("\") -ine $InstallDir.TrimEnd("\")) }
  if ($parts -notcontains $InstallDir) {
    $next = (@($InstallDir) + @($userPath.Split(";") | Where-Object { $_ })) -join ";"
    [Environment]::SetEnvironmentVariable("Path", $next, "User")
  }
  $env:Path = "$InstallDir;$env:Path"
}

Write-Host "Installed MilkMan Code to $InstallDir"
Write-Host "Open a new terminal, then run: milkman auth login"
Write-Host "Or connect with well-known discovery: opencode auth login https://milkmaninc.com"
