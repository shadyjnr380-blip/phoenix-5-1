// Native PHOENIX 3.0 PRO Compose application.
package com.phoenix.control

import android.annotation.SuppressLint
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.content.Context
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.Crossfade
import androidx.compose.animation.core.tween
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.foundation.Image
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL

private val Night = Color(0xFF050B18)
private val Navy = Color(0xFF0B172B)
private val Panel = Color(0xFF101F35)
private val Edge = Color(0xFF294363)
private val Gold = Color(0xFFE8BC62)
private val GoldLight = Color(0xFFFFE4A5)
private val SoftPink = Color(0xFFFF8EC7)
private val Green = Color(0xFF35E68B)
private val Red = Color(0xFFFF6074)
private val Muted = Color(0xFF93A8C5)
private val White = Color(0xFFF5F7FC)
private const val API_ROOT = "https://phoenix-3-0-pro-development.up.railway.app"

class MainActivity : ComponentActivity() {
    private val securePrefs by lazy {
        val master = MasterKey.Builder(this).setKeyScheme(MasterKey.KeyScheme.AES256_GCM).build()
        EncryptedSharedPreferences.create(
            this, "phoenix_secure_store", master,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM
        )
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.statusBarColor = android.graphics.Color.rgb(5, 11, 24)
        window.navigationBarColor = android.graphics.Color.rgb(5, 11, 24)
        window.decorView.systemUiVisibility = 0
        setContent {
            PhoenixTheme {
                PhoenixApp(
                    readToken = { securePrefs.getString("control_token", "") ?: "" },
                    saveToken = { securePrefs.edit().putString("control_token", it).apply() },
                    clearToken = { securePrefs.edit().remove("control_token").apply() }
                )
            }
        }
    }
}

private data class PredictionRow(
    val symbol: String,
    val direction: String,
    val outcome: String,
    val time: String
)

private data class NotificationRow(val id: Int, val title: String, val message: String, val category: String, val createdAt: String, val read: Boolean)
private data class DiagnosticRow(val name: String, val status: String, val detail: String)
private data class CandleRow(val open: Double, val high: Double, val low: Double, val close: Double)

private data class PhoenixState(
    val connected: Boolean = false,
    val engine: String = "Checking engine",
    val engineDetail: String = "Connecting to canonical intelligence service",
    val signal: String = "WAIT",
    val signalDetail: String = "No verified signal loaded",
    val learningStatus: String = "Awaiting report",
    val learningDetail: String = "Learning report has not loaded",
    val learningProgress: String = "—",
    val total: String = "—",
    val wins: String = "—",
    val accuracy: String = "—",
    val messages: List<String> = emptyList(),
    val predictions: List<PredictionRow> = emptyList(),
    val botStatus: String = "Checking",
    val botDetail: String = "Telegram delivery status",
    val feedStatus: String = "CHECKING",
    val feedDetail: String = "Waiting for authenticated Pocket Option OTC feed",
    val bullStrength: String = "—",
    val bearStrength: String = "—",
    val botEnabled: Boolean = false,
    val notifications: List<NotificationRow> = emptyList(),
    val diagnostics: List<DiagnosticRow> = emptyList(),
    val diagnosticTime: String = "Not checked",
    val candles: List<CandleRow> = emptyList(),
    val latestPrice: String = "Unavailable",
    val error: String = ""
)

@Composable
private fun PhoenixTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = darkColorScheme(
            primary = Gold, secondary = Green, background = Night,
            surface = Navy, onPrimary = Night, onBackground = White,
            onSurface = White, error = Red
        ),
        content = content
    )
}

