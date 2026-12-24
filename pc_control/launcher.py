import os
import sys
import ctypes
import subprocess
import webbrowser
import tkinter as tk
from tkinter import messagebox
from server import start_server, get_lan_ip, get_all_lan_ips, set_preferred_lan_ip, get_resource_dir, get_data_dir
import qr_pure

PORT = 8080

def open_in_app_mode(url, fullscreen=False):
    if sys.platform.startswith("win"):
        candidates = [
            os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
            os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
        ]
        for exe in candidates:
            if os.path.isfile(exe):
                try:
                    args = [exe, f"--app={url}", "--start-maximized"]
                    if fullscreen:
                        args.append("--start-fullscreen")
                    subprocess.Popen(args)
                    return
                except Exception:
                    pass
    webbrowser.open(url)

def allow_windows_firewall():
    if not sys.platform.startswith("win"):
        messagebox.showinfo("Firewall Helper", "Firewall auto-rule helper is for Windows.\nOn Linux/macOS, ensure TCP port 8080 and UDP port 8089 are allowed.")
        return
    try:
        exe_path = os.path.abspath(sys.executable)
        ps_script = (
            "$exe = '" + exe_path.replace("'", "''") + "'; "
            "Write-Host '--- Removing any BLOCK rules overriding SUV Tech / Python ---' -ForegroundColor Yellow; "
            "Get-NetFirewallRule -Direction Inbound -Action Block -ErrorAction SilentlyContinue | ForEach-Object { "
            "  $af = $_ | Get-NetFirewallApplicationFilter -ErrorAction SilentlyContinue; "
            "  $pf = $_ | Get-NetFirewallPortFilter -ErrorAction SilentlyContinue; "
            "  if (($af -and ($af.Program -match 'SUV_Tech|pythonw?\.exe')) -or ($_.DisplayName -match 'SUV|TKD|python') -or ($pf -and ($pf.LocalPort -in @('8080','8089')))) { "
            "    Write-Host ('  Removed BLOCK rule: ' + $_.DisplayName) -ForegroundColor Red; "
            "    Remove-NetFirewallRule -Name $_.Name -ErrorAction SilentlyContinue "
            "  } "
            "}; "
            "netsh advfirewall firewall delete rule name='SUV Tech TKD Server TCP 8080' >$null 2>&1; "
            "netsh advfirewall firewall delete rule name='SUV Tech TKD Discovery UDP 8089' >$null 2>&1; "
            "netsh advfirewall firewall delete rule name='SUV Tech TKD App' >$null 2>&1; "
            "netsh advfirewall firewall add rule name='SUV Tech TKD Server TCP 8080' dir=in action=allow protocol=TCP localport=8080 profile=any; "
            "netsh advfirewall firewall add rule name='SUV Tech TKD Discovery UDP 8089' dir=in action=allow protocol=UDP localport=8089 profile=any; "
            "if (Test-Path $exe) { netsh advfirewall firewall add rule name='SUV Tech TKD App' dir=in action=allow program=$exe enable=yes profile=any }; "
            "Write-Host ''; Write-Host 'Active Windows Network Profiles:' -ForegroundColor Cyan; "
            "Get-NetConnectionProfile | Format-Table Name, InterfaceAlias, NetworkCategory -AutoSize; "
            "Write-Host '[SUCCESS] Explicit BLOCK rules cleared & ports 8080/8089 + EXE allowed!' -ForegroundColor Green; "
            "Read-Host 'Press Enter to close'"
        )
        ret = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", "powershell.exe",
            f'-NoProfile -ExecutionPolicy Bypass -Command "{ps_script}"',
            None, 1
        )
        if ret <= 32:
            messagebox.showwarning(
                "SUV Tech Solutions",
                "Could not launch elevated firewall prompt.\nRight-click ALLOW_FIREWALL_PORTS.bat and select 'Run as administrator'."
            )
    except Exception as e:
        messagebox.showerror("SUV Tech Solutions", f"Firewall helper error:\n{e}")

