"use strict";
const $=s=>document.querySelector(s), status=$("#status"), screen=$("#screen"), urlInput=$("#url");
const api=window.KAZUPROXY_API_URL||"", tokenKey="kazuproxy.session.v1";
let busy=false, token="", active=false, stream="", seq=0, frameController=null, pendingScroll=0, scrollTimer=0;
let renderedUrl="", lastStatus="";
try{token=sessionStorage.getItem(tokenKey)||"";}catch{}
function remember(value){token=value;try{if(value)sessionStorage.setItem(tokenKey,value);else sessionStorage.removeItem(tokenKey);}catch{}}
function stopFrames(){if(frameController)frameController.abort();frameController=null;}
function reset(){
 closeMovie();$("#words").value="";$("#editor").hidden=true;$("#keyboard").setAttribute("aria-expanded","false");
 stopFrames();remember("");active=false;stream="";seq=0;pendingScroll=0;
 clearTimeout(scrollTimer);scrollTimer=0;renderedUrl="";
 screen.removeAttribute("src");screen.hidden=true;urlInput.value="";
 lastStatus="";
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
 if(!$("#player").hidden||!active||!token||document.hidden||frameController)return;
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
 if(busy||(!token&&data.action!=="navigate"))return;
 if(data.action!=="scroll")pendingScroll=0;
 busy=true;status.textContent=data.action==="scroll"?lastStatus:"読み込み中…";
 try{
  if(!token){
   const guest=await call("/login",{url:data.url});
   remember(guest.session);
  }
  const d=await call("/action",data);
  if(data.action==="text" && $("#words").value===data.text)$("#words").value="";
  if(d.url){renderedUrl=d.url;urlInput.value=d.url==="about:blank"?"":d.url;}
  lastStatus=d.warning||d.title||"";status.textContent=lastStatus;activate(d.stream);
 }catch(e){status.textContent=e.message;}finally{busy=false;}
}
const video=$("#player video");
function closeMovie(){
 video.pause();video.removeAttribute("src");video.load();
 $("#player").hidden=true;$("section").hidden=false;
}
$("#movie").onclick=()=>{
 let url;
 try{url=new URL(urlInput.value);}catch{}
 if(!url||url.protocol!=="https:"||url.username||url.password){
  status.textContent="上のアドレス欄にHTTPSの動画ファイルURLを入力してください。";return;
 }
 if(!confirm(url.hostname+" にこの端末から直接接続して動画を再生しますか？"))return;
 $("#player").hidden=false;$("section").hidden=true;
 stopFrames();video.src=url.href;
 video.play().catch(()=>{if(!$("#player").hidden)status.textContent="再生ボタンを押すか、対応する動画ファイルのURLを確認してください。";});
};
video.onerror=()=>{if(!$("#player").hidden)status.textContent="動画ファイルを直接開けません。通常のWebページは「開く」を使ってください。";};
$("#closeMovie").onclick=()=>{closeMovie();startFrames();};
$("#keyboard").onclick=()=>{
 const panel=$("#editor");panel.hidden=!panel.hidden;
 $("#keyboard").setAttribute("aria-expanded",String(!panel.hidden));
 if(!panel.hidden)$("#words").focus();
};
function inputAction(data){
 if(!active||!token){status.textContent="ページを開き、入力したい場所をタップしてください。";return;}
 if(busy){status.textContent="前の操作が終わってからもう一度押してください。";return;}
 action(data);
}
$("#editor").onsubmit=e=>{e.preventDefault();inputAction({action:"text",text:$("#words").value});};
$("#words").onkeydown=e=>{if(e.key==="Enter"&&e.isComposing)e.stopPropagation();};
document.querySelectorAll("[data-key]").forEach(b=>b.onclick=()=>inputAction({action:"key",key:b.dataset.key}));
$("#address").addEventListener("submit",e=>{e.preventDefault();closeMovie();action({action:"navigate",url:urlInput.value});});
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
 if(busy)return;
 if(!token){reset();return;}
 busy=true;
 try{await call("/logout",{});reset();status.textContent="終了しました。";}
 catch(e){status.textContent=e.message;}finally{busy=false;}
};
document.addEventListener("visibilitychange",()=>{if(document.hidden)stopFrames();else startFrames();});
async function start(){
 if(!api){reset();status.textContent="Oracle接続先が未設定です。管理者に連絡してください。";return;}
 if(!token){status.textContent="閲覧先のURLを入力してください。";return;}
 busy=true;status.textContent="セッションを確認中…";
 try{const d=await call("/session",{});status.textContent="URLを入力してください。";if(d.active)activate();}
 catch(e){status.textContent=e.message;}finally{busy=false;}
}
start();
