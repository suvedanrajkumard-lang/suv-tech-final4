@echo off
title Build SUV_Tech_Solutions_PC_Control.exe (v8)
pip install pyinstaller
pyinstaller --noconfirm --onefile --windowed --name "SUV_Tech_Solutions_PC_Control" --icon "pc_control\assets\suv_logo.ico" --paths "pc_control" --hidden-import "qr_pure" --add-data "pc_control\web;web" --add-data "pc_control\assets;assets" pc_control\launcher.py
echo.
echo Build complete! Find your EXE in dist\SUV_Tech_Solutions_PC_Control.exe
pause
