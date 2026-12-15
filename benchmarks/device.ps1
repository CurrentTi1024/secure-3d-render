# Use in a dedicated PowerShell session before starting Python.
param([Parameter(Mandatory)][ValidateSet('cpu','gpu')] [string]$Device)
$env:LP_NUM_THREADS = '1'
$env:VTK_SMP_MAX_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:OMP_NUM_THREADS = '1'
$mesa = Join-Path $PSScriptRoot '..\.local\mesa'
if ($Device -eq 'cpu') {
    if ($env:OS -eq 'Windows_NT' -and (Test-Path "$mesa\osmesa.dll")) {
        if ($mesa -notin ($env:PATH -split ';')) { $env:PATH = "$mesa;$env:PATH" }
    }
    $env:RENDER_DEVICE = 'cpu'
    $env:VTK_DEFAULT_OPENGL_WINDOW = 'vtkOSOpenGLRenderWindow'
    $env:GALLIUM_DRIVER = 'llvmpipe'
    $env:LIBGL_ALWAYS_SOFTWARE = '1'
} else {
    $env:RENDER_DEVICE = 'auto'
    if ($env:OS -eq 'Windows_NT') {
        $env:PATH = (($env:PATH -split ';') | Where-Object { $_ -ne $mesa }) -join ';'
    }
    Remove-Item Env:VTK_DEFAULT_OPENGL_WINDOW,Env:GALLIUM_DRIVER,Env:LIBGL_ALWAYS_SOFTWARE -ErrorAction SilentlyContinue
}
