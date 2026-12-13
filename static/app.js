"use strict";
const $=s=>document.querySelector(s), status=$("#status"), screen=$("#screen"), urlInput=$("#url");
const configuredApi=window.KAZUPROXY_API_URL||"";
let api=configuredApi;
let busy=false, token="", active=false, stream="", seq=0, frameController=null, pendingScroll=0, scrollTimer=0;
let renderedUrl="", lastStatus="";
// Check the public session endpoint without sending the destination or a token.
// Only an unauthenticated JSON 401 confirms that the expected API is answering.
// Warm only the same-origin endpoint. No session, URL or typed text is sent.
let warmProbe=null;
function warmRender(){
 const origin="https://kazuproxy.onrender.com";
 if(document.hidden||token||busy||window.location?.origin!==origin||configuredApi!==origin)return;
 if(warmProbe&&Date.now()-warmProbe.started<30000)return;
 const ctrl=new AbortController(), timer=setTimeout(()=>ctrl.abort(),4000);
 const probe={started:Date.now(),ctrl};
 warmProbe=probe;
 probe.ready=fetch(origin+"/api/session",{method:"POST",credentials:"omit",cache:"no-store",
  redirect:"error",referrerPolicy:"origin",signal:ctrl.signal,body:"{}",
  headers:{"Content-Type":"application/json","X-Browser-Request":"1"}})
  .then(async r=>r.status===401&&typeof (await r.json())?.error==="string")
  .catch(()=>false).then(ok=>{
   clearTimeout(timer);
   if(!ok&&warmProbe===probe)warmProbe=null;
   return ok;
  });
}
async function selectRoute(signal){
 const render="https://kazuproxy.onrender.com",direct="https://linkbase-osaka.81e1ce4d.nip.io";
 if(window.location?.origin!==render||![direct,render].includes(configuredApi))return;
 const probe=warmProbe;
 warmProbe=null;
 if(probe&&Date.now()-probe.started<30000){
  if(await Promise.race([probe.ready,pause(150).then(()=>false)])){
   if(!signal.aborted)api=render;
   return;
  }
  probe.ctrl.abort();
  if(signal.aborted)return;
 }
 const routes=[render,direct],results=["",""],ctrl=new AbortController();
 const cancel=()=>ctrl.abort();
 if(signal.aborted)return;
 signal.addEventListener("abort",cancel,{once:true});
 const timer=setTimeout(cancel,8500);
 async function check(base,i){
  const label=i?"Oracle":"Render";
  let code="接続不可";
  try{
   const r=await fetch(base+"/api/session",{method:"POST",credentials:"omit",cache:"no-store",
    redirect:"error",referrerPolicy:"origin",signal:ctrl.signal,body:"{}",
    headers:{"Content-Type":"application/json","X-Browser-Request":"1"}});
   code="HTTP "+r.status;
   if(r.status===401&&typeof (await r.json())?.error==="string")return base;
  }catch{if(ctrl.signal.aborted)code="時間切れ";}
  results[i]=label+" "+code;
  throw Error(results[i]);
 }
 try{
  let chosen;
  try{chosen=await Promise.any(routes.map(check));}
  catch(first){
   if(ctrl.signal.aborted||!/^Render (HTTP 50[234]|接続不可)$/.test(results[0]))throw first;
   status.textContent="Renderに再接続中…";
   await new Promise(resolve=>setTimeout(resolve,650));
   if(ctrl.signal.aborted)throw first;
   chosen=await check(render,0);
  }
  if(!signal.aborted)api=chosen;
 }catch{
  throw Error("接続できません（"+results.join(" ／ ")+"）。再読み込みで再接続します。");
 }finally{clearTimeout(timer);cancel();signal.removeEventListener("abort",cancel);}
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
   redirect:"error",referrerPolicy:"origin",headers,body:JSON.stringify(data),keepalive:path==="/logout",signal:controller.signal});
  let d;
  try{d=await r.json();}
  catch(err){
   if(controller.signal.aborted)throw err;
   // Only retry an initial guest login. Never replay actions or send a session to another origin.
   if(path==="/login"&&!sentToken&&api===window.location?.origin&&[502,503,504].includes(r.status)){
    api=window.KAZUPROXY_FALLBACK_URL||configuredApi;
    if(api!==configuredApi)return call(path,data,outerSignal);
   }
   throw Error("APIから正しい応答が届きませんでした（HTTP "+r.status+"・"+path.slice(1)+"）。");
  }
  if(!d||typeof d!=="object"||Array.isArray()||
     (r.ok&&!d.error&&path==="/login"&&!(typeof d.session==="string"&&d.session))){
   throw Error("APIの応答形式が不正です（"+path.slice(1)+"）。");
  }
  if(r.status===401&&path!=="/login"&&token===sentToken){token="";active=false;status.textContent="セッション切れです。再読み込みしてください。";}
  if(!r.ok||d.error)throw Error(d.error||"通信エラー");
  return d;
 }catch(e){
  if(outerSignal?.aborted)throw e;
  if(e.name==="AbortError")throw Error("Oracleの応答がタイムアウトしました。");
  if(e instanceof TypeError)throw Error("Oracleに接続できません。");
  throw e;
 }finally{clearTimeout(timer);outerSignal?.removeEventListener("abort",abort);}
}
function stopFrames(){frameController?.abort();frameController=null;}
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
function paintFrame(d){
 if(!d.image||typeof d.seq!=="number")return;
 if(d.stream===stream&&d.seq<=seq)return;
 stream=d.stream;seq=d.seq;
 screen.src="data:image/jpeg;base64,"+d.image;screen.hidden=false;
 if(!busy&&d.url&&d.url!==renderedUrl){
  renderedUrl=d.url;
  if(!busy&&safe(d.url)&&d.url!==current().url)record(d.url,"",true);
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
    if(!d.image)await pause(90);
   }catch(e){
    if(controller.signal.aborted||!token)break;
    if(!busy)status.textContent="画面の接続を再試行中…";
    await pause(retry);retry=Math.min(3000,retry*2);
   }
  }
 })().finally(()=>{if(frameController===controller)frameController=null;});
}
const engines={
 Google:"https://www.google.com/search?q=",
 DuckDuckGo:"https://html.duckduckgo.com/html/?q=",
 Bing:"https://www.bing.com/search?q=",
 Wikipedia:"https://ja.wikipedia.org/w/index.php?search="
};
function safe(s){
 try{const u=new URL(s);return u.protocol==="https:"&&!u.username&&!u.password;}catch{return false;}
}
function target(s){
 s=s.trim();
 if(!s)throw Error("検索語かURLを入力してください。");
 if(/^(https?:\/\/|[^\s/:?#]+\.[^\s/:?#]+(?::\d+)?(?:[/?#]|$))/i.test(s)){
  const u=new URL(s.replace(/^http:\/\//i,"https://").replace(/^(?!https:\/\/)/i,"https://"));
  if(safe(u.href))return u.href;
  throw Error("認証情報を含むURLは使えません。");
 }
 if(/^[a-z][\w+.-]*:/i.test(s)&&!/^site:/i.test(s))throw Error("HTTPSのURLを入力してください。");
 return (engines[$("#engine").value]||engines.Google)+encodeURIComponent(s);
}
function get(k,d,session=false){
 try{return JSON.parse((session?sessionStorage:localStorage).getItem("kz."+k))??d;}catch{return d;}
}
function put(k,v,session=false){
 try{(session?sessionStorage:localStorage).setItem("kz."+k,JSON.stringify(v));}catch{status.textContent="端末に保存できませんでした。";}
}
const panel=$("#panel"), blank=()=>({url:"",title:"新しいタブ"});
const makeTab=(priv=false)=>({priv,list:[blank()],i:0});
let tabs=get("tabs",[],true).filter(t=>!t.priv&&t.list?.[t.i]&&t.list.every(x=>!x.url||safe(x.url)));
if(!tabs.length)tabs.push(makeTab());
let tab=tabs[get("selected",0,true)]||tabs[0],closedTabs=[],marks=get("marks",[]),recent=get("recent",[]);
const current=()=>tab.list[tab.i];
let controller=null, zoom=100;
try{sessionStorage.removeItem("kazuproxy.session.v1");}catch{}
function node(tag,label,fn){
 const el=document.createElement(tag);el.textContent=label;if(fn)el.onclick=fn;return el;
}
function theme(){
 document.documentElement.dataset.theme=$("#theme").value;
 put("theme",$("#theme").value);
}
$("#theme").value=get("theme","auto");$("#theme").onchange=theme;theme();
function engine(){
 $("#term").placeholder=$("#engine").value+" で検索またはURLを入力";
 put("engine",$("#engine").value);
}
$("#engine").value=get("engine","Google");$("#engine").onchange=()=>{engine();draw();};engine();
function searchInfo(url){
 if(!safe(url))return null;
 const u=new URL(url);
 if(["www.google.com","google.com","www.google.co.jp","google.co.jp"].includes(u.hostname)&&["/","/search","/webhp"].includes(u.pathname))
  return {google:true,q:u.searchParams.get("q")||""};
 for(const base of [engines.Bing,engines.DuckDuckGo]){
  const b=new URL(base);
  if(u.origin===b.origin&&u.pathname===b.pathname&&u.searchParams.get("q"))return {google:false,q:u.searchParams.get("q")};
 }
 return null;
}
function openGoogle(q){
 window.open(q?engines.Google+encodeURIComponent(q):"https://www.google.com/","_blank","noopener,noreferrer");
}
$("#openGoogle").onclick=()=>openGoogle(searchInfo(current().url)?.q);
$("#wikiSearch").onclick=()=>{
 const q=searchInfo(current().url)?.q;
 if(q)go(engines.Wikipedia+encodeURIComponent(q));
};
$("#editSearch").onclick=()=>{
 const q=searchInfo(current().url)?.q||"";
 go("");$("#term").value=q;$("#term").focus();
};
function draw(){
 const normal=tabs.filter(t=>!t.priv);
 put("tabs",normal,true);put("selected",Math.max(0,normal.indexOf(tab)),true);
 const item=current(),url=item.url;
 document.title=(tab.priv?"プライベート":item.title)+" · Kazuproxy";
 if(document.activeElement!==urlInput)urlInput.value=url;
 $("#tabs").replaceChildren();
 for(const t of tabs){
  const box=node("div",""), text=(t.priv?"◐ ":"")+t.list[t.i].title;
  box.className=t===tab?"tab active":"tab";
  const select=node("button",text,()=>{if(t!==tab)switchTo(t);});
  select.title=text;select.setAttribute("aria-pressed",String(t===tab));
  const close=node("button","×",()=>closeTab(t));close.setAttribute("aria-label",text+"を閉じる");
  box.append(select,close);$("#tabs").append(box);
  if(t===tab)box.scrollIntoView({block:"nearest",inline:"nearest"});
 }
 $("#back").disabled=!tab.i;$("#next").disabled=tab.i===tab.list.length-1;
 $("#undo").disabled=!closedTabs.length;
 $("#landing").hidden=!!url||!$("#player").hidden;
 $("#viewport").hidden=$("#controls").hidden=!url||!$("#player").hidden;
 const info=searchInfo(url);
 $("#searchHelp").hidden=!info||!$("#player").hidden;
 $("#wikiSearch").hidden=!info?.q;
 $("#editSearch").textContent=info?.q?"検索語を編集":"検索欄に戻る";
 const marked=marks.some(m=>m.url===url);
 $("#star").textContent=marked?"★":"☆";$("#star").setAttribute("aria-pressed",String(marked));
 for(const id of ["star","copy","share","external","readBtn","findBtn","keyboard"])$("#"+id).disabled=!url;
 $("#star").disabled=!url||tab.priv;
 $("#favorites").replaceChildren();$("#suggest").replaceChildren();
 for(const m of marks.slice(0,8)){
  const b=node("button","",()=>go(m.url));b.title=m.url;
  b.append(node("b",new URL(m.url).hostname.replace(/^www\./,"")[0].toUpperCase()),node("span",m.title));
  $("#favorites").append(b);
 }
 for(const m of [...marks,...(tab.priv?[]:recent)].slice(0,50)){
  const o=node("option",m.title);o.value=m.url;$("#suggest").append(o);
 }
 $("#notice").textContent=(tab.priv?"このタブは端末の履歴に保存されません。":"")+($("#engine").value==="GoogleLocal"?"検索語は端末からGoogleに直接送信します。URLはOracle経由で開きます。":"検索語とURLはOracleを経由します。機密情報の入力は避けてください。");
}
function pushItem(item){
 tab.list=tab.list.slice(0,tab.i+1).concat(item).slice(-80);tab.i=tab.list.length-1;
}
function record(url,title,push){
 if(!safe(url))return;
 const item={url,title:title||new URL(url).hostname};
 if(push)pushItem(item);else tab.list[tab.i]=item;
 if(!tab.priv){
  recent=[item,...recent.filter(m=>m.url!==url)].slice(0,150);put("recent",recent);
 }
 draw();
}
function cancel(){
 controller?.abort();controller=null;stopFrames();active=false;pendingScroll=0;
 clearTimeout(scrollTimer);scrollTimer=0;busy=false;stream="";seq=0;renderedUrl="";
 screen.hidden=true;screen.removeAttribute("src");closeMovie();
 $("#fallback").hidden=true;$("#editor").hidden=$("#finder").hidden=true;
 $("#keyboard").setAttribute("aria-expanded","false");
 for(const id of ["words","query","term","filter"])$("#"+id).value="";
 $("#article").textContent="";$("#heading").textContent="";lastStatus=status.textContent="";
 loading(false);
}
function release(){
 if(token){call("/logout",{}).catch(()=>{});token="";}
}
function switchTo(t){
 cancel();release();tab=t;draw();
 if(current().url)go(current().url,true);else $("#term").focus();
}
function add(t){tabs.push(t);switchTo(t);}
function closeTab(t){
 const i=tabs.indexOf(t);tabs.splice(i,1);
 if(!t.priv){closedTabs.unshift(t);closedTabs.length=Math.min(10,closedTabs.length);}
 if(!tabs.length)tabs.push(makeTab());
 if(t===tab)switchTo(tabs[Math.min(i,tabs.length-1)]);else draw();
}
function go(url,replace=false){
 if(url&&!safe(url))return;
 if(busy)release();
 cancel();urlInput.blur();
 if(!replace)pushItem(url?{url,title:new URL(url).hostname}:blank());
 draw();
 if(url)return action({action:"navigate",url});
 release();$("#term").focus();
}
function loading(on){
 document.body.classList.toggle("loading",on);
 $("#reload").textContent=on?"×":"↻";$("#reload").setAttribute("aria-label",on?"停止":"再読み込み");
}
async function action(data){
 if(busy||(!token&&data.action!=="navigate"))return;
 const nav=data.action==="navigate", ctrl=new AbortController();controller=ctrl;
 busy=true;loading(nav);
 if(data.action!=="scroll"){pendingScroll=0;status.textContent="読み込み中…";}
 try{
  if(!token){
   await selectRoute(ctrl.signal);
   if(ctrl.signal.aborted)return;
   status.textContent="接続中…";
   const guest=await call("/login",{url:data.url},ctrl.signal);
   if(ctrl.signal.aborted)return;
   token=guest.session;
  }
  if(nav)status.textContent="ページを開いています…";
  const d=await call("/action",data,ctrl.signal);
  if(ctrl.signal.aborted)return;
  if(data.action==="text"&&$("#words").value===data.text)$("#words").value="";
  if(data.action==="read"){
   $("#article").textContent=d.text||"本文を抽出できませんでした。";show("article",current().title);
  }
  if(safe(d.url)&&(nav||current().url!==d.url)){
   renderedUrl=d.url;record(d.url,d.title,!nav);
  }
  if(data.action==="find")status.textContent=d.found?"一致箇所を表示しました。":"見つかりません。";
  else status.textContent=lastStatus=d.warning||d.title||current().title;
  if(d.stream&&stream!==d.stream){stopFrames();stream=d.stream;seq=0;}
  active=true;startFrames();
 }catch(e){
  if(!ctrl.signal.aborted){status.textContent=e.message;$("#fallback").hidden=!current().url;}
 }finally{if(controller===ctrl){busy=false;controller=null;loading(false);if(pendingScroll&&!scrollTimer)scrollTimer=setTimeout(flushScroll,0);}}
}
const video=$("#player video");
function closeMovie(){
 video.pause();video.removeAttribute("src");video.load();
 $("#player").hidden=true;$("section").hidden=false;
}
$("#movie").onclick=()=>{
 if(busy)return;
 let url;
 try{url=new URL(urlInput.value);}catch{}
 if(!url||url.protocol!=="https:"||url.username||url.password){
  status.textContent="上のアドレス欄にHTTPSの動画ファイルURLを入力してください。";return;
 }
 if(!confirm(url.hostname+" にこの端末から直接接続して動画を再生しますか？"))return;
 $("#player").hidden=false;$("section").hidden=true;
 draw();stopFrames();video.src=url.href;
 video.play().catch(()=>{if(!$("#player").hidden)status.textContent="再生ボタンを押すか、対応する動画ファイルのURLを確認してください。";});
};
video.onerror=()=>{if(!$("#player").hidden)status.textContent="動画ファイルを直接開けません。通常のWebページは「開く」を使ってください。";};
$("#closeMovie").onclick=()=>{closeMovie();draw();startFrames();};
$("#keyboard").onclick=()=>{
 const panel=$("#editor");panel.hidden=!panel.hidden;
 $("#keyboard").setAttribute("aria-expanded",String(!panel.hidden));
 if(!panel.hidden)$("#words").focus();
};
function inputAction(data){
 if(!active||!token||!$("#player").hidden){status.textContent="ページを開き、入力したい場所をタップしてください。";return;}
 if(busy){status.textContent="前の操作が終わってからもう一度押してください。";return;}
 action(data);
}
$("#editor").onsubmit=e=>{e.preventDefault();inputAction({action:"text",text:$("#words").value});};
$("#words").onkeydown=e=>{if(e.key==="Enter"&&e.isComposing)e.stopPropagation();};
document.querySelectorAll("[data-key]").forEach(b=>b.onclick=()=>inputAction({action:"key",key:b.dataset.key}));
function enqueueScroll(delta){
 if(!active||!Number.isFinite(delta))return;
 pendingScroll=Math.max(-1400,Math.min(1400,pendingScroll+delta));
 if(!scrollTimer)scrollTimer=setTimeout(flushScroll,16);
}
async function flushScroll(){
 scrollTimer=0;
 if(!active||!pendingScroll)return;
 if(busy)return;
 const delta=pendingScroll;pendingScroll=0;
 await action({action:"scroll",delta});
 if(pendingScroll&&!scrollTimer)scrollTimer=setTimeout(flushScroll,16);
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
for(const [form,input] of [["address","url"],["search","term"]]){
 $("#"+form).onsubmit=e=>{
  e.preventDefault();
  try{
   const raw=$("#"+input).value.trim(),dest=target(raw);
   if($("#engine").value==="GoogleLocal"&&dest===engines.Google+encodeURIComponent(raw))return openGoogle(raw);
   return go(dest);
  }catch(err){status.textContent=err.message;}
 };
}
$("#plus").onclick=()=>add(makeTab(tab.priv));
$("#private").onclick=$("#newPrivate").onclick=()=>{panel.close();add(makeTab(true));};
$("#duplicate").onclick=()=>{panel.close();add(JSON.parse(JSON.stringify(tab)));};
$("#undo").onclick=()=>{if(closedTabs.length)add(closedTabs.shift());};
$("#back").onclick=()=>{if(tab.i>0)go(tab.list[--tab.i].url,true);};
$("#next").onclick=()=>{if(tab.i<tab.list.length-1)go(tab.list[++tab.i].url,true);};
$("#home").onclick=()=>go("");
$("#reload").onclick=()=>{
 if(busy){cancel();release();status.textContent="読み込みを停止しました。";return;}
 go(current().url,true);
};
$("#logout").onclick=async()=>{
 cancel();const closing=token?call("/logout",{}):null;token="";
 tabs=[makeTab()];tab=tabs[0];closedTabs=[];draw();
 try{await closing;if(!current().url)status.textContent="終了しました。";}
 catch{status.textContent="端末のタブを閉じました。Oracleの終了は確認できませんでした。";}
};
function show(id,title){
 for(const name of ["menu","article","library"])$("#"+name).hidden=id!==name;
 $("#heading").textContent=title;panel.classList.toggle("reading",id==="article");
 panel.showModal();panel.scrollTop=0;
}
$("#dismiss").onclick=()=>panel.close();
$("#menuBtn").onclick=()=>{
 $("#saveImage").disabled=$("#print").disabled=screen.hidden;
 show("menu","メニュー");
};
$("#star").onclick=()=>{
 if(tab.priv||!current().url)return;
 const kept=marks.filter(m=>m.url!==current().url);
 marks=kept.length===marks.length?[current(),...marks]:kept;
 put("marks",marks);draw();
};
function library(isMarks){
 const filter=$("#filter");filter.value="";
 function fill(){
  const list=isMarks?marks:recent, items=$("#items");
  items.replaceChildren();
  for(const item of list){
   if(!(item.title+" "+item.url).toLowerCase().includes(filter.value.trim().toLowerCase()))continue;
   const row=node("div","");row.className="item";
   const link=node("button",item.title,()=>{panel.close();go(item.url);});
   link.append(node("small",item.url));
   const del=node("button","×",()=>{
    list.splice(list.indexOf(item),1);put(isMarks?"marks":"recent",list);draw();fill();
   });
   del.setAttribute("aria-label",item.title+"を削除");row.append(link,del);items.append(row);
  }
  if(!items.childElementCount)items.textContent="項目はありません。";
 }
 filter.oninput=fill;fill();show("library",isMarks?"ブックマーク":"履歴");
}
$("#marks").onclick=()=>library(true);$("#recent").onclick=()=>library(false);
$("#clear").onclick=()=>{
 if(!confirm("開いているページとブックマークを残して、履歴と閉じたタブを消去しますか？"))return;
 closedTabs=[];recent=[];put("recent",[]);
 for(const t of tabs){t.list=[t.list[t.i]];t.i=0;}
 panel.close();draw();
};
$("#copy").onclick=async()=>{
 panel.close();
 try{await navigator.clipboard.writeText(current().url);status.textContent="URLをコピーしました。";}
 catch{urlInput.value=current().url;urlInput.select();status.textContent="選択したURLをコピーしてください。";}
};
$("#share").onclick=async()=>{
 if(!navigator.share)return $("#copy").onclick();
 panel.close();try{await navigator.share(current());}catch(e){if(e.name!=="AbortError")status.textContent="共有できませんでした。";}
};
$("#direct").onclick=$("#external").onclick=()=>{
 panel.close();if(safe(current().url))window.open(current().url,"_blank","noopener,noreferrer");
};
$("#saveImage").onclick=()=>{
 const a=node("a","");a.download="Kazuproxy-"+Date.now()+".jpg";a.href=screen.src;a.click();panel.close();
};
$("#print").onclick=()=>{panel.close();window.print();};
$("#findBtn").onclick=()=>{$("#finder").hidden=false;$("#query").focus();};
$("#endFind").onclick=()=>$("#finder").hidden=true;
function findText(back){inputAction({action:"find",query:$("#query").value,back});}
$("#finder").onsubmit=e=>{e.preventDefault();findText(false);};
$("#prevHit").onclick=()=>findText(true);
$("#readBtn").onclick=()=>inputAction({action:"read"});
function scale(value){
 zoom=Math.min(250,Math.max(50,value));$("#zoom").textContent=zoom+"%";
 screen.style.width=zoom+"%";screen.style.maxWidth=zoom===100?"":11*zoom+"px";
}
$("#minus").onclick=()=>scale(zoom-10);$("#more").onclick=()=>scale(zoom+10);$("#zoom").onclick=()=>scale(100);
const viewport=$("#viewport");
$("#full").onclick=async()=>{
 try{await viewport.requestFullscreen();}catch{viewport.classList.add("focus");}
};
$("#exitFull").onclick=()=>{
 viewport.classList.remove("focus");if(document.fullscreenElement)document.exitFullscreen();
};
document.addEventListener("keydown",e=>{
 if(e.isComposing||panel.open)return;
 if(e.key==="Escape"){$("#exitFull").onclick();$("#finder").hidden=$("#editor").hidden=true;$("#keyboard").setAttribute("aria-expanded","false");return;}
 if(e.altKey&&["ArrowLeft","ArrowRight"].includes(e.key)){e.preventDefault();$(e.key==="ArrowLeft"?"#back":"#next").click();return;}
 if(!e.ctrlKey&&!e.metaKey)return;
 const key=e.key.toLowerCase();
 if(key==="l"){e.preventDefault();urlInput.select();return;}
 const id={f:"findBtn",d:"star",r:"reload",h:"recent","=":"more","+":"more","-":"minus","0":"zoom"}[key];
 if(id){e.preventDefault();$("#"+id).click();}
});
document.addEventListener("visibilitychange",()=>{if(document.hidden)stopFrames();else startFrames();});
window.addEventListener("pagehide",()=>{warmProbe?.ctrl.abort();warmProbe=null;cancel();release();});
window.addEventListener("pageshow",e=>{if(e.persisted)switchTo(tab);});
draw();
if(current().url)go(current().url,true);
else warmRender();
for(const field of [urlInput,$("#term")])field.addEventListener("focus",warmRender);
