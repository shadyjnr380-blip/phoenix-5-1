package com.vin.phoenixintelligence

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.animation.core.*
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.*
import androidx.compose.ui.draw.*
import androidx.compose.ui.graphics.*
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.*
import kotlinx.coroutines.*
import org.json.JSONObject

private val Ink = Color(0xFF050A16)
private val Panel = Color(0xFF0A1425)
private val Panel2 = Color(0xFF101D32)
private val Gold = Color(0xFFFFC94A)
private val Green = Color(0xFF18F477)
private val Red = Color(0xFFFF3C53)
private val Blue = Color(0xFF26B9FF)
private val Muted = Color(0xFF91A1B8)

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.statusBarColor = android.graphics.Color.rgb(4, 8, 18)
        window.navigationBarColor = android.graphics.Color.rgb(4, 8, 18)
        setContent { PhoenixApp() }
    }
}

private data class ApiState(
    val connected: Boolean = false,
    val status: String = "BACKEND NOT CONNECTED",
    val predictionSummary: String = "Awaiting backend integration",
    val learningSummary: String = "Awaiting backend integration",
    val notificationsSummary: String = "Awaiting backend integration",
    val rawStatus: String = "Backend integration is intentionally reserved for the next development stage.",
    val error: String? = null,
    val loading: Boolean = false
)

@Composable
private fun PhoenixApp() {
    var tab by remember { mutableStateOf("Dashboard") }
    var splash by remember { mutableStateOf(true) }
    val state = remember { ApiState() }

    LaunchedEffect(Unit) {
        delay(5000)
        splash = false
    }

    MaterialTheme(colorScheme = darkColorScheme(
        background = Ink, surface = Panel, primary = Gold, secondary = Blue
    )) {
        Box(Modifier.fillMaxSize().background(Ink)) {
            if (splash) {
                SplashScreen()
            } else {
                Column(Modifier.fillMaxSize()) {
                    Header(false, onRefresh = { }, loading = false)
                    Box(Modifier.weight(1f)) {
                        when (tab) {
                            "Dashboard" -> Dashboard(state, onOpen = { tab = it })
                            "OneBrain" -> DataScreen("ONEBRAIN", "AI LEARNING CORE",
                                listOf("LEARNING STATUS" to "Awaiting verified backend integration.",
                                    "VALIDATION RESULTS" to "No validation data loaded.",
                                    "PERFORMANCE OVERVIEW" to "Prediction totals and accuracy will appear after backend integration.",
                                    "IMPORTANT MESSAGES" to "No backend messages loaded."))
                            "Predictions" -> DataScreen("PREDICTIONS", "PREDICTION JOURNAL",
                                listOf("LIVE PREDICTIONS" to "No prediction feed connected.",
                                    "OUTCOMES & ACCURACY" to "No settled prediction outcomes loaded."))
                            "Telegram" -> DataScreen("TELEGRAM BOT", "DELIVERY & NOTIFICATIONS",
                                listOf("BOT STATUS" to "Telegram integration is not connected in this standalone UI build.",
                                    "ENGINE INDEPENDENCE" to "Telegram delivery will remain separate from the intelligence engine."))
                            else -> SettingsScreen(onDisconnect = { tab = "Dashboard" })
                        }
                    }
                    BottomNav(tab) { tab = it }
                }
            }
        }
    }
}

