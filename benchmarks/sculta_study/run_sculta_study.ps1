param(
    [string]$Python = (Join-Path $env:USERPROFILE 'AppData\Local\Programs\Python\Python314\python.exe'),
    [string]$Source = (Join-Path $PSScriptRoot 'source.glb'),
    [string]$Release = (Join-Path $PSScriptRoot 'release.zip')
)
$ErrorActionPreference = 'Stop'
$expected = 'f86616293c7c3f1fe27e65ee55e001e48e5a8409084b963e1b31cd2f562702dd'
if ((Get-FileHash -LiteralPath $Release -Algorithm SHA256).Hash.ToLower() -ne $expected) { throw 'Unexpected official v0.4.8 ZIP digest' }
$run = Join-Path $PSScriptRoot ('run-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $run | Out-Null
Expand-Archive -LiteralPath $Release -DestinationPath (Join-Path $run 'bin')
$exe = (Get-ChildItem -LiteralPath (Join-Path $run 'bin') -Recurse -Filter 'sculta.exe').FullName
& $exe --version
Copy-Item -LiteralPath $Source -Destination (Join-Path $run 'source.glb')
& $Python (Join-Path $PSScriptRoot 'fixture.py') $run
if ($LASTEXITCODE -ne 0) { throw 'Synthetic fixture generation failed' }
$cases = [ordered]@{
    roundtrip = 'p = load("source.glb")'
    pbr = 'p = load("pbr-maps.glb")'
    cut = 'p = load("source.glb") | cut(box(0.6, 0.4, 0.6) | move(0,-0.4,0.7))'
    'over-budget' = 'p = load("sphere-202k.glb")'
}
$rows = foreach ($name in $cases.Keys) {
    $script = "$name.sculta"
    $cases[$name] | Set-Content -LiteralPath (Join-Path $run $script) -Encoding ASCII
    $sw = [diagnostics.stopwatch]::StartNew()
    $proc = Start-Process -FilePath $exe -ArgumentList @('eval','--strict','--out',"$name.glb",$script) -WorkingDirectory $run -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $run "$name.out") -RedirectStandardError (Join-Path $run "$name.err")
    if (!$proc.WaitForExit(15000)) { Stop-Process -Id $proc.Id -Force; throw "$name exceeded 15 s timeout" }
    [pscustomobject]@{case=$name; exit=$proc.ExitCode; wallSeconds=$sw.Elapsed.TotalSeconds; stdout=(Get-Content -LiteralPath (Join-Path $run "$name.out") -Raw); stderr=(Get-Content -LiteralPath (Join-Path $run "$name.err") -Raw)}
}
$rows | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $run 'cli-results.json') -Encoding UTF8
$rows | Format-List
if (($rows | Where-Object { $_.case -ne 'over-budget' -and $_.exit -ne 0 }) -or (($rows | Where-Object case -eq 'over-budget').exit -ne 1)) { throw 'Unexpected CLI result' }
& $Python (Join-Path $PSScriptRoot 'verify_glb.py') $run
if ($LASTEXITCODE -ne 0) { throw 'GLB validation failed' }
Write-Output "Results: $run"