@Composable
private fun PhoenixApp(
    readToken: () -> String,
    saveToken: (String) -> Unit,
    clearToken: () -> Unit
) {
    var token by remember { mutableStateOf(readToken()) }
    var page by remember { mutableStateOf("Home") }
    var loading by remember { mutableStateOf(false) }
    var actionBusy by remember { mutableStateOf(false) }
    var actionError by remember { mutableStateOf("") }
    var timeframe by remember { mutableIntStateOf(900) }
    var appSplash by remember { mutableStateOf(true) }
    var loginError by remember { mutableStateOf("") }
    var state by remember { mutableStateOf(PhoenixState()) }
    val scope = rememberCoroutineScope()

    suspend fun refreshAll(auth: String, selectedTimeframe: Int = timeframe): Boolean {
        return try {
            val status = apiGet("/api/status", auth)
            val sig = status.optJSONObject("signals") ?: JSONObject()
            val feed = status.optJSONObject("feed") ?: JSONObject()
            val model = status.optJSONObject("model") ?: JSONObject()
            val market = status.optJSONObject("market") ?: JSONObject()
            val direction = (sig.optString("direction").ifBlank { sig.optString("latest_signal") }.ifBlank { sig.optString("signal") }).uppercase()
            state = state.copy(
                connected = true,
                engine = model.optString("status", "UNKNOWN"),
                engineDetail = model.optString("detail", "No model detail supplied"),
                feedStatus = feed.optString("status", "UNKNOWN"),
                feedDetail = feed.optString("detail", "No feed detail supplied"),
                bullStrength = readStrength(market, sig, "bull_strength"),
                bearStrength = readStrength(market, sig, "bear_strength"),
                signal = if (direction == "BUY" || direction == "SELL") direction else "WAIT",
                signalDetail = sig.optString("detail").ifBlank { "No clear validated signal reported" },
                error = ""
            )
            // Load the canonical server diagnostics on every refresh so bridge age and
            // component status stay visible instead of appearing blank until manual check.
            try {
                val report = apiGet("/api/diagnostics", auth)
                val rows = report.optJSONArray("components") ?: JSONArray()
                val parsed = (0 until rows.length()).mapNotNull { i ->
                    rows.optJSONObject(i)?.let { d ->
                        DiagnosticRow(d.optString("name"), d.optString("status"), d.optString("detail"))
                    }
                }
                state = state.copy(
                    diagnostics = parsed,
                    diagnosticTime = report.optString("checked_at", "Just checked")
                )
            } catch (e: Exception) {
                state = state.copy(
                    diagnostics = listOf(DiagnosticRow("Gateway diagnostics", "UNAVAILABLE", e.message ?: "Diagnostics could not be loaded")),
                    diagnosticTime = "Unavailable"
                )
            }
            try {
                val learning = apiGet("/api/learning/report", auth)
                val rawMessages = learning.optJSONArray("messages") ?: JSONArray()
                val messages = (0 until rawMessages.length()).mapNotNull { i ->
                    rawMessages.optJSONObject(i)?.let { it.optString("title").ifBlank { it.optString("message") } }
                }
                state = state.copy(
                    learningStatus = learning.optString("status").ifBlank { "Report received" },
                    learningDetail = learning.optString("detail").ifBlank { "Latest canonical learning report" },
                    learningProgress = learning.opt("progress")?.toString()?.takeIf { it != "null" && it != "0" }?.plus("%") ?: "—",
                    messages = messages
                )
            } catch (_: Exception) {
                state = state.copy(learningStatus = "Unavailable", learningDetail = "Learning report could not be loaded")
            }
            try {
                val predictions = apiGet("/api/predictions", auth)
                val array = predictions.optJSONArray("items") ?: predictions.optJSONArray("predictions") ?: JSONArray()
                var wins = 0
                val rows = (0 until array.length()).mapNotNull { i ->
                    val item = array.optJSONObject(i) ?: return@mapNotNull null
                    val outcome = item.optString("outcome").ifBlank { item.optString("result", "PENDING") }
                    if (outcome.uppercase().contains("WIN") || outcome.uppercase() == "PASS") wins++
                    PredictionRow(
                        item.optString("symbol", "Market"),
                        item.optString("direction", "—").uppercase(),
                        outcome.uppercase(),
                        item.optString("created_at", "")
                    )
                }
                val settled = rows.count { it.outcome.contains("WIN") || it.outcome.contains("LOSS") || it.outcome == "PASS" || it.outcome == "FAIL" }
                state = state.copy(
                    total = rows.size.toString(), wins = wins.toString(),
                    accuracy = if (settled > 0) "%.1f%%".format(wins * 100.0 / settled) else "—",
                    predictions = rows
                )
            } catch (_: Exception) {
                state = state.copy(total = "—", wins = "—", accuracy = "—")
            }
            try {
                val bot = apiGet("/api/telegram/notifications", auth)
                state = state.copy(
                    botEnabled = bot.optBoolean("predictions_enabled"),
                    botStatus = if (bot.optBoolean("predictions_enabled")) "DELIVERY ON" else "DELIVERY OFF",
                    botDetail = status.optJSONObject("telegram")?.optString("detail") ?: "Telegram delivery preference loaded"
                )
            } catch (_: Exception) {
                state = state.copy(botStatus = "Unavailable", botDetail = "Telegram status could not be loaded")
            }
            runCatching {
                val inbox = apiGet("/api/notifications", auth)
                val rows = inbox.optJSONArray("items") ?: JSONArray()
                val parsed = (0 until rows.length()).mapNotNull { i ->
                    rows.optJSONObject(i)?.let { n ->
                        NotificationRow(n.optInt("id"), n.optString("title"), n.optString("message"),
                            n.optString("category"), n.optString("created_at"),
                            n.optInt("is_read", 0) != 0 || n.optBoolean("is_read", false))
                    }
                }
                state = state.copy(notifications = parsed)
            }
            runCatching {
                val chart = apiGet("/api/market/candles?timeframe_s=" + selectedTimeframe + "&limit=80", auth)
                val rows = chart.optJSONArray("items") ?: JSONArray()
                val parsed = (0 until rows.length()).mapNotNull { i ->
                    rows.optJSONObject(i)?.let { c ->
                        CandleRow(c.optDouble("open", Double.NaN), c.optDouble("high", Double.NaN),
                            c.optDouble("low", Double.NaN), c.optDouble("close", Double.NaN))
                    }
                }.filter { it.open.isFinite() && it.high.isFinite() && it.low.isFinite() && it.close.isFinite() }
                state = state.copy(candles = parsed, latestPrice = parsed.lastOrNull()?.close?.let { "%.5f".format(it) } ?: "Unavailable")
            }
            true
        } catch (e: Exception) {
            state = state.copy(connected = false, engine = "Unavailable", engineDetail = e.message ?: "Connection failed", signal = "WAIT", error = e.message ?: "Connection failed")
            false
        }
    }

    LaunchedEffect(Unit) {
        delay(5000)
        appSplash = false
    }

    LaunchedEffect(Unit) {
        if (token.isNotBlank()) {
            loading = true
            if (!refreshAll(token)) {
                token = ""
                clearToken()
            }
            loading = false
        }
    }

    LaunchedEffect(token) {
        while (token.isNotBlank()) {
            delay(30_000)
            refreshAll(token)
        }
    }

    Box(Modifier.fillMaxSize()) {
        BullBearBackdrop()
        Box(Modifier.fillMaxSize().background(Color(0x94040914)))
        // Smoke is above the dimming veil so it remains visible on the real screens.
        AmbientSmoke()
        if (appSplash) {
            StartupSplash()
        } else if (token.isBlank()) {
            LoginScreen(
                loading = loading,
                error = loginError,
                onLogin = { entered ->
                    scope.launch {
                        loading = true
                        loginError = ""
                        val ok = withContext(Dispatchers.IO) {
                            try { apiGet("/api/status", entered); true } catch (e: Exception) {
                                loginError = e.message ?: "Unable to connect"
                                false
                            }
                        }
                        if (ok) {
                            saveToken(entered)
                            token = entered
                            state = state.copy(connected = true)
                        }
                        loading = false
                    }
                }
            )
        } else {
            Scaffold(
                containerColor = Color.Transparent,
                bottomBar = { BottomBar(page) { page = it; actionError = "" } }
            ) { padding ->
                when (page) {
                    "OneBrain" -> OneBrainScreen(state, Modifier.padding(padding))
                    "Predictions" -> PredictionsScreen(state, Modifier.padding(padding))
                    "Bot" -> BotScreen(state, actionBusy, actionError, Modifier.padding(padding),
                        onToggle = { enabled -> scope.launch {
                            actionBusy = true; actionError = ""
                            try { apiSend("/api/telegram/delivery", token, "POST", JSONObject().put("enabled", enabled)); refreshAll(token) }
                            catch (e: Exception) { actionError = e.message ?: "Telegram setting failed" }
                            actionBusy = false
                        } },
                        onVerify = { scope.launch {
                            actionBusy = true; actionError = ""
                            try { apiSend("/api/telegram/verify", token, "POST", JSONObject()); refreshAll(token) }
                            catch (e: Exception) { actionError = e.message ?: "Telegram verification failed" }
                            actionBusy = false
                        } })
                    "More" -> MoreScreen(Modifier.padding(padding), { page = "Diagnostics" }, { page = "Messages" }, { page = "Settings" }, { page = "Safety" })
                    "Diagnostics" -> DiagnosticsScreen(state, actionBusy, actionError, Modifier.padding(padding)) {
                        scope.launch {
                            actionBusy = true; actionError = ""
                            try {
                                val report = apiSend("/api/diagnostics/check", token, "POST", JSONObject())
                                val rows = report.optJSONArray("components") ?: JSONArray()
                                state = state.copy(
                                    diagnostics = (0 until rows.length()).mapNotNull { i ->
                                        rows.optJSONObject(i)?.let { d -> DiagnosticRow(d.optString("name"), d.optString("status"), d.optString("detail")) }
                                    },
                                    diagnosticTime = report.optString("checked_at", "Just checked")
                                )
                                refreshAll(token)
                            } catch (e: Exception) { actionError = e.message ?: "Diagnostics failed" }
                            actionBusy = false
                        }
                    }
                    "Messages" -> NotificationsScreen(state.notifications, actionBusy, actionError, Modifier.padding(padding),
                        onRead = { id -> scope.launch {
                            actionBusy = true; actionError = ""
                            try { apiSend("/api/notifications/" + id + "/read", token, "POST", JSONObject()); refreshAll(token) }
                            catch (e: Exception) { actionError = e.message ?: "Could not mark message read" }
                            actionBusy = false
                        } },
                        onDelete = { id -> scope.launch {
                            actionBusy = true; actionError = ""
                            try { apiSend("/api/notifications/" + id, token, "DELETE", null); refreshAll(token) }
                            catch (e: Exception) { actionError = e.message ?: "Could not delete message" }
                            actionBusy = false
                        } })
                    "Safety" -> SafetyScreen(Modifier.padding(padding))
                    "Settings" -> SettingsScreen(
                        state, Modifier.padding(padding),
                        onRefresh = { scope.launch { refreshAll(token) } },
                        onDisconnect = { clearToken(); token = ""; page = "Home" }
                    )
                    else -> HomeScreen(state, timeframe, actionError, Modifier.padding(padding),
                        onSettings = { page = "Settings" }, onMessages = { page = "Messages" },
                        onTimeframe = { tf -> timeframe = tf; scope.launch { refreshAll(token, tf) } },
                        onRefresh = { scope.launch { refreshAll(token) } })
                }
            }
        }
    }
}

private fun readStrength(primary: JSONObject, secondary: JSONObject, key: String): String {
    val value = primary.opt(key)?.takeIf { it != JSONObject.NULL } ?: secondary.opt(key)?.takeIf { it != JSONObject.NULL }
    return if (value == null) "—" else value.toString() + "%"
}

private suspend fun apiGet(path: String, token: String): JSONObject = apiSend(path, token, "GET", null)

