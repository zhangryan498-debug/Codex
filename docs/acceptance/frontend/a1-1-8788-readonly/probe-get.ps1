# A1.1 read-only probe: sends GET requests only to http://127.0.0.1:8788 and logs each one.
# Bodies are not saved; only status, content-type, byte length, sha256 and selected JSON fields.
param([string]$Log, [string]$Out)
$ErrorActionPreference = 'Stop'
$inv = [Globalization.CultureInfo]::InvariantCulture
$base = 'http://127.0.0.1:8788'
$stranger = -join ((1..32) | ForEach-Object { '{0:x}' -f (Get-Random -Maximum 16) })
$paths = @(
  '/', '/app.css', '/workspace-design.css', '/app.js', '/workspace-design.js',
  '/api/session', '/api/model-workspace', '/api/tasks',
  "/api/tasks/$stranger",
  "/api/tasks/$stranger/provider-operations",
  "/api/tasks/$stranger/versions/1/psd",
  "/api/tasks/$stranger/versions/1/png?download=1",
  "/api/tasks/$stranger/files/mall_main_bundle"
)
$results = @()
foreach ($p in $paths) {
  $req = [System.Net.HttpWebRequest]::Create($base + $p)
  $req.Method = 'GET'
  $req.AllowAutoRedirect = $false
  $req.Timeout = 15000
  $t = [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ss.fffZ', $inv)
  try { $res = $req.GetResponse() } catch [System.Net.WebException] { $res = $_.Exception.Response; if (-not $res) { throw } }
  $ms = New-Object System.IO.MemoryStream
  $res.GetResponseStream().CopyTo($ms); $bytes = $ms.ToArray()
  $status = [int]$res.StatusCode; $ct = $res.ContentType; $res.Close()
  $sha = [BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($bytes)).Replace('-', '')
  "$t`tGET`t$base$($p.Replace($stranger,'<random-32hex>'))`t$status`t$ct`t$($bytes.Length)" | Out-File -Append -Encoding utf8 $Log
  $text = [Text.Encoding]::UTF8.GetString($bytes)
  $json = $null; if ($ct -match 'json') { try { $json = $text | ConvertFrom-Json } catch {} }
  $results += [pscustomobject]@{ path = $p.Replace($stranger, '<random-32hex>'); status = $status; content_type = $ct; bytes = $bytes.Length; sha256 = $sha
    title = if ($p -eq '/') { ([regex]::Match($text, '<title>(.*?)</title>')).Groups[1].Value } else { $null }
    error_code = if ($json -and $json.error) { $json.error.code } else { $null }
    json = $json }
}
$results | ForEach-Object {
  $o = [ordered]@{ path = $_.path; status = $_.status; content_type = $_.content_type; bytes = $_.bytes; sha256 = $_.sha256; title = $_.title; error_code = $_.error_code }
  if ($_.path -eq '/api/session') { $j = $_.json; $o.session = [ordered]@{ profile = $j.profile; model_workspace_customer = $j.model_workspace_customer; ordinary_visual_chain = $j.ordinary_visual_chain; model_workspace_preview = $j.model_workspace_preview; model_workspace_catalog_fixture = $j.model_workspace_catalog_fixture; fixtures = $j.fixtures; keys = @($j.PSObject.Properties.Name) } }
  if ($_.path -eq '/api/model-workspace') { $o.model_workspace_keys = @($_.json.PSObject.Properties.Name) }
  if ($_.path -eq '/api/tasks') { $o.task_count = @($_.json.tasks).Count }
  [pscustomobject]$o
} | ConvertTo-Json -Depth 6 | Out-File -Encoding utf8 $Out
