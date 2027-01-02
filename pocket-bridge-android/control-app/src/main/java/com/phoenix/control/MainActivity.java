package com.phoenix.control;

import android.app.*;
import android.os.*;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.Drawable;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RectF;
import android.graphics.LinearGradient;
import android.graphics.RadialGradient;
import android.graphics.Shader;
import android.graphics.BlurMaskFilter;
import android.graphics.PixelFormat;
import android.content.*;
import android.view.*;
import android.widget.*;
import org.json.*;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.*;
import androidx.security.crypto.EncryptedSharedPreferences;
import androidx.security.crypto.MasterKey;

public final class MainActivity extends Activity {
  private static final String API="https://phoenix-3-0-pro-development.up.railway.app";
  private static final String PREFS="phoenix_control";
  private final ExecutorService io=Executors.newSingleThreadExecutor();
  private final Handler handler=new Handler(Looper.getMainLooper());
  private String token="";
  private SharedPreferences securePrefs;
  private boolean secureStorageReady=false;
  private LinearLayout root,content,nav;
  private TextView feedV,heroV,brainV,signalsV,tgV,activityV,updatedV,modelV,trainingV,botV,noticeV;
  private boolean busy=false;
  private Switch deliverySwitch;
  private boolean updatingDeliverySwitch=false;
  private int page=0;
  private String lastFeed="",lastTraining="",lastLearningFingerprint="";
  private TextView importantPreviewV;
  private long lastLearningCheck=0;
  private Runnable poller;
  private final int BG=Color.rgb(4,8,18), PANEL=Color.rgb(12,20,36), PANEL2=Color.rgb(17,29,49),
    GREEN=Color.rgb(39,230,113), RED=Color.rgb(255,75,87), BLUE=Color.rgb(73,166,255),
    GOLD=Color.rgb(246,190,75), MUTED=Color.rgb(145,163,188), WHITE=Color.rgb(240,245,252);

