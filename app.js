"use strict";
const $=s=>document.querySelector(s), status=$("#status"), screen=$("#screen");
let busy=false;
async function call(path,data){
 const r=await fetch(path,{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Browser-Request":"1"},body:JSON.stringify(data)});
 const d=await r.json();if(r.status===401&&path!=="/login"){screen.removeAttribute("src");screen.hidden=true;$("#url").value="";$("#browser").hidden=true;$("#login").hidden=false;}if(!r.ok||d.error)throw Error(d.error||"通信エラー");return d;
}
async function action(data){
 if(busy)return;busy=true;status.textContent="読み込み中…";
 try{const d=await call("/action",data);if(d.image){screen.src="data:image/jpeg;base64,"+d.image;screen.hidden=false;}if(d.url)$("#url").value=d.url==="about:blank"?"":d.url;status.textContent=d.warning||d.title||"";}
 catch(e){status.textContent=e.message;}finally{busy=false;}
}
$("#login").addEventListener("submit",async e=>{e.preventDefault();if(busy)return;busy=true;try{await call("/login",{password:$("#password").value});$("#password").value="";$("#login").hidden=true;$("#browser").hidden=false;status.textContent="URLを入力してください。";}catch(e){status.textContent=e.message;}finally{busy=false;}});
$("#address").addEventListener("submit",e=>{e.preventDefault();action({action:"navigate",url:$("#url").value});});
document.querySelectorAll("[data-action]").forEach(b=>b.onclick=()=>action({action:b.dataset.action}));
document.querySelectorAll("[data-delta]").forEach(b=>b.onclick=()=>action({action:"scroll",delta:Number(b.dataset.delta)}));
screen.onclick=e=>{const r=screen.getBoundingClientRect();action({action:"click",x:Math.floor((e.clientX-r.left)*1100/r.width),y:Math.floor((e.clientY-r.top)*700/r.height)});};
$("#logout").onclick=async()=>{if(busy)return;busy=true;try{await call("/logout",{});screen.removeAttribute("src");screen.hidden=true;$("#url").value="";$("#browser").hidden=true;$("#login").hidden=false;status.textContent="終了しました。";}catch(e){status.textContent=e.message;}finally{busy=false;}};
