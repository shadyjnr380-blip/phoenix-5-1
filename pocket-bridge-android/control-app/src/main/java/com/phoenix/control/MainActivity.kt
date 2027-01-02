package com.phoenix.control

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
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
import androidx.compose.ui.draw.scale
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
import java.net.URLEncoder

private val Night = Color(0xFF050A14)
private val Navy = Color(0xFF0A1425)
private val Panel = Color(0xFF101E32)
private val PanelHi = Color(0xFF192A42)
private val Gold = Color(0xFFD6A84F)
private val GoldLight = Color(0xFFFFE7AD)
private val GoldDeep = Color(0xFF76501C)
private val Green = Color(0xFF26D783)
private val Red = Color(0xFFFF596B)
private val Muted = Color(0xFF91A4BD)
private val White = Color(0xFFF6F7FB)
private val Edge = Color(0xFF42516A)
private const val API_ROOT = "https://phoenix-3-0-pro-development.up.railway.app"

class MainActivity : ComponentActivity() {
    private val securePrefs by lazy {
        val master = MasterKey.Builder(this).setKeyScheme(MasterKey.KeyScheme.AES256_GCM).build()
        EncryptedSharedPreferences.create(this, "phoenix_secure_store", master,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM)
    }
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.statusBarColor = android.graphics.Color.rgb(5,10,20)
        window.navigationBarColor = android.graphics.Color.rgb(5,10,20)
        setContent {
            MaterialTheme(colorScheme = darkColorScheme(primary=Gold, secondary=Green, background=Night, surface=Navy, onSurface=White)) {
                PhoenixApp(
                    readToken={ securePrefs.getString("control_token","") ?: "" },
                    saveToken={ securePrefs.edit().putString("control_token",it).apply() },
                    clearToken={ securePrefs.edit().remove("control_token").apply() }
                )
            }
        }
    }
}

private data class Candle(val time:String,val open:Double,val high:Double,val low:Double,val close:Double)
private data class Prediction(val id:Int,val symbol:String,val direction:String,val outcome:String,val created:String,val expiry:String,val confidence:String)
private data class Notice(val id:Int,val title:String,val message:String,val category:String,val created:String,val read:Boolean)
private data class Component(val name:String,val status:String,val detail:String)
private data class AppState(
    val connected:Boolean=false, val feed:String="NOT VERIFIED", val feedDetail:String="Waiting for authenticated Pocket Option OTC data.",
    val signalStatus:String="UNKNOWN", val signalDetail:String="No verified signal status.",
    val latestSignal:String="WAIT", val latestSignalDetail:String="No validated signal available.",
    val modelStatus:String="UNKNOWN", val modelDetail:String="Model status unavailable.",
    val learningStatus:String="UNAVAILABLE", val learningDetail:String="Learning report unavailable.",
    val learningProgress:String="—", val total:String="—", val correct:String="—", val accuracy:String="—",
    val predictions:List<Prediction> = emptyList(), val notifications:List<Notice> = emptyList(), val unread:Int=0,
    val telegramStatus:String="UNKNOWN", val telegramDetail:String="Telegram status unavailable.", val telegramEnabled:Boolean=false,
    val diagnostics:List<Component> = emptyList(), val diagnosticTime:String="Not checked",
    val candles:List<Candle> = emptyList(), val timeframe:Int=900, val activity:String="Waiting for verified backend data.",
    val error:String=""
)

private suspend fun api(path:String, token:String, method:String="GET", body:JSONObject?=null):JSONObject = withContext(Dispatchers.IO) {
    val conn=(URL(API_ROOT+path).openConnection() as HttpURLConnection)
    try {
        conn.requestMethod=method
        conn.connectTimeout=10000
        conn.readTimeout=15000
        conn.setRequestProperty("Authorization","Bearer $token")
        conn.setRequestProperty("Accept","application/json")
        if(body!=null){ conn.doOutput=true; conn.setRequestProperty("Content-Type","application/json"); conn.outputStream.use{it.write(body.toString().toByteArray(Charsets.UTF_8))} }
        val code=conn.responseCode
        val stream=if(code in 200..299) conn.inputStream else conn.errorStream
        val raw=stream?.bufferedReader()?.use{it.readText()} ?: "{}"
        val result=JSONObject(raw)
        if(code !in 200..299) throw IllegalStateException(result.optString("detail","Request failed (HTTP $code)"))
        result
    } finally { conn.disconnect() }
}

private fun JSONObject.str(key:String, fallback:String="—"):String = optString(key).takeIf{it.isNotBlank() && it!="null"} ?: fallback
private fun parseRows(json:JSONObject):List<Prediction>{
    val a=json.optJSONArray("items") ?: JSONArray()
    return (0 until a.length()).mapNotNull { i ->
        val x=a.optJSONObject(i) ?: return@mapNotNull null
        Prediction(x.optInt("id"),x.str("symbol"),x.str("direction","WAIT").uppercase(),x.str("outcome","PENDING").uppercase(),x.str("created_at"),x.str("expiry_at"),x.opt("confidence")?.toString() ?: "—")
    }
}
private fun parseNotices(json:JSONObject):List<Notice>{
    val a=json.optJSONArray("items") ?: JSONArray()
    return (0 until a.length()).mapNotNull { i -> val x=a.optJSONObject(i) ?: return@mapNotNull null
        Notice(x.optInt("id"),x.str("title","PHOENIX MESSAGE"),x.str("message",""),x.str("category","SYSTEM"),x.str("created_at"),x.optInt("is_read")!=0 || x.optBoolean("is_read"))
    }
}

