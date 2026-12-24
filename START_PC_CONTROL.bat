@echo off
title SUV Tech Solutions - WT TKD Pro v8
echo Starting SUV Tech Solutions v8 (Complete Firewall Fix + Subnet Auto-Scan + QR)...
python pc_control\launcher.py
if errorlevel 1 (
    echo.
    echo Python 3 was not found. Download SUV_Tech_Solutions_PC_Control.exe from GitHub Actions or install Python 3.11+.
    pause
)