private suspend fun apiSend(path: String, token: String, method: String, payload: JSONObject?): JSONObject = withContext(Dispatchers.IO) {
    val connection = (URL(API_ROOT + path).openConnection() as HttpURLConnection).apply {
        requestMethod = method
        connectTimeout = 12_000
        readTimeout = 15_000
        setRequestProperty("Authorization", "Bearer $token")
        setRequestProperty("Accept", "application/json")
        useCaches = false
        if (payload != null) {
            doOutput = true
            setRequestProperty("Content-Type", "application/json; charset=utf-8")
        }
    }
    try {
        if (payload != null) connection.outputStream.use { it.write(payload.toString().toByteArray(Charsets.UTF_8)) }
        val code = connection.responseCode
        val stream = if (code in 200..299) connection.inputStream else connection.errorStream
        val body = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
        if (code !in 200..299) {
            val message = try { JSONObject(body).optString("detail").ifBlank { "Backend HTTP $code" } }
                catch (_: Exception) { "Backend HTTP $code" }
            throw IllegalStateException(message)
        }
        JSONObject(body)
    } finally {
        connection.disconnect()
    }
}

@Composable
private fun LoginScreen(loading: Boolean, error: String, onLogin: (String) -> Unit) {
    var key by remember { mutableStateOf("") }
    var splash by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { delay(100); splash = false }
    Box(Modifier.fillMaxSize().padding(24.dp), contentAlignment = Alignment.Center) {
        Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) {
            CrownMark(Modifier.size(82.dp))
            Spacer(Modifier.height(20.dp))
            Text("PHOENIX INTELLIGENCE", color = GoldLight, fontSize = 17.sp, fontWeight = FontWeight.ExtraBold, letterSpacing = 2.sp, textAlign = TextAlign.Center)
            Text("3.0 PRO", color = White, fontSize = 12.sp, fontWeight = FontWeight.Bold, letterSpacing = 4.sp)
            Spacer(Modifier.height(12.dp))
            Text("MARKET INTELLIGENCE  •  POWERED BY VIN", color = Muted, fontSize = 9.sp, letterSpacing = 2.sp)
            Spacer(Modifier.height(36.dp))
            if (splash) {
                CircularProgressIndicator(color = Gold, strokeWidth = 2.dp, modifier = Modifier.size(27.dp))
                Spacer(Modifier.height(10.dp))
                Text("Preparing your intelligence centre", color = Muted, fontSize = 10.sp)
            } else {
                Surface(
                    color = Color(0xE6101F35), shape = RoundedCornerShape(26.dp),
                    border = androidx.compose.foundation.BorderStroke(1.dp, Edge.copy(alpha = .9f)),
                    modifier = Modifier.fillMaxWidth().widthIn(max = 390.dp)
                ) {
                    Column(Modifier.padding(22.dp)) {
                        Text("WELCOME BACK", color = GoldLight, fontSize = 10.sp, fontWeight = FontWeight.Bold, letterSpacing = 2.sp)
                        Spacer(Modifier.height(8.dp))
                        Text("Your market command centre.", color = White, fontSize = 21.sp, fontWeight = FontWeight.Bold)
                        Spacer(Modifier.height(7.dp))
                        Text("Connect securely to your existing PHOENIX intelligence service.", color = Muted, fontSize = 11.sp, lineHeight = 17.sp)
                        Spacer(Modifier.height(20.dp))
                        OutlinedTextField(
                            value = key, onValueChange = { key = it },
                            modifier = Modifier.fillMaxWidth(),
                            label = { Text("Private access key") },
                            singleLine = true,
                            visualTransformation = PasswordVisualTransformation(),
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                            colors = OutlinedTextFieldDefaults.colors(
                                focusedBorderColor = Gold, unfocusedBorderColor = Edge,
                                focusedLabelColor = GoldLight, unfocusedLabelColor = Muted,
                                cursorColor = Gold, focusedTextColor = White, unfocusedTextColor = White
                            )
                        )
                        Spacer(Modifier.height(13.dp))
                        LuxuryButton(if (loading) "CONNECTING..." else "SECURE LOGIN", { onLogin(key.trim()) },
                            Modifier.fillMaxWidth(), "♛", enabled = !loading && key.length >= 24)
                        if (error.isNotBlank()) {
                            Spacer(Modifier.height(10.dp))
                            Text(error, color = Red, fontSize = 10.sp)
                        }
                    }
                }
                Spacer(Modifier.height(20.dp))
                Text("POWERED BY VIN", color = GoldLight.copy(alpha = .7f), fontSize = 9.sp, letterSpacing = 2.sp)
            }
        }
    }
}

@Composable
private fun HomeScreen(state: PhoenixState, timeframe: Int, error: String, modifier: Modifier,
    onSettings: () -> Unit, onMessages: () -> Unit, onTimeframe: (Int) -> Unit, onRefresh: () -> Unit) {
    LazyColumn(
        modifier = modifier.fillMaxSize(),
        contentPadding = PaddingValues(start = 17.dp, end = 17.dp, top = 15.dp, bottom = 22.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        item {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("PHOENIX INTELLIGENCE", color = GoldLight, fontSize = 11.sp, fontWeight = FontWeight.ExtraBold, letterSpacing = 1.2.sp)
                    Text("3.0 PRO  ·  POWERED BY VIN", color = Muted, fontSize = 8.sp, letterSpacing = 1.1.sp)
                }
                StatusPill(if (state.connected) "ONLINE" else "OFFLINE", state.connected)
                Spacer(Modifier.width(6.dp))
                IconButtonLuxury("✉", onMessages)
                Spacer(Modifier.width(5.dp))
                IconButtonLuxury("⚙", onSettings)
            }
        }
        item {
            Column {
                Text("WELCOME BACK,", color = SoftPink, fontSize = 9.sp, letterSpacing = 2.sp, fontWeight = FontWeight.Bold)
                Text("CALVIN", color = White, fontSize = 30.sp, fontWeight = FontWeight.Black, letterSpacing = 1.sp)
            }
        }
        item { HeroPanel() }
        item {
            SectionHeading("MARKET INTELLIGENCE CENTRE", "Smarter insights. Better decisions.")
        }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(11.dp)) {
                MarketStrength("BULL", "BUY SIDE", "BULL", Green, state.bullStrength, Modifier.weight(1f))
                MarketStrength("BEAR", "SELL SIDE", "BEAR", Red, state.bearStrength, Modifier.weight(1f))
            }
        }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(11.dp)) {
                InfoPanel("ENGINE STATUS", state.engine, state.engineDetail, Modifier.weight(1f), state.connected)
                InfoPanel("LATEST SIGNAL", state.signal, state.signalDetail, Modifier.weight(1f), state.signal == "BUY" || state.signal == "SELL")
            }
        }
        item { if (state.candles.isNotEmpty()) ChartPanel(state, timeframe, onTimeframe) else MarketOverviewPanel(state) }
        item {
            Surface(
                color = Color(0xFF1A2332), shape = RoundedCornerShape(18.dp),
                border = androidx.compose.foundation.BorderStroke(1.dp, Gold.copy(alpha = .48f)),
                modifier = Modifier.fillMaxWidth()
            ) {
                Row(Modifier.padding(17.dp), verticalAlignment = Alignment.CenterVertically) {
                    CrownMark(Modifier.size(42.dp))
                    Spacer(Modifier.width(13.dp))
                    Column(Modifier.weight(1f)) {
                        Text("PHOENIX POWER", color = GoldLight, fontSize = 12.sp, fontWeight = FontWeight.ExtraBold, letterSpacing = 1.2.sp)
                        Text("Your trading advantage begins with disciplined intelligence.", color = Muted, fontSize = 9.sp, lineHeight = 14.sp)
                    }
                }
            }
        }
        if (error.isNotBlank()) item { Text(error, color = Red, fontSize = 9.sp) }
        item { LuxuryButton("REFRESH INTELLIGENCE", onRefresh, Modifier.fillMaxWidth(), "↻") }
        item { Text("SIMULATED MARKET MONITORING ONLY  ·  NO AUTOMATIC TRADE EXECUTION", color = Muted, fontSize = 8.sp, letterSpacing = .6.sp, textAlign = TextAlign.Center, modifier = Modifier.fillMaxWidth()) }
    }
}

