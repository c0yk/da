@echo off
cd /d "%~dp0"

echo Checking for Python...
python --version
if errorlevel 1 (
    echo.
    echo ERROR: Python was not found. Install Python from https://www.python.org/downloads/
    echo and tick "Add python.exe to PATH".
    pause
    exit /b 1
)

if not exist "assets\kon_altz.ico" (
    echo.
    echo ERROR: assets\kon_altz.ico is missing. Keep the "assets" folder next to this file.
    pause
    exit /b 1
)

echo.
echo Installing requirements...
python -m pip install --upgrade pip
python -m pip install pygame-ce vgamepad pyinstaller
if errorlevel 1 goto fail

echo.
echo Building exe (with the KON / ALTZ icon)...
python -m PyInstaller --noconfirm --clean --onefile --noconsole --name CancelBooster ^
    --icon "assets\kon_altz.ico" --collect-all vgamepad ^
    --hidden-import ctypes.wintypes --hidden-import tkinter.font launcher.py
if errorlevel 1 goto fail

echo.
echo Copying script and assets next to the exe...
copy /y cancel_booster.py dist\cancel_booster.py
if errorlevel 1 goto fail
xcopy /e /i /y assets dist\assets
if errorlevel 1 goto fail

echo.
echo Done! Your files are in the "dist" folder:
echo   dist\CancelBooster.exe
echo   dist\cancel_booster.py
echo   dist\assets\  (logo, icon and sounds)
echo Keep all three together. To update later, just replace cancel_booster.py.
echo If Explorer still shows the old icon, restart Explorer or move the exe to refresh it.
pause
exit /b 0

:fail
echo.
echo BUILD FAILED - scroll up to see the error.
pause
exit /b 1