@Composable
private fun PhoenixApp(readToken:()->String,saveToken:(String)->Unit,clearToken:()->Unit){
    var token by remember { mutableStateOf(readToken()) }
    var page by remember { mutableStateOf(if(token.isBlank()) "Login" else "Home") }
    var state by remember { mutableStateOf(AppState()) }
    var busy by remember { mutableStateOf(false) }
    var loginError by remember { mutableStateOf("") }
    var showKeyDialog by remember { mutableStateOf(false) }
    val scope= rememberCoroutineScope()

    suspend fun refresh(auth:String, tf:Int=state.timeframe){
        try {
            val status=api("/api/status",auth)
            val feed=status.optJSONObject("feed") ?: JSONObject()
            val sig=status.optJSONObject("signals") ?: JSONObject()
            val model=status.optJSONObject("model") ?: JSONObject()
            val tg=status.optJSONObject("telegram") ?: JSONObject()
            val learn=runCatching{api("/api/learning/report",auth)}.getOrNull() ?: JSONObject()
            val preds=runCatching{api("/api/predictions",auth)}.getOrNull() ?: JSONObject()
            val notifs=runCatching{api("/api/notifications",auth)}.getOrNull() ?: JSONObject()
            val delivery=runCatching{api("/api/telegram/notifications",auth)}.getOrNull() ?: JSONObject()
            val chart=runCatching{api("/api/market/candles?timeframe_s=$tf&limit=80",auth)}.getOrNull() ?: JSONObject()
            val perf=learn.optJSONObject("performance") ?: JSONObject()
            val direction=sig.str("direction",sig.str("signal","WAIT")).uppercase()
            state=state.copy(
                connected=true,feed=feed.str("status","UNKNOWN"),feedDetail=feed.str("detail",""),
                signalStatus=sig.str("status","UNKNOWN"),signalDetail=sig.str("detail",""),
                latestSignal=if(direction in listOf("BUY","SELL")) direction else "WAIT",
                latestSignalDetail=sig.str("detail","No validated signal available."),
                modelStatus=model.str("status","UNKNOWN"),modelDetail=model.str("detail",""),
                learningStatus=learn.str("status","UNAVAILABLE"),learningDetail=learn.str("detail","Learning report unavailable."),
                learningProgress=learn.opt("progress")?.toString()?.takeIf{it!="null" && it!="0"}?.plus("%") ?: "—",
                total=perf.optInt("total",-1).takeIf{it>=0}?.toString() ?: "—",
                correct=perf.optInt("correct",-1).takeIf{it>=0}?.toString() ?: "—",
                accuracy=perf.opt("accuracy_percent")?.toString()?.takeIf{it!="null"}?.plus("%") ?: "—",
                predictions=parseRows(preds),notifications=parseNotices(notifs),unread=notifs.optInt("unread_count"),
                telegramStatus=tg.str("status","UNKNOWN"),telegramDetail=tg.str("detail",""),
                telegramEnabled=delivery.optBoolean("predictions_enabled",false),
                candles=parseCandles(chart),timeframe=tf,activity=status.str("activity","Backend connected."),error=""
            )
        } catch(e:Exception){ state=state.copy(connected=false,error=e.message ?: "Backend unavailable.") }
    }
    suspend fun checkDiagnostics(auth:String,run:Boolean){
        val d=api(if(run) "/api/diagnostics/check" else "/api/diagnostics",auth,if(run) "POST" else "GET")
        val a=d.optJSONArray("components") ?: JSONArray()
        val rows=(0 until a.length()).mapNotNull{i->a.optJSONObject(i)?.let{x->Component(x.str("name"),x.str("status"),x.str("detail",""))}}
        state=state.copy(diagnostics=rows,diagnosticTime=d.str("checked_at","Not available"),activity=if(run) "Diagnostic checks completed." else state.activity)
    }
    LaunchedEffect(token) {
        if(token.isNotBlank()){
            refresh(token)
            while(true){ delay(15000); refresh(token) }
        }
    }
    if(page=="Login"){
        LoginScreen(loginError,busy,{key->
            scope.launch { busy=true; loginError=""
                try { api("/api/status",key); token=key; saveToken(key); page="Home"; refresh(key) }
                catch(e:Exception){ loginError=e.message ?: "Login failed." }
                busy=false
            }
        })
    } else {
        Scaffold(containerColor=Night,bottomBar={LuxuryBottomBar(page){page=it}}){insets->
            Column(Modifier.fillMaxSize().padding(insets).background(Brush.verticalGradient(listOf(Night,Navy,Night)))){
                TopHeader(state.unread,{page="Notifications"},{page="Settings"},{scope.launch{refresh(token)}})
                when(page){
                    "Home" -> HomeScreen(state,{page="Diagnostics"},{page="Bot"},{tf->scope.launch{refresh(token,tf)}})
                    "OneBrain" -> OneBrainScreen(state)
                    "Predictions" -> PredictionsScreen(state)
                    "Bot" -> BotScreen(state,busy,{enable->scope.launch{busy=true;try{val r=api("/api/telegram/delivery",token,"POST",JSONObject().put("enabled",enable));state=state.copy(telegramEnabled=enable,activity=r.str("message"));refresh(token)}catch(e:Exception){state=state.copy(error=e.message ?: "Telegram update failed.")};busy=false}})
                    "Diagnostics" -> DiagnosticsScreen(state,busy,{scope.launch{busy=true;try{checkDiagnostics(token,true)}catch(e:Exception){state=state.copy(error=e.message ?: "Diagnostic failed.")};busy=false}})
                    "Notifications" -> NotificationsScreen(state,{n->scope.launch{try{api("/api/notifications/${n.id}/read",token,"POST");refresh(token)}catch(e:Exception){state=state.copy(error=e.message ?: "Could not mark message read.")}}},{n->scope.launch{try{api("/api/notifications/${n.id}",token,"DELETE");refresh(token)}catch(e:Exception){state=state.copy(error=e.message ?: "Could not delete message.")}}})
                    else -> SettingsScreen(state,{showKeyDialog=true},{clearToken();token="";page="Login";state=AppState()})
                }
            }
        }
    }
    if(showKeyDialog){
        var key by remember { mutableStateOf("") }
        AlertDialog(onDismissRequest={showKeyDialog=false},containerColor=Panel,
            title={Text("Update secure access key",color=GoldLight,fontWeight=FontWeight.Bold)},
            text={Column{Text("Enter the new existing PHOENIX access key. It is stored encrypted on this device.",color=Muted,fontSize=12.sp);Spacer(Modifier.height(10.dp));OutlinedTextField(value=key,onValueChange={key=it},label={Text("Access key")},visualTransformation=PasswordVisualTransformation(),keyboardOptions=KeyboardOptions(keyboardType=KeyboardType.Password))}},
            confirmButton={TextButton(onClick={if(key.length>=24){saveToken(key);token=key;showKeyDialog=false;scope.launch{refresh(key)}}}){Text("SAVE",color=GoldLight)}},
            dismissButton={TextButton(onClick={showKeyDialog=false}){Text("CANCEL",color=Muted)}})
    }
}

