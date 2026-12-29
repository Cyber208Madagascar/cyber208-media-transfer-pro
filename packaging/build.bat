@echo off
rem Construit l'executable et l'installateur (a lancer sous Windows 10/11).
cd /d "%~dp0.."
py -3 -m venv .venv || goto :erreur
call .venv\Scripts\activate.bat
pip install -r requirements.txt -r requirements-dev.txt || goto :erreur
python -m pytest -q || goto :erreur
pyinstaller --noconfirm --clean --onefile --windowed --name CYBER208_MEDIA_TRANSFER_PRO main.py || goto :erreur
set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" (
  echo Executable pret dans dist\ . Installez Inno Setup 6 pour creer l'installateur.
  pause & exit /b 0
)
"%ISCC%" packaging\installer.iss || goto :erreur
echo Termine : dist\CYBER208_MEDIA_TRANSFER_PRO_Setup.exe
pause & exit /b 0
:erreur
echo ECHEC de la construction.
pause & exit /b 1
