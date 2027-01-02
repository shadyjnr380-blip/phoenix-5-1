// Native PHOENIX 3.0 PRO Compose application.
package com.phoenix.control

import android.annotation.SuppressLint
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.Crossfade
import androidx.compose.animation.fadeIn
import androidx.compose.animation.core.tween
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
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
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
import java.net.HttpURLConnection
import java.net.URL

private val Night = Color(0xFF050B18)
private val Navy = Color(0xFF0B172B)
private val Panel = Color(0xFF101F35)
private val Edge = Color(0xFF294363)
private val Gold = Color(0xFFE8BC62)
private val GoldLight = Color(0xFFFFE4A5)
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
    val telegramDeliveryEnabled: Boolean = false,
    val diagnostics: List<String> = emptyList(),
    val notificationPrefs: Map<String, Boolean> = mapOf("important_messages" to true, "system_alerts" to true, "prediction_updates" to true),
    val diagnosticsAt: String = "Not run yet",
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
    var loginError by remember { mutableStateOf("") }
    var state by remember { mutableStateOf(PhoenixState()) }
    val scope = rememberCoroutineScope()

    suspend fun refreshAll(auth: String): Boolean {
        return try {
            val status = apiGet("/api/status", auth)
            val sig = status.optJSONObject("signals") ?: JSONObject()
            val direction = (sig.optString("direction").ifBlank { sig.optString("signal") }).uppercase()
            state = state.copy(
                connected = true,
                engine = if (status.optJSONObject("model")?.optString("status") == "READY") "OneBrain Active" else "OneBrain status",
                engineDetail = status.optJSONObject("model")?.optString("detail")?.takeIf { it.isNotBlank() }
                    ?: status.optJSONObject("feed")?.optString("status") ?: "Backend connected",
                signal = if (direction == "BUY" || direction == "SELL") direction else "WAIT",
                signalDetail = sig.optString("detail").ifBlank { "No clear validated signal reported" },
                error = ""
            )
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
                    telegramDeliveryEnabled = bot.optBoolean("telegram_delivery_enabled"),
                    botStatus = if (bot.optBoolean("telegram_delivery_enabled")) "DELIVERY ON" else "DELIVERY OFF",
                    botDetail = "Independent Telegram delivery setting loaded"
                )
            } catch (_: Exception) {
                state = state.copy(botStatus = "Unavailable", botDetail = "Telegram status could not be loaded")
            }
            try {
                val prefs = apiGet("/api/notifications/preferences", auth).optJSONObject("preferences") ?: JSONObject()
                state = state.copy(notificationPrefs = mapOf(
                    "important_messages" to prefs.optBoolean("important_messages", true),
                    "system_alerts" to prefs.optBoolean("system_alerts", true),
                    "prediction_updates" to prefs.optBoolean("prediction_updates", true)
                ))
            } catch (_: Exception) { }
            true
        } catch (e: Exception) {
            state = state.copy(connected = false, engine = "Unavailable", engineDetail = e.message ?: "Connection failed", signal = "WAIT", error = e.message ?: "Connection failed")
            false
        }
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

    Box(Modifier.fillMaxSize().background(Brush.verticalGradient(listOf(Color(0xFF102747), Night, Color(0xFF030814))))) {
        ForexBackdrop(Modifier.matchParentSize())
        Box(Modifier.matchParentSize().background(Color(0xB8050B18)))
        if (token.isBlank()) {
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
                bottomBar = { BottomBar(page) { page = it } }
            ) { padding ->
                when (page) {
                    "OneBrain" -> OneBrainScreen(state, Modifier.padding(padding))
                    "Predictions" -> PredictionsScreen(state, Modifier.padding(padding))
                    "Bot" -> BotScreen(state, Modifier.padding(padding), onToggle = { enabled ->
                        scope.launch {
                            try {
                                val result = apiPost("/api/telegram/delivery", token, JSONObject().put("enabled", enabled))
                                state = state.copy(telegramDeliveryEnabled = result.optBoolean("telegram_delivery_enabled"),
                                    botStatus = if (result.optBoolean("telegram_delivery_enabled")) "DELIVERY ON" else "DELIVERY OFF",
                                    botDetail = result.optString("message", "Telegram delivery updated independently."))
                            } catch (e: Exception) { state = state.copy(botDetail = e.message ?: "Telegram setting could not be changed.") }
                        }
                    })
                    "Diagnostics" -> DiagnosticsScreen(state, Modifier.padding(padding), onRun = {
                        scope.launch {
                            try {
                                val result = apiPost("/api/diagnostics/run", token, JSONObject())
                                val checks = result.optJSONArray("checks") ?: JSONArray()
                                val items = (0 until checks.length()).mapNotNull { i -> checks.optJSONObject(i)?.let {
                                    it.optString("status") + " · " + it.optString("name") + " — " + it.optString("detail")
                                } }
                                state = state.copy(diagnostics = items, diagnosticsAt = result.optString("generated_at", "Just now"))
                            } catch (e: Exception) { state = state.copy(diagnostics = listOf("ERROR · " + (e.message ?: "Diagnostics unavailable"))) }
                        }
                    })
                    "Notifications" -> NotificationsScreen(state, Modifier.padding(padding), onToggle = { key, enabled ->
                        scope.launch {
                            try {
                                apiPost("/api/notifications/preferences", token, JSONObject().put(key, enabled))
                                state = state.copy(notificationPrefs = state.notificationPrefs + (key to enabled), error = "")
                            } catch (e: Exception) { state = state.copy(error = e.message ?: "Notification preference could not be saved.") }
                        }
                    })
                    "More" -> MoreScreen(Modifier.padding(padding), onDiagnostics = { page = "Diagnostics" }, onNotifications = { page = "Notifications" }, onSettings = { page = "Settings" })
                    "Settings" -> SettingsScreen(
                        state, Modifier.padding(padding),
                        onRefresh = { scope.launch { refreshAll(token) } },
                        onDisconnect = { clearToken(); token = ""; page = "Home" }
                    )
                    else -> HomeScreen(state, Modifier.padding(padding), onSettings = { page = "Settings" })
                }
            }
        }
    }
}