private fun parseCandles(json:JSONObject):List<Candle>{
    val a=json.optJSONArray("items") ?: JSONArray()
    return (0 until a.length()).mapNotNull{i->a.optJSONObject(i)?.let{x->
        Candle(x.str("time",x.optLong("timestamp_s").toString()),x.optDouble("open",Double.NaN),x.optDouble("high",Double.NaN),x.optDouble("low",Double.NaN),x.optDouble("close",Double.NaN))
    }}.filter{it.open.isFinite()&&it.high.isFinite()&&it.low.isFinite()&&it.close.isFinite()}
}

@Composable
private fun LoginScreen(error:String,busy:Boolean,onLogin:(String)->Unit){
    var key by remember{mutableStateOf("")}
    Box(Modifier.fillMaxSize().background(Brush.verticalGradient(listOf(Color(0xFF08182C),Night,Color(0xFF1B160F)))),contentAlignment=Alignment.Center){
        Column(Modifier.fillMaxWidth().padding(24.dp),horizontalAlignment=Alignment.CenterHorizontally){
            Crown(Modifier.size(78.dp));Spacer(Modifier.height(18.dp))
            Text("PHOENIX INTELLIGENCE",color=GoldLight,fontSize=19.sp,fontWeight=FontWeight.Black,letterSpacing=1.2.sp)
            Text("3.0 PRO  ·  POWERED BY VIN",color=Muted,fontSize=9.sp,letterSpacing=2.sp)
            Spacer(Modifier.height(30.dp))
            LuxuryCard { Column(Modifier.padding(20.dp)){
                Text("SECURE ACCESS",color=GoldLight,fontSize=12.sp,fontWeight=FontWeight.ExtraBold,letterSpacing=1.sp)
                Spacer(Modifier.height(8.dp));Text("Sign in to your private intelligence control centre.",color=Muted,fontSize=11.sp)
                Spacer(Modifier.height(17.dp))
                OutlinedTextField(value=key,onValueChange={key=it},modifier=Modifier.fillMaxWidth(),singleLine=true,label={Text("Private access key")},visualTransformation=PasswordVisualTransformation(),keyboardOptions=KeyboardOptions(keyboardType=KeyboardType.Password))
                Spacer(Modifier.height(17.dp))
                LuxuryButton("SECURE LOGIN","♛",Modifier.fillMaxWidth(),enabled=!busy&&key.length>=24,onClick={onLogin(key.trim())})
                if(error.isNotBlank()){Spacer(Modifier.height(12.dp));Text(error,color=Red,fontSize=10.sp)}
            }}
        }
    }
}

@Composable
private fun TopHeader(unread:Int,onNotifications:()->Unit,onSettings:()->Unit,onRefresh:()->Unit){
    Row(Modifier.fillMaxWidth().padding(horizontal=16.dp,vertical=10.dp),verticalAlignment=Alignment.CenterVertically){
        Crown(Modifier.size(33.dp));Spacer(Modifier.width(9.dp))
        Column(Modifier.weight(1f)){Text("PHOENIX INTELLIGENCE",color=GoldLight,fontSize=10.sp,fontWeight=FontWeight.Black,letterSpacing=.8.sp);Text("3.0 PRO  ·  POWERED BY VIN",color=Muted,fontSize=7.sp,letterSpacing=1.sp)}
        IconTile("↻",onRefresh);Spacer(Modifier.width(7.dp));IconTile("♧",onNotifications,unread);Spacer(Modifier.width(7.dp));IconTile("⚙",onSettings)
    }
}
@Composable
private fun IconTile(icon:String,onClick:()->Unit,count:Int=0){
    Box(Modifier.size(38.dp),contentAlignment=Alignment.Center){
        Surface(shape=RoundedCornerShape(12.dp),color=Panel,border=androidx.compose.foundation.BorderStroke(1.dp,Gold.copy(alpha=.38f)),shadowElevation=5.dp,modifier=Modifier.fillMaxSize().clickable{onClick()}){Box(contentAlignment=Alignment.Center){Text(icon,color=GoldLight,fontSize=17.sp,fontWeight=FontWeight.Bold)}}
        if(count>0) Box(Modifier.align(Alignment.TopEnd).size(15.dp).clip(CircleShape).background(Red),contentAlignment=Alignment.Center){Text(if(count>9)"9+" else count.toString(),fontSize=7.sp,color=White,fontWeight=FontWeight.Bold)}
    }
}

