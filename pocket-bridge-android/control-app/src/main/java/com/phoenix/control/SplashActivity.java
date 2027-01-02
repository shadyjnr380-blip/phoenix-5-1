package com.phoenix.control;
import android.app.Activity;
import android.content.Intent;
import android.graphics.*;
import android.os.*;
import android.view.View;

/** Premium five-second bull-versus-bear startup sequence. */
public final class SplashActivity extends Activity {
 private final Handler handler=new Handler(Looper.getMainLooper());
 private final Runnable launch=()->{if(!isFinishing()){startActivity(new Intent(this,MainActivity.class));finish();overridePendingTransition(android.R.anim.fade_in,android.R.anim.fade_out);}};
 private long start;
 @Override public void onCreate(Bundle b){super.onCreate(b);getWindow().setStatusBarColor(Color.rgb(3,7,17));getWindow().setNavigationBarColor(Color.rgb(3,7,17));start=System.currentTimeMillis();setContentView(new Intro());handler.postDelayed(launch,5000);}
 @Override protected void onDestroy(){handler.removeCallbacks(launch);super.onDestroy();}
 private final class Intro extends View {
  final Paint p=new Paint(3);final int green=0xff20ed70,red=0xffff354b,gold=0xffffc044,white=0xfff2f6ff,blue=0xff20a7ff;
  Intro(){super(SplashActivity.this);setLayerType(View.LAYER_TYPE_SOFTWARE,null);}
  void color(Canvas c,int v,Paint.Style style,float sw){p.setColor(v);p.setStyle(style);p.setStrokeWidth(sw);p.setShader(null);p.setMaskFilter(null);}
  @Override protected void onDraw(Canvas c){super.onDraw(c);float w=getWidth(),h=getHeight(),s=Math.min(w,h),t=Math.min(1f,(System.currentTimeMillis()-start)/5000f),cy=h*.37f,r=s*.17f;
   c.drawColor(0xff030817);p.setShader(new LinearGradient(0,0,w,h,new int[]{0xff07152b,0xff080d1d,0xff030817},null,Shader.TileMode.CLAMP));c.drawRect(0,0,w,h,p);p.setShader(null);
   p.setShader(new RadialGradient(w*.5f,cy,s*.47f,new int[]{0x502080d0,Color.TRANSPARENT},null,Shader.TileMode.CLAMP));c.drawCircle(w*.5f,cy,s*.47f,p);p.setShader(null);
   for(int i=0;i<9;i++){float x=w*(.045f+i*.043f),y=h*(.2f-i*.012f),rx=w*(.955f-i*.043f),ry=h*(.2f+i*.012f);color(c,green,Paint.Style.STROKE,s*.004f);c.drawLine(x,y-s*.05f,x,y+s*.05f,p);c.drawLine(rx,ry-s*.05f,rx,ry+s*.05f,p);color(c,green,Paint.Style.FILL,0);c.drawRect(x-s*.009f,y-s*.025f,x+s*.009f,y+s*.025f,p);color(c,red,Paint.Style.FILL,0);c.drawRect(rx-s*.009f,ry-s*.025f,rx+s*.009f,ry+s*.025f,p);}
   p.setMaskFilter(new BlurMaskFilter(s*.03f,BlurMaskFilter.Blur.NORMAL));color(c,0x7020ed70,Paint.Style.FILL,0);c.drawCircle(w*.25f,cy,r,p);color(c,0x70ff354b,Paint.Style.FILL,0);c.drawCircle(w*.75f,cy,r,p);p.setMaskFilter(null);
   Path bull=new Path();bull.moveTo(w*.09f,cy+r*.55f);bull.cubicTo(w*.06f,cy-r*.65f,w*.29f,cy-r*.85f,w*.4f,cy-r*.12f);bull.lineTo(w*.37f,cy+r*.42f);bull.cubicTo(w*.3f,cy+r*1.02f,w*.14f,cy+r*.98f,w*.09f,cy+r*.55f);bull.close();color(c,green,Paint.Style.FILL,0);c.drawPath(bull,p);
   Path bear=new Path();bear.moveTo(w*.91f,cy+r*.55f);bear.cubicTo(w*.94f,cy-r*.65f,w*.71f,cy-r*.85f,w*.6f,cy-r*.12f);bear.lineTo(w*.63f,cy+r*.42f);bear.cubicTo(w*.7f,cy+r*1.02f,w*.86f,cy+r*.98f,w*.91f,cy+r*.55f);bear.close();color(c,red,Paint.Style.FILL,0);c.drawPath(bear,p);
   Path horns=new Path();horns.moveTo(w*.16f,cy-r*.4f);horns.quadTo(w*.035f,cy-r*1.2f,w*.27f,cy-r*.62f);horns.moveTo(w*.32f,cy-r*.4f);horns.quadTo(w*.47f,cy-r*1.2f,w*.36f,cy-r*.2f);color(c,gold,Paint.Style.STROKE,s*.012f);c.drawPath(horns,p);
   Path bolt=new Path();bolt.moveTo(w*.52f,cy-r*.65f);bolt.lineTo(w*.46f,cy+r*.05f);bolt.lineTo(w*.52f,cy+r*.02f);bolt.lineTo(w*.47f,cy+r*.72f);bolt.lineTo(w*.58f,cy-r*.04f);bolt.lineTo(w*.52f,cy+r*.01f);bolt.close();color(c,gold,Paint.Style.FILL,0);c.drawPath(bolt,p);
   float a=(float)(.5+.5*Math.sin(t*15));Path phoenix=new Path();phoenix.moveTo(w*.5f,cy-r*.5f);phoenix.cubicTo(w*.37f,cy-r*1.6f,w*.26f,cy-r*1.2f,w*.19f,cy-r*1.8f);phoenix.cubicTo(w*.34f,cy-r*1.65f,w*.42f,cy-r*.95f,w*.5f,cy-r*.5f);phoenix.cubicTo(w*.58f,cy-r*.95f,w*.66f,cy-r*1.65f,w*.81f,cy-r*1.8f);phoenix.cubicTo(w*.74f,cy-r*1.2f,w*.63f,cy-r*1.6f,w*.5f,cy-r*.5f);color(c,gold,Paint.Style.STROKE,s*.008f);c.drawPath(phoenix,p);
   int alpha=(int)(255*Math.max(0,Math.min(1,(t-.22f)*3f)));color(c,(alpha<<24)|0x00f3f6ff,Paint.Style.FILL,0);p.setTypeface(Typeface.create("sans-serif-black",1));p.setTextAlign(Paint.Align.CENTER);p.setTextSize(s*.075f);c.drawText("PHOENIX",w*.5f,h*.59f,p);p.setTextSize(s*.041f);c.drawText("INTELLIGENCE",w*.5f,h*.635f,p);color(c,gold,Paint.Style.FILL,0);p.setTextSize(s*.057f);c.drawText("3.0 PRO",w*.5f,h*.69f,p);color(c,white,Paint.Style.FILL,0);p.setTextSize(s*.025f);p.setTypeface(Typeface.DEFAULT_BOLD);c.drawText("POWERED BY VIN",w*.5f,h*.735f,p);
   color(c,blue,Paint.Style.STROKE,s*.006f);c.drawRoundRect(w*.16f,h*.84f,w*.84f,h*.858f,s*.01f,s*.01f,p);color(c,blue,Paint.Style.FILL,0);c.drawRoundRect(w*.16f,h*.84f,w*(.16f+.68f*t),h*.858f,s*.01f,s*.01f,p);color(c,white,Paint.Style.FILL,0);p.setTextSize(s*.025f);c.drawText("INITIALIZING INTELLIGENCE…",w*.5f,h*.90f,p);color(c,gold,Paint.Style.STROKE,s*.002f);c.drawCircle(w*.5f,cy,s*(.205f+a*.01f),p);postInvalidateDelayed(32);
  }
 }
}