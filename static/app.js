"use strict";
const $=s=>document.querySelector(s), status=$("#status"), screen=$("#screen");
const api=window.KAZUPROXY_API_URL || "";
const tokenKey="kazuproxy.session.v1";
let busy=false, token="";
try{token=sessionStorage.getItem(tokenKey)||"";}catch{}
function remember(value){
 token=value;
 try{if(value)sessionStorage.setItem(tokenKey,value);else sessionStorage.removeItem(tokenKey);}catch{}
}
function reset(){
 remember("");screen.removeAttribute("src");screen.hidden=true;$("#url").value="";
 $("#browser").hidden=true;$("#login").hidden=false;
}
function showBrowser(){$("#login").hidden=true;$("#browser").hidden=false;}
async function call(path,data){
 if(!api)throw Error("Oracle接続先が未設定です。");
 const headers={"Content-Type":"application/json","X-Browser-Request":"1"};
 if(token)headers.Authorization="Bearer "+token;
 const controller=new AbortController();
 const timer=setTimeout(()=>controller.abort(),120000);
 try{
  const r=await fetch(api+"/api"+path,{method:"POST",credentials:"omit",cache:"no-store",
   redirect:"error",referrerPolicy:"no-referrer",headers,body:JSON.stringify(data),signal:controller.signal});
  const d=await r.json();
  if(r.status===401&&path!=="/login")reset();
  if(!r.ok||d.error)throw Error(d.error||"通信エラー");
  return d;
 }catch(e){
  if(e.name==="AbortError")throw Error("Oracleの応答がタイムアウトしました。");
  if(e instanceof TypeError)throw Error("Oracleに接続できません。接続先と通信許可を確認してください。");
  throw e;
 }finally{clearTimeout(timer);}
}
function paint(d){
 if(d.image){screen.src="data:image/jpeg;base64,"+d.image;screen.hidden=false;}
 if(d.url)$("#url").value=d.url==="about:blank"?"":d.url;
 status.textContent=d.warning||d.title||"";
}
async function action(data){
 if(busy)return;busy=true;status.textContent="読み込み中…";
 try{paint(await call("/action",data));}catch(e){status.textContent=e.message;}finally{busy=false;}
}
$("#login").addEventListener("submit",async e=>{
 e.preventDefault();if(busy||!api)return;busy=true;
 const input=$("#password");
 try{const d=await call("/login",{password:input.value});remember(d.session);showBrowser();status.textContent="URLを入力してください。";}
 catch(e){status.textContent=e.message;}finally{input.value="";busy=false;}
});
$("#address").addEventListener("submit",e=>{e.preventDefault();action({action:"navigate",url:$("#url").value});});
document.querySelectorAll("[data-action]").forEach(b=>b.onclick=()=>action({action:b.dataset.action}));
document.querySelectorAll("[data-delta]").forEach(b=>b.onclick=()=>action({action:"scroll",delta:Number(b.dataset.delta)}));
screen.onclick=e=>{const r=screen.getBoundingClientRect();action({action:"click",x:Math.floor((e.clientX-r.left)*1100/r.width),y:Math.floor((e.clientY-r.top)*700/r.height)});};
$("#logout").onclick=async()=>{
 if(busy)return;busy=true;
 try{await call("/logout",{});reset();status.textContent="終了しました。";}
 catch(e){status.textContent=e.message;}finally{busy=false;}
};
async function start(){
 if(!api){reset();status.textContent="Oracle接続先が未設定です。管理者に連絡してください。";return;}
 $("#login button").disabled=false;
 if(!token)return;
 busy=true;status.textContent="セッションを確認中…";
 try{const d=await call("/session",{});showBrowser();status.textContent="URLを入力してください。";
  if(d.active)paint(await call("/action",{action:"snapshot"}));
 }catch(e){status.textContent=e.message;}finally{busy=false;}
}
start();
