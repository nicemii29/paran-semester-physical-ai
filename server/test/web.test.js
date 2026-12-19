const {JSDOM, VirtualConsole}=require('jsdom');
const test=require('node:test');
const assert=require('node:assert/strict');
const {createServer}=require('../src/server');
const WS=require('ws');
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function until(fn){for(let i=0;i<100;i++){if(fn())return;await sleep(25)}throw Error('timeout')}
test('Dashboard: map selection, FIFO, inspection display, stop/resume', async()=>{
 const server=createServer({port:0,quiet:true,stepTimeoutMs:0});
 let dom, mocks=[];
 try {
  const {port}=await server.listen(), url='http://127.0.0.1:'+port;
  const msgs=[];
  for (const role of ['amr','arm']){
   let ws=new WS(url.replace('http','ws')+'/ws');
   mocks.push(ws);
   ws.on('message',r=>msgs.push({role,...JSON.parse(r)}));
   await new Promise(r=>ws.on('open',r));ws.send(JSON.stringify({type:'hello',role}));
  }
  const vc=new VirtualConsole(), errors=[];
  vc.on('jsdomError',e=>errors.push(e.message));
  dom=await JSDOM.fromURL(url,{runScripts:'dangerously',resources:'usable',virtualConsole:vc,pretendToBeVisual:true});
  const w=dom.window,d=w.document,$=id=>d.getElementById(id);
  await until(()=> $('stRobots').textContent.includes('AMR ● · ARM ●'));
  d.querySelector('[data-key=conveyor1]').dispatchEvent(new w.MouseEvent('click',{bubbles:true}));
  assert.equal($('orderDestinationSelect').value,'conveyor1');
  assert.equal($('robotMarker').getAttribute('visibility'),'visible');
  assert.equal(msgs.filter(m=>m.type==='move_request').length,0);
  $('orderItemSelect').value='can';$('orderBtn').click();
  await until(()=>msgs.some(m=>m.type==='move_request'&&m.destination==='conveyor1'));
  d.querySelector('[data-key=conveyor2]').dispatchEvent(new w.MouseEvent('click',{bubbles:true}));
  $('orderItemSelect').value='box';$('orderBtn').click();
  assert.equal($('queueList').children.length,2);
  const send=(i,m)=>mocks[i].send(JSON.stringify(m));
  send(0,{type:'move_finish',destination:'conveyor1'});
  await until(()=>msgs.some(m=>m.type==='work_request'));
  send(1,{type:'inspection_result',result:'unknown',item:'can'});
  await until(()=>$('inspectionBadge').textContent==='판정 불가');
  assert.equal($('stProcessed').textContent,'0');
  send(1,{type:'inspection_result',result:'defect',item:'can',score:.97});
  await until(()=>$('stDefects').textContent==='1');
  send(1,{type:'work_finish',destination:'conveyor1'});
  await until(()=>msgs.some(m=>m.type==='move_request'&&m.destination==='charging'));
  send(0,{type:'move_finish',destination:'charging'});
  await until(()=>msgs.some(m=>m.type==='move_request'&&m.destination==='conveyor2'));
  $('estopBtn').click();await until(()=>msgs.some(m=>m.type==='emergency_stop'));
  await until(()=>$('resumeBtn').disabled===false);
  $('resumeBtn').click();await until(()=>msgs.some(m=>m.type==='resume'));
  assert.deepEqual(errors,[]);
 }finally{if(dom)dom.window.close();mocks.forEach(ws=>ws.terminate());await server.close();}
});