@Composable
private fun HeroPanel() {
    val glow = rememberInfiniteTransition(label = "hero-glow").animateFloat(initialValue = .08f, targetValue = .25f, animationSpec = infiniteRepeatable(tween(2600), RepeatMode.Reverse), label = "hero-pulse").value
    Surface(
        shape = RoundedCornerShape(23.dp),
        color = Color.Transparent,
        border = androidx.compose.foundation.BorderStroke(1.dp, Gold.copy(alpha = .55f)),
        modifier = Modifier.fillMaxWidth()
    ) {
        Box(Modifier.background(Brush.linearGradient(listOf(Color(0xFF1B3455), Color(0xFF111C31), Color(0xFF351D32))))) {
            Canvas(Modifier.matchParentSize()) {
                drawCircle(SoftPink.copy(alpha = glow), radius = size.width * .44f, center = Offset(size.width * .88f, size.height * .48f))
                drawCircle(SoftPink.copy(alpha = glow + .10f), radius = size.width * .30f, center = Offset(size.width * .88f, size.height * .48f), style = androidx.compose.ui.graphics.drawscope.Stroke(1.dp.toPx()))
                drawCircle(Gold.copy(alpha = .13f), radius = size.width * .23f, center = Offset(size.width * .88f, size.height * .48f), style = androidx.compose.ui.graphics.drawscope.Stroke(1.dp.toPx()))
            }
            Row(Modifier.padding(18.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("PHOENIX INTELLIGENCE 3.0 PRO", color = GoldLight, fontSize = 7.sp, fontWeight = FontWeight.Bold, letterSpacing = 1.1.sp)
                    Spacer(Modifier.height(9.dp))
                    Text("MARKET", color = White, fontSize = 17.sp, fontWeight = FontWeight.Black, letterSpacing = .5.sp)
                    Text("INTELLIGENCE.", color = GoldLight, fontSize = 18.sp, fontWeight = FontWeight.Black, letterSpacing = .3.sp)
                    Spacer(Modifier.height(8.dp))
                    Text("A premium command centre for verified market insight and disciplined decisions.", color = Muted, fontSize = 9.sp, lineHeight = 14.sp)
                    Spacer(Modifier.height(13.dp))
                    Text("♛  POWERED BY VIN", color = GoldLight, fontSize = 8.sp, fontWeight = FontWeight.Bold, letterSpacing = 1.sp)
                }
                Box(Modifier.size(83.dp), contentAlignment = Alignment.Center) {
                    Canvas(Modifier.fillMaxSize()) {
                        drawCircle(Gold.copy(alpha = .5f), style = androidx.compose.ui.graphics.drawscope.Stroke(1.dp.toPx()))
                        drawCircle(Gold.copy(alpha = .22f), radius = size.minDimension * .36f, style = androidx.compose.ui.graphics.drawscope.Stroke(1.dp.toPx()))
                    }
                    CrownMark(Modifier.size(45.dp))
                }
            }
        }
    }
}

@Composable
private fun MarketStrength(name: String, sub: String, animal: String, accent: Color, strength: String, modifier: Modifier) {
    Surface(
        modifier = modifier.height(151.dp),
        shape = RoundedCornerShape(19.dp),
        color = Panel,
        border = androidx.compose.foundation.BorderStroke(1.dp, accent.copy(alpha = .55f))
    ) {
        Box(Modifier.background(Brush.linearGradient(listOf(accent.copy(alpha = .12f), Navy, Night)))) {
            Column(Modifier.padding(13.dp)) {
                AnimalPortrait(isBull = name == "BULL", accent = accent, modifier = Modifier.size(58.dp))
                Text(name, color = accent, fontSize = 15.sp, fontWeight = FontWeight.Black, letterSpacing = 1.2.sp)
                Text(sub, color = Muted, fontSize = 8.sp, letterSpacing = 1.sp)
                Spacer(Modifier.weight(1f))
                Text(if (strength == "—") "STRENGTH UNAVAILABLE" else strength + " STRENGTH", color = White.copy(alpha = .9f), fontSize = 8.sp, fontWeight = FontWeight.Bold)
                Spacer(Modifier.height(7.dp))
                val fraction = strength.removeSuffix("%").toFloatOrNull()?.coerceIn(0f, 100f)?.div(100f) ?: 0f
                Box(Modifier.fillMaxWidth().height(5.dp).clip(CircleShape).background(accent.copy(alpha = .18f))) {
                    Box(Modifier.fillMaxWidth(fraction).fillMaxHeight().background(Brush.horizontalGradient(listOf(accent.copy(alpha = .55f), accent))))
                }
            }
        }
    }
}

@Composable
private fun InfoPanel(title: String, value: String, detail: String, modifier: Modifier, positive: Boolean) {
    Surface(modifier = modifier.heightIn(min = 103.dp), color = Panel, shape = RoundedCornerShape(17.dp), border = androidx.compose.foundation.BorderStroke(1.dp, Edge)) {
        Column(Modifier.padding(13.dp)) {
            Text(title, color = Muted, fontSize = 8.sp, fontWeight = FontWeight.Bold, letterSpacing = .8.sp)
            Spacer(Modifier.height(9.dp))
            Text(value, color = if (title == "LATEST SIGNAL" && value == "SELL") Red else if (positive) Green else GoldLight, fontSize = 12.sp, fontWeight = FontWeight.ExtraBold)
            Spacer(Modifier.height(5.dp))
            Text(detail, color = Muted, fontSize = 8.sp, lineHeight = 12.sp, maxLines = 3)
        }
    }
}

@Composable
private fun ChartPanel(state: PhoenixState, timeframe: Int, onTimeframe: (Int) -> Unit) {
    PremiumCard {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("LIVE EUR/USD OTC CHART", color = White, fontSize = 11.sp, fontWeight = FontWeight.ExtraBold)
                Text("Authenticated Pocket Option source · verified candles only", color = Muted, fontSize = 8.sp)
            }
            StatusPill(if (state.candles.isEmpty()) "NO DATA" else "HISTORY", state.candles.isNotEmpty())
        }
        Spacer(Modifier.height(8.dp))
        Text(if (state.latestPrice == "Unavailable") "Live price unavailable" else "Latest candle close " + state.latestPrice,
            color = GoldLight, fontSize = 14.sp, fontWeight = FontWeight.Bold)
        if (state.candles.isEmpty()) {
            Box(Modifier.fillMaxWidth().height(132.dp), contentAlignment = Alignment.Center) {
                Text("Waiting for verified Pocket Option OTC candles", color = Muted, fontSize = 9.sp, textAlign = TextAlign.Center)
            }
        } else {
            CandleChart(state.candles, Modifier.fillMaxWidth().height(145.dp))
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(7.dp)) {
            listOf(60 to "1m", 300 to "5m", 900 to "15m", 3600 to "1h", 14400 to "4h", 86400 to "1D").forEach { (period, label) ->
                LuxuryButton(label, { onTimeframe(period) }, Modifier.weight(1f).height(40.dp),
                    if (timeframe == period) "✓" else null, if (timeframe == period) Gold else Edge, compact = true)
            }
        }
    }
}

@Composable
private fun CandleChart(candles: List<CandleRow>, modifier: Modifier) {
    Canvas(modifier) {
        if (candles.isEmpty()) return@Canvas
        repeat(4) { i ->
            val y = size.height * i / 3f
            drawLine(Edge.copy(alpha = .4f), Offset(0f, y), Offset(size.width, y), 1.dp.toPx())
        }
        val high = candles.maxOf { it.high }
        val low = candles.minOf { it.low }
        val range = (high - low).takeIf { it > 0.0 } ?: 0.0001
        val step = size.width / candles.size
        val body = (step * .56f).coerceAtLeast(2.dp.toPx())
        candles.forEachIndexed { i, c ->
            val x = i * step + step / 2f
            fun y(value: Double) = size.height - (((value - low) / range).toFloat() * size.height)
            val color = if (c.close >= c.open) Green else Red
            drawLine(color, Offset(x, y(c.high)), Offset(x, y(c.low)), 1.2.dp.toPx())
            val top = minOf(y(c.open), y(c.close))
            val bottom = maxOf(y(c.open), y(c.close))
            drawRect(color, Offset(x - body / 2, top), Size(body, (bottom - top).coerceAtLeast(2.dp.toPx())))
        }
    }
}

