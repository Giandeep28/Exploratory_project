param(
    [string]$OutputDirectory = (Join-Path (Split-Path $PSScriptRoot -Parent) "backups"),
    [string]$OffsiteDirectory = ""
)

$projectRoot = Split-Path $PSScriptRoot -Parent
$absoluteOutputDirectory = [System.IO.Path]::GetFullPath($OutputDirectory)
New-Item -ItemType Directory -Force -Path $absoluteOutputDirectory | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$backupPath = Join-Path $absoluteOutputDirectory "shree_shyam_medical_store-$stamp.sql"
$zipPath = "$backupPath.zip"

$startInfo = [System.Diagnostics.ProcessStartInfo]::new()
$startInfo.FileName = "docker"
$startInfo.WorkingDirectory = $projectRoot
$startInfo.UseShellExecute = $false
$startInfo.RedirectStandardOutput = $true
$startInfo.RedirectStandardError = $true
$startInfo.CreateNoWindow = $true
$startInfo.Arguments = 'compose exec -T db sh -c "exec mysqldump --user=\"$MYSQL_USER\" --password=\"$MYSQL_PASSWORD\" --single-transaction \"$MYSQL_DATABASE\""'

$process = [System.Diagnostics.Process]::new()
$process.StartInfo = $startInfo
if (-not $process.Start()) { throw "Could not start Docker to create the MySQL backup." }
$stderrTask = $process.StandardError.ReadToEndAsync()
$output = [System.IO.File]::Create($backupPath)
try {
    $process.StandardOutput.BaseStream.CopyTo($output)
} finally {
    $output.Dispose()
}
$process.WaitForExit()
$stderr = $stderrTask.GetAwaiter().GetResult()
if ($process.ExitCode -ne 0) {
    Remove-Item -LiteralPath $backupPath -ErrorAction SilentlyContinue
    throw "MySQL backup failed: $stderr"
}

Compress-Archive -LiteralPath $backupPath -DestinationPath $zipPath -Force
Remove-Item -LiteralPath $backupPath -Force
Write-Output "Compressed MySQL backup saved to $zipPath"

if ($OffsiteDirectory) {
    $absoluteOffsite = [System.IO.Path]::GetFullPath($OffsiteDirectory)
    New-Item -ItemType Directory -Force -Path $absoluteOffsite | Out-Null
    $offsiteTarget = Join-Path $absoluteOffsite (Split-Path $zipPath -Leaf)
    Copy-Item -LiteralPath $zipPath -Destination $offsiteTarget -Force
    Write-Output "Copied backup to offsite directory: $offsiteTarget"
}
