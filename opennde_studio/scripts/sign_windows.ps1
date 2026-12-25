<#
.SYNOPSIS
    Sign and verify OpenNDE Studio Windows binaries (Authenticode SHA-256 + RFC 3161 TSA).

.DESCRIPTION
    Supports local signing on a Windows workstation using a FIPS 140-2 Level 2+ hardware
    USB token (SafeNet/YubiKey/DigiCert/Sectigo/GlobalSign) or Windows Certificate Store,
    as well as verification-only mode (-VerifyOnly) for CI and release auditing.

    Workflow:
      1. Signs dist\OpenNDE_Studio\OpenNDE_Studio.exe BEFORE packaging.
      2. Rebuilds Inno Setup installer with /DSIGNTOOL so both unins000.exe and
         OpenNDE_Studio_Setup_v<ver>_x64.exe are Authenticode-signed (unless -SkipInstallerBuild).
      3. Repackages dist_release\OpenNDE_Studio_v<ver>_Windows_x64_Portable.zip with the signed .exe.
      4. Enforces strict post-sign verification (`signtool verify /pa /v` + mandatory RFC 3161 timestamp).
      5. Regenerates dist_release\SHA256SUMS.txt over the final signed release artifacts.

.EXAMPLE
    # Auto-select best valid Code Signing cert from CurrentUser\My (e.g., plugged-in USB HSM token):
    .\scripts\sign_windows.ps1

.EXAMPLE
    # Sign with an explicit certificate SHA-1 thumbprint and custom TSA:
    .\scripts\sign_windows.ps1 -Thumbprint "0123456789ABCDEF..." -TimestampUrl "http://timestamp.digicert.com"

.EXAMPLE
    # Verify already-signed executables (used in CI and before upload):
    .\scripts\sign_windows.ps1 -VerifyOnly -TargetFiles @("dist\OpenNDE_Studio\OpenNDE_Studio.exe", "dist_installer\OpenNDE_Studio_Setup_v1.4.0_x64.exe")
#>

[CmdletBinding()]
param(
    [string]$Thumbprint = "",
    [string]$SubjectName = "",
    [string]$TimestampUrl = "http://timestamp.digicert.com",
    [string]$FallbackTimestampUrl = "http://timestamp.sectigo.com",
    [string]$Description = "OpenNDE Studio by VISCO",
    [string]$DescriptionUrl = "https://visco.com.vn",
    [string]$Version = "",
    [switch]$SkipInstallerBuild,
    [switch]$VerifyOnly,
    [string[]]$TargetFiles = @()
)

$ErrorActionPreference = "Stop"

$StudioRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

function Find-SignTool {
    $cmd = Get-Command signtool.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }

    $kitsRoot = "${env:ProgramFiles(x86)}\Windows Kits\10\bin"
    if (Test-Path $kitsRoot) {
        $candidates = Get-ChildItem -Path $kitsRoot -Directory |
            Sort-Object Name -Descending |
            ForEach-Object { Join-Path $_.FullName "x64\signtool.exe" } |
            Where-Object { Test-Path $_ }
        if ($candidates) { return $candidates[0] }
    }
    throw "signtool.exe not found. Install the Windows 10/11 SDK (Signing Tools for Desktop Apps)."
}

function Get-AppVersion {
    param([string]$ExplicitVersion)
    if ($ExplicitVersion) { return $ExplicitVersion.TrimStart("v") }
    $initPy = Join-Path $StudioRoot "src\opennde_studio\__init__.py"
    $content = Get-Content -Path $initPy -Raw -Encoding UTF8
    if ($content -match '__version__\s*=\s*"([^"]+)"') {
        return $Matches[1]
    }
    throw "Could not determine __version__ from $initPy"
}

function Assert-AuthenticodeSignedAndTimestamped {
    param(
        [Parameter(Mandatory = $true)][string]$SignToolPath,
        [Parameter(Mandatory = $true)][string]$FilePath
    )
    if (-not (Test-Path $FilePath)) {
        throw "Verification target not found: $FilePath"
    }
    Write-Host "[verify] Checking Authenticode signature & RFC 3161 timestamp: $FilePath"
    $output = & $SignToolPath verify /pa /v $FilePath 2>&1 | Out-String
    if ($LASTEXITCODE -ne 0) {
        Write-Host $output
        throw "Authenticode verification FAILED for $FilePath (exit code $LASTEXITCODE)."
    }
    if ($output -notmatch "The signature is timestamped:") {
        Write-Host $output
        throw "RFC 3161 timestamp verification FAILED for $FilePath (signature has NO valid timestamp)."
    }
    Write-Host "[verify] OK (valid Authenticode chain + RFC 3161 timestamp): $(Split-Path -Leaf $FilePath)"
}