@Composable
private fun SplashScreen() {
    val infinite = rememberInfiniteTransition(label = "loading")
    val sweep by infinite.animateFloat(0f, 1f,
        infiniteRepeatable(tween(1100, easing = LinearEasing), RepeatMode.Restart), label = "sweep")
    Box(Modifier.fillMaxSize().background(Ink)) {
        Image(painterResource(R.drawable.phoenix_bull_bear), null,
            Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
        Box(Modifier.fillMaxSize().background(
            Brush.verticalGradient(listOf(Color(0xCC030817), Color.Transparent, Color(0xEE030817)))
        ))
        Column(Modifier.align(Alignment.TopCenter).padding(top = 30.dp),
            horizontalAlignment = Alignment.CenterHorizontally) {
            Text("♛", color = Gold, fontSize = 34.sp)
            Text("PHOENIX", color = Gold, fontSize = 31.sp, fontWeight = FontWeight.Black,
                letterSpacing = 4.sp)
            Text("INTELLIGENCE 3.0 PRO", color = Color.White, fontSize = 12.sp,
                letterSpacing = 3.sp, fontWeight = FontWeight.SemiBold)
            Text("T R A D E   •   P R E D I C T   •   W I N",
                color = Gold, fontSize = 9.sp, modifier = Modifier.padding(top = 9.dp))
        }
        Column(Modifier.align(Alignment.BottomCenter).fillMaxWidth().padding(24.dp),
            horizontalAlignment = Alignment.CenterHorizontally) {
            Text("Loading PHOENIX...", color = Color.White, fontSize = 17.sp, fontWeight = FontWeight.Bold)
            Text("Powering Your Trading Intelligence", color = Color(0xFFB9C9E2),
                fontSize = 11.sp, modifier = Modifier.padding(top = 5.dp, bottom = 14.dp))
            Box(Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(8.dp))
                .background(Color(0xFF18263D))) {
                Box(Modifier.fillMaxWidth(sweep).fillMaxHeight().clip(RoundedCornerShape(8.dp))
                    .background(Brush.horizontalGradient(listOf(Gold, Color(0xFFFFEF9B)))))
            }
            Text("POWERED BY VIN", color = Gold, fontSize = 10.sp,
                letterSpacing = 3.sp, modifier = Modifier.padding(top = 16.dp))
        }
    }
}

@Composable
private fun Header(connected: Boolean, onRefresh: () -> Unit, loading: Boolean) {
    Row(Modifier.fillMaxWidth().background(Color(0xFF07101E)).padding(horizontal = 16.dp, vertical = 13.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text("PHOENIX", color = Gold, fontSize = 17.sp, fontWeight = FontWeight.Black, letterSpacing = 2.sp)
            Text("INTELLIGENCE 3.0 PRO", color = Color.White, fontSize = 9.sp, letterSpacing = 1.sp)
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(7.dp).clip(RoundedCornerShape(50)).background(if (connected) Green else Muted))
            Text(if (connected) " ONLINE" else " OFFLINE", color = if (connected) Green else Muted,
                fontSize = 10.sp, fontWeight = FontWeight.Bold)
            IconButton(onClick = onRefresh, enabled = false) {
                Icon(Icons.Default.CloudOff, null, tint = Muted)
            }
        }
    }
}

