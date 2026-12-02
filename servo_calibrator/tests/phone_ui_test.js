'use strict';

// Exercise the shipped page against an isolated DOM and ordered fake HTTP service.
// No hardware, serial port, real timer, server, or network socket is opened.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.resolve(__dirname, '../phone');
const html = fs.readFileSync(path.join(root, 'index.html'), 'utf8');
const source = fs.readFileSync(path.join(root, 'app.js'), 'utf8');
const css = fs.readFileSync(path.join(root, 'style.css'), 'utf8');
const copy = value => JSON.parse(JSON.stringify(value));
const flush = async () => { for (let i = 0; i < 30; i++) await Promise.resolve(); };
const deferred = () => { let resolve, reject; const promise = new Promise((a,b) => {resolve=a; reject=b;}); return {promise,resolve,reject}; };

class Element {
  constructor() { this.listeners={}; this.attributes={}; this.dataset={}; this.disabled=false; this.hidden=false; this.open=false; this.checked=false; this.value=''; this.textContent=''; this.classes=new Set(); this.capture=new Set(); this.classList={toggle:(name,on)=>on?this.classes.add(name):this.classes.delete(name)}; }
  addEventListener(name, fn) { (this.listeners[name] ||= []).push(fn); }
  setAttribute(name, value) { this.attributes[name]=value; }
  getBoundingClientRect() { return {left:10,top:20,right:110,bottom:100}; }
  setPointerCapture(id) { this.capture.add(id); }
  releasePointerCapture(id) { this.capture.delete(id); }
  async dispatch(name, details={}) {
    if (['click','pointerdown','keydown'].includes(name) && this.disabled) return;
    const event={target:this,preventDefault(){this.prevented=true;},...details};
    for (const fn of this.listeners[name] || []) await fn(event);
    await flush(); return event;
  }
}