@Composable
private fun HomeScreen(s:AppState,onDiagnostics:()->Unit,onBot:()->Unit,onTimeframe:(Int)->Unit){
    LazyColumn(Modifier.fillMaxSize(),contentPadding=PaddingValues(16.dp,8.dp,16.dp,24.dp),verticalArrangement=Arrangement.spacedBy(14.dp)){
        item{Row(verticalAlignment=Alignment.CenterVertically){Column(Modifier.weight(1f)){Text("WELCOME BACK,",color=Muted,fontSize=9.sp,letterSpacing=2.sp);Text("TRADER",color=White,fontSize=29.sp,fontWeight=FontWeight.Black)};StatusPill(if(s.connected)"ONLINE" else "OFFLINE",s.connected)}}
        item{LuxuryCard{Row(Modifier.padding(17.dp),verticalAlignment=Alignment.CenterVertically){Column(Modifier.weight(1f)){Text("PHOENIX INTELLIGENCE 3.0 PRO",color=GoldLight,fontSize=8.sp,fontWeight=FontWeight.Bold,letterSpacing=1.sp);Spacer(Modifier.height(8.dp));Text("TRADE WITH\nINTELLIGENCE.",color=White,fontSize=20.sp,fontWeight=FontWeight.Black,lineHeight=24.sp);Text("Smarter insights. Disciplined decisions.",color=Muted,fontSize=9.sp)};Crown(Modifier.size(65.dp))}}}
        item{SectionTitle("MARKET INTELLIGENCE CENTRE","Smarter insights. Better decisions.")}
        item{Row(horizontalArrangement=Arrangement.spacedBy(10.dp)){StrengthCard("BULL","BUY SIDE","🐂",Green,Modifier.weight(1f));StrengthCard("BEAR","SELL SIDE","🐻",Red,Modifier.weight(1f))}}
        item{Row(horizontalArrangement=Arrangement.spacedBy(10.dp)){DataCard("ENGINE STATUS",s.modelStatus,s.modelDetail,Modifier.weight(1f),Green);DataCard("LATEST SIGNAL",s.latestSignal,s.latestSignalDetail,Modifier.weight(1f),if(s.latestSignal=="BUY")Green else if(s.latestSignal=="SELL")Red else GoldLight)}}
        item{ChartCard(s.candles,s.timeframe,onTimeframe)}
        item{LuxuryCard{Column(Modifier.padding(15.dp)){Text("PHOENIX POWER",color=GoldLight,fontSize=12.sp,fontWeight=FontWeight.Black,letterSpacing=1.sp);Text("Your trading advantage begins with disciplined intelligence.",color=Muted,fontSize=10.sp);Spacer(Modifier.height(8.dp));Text("FEED  ·  ${s.feed}",color=if(s.feed=="CONNECTED")Green else GoldLight,fontSize=9.sp,fontWeight=FontWeight.Bold)}}}
        item{Row(horizontalArrangement=Arrangement.spacedBy(10.dp)){LuxuryButton("SYSTEM DIAGNOSTICS","⌁",Modifier.weight(1f),onClick=onDiagnostics);LuxuryButton("TELEGRAM BOT","✉",Modifier.weight(1f),onClick=onBot)}}
        if(s.error.isNotBlank()) item{Text(s.error,color=Red,fontSize=10.sp)}
        item{Text("PAPER / DEMO ONLY  ·  NO BROKER ORDER EXECUTION",color=Muted,fontSize=8.sp,textAlign=TextAlign.Center,modifier=Modifier.fillMaxWidth())}
    }
}

