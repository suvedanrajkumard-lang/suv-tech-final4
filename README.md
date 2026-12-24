# SUV Tech Solutions — WT Taekwondo Pro Scoring Suite (v8)

Zero-latency WebSocket offline LAN scoring suite for Windows PC Control (`.exe`) and Android Referee Client (`.apk`).

## Key Connection Fixes in v8
1. **Clears Explicit Windows Firewall `BLOCK` Rules:** Previously, canceling or dismissing a Windows Firewall popup created explicit Block rules for `SUV_Tech_Solutions_PC_Control.exe` or `python.exe` — and in Windows Firewall, explicit Block rules override Allow port rules. `ALLOW_FIREWALL_PORTS.bat` and the launcher's **`FIX WINDOWS FIREWALL`** button now delete those conflicting Block rules AND allow both ports (`TCP 8080`, `UDP 8089`) and the `.exe`/`python.exe` program across all profiles.
2. **Active Parallel TCP Subnet Scanner in Android APK (`v8.0.0`):** Even when routers or Windows/Android hotspots block UDP broadcast (`8089`), the APK scans the phone's own Wi-Fi/hotspot `/24` subnet on port `8080` automatically (`SCAN WI-FI`), working both on routers and when the phone itself is the hotspot host.
3. **Backward-Compatible Pre-Flight + Dual-Network Retry + `Connection: close`:** Server now honors `Connection: close` (forced on `/api/ping`) so `HttpURLConnection` never hangs; APK probes `/api/ping` → `/api/info` → `/api/state` and retries on the default network if `boundWifiNetwork` fails.
4. **Live Diagnostics on Both Ends:** The PC launcher & QR modal show **`Last Phone Hit: <IP> (<path>) @ <time>`**, and the Android APK shows the **Phone's own IPv4 address** plus a 1-tap **`OPEN IN CHROME BROWSER INSTEAD`** button on error.

## Rebuild `.exe` & `.apk` via GitHub Actions
1. Extract `SUV_Tech_Solutions_TKD_Pro_v8.zip` and upload the **inner files and folders** to your GitHub repository root.
2. Open **Actions** → **Build SUV Tech Solutions EXE and APK** → **Run workflow**.
3. Download both **`SUV_Tech_Solutions_PC_Control.exe`** and **`SUV_Tech_Solutions_Referee_Client.apk`** from **Artifacts**.
