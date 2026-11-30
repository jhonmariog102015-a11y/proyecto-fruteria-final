@echo off
REM ============================================================================
REM Pruebas con cobertura (Windows). Ejecutar desde la carpeta del proyecto:
REM     scripts\pruebas.bat
REM Falla si alguna prueba falla o si la cobertura baja del 85 % (.coveragerc).
REM Las pruebas de navegador (Playwright + Edge) se corren aparte con:
REM     venv\Scripts\python.exe manage.py test principal --tag navegador
REM ============================================================================
setlocal
cd /d "%~dp0.."
set PYTHONIOENCODING=utf-8
set PY=venv\Scripts\python.exe
if not exist "%PY%" set PY=python

%PY% -m coverage erase
%PY% -m coverage run manage.py test principal --exclude-tag navegador
if errorlevel 1 (
    echo.
    echo Hay pruebas que fallaron.
    exit /b 1
)
%PY% -m coverage report
if errorlevel 1 (
    echo.
    echo La cobertura quedo por debajo del 85 %%.
    exit /b 1
)
%PY% -m coverage html
echo.
echo Listo: el detalle de la cobertura esta en htmlcov\index.html
endlocal