async function harness(changes = {}) {
  const nodes = new Map();
  for (const match of html.matchAll(/<[^>]+\bid="([^"]+)"[^>]*>/g)) {
    const el = new Element(); el.disabled=/\bdisabled\b/.test(match[0]); el.hidden=/\bhidden\b/.test(match[0]); nodes.set(match[1],el);
  }
  
  const buttons = [...html.matchAll(/data-direction="([^"]+)"/g)].map(m=>{const el=new Element();el.dataset.direction=m[1];return el;});
  const document = new Element(), window = new Element();
  document.getElementById = id=>{assert.ok(nodes.has(id),`Unknown element ${id}`);return nodes.get(id);};
  document.querySelectorAll = selector=>{assert.equal(selector,'[data-direction]');return buttons;};
  document.hidden=false;
  const calls=[],intervals=new Map();
  let now=1,generation=0,serverToken='',serverSeq=0;
  let state={ok:true,phone_version:1,owner:'none',claimed:false,armed:false,stand_active:false,cycle_active:false,phase:'off',cycle_index:0,cycle_total:0,boards:[true,true],count:18,ready:true,fault:false,off_confirmed:true,message:'Outputs off',pace:0,direction:0,gait:0,drive_version:12,hold_version:2,gesture_version:1,gesture_active:false,gesture_type:'none',gesture_phase:'off',gesture_id:0,gesture_held:false,gesture_requested:false,hold_active:false,hold_requested:false,hold_id:0,uptime_ms:1,...changes};
  const snapshots = auth=>({...copy(state),claimed:state.owner==='phone'&&Boolean(auth)&&auth===serverToken,uptime_ms:++now});
  let hook=null;
  const server=async call=>{
    const auth=call.form?.token||call.options.headers?.['X-Hexa-Token']||'';
    if(call.route==='claim'){
      if(state.owner!=='none')return {http:409,data:{...snapshots(auth),ok:false,message:'Busy'}};
      serverToken=(++generation).toString(16).padStart(32,'0');serverSeq=0;state.owner='phone';
      return {...snapshots(serverToken),token:serverToken};
    }
    if(call.route==='action'&&call.form.action==='stop'){
      state={...state,owner:'none',armed:false,stand_active:false,cycle_active:false,hold_active:false,hold_requested:false,gesture_active:false,gesture_type:'none',gesture_phase:'off',gesture_id:0,gesture_held:false,gesture_requested:false,off_confirmed:true};serverToken='';
    }else if(call.route==='action'){
      assert.equal(auth,serverToken);
      if(Number(call.form.seq)<=serverSeq)return {http:409,data:{...snapshots(auth),ok:false,message:'Stale sequence'}};
      serverSeq=Number(call.form.seq);
      if(call.form.action==='finish'){
        if(Number(call.form.held_id)===state.hold_id)state.hold_requested=false;
        if(state.gesture_active&&state.gesture_held&&Number(call.form.held_id)===state.gesture_id)state.gesture_requested=false;
      }else if(['hello','crouch'].includes(call.form.action)){
        state={...state,armed:true,off_confirmed:false,stand_active:false,cycle_active:false,hold_active:false,hold_requested:false,gesture_active:true,gesture_type:call.form.action,gesture_phase:call.form.action==='hello'?'neutral':'rise',gesture_id:serverSeq,gesture_held:call.form.action==='crouch',gesture_requested:call.form.action==='crouch'};
      }else{
        state={...state,gesture_active:false,gesture_type:'none',gesture_phase:'off',gesture_id:0,gesture_held:false,gesture_requested:false,armed:true,off_confirmed:false,stand_active:call.form.action==='stand',cycle_active:call.form.action!=='stand',cycle_index:1,cycle_total:Number(call.form.cycles||0),phase:'lift',direction:Number(call.form.direction),gait:Number(call.form.gait),pace:Number(call.form.pace)};
        if(call.form.action==='hold')state={...state,hold_active:true,hold_requested:true,hold_id:serverSeq};
      }
    }
    return snapshots(auth);
  };
  const sandbox={document,window,console,URLSearchParams,AbortController,
    setInterval:(fn,ms)=>{intervals.set(ms,fn);return ms;},setTimeout:()=>1,clearTimeout:()=>{},
    fetch:async(url,options={})=>{
      const call={route:url.replace('/api/phone/',''),options,form:options.body?Object.fromEntries(options.body):null};calls.push(call);
      const result=hook?await hook(call,server):await server(call);
      return {ok:!(result.http>=400),status:result.http||200,json:async()=>copy(result.data||result)};
    }
  };
  Object.defineProperty(sandbox,'localStorage',{get(){throw new Error('Control tokens must not persist.');}});
  Object.defineProperty(sandbox,'sessionStorage',{get(){throw new Error('Control tokens must not persist.');}});
  vm.runInContext(source,vm.createContext(sandbox),{filename:'phone/app.js'});await flush();
  const button=dir=>buttons.find(b=>b.dataset.direction===String(dir));
  return {nodes,buttons,button,document,window,calls,intervals,
    get:id=>nodes.get(id),click:id=>nodes.get(id).dispatch('click'),
    advanced:async open=>{nodes.get('advanced').open=open;await nodes.get('advanced').dispatch('toggle');},
    hold:async(dir=0,pointerId=1)=>button(dir).dispatch('pointerdown',{pointerId,button:0,isPrimary:true}),
    up:async(dir=0,pointerId=1)=>button(dir).dispatch('pointerup',{pointerId}),
    crouch:async(pointerId=1)=>nodes.get('crouch').dispatch('pointerdown',{pointerId,button:0,isPrimary:true}),
    uncrouch:async(pointerId=1)=>nodes.get('crouch').dispatch('pointerup',{pointerId}),
    tick:async(ms=350)=>{await intervals.get(ms)();await flush();},
    complete:async()=>{state={...state,hold_active:false,hold_requested:false,cycle_active:false,gesture_active:false,gesture_type:'none',gesture_phase:'off',gesture_id:0,gesture_held:false,gesture_requested:false,stand_active:true,phase:'standing'};await intervals.get(350)();await flush();},
    state:()=>copy(state),setState:delta=>{state={...state,...delta};},hook:fn=>{hook=fn;},snapshots,
    actions:()=>calls.filter(c=>c.route==='action'),
    starts:()=>calls.filter(c=>c.route==='action'&&['hold','preview','stand','hello','crouch'].includes(c.form.action)),
    finishes:()=>calls.filter(c=>c.form?.action==='finish'),
    hide:async()=>{document.hidden=true;await document.dispatch('visibilitychange');},
    show:async()=>{document.hidden=false;await document.dispatch('visibilitychange');},
  };
}
async function ready(changes){const h=await harness(changes);await h.click('claim');return h;}
let passed=0;
async function test(name,fn){await fn();passed++;console.log('PASS '+name);}