@Composable
private fun OneBrainScreen(state: PhoenixState, modifier: Modifier) {
    LazyColumn(modifier.fillMaxSize(), contentPadding = PaddingValues(17.dp, 18.dp, 17.dp, 24.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
        item { PageHeader("ONEBRAIN", "AI LEARNING CORE") }
        item {
            PremiumCard {
                Text("LEARNING STATUS", color = Muted, fontSize = 9.sp, fontWeight = FontWeight.Bold, letterSpacing = 1.sp)
                Spacer(Modifier.height(9.dp))
                Text(learningDisplayLabel(state.learningStatus, state.learningDetail), color = GoldLight, fontSize = 17.sp, fontWeight = FontWeight.Black)
                Text(state.learningDetail, color = Muted, fontSize = 10.sp)
                Spacer(Modifier.height(16.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Progress", color = Muted, fontSize = 9.sp, modifier = Modifier.weight(1f))
                    Text(state.learningProgress, color = White, fontSize = 11.sp, fontWeight = FontWeight.Bold)
                }
            }
        }
        item { SectionHeading("PERFORMANCE OVERVIEW", "Calculated from backend prediction records") }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                MetricTile("PREDICTIONS", state.total, Modifier.weight(1f))
                MetricTile("CORRECT", state.wins, Modifier.weight(1f))
                MetricTile("ACCURACY", state.accuracy, Modifier.weight(1f))
            }
        }
        item { SectionHeading("IMPORTANT MESSAGES", "Verified learning updates") }
        if (state.messages.isEmpty()) item { PremiumCard { Text("No new verified messages.", color = Muted, fontSize = 11.sp) } }
        else items(state.messages) { msg -> PremiumCard { Text(msg, color = White, fontSize = 11.sp, lineHeight = 17.sp) } }
    }
}

@Composable
private fun PredictionsScreen(state: PhoenixState, modifier: Modifier) {
    LazyColumn(modifier.fillMaxSize(), contentPadding = PaddingValues(17.dp, 18.dp, 17.dp, 24.dp), verticalArrangement = Arrangement.spacedBy(13.dp)) {
        item { PageHeader("PREDICTIONS", "VERIFIED SIGNAL JOURNAL") }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                MetricTile("RECORDED", state.total, Modifier.weight(1f))
                MetricTile("CORRECT", state.wins, Modifier.weight(1f))
                MetricTile("ACCURACY", state.accuracy, Modifier.weight(1f))
            }
        }
        item { SectionHeading("RECENT RECORDS", "Pending results are not counted as wins") }
        if (state.predictions.isEmpty()) item { PremiumCard { Text("No prediction records available.", color = Muted, fontSize = 11.sp) } }
        else items(state.predictions) { row ->
            PremiumCard {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text(row.symbol, color = White, fontSize = 12.sp, fontWeight = FontWeight.Bold)
                        Text(row.time, color = Muted, fontSize = 8.sp)
                    }
                    Text(row.direction, color = if (row.direction == "BUY") Green else if (row.direction == "SELL") Red else GoldLight, fontSize = 11.sp, fontWeight = FontWeight.ExtraBold)
                    Spacer(Modifier.width(10.dp))
                    Text(row.outcome, color = Muted, fontSize = 8.sp, fontWeight = FontWeight.Bold)
                }
            }
        }
    }
}

@Composable
private fun BotScreen(state: PhoenixState, busy: Boolean, error: String, modifier: Modifier,
    onToggle: (Boolean) -> Unit, onVerify: () -> Unit) {
    LazyColumn(modifier.fillMaxSize(), contentPadding = PaddingValues(17.dp, 18.dp, 17.dp, 24.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)) {
        item { PageHeader("TELEGRAM BOT", "DELIVERY CONTROL · YOU CONTROL THIS") }
        item {
            PremiumCard {
                Text("BOT CONNECTION", color = Muted, fontSize = 9.sp, fontWeight = FontWeight.Bold)
                Spacer(Modifier.height(9.dp))
                Text(state.botStatus, color = if (state.botStatus == "DELIVERY ON") Green else GoldLight, fontSize = 20.sp, fontWeight = FontWeight.Black)
                Text(state.botDetail, color = Muted, fontSize = 10.sp)
                Spacer(Modifier.height(14.dp))
                LuxuryButton(if (busy) "UPDATING..." else if (state.botEnabled) "PAUSE TELEGRAM DELIVERY" else "ENABLE TELEGRAM DELIVERY",
                    { onToggle(!state.botEnabled) }, Modifier.fillMaxWidth(), if (state.botEnabled) "Ⅱ" else "▶",
                    accent = if (state.botEnabled) Red else Green, enabled = !busy)
                Spacer(Modifier.height(9.dp))
                LuxuryButton("VERIFY TELEGRAM CONNECTION", onVerify, Modifier.fillMaxWidth(), "✓", enabled = !busy)
            }
        }
        item {
            PremiumCard {
                Text("ENGINE INDEPENDENCE", color = GoldLight, fontSize = 10.sp, fontWeight = FontWeight.Bold)
                Spacer(Modifier.height(7.dp))
                Text("Telegram delivery is controlled separately. Enabling or pausing Telegram does not start, stop, retrain or modify the view-only OneBrain engine.", color = Muted, fontSize = 10.sp, lineHeight = 16.sp)
            }
        }
        if (error.isNotBlank()) item { Text(error, color = Red, fontSize = 9.sp) }
    }
}

