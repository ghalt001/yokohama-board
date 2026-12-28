# 横浜武道館のイベントページを、この PC(日本の家庭用回線)から取得して Cloudflare Worker に送る。
# 武道館のサイトは GitHub / Cloudflare のサーバーからのアクセスを断る(403)ため、PC が代わりに取ってくる。
# 毎日の自動実行は tools/register_task.ps1 で登録する。手で試すときは: powershell -File tools\push_budokan.ps1
#
# 必要な設定(ユーザー環境変数。register_task.ps1 が案内する):
#   BOARD_URL   = Worker の URL(例 https://yokohama-board.halt-c19.workers.dev)
#   BOARD_TOKEN = API_TOKEN と同じ合言葉(GitHub の SYNC_TOKEN と同じもの)
param(
  [string]$WorkerUrl = $env:BOARD_URL,
  [string]$Token = $env:BOARD_TOKEN,
  [switch]$NoRefresh  # 付けると、送ったあとにボードの作り直しを依頼しない
)
$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$logDir = Join-Path $env:LOCALAPPDATA "yokohama-board"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$logFile = Join-Path $logDir "push.log"
function Log($msg) {
  $line = "{0} {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $msg
  Write-Host $line
  Add-Content -Path $logFile -Value $line -Encoding UTF8
}

if (-not $WorkerUrl -or -not $Token) {
  Log "NG 環境変数 BOARD_URL / BOARD_TOKEN が未設定です"
  exit 2
}
$WorkerUrl = $WorkerUrl.TrimEnd("/")
$ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
$base = "https://www.yokohama-budokan.com/event/"

# Python 側(board/util.py の Fetcher._key)と同じキー: "page-" + URL の SHA1 の先頭20文字
function Get-Key([string]$u) {
  $sha = [Security.Cryptography.SHA1]::Create()
  $h = $sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($u))
  return "page-" + ((($h | ForEach-Object { $_.ToString("x2") }) -join "").Substring(0, 20))
}

$today = Get-Date
$targets = @($today, $today.AddMonths(1))
$failed = 0
foreach ($d in $targets) {
  # URL は Python 側と同じ書き方(月は0埋めしない): ?year=2026&month=1
  $u = "{0}?year={1}&month={2}" -f $base, $d.Year, $d.Month
  try {
    $r = Invoke-WebRequest -Uri $u -UserAgent $ua -UseBasicParsing -Headers @{ "Accept-Language" = "ja,en-US;q=0.7,en;q=0.3" } -TimeoutSec 60
    $bytes = $r.RawContentStream.ToArray()
    # エラーページや空のページで、前回の良い控えを上書きしないための確認
    $text = [Text.Encoding]::UTF8.GetString($bytes)
    if ($bytes.Length -lt 5000 -or $text -notmatch "<table") { throw "表のあるページではありません(サイズ $($bytes.Length))" }
    $body = @{ b64 = [Convert]::ToBase64String($bytes); t = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() } | ConvertTo-Json -Compress
    Invoke-RestMethod -Method Put -Uri ("{0}/cache?key={1}" -f $WorkerUrl, (Get-Key $u)) `
      -Headers @{ Authorization = "Bearer $Token" } -ContentType "application/json" -Body $body -TimeoutSec 60 | Out-Null
    Log ("OK {0}年{1}月 {2} KB を送信" -f $d.Year, $d.Month, [math]::Round($bytes.Length / 1024))
  } catch {
    $failed++
    Log ("NG {0}年{1}月: {2}" -f $d.Year, $d.Month, $_.Exception.Message)
  }
}

if ($failed -eq 0 -and -not $NoRefresh) {
  try {
    Invoke-RestMethod -Method Post -Uri "$WorkerUrl/dispatch" -Headers @{ Authorization = "Bearer $Token" } -TimeoutSec 60 | Out-Null
    Log "OK ボードの作り直しを依頼しました"
  } catch {
    Log ("NG ボードの作り直しの依頼に失敗: {0}" -f $_.Exception.Message)
  }
}
exit ([int]($failed -gt 0))
