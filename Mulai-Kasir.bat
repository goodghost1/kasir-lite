@echo off
chcp 65001 >nul
title Kasir Lite - jangan tutup jendela ini selama kasir dipakai
cd /d "%~dp0"

echo ============================================
echo  KASIR LITE - mode HP + PC satu Wi-Fi
echo ============================================
echo.

where py >nul 2>nul
if %errorlevel%==0 (
  py -3 kasir.py --lan
  goto selesai
)

where python >nul 2>nul
if %errorlevel%==0 (
  python kasir.py --lan
  goto selesai
)

echo Python belum terpasang di PC ini.
echo.
echo 1. Buka https://www.python.org/downloads/windows/
echo 2. Unduh dan jalankan installer Python 3.
echo 3. PENTING: centang "Add python.exe to PATH" di layar pertama.
echo 4. Setelah selesai, klik dua kali file ini lagi.
echo.

:selesai
echo.
echo Kasir berhenti. Tekan tombol apa saja untuk menutup jendela ini.
pause >nul
