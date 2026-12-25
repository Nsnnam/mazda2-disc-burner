@echo off
chcp 65001 >nul
title Mazda 2 (2015) Disc Burner - Kiem tra & Cai dat tu dong
cd /d "%~dp0"

echo ============================================================
echo   MAZDA 2 (2015) DISC BURNER - KIEM TRA ^& CAI DAT TU DONG
echo ============================================================
echo.

where ffmpeg >nul 2>&1
if errorlevel 1 (
    echo [!] Chua tim thay FFmpeg tren may tinh.
    where winget >nul 2>&1
    if errorlevel 1 (
        echo [X] May tinh chua co WinGet. Vui long cai App Installer tu Microsoft Store
        echo     hoac tai FFmpeg thu cong va dat ffmpeg.exe + ffprobe.exe cung thu muc voi app.
        pause
    ) else (
        echo [*] Dang tu dong cai dat FFmpeg qua WinGet ^(co the mat 1-3 phut^)...
        winget install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements
        if errorlevel 1 (
            echo [!] Khong the tu dong cai FFmpeg. Ban van co the mo app va thu lai trong muc 'Kiem tra / Cai dat'.
            pause
        ) else (
            echo [OK] Da cai dat FFmpeg thanh cong!
        )
    )
) else (
    echo [OK] Da co san FFmpeg.
)

echo.
if exist "Mazda2DiscBurner.exe" (
    echo [*] Dang khoi chay Mazda2DiscBurner.exe ...
    start "" "Mazda2DiscBurner.exe"
) else if exist "dist\Mazda2DiscBurner.exe" (
    echo [*] Dang khoi chay dist\Mazda2DiscBurner.exe ...
    start "" "dist\Mazda2DiscBurner.exe"
) else (
    where python >nul 2>&1
    if errorlevel 1 (
        echo [!] Chua tim thay Python. Dang thu cai Python 3 qua WinGet...
        winget install --id Python.Python.3.12 -e --accept-source-agreements --accept-package-agreements
    )
    echo [*] Dang khoi chay app.py ...
    python app.py
)
