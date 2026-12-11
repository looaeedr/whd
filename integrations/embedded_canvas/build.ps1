param([Parameter(Mandatory=$true)][string]$SdkRoot)
$ErrorActionPreference='Stop'
$core=Join-Path $SdkRoot 'lib\net45\Microsoft.Web.WebView2.Core.dll'
$loader=Join-Path $SdkRoot 'runtimes\win-x64\native\WebView2Loader.dll'
$csc=Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
foreach($file in $core,$loader,$csc) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing build dependency: $file" }
}
Push-Location -LiteralPath $PSScriptRoot
try {
    # Keep npm files with this checkout. No global install or postinstall.
    npm.cmd ci --ignore-scripts --no-audit --no-fund --cache ./.npm-cache
    if ($LASTEXITCODE) { throw 'npm ci failed' }
    npm.cmd run build
    if ($LASTEXITCODE) { throw 'viewer bundle build failed' }
    & $csc /nologo /target:winexe /platform:x64 /r:System.Windows.Forms.dll /r:System.Drawing.dll "/r:$core" /out:dist\WhdCanvasHost.exe CanvasHost.cs
    if ($LASTEXITCODE) { throw 'CanvasHost compilation failed' }
    Copy-Item -LiteralPath $core,$loader -Destination .\dist
    Copy-Item -LiteralPath .\index.html -Destination .\dist\site\index.html
    Write-Output (Join-Path $PSScriptRoot 'dist')
}
finally { Pop-Location }
