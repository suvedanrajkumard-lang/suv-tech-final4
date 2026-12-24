package com.suvtech.tkdreferee

import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.net.Uri
import android.net.wifi.WifiManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
import android.view.View
import android.view.WindowManager
import android.webkit.JavascriptInterface
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Spinner
import android.widget.TextView
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.ConnectException
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.HttpURLConnection
import java.net.Inet4Address
import java.net.InetSocketAddress
import java.net.NetworkInterface
import java.net.NoRouteToHostException
import java.net.Socket
import java.net.SocketTimeoutException
import java.net.URL
import java.net.UnknownHostException
import java.util.Collections
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

class MainActivity : AppCompatActivity() {

    private lateinit var setupContainer: ScrollView
    private lateinit var webView: WebView
    private lateinit var etServerIp: EditText
    private lateinit var spJudge: Spinner
    private lateinit var discoveredCard: LinearLayout
    private lateinit var discoveredInfo: TextView
    private lateinit var btnQuickConnect: Button
    private lateinit var btnConnect: Button
    private lateinit var btnRescan: Button
    private lateinit var btnOpenChrome: Button
    private lateinit var scanStatus: TextView
    private lateinit var tvWifiBadge: TextView
    private lateinit var tvPhoneIp: TextView
    private lateinit var errorCard: LinearLayout
    private lateinit var tvErrorTitle: TextView
    private lateinit var tvErrorDetail: TextView

    private val judgeCodes = arrayOf("AUTO", "J1", "J2", "J3", "J4", "J5", "J6", "J7")
    private val judgeLabels = arrayOf(
        "Auto-Assign (Judge 1, 2, 3...)",
        "Judge 1", "Judge 2", "Judge 3", "Judge 4", "Judge 5", "Judge 6", "Judge 7"
    )
    private lateinit var deviceId: String
    private val mainHandler = Handler(Looper.getMainLooper())
    private val scanningUdp = AtomicBoolean(false)
    private val scanningSubnet = AtomicBoolean(false)
    private var udpSocket: DatagramSocket? = null
    private var multicastLock: WifiManager.MulticastLock? = null
    @Volatile private var discoveredAddress: String? = null
    private var lastAttemptedAddr: String = ""
    private var pageLoadedOk = false
    private var connectivityManager: ConnectivityManager? = null
    private var wifiCallback: ConnectivityManager.NetworkCallback? = null
    @Volatile private var boundWifiNetwork: Network? = null

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        setContentView(R.layout.activity_main)

        setupContainer = findViewById(R.id.setupContainer)
        webView = findViewById(R.id.refereeWebView)
        etServerIp = findViewById(R.id.etServerIp)
        spJudge = findViewById(R.id.spJudge)
        discoveredCard = findViewById(R.id.discoveredCard)
        discoveredInfo = findViewById(R.id.discoveredInfo)
        btnQuickConnect = findViewById(R.id.btnQuickConnect)
        btnConnect = findViewById(R.id.btnConnect)
        btnRescan = findViewById(R.id.btnRescan)
        btnOpenChrome = findViewById(R.id.btnOpenChrome)
        scanStatus = findViewById(R.id.scanStatus)
        tvWifiBadge = findViewById(R.id.tvWifiBadge)
        tvPhoneIp = findViewById(R.id.tvPhoneIp)
        errorCard = findViewById(R.id.errorCard)
        tvErrorTitle = findViewById(R.id.tvErrorTitle)
        tvErrorDetail = findViewById(R.id.tvErrorDetail)

        val adapter = ArrayAdapter(this, R.layout.spinner_item, judgeLabels)
        adapter.setDropDownViewResource(R.layout.spinner_dropdown_item)
        spJudge.adapter = adapter

        val prefs = getSharedPreferences("suv_tkd_prefs", Context.MODE_PRIVATE)
        deviceId = prefs.getString("device_id", null) ?: run {
            val fresh = "apk-" + java.util.UUID.randomUUID().toString().take(10)
            prefs.edit().putString("device_id", fresh).apply()
            fresh
        }
        etServerIp.setText(prefs.getString("server_ip", "192.168.137.1:8080"))
        val savedJudge = prefs.getString("judge_id", "AUTO") ?: "AUTO"
        spJudge.setSelection(judgeCodes.indexOf(savedJudge).coerceAtLeast(0))