@Composable
private fun Dashboard(state: ApiState, onOpen: (String) -> Unit) {
    LazyColumn(Modifier.fillMaxSize().padding(horizontal = 14.dp), contentPadding = PaddingValues(bottom = 16.dp)) {
        item {
            Text("Welcome Back, Trader", color = Color.White, fontSize = 21.sp,
                fontWeight = FontWeight.Bold, modifier = Modifier.padding(top = 17.dp, bottom = 4.dp))
            Text("MARKET INTELLIGENCE CENTRE", color = Gold, fontSize = 11.sp,
                fontWeight = FontWeight.Bold, letterSpacing = 1.5.sp)
            Text("Smarter Insights. Better Decisions.", color = Muted, fontSize = 11.sp,
                modifier = Modifier.padding(top = 3.dp, bottom = 14.dp))
            Box(Modifier.fillMaxWidth().height(158.dp).clip(RoundedCornerShape(16.dp))
                .border(1.dp, Gold.copy(alpha = 0.65f), RoundedCornerShape(16.dp))) {
                Image(painterResource(R.drawable.phoenix_bull_bear), null,
                    Modifier.fillMaxSize(), contentScale = ContentScale.Crop, alignment = Alignment.Center)
                Box(Modifier.fillMaxSize().background(Brush.verticalGradient(
                    listOf(Color.Transparent, Color(0xDD030916)))))
                Column(Modifier.align(Alignment.BottomStart).padding(13.dp)) {
                    Text("BULLS VS BEARS", color = Gold, fontSize = 10.sp,
                        fontWeight = FontWeight.Black, letterSpacing = 2.sp)
                    Text("THE MARKET INTELLIGENCE ARENA", color = Color.White,
                        fontSize = 12.sp, fontWeight = FontWeight.Bold)
                }
            }
        }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.padding(top = 12.dp)) {
                StrengthPanel("BULL", "BUY STRENGTH", Green, "Unavailable", Modifier.weight(1f))
                StrengthPanel("BEAR", "SELL STRENGTH", Red, "Unavailable", Modifier.weight(1f))
            }
        }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.padding(top = 10.dp)) {
                InfoPanel("ENGINE STATUS", if (state.connected) "Backend reachable" else "Awaiting verified connection",
                    if (state.connected) Green else Muted, Modifier.weight(1f))
                InfoPanel("LATEST SIGNAL", "WAIT / unavailable until validated",
                    Gold, Modifier.weight(1f))
            }
        }
        item {
            CardPanel(Modifier.padding(top = 12.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("EUR / USD", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 16.sp)
                    Spacer(Modifier.weight(1f))
                    Text("FEED NOT CONNECTED", color = Muted, fontSize = 9.sp)
                }
                Text("Live price unavailable — no verified candle feed connected.",
                    color = Muted, fontSize = 11.sp, modifier = Modifier.padding(top = 10.dp))
                Row(Modifier.fillMaxWidth().padding(top = 12.dp), horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                    listOf("1m","5m","15m","1h","4h","1D").forEach {
                        Box(Modifier.weight(1f).clip(RoundedCornerShape(7.dp))
                            .background(Panel2).padding(vertical = 8.dp), contentAlignment = Alignment.Center) {
                            Text(it, color = if (it == "15m") Gold else Muted, fontSize = 10.sp)
                        }
                    }
                }
            }
        }
        item {
            CardPanel(Modifier.padding(top = 12.dp)) {
                Text("PHOENIX POWER", color = Gold, fontSize = 14.sp, fontWeight = FontWeight.Black)
                Text("Your Trading Advantage", color = Color.White, fontSize = 11.sp)
            }
        }
        item {
            Text("INTELLIGENCE MODULES", color = Gold, fontSize = 10.sp, fontWeight = FontWeight.Bold,
                letterSpacing = 1.5.sp, modifier = Modifier.padding(top = 18.dp, bottom = 9.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                ModuleButton("ONEBRAIN", Icons.Default.Psychology, Modifier.weight(1f)) { onOpen("OneBrain") }
                ModuleButton("PREDICTIONS", Icons.Default.ShowChart, Modifier.weight(1f)) { onOpen("Predictions") }
                ModuleButton("TELEGRAM", Icons.Default.Send, Modifier.weight(1f)) { onOpen("Telegram") }
            }
        }
        item {
            Text("BACKEND SNAPSHOT", color = Gold, fontSize = 10.sp, fontWeight = FontWeight.Bold,
                modifier = Modifier.padding(top = 16.dp, bottom = 6.dp))
            Text(if (state.connected) state.rawStatus else "Refresh after entering your access token to request verified backend data.",
                color = Muted, fontSize = 10.sp)
        }
    }
}

@Composable
private fun StrengthPanel(title: String, subtitle: String, accent: Color, value: String, modifier: Modifier) {
    CardPanel(modifier) {
        Text(title, color = accent, fontSize = 18.sp, fontWeight = FontWeight.Black)
        Text(subtitle, color = Color.White, fontSize = 9.sp, fontWeight = FontWeight.Bold)
        Text(value, color = accent, fontSize = 16.sp, fontWeight = FontWeight.Bold,
            modifier = Modifier.padding(top = 13.dp))
        Box(Modifier.fillMaxWidth().height(5.dp).clip(RoundedCornerShape(5.dp)).background(Color(0xFF26334A)))
    }
}

@Composable
private fun InfoPanel(title: String, value: String, accent: Color, modifier: Modifier) {
    CardPanel(modifier) {
        Text(title, color = Gold, fontSize = 9.sp, fontWeight = FontWeight.Bold)
        Text(value, color = accent, fontSize = 11.sp, fontWeight = FontWeight.SemiBold,
            modifier = Modifier.padding(top = 10.dp))
    }
}

