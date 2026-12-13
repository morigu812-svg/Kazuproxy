"use strict";
const $=s=>document.querySelector(s), status=$("#status"), screen=$("#screen"), urlInput=$("#url");
const api=window.KAZUPROXY_API_URL||"", tokenKey="kazuproxy.session.v1";
let busy=false, token="", active=false, stream="", seq=0, frameController=null, pendingScroll=0, scrollTimer=0;
let renderedUrl="", lastStatus="";
try{token=sessionStorage.getItem(tokenKey)||"";}catch{}
function remember(value){token=value;try{if(value)sessionStorage.setItem(tokenKey,value);else sessionStorage.removeItem(tokenKey);}catch{}}
function showBrowser(){$("#login").hidden=true;$("#browser").hidden=false;}
function stopFrames(){if(frameController)frameController.abort();frameController=null;}
function reset(){
 stopFrames();remember("");active=false;stream="";seq=0;pendingScroll=0;
 clearTimeout(scrollTimer);scrollTimer=0;renderedUrl="";
 screen.removeAttribute("src");screen.hidden=true;urlInput.value="";
 $("#browser").hidden=true;$("#login").hidden=false;
}
async function call(path,data,outerSignal){
 if(!api)throw Error("Oracle接続先が未設定です。");
 const sentToken=token, headers={"Content-Type":"application/json","X-Browser-Request":"1"};
 if(sentToken)headers.Authorization="Bearer "+sentToken;
 const controller=new AbortController(), abort=()=>controller.abort();
 if(outerSignal){if(outerSignal.aborted)abort();else outerSignal.addEventListener("abort",abort,{once:true});}
 const timer=setTimeout(abort,path==="/frame"?15000:40000);
 try{
  const r=await fetch(api+"/api"+path,{method:"POST",credentials:"omit",cache:"no-store",
   redirect:"error",referrerPolicy:"no-referrer",headers,body:JSON.stringify(data),signal:controller.signal});
  const d=await r.json();
  if(r.status===401&&path!=="/login"&&token===sentToken)reset();
  if(!r.ok||d.error)throw Error(d.error||"通信エラー");
  return d;
 }catch(e){
  if(outerSignal?.aborted)throw e;
  if(e.name==="AbortError")throw Error("Oracleの応答がタイムアウトしました。");
  if(e instanceof TypeError)throw Error("Oracleに接続できません。");
  throw e;
 }finally{clearTimeout(timer);outerSignal?.removeEventListener("abort",abort);}
}
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
function paintFrame(d){
 if(!d.image||typeof d.seq!=="number")return;
 if(d.stream===stream&&d.seq<=seq)return;
 stream=d.stream;seq=d.seq;
 screen.src="data:image/jpeg;base64,"+d.image;screen.hidden=false;
 if(d.url&&d.url!==renderedUrl){
  renderedUrl=d.url;
  if(!busy&&document.activeElement!==urlInput)urlInput.value=d.url==="about:blank"?"":d.url;
 }
}
function startFrames(){
 if(!active||!token||document.hidden||frameController)return;
 const controller=new AbortController();frameController=controller;
 (async()=>{
  let retry=400;
  while(!controller.signal.aborted&&active&&token){
   try{
    const d=await call("/frame",{stream,after:seq},controller.signal);
    if(controller.signal.aborted)break;
    if(d.inactive){active=false;stream="";seq=0;screen.removeAttribute("src");screen.hidden=true;status.textContent="URLを開き直してください。";break;}
    paintFrame(d);retry=400;
    if(!busy&&status.textContent==="画面の接続を再試行中…")status.textContent=lastStatus;
    await pause(90);
   }catch(e){
    if(controller.signal.aborted||!token)break;
    if(!busy)status.textContent="画面の接続を再試行中…";
    await pause(retry);retry=Math.min(3000,retry*2);
   }
  }
 })().finally(()=>{if(frameController===controller)frameController=null;});
}
function activate(nextStream){
 if(nextStream&&stream&&nextStream!==stream){stopFrames();stream="";seq=0;screen.removeAttribute("src");screen.hidden=true;}
 active=true;startFrames();
}
async function action(data){
 if(busy||!token)return;
 if(data.action!=="scroll")pendingScroll=0;
 busy=true;status.textContent=data.action==="scroll"?lastStatus:"読み込み中…";
 try{
  const d=await call("/action",data);
  if(d.url){renderedUrl=d.url;urlInput.value=d.url==="about:blank"?"":d.url;}
  lastStatus=d.warning||d.title||"";status.textContent=lastStatus;activate(d.stream);
 }catch(e){status.textContent=e.message;}finally{busy=false;}
}
$("#login").addEventListener("submit",async e=>{
 e.preventDefault();if(busy||!api)return;busy=true;
 const input=$("#password");
 try{const d=await call("/login",{password:input.value});remember(d.session);showBrowser();status.textContent="URLを入力してください。";}
 catch(e){status.textContent=e.message;}finally{input.value="";busy=false;}
});
$("#address").addEventListener("submit",e=>{e.preventDefault();action({action:"navigate",url:urlInput.value});});
document.querySelectorAll("[data-action]").forEach(b=>b.onclick=()=>action({action:b.dataset.action}));
function enqueueScroll(delta){
 if(!active||!Number.isFinite(delta))return;
 pendingScroll=Math.max(-1400,Math.min(1400,pendingScroll+delta));
 if(!scrollTimer)scrollTimer=setTimeout(flushScroll,90);
}
async function flushScroll(){
 scrollTimer=0;
 if(!active||!pendingScroll)return;
 if(busy){scrollTimer=setTimeout(flushScroll,90);return;}
 const delta=pendingScroll;pendingScroll=0;
 await action({action:"scroll",delta});
 if(pendingScroll&&!scrollTimer)scrollTimer=setTimeout(flushScroll,90);
}
document.querySelectorAll("[data-delta]").forEach(b=>b.onclick=()=>enqueueScroll(Number(b.dataset.delta)));
screen.addEventListener("wheel",e=>{e.preventDefault();enqueueScroll(e.deltaY*(e.deltaMode===1?16:e.deltaMode===2?700:1));},{passive:false});
let touch=null, suppressClickUntil=0;
screen.addEventListener("pointerdown",e=>{if(e.pointerType==="touch"){touch={id:e.pointerId,y:e.clientY,start:e.clientY,drag:false};screen.setPointerCapture(e.pointerId);}});
screen.addEventListener("pointermove",e=>{
 if(!touch||e.pointerId!==touch.id)return;
 if(Math.abs(e.clientY-touch.start)>8)touch.drag=true;
 if(touch.drag){enqueueScroll((touch.y-e.clientY)*700/Math.max(1,screen.clientHeight));suppressClickUntil=Date.now()+400;}
 touch.y=e.clientY;
});
function endTouch(e){if(touch&&e.pointerId===touch.id){if(touch.drag)suppressClickUntil=Date.now()+400;touch=null;}}
screen.addEventListener("pointerup",endTouch);screen.addEventListener("pointercancel",endTouch);
screen.onclick=e=>{if(Date.now()<suppressClickUntil)return;const r=screen.getBoundingClientRect();action({action:"click",x:Math.floor((e.clientX-r.left)*1100/r.width),y:Math.floor((e.clientY-r.top)*700/r.height)});};
$("#logout").onclick=async()=>{
 if(busy)return;busy=true;
 try{await call("/logout",{});reset();status.textContent="終了しました。";}
 catch(e){status.textContent=e.message;}finally{busy=false;}
};
document.addEventListener("visibilitychange",()=>{if(document.hidden)stopFrames();else startFrames();});
async function start(){
 if(!api){reset();status.textContent="Oracle接続先が未設定です。管理者に連絡してください。";return;}
 $("#login button").disabled=false;if(!token)return;
 busy=true;status.textContent="セッションを確認中…";
 try{const d=await call("/session",{});showBrowser();status.textContent="URLを入力してください。";if(d.active)activate();}
 catch(e){status.textContent=e.message;}finally{busy=false;}
}
start();