@Composable
private fun SettingsScreen(state: PhoenixState, modifier: Modifier, onRefresh: () -> Unit, onDisconnect: () -> Unit) {
    Column(modifier.fillMaxSize().padding(17.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
        PageHeader("ACCOUNT & SECURITY", "SECURE DEVICE ACCESS")
        PremiumCard {
            Text("BACKEND SESSION", color = Muted, fontSize = 9.sp, fontWeight = FontWeight.Bold)
            Spacer(Modifier.height(8.dp))
            Text(if (state.connected) "CONNECTED" else "NOT CONNECTED", color = if (state.connected) Green else Red, fontSize = 16.sp, fontWeight = FontWeight.ExtraBold)
            Text("Private access key is stored using Android encrypted preferences.", color = Muted, fontSize = 9.sp)
            Text("API: phoenix-3-0-pro-development.up.railway.app", color = Muted, fontSize = 8.sp)
        }
        LuxuryButton("REFRESH ACCOUNT STATUS", onRefresh, Modifier.fillMaxWidth(), "↻")
        LuxuryButton("SECURE DISCONNECT", onDisconnect, Modifier.fillMaxWidth(), "⏻", accent = Red)
        Text("PHOENIX INTELLIGENCE 3.0 PRO · POWERED BY VIN", color = Muted, fontSize = 8.sp, textAlign = TextAlign.Center, modifier = Modifier.fillMaxWidth())
    }
}

@Composable
private fun BottomBar(selected: String, onSelect: (String) -> Unit) {
    Surface(color = Color(0xF8071020), border = androidx.compose.foundation.BorderStroke(1.dp, Edge.copy(alpha = .8f))) {
        Row(Modifier.fillMaxWidth().navigationBarsPadding().padding(horizontal = 8.dp, vertical = 8.dp), horizontalArrangement = Arrangement.SpaceEvenly) {
            listOf("Home" to "⌂", "OneBrain" to "◈", "Predictions" to "▤", "Bot" to "◎", "More" to "•••").forEach { (name, glyph) ->
                val active = selected == name || (selected in listOf("Diagnostics", "Messages", "Settings", "Safety") && name == "More")
                Surface(
                    modifier = Modifier.weight(1f).padding(horizontal = 3.dp)
                        .shadow(if (active) 8.dp else 2.dp, RoundedCornerShape(13.dp))
                        .clickable { onSelect(name) },
                    shape = RoundedCornerShape(13.dp),
                    color = if (active) Color(0xFF493820) else Color(0xFF0D1929),
                    border = androidx.compose.foundation.BorderStroke(1.dp, if (active) Gold.copy(alpha = .8f) else Edge),
                    shadowElevation = if (active) 7.dp else 2.dp,
                    tonalElevation = if (active) 5.dp else 1.dp
                ) {
                    Column(Modifier.padding(vertical = 8.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                        Text(glyph, color = if (active) GoldLight else Muted, fontSize = 18.sp)
                        Text(name, color = if (active) GoldLight else Muted, fontSize = 7.sp, fontWeight = if (active) FontWeight.Bold else FontWeight.Medium)
                    }
                }
            }
        }
    }
}

@Composable
private fun MoreScreen(modifier: Modifier, onDiagnostics: () -> Unit, onMessages: () -> Unit, onSettings: () -> Unit, onSafety: () -> Unit) {
    LazyColumn(modifier.fillMaxSize(), contentPadding = PaddingValues(17.dp, 18.dp, 17.dp, 24.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item { PageHeader("COMMAND CENTRE", "SYSTEM TOOLS & ACCOUNT") }
        item { LuxuryButton("SYSTEM DIAGNOSTICS", onDiagnostics, Modifier.fillMaxWidth(), "⌁") }
        item { LuxuryButton("IMPORTANT MESSAGES & INBOX", onMessages, Modifier.fillMaxWidth(), "✉") }
        item { LuxuryButton("ACCOUNT & SECURITY", onSettings, Modifier.fillMaxWidth(), "♙") }
        item { LuxuryButton("TRADING SAFETY", onSafety, Modifier.fillMaxWidth(), "◈") }
        item { PremiumCard {
            Text("PERMISSION BOUNDARIES", color = GoldLight, fontSize = 10.sp, fontWeight = FontWeight.Bold)
            Text("Prediction Brain, market data, learning and trading safety: VIEW ONLY", color = Muted, fontSize = 9.sp)
            Text("Telegram, diagnostics, messages and account: USER CONTROL", color = Green, fontSize = 9.sp)
        } }
    }
}

@Composable
private fun DiagnosticsScreen(state: PhoenixState, busy: Boolean, error: String, modifier: Modifier, onRun: () -> Unit) {
    LazyColumn(modifier.fillMaxSize(), contentPadding = PaddingValues(17.dp, 18.dp, 17.dp, 24.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item { PageHeader("SYSTEM DIAGNOSTICS", "FULL HEALTH CHECK · YOU CONTROL THIS") }
        item { LuxuryButton(if (busy) "CHECKING..." else "RUN FULL SYSTEM CHECK", onRun, Modifier.fillMaxWidth(), "⌁", enabled = !busy) }
        item { Text("Last check: " + state.diagnosticTime, color = Muted, fontSize = 8.sp) }
        if (error.isNotBlank()) item { Text(error, color = Red, fontSize = 9.sp) }
        if (state.diagnostics.isEmpty()) item { PremiumCard { Text("Run a check for gateway, database, Pocket Bridge, OTC feed, Prediction Brain, champion model, learning engine and Telegram.", color = Muted, fontSize = 9.sp) } }
        else items(state.diagnostics) { d -> PremiumCard {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) { Text(d.name, color = White, fontSize = 10.sp, fontWeight = FontWeight.Bold); Text(if (d.name.contains("Learning", true) && (d.status.contains("ARCHIVE", true) || d.detail.contains("archive", true))) "Learning with non-live data · "+d.detail else d.detail, color = Muted, fontSize = 8.sp) }
                StatusPill(d.status, d.status in listOf("ONLINE", "HEALTHY", "CONNECTED", "READY"))
            }
        } }
    }
}

@Composable
private fun NotificationsScreen(rows: List<NotificationRow>, busy: Boolean, error: String, modifier: Modifier,
    onRead: (Int) -> Unit, onDelete: (Int) -> Unit) {
    LazyColumn(modifier.fillMaxSize(), contentPadding = PaddingValues(17.dp, 18.dp, 17.dp, 24.dp), verticalArrangement = Arrangement.spacedBy(11.dp)) {
        item { PageHeader("IMPORTANT MESSAGES", "MESSAGE INBOX · YOU CONTROL THIS") }
        item { Text(rows.count { !it.read }.toString() + " unread · " + rows.size + " total", color = Muted, fontSize = 9.sp) }
        if (error.isNotBlank()) item { Text(error, color = Red, fontSize = 9.sp) }
        if (rows.isEmpty()) item { PremiumCard { Text("Your message inbox is empty.", color = Muted, fontSize = 9.sp) } }
        else items(rows) { n -> PremiumCard {
            Row(verticalAlignment = Alignment.Top) {
                Text(if (n.read) "○" else "●", color = if (n.read) Muted else Gold)
                Spacer(Modifier.width(8.dp))
                Column(Modifier.weight(1f)) {
                    Text(n.title, color = White, fontSize = 10.sp, fontWeight = FontWeight.Bold)
                    Text(n.message, color = Muted, fontSize = 9.sp)
                    Text(n.category + " · " + n.createdAt, color = Muted, fontSize = 7.sp)
                }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(7.dp)) {
                if (!n.read) LuxuryButton("MARK READ", { onRead(n.id) }, Modifier.weight(1f).height(40.dp), "✓", compact = true, enabled = !busy)
                LuxuryButton("DELETE", { onDelete(n.id) }, Modifier.weight(1f).height(40.dp), "⌫", accent = Red, enabled = !busy, compact = true)
            }
        } }
    }
}

@Composable
private fun SafetyScreen(modifier: Modifier) {
    Column(modifier.fillMaxSize().padding(17.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        PageHeader("TRADING SAFETY", "PROTECTED SETTINGS · VIEW ONLY")
        PremiumCard {
            Text("SIMULATED TRADING MODE", color = Green, fontSize = 15.sp, fontWeight = FontWeight.Black)
            Text("This app monitors market signals only. It does not place trades or move real money.", color = Muted, fontSize = 9.sp)
        }
        PremiumCard {
            Text("PROTECTED GUARDRAILS", color = GoldLight, fontSize = 10.sp, fontWeight = FontWeight.Bold)
            Text("Real-money execution: DISABLED", color = Muted, fontSize = 9.sp)
            Text("Prediction Brain controls: LOCKED", color = Muted, fontSize = 9.sp)
            Text("Market source changes: LOCKED", color = Muted, fontSize = 9.sp)
            Text("Unverified or stale feed: NO SIGNAL", color = Muted, fontSize = 9.sp)
            Text("Model promotion: NOT AVAILABLE IN APP", color = Muted, fontSize = 9.sp)
        }
    }
}

@Composable
private fun StartupSplash() {
    Box(Modifier.fillMaxSize().padding(24.dp), contentAlignment = Alignment.Center) {
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            CrownMark(Modifier.size(90.dp))
            Spacer(Modifier.height(20.dp))
            Text("PHOENIX INTELLIGENCE", color = GoldLight, fontSize = 17.sp, fontWeight = FontWeight.Black, letterSpacing = 2.sp)
            Text("3.0 PRO", color = White, fontSize = 12.sp, fontWeight = FontWeight.Bold, letterSpacing = 4.sp)
            Spacer(Modifier.height(14.dp))
            Text("TRADE  •  PREDICT  •  WIN", color = Muted, fontSize = 9.sp, letterSpacing = 2.sp)
            Spacer(Modifier.height(34.dp))
            LinearProgressIndicator(color = Gold, trackColor = Edge.copy(alpha = .3f), modifier = Modifier.width(190.dp))
            Spacer(Modifier.height(12.dp))
            Text("Loading PHOENIX...", color = GoldLight, fontSize = 10.sp, fontWeight = FontWeight.Bold)
            Text("Powering Your Trading Intelligence", color = Muted, fontSize = 9.sp)
            Spacer(Modifier.height(20.dp))
            Text("POWERED BY VIN", color = GoldLight, fontSize = 9.sp, letterSpacing = 2.sp)
        }
    }
}

@Composable
private fun LuxuryButton(label: String, onClick: () -> Unit, modifier: Modifier = Modifier, icon: String? = null,
    accent: Color = Gold, enabled: Boolean = true, compact: Boolean = false) {
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    val scope = rememberCoroutineScope()
    var tapLoading by remember { mutableStateOf(false) }
    val spin = rememberInfiniteTransition(label = "button-loading").animateFloat(
        initialValue = 0f, targetValue = 360f,
        animationSpec = infiniteRepeatable(tween(650), RepeatMode.Restart),
        label = "button-spinner"
    ).value
    val h = if (compact) 40.dp else 54.dp
    Column(modifier.height(h + 5.dp).shadow(if (pressed || tapLoading) 3.dp else 10.dp, RoundedCornerShape(15.dp))) {
        Box(Modifier.fillMaxWidth().height(h + 4.dp).clip(RoundedCornerShape(15.dp)).background(Color(0xFF17110A))) {
            Box(Modifier.fillMaxWidth().height(h).offset(y = if (pressed || tapLoading) 3.dp else 0.dp).clip(RoundedCornerShape(14.dp))
                .background(Brush.verticalGradient(listOf(accent.copy(alpha = if (enabled) 1f else .4f), accent.copy(alpha = if (enabled) .82f else .3f), accent.copy(alpha = if (enabled) .58f else .2f))))
                .border(1.dp, Color.White.copy(alpha = .35f), RoundedCornerShape(14.dp))
                .clickable(enabled = enabled && !tapLoading, interactionSource = interaction, indication = null) {
                    tapLoading = true
                    onClick()
                    scope.launch {
                        delay(900)
                        tapLoading = false
                    }
                }
                .padding(horizontal = 12.dp), contentAlignment = Alignment.Center) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.Center) {
                    if (tapLoading) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(if (compact) 12.dp else 15.dp),
                            color = Color(0xFF140F08),
                            trackColor = Color(0xFF140F08).copy(alpha = .18f),
                            strokeWidth = 2.dp
                        )
                        Spacer(Modifier.width(7.dp))
                        Text("PLEASE WAIT", color = Color(0xFF140F08), fontSize = if (compact) 8.sp else 9.sp,
                            fontWeight = FontWeight.Black, letterSpacing = .7.sp)
                    } else {
                        if (icon != null) { Text(icon, color = Color(0xFFFFF5D9), fontSize = if (compact) 11.sp else 14.sp, fontWeight = FontWeight.Black); Spacer(Modifier.width(7.dp)) }
                        Text(label, color = Color(0xFF140F08), fontSize = if (compact) 8.sp else 9.sp, fontWeight = FontWeight.Black,
                            letterSpacing = if (compact) .5.sp else 1.sp, textAlign = TextAlign.Center)
                    }
                }
            }
        }
    }
}