        webView.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            cacheMode = WebSettings.LOAD_NO_CACHE
            allowFileAccess = true
            mediaPlaybackRequiresUserGesture = false
            useWideViewPort = true
            loadWithOverviewMode = true
        }
        webView.overScrollMode = View.OVER_SCROLL_NEVER
        webView.addJavascriptInterface(AndroidBridge(), "AndroidBridge")
        webView.webChromeClient = WebChromeClient()
        webView.webViewClient = object : WebViewClient() {
            override fun onPageFinished(view: WebView?, url: String?) {
                if (url != null && url != "about:blank" && !url.startsWith("data:")) {
                    pageLoadedOk = true
                }
            }

            override fun onReceivedError(
                view: WebView?,
                request: WebResourceRequest?,
                error: WebResourceError?
            ) {
                if (request?.isForMainFrame == true) {
                    val desc = error?.description?.toString() ?: "Network error"
                    val code = error?.errorCode ?: 0
                    runOnUiThread {
                        if (!pageLoadedOk) {
                            showError(
                                "WebView Failed ($code)",
                                "$desc\nURL: ${request.url}\nPhone IP: ${getLocalIpv4Summary()}"
                            )
                            showSetupScreen()
                        } else {
                            Toast.makeText(this@MainActivity, "Signal blip ($desc) — retrying...", Toast.LENGTH_SHORT).show()
                        }
                    }
                }
            }
        }

        btnConnect.setOnClickListener {
            val cleaned = cleanAddress(etServerIp.text.toString())
            if (cleaned.isEmpty()) {
                showError("Missing IP Address", "Enter the IP shown on the PC launcher (e.g. 192.168.137.1:8080 or 192.168.1.15:8080).")
                return@setOnClickListener
            }
            verifyAndConnect(cleaned)
        }

        btnQuickConnect.setOnClickListener {
            discoveredAddress?.let { verifyAndConnect(it) }
        }

        btnOpenChrome.setOnClickListener {
            val target = lastAttemptedAddr.ifEmpty { cleanAddress(etServerIp.text.toString()) }
            if (target.isNotEmpty()) {
                val url = buildRefereeUrl(target)
                try {
                    startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                } catch (_: Exception) {
                    Toast.makeText(this, "Open Chrome and visit: $url", Toast.LENGTH_LONG).show()
                }
            }
        }

        btnRescan.setOnClickListener {
            errorCard.visibility = View.GONE
            refreshPhoneIps()
            bindToOfflineWifi()
            stopUdpDiscovery()
            startUdpDiscovery()
            startSubnetScan()
        }

        findViewById<Button>(R.id.btnOfflineDemo).setOnClickListener {
            val code = judgeCodes[spJudge.selectedItemPosition]
            val demoJudge = if (code == "AUTO") "J1" else code
            pageLoadedOk = false
            setupContainer.visibility = View.GONE
            webView.visibility = View.VISIBLE
            webView.loadUrl("file:///android_asset/referee_offline.html?judge=$demoJudge&dev=$deviceId&app=apk")
        }

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (webView.visibility == View.VISIBLE) {
                    AlertDialog.Builder(this@MainActivity)
                        .setTitle("SUV Tech Solutions")
                        .setMessage("Return to Server Connection Setup?")
                        .setPositiveButton("Setup") { _, _ -> showSetupScreen() }
                        .setNegativeButton("Stay", null)
                        .show()
                } else {
                    finish()
                }
            }
        })

        refreshPhoneIps()
        bindToOfflineWifi()
        startUdpDiscovery()
        // Auto-run active TCP subnet scan after 2.2s if UDP broadcast hasn't discovered the PC yet
        mainHandler.postDelayed({
            if (discoveredAddress == null && setupContainer.visibility == View.VISIBLE) {
                startSubnetScan()
            }
        }, 2200L)
    }

    private fun cleanAddress(raw: String): String {
        val trimmed = raw.trim()
            .removePrefix("http://")
            .removePrefix("https://")
            .substringBefore("/")
            .substringBefore("?")
            .replace(" ", "")
            .trimEnd(':')
        if (trimmed.isEmpty()) return ""
        return if (trimmed.contains(":")) trimmed else "$trimmed:8080"
    }

    private fun buildRefereeUrl(finalAddr: String): String {
        val code = judgeCodes[spJudge.selectedItemPosition]
        return if (code == "AUTO") {
            "http://$finalAddr/referee?auto=1&dev=$deviceId&app=apk"
        } else {
            "http://$finalAddr/referee?judge=$code&dev=$deviceId&app=apk"
        }
    }

    private fun getLocalIpv4List(): List<Pair<String, String>> {
        val out = mutableListOf<Pair<String, String>>()
        try {
            val ifaces = Collections.list(NetworkInterface.getNetworkInterfaces())
            for (ni in ifaces) {
                if (!ni.isUp || ni.isLoopback) continue
                val n = ni.name.lowercase()
                if (n.contains("rmnet") || n.contains("ccmni") || n.contains("tun") || n.contains("ppp")) continue
                for (addr in Collections.list(ni.inetAddresses)) {
                    if (addr is Inet4Address && !addr.isLoopbackAddress) {
                        val ip = addr.hostAddress ?: continue
                        if (!ip.startsWith("169.254.")) {
                            out.add(Pair(ip, ni.name))
                        }
                    }
                }
            }
        } catch (_: Exception) {}
        return out
    }

    private fun getLocalIpv4Summary(): String {
        val ips = getLocalIpv4List()
        return if (ips.isEmpty()) "No Wi-Fi/Hotspot IPv4" else ips.joinToString(", ") { "${it.first} (${it.second})" }
    }

    private fun refreshPhoneIps() {
        tvPhoneIp.text = "Phone IP: ${getLocalIpv4Summary()}"
    }

    private fun bindToOfflineWifi() {
        try {
            val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
            connectivityManager = cm
            wifiCallback?.let {
                try { cm.unregisterNetworkCallback(it) } catch (_: Exception) {}
            }

            val req = NetworkRequest.Builder()
                .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
                .build()

            val cb = object : ConnectivityManager.NetworkCallback() {
                override fun onAvailable(network: Network) {
                    boundWifiNetwork = network
                    try { cm.bindProcessToNetwork(network) } catch (_: Exception) {}
                    runOnUiThread {
                        tvWifiBadge.text = "● Bound to Wi-Fi (Offline LAN Ready)"
                        tvWifiBadge.setTextColor(0xFF4ADE80.toInt())
                        refreshPhoneIps()
                    }
                }

                override fun onLost(network: Network) {
                    if (boundWifiNetwork == network) {
                        boundWifiNetwork = null
                        try { cm.bindProcessToNetwork(null) } catch (_: Exception) {}
                    }
                    runOnUiThread {
                        tvWifiBadge.text = "No client Wi-Fi (Hotspot host mode or Wi-Fi off)"
                        tvWifiBadge.setTextColor(0xFFFACC15.toInt())
                        refreshPhoneIps()
                    }
                }
            }
            wifiCallback = cb
            cm.requestNetwork(req, cb)

            val active = cm.activeNetwork
            val caps = active?.let { cm.getNetworkCapabilities(it) }
            if (caps?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true) {
                tvWifiBadge.text = "● Wi-Fi Active (Offline LAN Ready)"
                tvWifiBadge.setTextColor(0xFF4ADE80.toInt())
            } else {
                tvWifiBadge.text = "Using Hotspot / Direct IP mode"
                tvWifiBadge.setTextColor(0xFFFACC15.toInt())
            }
        } catch (_: Exception) {
            tvWifiBadge.text = "Wi-Fi check unavailable — enter PC IP manually"
        }
    }

    private fun showError(title: String, detail: String) {
        tvErrorTitle.text = title
        tvErrorDetail.text = detail
        errorCard.visibility = View.VISIBLE
    }

    private fun probeServerUrl(urlStr: String, useBoundWifi: Boolean, timeoutMs: Int): Pair<Int, String> {
        val url = URL(urlStr)
        val conn = ((if (useBoundWifi) boundWifiNetwork?.openConnection(url) else null) ?: url.openConnection()) as HttpURLConnection
        try {
            conn.connectTimeout = timeoutMs
            conn.readTimeout = timeoutMs
            conn.requestMethod = "GET"
            conn.useCaches = false
            conn.setRequestProperty("Connection", "close")
            val code = conn.responseCode
            val body = if (code == 200) {
                BufferedReader(InputStreamReader(conn.inputStream)).use { it.readText() }
            } else ""
            return Pair(code, body)
        } finally {
            try { conn.disconnect() } catch (_: Exception) {}
        }
    }

    private fun verifyAndConnect(address: String) {
        val finalAddr = cleanAddress(address)
        if (finalAddr.isEmpty()) return
        lastAttemptedAddr = finalAddr

        errorCard.visibility = View.GONE
        btnConnect.isEnabled = false
        btnConnect.text = "TESTING $finalAddr ..."
        btnQuickConnect.isEnabled = false

        Thread {
            var ok = false
            var errTitle = "Cannot Reach PC Server ($finalAddr)"
            var errDetail = ""
            var lastEx: Exception? = null

            val paths = arrayOf("/api/ping", "/api/info", "/api/state")
            val modes = if (boundWifiNetwork != null) booleanArrayOf(true, false) else booleanArrayOf(false)

            outer@ for (useWifi in modes) {
                for (p in paths) {
                    try {
                        val (code, body) = probeServerUrl("http://$finalAddr$p", useWifi, 2800)
                        if (code == 200 && (body.contains("SUV") || body.contains("kyorugi") || body.contains("lanIp"))) {
                            ok = true
                            break@outer
                        } else if (code == 200) {
                            ok = true
                            break@outer
                        } else if (code == 404) {
                            // Server alive but older version — try next endpoint path!
                            continue
                        } else {
                            errDetail = "HTTP $code from $finalAddr$p"
                        }
                    } catch (e: Exception) {
                        lastEx = e
                        // If host itself refused/timed out, no need to test extra paths on same transport
                        if (e is ConnectException || e is SocketTimeoutException || e is NoRouteToHostException || e is UnknownHostException) {
                            break
                        }
                    }
                }
            }

            if (!ok) {
                val phoneIpTxt = getLocalIpv4Summary()
                val ex = lastEx
                when (ex) {
                    is ConnectException -> {
                        errTitle = "Connection Refused ($finalAddr)"
                        errDetail = "PC answered, OR port 8080 is closed.\nPhone IP: $phoneIpTxt\n• Open SUV Tech Solutions PC Control on laptop.\n• Run ALLOW_FIREWALL_PORTS.bat as Administrator."
                    }
                    is SocketTimeoutException -> {
                        errTitle = "Timed Out ($finalAddr)"
                        errDetail = "No reply from PC.\nPhone IP: $phoneIpTxt\n• Check PC & Phone share the same first 3 IP numbers (e.g. 192.168.137.x).\n• Run ALLOW_FIREWALL_PORTS.bat (clears Windows BLOCK rules!).\n• If router has AP/Client Isolation ON, turn it OFF.\n• Check antivirus (McAfee/Quick Heal/Norton)."
                    }
                    is NoRouteToHostException -> {
                        errTitle = "No Route to PC ($finalAddr)"
                        errDetail = "Phone & PC are on different networks.\nPhone IP: $phoneIpTxt\nReconnect both to the same Wi-Fi/Hotspot."
                    }
                    is UnknownHostException -> {
                        errTitle = "Invalid IP ($finalAddr)"
                        errDetail = "Enter numbers and dots only, like 192.168.137.1:8080"
                    }
                    else -> {
                        if (errDetail.isEmpty()) {
                            errDetail = "${ex?.javaClass?.simpleName ?: "Error"}: ${ex?.message ?: "Check Wi-Fi, IP & Firewall"}\nPhone IP: $phoneIpTxt"
                        }
                    }
                }
            }

            runOnUiThread {
                btnConnect.isEnabled = true
                btnConnect.text = "CONNECT TO PC CONTROL"
                btnQuickConnect.isEnabled = true
                refreshPhoneIps()
                if (ok) {
                    openLiveReferee(finalAddr)
                } else {
                    showError(errTitle, errDetail)
                }
            }
        }.start()
    }

    private fun openLiveReferee(finalAddr: String) {
        val code = judgeCodes[spJudge.selectedItemPosition]
        val prefs = getSharedPreferences("suv_tkd_prefs", Context.MODE_PRIVATE)
        prefs.edit().putString("server_ip", finalAddr).putString("judge_id", code).apply()
        etServerIp.setText(finalAddr)

        pageLoadedOk = false
        setupContainer.visibility = View.GONE
        webView.visibility = View.VISIBLE
        webView.loadUrl(buildRefereeUrl(finalAddr))
    }

    private fun showSetupScreen() {
        pageLoadedOk = false
        webView.loadUrl("about:blank")
        webView.visibility = View.GONE
        setupContainer.visibility = View.VISIBLE
    }

    private fun showFoundServer(ip: String, port: Int, mat: String, mode: String, via: String) {
        val full = "$ip:$port"
        discoveredAddress = full
        runOnUiThread {
            discoveredInfo.text = "$mat ($mode) • $full [$via]"
            btnQuickConnect.text = "CONNECT TO $mat ($full)"
            discoveredCard.visibility = View.VISIBLE
            scanStatus.text = "Found SUV Tech Solutions PC Server via $via!"
            if (etServerIp.text.toString().isBlank() || etServerIp.text.toString() == "192.168.137.1:8080") {
                etServerIp.setText(full)
            }
        }
    }

    private fun stopUdpDiscovery() {
        scanningUdp.set(false)
        try { udpSocket?.close() } catch (_: Exception) {}
        udpSocket = null
    }

    private fun startUdpDiscovery() {
        if (scanningUdp.getAndSet(true)) return
        try {
            val wifi = applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
            if (multicastLock == null) {
                multicastLock = wifi.createMulticastLock("suv_tkd_udp_lock").apply {
                    setReferenceCounted(false)
                }
            }
            if (multicastLock?.isHeld == false) multicastLock?.acquire()
        } catch (_: Exception) {}

        Thread {
            try {
                val sock = DatagramSocket(null)
                sock.reuseAddress = true
                sock.broadcast = true
                sock.bind(InetSocketAddress(8089))
                sock.soTimeout = 2500
                udpSocket = sock
                val buf = ByteArray(2048)
                while (scanningUdp.get()) {
                    try {
                        val pkt = DatagramPacket(buf, buf.size)
                        sock.receive(pkt)
                        val msg = String(pkt.data, 0, pkt.length, Charsets.UTF_8)
                        val json = JSONObject(msg)
                        if (json.optString("app") == "SUV_TECH_TKD") {
                            val senderIp = pkt.address?.hostAddress?.takeIf { it.isNotEmpty() && !it.startsWith("127.") }
                            val ip = senderIp ?: json.optString("ip", "")
                            val port = json.optInt("port", 8080)
                            val mat = json.optString("mat", "COURT 1")
                            val mode = json.optString("mode", "kyorugi").uppercase()
                            if (ip.isNotEmpty()) {
                                showFoundServer(ip, port, mat, mode, "UDP")
                            }
                        }
                    } catch (_: Exception) {}
                }
            } catch (_: Exception) {}
        }.start()
    }

    /**
     * Active parallel TCP /24 subnet scanner on port 8080!
     * Works even when routers or Windows/Android hotspots block UDP broadcast port 8089!
     */
    private fun startSubnetScan() {
        if (scanningSubnet.getAndSet(true)) return
        val localIps = getLocalIpv4List()
        val prefixes = LinkedHashSet<String>()
        for ((ip, _) in localIps) {
            val parts = ip.split(".")
            if (parts.size == 4) prefixes.add("${parts[0]}.${parts[1]}.${parts[2]}")
        }
        // Always include Windows Mobile Hotspot subnet as bonus check if none matched
        if (prefixes.isEmpty()) {
            prefixes.add("192.168.137")
            prefixes.add("192.168.43")
            prefixes.add("192.168.1")
        }

        runOnUiThread {
            scanStatus.text = "Active scan on ${prefixes.joinToString(", ")}.x:8080 ..."
            btnRescan.isEnabled = false
        }

        Thread {
            val found = AtomicBoolean(false)
            val pool = Executors.newFixedThreadPool(32)
            try {
                // Prioritize gateway .1 first (Windows Hotspot is almost always .1)
                val candidates = mutableListOf<String>()
                for (pref in prefixes) {
                    candidates.add("$pref.1")
                    for (host in 2..254) candidates.add("$pref.$host")
                }
                for (hostIp in candidates) {
                    if (found.get()) break
                    pool.execute {
                        if (found.get()) return@execute
                        var tcpOk = false
                        try {
                            val s = boundWifiNetwork?.socketFactory?.createSocket() ?: Socket()
                            s.use {
                                it.connect(InetSocketAddress(hostIp, 8080), 260)
                                tcpOk = true
                            }
                        } catch (_: Exception) {}
                        if (!tcpOk || found.get()) return@execute

                        // Verify it is actually SUV Tech Solutions PC Server
                        for (ep in arrayOf("/api/ping", "/api/info")) {
                            try {
                                val (code, body) = probeServerUrl("http://$hostIp:8080$ep", boundWifiNetwork != null, 800)
                                if (code == 200 && (body.contains("SUV") || body.contains("lanIp"))) {
                                    if (found.compareAndSet(false, true)) {
                                        val mat = try { JSONObject(body).optString("mat", "COURT 1") } catch (_: Exception) { "COURT 1" }
                                        val mode = try { JSONObject(body).optString("mode", "kyorugi").uppercase() } catch (_: Exception) { "LIVE" }
                                        showFoundServer(hostIp, 8080, mat, mode, "TCP Scan")
                                    }
                                    return@execute
                                }
                            } catch (_: Exception) {}
                        }
                    }
                }
                pool.shutdown()
                pool.awaitTermination(8, java.util.concurrent.TimeUnit.SECONDS)
            } catch (_: Exception) {
                pool.shutdownNow()
            } finally {
                scanningSubnet.set(false)
                runOnUiThread {
                    btnRescan.isEnabled = true
                    if (!found.get() && discoveredAddress == null) {
                        scanStatus.text = "No PC found on port 8080 yet. Run ALLOW_FIREWALL_PORTS.bat on Windows & confirm same Wi-Fi."
                    }
                }
            }
        }.start()
    }

    override fun onDestroy() {
        stopUdpDiscovery()
        try { if (multicastLock?.isHeld == true) multicastLock?.release() } catch (_: Exception) {}
        try {
            connectivityManager?.let { cm ->
                wifiCallback?.let { cm.unregisterNetworkCallback(it) }
                cm.bindProcessToNetwork(null)
            }
        } catch (_: Exception) {}
        super.onDestroy()
    }

    inner class AndroidBridge {
        @JavascriptInterface
        fun vibrate(ms: Long) {
            val dur = ms.coerceIn(15L, 250L)
            try {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                    val vm = getSystemService(Context.VIBRATOR_MANAGER_SERVICE) as VibratorManager
                    vm.defaultVibrator.vibrate(VibrationEffect.createOneShot(dur, VibrationEffect.DEFAULT_AMPLITUDE))
                } else {
                    @Suppress("DEPRECATION")
                    val v = getSystemService(Context.VIBRATOR_SERVICE) as Vibrator
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                        v.vibrate(VibrationEffect.createOneShot(dur, VibrationEffect.DEFAULT_AMPLITUDE))
                    } else {
                        @Suppress("DEPRECATION")
                        v.vibrate(dur)
                    }
                }
            } catch (_: Exception) {}
        }

        @JavascriptInterface
        fun openSetup() {
            runOnUiThread { showSetupScreen() }
        }
    }
}