@Composable
private fun StrengthCard(title:String,sub:String,animal:String,accent:Color,modifier:Modifier){
    LuxuryCard(modifier){Column(Modifier.padding(13.dp)){Text(animal,fontSize=26.sp);Text(title,color=accent,fontSize=15.sp,fontWeight=FontWeight.Black,letterSpacing=1.sp);Text(sub,color=Muted,fontSize=8.sp);Spacer(Modifier.height(18.dp));Text("DATA UNAVAILABLE",color=White,fontSize=9.sp,fontWeight=FontWeight.Bold);Text("Waiting for verified market metrics",color=Muted,fontSize=8.sp)}}
}
@Composable
private fun DataCard(title:String,value:String,detail:String,modifier:Modifier,accent:Color){
    LuxuryCard(modifier){Column(Modifier.padding(13.dp)){Text(title,color=Muted,fontSize=8.sp,fontWeight=FontWeight.Bold,letterSpacing=.8.sp);Spacer(Modifier.height(9.dp));Text(value,color=accent,fontSize=13.sp,fontWeight=FontWeight.Black);Text(detail,color=Muted,fontSize=8.sp,lineHeight=12.sp,maxLines=4)}}
}
@Composable
private fun ChartCard(candles:List<Candle>,timeframe:Int,onTimeframe:(Int)->Unit){
    LuxuryCard{Column(Modifier.padding(14.dp)){Row(verticalAlignment=Alignment.CenterVertically){Column(Modifier.weight(1f)){Text("LIVE EUR/USD OTC CHART",color=White,fontSize=11.sp,fontWeight=FontWeight.ExtraBold);Text("Authenticated Pocket Option data only",color=Muted,fontSize=8.sp)};StatusPill(if(candles.isEmpty())"NO DATA" else "SOURCE DATA",candles.isNotEmpty())}
        Spacer(Modifier.height(10.dp))
        if(candles.isEmpty()) Box(Modifier.fillMaxWidth().height(135.dp),contentAlignment=Alignment.Center){Text("Live candles unavailable\nNo illustrative prices are displayed.",color=GoldLight,fontSize=10.sp,textAlign=TextAlign.Center)}
        else Canvas(Modifier.fillMaxWidth().height(150.dp)){val maxV=candles.maxOf{it.high};val minV=candles.minOf{it.low};val span=(maxV-minV).coerceAtLeast(.00001);val w=size.width/candles.size; candles.forEachIndexed{i,c->val x=(i+.5f)*w;val yHigh=size.height-((c.high-minV)/span).toFloat()*size.height;val yLow=size.height-((c.low-minV)/span).toFloat()*size.height;val yOpen=size.height-((c.open-minV)/span).toFloat()*size.height;val yClose=size.height-((c.close-minV)/span).toFloat()*size.height;val color=if(c.close>=c.open)Green else Red;drawLine(color,Offset(x,yHigh),Offset(x,yLow),strokeWidth=1.5.dp.toPx());drawRect(color,Offset(x-w*.28f,minOf(yOpen,yClose)),Size(w*.56f,(kotlin.math.abs(yClose-yOpen)).coerceAtLeast(2f)))}}
        Spacer(Modifier.height(10.dp));Row(horizontalArrangement=Arrangement.SpaceBetween,modifier=Modifier.fillMaxWidth()){listOf(60 to "1m",300 to "5m",900 to "15m",3600 to "1h",14400 to "4h",86400 to "1D").forEach{(sec,label)->LuxuryChip(label,timeframe==sec){onTimeframe(sec)}}}
    }}
}

@Composable
private fun OneBrainScreen(s:AppState){
    LazyColumn(Modifier.fillMaxSize(),contentPadding=PaddingValues(16.dp),verticalArrangement=Arrangement.spacedBy(13.dp)){
        item{PageHeading("ONEBRAIN","AI LEARNING CORE  ·  VIEW ONLY")}
        item{LuxuryCard{Column(Modifier.padding(16.dp)){Text("LEARNING STATUS",color=Muted,fontSize=9.sp,fontWeight=FontWeight.Bold);Text(s.learningStatus,color=GoldLight,fontSize=19.sp,fontWeight=FontWeight.Black);Text(s.learningDetail,color=Muted,fontSize=10.sp);Spacer(Modifier.height(13.dp));Text("PROGRESS  ${s.learningProgress}",color=White,fontSize=10.sp,fontWeight=FontWeight.Bold)}}}
        item{SectionTitle("PERFORMANCE OVERVIEW","Measured from settled canonical journal records")}
        item{Row(horizontalArrangement=Arrangement.spacedBy(8.dp)){Metric("PREDICTIONS",s.total,Modifier.weight(1f));Metric("CORRECT",s.correct,Modifier.weight(1f));Metric("ACCURACY",s.accuracy,Modifier.weight(1f))}}
        item{SectionTitle("MODEL STATUS","Read-only intelligence core")}
        item{LuxuryCard{Column(Modifier.padding(15.dp)){Text(s.modelStatus,color=GoldLight,fontSize=15.sp,fontWeight=FontWeight.Bold);Text(s.modelDetail,color=Muted,fontSize=10.sp)}}}
        item{SectionTitle("IMPORTANT MESSAGES","System and learning updates")}
        if(s.notifications.isEmpty()) item{LuxuryCard{Text("No messages have been recorded.",color=Muted,modifier=Modifier.padding(14.dp),fontSize=10.sp)}}
        else items(s.notifications.take(8)){n->LuxuryCard{Column(Modifier.padding(13.dp)){Text(n.title,color=GoldLight,fontSize=11.sp,fontWeight=FontWeight.Bold);Text(n.message,color=White,fontSize=10.sp);Text(n.created,color=Muted,fontSize=8.sp)}}}
        item{Text("OneBrain controls are intentionally view-only.",color=Muted,fontSize=9.sp)}
    }
}

