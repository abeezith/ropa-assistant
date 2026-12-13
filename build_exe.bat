@echo off
REM Local Windows build (alternative to GitHub Actions). Needs Python 3.11/3.12 on PATH.
python -m venv .venv || goto :err
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements-dev.txt || goto :err
python -m pytest -q tests || goto :err
pyinstaller --noconfirm ropa_assistant.spec || goto :err
dist\ROPA-Assistant.exe --selftest selftest_report.json
if errorlevel 1 (echo SELFTEST FAILED - see selftest_report.json & goto :err)
echo.
echo Built dist\ROPA-Assistant.exe  (selftest passed)
goto :eof
:err
echo Build failed.
exit /b 1