def main():
    try:
        httpd, state_mgr, broadcaster = start_server(PORT)
    except OSError as e:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(
            "SUV Tech Solutions",
            f"Port {PORT} is already in use.\nSUV Tech Solutions PC Control may already be running.\n\n{e}"
        )
        return

    res_dir = get_resource_dir()
    data_dir = get_data_dir()

    root = tk.Tk()
    root.title("SUV Tech Solutions — WT TKD Scoring Server v8")
    root.geometry("720x615")
    root.resizable(False, False)
    root.configure(bg="#060B14")

    ico_path = os.path.join(res_dir, "assets", "suv_logo.ico")
    if os.path.isfile(ico_path) and sys.platform.startswith("win"):
        try:
            root.iconbitmap(ico_path)
        except Exception:
            pass

    hdr = tk.Frame(root, bg="#060B14")
    hdr.pack(fill="x", padx=22, pady=(14, 8))
    logo_path = os.path.join(res_dir, "assets", "suv_logo_small.png")
    if os.path.isfile(logo_path):
        try:
            logo_img = tk.PhotoImage(file=logo_path)
            lbl = tk.Label(hdr, image=logo_img, bg="#FFFFFF", bd=0)
            lbl.image = logo_img
            lbl.pack(side="left", padx=(0, 14))
        except Exception:
            pass
    hdr_txt = tk.Frame(hdr, bg="#060B14")
    hdr_txt.pack(side="left", fill="y")
    tk.Label(hdr_txt, text="SUV TECH SOLUTIONS", font=("Segoe UI", 21, "bold"), fg="#38BDF8", bg="#060B14").pack(anchor="w", pady=(8, 0))
    tk.Label(hdr_txt, text="WT TAEKWONDO PRO v8 • OFFLINE LAN + QR + CSV BULK QUEUE", font=("Segoe UI", 9, "bold"), fg="#94A3B8", bg="#060B14").pack(anchor="w")

    body = tk.Frame(root, bg="#060B14")
    body.pack(fill="both", expand=True, padx=22, pady=4)

    left = tk.Frame(body, bg="#060B14")
    left.pack(side="left", fill="both", expand=True, padx=(0, 14))

    card = tk.Frame(left, bg="#0E182B", highlightbackground="#233B63", highlightthickness=1)
    card.pack(fill="x", pady=(0, 10))

    tk.Label(card, text="● ZERO-LATENCY WEBSOCKET SERVER ONLINE (PORT 8080)", font=("Segoe UI", 9, "bold"), fg="#22C55E", bg="#0E182B").pack(anchor="w", padx=12, pady=(10, 4))

    # IP Adapter Selector (fixes wrong VirtualBox/WSL/Ethernet IP offline!)
    ip_row = tk.Frame(card, bg="#0E182B")
    ip_row.pack(fill="x", padx=12, pady=2)
    tk.Label(ip_row, text="IP:", font=("Segoe UI", 10, "bold"), fg="#94A3B8", bg="#0E182B").pack(side="left")

    ip_var = tk.StringVar(value=f"{get_lan_ip()}")
    ip_menu_holder = {"menu": None, "ips": []}

    def copy_ip():
        cur_ip = get_lan_ip()
        root.clipboard_clear()
        root.clipboard_append(f"http://{cur_ip}:{PORT}/referee?auto=1")
        copy_btn.config(text="COPIED ✓", bg="#15803D")
        root.after(1500, lambda: copy_btn.config(text="COPY URL", bg="#1E293B"))

    copy_btn = tk.Button(ip_row, text="COPY URL", command=copy_ip, font=("Segoe UI", 8, "bold"), bg="#1E293B", fg="#E2E8F0", relief="flat", padx=8, pady=2, cursor="hand2")
    copy_btn.pack(side="right")

    def on_ip_select(choice):
        chosen_ip = choice.split(" ")[0].strip()
        set_preferred_lan_ip(chosen_ip)
        last_qr_ip[0] = None
        update_qr(chosen_ip)

    ip_menu = tk.OptionMenu(ip_row, ip_var, get_lan_ip(), command=on_ip_select)
    ip_menu.config(font=("Consolas", 11, "bold"), bg="#14233C", fg="#FACC15", activebackground="#2563EB", activeforeground="#FFFFFF", highlightthickness=0, bd=0, cursor="hand2")
    ip_menu["menu"].config(bg="#0E182B", fg="#F8FAFC", font=("Consolas", 9, "bold"))
    ip_menu.pack(side="left", padx=(6, 6))
    ip_menu_holder["menu"] = ip_menu

    court_row = tk.Frame(card, bg="#0E182B")
    court_row.pack(fill="x", padx=12, pady=(4, 2))
    tk.Label(court_row, text="Court:", font=("Segoe UI", 10, "bold"), fg="#94A3B8", bg="#0E182B").pack(side="left")
    court_options = [f"COURT {i}" for i in range(1, 13)]
    with state_mgr.lock:
        init_mat = state_mgr.state["brand"].get("mat", "COURT 1")
    if init_mat not in court_options:
        court_options.insert(0, init_mat)
    court_var = tk.StringVar(value=init_mat)
    def on_court_change(val):
        state_mgr.handle_action({"action": "update_brand", "mat": val})
    court_menu = tk.OptionMenu(court_row, court_var, *court_options, command=on_court_change)
    court_menu.config(font=("Segoe UI", 9, "bold"), bg="#1E293B", fg="#FACC15", activebackground="#2563EB", activeforeground="#FFFFFF", highlightthickness=0, bd=0, cursor="hand2")
    court_menu["menu"].config(bg="#0E182B", fg="#F8FAFC", font=("Segoe UI", 9, "bold"))
    court_menu.pack(side="left", padx=(8, 0))

    judges_var = tk.StringVar(value="Assigned: None   |   Mode: KYORUGI")
    tk.Label(card, textvariable=judges_var, font=("Segoe UI", 9, "bold"), fg="#CBD5E1", bg="#0E182B", wraplength=380, justify="left").pack(anchor="w", padx=12, pady=(4, 2))

    hit_var = tk.StringVar(value="Last Phone Hit: Waiting for mobile...")
    hit_lbl = tk.Label(card, textvariable=hit_var, font=("Consolas", 8, "bold"), fg="#94A3B8", bg="#0E182B", wraplength=380, justify="left")
    hit_lbl.pack(anchor="w", padx=12, pady=(0, 9))

    def mk_btn(text, bg, fg, cmd):
        b = tk.Button(
            left, text=text, command=cmd,
            font=("Segoe UI", 11, "bold"), bg=bg, fg=fg,
            activebackground=bg, activeforeground=fg,
            relief="flat", cursor="hand2", pady=10
        )
        b.pack(fill="x", pady=4)
        return b

    mk_btn("OPEN PC CONTROL CONSOLE", "#1D4ED8", "#FFFFFF", lambda: open_in_app_mode(f"http://127.0.0.1:{PORT}/control"))
    mk_btn("OPEN BROADCAST TV DISPLAY (HDMI)", "#D97706", "#FFFFFF", lambda: open_in_app_mode(f"http://127.0.0.1:{PORT}/tv"))
    mk_btn("OPEN REFEREE CLIENT PREVIEW", "#0F766E", "#FFFFFF", lambda: webbrowser.open(f"http://{get_lan_ip()}:{PORT}/referee?auto=1"))
    mk_btn("FIX WINDOWS FIREWALL (CLEAR BLOCKS + ALLOW)", "#6D28D9", "#FFFFFF", allow_windows_firewall)

    sub = tk.Frame(left, bg="#060B14")
    sub.pack(fill="x", pady=(8, 0))

    def open_music():
        mdir = os.path.join(data_dir, "music")
        os.makedirs(mdir, exist_ok=True)
        if sys.platform.startswith("win"):
            os.startfile(mdir)
        else:
            webbrowser.open(f"file://{mdir}")

    tk.Button(sub, text="♫ Music Folder", command=open_music, font=("Segoe UI", 9, "bold"), bg="#1E293B", fg="#E2E8F0", relief="flat", cursor="hand2", pady=8).pack(side="left", expand=True, fill="x", padx=(0, 5))

    def on_close():
        broadcaster.running = False
        state_mgr.running = False
        try:
            httpd.shutdown()
        except Exception:
            pass
        root.destroy()

    tk.Button(sub, text="✕ Stop Server & Exit", command=on_close, font=("Segoe UI", 9, "bold"), bg="#991B1B", fg="#FFFFFF", relief="flat", cursor="hand2", pady=8).pack(side="right", expand=True, fill="x", padx=(5, 0))

    qr_card = tk.Frame(body, bg="#0E182B", highlightbackground="#233B63", highlightthickness=1, width=240)
    qr_card.pack(side="right", fill="y")
    qr_card.pack_propagate(False)

    tk.Label(qr_card, text="SCAN QR TO JOIN", font=("Segoe UI", 10, "bold"), fg="#38BDF8", bg="#0E182B").pack(pady=(12, 2))
    tk.Label(qr_card, text="Auto-assigns Judge 1, 2, 3...", font=("Segoe UI", 8, "bold"), fg="#94A3B8", bg="#0E182B").pack(pady=(0, 8))

    qr_img_label = tk.Label(qr_card, bg="#FFFFFF", bd=0)
    qr_img_label.pack(pady=4)

    qr_url_var = tk.StringVar(value="")
    tk.Label(qr_card, textvariable=qr_url_var, font=("Consolas", 8), fg="#FACC15", bg="#0E182B", wraplength=220, justify="center").pack(pady=(8, 4), padx=6)
    tk.Label(
        qr_card,
        text="Mobile won't connect?\n1. Click 'Allow Windows Firewall'\n2. Pick Wi-Fi/Hotspot IP on left\n3. Turn OFF phone Mobile Data\n   (or keep on same Wi-Fi).",
        font=("Segoe UI", 8), fg="#CBD5E1", bg="#0E182B", justify="left"
    ).pack(pady=(6, 10), padx=10)

    last_qr_ip = [None]
    def update_qr(ip):
        if ip == last_qr_ip[0]:
            return
        last_qr_ip[0] = ip
        url = f"http://{ip}:{PORT}/referee?auto=1"
        qr_url_var.set(url)
        try:
            ppm = qr_pure.qr_ppm_bytes(url, scale=5, border=3)
            img = tk.PhotoImage(data=ppm)
            qr_img_label.config(image=img)
            qr_img_label.image = img
        except Exception as e:
            qr_img_label.config(text=f"QR Error:\n{e}", fg="#000000")

    def refresh():
        all_ips = get_all_lan_ips()
        ip_list = [x["ip"] for x in all_ips]
        if ip_list != ip_menu_holder["ips"]:
            ip_menu_holder["ips"] = ip_list
            m = ip_menu_holder["menu"]["menu"]
            m.delete(0, "end")
            for item in all_ips:
                lbl = f"{item['ip']} ({item['name'][:18]})"
                m.add_command(label=lbl, command=lambda v=lbl: (ip_var.set(v.split(" ")[0]), on_ip_select(v)))
        cur_ip = get_lan_ip()
        ip_var.set(f"{cur_ip}:{PORT}")
        update_qr(cur_ip)
        with state_mgr.lock:
            slots = state_mgr.state.get("judgeSlots", {})
            jlist = [f"Judge {k[1:]}" if k.startswith("J") and k[1:].isdigit() else k for k in sorted(slots.keys())]
            mode = state_mgr.state["mode"].upper()
            cur_mat = state_mgr.state["brand"].get("mat", "COURT 1")
            phit = dict(state_mgr.last_phone_hit)
        if court_var.get() != cur_mat:
            court_var.set(cur_mat)
        jtxt = ", ".join(jlist) if jlist else "None"
        judges_var.set(f"Assigned: {jtxt}   |   Mode: {mode}")
        if phit.get("ip"):
            hit_var.set(f"Last Phone Hit: {phit['ip']} ({phit['path']}) @ {phit['ts']}")
            hit_lbl.config(fg="#4ADE80")
        else:
            hit_var.set("Last Phone Hit: None yet (test Chrome -> IP:8080/api/ping)")
            hit_lbl.config(fg="#94A3B8")
        root.after(2000, refresh)

    root.protocol("WM_DELETE_WINDOW", on_close)
    root.after(300, refresh)
    root.after(900, lambda: open_in_app_mode(f"http://127.0.0.1:{PORT}/control"))
    root.mainloop()

if __name__ == "__main__":
    main()
