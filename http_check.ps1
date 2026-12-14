# Verificação HTTP real da API em localhost:8601
# PowerShell 5.1: Invoke-WebRequest lança em não-2xx; capturamos status+corpo
$ProgressPreference = 'SilentlyContinue'
$base = 'http://127.0.0.1:8601'
$hoje = (Get-Date -Format 'yyyy-MM-dd')

function Req($method, $path, $body, $token) {
    $uri = "$base$path"
    $headers = @{}
    if ($token) { $headers['Authorization'] = "Bearer $token" }
    $code = $null; $content = $null
    try {
        if ($body) {
            $r = Invoke-WebRequest -UseBasicParsing -Method $method -Uri $uri -Body ($body | ConvertTo-Json) -ContentType 'application/json' -Headers $headers
        } else {
            $r = Invoke-WebRequest -UseBasicParsing -Method $method -Uri $uri -Headers $headers
        }
        $code = $r.StatusCode; $content = $r.Content
    } catch {
        # PS 5.1 lança em não-2xx e o stream fica vazio: status da exceção,
        # corpo lido com curl.exe (-o arquivo, -d @arquivo, sem newline no -w)
        $resp = $_.Exception.Response
        if ($resp) { $code = [int]$resp.StatusCode }
        $tmp = Join-Path $PSScriptRoot '.http_body.json'
        # h11 exige método em token válido: usar uppercase (-X Get/Post => "Invalid HTTP request")
        $metodo = $method.ToUpper()
        $curlArgs = @('-s', '-o', $tmp, '-w', '%{http_code}', '-X', $metodo, $uri)
        if ($token) { $curlArgs += @('-H', "Authorization: Bearer $token") }
        if ($body) {
            $bodyFile = Join-Path $PSScriptRoot '.http_body_in.json'
            ($body | ConvertTo-Json) | Set-Content $bodyFile -Encoding UTF8
            $curlArgs += @('-H', 'Content-Type: application/json', '--data', ('@' + $bodyFile))
        }
        $got = & curl.exe $curlArgs
        if (-not $code -and $got) { $code = ($got | Select-Object -Last 1) }
        if (Test-Path $tmp) { $content = Get-Content $tmp -Raw }
        Remove-Item $tmp, ($PSScriptRoot + '\.http_body_in.json') -ErrorAction SilentlyContinue
    }
    $obj = $null
    if ($content) { try { $obj = $content | ConvertFrom-Json } catch {} }
    return [pscustomobject]@{ code = $code; body = $obj; raw = $content }
}

for ($i = 0; $i -lt 20; $i++) {
    $h = Req 'Get' '/health' $null $null
    if ($h.code -eq 200) { break }
    Start-Sleep -Milliseconds 500
}

# 1. registro: usuário demo já existe da rodada anterior? 201 ou 409 estruturado
$r1 = Req 'Post' '/auth/registro' @{email='demo@portfolio.local'; nome='Demo'; senha='SenhaForte123!'} $null
"[1] POST /auth/registro -> $($r1.code) | $($r1.raw)"

# 2. login: token + expiração; segredo/hash não vazam na resposta
$r2 = Req 'Post' '/auth/login' @{email='demo@portfolio.local'; senha='SenhaForte123!'} $null
$token = $r2.body.token
"[2] POST /auth/login -> $($r2.code) | expira_em=$($r2.body.expira_em) usuario=$(($r2.body.usuario | ConvertTo-Json -Compress)) | segredo_na_resposta=$($r2.raw -match 'SenhaForte123!') | hash_na_resposta=$($r2.raw -match '\$2')"

# 3. rota protegida SEM token => 401 estruturado
$r3 = Req 'Get' '/contas' $null $null
"[3] GET /contas sem token -> $($r3.code) | $($r3.raw)"

# 4. rota protegida COM token => 200
$r4 = Req 'Get' '/contas' $null $token
"[4] GET /contas com token -> $($r4.code) | $($r4.raw)"

# 5. despesa válida => 201
$desc5 = "teste HTTP $(Get-Date -Format 'HH:mm:ss')"
$r5 = Req 'Post' '/lancamentos' @{tipo='despesa'; conta_id=1; categoria_id=2; valor=42; quantidade=2; data=$hoje; descricao=$desc5} $token
"[5] POST /lancamentos valida -> $($r5.code) | $($r5.raw)"

# 6. despesa INVÁLIDA (valor -10) => 400 com erro estruturado
$r6 = Req 'Post' '/lancamentos' @{tipo='despesa'; conta_id=1; categoria_id=2; valor=-10; quantidade=1; data=$hoje} $token
"[6] POST /lancamentos invalida -> $($r6.code) | $($r6.raw)"

# 7. transferência com saldo insuficiente => 409 (rollback; nada persiste)
$r7 = Req 'Post' '/transferencias' @{conta_origem_id=2; conta_destino_id=1; valor=999999; data=$hoje} $token
"[7] POST /transferencias insuficiente -> $($r7.code) | $($r7.raw)"
$pos7 = Req 'Get' '/contas' $null $token
"[7b] saldos após rollback: $($pos7.raw)"

# 8. relatório que FECHA
$r8 = Req 'Get' '/relatorio/mes?mes=2026-12' $null $token
"[8] GET /relatorio/mes -> $($r8.code) | receitas=$($r8.body.receitas) despesas=$($r8.body.despesas) resultado=$($r8.body.resultado_mes) delta_contas=$($r8.body.delta_saldo_contas) fechou=$($r8.body.fechou)"

# 9. update solto proibido => relatório NÃO fecha, com diff
python $PSScriptRoot\_tamper.py on
$r9 = Req 'Get' '/relatorio/mes?mes=2026-12' $null $token
"[9] GET /relatorio/mes apos update solto -> $($r9.code) | fechou=$($r9.body.fechou) divergencias=$(($r9.body.divergencias | ConvertTo-Json -Compress))"

# 10. restaura => fecha de novo
python $PSScriptRoot\_tamper.py off
$r10 = Req 'Get' '/relatorio/mes?mes=2026-12' $null $token
"[10] GET /relatorio/mes restaurado -> $($r10.code) | fechou=$($r10.body.fechou) resultado=$($r10.body.resultado_mes) delta_contas=$($r10.body.delta_saldo_contas)"

# 11. filtros com paginação
$r11 = Req 'Get' '/lancamentos?tipo=despesa&pagina=1&tamanho=2' $null $token
"[11] GET /lancamentos filtros+pagina -> $($r11.code) | total=$($r11.body.total) paginas=$($r11.body.paginas) itens=$(($r11.body.itens | ForEach-Object { $_.id }) -join ',')"

# 12. meta com valor inválido => 400
$r12 = Req 'Post' '/metas' @{categoria_id=2; mes='2026-12'; valor=-5} $token
"[12] POST /metas invalida -> $($r12.code) | $($r12.raw)"