@Composable
private fun PredictionsScreen(s:AppState){
    val settled=s.predictions.filter{it.outcome in listOf("PASS","FAIL","DRAW")}
    val wins=settled.count{it.outcome=="PASS"}
    val accuracy=if(settled.isEmpty())"—" else "%.1f%%".format(wins*100.0/settled.size)
    LazyColumn(Modifier.fillMaxSize(),contentPadding=PaddingValues(16.dp),verticalArrangement=Arrangement.spacedBy(12.dp)){
        item{PageHeading("PREDICTIONS & JOURNAL","CANONICAL PAPER RECORDS")}
        item{Row(horizontalArrangement=Arrangement.spacedBy(8.dp)){Metric("RECORDED",s.predictions.size.toString(),Modifier.weight(1f));Metric("SETTLED",settled.size.toString(),Modifier.weight(1f));Metric("ACCURACY",accuracy,Modifier.weight(1f))}}
        item{SectionTitle("PREDICTION HISTORY","Pending records are not counted as wins")}
        if(s.predictions.isEmpty())item{LuxuryCard{Text("No canonical predictions recorded yet.",color=Muted,modifier=Modifier.padding(14.dp),fontSize=10.sp)}}
        else items(s.predictions){p->LuxuryCard{Column(Modifier.padding(13.dp)){Row(verticalAlignment=Alignment.CenterVertically){Column(Modifier.weight(1f)){Text(p.symbol,color=White,fontWeight=FontWeight.Bold,fontSize=12.sp);Text(p.created,color=Muted,fontSize=8.sp)};Text(p.direction,color=when(p.direction){"BUY"->Green;"SELL"->Red;else->GoldLight},fontWeight=FontWeight.Black,fontSize=12.sp);Spacer(Modifier.width(10.dp));StatusPill(p.outcome,p.outcome=="PASS")};Spacer(Modifier.height(7.dp));Text("Expiry: ${p.expiry}  ·  Confidence: ${p.confidence}",color=Muted,fontSize=8.sp)}}}
    }
}

@Composable
private fun BotScreen(s:AppState,busy:Boolean,onToggle:(Boolean)->Unit){
    LazyColumn(Modifier.fillMaxSize(),contentPadding=PaddingValues(16.dp),verticalArrangement=Arrangement.spacedBy(14.dp)){
        item{PageHeading("TELEGRAM BOT","DELIVERY CONTROL")}
        item{LuxuryCard{Column(Modifier.padding(16.dp)){Text("BOT CONNECTION",color=Muted,fontSize=9.sp,fontWeight=FontWeight.Bold);Text(s.telegramStatus,color=if(s.telegramStatus=="CONNECTED")Green else GoldLight,fontSize=19.sp,fontWeight=FontWeight.Black);Text(s.telegramDetail,color=Muted,fontSize=10.sp);Spacer(Modifier.height(13.dp));Text("PREDICTION ALERT DELIVERY",color=White,fontSize=10.sp,fontWeight=FontWeight.Bold);Text(if(s.telegramEnabled)"Enabled" else "Disabled",color=if(s.telegramEnabled)Green else Muted,fontSize=12.sp);Spacer(Modifier.height(12.dp));LuxuryButton(if(s.telegramEnabled)"DISABLE TELEGRAM ALERTS" else "ENABLE TELEGRAM ALERTS",if(s.telegramEnabled)"◉" else "✉",Modifier.fillMaxWidth(),enabled=!busy,onClick={onToggle(!s.telegramEnabled)},danger=s.telegramEnabled)}}}
        item{LuxuryCard{Column(Modifier.padding(15.dp)){Text("INDEPENDENT CONTROL",color=GoldLight,fontWeight=FontWeight.Bold,fontSize=10.sp);Text("Telegram delivery settings do not start, stop or modify OneBrain. The prediction engine remains view-only.",color=Muted,fontSize=10.sp,lineHeight=15.sp)}}}
    }
}

@Composable
private fun DiagnosticsScreen(s:AppState,busy:Boolean,onRun:()->Unit){
    LazyColumn(Modifier.fillMaxSize(),contentPadding=PaddingValues(16.dp),verticalArrangement=Arrangement.spacedBy(12.dp)){
        item{PageHeading("SYSTEM DIAGNOSTICS","READ-ONLY CHECKS · CONTROLLED RUN")}
        item{LuxuryCard{Column(Modifier.padding(15.dp)){Text("DIAGNOSTIC CENTRE",color=GoldLight,fontWeight=FontWeight.Black,fontSize=14.sp);Text("Last check: ${s.diagnosticTime}",color=Muted,fontSize=9.sp);Spacer(Modifier.height(12.dp));LuxuryButton(if(busy)"CHECKING…" else "RUN FULL SYSTEM CHECK","⌁",Modifier.fillMaxWidth(),enabled=!busy,onClick=onRun)}}}
        if(s.diagnostics.isEmpty())item{LuxuryCard{Text("Run a check to inspect the gateway, database, OTC feed, bridge, OneBrain, model, learning engine and Telegram.",color=Muted,fontSize=10.sp,modifier=Modifier.padding(14.dp))}}
        else items(s.diagnostics){c->LuxuryCard{Column(Modifier.padding(13.dp)){Row(verticalAlignment=Alignment.CenterVertically){Text(c.name,color=White,fontSize=11.sp,fontWeight=FontWeight.Bold,modifier=Modifier.weight(1f));StatusPill(c.status,c.status in listOf("ONLINE","HEALTHY","CONNECTED","READY","RUNNING"))};Spacer(Modifier.height(6.dp));Text(c.detail,color=Muted,fontSize=9.sp,lineHeight=14.sp)}}}
        item{Text("Diagnostics do not alter prediction, learning or trading-safety settings.",color=Muted,fontSize=9.sp)}
    }
}

