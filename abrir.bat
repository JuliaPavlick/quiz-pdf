@echo off
rem Abre o Questoes do PDF: liga o servidor (se ainda nao estiver ligado) e abre o navegador.
title Questoes do PDF
cd /d "%~dp0"

rem Ja esta rodando? Entao so abre o navegador.
powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort 5050 -State Listen -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }"
if %errorlevel%==0 (
  start "" http://127.0.0.1:5050
  exit /b
)

rem Primeira vez: cria o ambiente e instala as dependencias
if not exist ".venv\Scripts\python.exe" (
  echo Preparando o ambiente pela primeira vez...
  uv venv .venv || goto erro
  uv pip install -p .venv\Scripts\python.exe -r requirements.txt || goto erro
)

rem O Ollama precisa estar aberto para gerar as questoes
powershell -NoProfile -Command "try { Invoke-RestMethod http://127.0.0.1:11434/api/version -TimeoutSec 2 | Out-Null } catch { exit 1 }"
if not %errorlevel%==0 (
  echo Abrindo o Ollama...
  start "" ollama serve
  timeout /t 3 /nobreak >nul
)

echo Ligando o servidor. Para desligar, feche esta janela.
rem Abre o navegador assim que o servidor responder (espera ate 60 segundos)
start "" /b powershell -NoProfile -WindowStyle Hidden -Command "for ($i = 0; $i -lt 120; $i++) { try { Invoke-WebRequest http://127.0.0.1:5050/ -UseBasicParsing -TimeoutSec 1 | Out-Null; Start-Process http://127.0.0.1:5050; break } catch { Start-Sleep -Milliseconds 500 } }"
".venv\Scripts\python.exe" app.py
exit /b

:erro
echo.
echo Nao consegui preparar o ambiente. Confira se o uv esta instalado.
pause