function Invoke-SignFile {
    param(
        [Parameter(Mandatory = $true)][string]$SignToolPath,
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(Mandatory = $true)][string]$TsaUrl
    )
    $argsList = @("sign", "/fd", "SHA256", "/tr", $TsaUrl, "/td", "SHA256", "/d", $Description, "/du", $DescriptionUrl)
    if ($Thumbprint) {
        $argsList += @("/sha1", $Thumbprint)
    } elseif ($SubjectName) {
        $argsList += @("/n", $SubjectName)
    } else {
        $argsList += "/a"
    }
    $argsList += $FilePath

    Write-Host "[sign] Signing $(Split-Path -Leaf $FilePath) with TSA $TsaUrl ..."
    & $SignToolPath @argsList
    if ($LASTEXITCODE -ne 0 -and $FallbackTimestampUrl -and $TsaUrl -ne $FallbackTimestampUrl) {
        Write-Warning "Primary TSA failed; retrying with fallback TSA: $FallbackTimestampUrl"
        $argsList[$argsList.IndexOf($TsaUrl)] = $FallbackTimestampUrl
        & $SignToolPath @argsList
    }
    if ($LASTEXITCODE -ne 0) {
        throw "signtool sign FAILED for $FilePath (exit code $LASTEXITCODE)."
    }
    Assert-AuthenticodeSignedAndTimestamped -SignToolPath $SignToolPath -FilePath $FilePath
}

$signTool = Find-SignTool
Write-Host "Using SignTool: $signTool"

if ($VerifyOnly) {
    if (-not $TargetFiles -or $TargetFiles.Count -eq 0) {
        $TargetFiles = @(
            (Join-Path $StudioRoot "dist\OpenNDE_Studio\OpenNDE_Studio.exe")
        ) + (Get-ChildItem -Path (Join-Path $StudioRoot "dist_installer\*.exe") -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName })
    }
    if (-not $TargetFiles -or $TargetFiles.Count -eq 0) {
        throw "No target files found to verify."
    }
    foreach ($f in $TargetFiles) {
        Assert-AuthenticodeSignedAndTimestamped -SignToolPath $signTool -FilePath $f
    }
    Write-Host "All $($TargetFiles.Count) executable(s) passed strict Authenticode + RFC 3161 verification."
    exit 0
}

$appVer = Get-AppVersion -ExplicitVersion $Version
$appExe = Join-Path $StudioRoot "dist\OpenNDE_Studio\OpenNDE_Studio.exe"
if (-not (Test-Path $appExe)) {
    throw "Built binary not found at $appExe. Run 'pyinstaller --clean --noconfirm build_windows.spec' first."
}

# 1. Sign OpenNDE_Studio.exe BEFORE Inno Setup & Portable ZIP packaging
Invoke-SignFile -SignToolPath $signTool -FilePath $appExe -TsaUrl $TimestampUrl

# 2. Build & sign Inno Setup installer + embedded unins000.exe via /DSIGNTOOL
$installerExe = Join-Path $StudioRoot "dist_installer\OpenNDE_Studio_Setup_v${appVer}_x64.exe"
if (-not $SkipInstallerBuild) {
    $iscc = Get-Command iscc.exe -ErrorAction SilentlyContinue
    if (-not $iscc) {
        throw "iscc.exe (Inno Setup 6) not found on PATH. Install Inno Setup 6 or pass -SkipInstallerBuild."
    }
    $certArg = if ($Thumbprint) { "/sha1 $Thumbprint" } elseif ($SubjectName) { "/n `"$SubjectName`"" } else { "/a" }
    $signToolCmd = "`"$signTool`" sign /fd SHA256 /tr $TimestampUrl /td SHA256 /d `"$Description`" /du `"$DescriptionUrl`" $certArg `$f"

    Push-Location $StudioRoot
    try {
        Write-Host "[inno] Compiling signed installer + SignedUninstaller (v$appVer)..."
        & $iscc.Source "/DMyAppVersion=$appVer" "/DSIGNTOOL" "/Ssigntool=$signToolCmd" "installer\opennde_studio.iss"
        if ($LASTEXITCODE -ne 0) {
            throw "Inno Setup compilation failed (exit code $LASTEXITCODE)."
        }
    } finally {
        Pop-Location
    }
} else {
    if (-not (Test-Path $installerExe)) {
        throw "Installer not found at $installerExe (and -SkipInstallerBuild was passed)."
    }
    Invoke-SignFile -SignToolPath $signTool -FilePath $installerExe -TsaUrl $TimestampUrl
}

# 3. Verify final installer signature & timestamp
Assert-AuthenticodeSignedAndTimestamped -SignToolPath $signTool -FilePath $installerExe

# 4. Repackage Portable ZIP & regenerate SHA256SUMS.txt over final signed files
$releaseDir = Join-Path $StudioRoot "dist_release"
New-Item -ItemType Directory -Force -Path $releaseDir | Out-Null
Get-ChildItem -Path $releaseDir -File -ErrorAction SilentlyContinue | Remove-Item -Force

Copy-Item -Path $installerExe -Destination $releaseDir -Force
$portableZip = Join-Path $releaseDir "OpenNDE_Studio_v${appVer}_Windows_x64_Portable.zip"
Compress-Archive -Path (Join-Path $StudioRoot "dist\OpenNDE_Studio\*") -DestinationPath $portableZip -Force

$hashLines = Get-FileHash (Join-Path $releaseDir "*") -Algorithm SHA256 | ForEach-Object {
    "$($_.Hash.ToLower())  $(Split-Path -Leaf $_.Path)"
}
Set-Content -Path (Join-Path $releaseDir "SHA256SUMS.txt") -Value $hashLines -Encoding UTF8

Write-Host ""
Write-Host "Signed release artifacts ready in ${releaseDir}:"
Get-ChildItem -Path $releaseDir | ForEach-Object { Write-Host " - $($_.Name) ($([Math]::Round($_.Length / 1MB, 2)) MB)" }
