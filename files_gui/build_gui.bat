@echo off
REM ============================================================
REM  build_gui.bat — One-click builder for ExamApp GUI (Windows)
REM  Double-click this file from the project root to build.
REM  No browser required — pure native Windows desktop app.
REM ============================================================

echo.
echo  ============================================================
echo   ExamApp GUI — Windows EXE Builder
echo  ============================================================
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo  ERROR: Python not found. Please install Python 3.10+ and add it to PATH.
    pause
    exit /b 1
)

echo  [1/3] Installing PyInstaller...
pip install pyinstaller --quiet
if errorlevel 1 (
    echo  ERROR: pip install failed.
    pause
    exit /b 1
)

echo  [2/3] Building GUI EXE with PyInstaller...
pyinstaller exam_app_gui.spec --noconfirm
if errorlevel 1 (
    echo  ERROR: PyInstaller build failed.
    pause
    exit /b 1
)

echo  [3/3] Done!
echo.
echo  Your app is ready in:  dist\ExamApp\
echo  Run it with:           dist\ExamApp\ExamApp.exe
echo.
echo  No browser needed — opens as a native desktop window!
echo  To distribute: zip the entire dist\ExamApp\ folder.
echo.
pause