private suspend fun apiPost(path: String, token: String, payload: JSONObject): JSONObject = withContext(Dispatchers.IO) {
    val connection = (URL(API_ROOT + path).openConnection() as HttpURLConnection).apply {
        requestMethod = "POST"; connectTimeout = 12_000; readTimeout = 15_000; doOutput = true
        setRequestProperty("Authorization", "Bearer " + token)
        setRequestProperty("Content-Type", "application/json")
        setRequestProperty("Accept", "application/json"); useCaches = false
    }
    try {
        connection.outputStream.use { it.write(payload.toString().toByteArray(Charsets.UTF_8)) }
        val code = connection.responseCode
        val stream = if (code in 200..299) connection.inputStream else connection.errorStream
        val body = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
        if (code !in 200..299) {
            val message = try { JSONObject(body).optString("detail").ifBlank { "Backend HTTP " + code } }
                catch (_: Exception) { "Backend HTTP " + code }
            throw IllegalStateException(message)
        }
        if (body.isBlank()) JSONObject() else JSONObject(body)
    } finally { connection.disconnect() }
}

private suspend fun apiGet(path: String, token: String): JSONObject = withContext(Dispatchers.IO) {
    val connection = (URL(API_ROOT + path).openConnection() as HttpURLConnection).apply {
        requestMethod = "GET"
        connectTimeout = 12_000
        readTimeout = 15_000
        setRequestProperty("Authorization", "Bearer $token")
        setRequestProperty("Accept", "application/json")
        useCaches = false
    }
    try {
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
    var splash by remember { mutableStateOf(true) }
    LaunchedEffect(Unit) { delay(1500); splash = false }
    Box(Modifier.fillMaxSize().padding(24.dp), contentAlignment = Alignment.Center) {
        Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) {
            CrownMark(Modifier.size(82.dp))
            Spacer(Modifier.height(20.dp))
            Text("PHOENIX INTELLIGENCE", color = GoldLight, fontSize = 17.sp, fontWeight = FontWeight.ExtraBold, letterSpacing = 2.sp, textAlign = TextAlign.Center)
            Text("3.0 PRO", color = White, fontSize = 12.sp, fontWeight = FontWeight.Bold, letterSpacing = 4.sp)
            Spacer(Modifier.height(12.dp))
            Text("TRADE  •  PREDICT  •  WIN", color = Muted, fontSize = 9.sp, letterSpacing = 2.sp)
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
                        LuxuryButton("SECURE LOGIN", onClick = { if (!loading && key.length >= 24) onLogin(key.trim()) }, modifier = Modifier.fillMaxWidth().height(52.dp))
                if (loading) CircularProgressIndicator(Modifier.size(19.dp), color = Gold, strokeWidth = 2.dp)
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
private fun HomeScreen(state: PhoenixState, modifier: Modifier, onSettings: () -> Unit) {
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
                Spacer(Modifier.width(8.dp))
                Surface(color = Panel, shape = RoundedCornerShape(12.dp), border = androidx.compose.foundation.BorderStroke(1.dp, Edge), modifier = Modifier.size(39.dp).clickable(onClick = onSettings)) {
                    Box(contentAlignment = Alignment.Center) { Text("⚙", color = GoldLight, fontSize = 19.sp) }
                }
            }
        }
        item {
            Column {
                Text("WELCOME BACK,", color = Muted, fontSize = 9.sp, letterSpacing = 2.sp, fontWeight = FontWeight.Bold)
                Text("TRADER", color = White, fontSize = 30.sp, fontWeight = FontWeight.Black, letterSpacing = 1.sp)
            }
        }
        item { HeroPanel() }
        item {
            SectionHeading("MARKET INTELLIGENCE CENTRE", "Smarter insights. Better decisions.")
        }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(11.dp)) {
                MarketStrength("BULL", "BUY SIDE", "🐂", Green, Modifier.weight(1f))
                MarketStrength("BEAR", "SELL SIDE", "🐻", Red, Modifier.weight(1f))
            }
        }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(11.dp)) {
                InfoPanel("ENGINE STATUS", state.engine, state.engineDetail, Modifier.weight(1f), state.connected)
                InfoPanel("LATEST SIGNAL", state.signal, state.signalDetail, Modifier.weight(1f), state.signal == "BUY" || state.signal == "SELL")
            }
        }
        item { ChartPanel() }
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
        item { Text("PAPER / DEMO MONITORING ONLY  ·  NO AUTOMATIC TRADE EXECUTION", color = Muted, fontSize = 8.sp, letterSpacing = .6.sp, textAlign = TextAlign.Center, modifier = Modifier.fillMaxWidth()) }
    }
}