@Composable
private fun DataScreen(title: String, subtitle: String, sections: List<Pair<String, String>>) {
    LazyColumn(Modifier.fillMaxSize().padding(15.dp), contentPadding = PaddingValues(bottom = 20.dp)) {
        item {
            Text(title, color = Gold, fontSize = 22.sp, fontWeight = FontWeight.Black)
            Text(subtitle, color = Muted, fontSize = 10.sp, letterSpacing = 1.5.sp,
                modifier = Modifier.padding(top = 3.dp, bottom = 18.dp))
        }
        items(sections.size) { index ->
            CardPanel(Modifier.padding(bottom = 10.dp)) {
                Text(sections[index].first, color = Gold, fontSize = 11.sp, fontWeight = FontWeight.Bold)
                Text(sections[index].second, color = Color.White, fontSize = 12.sp,
                    modifier = Modifier.padding(top = 9.dp))
            }
        }
    }
}

@Composable
private fun SettingsScreen(onDisconnect: () -> Unit) {
    Column(Modifier.fillMaxSize().padding(16.dp)) {
        Text("SETTINGS", color = Gold, fontSize = 22.sp, fontWeight = FontWeight.Black)
        Text("ACCOUNT & APPLICATION", color = Muted, fontSize = 10.sp, letterSpacing = 1.5.sp)
        CardPanel(Modifier.padding(top = 18.dp)) {
            Text("Security", color = Gold, fontWeight = FontWeight.Bold)
            Text("Access token is held in app memory only in this starter build.",
                color = Muted, fontSize = 11.sp, modifier = Modifier.padding(top = 8.dp))
            Spacer(Modifier.height(16.dp))
            GoldButton("DISCONNECT SESSION", onClick = onDisconnect)
        }
        Text("PHOENIX INTELLIGENCE 3.0 PRO • POWERED BY VIN",
            color = Muted, fontSize = 9.sp, modifier = Modifier.padding(top = 20.dp))
    }
}

@Composable
private fun BottomNav(selected: String, onSelect: (String) -> Unit) {
    val items = listOf("Dashboard" to Icons.Default.Home, "OneBrain" to Icons.Default.Psychology,
        "Predictions" to Icons.Default.ShowChart, "Telegram" to Icons.Default.Send, "Settings" to Icons.Default.Settings)
    Row(Modifier.fillMaxWidth().background(Color(0xFF070D19)).padding(vertical = 7.dp),
        horizontalArrangement = Arrangement.SpaceEvenly) {
        items.forEach { (name, icon) ->
            val active = selected == name
            Column(Modifier.weight(1f).clickable { onSelect(name) }.padding(vertical = 5.dp),
                horizontalAlignment = Alignment.CenterHorizontally) {
                Icon(icon, null, tint = if (active) Gold else Muted, modifier = Modifier.size(21.dp))
                Text(name, color = if (active) Gold else Muted, fontSize = 8.sp,
                    fontWeight = if (active) FontWeight.Bold else FontWeight.Normal)
            }
        }
    }
}

@Composable
private fun ModuleButton(label: String, icon: androidx.compose.ui.graphics.vector.ImageVector,
                         modifier: Modifier, onClick: () -> Unit) {
    Column(modifier.clip(RoundedCornerShape(12.dp)).background(Panel)
        .border(1.dp, Color(0xFF284263), RoundedCornerShape(12.dp)).clickable { onClick() }
        .padding(vertical = 13.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        Icon(icon, null, tint = Blue, modifier = Modifier.size(23.dp))
        Text(label, color = Color.White, fontSize = 8.sp, fontWeight = FontWeight.Bold,
            modifier = Modifier.padding(top = 7.dp))
    }
}

@Composable
private fun CardPanel(modifier: Modifier = Modifier, content: @Composable ColumnScope.() -> Unit) {
    Column(modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp))
        .background(Brush.linearGradient(listOf(Color(0xFF12223A), Color(0xFF07101D))))
        .border(1.dp, Color(0xFF29445F), RoundedCornerShape(16.dp)).padding(14.dp), content = content)
}

@Composable
private fun GoldButton(label: String, onClick: () -> Unit, enabled: Boolean = true) {
    Button(onClick = onClick, enabled = enabled, modifier = Modifier.fillMaxWidth(),
        colors = ButtonDefaults.buttonColors(containerColor = Gold, contentColor = Color(0xFF111827),
            disabledContainerColor = Color(0xFF5B5135)), shape = RoundedCornerShape(10.dp)) {
        Text(label, fontWeight = FontWeight.Black, fontSize = 12.sp, letterSpacing = 1.sp)
    }
}