@Composable
private fun NotificationsScreen(s:AppState,onRead:(Notice)->Unit,onDelete:(Notice)->Unit){
    LazyColumn(Modifier.fillMaxSize(),contentPadding=PaddingValues(16.dp),verticalArrangement=Arrangement.spacedBy(12.dp)){
        item{PageHeading("IMPORTANT MESSAGES","NOTIFICATION INBOX")}
        item{Text("${s.unread} unread messages",color=GoldLight,fontSize=10.sp,fontWeight=FontWeight.Bold)}
        if(s.notifications.isEmpty())item{LuxuryCard{Text("Your inbox is empty.",color=Muted,modifier=Modifier.padding(14.dp))}}
        else items(s.notifications){n->LuxuryCard{Column(Modifier.padding(13.dp)){Row(verticalAlignment=Alignment.CenterVertically){Text(n.title,color=GoldLight,fontWeight=FontWeight.Bold,fontSize=11.sp,modifier=Modifier.weight(1f));StatusPill(if(n.read)"READ" else "UNREAD",n.read)};Spacer(Modifier.height(7.dp));Text(n.message,color=White,fontSize=10.sp,lineHeight=15.sp);Text("${n.category}  ·  ${n.created}",color=Muted,fontSize=8.sp);Spacer(Modifier.height(9.dp));Row(horizontalArrangement=Arrangement.spacedBy(8.dp)){if(!n.read)LuxuryButton("MARK READ","✓",Modifier.weight(1f),onClick={onRead(n)});LuxuryButton("DELETE","×",Modifier.weight(1f),danger=true,onClick={onDelete(n)})}}}}
    }
}

@Composable
private fun SettingsScreen(s:AppState,onKey:()->Unit,onDisconnect:()->Unit){
    LazyColumn(Modifier.fillMaxSize(),contentPadding=PaddingValues(16.dp),verticalArrangement=Arrangement.spacedBy(13.dp)){
        item{PageHeading("SETTINGS & SECURITY","ACCOUNT CONTROL")}
        item{LuxuryCard{Column(Modifier.padding(15.dp)){Text("BACKEND CONNECTION",color=Muted,fontSize=9.sp,fontWeight=FontWeight.Bold);Text(if(s.connected)"CONNECTED" else "NOT CONNECTED",color=if(s.connected)Green else Red,fontSize=16.sp,fontWeight=FontWeight.Black);Text(s.feedDetail,color=Muted,fontSize=9.sp)}}}
        item{LuxuryCard{Column(Modifier.padding(15.dp)){Text("ACCOUNT SECURITY",color=GoldLight,fontSize=12.sp,fontWeight=FontWeight.Bold);Text("Access key is stored encrypted on this device. You can replace the locally stored key or disconnect.",color=Muted,fontSize=10.sp);Spacer(Modifier.height(12.dp));LuxuryButton("UPDATE ACCESS KEY","♙",Modifier.fillMaxWidth(),onClick=onKey);Spacer(Modifier.height(8.dp));LuxuryButton("SECURE DISCONNECT","⌑",Modifier.fillMaxWidth(),danger=true,onClick=onDisconnect)}}}
        item{LuxuryCard{Column(Modifier.padding(15.dp)){Text("PERMISSION PROFILE",color=GoldLight,fontSize=11.sp,fontWeight=FontWeight.Bold);listOf("OneBrain — VIEW ONLY","Market data — VIEW ONLY","Learning — VIEW ONLY","Trading safety — VIEW ONLY","Telegram — CONTROL","Diagnostics — CONTROL","Notifications — CONTROL","Account security — CONTROL").forEach{Text("• $it",color=Muted,fontSize=9.sp,modifier=Modifier.padding(top=6.dp))}}}}
        item{Text("PHOENIX INTELLIGENCE 3.0 PRO  ·  POWERED BY VIN",color=Muted,fontSize=8.sp,textAlign=TextAlign.Center,modifier=Modifier.fillMaxWidth())}
    }
}

@Composable
private fun PageHeading(title:String,subtitle:String){Column{Text("PHOENIX INTELLIGENCE 3.0 PRO",color=GoldLight,fontSize=8.sp,fontWeight=FontWeight.Bold,letterSpacing=1.sp);Spacer(Modifier.height(9.dp));Text(title,color=White,fontSize=23.sp,fontWeight=FontWeight.Black);Text(subtitle,color=Muted,fontSize=8.sp,letterSpacing=.8.sp)}}
@Composable
private fun SectionTitle(title:String,subtitle:String){Column{Text(title,color=White,fontSize=11.sp,fontWeight=FontWeight.ExtraBold,letterSpacing=.6.sp);Text(subtitle,color=Muted,fontSize=8.sp)}}
@Composable
private fun Metric(label:String,value:String,modifier:Modifier){LuxuryCard(modifier){Column(Modifier.padding(11.dp)){Text(label,color=Muted,fontSize=7.sp,fontWeight=FontWeight.Bold);Spacer(Modifier.height(7.dp));Text(value,color=GoldLight,fontSize=15.sp,fontWeight=FontWeight.Black)}}}
@Composable
private fun StatusPill(label:String,good:Boolean){Surface(color=if(good)Color(0xFF123B2B) else Color(0xFF382A1B),shape=CircleShape,border=androidx.compose.foundation.BorderStroke(1.dp,if(good)Green.copy(alpha=.55f) else Gold.copy(alpha=.5f))){Text(label,color=if(good)Green else GoldLight,fontSize=7.sp,fontWeight=FontWeight.ExtraBold,modifier=Modifier.padding(horizontal=9.dp,vertical=6.dp))}}
@Composable
private fun LuxuryChip(label:String,selected:Boolean,onClick:()->Unit){Surface(color=if(selected)Color(0xFF59401E) else PanelHi,shape=RoundedCornerShape(8.dp),border=androidx.compose.foundation.BorderStroke(1.dp,if(selected)Gold else Edge),shadowElevation=if(selected)4.dp else 1.dp,modifier=Modifier.clickable{onClick()}){Text(label,color=if(selected)GoldLight else Muted,fontSize=8.sp,fontWeight=FontWeight.Bold,modifier=Modifier.padding(horizontal=7.dp,vertical=7.dp))}}

