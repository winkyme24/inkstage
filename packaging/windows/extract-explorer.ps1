param(
    [string]$Archive,
    [string]$Destination,
    [int]$ExpectedFiles,
    [long]$ExpectedBytes
)

$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Path $Destination | Out-Null
$shell = New-Object -ComObject Shell.Application
$zip = $shell.NameSpace($Archive)
$folder = $shell.NameSpace($Destination)
if (!$zip -or !$folder) { throw 'Explorer could not open the ZIP or destination.' }
$folder.CopyHere($zip.Items(), 1044)
$deadline = [DateTime]::UtcNow.AddMinutes(3)
do {
    $total = Get-ChildItem -LiteralPath $Destination -Recurse -File |
        Measure-Object -Property Length -Sum
    if ($total.Count -eq $ExpectedFiles -and $total.Sum -eq $ExpectedBytes) { exit 0 }
    Start-Sleep -Milliseconds 500
} while ([DateTime]::UtcNow -lt $deadline)
throw "Explorer extracted $($total.Count) of $ExpectedFiles files."