@Composable
private fun IconButtonLuxury(glyph: String, onClick: () -> Unit) {
    Box(Modifier.size(38.dp).shadow(7.dp, RoundedCornerShape(12.dp)).clip(RoundedCornerShape(12.dp))
        .background(Brush.verticalGradient(listOf(Color(0xFF273D59), Color(0xFF111E30))))
        .border(1.dp, Gold.copy(alpha = .35f), RoundedCornerShape(12.dp)).clickable(onClick = onClick), contentAlignment = Alignment.Center) {
        Text(glyph, color = GoldLight, fontSize = 17.sp, fontWeight = FontWeight.Bold)
    }
}

@Composable
private fun BullBearBackdrop() {
    Box(Modifier.fillMaxSize().background(Brush.linearGradient(
        listOf(Color(0xFF102B35), Color(0xFF071326), Color(0xFF321B30)),
        start = Offset.Zero, end = Offset(1100f, 1700f)
    ))) {
        Canvas(Modifier.fillMaxSize()) {
            repeat(9) { i ->
                val y = size.height * i / 8f
                drawLine(Color.White.copy(alpha = .025f), Offset(0f, y), Offset(size.width, y), 1.dp.toPx())
            }
            for (i in 0..20) {
                val x = size.width * (i + 1) / 22f
                val candleHeight = size.height * (.025f + ((i * 7) % 8) * .009f)
                val candleColor = if (i % 3 != 0) Green.copy(alpha = .16f) else Red.copy(alpha = .16f)
                val base = size.height * (.24f + (i % 5) * .012f)
                drawLine(candleColor, Offset(x, base - candleHeight * 1.4f), Offset(x, base + candleHeight * 1.4f), 1.1.dp.toPx())
                drawRect(candleColor, Offset(x - 2.dp.toPx(), base - candleHeight * .55f), Size(4.dp.toPx(), candleHeight * 1.1f))
            }
            drawLine(Gold.copy(alpha = .14f), Offset(size.width * .5f, size.height * .08f), Offset(size.width * .5f, size.height * .72f), 1.dp.toPx())
            drawRect(Brush.verticalGradient(listOf(Color.Transparent, Night.copy(alpha = .62f), Night)), Offset.Zero, size)
        }
        AnimalPortrait(true, Green.copy(alpha = .22f), Modifier.align(Alignment.BottomStart).padding(start = 7.dp, bottom = 55.dp).size(138.dp))
        AnimalPortrait(false, Red.copy(alpha = .20f), Modifier.align(Alignment.BottomEnd).padding(end = 7.dp, bottom = 55.dp).size(138.dp))
    }
}

@Composable
private fun AmbientSmoke() {
    val transition = rememberInfiniteTransition(label = "slow-ambient-smoke")
    val drift by transition.animateFloat(
        initialValue = 0f, targetValue = 1f,
        animationSpec = infiniteRepeatable(tween(24000, easing = androidx.compose.animation.core.LinearEasing), RepeatMode.Reverse),
        label = "smoke-drift"
    )
    Canvas(Modifier.fillMaxSize()) {
        val w = size.width
        val h = size.height
        for (i in 0..7) {
            val phase = i / 8f
            val x = w * (.08f + (i % 4) * .27f) + kotlin.math.sin((drift + phase) * 6.28318f).toFloat() * w * .025f
            val y = h * (.48f + (i / 4) * .23f) - drift * h * .035f
            val radius = size.minDimension * (.10f + (i % 3) * .035f)
            val tint = if (i % 2 == 0) Color(0xFF9CC7D2) else Color(0xFFC6A6CE)
            drawCircle(
                brush = Brush.radialGradient(
                    listOf(tint.copy(alpha = .095f), tint.copy(alpha = .032f), Color.Transparent),
                    center = Offset(x, y), radius = radius
                ),
                radius = radius,
                center = Offset(x, y)
            )
        }
    }
}


@Composable
private fun MarketOverviewPanel(state: PhoenixState) {
    PremiumCard {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("MARKET OVERVIEW", color = White, fontSize = 11.sp, fontWeight = FontWeight.ExtraBold)
                Text("Pocket Option · EUR/USD OTC", color = Muted, fontSize = 8.sp)
            }
            StatusPill("WAITING FOR BRIDGE", false)
        }
        Spacer(Modifier.height(12.dp))
        Text("No verified live candles are available right now.", color = GoldLight, fontSize = 12.sp, fontWeight = FontWeight.Bold)
        Text("Your market chart will appear automatically when Pocket Bridge reconnects and sends authenticated data. No sample prices are shown.", color = Muted, fontSize = 9.sp, lineHeight = 15.sp)
        Spacer(Modifier.height(8.dp))
        Text(state.feedDetail, color = SoftPink, fontSize = 8.sp)
    }
}

private fun learningDisplayLabel(status: String, detail: String): String {
    val s = status.uppercase()
    val d = detail.uppercase()
    return when {
        s.contains("ARCHIVE") || s.contains("HISTORICAL") || d.contains("ARCHIVE REVIEW") || d.contains("HISTORICAL DATA") -> "LEARNING · NON-LIVE DATA"
        s.contains("TRAIN") || s.contains("RUNNING") || s.contains("QUEUED") -> "LEARNING · LIVE DATA"
        else -> s.ifBlank { "STATUS UNAVAILABLE" }
    }
}

private object ForexPortraitCache {
    @Volatile var bitmap: Bitmap? = null
}

