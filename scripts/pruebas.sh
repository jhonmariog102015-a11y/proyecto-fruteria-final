#!/usr/bin/env sh
# ============================================================================
# Pruebas con cobertura (Linux, macOS o Git Bash). Ejecutar desde cualquier carpeta:
#     sh scripts/pruebas.sh
# Falla si alguna prueba falla o si la cobertura baja del 85 % (.coveragerc).
# Las pruebas de navegador (Playwright + Edge/Chrome) se corren aparte con:
#     python manage.py test principal --tag navegador
# ============================================================================
set -e
cd "$(dirname "$0")/.."
export PYTHONIOENCODING=utf-8
if [ -x venv/Scripts/python.exe ]; then PY=venv/Scripts/python.exe
elif [ -x venv/bin/python ]; then PY=venv/bin/python
else PY=python3; fi

"$PY" -m coverage erase
"$PY" -m coverage run manage.py test principal --exclude-tag navegador
"$PY" -m coverage report || { echo; echo "La cobertura quedó por debajo del 85 %."; exit 1; }
"$PY" -m coverage html
echo
echo "Listo: el detalle de la cobertura está en htmlcov/index.html"