@Composable
private fun HeroPanel() {
    Surface(
        shape = RoundedCornerShape(23.dp),
        color = Color.Transparent,
        border = androidx.compose.foundation.BorderStroke(1.dp, Gold.copy(alpha = .55f)),
        modifier = Modifier.fillMaxWidth()
    ) {
        Box(Modifier.background(Brush.linearGradient(listOf(Color(0xFF1B3455), Color(0xFF111C31), Color(0xFF241D25))))) {
            Canvas(Modifier.matchParentSize()) {
                drawCircle(Gold.copy(alpha = .07f), radius = size.width * .44f, center = Offset(size.width * .88f, size.height * .48f))
                drawCircle(Gold.copy(alpha = .22f), radius = size.width * .30f, center = Offset(size.width * .88f, size.height * .48f), style = androidx.compose.ui.graphics.drawscope.Stroke(1.dp.toPx()))
                drawCircle(Gold.copy(alpha = .13f), radius = size.width * .23f, center = Offset(size.width * .88f, size.height * .48f), style = androidx.compose.ui.graphics.drawscope.Stroke(1.dp.toPx()))
            }
            Row(Modifier.padding(18.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("PHOENIX INTELLIGENCE 3.0 PRO", color = GoldLight, fontSize = 7.sp, fontWeight = FontWeight.Bold, letterSpacing = 1.1.sp)
                    Spacer(Modifier.height(9.dp))
                    Text("TRADE WITH", color = White, fontSize = 17.sp, fontWeight = FontWeight.Black, letterSpacing = .5.sp)
                    Text("INTELLIGENCE.", color = GoldLight, fontSize = 18.sp, fontWeight = FontWeight.Black, letterSpacing = .3.sp)
                    Spacer(Modifier.height(8.dp))
                    Text("Precision insights. Disciplined decisions. One unified intelligence core.", color = Muted, fontSize = 9.sp, lineHeight = 14.sp)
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
private fun MarketStrength(name: String, sub: String, animal: String, accent: Color, modifier: Modifier) {
    Surface(
        modifier = modifier.height(151.dp),
        shape = RoundedCornerShape(19.dp),
        color = Panel,
        border = androidx.compose.foundation.BorderStroke(1.dp, accent.copy(alpha = .55f))
    ) {
        Box(Modifier.background(Brush.linearGradient(listOf(accent.copy(alpha = .12f), Navy, Night)))) {
            Column(Modifier.padding(13.dp)) {
                AnimalMark(accent, Modifier.size(52.dp))
                Text(name, color = accent, fontSize = 15.sp, fontWeight = FontWeight.Black, letterSpacing = 1.2.sp)
                Text(sub, color = Muted, fontSize = 8.sp, letterSpacing = 1.sp)
                Spacer(Modifier.weight(1f))
                Text("DATA NOT AVAILABLE", color = White.copy(alpha = .8f), fontSize = 8.sp, fontWeight = FontWeight.Bold, letterSpacing = .5.sp)
                Spacer(Modifier.height(7.dp))
                Box(Modifier.fillMaxWidth().height(4.dp).clip(CircleShape).background(accent.copy(alpha = .18f)))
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
private fun ChartPanel() {
    var timeframe by remember { mutableStateOf("15m") }
    Surface(color = Panel, shape = RoundedCornerShape(20.dp), border = androidx.compose.foundation.BorderStroke(1.dp, Edge), modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(14.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("LIVE MARKET CHART", color = White, fontSize = 11.sp, fontWeight = FontWeight.ExtraBold, letterSpacing = .8.sp)
                    Text("EUR/USD  ·  MARKET FEED REQUIRED", color = Muted, fontSize = 8.sp)
                }
                StatusPill("PREVIEW", false)
            }
            Spacer(Modifier.height(10.dp))
            Text("Live price unavailable", color = GoldLight, fontSize = 15.sp, fontWeight = FontWeight.Bold)
            Text("Chart illustration only — no live candles are being fabricated.", color = Muted, fontSize = 8.sp)
            Spacer(Modifier.height(8.dp))
            Canvas(Modifier.fillMaxWidth().height(140.dp)) {
                val rows = 4
                for (i in 0..rows) {
                    val y = size.height * i / rows
                    drawLine(Edge.copy(alpha = .6f), Offset(0f, y), Offset(size.width, y), strokeWidth = 1.dp.toPx())
                }
                val mid = size.height * .52f
                drawLine(Gold.copy(alpha = .35f), Offset(0f, mid), Offset(size.width, mid), strokeWidth = 1.dp.toPx())
                val barWidth = size.width / 25f
                for (i in 0 until 18) {
                    val x = (i + 1) * size.width / 20f
                    val up = i % 3 != 0
                    val h = size.height * (.12f + (i % 4) * .035f)
                    val y = mid + if (up) -h * .45f else h * .35f
                    val color = if (up) Green.copy(alpha = .7f) else Red.copy(alpha = .7f)
                    drawLine(color, Offset(x, y - h), Offset(x, y + h), strokeWidth = 1.2.dp.toPx())
                    drawRect(color, topLeft = Offset(x - barWidth * .32f, y - h * .35f), size = Size(barWidth * .64f, h * .7f))
                }
            }
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                listOf("1m", "5m", "15m", "1h", "4h", "1D").forEach { tf ->
                    Surface(
                        color = if (timeframe == tf) Color(0xFF49371C) else Color.Transparent,
                        shape = RoundedCornerShape(8.dp),
                        border = if (timeframe == tf) androidx.compose.foundation.BorderStroke(1.dp, Gold.copy(alpha = .7f)) else null,
                        modifier = Modifier.clickable { timeframe = tf }
                    ) { Text(tf, color = if (timeframe == tf) GoldLight else Muted, fontSize = 9.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(horizontal = 9.dp, vertical = 7.dp)) }
                }
            }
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
                Text(state.learningStatus.uppercase(), color = GoldLight, fontSize = 19.sp, fontWeight = FontWeight.Black)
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
private fun BotScreen(state: PhoenixState, modifier: Modifier, onToggle: (Boolean) -> Unit) {
    Column(modifier.fillMaxSize().padding(17.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
        PageHeader("BOT CONTROL", "TELEGRAM DELIVERY")
        PremiumCard {
            Text("TELEGRAM DELIVERY", color = Muted, fontSize = 9.sp, fontWeight = FontWeight.Bold, letterSpacing = 1.sp)
            Spacer(Modifier.height(12.dp))
            Text(state.botStatus, color = if (state.botStatus == "DELIVERY ON") Green else GoldLight, fontSize = 20.sp, fontWeight = FontWeight.Black)
            Spacer(Modifier.height(8.dp))
            Text(state.botDetail, color = Muted, fontSize = 10.sp, lineHeight = 16.sp)
            Spacer(Modifier.height(14.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(if (state.telegramDeliveryEnabled) "DELIVERY ENABLED" else "DELIVERY DISABLED", color = if (state.telegramDeliveryEnabled) Green else GoldLight, fontSize = 10.sp, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
                Switch(checked = state.telegramDeliveryEnabled, onCheckedChange = onToggle, colors = SwitchDefaults.colors(checkedThumbColor = Green, checkedTrackColor = Green.copy(alpha = .3f), uncheckedThumbColor = Muted, uncheckedTrackColor = Panel))
            }
        }
        PremiumCard {
            Text("ENGINE INDEPENDENCE", color = GoldLight, fontSize = 10.sp, fontWeight = FontWeight.Bold)
            Spacer(Modifier.height(7.dp))
            Text("This switch controls Telegram message delivery only. It does not start, stop or modify OneBrain, market data or learning.", color = Muted, fontSize = 10.sp, lineHeight = 16.sp)
        }
    }
}

@Composable
private fun SettingsScreen(state: PhoenixState, modifier: Modifier, onRefresh: () -> Unit, onDisconnect: () -> Unit) {
    Column(modifier.fillMaxSize().padding(17.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
        PageHeader("SETTINGS", "DEVICE & CONNECTION")
        PremiumCard {
            Text("BACKEND CONNECTION", color = Muted, fontSize = 9.sp, fontWeight = FontWeight.Bold)
            Spacer(Modifier.height(8.dp))
            Text(if (state.connected) "CONNECTED" else "NOT CONNECTED", color = if (state.connected) Green else Red, fontSize = 16.sp, fontWeight = FontWeight.ExtraBold)
            Text(state.engineDetail, color = Muted, fontSize = 9.sp)
        }
        LuxuryButton("REFRESH STATUS", onRefresh, Modifier.fillMaxWidth().height(49.dp))
        LuxuryButton("SECURE DISCONNECT", onDisconnect, Modifier.fillMaxWidth().height(49.dp), danger = true)
        Text("PHOENIX INTELLIGENCE 3.0 PRO  ·  POWERED BY VIN", color = Muted, fontSize = 8.sp, textAlign = TextAlign.Center, modifier = Modifier.fillMaxWidth())
    }
}

@Composable
private fun BottomBar(selected: String, onSelect: (String) -> Unit) {
    Surface(color = Color(0xF8071020), border = androidx.compose.foundation.BorderStroke(1.dp, Edge.copy(alpha = .8f))) {
        Row(Modifier.fillMaxWidth().navigationBarsPadding().padding(horizontal = 8.dp, vertical = 8.dp), horizontalArrangement = Arrangement.SpaceEvenly) {
            listOf("Home" to "⌂", "OneBrain" to "◈", "Predictions" to "▤", "Bot" to "◎", "More" to "⋯").forEach { (name, glyph) ->
                val active = selected == name
                    Surface(
                    modifier = Modifier.weight(1f).padding(horizontal = 3.dp).shadow(if (active) 7.dp else 2.dp, RoundedCornerShape(12.dp)).clickable { onSelect(name) },
                    color = if (active) Color(0xFF493820) else Color(0xFF0E1A2A),
                    shape = RoundedCornerShape(12.dp),
                    border = androidx.compose.foundation.BorderStroke(1.dp, if (active) Gold.copy(alpha=.8f) else Edge),
                    shadowElevation = if (active) 6.dp else 2.dp
                ) {
                    Column(Modifier.padding(vertical = 7.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                        Text(glyph, color = if (active) GoldLight else Muted, fontSize = 19.sp)
                        Text(name, color = if (active) GoldLight else Muted, fontSize = 7.sp, fontWeight = if (active) FontWeight.Bold else FontWeight.Medium)
                    }
                }
            }
        }
    }
}

@Composable
private fun PageHeader(title: String, subtitle: String) {
    Column {
        Text("PHOENIX INTELLIGENCE 3.0 PRO", color = GoldLight, fontSize = 9.sp, fontWeight = FontWeight.Bold, letterSpacing = 1.sp)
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
        border = androidx.compose.foundation.BorderStroke(1.dp, Edge),
        modifier = Modifier.fillMaxWidth()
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
private fun ForexBackdrop(modifier: Modifier = Modifier) {
    var scene by remember { mutableStateOf(0) }
    LaunchedEffect(Unit) { while (true) { delay(6800); scene = (scene + 1) % 5 } }
    Crossfade(targetState = scene, animationSpec = tween(1300), label = "forex-scenes", modifier = modifier) { index ->
        Canvas(Modifier.fillMaxSize()) {
            val w = size.width
            val h = size.height
            val bull = Green.copy(alpha = .12f)
            val bear = Red.copy(alpha = .12f)
            val gold = Gold.copy(alpha = .12f)
            when (index) {
                0, 1 -> {
                    val c = if (index == 0) bull else bear
                    val p = androidx.compose.ui.graphics.Path().apply {
                        moveTo(w*.16f,h*.68f); lineTo(w*.25f,h*.47f); lineTo(w*.43f,h*.43f)
                        lineTo(w*.52f,h*.32f); lineTo(w*.66f,h*.43f); lineTo(w*.78f,h*.49f)
                        lineTo(w*.84f,h*.68f); lineTo(w*.75f,h*.76f); lineTo(w*.66f,h*.70f)
                        lineTo(w*.61f,h*.88f); lineTo(w*.55f,h*.88f); lineTo(w*.52f,h*.69f)
                        lineTo(w*.36f,h*.70f); lineTo(w*.32f,h*.88f); lineTo(w*.26f,h*.88f)
                        lineTo(w*.27f,h*.69f); close()
                    }
                    drawPath(p,c)
                    val horns = androidx.compose.ui.graphics.Path().apply {
                        moveTo(w*.45f,h*.45f); cubicTo(w*.37f,h*.22f,w*.28f,h*.22f,w*.22f,h*.32f)
                        moveTo(w*.63f,h*.44f); cubicTo(w*.70f,h*.20f,w*.80f,h*.22f,w*.84f,h*.34f)
                    }
                    drawPath(horns,c,style=androidx.compose.ui.graphics.drawscope.Stroke(width=7.dp.toPx()))
                }
                2 -> for (i in 0..17) {
                    val x = w*(.08f+i*.049f)
                    val top = h*(.35f+((i*7)%4)*.035f)-(i%5)*h*.035f
                    val bottom = top+h*(.10f+((i*3)%4)*.025f)
                    val c = if (i%4==1) bear else bull
                    drawLine(c,Offset(x,top-h*.04f),Offset(x,bottom+h*.04f),strokeWidth=2.dp.toPx())
                    drawRect(c,Offset(x-4.dp.toPx(),top),androidx.compose.ui.geometry.Size(8.dp.toPx(),bottom-top))
                }
                3 -> for(i in 0..5) {
                    val x=w*(.18f+i*.13f); val y=h*(.45f+(i%2)*.04f)
                    drawLine(gold,Offset(x,y-h*.15f),Offset(x,y+h*.15f),strokeWidth=2.dp.toPx())
                    drawLine(gold,Offset(x-w*.025f,y),Offset(x+w*.025f,y),strokeWidth=6.dp.toPx())
                }
                else -> {
                    val path=androidx.compose.ui.graphics.Path().apply {
                        moveTo(w*.05f,h*.72f); cubicTo(w*.22f,h*.70f,w*.23f,h*.56f,w*.37f,h*.60f)
                        cubicTo(w*.53f,h*.64f,w*.55f,h*.35f,w*.70f,h*.42f)
                        cubicTo(w*.83f,h*.48f,w*.87f,h*.20f,w*.96f,h*.25f)
                    }
                    drawPath(path,bull,style=androidx.compose.ui.graphics.drawscope.Stroke(width=4.dp.toPx()))
                    for(i in 0..4) drawLine(gold.copy(alpha=.07f),Offset(0f,h*(.2f+i*.15f)),Offset(w,h*(.2f+i*.15f)),strokeWidth=1.dp.toPx())
                }
            }
        }
    }
}

@Composable
private fun MoreScreen(modifier: Modifier, onDiagnostics: () -> Unit, onNotifications: () -> Unit, onSettings: () -> Unit) {
    Column(modifier.fillMaxSize().padding(17.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
        PageHeader("CONTROL CENTRE", "DIAGNOSTICS · NOTIFICATIONS · SECURITY")
        MoreAction("SYSTEM DIAGNOSTICS", "Run component checks and inspect real backend health.", "⌁", onDiagnostics)
        MoreAction("NOTIFICATION MANAGEMENT", "Control important messages and system alert preferences.", "♧", onNotifications)
        MoreAction("ACCOUNT & SECURITY", "Refresh connection or securely disconnect this device.", "⚙", onSettings)
        PremiumCard {
            Text("PROTECTED AREAS", color = GoldLight, fontSize = 10.sp, fontWeight = FontWeight.Bold)
            Spacer(Modifier.height(7.dp))
            Text("OneBrain, learning, market data and trading safety are view-only. Telegram delivery, diagnostics, notifications and account security are user-controlled.", color = Muted, fontSize = 10.sp, lineHeight = 16.sp)
        }
    }
}

@Composable
private fun MoreAction(title: String, detail: String, glyph: String, onClick: () -> Unit) {
    Surface(modifier = Modifier.fillMaxWidth().shadow(8.dp, RoundedCornerShape(17.dp)).clickable(onClick = onClick),
        shape = RoundedCornerShape(17.dp), color = Panel,
        border = androidx.compose.foundation.BorderStroke(1.dp, Gold.copy(alpha = .48f)), shadowElevation = 7.dp) {
        Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
            Surface(shape = RoundedCornerShape(12.dp), color = Color(0xFF342A1C), border = androidx.compose.foundation.BorderStroke(1.dp, Gold.copy(alpha = .55f))) {
                Text(glyph, color = GoldLight, fontSize = 20.sp, modifier = Modifier.padding(11.dp))
            }
            Spacer(Modifier.width(13.dp))
            Column(Modifier.weight(1f)) {
                Text(title, color = GoldLight, fontSize = 10.sp, fontWeight = FontWeight.ExtraBold, letterSpacing = .7.sp)
                Spacer(Modifier.height(4.dp))
                Text(detail, color = Muted, fontSize = 9.sp, lineHeight = 14.sp)
            }
            Text("›", color = Gold, fontSize = 25.sp)
        }
    }
}

@Composable
private fun DiagnosticsScreen(state: PhoenixState, modifier: Modifier, onRun: () -> Unit) {
    LazyColumn(modifier.fillMaxSize(), contentPadding = PaddingValues(17.dp,18.dp,17.dp,24.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item { PageHeader("SYSTEM DIAGNOSTICS", "USER-CONTROLLED HEALTH CHECKS") }
        item { LuxuryButton("RUN DIAGNOSTICS", onRun, Modifier.fillMaxWidth()) }
        item { Text("LAST CHECK · " + state.diagnosticsAt, color = Muted, fontSize = 8.sp) }
        if (state.diagnostics.isEmpty()) item { PremiumCard { Text("Run diagnostics to retrieve verified gateway, feed, brain, Telegram and database status.", color = Muted, fontSize = 10.sp) } }
        else items(state.diagnostics) { line -> PremiumCard { Text(line, color = if (line.startsWith("PASS")) Green else GoldLight, fontSize = 10.sp, lineHeight = 16.sp) } }
    }
}

@Composable
private fun NotificationsScreen(state: PhoenixState, modifier: Modifier, onToggle: (String, Boolean) -> Unit) {
    Column(modifier.fillMaxSize().padding(17.dp), verticalArrangement = Arrangement.spacedBy(13.dp)) {
        PageHeader("NOTIFICATIONS", "MESSAGE & ALERT PREFERENCES")
        listOf(Triple("important_messages", "IMPORTANT MESSAGES", "Critical system and learning notices"),
            Triple("system_alerts", "SYSTEM ALERTS", "Connection and diagnostics alerts"),
            Triple("prediction_updates", "PREDICTION UPDATES", "New canonical journal records")).forEach { (key,title,detail) ->
            PremiumCard {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text(title, color = GoldLight, fontSize = 10.sp, fontWeight = FontWeight.Bold)
                        Spacer(Modifier.height(4.dp)); Text(detail, color = Muted, fontSize = 9.sp)
                    }
                    Switch(checked = state.notificationPrefs[key] ?: true, onCheckedChange = { onToggle(key,it) }, colors = SwitchDefaults.colors(checkedThumbColor = Green, checkedTrackColor = Green.copy(alpha=.35f)))
                }
            }
        }
        if (state.error.isNotBlank()) Text(state.error, color = Red, fontSize = 9.sp)
    }
}

@Composable
private fun LuxuryButton(label: String, onClick: () -> Unit, modifier: Modifier = Modifier, danger: Boolean = false) {
    val fill = if (danger) Brush.verticalGradient(listOf(Color(0xFFFF8795), Color(0xFFC33E55), Color(0xFF6E1F33)))
        else Brush.verticalGradient(listOf(Color(0xFFFFE7A5), Color(0xFFE4B45B), Color(0xFF9E6B2D)))
    Surface(modifier = modifier.shadow(7.dp, RoundedCornerShape(13.dp)).clickable(onClick = onClick),
        shape = RoundedCornerShape(13.dp), color = if (danger) Red else Gold,
        border = androidx.compose.foundation.BorderStroke(1.dp, if (danger) Red.copy(alpha=.9f) else GoldLight), shadowElevation = 7.dp) {
        Box(Modifier.background(fill).padding(vertical = 15.dp, horizontal = 17.dp), contentAlignment = Alignment.Center) {
            Text(label, color = if (danger) White else Night, fontSize = 10.sp, fontWeight = FontWeight.Black, letterSpacing = 1.sp)
        }
    }
}

@Composable
private fun AnimalMark(accent: Color, modifier: Modifier = Modifier) {
    Canvas(modifier) {
        val w = size.width; val h = size.height
        val p = androidx.compose.ui.graphics.Path().apply {
            moveTo(w*.18f,h*.68f); lineTo(w*.27f,h*.42f); lineTo(w*.43f,h*.40f)
            lineTo(w*.50f,h*.25f); lineTo(w*.58f,h*.40f); lineTo(w*.74f,h*.43f)
            lineTo(w*.83f,h*.68f); lineTo(w*.72f,h*.76f); lineTo(w*.62f,h*.68f)
            lineTo(w*.59f,h*.88f); lineTo(w*.51f,h*.88f); lineTo(w*.49f,h*.67f)
            lineTo(w*.36f,h*.68f); lineTo(w*.33f,h*.88f); lineTo(w*.25f,h*.88f); close()
        }
        drawPath(p,Brush.linearGradient(listOf(accent.copy(alpha=.95f),accent.copy(alpha=.3f))))
        drawLine(accent,Offset(w*.42f,h*.42f),Offset(w*.25f,h*.16f),strokeWidth=3.dp.toPx())
        drawLine(accent,Offset(w*.59f,h*.42f),Offset(w*.77f,h*.16f),strokeWidth=3.dp.toPx())
    }
}