  private final class MarketDrawable extends Drawable {
    private final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);
    @Override public void draw(Canvas c){
      RectF b=new RectF(getBounds()); float w=b.width(),h=b.height();
      p.setShader(new LinearGradient(0,0,w,h,new int[]{Color.rgb(3,8,18),Color.rgb(7,15,28),Color.rgb(3,7,16)},null,Shader.TileMode.CLAMP)); c.drawRect(b,p);p.setShader(null);
      p.setMaskFilter(new BlurMaskFilter(dp(34),BlurMaskFilter.Blur.NORMAL));
      p.setColor(Color.argb(105,0,220,105));c.drawOval(new RectF(-w*.20f,h*.12f,w*.48f,h*.77f),p);
      p.setColor(Color.argb(100,235,35,48));c.drawOval(new RectF(w*.54f,h*.12f,w*1.18f,h*.78f),p);
      p.setColor(Color.argb(75,246,190,75));c.drawCircle(w*.5f,h*.46f,dp(35),p);p.setMaskFilter(null);
      // Abstract, deliberately soft bull/bear silhouettes behind the interface.
      Path bull=new Path();bull.moveTo(w*.05f,h*.36f);bull.cubicTo(w*.02f,h*.17f,w*.16f,h*.08f,w*.28f,h*.21f);bull.cubicTo(w*.39f,h*.18f,w*.43f,h*.34f,w*.34f,h*.47f);bull.cubicTo(w*.29f,h*.62f,w*.13f,h*.62f,w*.05f,h*.36f);bull.close();
      p.setColor(Color.argb(35,36,245,126));c.drawPath(bull,p);
      Path bear=new Path();bear.moveTo(w*.66f,h*.28f);bear.cubicTo(w*.71f,h*.10f,w*.88f,h*.10f,w*.94f,h*.27f);bear.cubicTo(w*1.01f,h*.43f,w*.90f,h*.62f,w*.76f,h*.59f);bear.cubicTo(w*.65f,h*.56f,w*.60f,h*.42f,w*.66f,h*.28f);bear.close();
      p.setColor(Color.argb(38,255,65,75));c.drawPath(bear,p);
      // Candlestick motif is decorative artwork, never represented as live prices.
      float[] xs={.12f,.19f,.27f,.35f,.43f,.56f,.64f,.72f,.80f,.88f};
      for(int i=0;i<xs.length;i++){float x=w*xs[i],mid=h*(.24f+(i%4)*.055f),body=h*.07f;p.setColor(i<5?Color.argb(100,30,230,120):Color.argb(100,255,65,75));p.setStrokeWidth(dp(2));c.drawLine(x,mid-body*1.2f,x,mid+body*1.2f,p);c.drawRoundRect(new RectF(x-dp(3),mid-body/2,x+dp(3),mid+body/2),dp(2),dp(2),p);}
      // Static gold lightning divider; ambient particles move while the bull and bear stay still.
      Path bolt=new Path();
      bolt.moveTo(w*.515f,h*.17f); bolt.lineTo(w*.475f,h*.405f);
      bolt.lineTo(w*.525f,h*.405f); bolt.lineTo(w*.485f,h*.69f);
      bolt.lineTo(w*.555f,h*.385f); bolt.lineTo(w*.505f,h*.385f); bolt.close();
      p.setColor(Color.argb(150,246,190,75)); p.setStyle(Paint.Style.FILL); c.drawPath(bolt,p);
      p.setColor(Color.argb(95,255,231,160)); p.setStyle(Paint.Style.STROKE); p.setStrokeWidth(dp(1.2f)); c.drawPath(bolt,p); p.setStyle(Paint.Style.FILL);
      long tick=android.os.SystemClock.uptimeMillis(); float phase=(tick%4200L)/4200f;
      for(int i=0;i<18;i++){
        float x=w*((i*37%97)/100f), y=h*((((i*23%89)/100f)+phase*.22f)%1f);
        int tint=(i%3==0)?GREEN:(i%3==1?RED:GOLD);
        p.setColor(Color.argb(55+(i%4)*18,Color.red(tint),Color.green(tint),Color.blue(tint)));
        c.drawCircle(x,y,dp(1+(i%3)*.45f),p);
      }
      float pulse=(float)(.5+.5*Math.sin(tick/520.0));
      p.setShader(new RadialGradient(w*.5f,h*.43f,dp(24)+(dp(22)*pulse),new int[]{Color.argb(30,246,190,75),Color.TRANSPARENT},null,Shader.TileMode.CLAMP));
      c.drawCircle(w*.5f,h*.43f,dp(48),p); p.setShader(null);
      scheduleSelf(this::invalidateSelf,tick+42);
      p.setShader(new LinearGradient(0,h*.65f,0,h,new int[]{Color.TRANSPARENT,Color.argb(190,4,8,18)},null,Shader.TileMode.CLAMP));c.drawRect(b,p);p.setShader(null);
    }
    @Override public void setAlpha(int a){}
    @Override public void setColorFilter(android.graphics.ColorFilter f){}
    @Override public int getOpacity(){return PixelFormat.TRANSLUCENT;}
  }

  @Override public void onCreate(Bundle b){
    super.onCreate(b);
    try{
      securePrefs=openSecurePreferences();
      token=securePrefs.getString("control_token","");
      secureStorageReady=true;
    }catch(Exception storageError){
      token="";secureStorageReady=false;
    }
    getWindow().setStatusBarColor(BG); getWindow().setNavigationBarColor(BG);
    getWindow().getDecorView().setSystemUiVisibility(0);
    root=new LinearLayout(this);root.setOrientation(1);root.setBackground(new MarketDrawable());
    ScrollView sc=new ScrollView(this);sc.setFillViewport(true);
    content=new LinearLayout(this);content.setOrientation(1);content.setPadding(18,10,18,22);
    sc.addView(content);root.addView(sc,new LinearLayout.LayoutParams(-1,0,1));
    nav=new LinearLayout(this);nav.setPadding(9,8,9,9);nav.setBackground(bg(Color.argb(224,7,12,23),Color.rgb(42,61,84),22));root.addView(nav);
    setContentView(root);
    if(Build.VERSION.SDK_INT>=33 && checkSelfPermission("android.permission.POST_NOTIFICATIONS")!=android.content.pm.PackageManager.PERMISSION_GRANTED)
      requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"},41);
    if(token.isEmpty())promptToken();else{showPage(0);startPolling();}
  }

  private GradientDrawable bg(int color,int stroke,int radius){
    GradientDrawable d=new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM,new int[]{color,Color.argb(228,7,13,25)});
    d.setCornerRadius(dp(radius));d.setStroke(dp(1),stroke);return d;
  }
  private int dp(float x){return (int)(x*getResources().getDisplayMetrics().density+0.5f);}
  private TextView txt(String s,int size,int color,boolean bold){
    TextView t=new TextView(this);t.setText(s);t.setTextSize(size);t.setTextColor(color);
    if(bold)t.setTypeface(Typeface.DEFAULT,Typeface.BOLD);return t;
  }
  private TextView chip(String s,int color){
    TextView t=txt(s,10,color,true);t.setGravity(Gravity.CENTER);t.setPadding(dp(11),dp(8),dp(11),dp(8));
    t.setBackground(bg(Color.rgb(12,28,39),color,24));return t;
  }
  private LinearLayout panel(){
    LinearLayout p=new LinearLayout(this);p.setOrientation(1);p.setPadding(dp(16),dp(15),dp(16),dp(15));
    p.setBackground(bg(Color.argb(218,12,20,36),Color.argb(150,72,103,139),18));
    LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);lp.setMargins(0,dp(7),0,dp(7));p.setLayoutParams(lp);return p;
  }
  private void add(LinearLayout p,View v){p.addView(v,new LinearLayout.LayoutParams(-1,-2));}
  private void gap(LinearLayout p,int h){View v=new View(this);p.addView(v,new LinearLayout.LayoutParams(1,dp(h)));}
  private SharedPreferences openSecurePreferences()throws Exception{
    SharedPreferences legacy=getSharedPreferences(PREFS,MODE_PRIVATE);
    MasterKey masterKey=new MasterKey.Builder(this).setKeyScheme(MasterKey.KeyScheme.AES256_GCM).build();
    SharedPreferences encrypted=EncryptedSharedPreferences.create(this,PREFS+"_secure",masterKey,
      EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
      EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM);
    String oldToken=legacy.getString("control_token","");
    if(!encrypted.contains("control_token")&&!oldToken.isEmpty()){
      encrypted.edit().putString("control_token",oldToken).apply();
      legacy.edit().remove("control_token").apply();
    }
    return encrypted;
  }
  private void promptToken(){
    if(!secureStorageReady||securePrefs==null){
      new AlertDialog.Builder(this).setTitle("SECURE STORAGE UNAVAILABLE")
        .setMessage("Android could not initialise encrypted key storage. The access key has not been saved in plain text. Restart the app and try again.")
        .setPositiveButton("OK",null).show();return;
    }
    EditText e=new EditText(this);e.setSingleLine(true);e.setHint("Existing private access key");e.setInputType(129);
    new AlertDialog.Builder(this).setTitle("Secure NEXUS connection")
      .setMessage("Enter your existing PHOENIX control access key. It is stored only on this phone.")
      .setView(e).setPositiveButton("CONNECT",(d,w)->{String x=e.getText().toString().trim();if(x.length()<24){promptToken();return;}
        token=x;securePrefs.edit().putString("control_token",x).apply();showPage(0);startPolling();})
      .setNegativeButton("LATER",(d,w)->showPage(0)).show();
  }
  private void showPage(int which){
    page=which;content.removeAllViews();nav.removeAllViews();
    LinearLayout top=new LinearLayout(this);top.setGravity(Gravity.CENTER_VERTICAL);
    LinearLayout brand=new LinearLayout(this);brand.setOrientation(1);
    add(brand,txt("NEXUS",23,WHITE,true));add(brand,txt("PHOENIX  /  INTELLIGENCE",9,GOLD,true));
    add(brand,txt("POWERED BY VIN",8,MUTED,true));
    top.addView(brand,new LinearLayout.LayoutParams(0,-2,1));
    TextView bell=chip("◉  ALERTS",GOLD);top.addView(bell);bell.setOnClickListener(v->showInbox());
    TextView menu=chip("⋮",WHITE);LinearLayout.LayoutParams mp=new LinearLayout.LayoutParams(-2,-2);mp.setMargins(dp(7),0,0,0);top.addView(menu,mp);menu.setOnClickListener(v->showDrawer());
    content.addView(top);gap(content,16);
    TextView eyebrow=txt(which==0?"MARKET INTELLIGENCE     •     LIVE MONITOR":which==1?"ONEBRAIN     •     LEARNING INTELLIGENCE":which==2?"PREDICTION JOURNAL     •     VERIFIED OUTCOMES":"TELEGRAM     •     SMART DELIVERY",10,BLUE,true);add(content,eyebrow);gap(content,7);
    if(which==0)dashboard();else if(which==1)brainPage();else if(which==2)predictionsPage();else botPage();
    gap(content,8);
    TextView signature=txt("POWERED BY VIN   •   PHOENIX INTELLIGENCE",9,GOLD,true);
    signature.setGravity(Gravity.CENTER);
    signature.setLetterSpacing(0.12f);
    content.addView(signature,new LinearLayout.LayoutParams(-1,dp(28)));
    String[] names={"⌂\nHome","◈\nOneBrain","▤\nPredictions","◎\nBot"};
    for(int i=0;i<4;i++){final int k=i;TextView t=txt(names[i],11,i==which?GOLD:MUTED,true);t.setGravity(Gravity.CENTER);
      t.setPadding(dp(2),dp(8),dp(2),dp(5));t.setBackground(bg(i==which?Color.rgb(35,29,22):Color.rgb(7,12,23),i==which?GOLD:Color.rgb(25,38,56),13));
      LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,-2,1);lp.setMargins(dp(3),0,dp(3),0);nav.addView(t,lp);t.setOnClickListener(v->showPage(k));}
  }
  private void hero(){
    LinearLayout h=panel();h.setPadding(dp(17),dp(17),dp(17),dp(17));h.setBackground(new MarketDrawable());
    LinearLayout row=new LinearLayout(this);row.setGravity(Gravity.CENTER_VERTICAL);
    TextView title=txt("MARKET LIVE STATUS",13,WHITE,true);row.addView(title,new LinearLayout.LayoutParams(0,-2,1));row.addView(chip("●  FOREX WEEK",GREEN));add(h,row);
    gap(h,10);add(h,txt("EUR / USD  OTC",23,WHITE,true));gap(h,3);
    add(h,txt("DEMO MARKET FEED  ·  LIVE ENGINE MONITOR",10,MUTED,true));gap(h,12);
    LinearLayout line=new LinearLayout(this);line.setGravity(Gravity.CENTER_VERTICAL);
    heroV=txt("CHECKING FEED…",12,BLUE,true);line.addView(heroV,new LinearLayout.LayoutParams(0,-2,1));
    line.addView(chip("M15  •  M1",GOLD));add(h,line);content.addView(h);
  }
  private LinearLayout metric(String title,String value,int color){
    LinearLayout p=panel();add(p,txt(title,9,MUTED,true));gap(p,5);TextView v=txt(value,15,color,true);add(p,v);
    p.setMinimumHeight(dp(76));return p;
  }
  private void dashboard(){
    hero();
    LinearLayout r1=new LinearLayout(this);r1.setOrientation(0);
    LinearLayout a=metric("ONEBRAIN","SYNCING",BLUE),b=metric("SIGNAL ENGINE","SYNCING",BLUE);
    r1.addView(a,new LinearLayout.LayoutParams(0,-2,1));LinearLayout.LayoutParams rb=new LinearLayout.LayoutParams(0,-2,1);rb.setMargins(dp(7),0,0,0);r1.addView(b,rb);content.addView(r1);
    brainV=(TextView)a.getChildAt(2);signalsV=(TextView)b.getChildAt(2);
    LinearLayout r2=new LinearLayout(this);r2.setOrientation(0);
    LinearLayout c=metric("TELEGRAM BOT","SYNCING",BLUE),d=metric("MARKET FEED","SYNCING",BLUE);
    r2.addView(c,new LinearLayout.LayoutParams(0,-2,1));LinearLayout.LayoutParams rd=new LinearLayout.LayoutParams(0,-2,1);rd.setMargins(dp(7),0,0,0);r2.addView(d,rd);content.addView(r2);
    tgV=(TextView)c.getChildAt(2);feedV=(TextView)d.getChildAt(2);
    LinearLayout m=panel();add(m,txt("BRAIN PERFORMANCE",13,WHITE,true));gap(m,9);
    modelV=txt("Model status is being verified…",12,BLUE,true);add(m,modelV);
    trainingV=txt("Training status is being verified…",11,MUTED,false);gap(m,7);add(m,trainingV);content.addView(m);
    LinearLayout act=panel();add(act,txt("LIVE ACTIVITY",13,WHITE,true));gap(act,7);
    activityV=txt("Waiting for live backend events…",12,MUTED,false);add(act,activityV);
    updatedV=txt("Last refresh: —",10,MUTED,false);gap(act,9);add(act,updatedV);content.addView(act);
    LinearLayout perf=panel();add(perf,txt("VERIFIED PERFORMANCE SNAPSHOT",13,WHITE,true));gap(perf,6);
    TextView performanceV=txt("Loading recorded outcomes…",11,MUTED,false);add(perf,performanceV);
    content.addView(perf);loadPerformanceSnapshot(performanceV);
    LinearLayout msg=panel();add(msg,txt("IMPORTANT MESSAGES",13,WHITE,true));gap(msg,5);
    TextView preview=txt("Checking the latest verified learning report…",11,MUTED,false);importantPreviewV=preview;add(msg,preview);
    loadImportantMessagePreview(preview);
    TextView open=chip("OPEN MESSAGE CENTRE  →",GOLD);gap(msg,10);add(msg,open);open.setOnClickListener(v->showInbox());content.addView(msg);
  }
  private void loadPerformanceSnapshot(TextView target){
    if(token.isEmpty()){target.setText("Connect the private backend key to calculate performance from recorded outcomes.");return;}
    io.execute(()->{String summary;int tint=MUTED;
      try{
        JSONObject response=request("/api/predictions","GET",null);
        JSONArray items=response.optJSONArray("items");if(items==null)items=response.optJSONArray("predictions");
        int wins=0,losses=0,pending=0,ties=0,total=items==null?0:items.length();
        if(items!=null)for(int i=0;i<items.length();i++){
          JSONObject item=items.optJSONObject(i);if(item==null)continue;
          String outcome=item.optString("outcome",item.optString("result","PENDING")).toUpperCase();
          if(outcome.contains("WIN"))wins++;
          else if(outcome.contains("LOSS"))losses++;
          else if(outcome.contains("TIE")||outcome.contains("DRAW")||outcome.contains("REFUND"))ties++;
          else pending++;
        }
        int settled=wins+losses;String rate=settled==0?"—":String.format(java.util.Locale.US,"%.1f%%",(100.0*wins/settled));
        summary="RECORDED  "+total+"     •     SETTLED  "+settled+"\n"+
          "WINS  "+wins+"       LOSSES  "+losses+"       PENDING  "+pending+
          (ties>0?"       TIES  "+ties:"")+"\n\n"+
          "Observed win rate (wins ÷ wins + losses):  "+rate+
          "\nPending and tied outcomes are excluded. Historical results are not a forecast.";
        tint=settled==0?MUTED:BLUE;
      }catch(Exception e){summary="Performance data unavailable: "+e.getMessage();}
      final String value=summary;final int color=tint;
      runOnUiThread(()->{if(target.getParent()!=null){target.setText(value);target.setTextColor(color);}});
    });
  }
  private void brainPage(){
    LinearLayout p=panel();add(p,txt("ONEBRAIN",20,WHITE,true));gap(p,4);
    add(p,txt("Learning • techniques • combinations • performance",11,MUTED,false));gap(p,13);
    modelV=txt("Champion model: checking…",13,BLUE,true);add(p,modelV);gap(p,8);
    trainingV=txt("Candidate research: checking…",12,MUTED,false);add(p,trainingV);content.addView(p);
    LinearLayout q=panel();add(q,txt("RESEARCH & VALIDATION",13,WHITE,true));gap(q,7);
    add(q,txt("Candidates are not treated as improvements until unseen-data validation supports them. This report is read-only and never starts training or promotes a model.",11,MUTED,false));content.addView(q);
    LinearLayout validation=panel();add(validation,txt("LATEST VALIDATION REPORT",13,WHITE,true));gap(validation,8);
    TextView report=txt("Loading canonical learning report…",11,MUTED,false);add(validation,report);content.addView(validation);
    loadBrainReport(report);
    LinearLayout z=panel();add(z,txt("LIVE LEARNING ACTIVITY",13,WHITE,true));gap(z,7);
    activityV=txt("Waiting for canonical learning-worker status…",12,MUTED,false);add(z,activityV);content.addView(z);
    TextView refresh=chip("REFRESH BRAIN STATUS",BLUE);add(content,refresh);refresh.setOnClickListener(v->{refreshLive();loadBrainReport(report);});
  }
  private void loadImportantMessagePreview(TextView target){
    if(token.isEmpty()){target.setText("Connect your secure backend key to receive verified learning updates.");return;}
    io.execute(()->{String preview;
      try{
        JSONObject report=request("/api/learning/report","GET",null);
        if(!report.optBoolean("available",false)){
          preview=report.optString("detail","No completed learning report is available yet.");
        }else{
          String status=report.optString("status","REVIEW").toUpperCase();
          String detail=report.optString("detail","A new learning report is available.");
          JSONObject test=report.optJSONObject("forced_direction_test");
          StringBuilder b=new StringBuilder(status).append("\n").append(detail);
          if(test!=null){
            b.append("\n\nLocked test: ").append(test.optInt("wins")).append(" wins / ")
              .append(test.optInt("losses")).append(" losses");
            if(test.has("accuracy_pct_excluding_ties"))
              b.append(" • ").append(test.opt("accuracy_pct_excluding_ties")).append("% observed accuracy");
          }
          preview=b.toString();
        }
        String fingerprint=preview;
        if(!lastLearningFingerprint.isEmpty()&&!lastLearningFingerprint.equals(fingerprint))
          notifyStatus("NEXUS learning report updated",preview.length()>120?preview.substring(0,120):preview);
        lastLearningFingerprint=fingerprint;
      }catch(Exception e){preview="Latest learning report unavailable: "+e.getMessage();}
      final String value=preview;
      runOnUiThread(()->{if(target.getParent()!=null)target.setText(value);});
    });
  }
  private void loadBrainReport(TextView target){
    if(token.isEmpty()){target.setText("Connect the private backend key to load the verified learning report.");return;}
    target.setText("Requesting read-only validation report…");
    io.execute(()->{String value;int color=MUTED;
      try{
        JSONObject report=request("/api/learning/report","GET",null);
        if(!report.optBoolean("available",false)){
          value=report.optString("detail","No completed learning report is available yet.");
        }else{
          StringBuilder b=new StringBuilder();
          b.append("STATUS  ").append(report.optString("status","REVIEW").toUpperCase()).append("\n\n");
          b.append(report.optString("detail","")).append("\n");
          JSONObject test=report.optJSONObject("forced_direction_test");
          if(test!=null){
            b.append("\nLOCKED / UNSEEN TEST\n");
            b.append("Wins  ").append(test.optInt("wins")).append("     Losses  ").append(test.optInt("losses")).append("\n");
            b.append("Accuracy  ").append(test.has("accuracy_pct_excluding_ties")?test.opt("accuracy_pct_excluding_ties"):"—").append("%");
            if(test.has("signals"))b.append("     Signals  ").append(test.opt("signals"));
            b.append("\n");
          }
          JSONObject sides=report.optJSONObject("qualified_side_validation");
          if(sides!=null)b.append("\nDIRECTION QUALIFICATION\n").append(sides.toString(2));
          b.append("\n\nResearch evidence only; past validation does not guarantee future results.");
          value=b.toString();color=BLUE;
        }
      }catch(Exception e){value="Verified learning report unavailable: "+e.getMessage();}
      final String result=value;final int tint=color;
      runOnUiThread(()->{if(target.getParent()!=null){target.setText(result);target.setTextColor(tint);}});
    });
  }
  private void predictionsPage(){
    LinearLayout head=panel();add(head,txt("PREDICTION JOURNAL",17,WHITE,true));gap(head,4);
    add(head,txt("Canonical forecast history • outcomes are shown only when returned by the backend. Pending forecasts are never counted as wins.",11,MUTED,false));
    gap(head,10);TextView count=txt("SYNCING HISTORY…",10,BLUE,true);add(head,count);content.addView(head);
    LinearLayout rows=new LinearLayout(this);rows.setOrientation(1);content.addView(rows,new LinearLayout.LayoutParams(-1,-2));
    if(token.isEmpty()){count.setText("ACCESS KEY REQUIRED");add(rows,txt("Connect your private backend key in System Settings to view verified history.",12,MUTED,false));return;}
    io.execute(()->{try{
      JSONObject j=request("/api/predictions","GET",null);JSONArray arr=j.optJSONArray("items");
      if(arr==null)arr=j.optJSONArray("predictions");
      final JSONArray data=arr;
      runOnUiThread(()->{
        rows.removeAllViews();
        int total=data==null?0:data.length();
        count.setText(total+" RECORDED FORECAST"+(total==1?"":"S"));
        if(total==0){LinearLayout empty=panel();add(empty,txt("NO HISTORY YET",13,WHITE,true));gap(empty,5);
          add(empty,txt("New forecasts will appear here after the canonical prediction service records them.",11,MUTED,false));rows.addView(empty);return;}
        for(int i=0;i<total;i++)try{rows.addView(predictionCard(data.getJSONObject(i),i+1));}
          catch(JSONException ignored){}
      });
    }catch(Exception e){runOnUiThread(()->{count.setText("HISTORY UNAVAILABLE");rows.removeAllViews();
      LinearLayout error=panel();add(error,txt("Could not load verified prediction history.",13,RED,true));gap(error,5);
      add(error,txt(e.getMessage()==null?"Check your connection and access key.":e.getMessage(),11,MUTED,false));rows.addView(error);});}});
  }
  private LinearLayout predictionCard(JSONObject x,int index){
    LinearLayout card=panel();card.setPadding(dp(14),dp(13),dp(14),dp(13));
    String symbol=x.optString("symbol",x.optString("asset","—")).toUpperCase();
    String direction=x.optString("direction",x.optString("signal","WAIT")).toUpperCase();
    String outcome=x.optString("outcome",x.optString("result","PENDING")).toUpperCase();
    int side=direction.contains("BUY")||direction.contains("CALL")?GREEN:
      direction.contains("SELL")||direction.contains("PUT")?RED:BLUE;
    int result=outcome.contains("WIN")?GREEN:outcome.contains("LOSS")?RED:MUTED;
    LinearLayout top=new LinearLayout(this);top.setGravity(Gravity.CENTER_VERTICAL);
    top.addView(txt(String.format(java.util.Locale.US,"%02d",index),10,MUTED,true));
    TextView asset=txt("  "+symbol,14,WHITE,true);top.addView(asset,new LinearLayout.LayoutParams(0,-2,1));
    TextView dir=chip(direction,side);top.addView(dir);add(card,top);gap(card,9);
    LinearLayout bottom=new LinearLayout(this);bottom.setGravity(Gravity.CENTER_VERTICAL);
    bottom.addView(txt("OUTCOME",9,MUTED,true),new LinearLayout.LayoutParams(0,-2,1));
    bottom.addView(chip(outcome,result));add(card,bottom);
    String when=x.optString("created_at",x.optString("timestamp",""));
    String timeframe=x.optString("timeframe",x.optString("expiry",""));
    String confidence=x.optString("confidence_pct",x.optString("confidence",""));
    String meta=(timeframe.isEmpty()?"":timeframe+"  •  ")+(confidence.isEmpty()?"":"Confidence "+confidence+"  •  ")+when;
    if(!meta.isEmpty()){gap(card,7);add(card,txt(meta,10,MUTED,false));}
    return card;
  }
  private void botPage(){
    LinearLayout p=panel();add(p,txt("TELEGRAM SMART DELIVERY",17,WHITE,true));gap(p,5);
    add(p,txt("Control Telegram signal delivery independently. OneBrain monitoring, historical research, learning and journaling continue when Telegram is OFF.",11,MUTED,false));gap(p,12);
    botV=txt("Telegram status: checking…",13,BLUE,true);add(p,botV);content.addView(p);
    LinearLayout q=panel();add(q,txt("TELEGRAM SIGNALS",13,WHITE,true));gap(q,7);
    deliverySwitch=new Switch(this);deliverySwitch.setText("TELEGRAM SIGNALS ON / OFF");deliverySwitch.setTextColor(WHITE);
    deliverySwitch.setTextSize(13);deliverySwitch.setPadding(0,dp(8),0,dp(8));deliverySwitch.setEnabled(false);
    q.addView(deliverySwitch,new LinearLayout.LayoutParams(-1,-2));
    deliverySwitch.setOnCheckedChangeListener((button,checked)->{if(!updatingDeliverySwitch)setTelegramDelivery(checked);});
    add(q,txt("OFF pauses Telegram signal messages only. It does not stop OneBrain, the learning worker, market monitoring or the prediction journal.",10,MUTED,false));
    content.addView(q);
    TextView refresh=chip("REFRESH BOT STATUS",BLUE);add(content,refresh);refresh.setOnClickListener(v->refreshLive());
  }
  private void setTelegramDelivery(boolean enabled){
    if(token.isEmpty())return;
    deliverySwitch.setEnabled(false);
    io.execute(()->{
      try{
        JSONObject body=new JSONObject();body.put("enabled",enabled);
        JSONObject result=request("/api/telegram/notifications","POST",body);
        runOnUiThread(()->{if(deliverySwitch!=null){updatingDeliverySwitch=true;deliverySwitch.setChecked(result.optBoolean("predictions_enabled",enabled));updatingDeliverySwitch=false;deliverySwitch.setEnabled(true);}
          Toast.makeText(this,result.optString("message","Telegram delivery preference updated."),Toast.LENGTH_LONG).show();refreshLive();});
      }catch(Exception e){runOnUiThread(()->{if(deliverySwitch!=null){updatingDeliverySwitch=true;deliverySwitch.setChecked(!enabled);updatingDeliverySwitch=false;deliverySwitch.setEnabled(true);}
        Toast.makeText(this,"Telegram setting was not changed: "+e.getMessage(),Toast.LENGTH_LONG).show();});}
    });
  }
  private void showInbox(){
    if(token.isEmpty()){
      new AlertDialog.Builder(this).setTitle("IMPORTANT MESSAGES").setMessage("Connect your private PHOENIX access key to load verified learning reports.").setPositiveButton("OK",null).show();return;
    }
    io.execute(()->{
      String message;
      try{
        JSONObject report=request("/api/learning/report","GET",null);
        if(!report.optBoolean("available",false)) message=report.optString("detail","No completed learning report is available yet.");
        else{
          JSONObject forced=report.optJSONObject("forced_direction_test");
          JSONObject sides=report.optJSONObject("qualified_side_validation");
          StringBuilder out=new StringBuilder();
          out.append("LATEST VALIDATION  •  ").append(report.optString("status","REVIEW")).append("\n\n");
          out.append(report.optString("detail","")).append("\n\n");
          if(forced!=null){
            out.append("UNSEEN-DATA TEST\n");
            out.append("Wins: ").append(forced.optInt("wins")).append("   Losses: ").append(forced.optInt("losses")).append("\n");
            out.append("Accuracy: ").append(forced.has("accuracy_pct_excluding_ties")?forced.opt("accuracy_pct_excluding_ties"):"—").append("%\n");
          }
          if(sides!=null) out.append("\nSIDE VALIDATION\n").append(sides.toString());
          out.append("\n\nCandidate review only — not a promise of future performance.");
          message=out.toString();
        }
      }catch(Exception e){message="Verified learning report unavailable: "+e.getMessage();}
      final String result=message;
      runOnUiThread(()->new AlertDialog.Builder(this).setTitle("IMPORTANT MESSAGES  /  VERIFIED LEARNING").setMessage(result).setPositiveButton("CLOSE",null).show());
    });
  }
  private void showDrawer(){
    final String[] opts={"LIVE ACTIVITY","SYSTEM SETTINGS","SECURITY / ACCESS KEY","REFRESH STATUS","IMPORTANT MESSAGES"};
    new AlertDialog.Builder(this).setTitle("NEXUS CONTROL CENTRE").setItems(opts,(d,w)->{
      if(w==0)showLiveActivity();else if(w==1)showSettings();else if(w==2)promptToken();else if(w==3)refreshLive();else showInbox();
    }).show();
  }
  private void showLiveActivity(){
    String s=activityV==null?"No live activity loaded.":activityV.getText().toString();
    new AlertDialog.Builder(this).setTitle("LIVE SYSTEM ACTIVITY").setMessage(s).setPositiveButton("CLOSE",null).show();
  }
  private void showSettings(){
    new AlertDialog.Builder(this).setTitle("SYSTEM SETTINGS")
      .setMessage("Backend: "+API+"\n\nEnvironment: Development / demo monitoring\nAccess: Encrypted bearer key protected by Android Keystore\nTrading: No real-money execution controls\n\nNEXUS monitors the canonical brain; it does not alter model training.")
      .setPositiveButton("CLOSE",null).setNeutralButton("CHANGE KEY",(d,w)->promptToken()).show();
  }
  private JSONObject request(String path,String method,JSONObject body)throws Exception{
    HttpURLConnection c=(HttpURLConnection)new URL(API+path).openConnection();
    c.setRequestMethod(method);c.setConnectTimeout(8000);c.setReadTimeout(12000);
    c.setUseCaches(false);c.setRequestProperty("Connection","close");
    c.setRequestProperty("Authorization","Bearer "+token);c.setRequestProperty("Accept","application/json");
    try{
      if(body!=null){c.setDoOutput(true);c.setRequestProperty("Content-Type","application/json; charset=utf-8");
        try(OutputStream o=c.getOutputStream()){o.write(body.toString().getBytes(StandardCharsets.UTF_8));}}
      int code=c.getResponseCode();InputStream in=(code>=200&&code<300)?c.getInputStream():c.getErrorStream();
      if(in==null)throw new Exception("Backend returned HTTP "+code+" without a response body.");
      ByteArrayOutputStream out=new ByteArrayOutputStream();byte[] buf=new byte[4096];int n;
      try(InputStream stream=in){while((n=stream.read(buf))>0)out.write(buf,0,n);}
      String raw=out.toString("UTF-8");JSONObject j;
      try{j=new JSONObject(raw);}catch(JSONException parse){
        String excerpt=raw.length()>240?raw.substring(0,240):raw;
        throw new Exception("Backend response was not valid JSON (HTTP "+code+"): "+excerpt);
      }
      if(code<200||code>=300)throw new Exception(j.optString("detail",j.optString("message","HTTP "+code)));
      return j;
    }finally{c.disconnect();}
  }
  private String field(JSONObject o,String k){if(o==null)return "UNAVAILABLE";Object v=o.opt(k);return v==null||v==JSONObject.NULL?"UNKNOWN":String.valueOf(v);}
  private void startPolling(){
    if(token.isEmpty())return;
    if(poller!=null)handler.removeCallbacks(poller);
    poller=()->{if(!isFinishing()&&!isDestroyed()){
      refreshLive();
      long now=android.os.SystemClock.uptimeMillis();
      if(page==0&&importantPreviewV!=null&&now-lastLearningCheck>=60000L){
        lastLearningCheck=now;loadImportantMessagePreview(importantPreviewV);
      }
      handler.postDelayed(poller,10000);
    }};
    handler.post(poller);
  }
  @Override protected void onPause(){
    if(poller!=null)handler.removeCallbacks(poller);
    super.onPause();
  }
  @Override protected void onResume(){
    super.onResume();
    if(!token.isEmpty())startPolling();
  }
  private void notifyStatus(String title,String message){
    try{String channel="nexus_system_alerts";NotificationManager nm=(NotificationManager)getSystemService(NOTIFICATION_SERVICE);
      if(Build.VERSION.SDK_INT>=26)nm.createNotificationChannel(new NotificationChannel(channel,"NEXUS system alerts",NotificationManager.IMPORTANCE_DEFAULT));
      Notification.Builder b=Build.VERSION.SDK_INT>=26?new Notification.Builder(this,channel):new Notification.Builder(this);
      b.setSmallIcon(android.R.drawable.ic_dialog_info).setContentTitle(title).setContentText(message).setAutoCancel(true);
      nm.notify((int)System.currentTimeMillis(),b.build());
    }catch(Exception ignored){}
  }
  private void refreshLive(){
    if(token.isEmpty()||busy)return;busy=true;
    io.execute(()->{try{JSONObject s=request("/api/status","GET",null);JSONObject n=request("/api/telegram/notifications","GET",null);
      JSONObject f=s.optJSONObject("feed"),sig=s.optJSONObject("signals"),tr=s.optJSONObject("training"),tg=s.optJSONObject("telegram"),model=s.optJSONObject("model");
      String fs=field(f,"status"),ss=field(sig,"status"),ts=field(tr,"status"),tgs=field(tg,"status"),ms=field(model,"status");
      String detail=field(s,"activity");
      if(!lastFeed.isEmpty()&&!lastFeed.equals(fs)&&!fs.equals("CONNECTED"))notifyStatus("NEXUS market feed alert",fs+" — "+field(f,"detail"));
      if(!lastTraining.isEmpty()&&!lastTraining.equals(ts))notifyStatus("NEXUS learning update","Training status: "+ts);
      lastFeed=fs;lastTraining=ts;
      final boolean enabled=n.optBoolean("predictions_enabled",false);
      runOnUiThread(()->{
        if(feedV!=null)feedV.setText(fs);if(heroV!=null)heroV.setText(fs+"  •  DEMO FEED");if(brainV!=null)brainV.setText(ts);if(signalsV!=null)signalsV.setText(ss);if(tgV!=null)tgV.setText(tgs);
        if(modelV!=null)modelV.setText("Champion model: "+ms+"\n"+field(model,"detail"));
        if(trainingV!=null)trainingV.setText("Training: "+ts+"\n"+field(tr,"detail"));
        if(botV!=null)botV.setText("Telegram: "+tgs+"\nSignal delivery: "+(enabled?"ON":"OFF")+"\n"+field(tg,"detail"));
        if(deliverySwitch!=null){updatingDeliverySwitch=true;deliverySwitch.setChecked(enabled);deliverySwitch.setEnabled(true);updatingDeliverySwitch=false;}
        if(activityV!=null)activityV.setText("Feed: "+fs+"\nSignals: "+ss+"\nLearning: "+ts+"\nTelegram: "+tgs+"\n"+detail);
        if(updatedV!=null)updatedV.setText("Last verified refresh: "+java.text.DateFormat.getTimeInstance().format(new java.util.Date()));
        busy=false;
      });
    }catch(Exception e){runOnUiThread(()->{String err="Live backend status unavailable: "+e.getMessage();
      if(activityV!=null)activityV.setText(err);if(modelV!=null)modelV.setText("STATUS UNAVAILABLE");if(updatedV!=null)updatedV.setText("Refresh failed — no live status assumed.");busy=false;});}});
  }
  @Override protected void onDestroy(){handler.removeCallbacksAndMessages(null);io.shutdownNow();super.onDestroy();}
}