(async()=>{
  await test('startup and claim never move; floor has no settings or readiness controls',async()=>{
    const h=await harness();
    assert.equal(h.starts().length,0);
    for(const id of ['cycles','gait','pace','ready','preview-passed'])assert.equal(h.get(id),undefined,id);
    assert.doesNotMatch(html,/<select|type="checkbox"/);
    assert.equal(h.get('advanced').open,false);
    assert.match(html,/<details id="advanced" class="advanced">/);
    assert.match(html,/PHONE REMOTE 12/);
    await h.click('claim');assert.equal(h.starts().length,0);
    assert.equal(h.get('start').hidden,true);assert.equal(h.button(0).disabled,false);
    assert.ok(h.buttons.every(button=>button.attributes['aria-pressed']==='false'));
  });

  await test('pointer down starts selected direction once and captures held pointer',async()=>{
    const h=await ready();const event=await h.hold(-1,42);const c=h.starts()[0];
    assert.equal(event.prevented,true);assert.equal(c.form.action,'hold');assert.equal(c.form.direction,'-1');assert.equal(c.form.pace,'3');assert.equal(c.form.seq,'1');assert.equal(c.form.cycles,undefined);
    assert.equal(c.options.headers['X-Hexa-Phone'],'1');assert.equal(c.options.headers['X-Hexa-Token'],c.form.token);
    assert.equal(h.button(-1).disabled,false);assert.equal(h.button(-1).capture.has(42),true);assert.equal(h.button(0).disabled,true);
    assert.equal(h.button(-1).attributes['aria-pressed'],'true');
    await h.hold(-1,42);await h.button(-1).dispatch('click');assert.equal(h.starts().length,1);
  });
  await test('hold remains requested past five cycles without replaying starts',async()=>{
    const h=await ready();await h.hold();for(let i=1;i<=12;i++){h.setState({cycle_index:i});await h.tick();}
    assert.equal(h.starts().length,1);assert.equal(h.state().hold_requested,true);
    assert.ok(h.calls.filter(c=>c.route==='beat').every(c=>c.form.held_id==='1'));
    assert.match(h.get('run-time').textContent,/no cycle limit/i);
  });
  await test('release finishes once, stops hold refresh immediately, and retains control session',async()=>{
    const h=await ready();await h.hold();await h.up();await h.window.dispatch('pointerup',{pointerId:1});await h.tick();
    assert.equal(h.finishes().length,1);assert.equal(h.finishes()[0].form.seq,'2');assert.equal(h.finishes()[0].form.held_id,'1');
    assert.ok(h.buttons.every(button=>button.attributes['aria-pressed']==='false'));
    assert.equal(h.calls.filter(c=>c.route==='beat').at(-1).form.held_id,undefined);
    assert.equal(h.get('control-title').textContent,'Phone has control');
    assert.match(h.get('activity').textContent,/Returning/);assert.equal(h.button(0).disabled,true);
    await h.complete();assert.equal(h.get('activity').textContent,'Standing hold');assert.equal(h.button(0).disabled,false);
    await h.hold(1);assert.equal(h.starts().at(-1).form.seq,'3');
  });
  await test('no queued direction change while finishing; a new press is required after stand',async()=>{
    const h=await ready();await h.hold();await h.up();await h.hold(2);assert.equal(h.starts().length,1);
    await h.complete();assert.equal(h.starts().length,1);await h.hold(2);assert.equal(h.starts().length,2);
    assert.equal(h.starts()[1].form.direction,'2');
  });
  await test('cancel, capture loss, leaving, outside release, and blur each finish safely',async()=>{
    for(const event of ['pointercancel','lostpointercapture','pointerleave','outside','blur']){
      const h=await ready();await h.hold(0,9);
      if(event==='outside')await h.window.dispatch('pointerup',{pointerId:9});
      else if(event==='blur')await h.window.dispatch('blur');
      else await h.button(0).dispatch(event,{pointerId:9});
      assert.equal(h.finishes().length,1,event);await h.tick();assert.equal(h.calls.at(-1).form.held_id,undefined,event);
    }
  });
  await test('secondary touch and right mouse do not start; unrelated pointer cannot release',async()=>{
    const h=await ready();await h.button(0).dispatch('pointerdown',{pointerId:2,button:0,isPrimary:false});
    await h.button(0).dispatch('pointerdown',{pointerId:3,button:2,isPrimary:true});assert.equal(h.starts().length,0);
    await h.hold(0,1);await h.up(0,2);assert.equal(h.finishes().length,0);await h.up();assert.equal(h.finishes().length,1);
    assert.match(css,/touch-action\s*:\s*none/);assert.match(css,/-webkit-touch-callout\s*:\s*none/);
  });
  await test('captured pointer sliding off any edge finishes without relying on pointerleave',async()=>{
    for(const [clientX,clientY] of [[9,50],[110,50],[50,19],[50,100]]){
      const h=await ready();await h.hold(0,7);
      await h.button(0).dispatch('pointermove',{pointerId:8,buttons:1,clientX,clientY});
      assert.equal(h.finishes().length,0,'unrelated touch');
      await h.button(0).dispatch('pointermove',{pointerId:7,buttons:1,clientX:50,clientY:50});
      assert.equal(h.finishes().length,0,'inside held button');
      await h.button(0).dispatch('pointermove',{pointerId:7,buttons:1,clientX,clientY});
      assert.equal(h.finishes().length,1);
      assert.equal(h.button(0).capture.has(7),false);
      await h.button(0).dispatch('pointermove',{pointerId:7,buttons:1,clientX:50,clientY:50});
      await h.up(0,7);await h.tick();
      assert.equal(h.finishes().length,1);assert.equal(h.starts().length,1);
      assert.equal(h.calls.at(-1).form.held_id,undefined);
    }
  });
  await test('pointer move with no button held recovers a missed pointerup',async()=>{
    const h=await ready();await h.hold(0,7);
    await h.button(0).dispatch('pointermove',{pointerId:7,buttons:0,clientX:50,clientY:50});
    assert.equal(h.finishes().length,1);await h.tick();assert.equal(h.calls.at(-1).form.held_id,undefined);
  });
  await test('keyboard holds are single starts; key repeat is ignored and global keyup finishes',async()=>{
    for(const key of [' ','Enter']){
      const h=await ready();await h.button(0).dispatch('keydown',{key,repeat:false});
      await h.button(0).dispatch('keydown',{key,repeat:true});assert.equal(h.starts().length,1);
      await h.window.dispatch('keyup',{key:'x'});assert.equal(h.finishes().length,0);
      await h.window.dispatch('keyup',{key});assert.equal(h.finishes().length,1);
    }
  });
  await test('release arriving before start consumes newer sequence; stale start is not retried or stopped',async()=>{
    const h=await ready(),gate=deferred();
    h.hook(async(c,next)=>{if(c.form?.action==='hold'){await gate.promise;}return next(c);});
    await h.hold();assert.equal(h.starts().length,1);await h.up();assert.equal(h.finishes().length,1);
    gate.resolve();await flush();assert.equal(h.state().hold_active,false);assert.equal(h.state().armed,false);
    assert.equal(h.actions().filter(c=>c.form.action==='stop').length,0);assert.equal(h.button(0).disabled,false);
    await h.tick();assert.equal(h.calls.at(-1).form.held_id,undefined);
  });
  await test('delayed successful start response after finish cannot restore held refresh',async()=>{
    const h=await ready(),gate=deferred();let response;
    h.hook(async(c,next)=>{if(c.form?.action==='hold'){response=await next(c);return gate.promise;}return next(c);});
    await h.hold();await h.up();gate.resolve(response);await flush();await h.tick();
    assert.equal(h.state().hold_requested,false);assert.equal(h.calls.at(-1).form.held_id,undefined);
    assert.match(h.get('activity').textContent,/Returning/);await h.complete();assert.equal(h.button(0).disabled,false);
  });
  await test('late heartbeat cannot overwrite a newer finish state',async()=>{
    const h=await ready(),gate=deferred();let old;
    await h.hold();h.hook(async(c,next)=>{if(c.route==='beat'){old=await next(c);return gate.promise;}return next(c);});
    const beat=h.tick();await flush();await h.up();gate.resolve(old);await beat;
    assert.match(h.get('activity').textContent,/Returning/);h.hook(null);await h.tick();assert.equal(h.calls.at(-1).form.held_id,undefined);
  });
  await test('server hold-refresh expiry removes pressed state without replaying start',async()=>{
    const h=await ready();await h.hold();h.setState({hold_requested:false});await h.tick();
    assert.match(h.get('activity').textContent,/Returning/);await h.tick();assert.equal(h.calls.at(-1).form.held_id,undefined);
    await h.complete();assert.equal(h.starts().length,1);
  });
  await test('preview stays finite without setup confirmations',async()=>{
    const h=await ready();await h.advanced(true);await h.click('mode-preview');
    await h.button(2).dispatch('click');await h.hold(2);assert.equal(h.starts().length,0);
    await h.click('start');const c=h.starts()[0].form;
    assert.equal(c.action,'preview');assert.equal(c.cycles,'1');assert.equal(c.direction,'2');
    assert.equal(c.gait,'2');assert.equal(c.pace,'3');assert.equal(c.pace_checked,undefined);
    assert.match(h.get('finish-info').textContent,/Releases/);
    h.setState({cycle_active:false,armed:false,off_confirmed:true});await h.tick();
    await h.click('mode-floor');assert.equal(h.get('start').hidden,true);assert.equal(h.button(0).disabled,false);
  });
  await test('closing Advanced restores idle hold controls without starting movement',async()=>{
    const h=await ready();await h.advanced(true);await h.click('mode-preview');
    assert.equal(h.get('start').hidden,false);await h.advanced(false);
    assert.equal(h.get('start').hidden,true);assert.equal(h.starts().length,0);
    assert.ok(h.buttons.every(button=>button.attributes['aria-pressed']==='false'));
    await h.hold(3);assert.equal(h.starts()[0].form.action,'hold');
  });
  await test('closing Advanced during preview cannot start or interrupt a run and restores hold controls after it',async()=>{
    const h=await ready();await h.advanced(true);await h.click('mode-preview');await h.click('start');
    await h.advanced(false);await h.hold(2);assert.equal(h.starts().length,1);
    h.setState({cycle_active:false,armed:false,off_confirmed:true});await h.tick();
    assert.equal(h.get('start').hidden,true);assert.equal(h.starts().length,1);
    await h.hold(2);assert.equal(h.starts()[1].form.action,'hold');
  });

  await test('standing hold allows later press without another readiness confirmation',async()=>{
    const h=await ready();await h.click('stand');assert.equal(h.starts()[0].form.action,'stand');
    assert.equal(h.get('stand').disabled,true);await h.hold();assert.equal(h.starts()[1].form.action,'hold');
  });
  await test('every held direction uses the same rapid coordinated gait',async()=>{
    const h=await ready();
    for(const direction of [0,1,-1,2,3,4]){
      await h.hold(direction);const c=h.starts().at(-1).form;
      assert.equal(c.action,'hold');assert.equal(c.direction,String(direction));
      assert.equal(c.gait,'2');assert.equal(c.pace,'3');assert.equal(c.pace_checked,undefined);assert.equal(c.cycles,undefined);
      await h.up(direction);await h.complete();
    }
    assert.equal(h.starts().length,6);
  });

  await test('all six supported previews use fixed rapid coordinated gait',async()=>{
    for(const direction of [0,1,-1,2,3,4]){
      const h=await ready();await h.advanced(true);await h.click('mode-preview');await h.button(direction).dispatch('click');await h.click('start');
      const c=h.starts()[0].form;assert.equal(c.action,'preview');assert.equal(c.direction,String(direction));
      assert.equal(c.gait,'2');assert.equal(c.pace,'3');assert.equal(c.cycles,'1');assert.equal(c.pace_checked,undefined);
      assert.equal(h.get('gait-info').textContent,'Latest coordinated gait in all six directions.');
    }
  });

  await test('Stop revokes session immediately and a late start response never re-enables it',async()=>{
    const h=await ready(),gate=deferred();let response;
    h.hook(async(c,next)=>{if(c.form?.action==='hold'){response=await next(c);return gate.promise;}return next(c);});
    await h.hold();await h.click('stop');gate.resolve(response);await flush();
    assert.equal(h.button(0).disabled,true);assert.equal(h.get('control-title').textContent,'Connect to your robot');
    await h.tick();assert.equal(h.starts().length,1);assert.equal(h.calls.filter(c=>c.route==='claim').length,1);
  });
  await test('Stop is available without ownership and never reclaims automatically',async()=>{
    const h=await harness();await h.click('stop');assert.equal(h.actions()[0].form.action,'stop');
    await h.click('claim');await h.hold();await h.click('stop');await h.tick();await h.tick(1200);
    assert.equal(h.calls.filter(c=>c.route==='claim').length,1);assert.match(h.get('notice').textContent,/confirmed off/);
  });
  await test('leaving during pending claim revokes the late token',async()=>{
    const h=await harness(),gate=deferred();let response;
    h.hook(async(c,next)=>{if(c.route==='claim'){response=await next(c);return gate.promise;}return next(c);});
    const claim=h.click('claim');await flush();await h.hide();gate.resolve(response);await claim;
    assert.equal(h.starts().length,0);assert.ok(h.actions().some(c=>c.form.token===response.token));await h.show();assert.equal(h.button(0).disabled,true);
  });
  await test('page hiding/pagehide/offline each Stop and never resume',async()=>{
    for(const event of ['hidden','pagehide','offline']){
      const h=await ready();await h.hold();if(event==='hidden')await h.hide();else await h.window.dispatch(event);
      assert.equal(h.actions().at(-1).form.action,'stop');
      await h.show();await h.window.dispatch('online');await h.tick();assert.equal(h.starts().length,1);
    }
  });
  await test('failed start, release or heartbeat sends Stop and forgets control',async()=>{
    for(const route of ['hold','finish','beat']){
      const h=await ready();if(route!=='hold')await h.hold();
      h.hook((c,next)=>{if(c.form?.action===route||c.route===route)throw new Error('Wi-Fi unavailable');return next(c);});
      if(route==='hold')await h.hold();else if(route==='finish')await h.up();else await h.tick();await flush();
      assert.equal(h.actions().at(-1).form.action,'stop',route);assert.equal(h.button(0).disabled,true,route);
    }
  });
  await test('controller fault or ownership loss revokes control token',async()=>{
    const h=await ready();await h.hold();h.setState({owner:'none',fault:true,off_confirmed:false});await h.tick();
    assert.equal(h.button(0).disabled,true);assert.equal(h.get('claim').disabled,true);assert.equal(h.get('stop').disabled,false);
    const count=h.calls.length;await h.tick();assert.equal(h.calls.length,count);
  });
  await test('USB ownership, incomplete calibration and hidden page cannot hold',async()=>{
    const usb=await harness({owner:'usb',armed:true,off_confirmed:false});assert.equal(usb.get('claim').disabled,true);
    for(const changes of [{ready:false}]){
      const h=await ready(changes);await h.hold();assert.equal(h.starts().length,0);
    }
    const h=await ready();h.document.hidden=true;await h.hold();assert.equal(h.starts().length,0);
  });
  await test('mismatched walking firmware fails clearly without legacy fallback',async()=>{
    for(const changes of [{drive_version:4},{drive_version:5},{drive_version:6},{drive_version:7},{drive_version:8},{drive_version:9},{hold_version:1},{drive_version:10},{drive_version:11},{drive_version:13},{hold_version:3},{gesture_version:0},{gesture_version:2},{count:15}]){
      const h=await harness(changes);
      assert.equal(h.get('connection').textContent,'Update required');
      assert.match(h.get('control-detail').textContent,/drive version 12, hold version 2 and gesture version 1/);
      assert.equal(h.get('claim').disabled,true);
      await h.click('claim');await h.hold();
      assert.equal(h.calls.filter(c=>c.route==='claim').length,0);
      assert.equal(h.starts().length,0);
    }
  });

  await test('Hello is one tap and one wave, blocks other starts, then permits walking from stand',async()=>{
    const h=await ready();
    const repeat=await h.get('hello').dispatch('keydown',{key:'Enter',repeat:true});assert.equal(repeat.prevented,true);
    await h.click('hello');
    assert.equal(h.starts().length,1);assert.equal(h.starts()[0].form.action,'hello');
    assert.equal(h.starts()[0].form.cycles,undefined);assert.equal(h.state().cycle_active,false);
    assert.equal(h.state().gesture_type,'hello');assert.equal(h.state().gesture_held,false);
    assert.equal(h.get('hello').disabled,true);assert.equal(h.get('crouch').disabled,true);
    assert.ok(h.buttons.every(button=>button.disabled));assert.equal(h.get('stand').disabled,true);
    assert.equal(h.get('stop').disabled,false);assert.match(h.get('activity').textContent,/left-front wave/);
    await h.click('hello');await h.crouch();await h.hold();await h.click('stand');
    for(const gesture_phase of ['neutral','lift','hold','wave','lower']){h.setState({gesture_phase});await h.tick();}
    assert.equal(h.starts().length,1);assert.ok(h.calls.filter(c=>c.route==='beat').every(c=>c.form.held_id===undefined));
    await h.complete();await h.tick();assert.equal(h.starts().length,1);
    assert.equal(h.get('activity').textContent,'Standing hold');assert.equal(h.get('hello').disabled,false);
    await h.hold(0);assert.equal(h.starts().at(-1).form.action,'hold');
  });
  await test('Crouch captures and refreshes one held gesture through repeated rise/return phases',async()=>{
    const h=await ready();await h.crouch(20);
    const start=h.starts()[0].form;
    assert.equal(start.action,'crouch');assert.equal(start.seq,'1');assert.equal(start.cycles,undefined);assert.equal(start.direction,undefined);
    assert.equal(h.state().cycle_active,false);assert.equal(h.state().gesture_held,true);
    assert.equal(h.get('crouch').disabled,false);assert.equal(h.get('crouch').capture.has(20),true);
    assert.equal(h.get('crouch').attributes['aria-pressed'],'true');assert.equal(h.get('hello').disabled,true);
    await h.crouch(20);await h.click('crouch');await h.hold();await h.click('hello');
    for(let i=0;i<12;i++){h.setState({gesture_phase:i%2?'return':'rise'});await h.tick();}
    assert.equal(h.starts().length,1);assert.equal(h.state().gesture_requested,true);
    assert.ok(h.calls.filter(c=>c.route==='beat').every(c=>c.form.held_id==='1'));
    await h.uncrouch(20);await h.window.dispatch('pointerup',{pointerId:20});await h.tick();
    assert.equal(h.finishes().length,1);assert.equal(h.finishes()[0].form.held_id,'1');assert.equal(h.finishes()[0].form.seq,'2');
    assert.equal(h.get('crouch').capture.has(20),false);assert.equal(h.get('crouch').attributes['aria-pressed'],'false');
    assert.equal(h.calls.at(-1).form.held_id,undefined);assert.equal(h.state().gesture_requested,false);
    assert.equal(h.get('crouch').disabled,true);assert.match(h.get('activity').textContent,/Returning/);
    await h.complete();assert.equal(h.get('crouch').disabled,false);assert.equal(h.get('activity').textContent,'Standing hold');
  });
  await test('walking, Crouch, and Hello are exclusive, including between release and neutral',async()=>{
    const h=await ready();await h.hold();await h.crouch();await h.click('hello');assert.equal(h.starts().length,1);
    await h.up();await h.crouch();await h.click('hello');assert.equal(h.starts().length,1);
    await h.complete();await h.crouch();assert.equal(h.starts().length,2);
    await h.uncrouch();await h.hold();await h.click('hello');assert.equal(h.starts().length,2);
    await h.complete();await h.click('hello');assert.equal(h.starts().length,3);
    await h.crouch();await h.hold();assert.equal(h.starts().length,3);
  });
  await test('Crouch release handles capture cancellation, slide-off, blur and keyboard without a queued restart',async()=>{
    for(const event of ['pointerup','pointercancel','lostpointercapture','pointerleave','outside','blur','slide','missed-up']){
      const h=await ready();await h.crouch(9);
      if(event==='outside')await h.window.dispatch('pointerup',{pointerId:9});
      else if(event==='blur')await h.window.dispatch('blur');
      else if(event==='slide')await h.get('crouch').dispatch('pointermove',{pointerId:9,buttons:1,clientX:110,clientY:50});
      else if(event==='missed-up')await h.get('crouch').dispatch('pointermove',{pointerId:9,buttons:0,clientX:50,clientY:50});
      else await h.get('crouch').dispatch(event,{pointerId:9});
      assert.equal(h.finishes().length,1,event);await h.tick();assert.equal(h.calls.at(-1).form.held_id,undefined,event);
      await h.get('crouch').dispatch('pointermove',{pointerId:9,buttons:1,clientX:50,clientY:50});
      await h.complete();assert.equal(h.starts().length,1,event);
    }
    for(const key of [' ','Enter']){
      const h=await ready();await h.get('crouch').dispatch('keydown',{key,repeat:false});
      await h.get('crouch').dispatch('keydown',{key,repeat:true});assert.equal(h.starts().length,1);
      await h.window.dispatch('keyup',{key});assert.equal(h.finishes().length,1);
    }
    const h=await ready();await h.get('crouch').dispatch('pointerdown',{pointerId:2,button:0,isPrimary:false});
    await h.get('crouch').dispatch('pointerdown',{pointerId:3,button:2,isPrimary:true});assert.equal(h.starts().length,0);
    await h.crouch(1);await h.uncrouch(2);assert.equal(h.finishes().length,0);
  });
  await test('Crouch released before its start reaches the server never starts or refreshes later',async()=>{
    const h=await ready(),gate=deferred();
    h.hook(async(c,next)=>{if(c.form?.action==='crouch')await gate.promise;return next(c);});
    await h.crouch();await h.uncrouch();assert.equal(h.finishes()[0].form.held_id,'1');
    gate.resolve();await flush();await h.tick();
    assert.equal(h.state().gesture_active,false);assert.equal(h.state().armed,false);
    assert.equal(h.calls.at(-1).form.held_id,undefined);assert.equal(h.get('crouch').disabled,false);
    assert.equal(h.actions().filter(c=>c.form.action==='stop').length,0);
  });
  await test('Crouch delayed start and heartbeat responses cannot revive a released gesture',async()=>{
    for(const delayed of ['start','beat']){
      const h=await ready(),gate=deferred();let response,pending;
      h.hook(async(c,next)=>{if((delayed==='start'&&c.form?.action==='crouch')||(delayed==='beat'&&c.route==='beat')){response=await next(c);return gate.promise;}return next(c);});
      await h.crouch();if(delayed==='beat'){pending=h.tick();await flush();}
      await h.uncrouch();gate.resolve(response);if(pending)await pending;await flush();h.hook(null);await h.tick();
      assert.equal(h.state().gesture_requested,false,delayed);assert.equal(h.calls.at(-1).form.held_id,undefined,delayed);
      assert.match(h.get('activity').textContent,/Returning/);await h.complete();assert.equal(h.get('crouch').disabled,false);
    }
  });
  await test('Crouch expiry or a different held ID revokes refresh without reusing or finishing that ID',async()=>{
    for(const changes of [{gesture_requested:false},{gesture_id:98}]){
      const h=await ready();await h.crouch();h.setState(changes);await h.tick();
      assert.equal(h.get('crouch').attributes['aria-pressed'],'false');assert.equal(h.get('crouch').capture.has(1),false);
      await h.tick();assert.equal(h.calls.at(-1).form.held_id,undefined);
      await h.uncrouch();assert.equal(h.finishes().length,0);assert.equal(h.starts().length,1);
      await h.complete();await h.crouch();assert.equal(h.starts().at(-1).form.seq,'2');
      await h.uncrouch();assert.equal(h.finishes().at(-1).form.held_id,'2');
    }
  });
  await test('Stop cancels either gesture and ignores its late start response',async()=>{
    for(const action of ['hello','crouch']){
      const h=await ready(),gate=deferred();let response,pending;
      h.hook(async(c,next)=>{if(c.form?.action===action){response=await next(c);return gate.promise;}return next(c);});
      if(action==='hello'){pending=h.click('hello');await flush();}else await h.crouch();
      await h.click('stop');gate.resolve(response);if(pending)await pending;await flush();
      assert.equal(h.state().gesture_active,false);assert.equal(h.state().off_confirmed,true);
      assert.equal(h.get('crouch').disabled,true);assert.equal(h.get('hello').disabled,true);
      assert.equal(h.get('control-title').textContent,'Connect to your robot');
      await h.tick();assert.equal(h.starts().length,1);
    }
  });
  await test('Crouch hidden, offline and unconfirmed release use Stop rather than automatic resume',async()=>{
    for(const event of ['hidden','offline','release-failure','beat-failure']){
      const h=await ready();await h.crouch();
      if(event==='hidden')await h.hide();else if(event==='offline')await h.window.dispatch('offline');
      else {h.hook((c,next)=>{if((event==='release-failure'&&c.form?.action==='finish')||(event==='beat-failure'&&c.route==='beat'))throw new Error('Lost connection');return next(c);});if(event==='release-failure')await h.uncrouch();else await h.tick();}
      assert.equal(h.actions().at(-1).form.action,'stop',event);assert.equal(h.state().gesture_active,false,event);
      assert.equal(h.get('crouch').disabled,true,event);await h.show();await h.window.dispatch('online');assert.equal(h.starts().length,1,event);
    }
  });
  await test('controller-reported gesture blocks controls even without a local pressed button',async()=>{
    const h=await ready();h.setState({gesture_active:true,gesture_type:'crouch',gesture_phase:'rise',gesture_id:90,gesture_held:true,gesture_requested:true,cycle_active:false});await h.tick();
    await h.hold();await h.crouch();await h.click('hello');await h.click('stand');assert.equal(h.starts().length,0);
    assert.equal(h.get('stop').disabled,false);await h.click('stop');assert.equal(h.state().gesture_active,false);
  });

  console.log(`${passed} phone UI groups passed`);
})().catch(error=>{console.error(error);process.exitCode=1;});
