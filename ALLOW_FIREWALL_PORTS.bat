@echo off
title SUV Tech Solutions - Fix Windows Firewall (Clear Blocks + Allow)
echo ====================================================================
echo  SUV Tech Solutions WT TKD Server v8 - Complete Firewall Fix
echo  1. Removes ANY explicit BLOCK rules (which override Allow rules!)
echo  2. Allows TCP 8080 (App/WebSocket) & UDP 8089 (Auto-Discovery)
echo  3. Allows SUV_Tech_Solutions_PC_Control.exe and python.exe
echo ====================================================================
echo.
net session >nul 2>&1
if %errorLevel% neq 0 (
    echo Requesting Administrator permission...
    powershell -Command "Start-Process '%~f0' -Verb RunAs"
    exit /b
)
set "APP_DIR=%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "Write-Host 'Scanning for explicit Windows Firewall BLOCK rules...' -ForegroundColor Yellow; " ^
  "$removed = 0; " ^
  "Get-NetFirewallRule -Direction Inbound -Action Block -ErrorAction SilentlyContinue | ForEach-Object { " ^
  "  $af = $_ | Get-NetFirewallApplicationFilter -ErrorAction SilentlyContinue; " ^
  "  $pf = $_ | Get-NetFirewallPortFilter -ErrorAction SilentlyContinue; " ^
  "  if (($af -and ($af.Program -match 'SUV_Tech|pythonw?\.exe')) -or ($_.DisplayName -match 'SUV|TKD|python') -or ($pf -and ($pf.LocalPort -in @('8080','8089')))) { " ^
  "    Write-Host ('  Removed BLOCK rule: ' + $_.DisplayName) -ForegroundColor Red; " ^
  "    Remove-NetFirewallRule -Name $_.Name -ErrorAction SilentlyContinue; $removed++ " ^
  "  } " ^
  "}; " ^
  "if ($removed -eq 0) { Write-Host '  No conflicting BLOCK rules found.' -ForegroundColor Gray }; " ^
  "netsh advfirewall firewall delete rule name='SUV Tech TKD Server TCP 8080' >$null 2>&1; " ^
  "netsh advfirewall firewall delete rule name='SUV Tech TKD Discovery UDP 8089' >$null 2>&1; " ^
  "netsh advfirewall firewall delete rule name='SUV Tech TKD App' >$null 2>&1; " ^
  "netsh advfirewall firewall add rule name='SUV Tech TKD Server TCP 8080' dir=in action=allow protocol=TCP localport=8080 profile=any; " ^
  "netsh advfirewall firewall add rule name='SUV Tech TKD Discovery UDP 8089' dir=in action=allow protocol=UDP localport=8089 profile=any; " ^
  "$exePaths = Get-ChildItem -Path '%APP_DIR%' -Recurse -Filter 'SUV_Tech_Solutions_PC_Control.exe' -ErrorAction SilentlyContinue; " ^
  "foreach ($e in $exePaths) { netsh advfirewall firewall add rule name='SUV Tech TKD App' dir=in action=allow program=$e.FullName enable=yes profile=any; Write-Host ('  Allowed EXE: ' + $e.FullName) -ForegroundColor Green }; " ^
  "$py = (Get-Command python.exe -ErrorAction SilentlyContinue); if ($py) { netsh advfirewall firewall add rule name='SUV Tech TKD App' dir=in action=allow program=$py.Source enable=yes profile=any; Write-Host ('  Allowed Python: ' + $py.Source) -ForegroundColor Green }; " ^
  "Write-Host ''; Write-Host 'Active Network Profiles:' -ForegroundColor Cyan; " ^
  "Get-NetConnectionProfile | Format-Table Name, InterfaceAlias, NetworkCategory -AutoSize; " ^
  "Write-Host 'PC IPv4 Addresses (use Wi-Fi or Hotspot IP on phone):' -ForegroundColor Cyan; " ^
  "Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } | Format-Table InterfaceAlias, IPAddress -AutoSize"
echo.
echo [DONE] Firewall configured for Private, Public, and Domain networks!
echo Test from your phone's Chrome browser: http://YOUR-PC-IP:8080/api/ping
echo (Note: if you also have McAfee / Quick Heal / Norton / Avast, allow port 8080 there too.)
echo.
pause
