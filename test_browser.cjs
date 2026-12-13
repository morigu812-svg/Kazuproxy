// Run with node --test test_browser.cjs. No live network or real session.
const test=require("node:test"), assert=require("node:assert/strict"),vm=require("node:vm"),fs=require("node:fs");
const html=fs.readFileSync("static/index.html","utf8");
function setup(){
 const elements={},db=new Map(),noop=()=>{};
 function element(){
  return {value:"",style:{},classList:{toggle:noop,add:noop,remove:noop},dataset:{},hidden:true,
    focus:noop,blur:noop,close:noop,pause:noop,load:noop,append:noop,replaceChildren:noop,
    setAttribute:noop,removeAttribute:noop,scrollIntoView:noop,addEventListener:noop,showModal:noop};
 }
 function $(s){
  assert.ok(["section","#player video"].includes(s)||html.includes('id="'+s.slice(1)+'"'),s);
  return elements[s]??=element();
 }
 const storage={getItem:k=>db.get(k),setItem:(k,v)=>db.set(k,v)};
 const document={hidden:true,querySelector:$,querySelectorAll:()=>[],createElement:element,body:element(),documentElement:element(),addEventListener:noop};
 const ctx=vm.createContext({URL,AbortController,document,localStorage:storage,sessionStorage:storage,
  setTimeout,clearTimeout,confirm:()=>true,window:{KAZUPROXY_API_URL:"https://example.org",addEventListener:noop},
  fetch:async(path,opts)=>{
   const data=JSON.parse(opts.body);
   if(data.url?.includes("timeout.example"))return {ok:false,status:504,json:async()=>({error:"timeout"})};
   return {ok:true,status:200,json:async()=>({session:"guest",url:data.url,stream:"1",title:"Sample"})};
  }});
 const run=code=>vm.runInContext(code,ctx);
 run(fs.readFileSync("static/app.js","utf8"));
 return {run,$,db};
}
test("Address and search",()=>{
 const {run,$}=setup();
 assert.equal(run('target("大阪 天気")'),"https://www.google.com/search?q="+encodeURIComponent("大阪 天気"));
 assert.equal(run('target("example.org")'),"https://example.org/");
 assert.equal(run('target("http://example.org/a")'),"https://example.org/a");
 for(const s of ["javascript:alert(1)","file:///etc","https://u:p@example.org"])assert.throws(()=>run("target("+JSON.stringify(s)+")"));
 for(const engine of ["Bing","Wikipedia","DuckDuckGo"]){$("#engine").value=engine;assert.ok(run('target("hello").endsWith("hello")'));}
});
test("History, tabs, restore, privacy, clear",async()=>{
 const {run,$,db}=setup();
 await run('go("https://example.org/")');$("#star").onclick();
 assert.equal(run("marks.length"),1);
 await run('go("https://example.com/")');$("#back").onclick();
 assert.equal(run("current().url"),"https://example.org/");
 $("#plus").onclick();run("closeTab(tab)");$("#undo").onclick();
 assert.equal(run("tabs.length"),2);
 $("#private").onclick();await run('go("https://secret.example/")');
 assert.ok(![...db.values()].join("").includes("secret.example"));
 run("closeTab(tab)");$("#clear").onclick();
 assert.equal(run("recent.length+closedTabs.length"),0);
 assert.equal(run("marks.length"),1);
});
test("Error recovery, frame, and logout",async()=>{
 const {run,$}=setup();
 await run('go("https://timeout.example/")');assert.equal($("#fallback").hidden,false);
 await run('go("https://example.org/")');assert.equal($("#fallback").hidden,true);
 run('paintFrame({seq:1,stream:"1",image:"abc",url:"https://example.org/page"})');
 assert.equal(run("current().url"),"https://example.org/page");
 await $("#logout").onclick();assert.equal(run("token+current().url"),"");
});
test("Safari empty 502 response falls back once only on initial login",async()=>{
 const {run}=setup();
 run('window.location={origin:api};window.KAZUPROXY_FALLBACK_URL="https://direct.example";let calls=[]; fetch=async url=>{calls.push(url);return url.startsWith("https://direct.example")?{ok:true,status:200,json:async()=>({session:"ok"})}:{status:502,json:async()=>{throw new SyntaxError("bad")}}}');
 assert.equal((await run('call("/login",{})')).session,"ok");
 assert.equal(run("calls.length"),2);
 run('api=configuredApi;token="abc"');
 await assert.rejects(run('call("/action",{})'),/HTTP 502/);
 assert.equal(run("calls.length"),3);
});
test("Malformed login response fails clearly",async()=>{
 const {run}=setup();
 run('fetch=async()=>({ok:true,status:200,json:async()=>({})})');
 await assert.rejects(run('call("/login",{})'),/応答形式/);
});