@Composable
private fun LuxuryCard(modifier:Modifier=Modifier,content:@Composable ColumnScope.()->Unit){
    Surface(modifier=modifier.fillMaxWidth(),shape=RoundedCornerShape(19.dp),color=Panel,shadowElevation=8.dp,border=androidx.compose.foundation.BorderStroke(1.dp,Gold.copy(alpha=.22f))){
        Box(Modifier.background(Brush.linearGradient(listOf(Color(0xFF1A2B43),Panel,Color(0xFF0D1829))))){
            Column(content=content)
        }
    }
}

@Composable
private fun LuxuryButton(label:String,icon:String,modifier:Modifier=Modifier,enabled:Boolean=true,danger:Boolean=false,onClick:()->Unit){
    val interaction= remember{MutableInteractionSource()}
    val pressed by interaction.collectIsPressedAsState()
    val scale by animateFloatAsState(if(pressed).985f else 1f,label="luxuryButtonScale")
    val top=if(danger)Color(0xFF8C2936) else Color(0xFF8C682D)
    val mid=if(danger)Color(0xFF5B1D2B) else Color(0xFF5C421F)
    val bottom=if(danger)Color(0xFF35131E) else Color(0xFF332313)
    Box(modifier.heightIn(min=54.dp).scale(scale)){
        Box(Modifier.matchParentSize().padding(top=5.dp).clip(RoundedCornerShape(15.dp)).background(bottom))
        Box(Modifier.fillMaxWidth().padding(bottom=5.dp).heightIn(min=49.dp)
            .shadow(if(pressed)2.dp else 9.dp,RoundedCornerShape(15.dp))
            .clip(RoundedCornerShape(15.dp))
            .background(Brush.verticalGradient(listOf(top,mid,Color(0xFF3A2A19))))
            .border(1.dp,Brush.verticalGradient(listOf(Color(0xFFFFE8B0).copy(alpha=.8f),Gold.copy(alpha=.38f),GoldDeep)),RoundedCornerShape(15.dp))
            .clickable(interactionSource=interaction,indication=null,enabled=enabled){onClick()}
            .padding(horizontal=13.dp,vertical=13.dp),
            contentAlignment=Alignment.Center){
            Row(verticalAlignment=Alignment.CenterVertically,horizontalArrangement=Arrangement.Center){
                Text(icon,color=if(enabled)GoldLight else Muted,fontSize=15.sp,fontWeight=FontWeight.Black);Spacer(Modifier.width(8.dp))
                Text(label,color=if(enabled)White else Muted,fontSize=9.sp,fontWeight=FontWeight.ExtraBold,letterSpacing=.5.sp,textAlign=TextAlign.Center)
            }
        }
        if(!enabled) Box(Modifier.matchParentSize().padding(bottom=5.dp).clip(RoundedCornerShape(15.dp)).background(Night.copy(alpha=.48f)))
    }
}

@Composable
private fun LuxuryBottomBar(page:String,onSelect:(String)->Unit){
    Surface(color=Color(0xFF0A1424),shadowElevation=13.dp,border=androidx.compose.foundation.BorderStroke(1.dp,Gold.copy(alpha=.22f))){
        Row(Modifier.fillMaxWidth().navigationBarsPadding().padding(horizontal=5.dp,vertical=7.dp),horizontalArrangement=Arrangement.SpaceEvenly){
            listOf("Home" to "⌂","OneBrain" to "◈","Predictions" to "▤","Bot" to "✉","Diagnostics" to "⌁").forEach{(name,icon)->
                val selected=page==name
                Column(Modifier.weight(1f).clip(RoundedCornerShape(11.dp)).background(if(selected)Color(0xFF3C2B18) else Color.Transparent).clickable{onSelect(name)}.padding(vertical=6.dp),horizontalAlignment=Alignment.CenterHorizontally){
                    Text(icon,color=if(selected)GoldLight else Muted,fontSize=17.sp,fontWeight=FontWeight.Bold)
                    Text(name,color=if(selected)GoldLight else Muted,fontSize=7.sp,fontWeight=if(selected)FontWeight.Bold else FontWeight.Medium)
                }
            }
        }
    }
}

@Composable
private fun Crown(modifier:Modifier=Modifier){
    Canvas(modifier){
        val w=size.width;val h=size.height
        val p=androidx.compose.ui.graphics.Path().apply{moveTo(w*.1f,h*.31f);lineTo(w*.31f,h*.5f);lineTo(w*.48f,h*.12f);lineTo(w*.67f,h*.49f);lineTo(w*.9f,h*.28f);lineTo(w*.8f,h*.78f);lineTo(w*.2f,h*.78f);close()}
        drawPath(p,Brush.linearGradient(listOf(Color(0xFFFFF0C5),Gold,GoldDeep)))
        drawLine(Color(0xFFFFEFC7),Offset(w*.19f,h*.86f),Offset(w*.81f,h*.86f),strokeWidth=h*.06f)
        drawCircle(Color(0xFFFFF2CC),w*.045f,Offset(w*.48f,h*.12f))
    }
}
