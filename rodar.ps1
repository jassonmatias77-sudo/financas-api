# rodar.ps1 — aplica DDL, semeia, roda painel, testes e sobe a API.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "== 1. Aplicar DDL (schema financas) =="
python -m financeira --aplicar-ddl

Write-Host "== 2. Semear dados de demonstração =="
python -m financeira --semear

Write-Host "== 3. Painel: ciclo completo =="
python -m financeira --painel

Write-Host "== 4. Testes (schema financas_test) =="
python -m pytest testes -q --basetemp="$PSScriptRoot\.pytest_tmp"

Write-Host "== 5. API em http://localhost:8601 =="
uvicorn api:app --port 8601
