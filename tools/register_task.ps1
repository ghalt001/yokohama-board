# push_budokan.ps1 を、Windows のタスクスケジューラに登録する(毎日 2:30 と、ログオン時)。
# PC が 2:30 に起きていなくても、次に使い始めたとき(StartWhenAvailable / ログオン時)に動く。
# 使い方(PowerShell):  powershell -ExecutionPolicy Bypass -File tools\register_task.ps1
# 管理者権限は不要。やめるとき: Unregister-ScheduledTask -TaskName YokohamaBoardBudokan -Confirm:$false
$ErrorActionPreference = "Stop"
$script = Join-Path $PSScriptRoot "push_budokan.ps1"
if (-not (Test-Path $script)) { throw "push_budokan.ps1 が同じフォルダにありません" }
if (-not $env:BOARD_URL -or -not $env:BOARD_TOKEN) {
  Write-Host "先に、次の2つを設定してください(設定後は PowerShell を開き直す):"
  Write-Host '  setx BOARD_URL "https://yokohama-board.halt-c19.workers.dev"'
  Write-Host '  setx BOARD_TOKEN "(Cloudflare の API_TOKEN と同じ合言葉)"'
  exit 2
}
$action = New-ScheduledTaskAction -Execute "powershell.exe" `
  -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`""
$triggers = @((New-ScheduledTaskTrigger -Daily -At "2:30AM"), (New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME))
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
  -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
Register-ScheduledTask -TaskName "YokohamaBoardBudokan" -Action $action -Trigger $triggers -Settings $settings `
  -Description "横浜ボード: 武道館のページをこのPCから取得して送る" -Force | Out-Null
Write-Host "登録しました。ログ: $env:LOCALAPPDATA\yokohama-board\push.log"
Write-Host "今すぐ試すには: powershell -ExecutionPolicy Bypass -File `"$script`""
