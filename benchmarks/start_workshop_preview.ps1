[CmdletBinding()]
param(
    [string]$ApiRoot,
    [string]$FrontendRoot,
    [string]$PythonExe,
    [string]$MesaRoot,
    [string]$Dependencies,
    [string[]]$ExtraDependencies = @(),
    [ValidateRange(1024, 65535)][int]$Port = 52946,
    [ValidateRange(1, 480)][int]$Minutes = 120,
    [switch]$OfflineDemo,
    [switch]$NoOpen
)

$ErrorActionPreference = 'Stop'
$scene = Split-Path -Parent $PSScriptRoot
$parent = Split-Path -Parent $scene

function Find-Checkout([string]$Requested, [string[]]$Names, [string]$Marker) {
    if ($Requested) {
        if (!(Test-Path -LiteralPath (Join-Path $Requested $Marker) -PathType Leaf)) {
            throw "Checkout missing $Marker under $Requested."
        }
        return (Resolve-Path -LiteralPath $Requested).Path
    }
    foreach ($name in $Names) {
        $candidate = Join-Path $parent $name
        if (Test-Path -LiteralPath (Join-Path $candidate $Marker) -PathType Leaf) {
            return (Resolve-Path -LiteralPath $candidate).Path
        }
    }
    throw "Checkout not found: pass its path explicitly."
}

$frontend = Find-Checkout $FrontendRoot @('frontend', 'secure-3d-render-frontend') 'prototypes/prototype-v2.html'
if ($OfflineDemo) {
    $file = Join-Path $frontend 'prototypes/prototype-v2.html'
    $url = ([uri]::new($file)).AbsoluteUri + '?demo=1'
    Write-Host "Offline animation: $url"
    if (!$NoOpen) { Start-Process $url }
    return
}

$api = Find-Checkout $ApiRoot @('api', 'secure-3d-render-api') 'src/workshop_api/main.py'
foreach ($file in @('dist/index.html', 'dist/workshop-demo.html')) {
    if (!(Test-Path -LiteralPath (Join-Path $frontend $file) -PathType Leaf)) {
        throw "Build the frontend once with npm ci and npm run build in $frontend."
    }
}

if (!$PythonExe) {
    $local = Join-Path $env:LOCALAPPDATA 'Programs/Python'
    $installed = @()
    if (Test-Path -LiteralPath $local -PathType Container) {
        $installed = @(Get-ChildItem -LiteralPath $local -Directory -Filter 'Python3*' |
            Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName 'python.exe') -PathType Leaf } |
            Sort-Object -Property @{ Expression = {
                if ($_.Name -match '^Python3(\d+)') { [int]$Matches[1] } else { 0 }
            }; Descending = $true })
    }
    if ($installed.Count) { $PythonExe = Join-Path $installed[0].FullName 'python.exe' }
    else { $PythonExe = (Get-Command python.exe -ErrorAction Stop).Source }
}

# Reuse the optional local Windows test dependencies if present; clean setups can use a venv.
$legacy = @($parent, (Split-Path -Parent $parent)) |
    ForEach-Object { Join-Path $_ 'secure-3d-render' } |
    Where-Object { Test-Path -LiteralPath $_ -PathType Container } |
    Select-Object -First 1
$previewPaths = @((Join-Path $scene 'src'), (Join-Path $api 'src'))
if ($Dependencies) {
    $previewPaths += (Resolve-Path -LiteralPath $Dependencies).Path
} elseif ($legacy -and (Test-Path -LiteralPath (Join-Path $legacy '.deps') -PathType Container)) {
    $previewPaths += (Join-Path $legacy '.deps')
}
foreach ($dependency in $ExtraDependencies) {
    $previewPaths += (Resolve-Path -LiteralPath $dependency -ErrorAction Stop).Path
}
if (!$MesaRoot -and $legacy -and (Test-Path -LiteralPath (Join-Path $legacy '.local/mesa') -PathType Container)) {
    $MesaRoot = Join-Path $legacy '.local/mesa'
}

$settings = @{
    PYTHONPATH = ($previewPaths -join [IO.Path]::PathSeparator)
    VTK_DEFAULT_OPENGL_WINDOW = 'vtkOSOpenGLRenderWindow'
    GALLIUM_DRIVER = 'llvmpipe'
    LIBGL_ALWAYS_SOFTWARE = '1'
    LP_NUM_THREADS = '1'
    OPENBLAS_NUM_THREADS = '1'
    VTK_SMP_MAX_THREADS = '1'
    OMP_NUM_THREADS = '1'
    PYTHONDONTWRITEBYTECODE = '1'
}
if ($MesaRoot) {
    $settings.PATH = (Resolve-Path -LiteralPath $MesaRoot).Path + [IO.Path]::PathSeparator + $env:PATH
}
$previous = @{}
$opened = $false
Push-Location $scene
try {
    foreach ($key in $settings.Keys) {
        $previous[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
        [Environment]::SetEnvironmentVariable($key, $settings[$key], 'Process')
    }
    Write-Host "Starting local preview on port $Port for up to $Minutes minutes. Keep this window open."
    & $PythonExe -m benchmarks.verify_workshop_v2 --api-root $api --frontend-root $frontend --preview-port $Port --preview-minutes $Minutes |
        ForEach-Object {
            Write-Host $_
            if (!$opened -and $_ -match '^Preview ready: (http://127\.0\.0\.1:\d+)$') {
                $opened = $true
                Write-Host "Animation: $($Matches[1])/workshop-demo.html?demo=1"
                if (!$NoOpen) { Start-Process $Matches[1] }
            }
        }
    if ($LASTEXITCODE -ne 0) { throw "Preview stopped with exit code $LASTEXITCODE." }
} finally {
    foreach ($key in $previous.Keys) {
        [Environment]::SetEnvironmentVariable($key, $previous[$key], 'Process')
    }
    Pop-Location
}
