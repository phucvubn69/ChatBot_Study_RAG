@echo off
setlocal
cd /d "%~dp0"

set "APP_PYTHON=venv\Scripts\python.exe"
if exist "%APP_PYTHON%" (
  "%APP_PYTHON%" -c "import sys; assert (3, 10) <= sys.version_info < (3, 15)" >nul 2>&1 && goto install
)

set "APP_VENV=.venv"
set "APP_PYTHON=%APP_VENV%\Scripts\python.exe"
if exist "%APP_PYTHON%" (
  "%APP_PYTHON%" -c "import sys; assert (3, 10) <= sys.version_info < (3, 15)" >nul 2>&1 && goto install
  set "APP_VENV=.venv-local"
  set "APP_PYTHON=.venv-local\Scripts\python.exe"
)

if exist "%APP_PYTHON%" (
  "%APP_PYTHON%" -c "import sys; assert (3, 10) <= sys.version_info < (3, 15)" >nul 2>&1 && goto install
)
echo [1/3] Dang tao moi truong ao Python...
py -3.12 -c "import sys" >nul 2>&1 && py -3.12 -m venv "%APP_VENV%" && goto install
set "PYTHON312=%LOCALAPPDATA%\Python\pythoncore-3.12-64\python.exe"
if exist "%PYTHON312%" (
  "%PYTHON312%" -m venv "%APP_VENV%" && goto install
)
python -c "import sys; assert (3, 10) <= sys.version_info < (3, 15)" >nul 2>&1 && python -m venv "%APP_VENV%" && goto install
echo [LOI] Khong tao duoc moi truong ao. Hay kiem tra Python 3.12 va quyen ghi thu muc.
pause
exit /b 1

:install
echo [2/3] Dang kiem tra va cai dat thu vien (lan dau co the mat vai phut)...
"%APP_PYTHON%" -X utf8 -m pip install -q --disable-pip-version-check --progress-bar off -r requirements.txt || (
  echo [LOI] Cai dat thu vien that bai. Kiem tra ket noi mang roi thu lai.
  pause
  exit /b 1
)

if not exist .env copy .env.example .env >nul

echo [3/3] Dang khoi dong may chu Flask. Mo dia chi duoc in ben duoi.
"%APP_PYTHON%" -X utf8 app.py
set "APP_STATUS=%ERRORLEVEL%"
pause
exit /b %APP_STATUS%