@Composable
fun AnimalPortrait(isBull: Boolean, accent: Color, modifier: Modifier = Modifier) {
    // Keep one shared in-memory copy and a private on-device copy. Navigation no longer
    // clears the portraits; after the first successful download they also survive relaunches.
    val context = LocalContext.current.applicationContext
    val imageUrl = "https://images.stockcake.com/public/c/b/6/cb6472dc-9b1f-454f-b76d-476e4806a694_large/digital-trading-arena-stockcake.jpg"
    var photo by remember { mutableStateOf(ForexPortraitCache.bitmap) }
    LaunchedEffect(Unit) {
        if (ForexPortraitCache.bitmap == null) {
            val loaded = withContext(Dispatchers.IO) {
                runCatching {
                    val savedFile = File(context.filesDir, "phoenix-forex-arena.jpg")
                    val fromDisk = if (savedFile.exists()) BitmapFactory.decodeFile(savedFile.absolutePath) else null
                    fromDisk ?: run {
                        val connection = URL(imageUrl).openConnection().apply {
                            connectTimeout = 10000
                            readTimeout = 12000
                            setRequestProperty("User-Agent", "PHOENIX-INTELLIGENCE-3-PRO/3.4")
                        }
                        val bytes = connection.getInputStream().use { it.readBytes() }
                        savedFile.writeBytes(bytes)
                        BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
                    }
                }.getOrNull()
            }
            if (loaded != null) ForexPortraitCache.bitmap = loaded
        }
        photo = ForexPortraitCache.bitmap
    }
    Box(
        modifier
            .clip(RoundedCornerShape(14.dp))
            .background(Brush.linearGradient(listOf(accent.copy(alpha = .28f), Navy, Night)))
            .border(1.dp, accent.copy(alpha = .72f), RoundedCornerShape(14.dp))
    ) {
        val loaded = photo
        if (loaded != null) {
            Image(
                bitmap = loaded.asImageBitmap(),
                contentDescription = if (isBull) "Cinematic emerald Forex bull with candlestick chart" else "Cinematic crimson Forex bear with candlestick chart",
                contentScale = ContentScale.Crop,
                alignment = if (isBull) Alignment.CenterEnd else Alignment.CenterStart,
                modifier = Modifier.fillMaxSize()
            )
            Box(Modifier.fillMaxSize().background(accent.copy(alpha = .12f)))
            Box(Modifier.fillMaxSize().background(Brush.verticalGradient(
                listOf(Color.Black.copy(alpha = .04f), Color.Transparent, Night.copy(alpha = .72f))
            )))
            Box(Modifier.fillMaxSize().background(Brush.horizontalGradient(
                if (isBull) listOf(Color.Transparent, Green.copy(alpha = .08f))
                else listOf(Red.copy(alpha = .08f), Color.Transparent)
            )))
        } else {
            Canvas(Modifier.fillMaxSize()) {
                drawCircle(accent.copy(alpha = .17f), size.minDimension * .46f)
                drawCircle(accent.copy(alpha = .55f), size.minDimension * .38f,
                    style = androidx.compose.ui.graphics.drawscope.Stroke(2.dp.toPx()))
            }
        }
    }
}

@Composable
private fun PageHeader(title: String, subtitle: String) {
    Column {
        Text("PHOENIX INTELLIGENCE 3.0 PRO", color = SoftPink, fontSize = 9.sp, fontWeight = FontWeight.Bold, letterSpacing = 1.sp)
        Spacer(Modifier.height(16.dp))
        Text(title, color = White, fontSize = 23.sp, fontWeight = FontWeight.Black, letterSpacing = .5.sp)
        Text(subtitle, color = Muted, fontSize = 9.sp, letterSpacing = 1.sp)
    }
}

@Composable
private fun SectionHeading(title: String, subtitle: String) {
    Column {
        Text(title, color = White, fontSize = 10.sp, fontWeight = FontWeight.ExtraBold, letterSpacing = .9.sp)
        Spacer(Modifier.height(4.dp))
        Text(subtitle, color = Muted, fontSize = 9.sp)
    }
}

@Composable
private fun PremiumCard(content: @Composable ColumnScope.() -> Unit) {
    Surface(
        color = Panel, shape = RoundedCornerShape(18.dp),
        border = androidx.compose.foundation.BorderStroke(1.dp, Edge.copy(alpha = .7f)),
        modifier = Modifier.fillMaxWidth().shadow(8.dp, RoundedCornerShape(18.dp)),
        tonalElevation = 5.dp
    ) { Column(Modifier.padding(15.dp), content = content) }
}

@Composable
private fun MetricTile(label: String, value: String, modifier: Modifier) {
    Surface(color = Panel, shape = RoundedCornerShape(14.dp), border = androidx.compose.foundation.BorderStroke(1.dp, Edge), modifier = modifier) {
        Column(Modifier.padding(11.dp)) {
            Text(label, color = Muted, fontSize = 7.sp, fontWeight = FontWeight.Bold, letterSpacing = .5.sp)
            Spacer(Modifier.height(8.dp))
            Text(value, color = GoldLight, fontSize = 16.sp, fontWeight = FontWeight.Black)
        }
    }
}

@Composable
private fun StatusPill(label: String, good: Boolean) {
    Surface(color = if (good) Color(0xFF103526) else Color(0xFF33291C), shape = CircleShape, border = androidx.compose.foundation.BorderStroke(1.dp, if (good) Green.copy(alpha = .4f) else Gold.copy(alpha = .35f))) {
        Text(label, color = if (good) Green else GoldLight, fontSize = 7.sp, fontWeight = FontWeight.ExtraBold, letterSpacing = .8.sp, modifier = Modifier.padding(horizontal = 9.dp, vertical = 7.dp))
    }
}

@Composable
private fun CrownMark(modifier: Modifier = Modifier) {
    Canvas(modifier) {
        val w = size.width
        val h = size.height
        val path = androidx.compose.ui.graphics.Path().apply {
            moveTo(w * .13f, h * .30f)
            lineTo(w * .34f, h * .48f)
            lineTo(w * .50f, h * .13f)
            lineTo(w * .67f, h * .48f)
            lineTo(w * .88f, h * .29f)
            lineTo(w * .80f, h * .76f)
            lineTo(w * .20f, h * .76f)
            close()
        }
        drawPath(path, Brush.linearGradient(listOf(GoldLight, Gold, Color(0xFF9C6B25))))
        drawLine(Color(0xFFFFE9B9), Offset(w * .2f, h * .84f), Offset(w * .8f, h * .84f), strokeWidth = h * .07f)
        drawCircle(Color(0xFFFFF0C7), radius = w * .045f, center = Offset(w * .50f, h * .12f))
    }
}


@Composable
private fun AnimalMark(accent: Color, modifier: Modifier = Modifier) {
    Canvas(modifier) {
        val w = size.width
        val h = size.height
        val body = androidx.compose.ui.graphics.Path().apply {
            moveTo(w*.12f,h*.67f); lineTo(w*.22f,h*.43f); lineTo(w*.39f,h*.38f)
            lineTo(w*.50f,h*.28f); lineTo(w*.62f,h*.38f); lineTo(w*.79f,h*.44f)
            lineTo(w*.88f,h*.67f); lineTo(w*.76f,h*.75f); lineTo(w*.65f,h*.67f)
            lineTo(w*.61f,h*.88f); lineTo(w*.53f,h*.88f); lineTo(w*.50f,h*.67f)
            lineTo(w*.35f,h*.67f); lineTo(w*.31f,h*.88f); lineTo(w*.23f,h*.88f)
            lineTo(w*.25f,h*.67f); close()
        }
        drawPath(body, Brush.linearGradient(listOf(accent.copy(alpha=.95f),accent.copy(alpha=.28f))))
        val horns = androidx.compose.ui.graphics.Path().apply {
            moveTo(w*.40f,h*.40f); cubicTo(w*.31f,h*.12f,w*.18f,h*.12f,w*.12f,h*.25f)
            moveTo(w*.60f,h*.40f); cubicTo(w*.69f,h*.12f,w*.82f,h*.12f,w*.88f,h*.25f)
        }
        drawPath(horns, accent, style=androidx.compose.ui.graphics.drawscope.Stroke(width=3.dp.toPx()))
        drawCircle(Color.White.copy(alpha=.75f),radius=1.6.dp.toPx(),center=Offset(w*.73f,h*.48f))
    }
}
