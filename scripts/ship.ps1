param(
  [Parameter(ValueFromRemainingArguments = $true)]
  [string[]]$PassArgs
)
$ErrorActionPreference = "Stop"
& node "$PSScriptRoot\auto-push-package.mjs" @PassArgs
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
