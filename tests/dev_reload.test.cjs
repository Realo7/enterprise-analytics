const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../app/static/dev-reload.js'),'utf8');

async function page({dirty=false,saved=null}={}){
  const timers=[],listeners={},storage=new Map(saved?[['analytics.dev.token',saved]]:[]);
  let revision={backend:'a',frontend:'1',ready:true},reloads=0,restored=0,confirms=0;
  const state={
    fetch:async()=>({ok:true,json:async()=>({...revision})}),
    token:null,currentUser:null,selectedFile:null,
    document:{addEventListener:(name,fn)=>{listeners[name]=fn;}},
    sessionStorage:{getItem:key=>storage.get(key)??null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
    setTimeout:fn=>timers.push(fn),
    location:{reload:()=>reloads++},confirm:()=>{confirms++;return false;},
    $:()=>({hidden:true}),message:()=>{},
    request:async()=>({id:'owner',role:'owner'}),
    applyUser:user=>{state.currentUser=user;restored++;listeners.sessionStarted?.();},
    reset:()=>{state.token=null;listeners.sessionReset?.();},
  };
  await vm.runInNewContext(source,state);
  if(dirty)listeners.input({target:{closest:selector=>selector==='#workspace'}});
  return {
    async tick(change){revision={...revision,...change};await timers.shift()();},
    counts:()=>({reloads,restored,confirms}),storage,
    logout:()=>listeners.sessionReset(),
  };
}

test('frontend changes reload once, backend changes wait for server readiness',async()=>{
  const p=await page();
  await p.tick({backend:'b',ready:false});
  assert.equal(p.counts().reloads,0);
  await p.tick({ready:true});
  assert.equal(p.counts().reloads,1);
  const css=await page();
  await css.tick({frontend:'2'});
  assert.equal(css.counts().reloads,1);
});

test('unsaved editor can decline reload and keep working',async()=>{
  const p=await page({dirty:true});
  await p.tick({frontend:'2'});
  assert.deepEqual(p.counts(),{reloads:0,restored:0,confirms:1});
  await p.tick({});
  assert.equal(p.counts().confirms,1);
});

test('development login restores and logout clears saved token',async()=>{
  const p=await page({saved:'fictional-token'});
  assert.equal(p.counts().restored,1);
  p.logout();
  assert.equal(p.storage.has('analytics.dev.token'),false);
});
