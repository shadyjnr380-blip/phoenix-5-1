package com.phoenix.control;

import android.app.*;
import android.os.*;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.content.*;
import android.net.*;
import android.view.*;
import android.widget.*;
import org.json.*;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.*;

public final class MainActivity extends Activity {
  private static final String API="https://phoenix-3-0-pro-development.up.railway.app";
  private static final String PREFS="phoenix_control";
  private final ExecutorService io=Executors.newSingleThreadExecutor();
  private final Handler handler=new Handler(Looper.getMainLooper());
  private String token="";
  private LinearLayout root, content, nav;
  private TextView feedValue, brainValue, telegramValue, signalsValue, engineValue, liveText, lastUpdated;
  private TextView telegramSwitch;
  private boolean telegramEnabled=false, busy=false;
  private Runnable poller;
  private int page=0;
  private final int BG=Color.rgb(4,10,23), PANEL=Color.rgb(8,22,43), GREEN=Color.rgb(35,255,91), RED=Color.rgb(255,55,73), BLUE=Color.rgb(0,174,255), GOLD=Color.rgb(255,194,42), MUTED=Color.rgb(157,180,207);

  @Override public void onCreate(Bundle b){
    super.onCreate(b);
    token=getSharedPreferences(PREFS,0).getString("control_token","");
    getWindow().setStatusBarColor(BG); getWindow().setNavigationBarColor(BG);
    getWindow().getDecorView().setSystemUiVisibility(0);
    root=new LinearLayout(this); root.setOrientation(1); root.setBackgroundColor(BG);
    ScrollView scroll=new ScrollView(this); content=new LinearLayout(this); content.setOrientation(1); content.setPadding(16,8,16,18);
    scroll.addView(content); root.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));
    nav=new LinearLayout(this); nav.setPadding(8,7,8,8); nav.setBackgroundColor(Color.rgb(3,8,18)); root.addView(nav);
    setContentView(root);
    if(token.isEmpty()) promptToken(); else { showPage(0); startPolling(); }
  }

  private GradientDrawable shape(int color,int stroke,int radius){
    GradientDrawable d=new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM,new int[]{color,Color.rgb(3,9,20)});
    d.setCornerRadius(radius); d.setStroke(1,stroke); return d;
  }
  private TextView label(String s,int size,int color,boolean bold){
    TextView t=new TextView(this); t.setText(s); t.setTextSize(size); t.setTextColor(color);
    if(bold)t.setTypeface(Typeface.DEFAULT,Typeface.BOLD); return t;
  }
  private TextView pill(String s,int color){
    TextView t=label(s,13,color,true); t.setGravity(Gravity.CENTER); t.setPadding(13,10,13,10);
    t.setBackground(shape(Color.rgb(7,28,39),color,28)); return t;
  }
  private LinearLayout panel(){
    LinearLayout p=new LinearLayout(this); p.setOrientation(1); p.setPadding(15,13,15,13);
    p.setBackground(shape(PANEL,Color.rgb(27,92,137),17));
    LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2); lp.setMargins(0,8,0,8); p.setLayoutParams(lp); return p;
  }
  private void add(LinearLayout p,View v){p.addView(v,new LinearLayout.LayoutParams(-1,-2));}
  private void gap(LinearLayout p,int h){ View v=new View(this); p.addView(v,new LinearLayout.LayoutParams(1,h)); }
  private void promptToken(){
    EditText e=new EditText(this); e.setSingleLine(true); e.setHint("Existing private PHOENIX access key"); e.setInputType(129);
    new AlertDialog.Builder(this).setTitle("Secure connection").setMessage("Enter your existing backend control key. It is stored only on this phone.")
      .setView(e).setPositiveButton("Connect",(d,w)->{String x=e.getText().toString().trim();if(x.length()<24){promptToken();return;}token=x;getSharedPreferences(PREFS,0).edit().putString("control_token",x).apply();showPage(0);startPolling();})
      .setNegativeButton("Later",(d,w)->showPage(0)).show();
  }

  private void showPage(int which){
    page=which; content.removeAllViews(); nav.removeAllViews();
    LinearLayout top=new LinearLayout(this); top.setGravity(Gravity.CENTER_VERTICAL); top.setOrientation(0);
    TextView brand=label("PHOENIX INTELLIGENCE",17,Color.WHITE,true); top.addView(brand,new LinearLayout.LayoutParams(0,-2,1));
    add(top,pill("● FOREX WEEK",GREEN)); content.addView(top); gap(content,12);
    TextView sub=label(which==0?"LIVE OPERATIONS DASHBOARD":which==1?"PERFORMANCE & PREDICTIONS":"CONTROL SETTINGS",11,BLUE,true); add(content,sub); gap(content,5);
    if(which==0) dashboard(); else if(which==1) analytics(); else settings();
    String[] names={"⌂\nDashboard","▥\nAnalytics","⚙\nSettings","×\nExit"};
    for(int i=0;i<4;i++){final int k=i; TextView t=label(names[i],12,i==which?GOLD:Color.WHITE,true);t.setGravity(Gravity.CENTER);t.setPadding(4,11,4,11);t.setBackground(shape(i==which?Color.rgb(42,29,8):PANEL,i==which?GOLD:Color.rgb(30,75,112),12));LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,-2,1);lp.setMargins(3,0,3,0);nav.addView(t,lp);t.setOnClickListener(v->{if(k==3)finish();else showPage(k);});}
  }

  private void dashboard(){
    LinearLayout live=panel(); LinearLayout head=new LinearLayout(this); head.setGravity(Gravity.CENTER_VERTICAL);
    add(head,label("MARKET LIVE STATUS",14,Color.WHITE,true)); head.addView(pill("● LIVE",GREEN)); add(live,head);
    add(live,label("FOREX WEEK  ·  CONNECTION & ENGINE MONITOR",10,MUTED,true));
    content.addView(live);
    LinearLayout grid=new LinearLayout(this); grid.setOrientation(0);
    LinearLayout a=mini("BRAIN STATUS", "CHECKING", BLUE), b=mini("TELEGRAM BOT","CHECKING",BLUE);
    LinearLayout c=mini("SIGNALS","CHECKING",BLUE), d=mini("SYSTEM HEALTH","CHECKING",BLUE);
    grid.addView(a,new LinearLayout.LayoutParams(0,-2,1)); grid.addView(b,new LinearLayout.LayoutParams(0,-2,1));
    content.addView(grid); LinearLayout grid2=new LinearLayout(this);grid2.setOrientation(0);
    grid2.addView(c,new LinearLayout.LayoutParams(0,-2,1));grid2.addView(d,new LinearLayout.LayoutParams(0,-2,1));content.addView(grid2);
    brainValue=(TextView)a.getChildAt(1);telegramValue=(TextView)b.getChildAt(1);signalsValue=(TextView)c.getChildAt(1);feedValue=(TextView)d.getChildAt(1);
    LinearLayout engine=panel(); add(engine,label("AI PREDICTION ENGINE",15,Color.WHITE,true));
    engineValue=label("Connecting to canonical brain…",16,BLUE,true); add(engine,engineValue);
    add(engine,label("No fabricated readings. Status is sourced from the live backend.",11,MUTED,false));content.addView(engine);
    LinearLayout activity=panel();add(activity,label("LIVE ACTIVITY",14,Color.WHITE,true));
    liveText=label("Waiting for verified backend activity…",12,MUTED,false);add(activity,liveText);
    lastUpdated=label("Last checked: —",10,MUTED,false);add(activity,lastUpdated);content.addView(activity);
    LinearLayout bot=panel();add(bot,label("TELEGRAM DELIVERY",14,Color.WHITE,true));
    telegramSwitch=label("Checking delivery setting…",13,GOLD,true);add(bot,telegramSwitch);
    TextView toggle=pill("TOGGLE TELEGRAM DELIVERY",GOLD);add(bot,toggle);toggle.setOnClickListener(v->setTelegram(!telegramEnabled));content.addView(bot);
    TextView hist=pill("OPEN PREDICTION HISTORY  →",BLUE);add(content,hist);hist.setOnClickListener(v->showPage(1));
  }
  private LinearLayout mini(String title,String value,int color){
    LinearLayout p=panel(); TextView h=label(title,10,MUTED,true);add(p,h);TextView v=label(value,16,color,true);add(p,v);return p;
  }
  private void analytics(){
    LinearLayout p=panel();add(p,label("PREDICTION JOURNAL",16,Color.WHITE,true));
    TextView rows=label("Loading canonical prediction history…",13,MUTED,false);add(p,rows);content.addView(p);
    if(token.isEmpty()){rows.setText("Connect your backend access key in Settings.");return;}
    io.execute(()->{try{JSONObject r=request("/api/predictions","GET",null);JSONArray arr=r.optJSONArray("items");StringBuilder s=new StringBuilder();if(arr==null||arr.length()==0)s.append("No predictions recorded.");else for(int i=0;i<arr.length();i++){JSONObject x=arr.getJSONObject(i);s.append(x.optString("symbol","—")).append("  ·  ").append(x.optString("direction","—")).append("\n").append("Outcome: ").append(x.optString("outcome","PENDING")).append("\n").append(x.optString("created_at","")).append("\n\n");}String out=s.toString();runOnUiThread(()->rows.setText(out));}catch(Exception e){runOnUiThread(()->rows.setText("History unavailable: "+e.getMessage()));}});
  }
  private void settings(){
    LinearLayout p=panel();add(p,label("SECURITY & CONNECTION",15,Color.WHITE,true));
    add(p,label("Backend: "+API,11,MUTED,false));TextView key=pill("CHANGE ACCESS KEY",GOLD);add(p,key);key.setOnClickListener(v->promptToken());
    TextView refresh=pill("REFRESH LIVE STATUS",GREEN);add(p,refresh);refresh.setOnClickListener(v->refreshLive());
    add(p,label("This app observes the Prediction Brain. It does not start, stop, or modify brain training.",12,MUTED,false));content.addView(p);
  }

  private JSONObject request(String path,String method,JSONObject body)throws Exception{
    HttpURLConnection c=(HttpURLConnection)new URL(API+path).openConnection();c.setRequestMethod(method);c.setConnectTimeout(8000);c.setReadTimeout(10000);
    c.setRequestProperty("Authorization","Bearer "+token);c.setRequestProperty("Accept","application/json");
    if(body!=null){c.setDoOutput(true);c.setRequestProperty("Content-Type","application/json");try(OutputStream o=c.getOutputStream()){o.write(body.toString().getBytes(StandardCharsets.UTF_8));}}
    int code=c.getResponseCode();InputStream in=code>=200&&code<300?c.getInputStream():c.getErrorStream();ByteArrayOutputStream out=new ByteArrayOutputStream();byte[] buf=new byte[2048];int n;while((n=in.read(buf))>0)out.write(buf,0,n);c.disconnect();JSONObject j=new JSONObject(out.toString("UTF-8"));if(code<200||code>=300)throw new Exception(j.optString("detail","HTTP "+code));return j;
  }
  private String field(JSONObject o,String key){if(o==null)return "UNKNOWN";Object x=o.opt(key);return x==null||x==JSONObject.NULL?"UNKNOWN":String.valueOf(x);}
  private void startPolling(){if(poller!=null)handler.removeCallbacks(poller);poller=()->{refreshLive();handler.postDelayed(poller,7000);};handler.post(poller);}
  private void refreshLive(){
    if(token.isEmpty()||busy)return;busy=true;
    io.execute(()->{try{JSONObject s=request("/api/status","GET",null);JSONObject n=request("/api/telegram/notifications","GET",null);JSONObject feed=s.optJSONObject("feed"),sig=s.optJSONObject("signals"),train=s.optJSONObject("training"),tg=s.optJSONObject("telegram");boolean enabled=n.optBoolean("predictions_enabled",false);
      String f=field(feed,"status"),sg=field(sig,"status"),tr=field(train,"status"),t=field(tg,"status");
      runOnUiThread(()->{telegramEnabled=enabled;if(brainValue!=null)brainValue.setText(tr);if(telegramValue!=null)telegramValue.setText(t);if(signalsValue!=null)signalsValue.setText(sg);if(feedValue!=null)feedValue.setText(f);if(engineValue!=null)engineValue.setText("Brain: "+tr+"\nMarket feed: "+f+"\nSignal service: "+sg);if(telegramSwitch!=null)telegramSwitch.setText("Telegram prediction delivery: "+(enabled?"ON":"OFF")+"  ·  bot: "+t);if(liveText!=null)liveText.setText("Feed: "+f+"\nLearning: "+tr+"\nSignals: "+sg+"\nTelegram: "+t);if(lastUpdated!=null)lastUpdated.setText("Last checked: "+java.text.DateFormat.getTimeInstance().format(new java.util.Date()));busy=false;});
    }catch(Exception e){runOnUiThread(()->{if(engineValue!=null)engineValue.setText("BACKEND UNAVAILABLE\n"+e.getMessage());if(liveText!=null)liveText.setText("Live status unavailable. No status has been assumed.");busy=false;});}});
  }
  private void setTelegram(boolean value){
    if(token.isEmpty())return;if(busy)return;busy=true;
    io.execute(()->{try{request("/api/telegram/notifications","POST",new JSONObject().put("enabled",value));JSONObject verify=request("/api/telegram/notifications","GET",null);boolean actual=verify.optBoolean("predictions_enabled",false);if(actual!=value)throw new Exception("Server did not confirm setting");runOnUiThread(()->{telegramEnabled=actual;busy=false;refreshLive();});}catch(Exception e){runOnUiThread(()->{busy=false;if(telegramSwitch!=null)telegramSwitch.setText("SETTING NOT CONFIRMED: "+e.getMessage());});}});
  }
  @Override protected void onDestroy(){handler.removeCallbacksAndMessages(null);io.shutdownNow();super.onDestroy();}
}
