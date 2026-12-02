'use strict';
const $ = id => document.getElementById(id);
const key = document.querySelector('meta[name="hexa-key"]').content;
const legs = ['Right front','Right middle','Right rear','Left front','Left rear','Left middle'];
const roles = ['Hip','Thigh','Knee'];
const maneuverName = mode => ({'0':'Walk forward','1':'Turn left','-1':'Turn right','2':'Move backward','3':'Sidestep left','4':'Sidestep right'}[String(mode)] || 'Maneuver');
const DRIVE_VERSION = 12;
const driveGaitName = gait => ['Legacy single-leg crawl','Legacy brief forward overlap','Coordinated leg pairs'][Number(gait)] || 'Unknown gait';
const drivePaceName = pace => ['Checked pace','Faster trial','Quick trial','Rapid trial'][pace] || 'Unknown pace';
const selectedDrivePace = () => Number($('driveGait').value)===2 ? 3 : Number($('drivePace').value);
function driveDurationMs(direction, pace, cycles, gait = 0) {
  if(gait === 2 || direction === 0) {
    const gaitProfile=snapshot.drive_profiles?.[String(gait)];
    const profile=gait===2?gaitProfile?.directions?.[String(direction)]:gaitProfile, timing=profile?.paces?.[pace];
    if(gaitProfile?.version!==DRIVE_VERSION || profile?.version!==DRIVE_VERSION ||
       (gait===2&&(gaitProfile.trajectory_version!==7||profile.trajectory_version!==7)) || !timing ||
       ![profile.pause_ms,timing.interval_ms,timing.sample_count,timing.repeat_sample_count].every(Number.isFinite)) return null;
    return 2*profile.pause_ms+(timing.sample_count+(cycles-1)*timing.repeat_sample_count)*timing.interval_ms;
  }
  const rapid=pace===3, samples=rapid?233:428;
  const seam=Math.abs(direction)===1?(rapid?3:4):(rapid?4:7);
  return 2000+(cycles*samples-(cycles-1)*seam)*[50,40,20,20][pace];
}
let snapshot = {mode:'disconnected',state:null,epoch:0,install:{running:false}}, busy = false, toastTimer;
let polling = false, pulsing = false;
const buttons = [];
function element(tag, cls, text) { const e=document.createElement(tag); if(cls)e.className=cls; if(text!==undefined)e.textContent=text; return e; }
for (let leg=0;leg<6;leg++) {
  const card=element('div','leg-card'), head=element('button','leg-heading');
  head.append(element('span','',legs[leg]),element('small','',leg===5?'0x60':'0x40'));
  head.addEventListener('click',()=>act('select',{id:leg*3}));
  const rows=element('div','joint-rows');
  for(let joint=0;joint<3;joint++) {
    const id=leg*3+joint, b=element('button','joint-row'), title=element('span');
    title.append(element('span','leg-mark'),document.createTextNode(roles[joint]));
    b.append(title,element('small','',`CH ${id<15?id:id-15}`));
    b.addEventListener('click',()=>act('select',{id})); rows.append(b); buttons.push(b);
  }
  card.append(head,rows); $('legList').append(card);
}
function toast(text,error=false) {clearTimeout(toastTimer);$('toast').textContent=text;$('toast').className='toast'+(error?' error':'');$('toast').hidden=false;toastTimer=setTimeout(()=>$('toast').hidden=true,error?6500:3500);}
async function api(path, data) {
  const response = await fetch(path,{method:data?'POST':'GET',headers:{'X-Hexa-Key':key,...(data?{'Content-Type':'application/json'}:{})},body:data?JSON.stringify(data):undefined,cache:'no-store'});
  const result=await response.json();
  if(!response.ok){if(result.snapshot)update(result.snapshot);throw new Error(result.error||'Request failed');}
  return result;
}
function resetDriveChecks() { for(const id of ['driveSupported','driveChecked','drivePaceChecked','driveCatch']) $(id).checked=false; }
function update(next) {
  if(next.epoch<snapshot.epoch)return;
  const visual=s=>JSON.stringify({...s,state:s.state?{...s.state,seq:0}:null});
  const changed=visual(next)!==visual(snapshot);
  if(snapshot.mode!==next.mode){$('supported').checked=false;$('powerOff').checked=false;$('floorSteps').checked=false;$('floorCatch').checked=false;$('crawlChecked').checked=false;$('crawlCatch').checked=false;$('repeatChecked').checked=false;$('repeatCatch').checked=false;}
  if(snapshot.mode!==next.mode || snapshot.state?.count!==next.state?.count || JSON.stringify(snapshot.state?.joints)!==JSON.stringify(next.state?.joints)){$('turnChecked').checked=false;$('turnCatch').checked=false;resetDriveChecks();}
  snapshot=next; if(changed)render();
}
async function act(action,args={}) {
  if(busy && action!=='stop')return;
  if(action!=='stop')busy=true;render();
  try {
    const result=await api('/api/action',{action,epoch:snapshot.epoch,...args});update(result);
    if(action==='stop')toast(result.mode==='lost'?'Stop is unconfirmed. Disconnect servo power.':result.mode==='disconnected'?'No controller connected; no command was sent.':'Servo signals disabled.');
    if(action==='record')toast(args.what==='center'?'Center saved. Check and record its limits again.':args.what==='identity'?'Joint identity confirmed.':'Calibration saved.');
    if(action==='direction')toast('Observed direction saved.');
    if(action==='demo')toast('Demo active. No USB connection or motor movement.');
    if(action==='export_file')toast('Calibration exported to Downloads.');
  } catch(e){toast(e.message,true);} finally{if(action==='floor_trial')$('floorCatch').checked=false;if(action==='crawl_trial')$('crawlCatch').checked=false;if(action==='repeat_walk')$('repeatCatch').checked=false;if(action==='turn_floor')$('turnCatch').checked=false;if(action==='drive_floor')$('driveCatch').checked=false;busy=false;render();}
}
function render() {
  const s=snapshot.state, phoneOwned=s?.control_owner==='phone', connected=!!s && ['demo','hardware'].includes(snapshot.mode), active=connected&&s.armed, allActive=active&&s.all_active, cycleActive=active&&s.cycle_active, standActive=active&&s.stand_active, idle=active&&!phoneOwned&&!allActive&&!cycleActive&&!standActive&&!s.moving&&!s.fault&&!busy;
  const selected=s?.selected??0, leg=Math.floor(selected/3), role=selected%3, j=s?.joints[selected], count=s?.count??15;
  $('jointTitle').replaceChildren(document.createTextNode(legs[leg]+' '),element('span','','/ '+roles[role]));
  $('jointAddress').textContent=`PCA9685 · ${selected<15?'0x40':'0x60'} · Channel ${selected<15?selected:selected-15}`;
  $('connectionBadge').textContent=snapshot.mode==='demo'?'Demo mode':snapshot.mode==='hardware'?'USB connected':snapshot.mode==='lost'?'Link lost':'Disconnected';
  $('connectionBadge').className='badge '+(snapshot.mode==='demo'?'demo':snapshot.mode==='hardware'?'active':snapshot.mode==='lost'?'fault':'');
  $('outputBadge').textContent=s?.fault?'Controller fault':snapshot.mode==='lost'?'Stop unconfirmed':!connected?'Not connected':allActive?`Holding all ${count} servos`:active?(s.moving?'Moving one joint':'Holding one joint'):'Outputs off';
  $('outputBadge').className='badge '+(s?.fault||snapshot.mode==='lost'?'fault':active?'active':'');
  const msg=snapshot.error|| (s?.fault?s.message: snapshot.install.running?snapshot.install.message:snapshot.mode==='demo'?'DEMO · Simulated servos. Try the controls freely; nothing is sent to the robot.':snapshot.mode==='hardware'?(active?'One joint is powered. Stop releases holding torque; keep the robot and leg supported.':'Outputs disabled. Reconnect the 5 V servo supply with the robot and test leg supported before starting a joint.'):'Choose Demo to explore, or connect your ESP32 with servo power disconnected.');
  $('banner').textContent=allActive&&!s.fault&&!snapshot.error?`${snapshot.mode==='demo'?'DEMO · ':''}All ${count} servos commanded to saved neutral. Five-second hold, then automatic release. Keep the body supported.`:msg;$('banner').className='banner '+(snapshot.error||s?.fault?'fault':snapshot.mode==='demo'?'demo':'');
  const cyclePhases={neutral:'Establishing neutral',bend:'Bending slowly',crouch:'Holding the bend',lift:'Lifting the foot',swing:'Swinging forward',lower:'Lowering the foot',return:'Returning to neutral',finish:'Holding neutral',weight_shift:'Shifting weight',advance:'Advancing the body',overlap:'Overlapping forward steps'};
  if(s?.cycle_turn){cyclePhases.swing='Placing the foot';cyclePhases.advance=Math.abs(s.cycle_turn)===1?'Rotating the body':'Moving the body';}
  const pairedDrive=!!s?.cycle_drive&&s.drive_gait===2;
  const pairedLegs=pairedDrive?[[0,4],[3,2],[1,5]].find(pair=>pair.includes(s.cycle_leg)):null;
  const pairName=pairedLegs?pairedLegs.map(index=>legs[index]).join(' + '):'';
  if(pairedDrive) Object.assign(cyclePhases,{lift:'Lifting both feet',swing:'Swinging both feet',lower:'Lowering both feet',overlap:'Moving coordinated leg pairs'});
  if(cycleActive&&!s.fault&&!snapshot.error){
    $('outputBadge').textContent=cyclePhases[s.cycle_phase];
    const scope=s.cycle_drive?`${maneuverName(s.cycle_turn)} ${s.drive_hold?'floor run':'preview'} · ${driveGaitName(s.drive_gait)} · cycle ${s.repeat_index}${s.repeat_total?' of '+s.repeat_total:' · held from phone'}`:s.cycle_turn?`${maneuverName(s.cycle_turn)} ${s.turn_hold?'floor trial':'preview'}${s.cycle_leg>=0?' · '+legs[s.cycle_leg]:''}`:s.cycle_repeat?`Walking · cycle ${s.repeat_index}${s.repeat_total?' of '+s.repeat_total:' · held from phone'}`:s.cycle_front_lift?'Front thighs · lift check':s.cycle_forward?(snapshot.crawl_trial_active?'Forward crawl floor trial':'Forward crawl preview')+(s.cycle_leg>=0?' · '+legs[s.cycle_leg]:''):s.cycle_sequence?(snapshot.floor_trial_active?'Five-leg floor trial':'Five-leg supported sequence')+(s.cycle_leg>=0?' · '+legs[s.cycle_leg]:''):s.cycle_step?legs[s.cycle_leg]+' supported step':s.cycle_leg>=0?legs[s.cycle_leg]+' lift & return':'All-leg bend & return';
    const willHold=s.cycle_drive?s.drive_hold:(s.cycle_repeat||s.turn_hold);
    const floorMotion=s.cycle_drive?s.drive_hold:(snapshot.floor_trial_active||snapshot.crawl_trial_active||s.cycle_repeat||s.turn_hold);
    $('banner').textContent=`${snapshot.mode==='demo'?'DEMO · ':''}${scope}${pairName?' · '+pairName:''}: ${cyclePhases[s.cycle_phase].toLowerCase()} · All ${count} servos powered. ${floorMotion?'Keep the catch directly beneath the body':'Keep the body supported'}; ${willHold?'standing hold at the end':'automatic release at the end'}.`;
  }
  if(standActive&&!s.fault&&!snapshot.error){
    $('outputBadge').textContent=`Holding ${count} servos at neutral`;
    $('banner').textContent=`${snapshot.mode==='demo'?'DEMO · ':''}Standing hold active. Keep this app visible. Support the body before Stop; a lost connection also releases all joints.`;
  }
  $('pulseValue').textContent=connected?s.current:'—';
  $('pulseTime').textContent=connected?`${Math.round(s.current*122/25)} μs nominal${active?'':' · outputs disabled'}`:'Select Demo or connect';
  const capLow=s?.range_min??(connected?300:150), capHigh=s?.range_max??(connected?450:500);
  $('extendedLabel').textContent=`Allow wider movement · ${capLow}–${capHigh} ticks`;
  const center=j?.center??375, lo=s?.extended||cycleActive?capLow:Math.min(350,center), hi=s?.extended||cycleActive?capHigh:Math.max(400,center);
  const percent=v=>Math.min(100,Math.max(0,(v-lo)/(hi-lo)*100));
  $('rangeLow').textContent=lo;$('rangeHigh').textContent=hi;$('rangeCenter').textContent='CENTER '+center;
  $('centerMarker').style.left=percent(center)+'%';$('positionMarker').style.left=percent(connected?s.current:center)+'%';
  const lower=j&&(j.flags&4)?Math.max(lo,j.low):lo, upper=j&&(j.flags&8)?Math.min(hi,j.high):hi;
  $('savedRange').style.left=percent(lower)+'%';$('savedRange').style.width=(percent(upper)-percent(lower))+'%';
  document.querySelectorAll('[data-delta]').forEach(b=>{const target=s?.current+Number(b.dataset.delta);b.disabled=!idle||target<lower||target>upper;});
  $('armBtn').disabled=!connected||active||s?.fault||busy||(snapshot.mode==='hardware'&&!$('supported').checked);
  $('armBtn').textContent=active?'●  Servo active':'▶  Start this servo';
  const centersReady=connected&&s.joints.slice(0,count).every(item=>(item.flags&3)===3);
  $('neutralAllBtn').textContent=allActive?`● All ${count} holding neutral…`:`▶ All ${count} servos to neutral · 5 seconds`;
  $('neutralAllBtn').disabled=!connected||!s.neutral_all_supported||!centersReady||active||s.fault||busy||(snapshot.mode==='hardware'&&!$('supported').checked);
  $('neutralAllHint').textContent=!connected?'Connect to check saved centers.':!s.neutral_all_supported?'Install the updated firmware with servo power disconnected to enable this command.':allActive?'All installed channels hold their individual saved centers. STOP releases them immediately.':!centersReady?'Confirm identity and save a center for every installed joint first.':active?'Stop the selected servo before starting the combined check.':s.message==='All-neutral check finished; outputs disabled'?'Check finished. All signals are off; saved calibration is unchanged.':`${count} saved centers ready. Check the support box above, then start when ready. The missing leg is excluded when five legs are selected.`;
  const canCycle=(chosenLeg=-1,larger=false)=>connected&&s.joints.slice(0,count).every((item,i)=>{
    const bends=chosenLeg<0||Math.floor(i/3)===chosenLeg;
    const target=item.center+(bends?[0,larger?60:30,15][i%3]*item.direction:0), margin=bends&&i%3?5:0;
    return item.flags===15&&item.direction!==0&&target>=capLow&&target<=capHigh&&target>=item.low+margin&&target<=item.high-margin;
  });
  const cycleReady=canCycle();
  $('cycleBtn').textContent=cycleActive&&s.cycle_leg<0&&!s.cycle_sequence&&!s.cycle_forward&&!s.cycle_front_lift?`● ${cyclePhases[s.cycle_phase]}…`:'▶ Run supported bend & return';
  $('cycleBtn').disabled=!connected||!s.cycle_supported||!cycleReady||active||s.fault||busy||(snapshot.mode==='hardware'&&!$('supported').checked);
  $('cycleHint').textContent=!connected?'Connect to check calibration.':!s.cycle_supported?'Install the updated firmware with servo power disconnected to enable this check.':cycleActive?'STOP releases all joints immediately. Calibration controls are locked during this check.':!cycleReady?'Every installed joint needs identity, center, direction and both limits, with room for this bend.':active?'Stop active outputs before starting this check.':s.message.startsWith('Supported cycle finished')?'Finished at neutral. All signals are off; calibration is unchanged.':`${count} calibrated joints ready. Thighs move 30 ticks toward up; knees 15 ticks toward inward, then return. These are pulse changes, not measured angles.`;
  const frontLiftActive=cycleActive&&s.cycle_front_lift;
  const frontLiftReady=connected&&s.joints.slice(0,count).every((item,i)=>{
    const lifts=i===1||i===10, target=item.center+(lifts?70*item.direction:0), margin=lifts?5:0;
    return item.flags===15&&[-1,1].includes(item.direction)&&target>=capLow&&target<=capHigh&&target>=item.low+margin&&target<=item.high-margin;
  });
  $('frontLiftBtn').textContent=frontLiftActive?`● Front thighs: ${cyclePhases[s.cycle_phase].toLowerCase()}…`:'▶ Both front thighs · lift check · 17 s';
  $('frontLiftBtn').disabled=!connected||!s.front_lift_supported||!frontLiftReady||active||s.fault||busy||(snapshot.mode==='hardware'&&!$('supported').checked);
  $('frontLiftHint').textContent=!connected?'Connect to check calibration.':!s.front_lift_supported?'Install the front-thigh update with servo power disconnected.':frontLiftActive?'Watch the two front rubber foot tips relative to the body. Knees and all other joints hold neutral.':!frontLiftReady?'Complete calibration and leave room for 70 ticks inside both front thighs’ saved limits.':active?'Support the body and stop active outputs before starting.':`RF: ${s.joints[1].center} → ${s.joints[1].center+70*s.joints[1].direction} ticks. LF: ${s.joints[10].center} → ${s.joints[10].center+70*s.joints[10].direction} ticks. Saved centers stay unchanged.`;
  const standReady=connected&&s.joints.slice(0,count).every(item=>item.flags===15&&item.direction!==0);
  $('standBtn').textContent=standActive?`● Holding all ${count} at neutral`:'▶ Hold standing neutral';
  $('standBtn').disabled=!connected||!s.stand_supported||!standReady||active||s.fault||busy||(snapshot.mode==='hardware'&&!$('supported').checked);
  $('standHint').textContent=!connected?'Connect to check calibration.':!s.stand_supported?'Install the standing-hold update with servo power disconnected.':standActive?'No five-second release. Support the body before STOP. Closing or hiding the app, losing the connection, or a controller fault also releases the hold.':!standReady?'Complete calibration for every installed joint first.':active?'Stop active outputs before starting the standing hold.':`${count} calibrated centers ready. Engage on the support first; initial movement can be quick. Transfer weight to the feet gradually, with a catch beneath the body.`;
  const stepActive=cycleActive&&s.cycle_step;
  const stepQuick=stepActive?s.cycle_quick:$('stepPace').value==='quick';
  const hip=s?.joints[leg*3], hipTarget=hip?hip.center+30*hip.direction:0;
  const stepReady=canCycle(leg,true)&&hipTarget>=capLow&&hipTarget<=capHigh&&hipTarget>=hip.low+5&&hipTarget<=hip.high-5;
  $('stepPace').disabled=active||busy;
  $('stepTiming').textContent=`${stepQuick?'8':'12'} seconds total: neutral, lift, swing forward, lower, return, then automatic release. Select any installed leg in the sidebar; the other legs hold neutral.`;
  $('stepBtn').textContent=stepActive?`● ${legs[s.cycle_leg]}: ${cyclePhases[s.cycle_phase].toLowerCase()}…`:`▶ ${legs[leg]} · one step · ${stepQuick?8:12} s`;
  $('stepBtn').disabled=!connected||!s.step_cycle_supported||!stepReady||active||s?.fault||busy||(snapshot.mode==='hardware'&&!$('supported').checked);
  $('stepHint').textContent=!connected?'Connect, then select a leg in the sidebar.':!s.step_cycle_supported?'Install the supported-step update with servo power disconnected.':stepActive?'One sequence only. Keep the body supported and feet clear; Stop releases all joints.':!stepReady?'The selected leg needs complete calibration and room inside its saved limits for this step.':active?'Support the body and stop active outputs before starting a step.':`${legs[leg]} ready. Uses the checked lift size (thigh 60 ticks, knee 15) and adds a 30-tick forward hip swing. Your saved centers and limits stay unchanged.`;
  const sequenceActive=cycleActive&&s.cycle_sequence, floorActive=sequenceActive&&snapshot.floor_trial_active;
  const sequenceReady=connected&&count===15&&[0,1,2,3,4].every(l=>{
    const h=s.joints[l*3],v=h.center+30*h.direction;
    return canCycle(l,true)&&v>=capLow&&v<=capHigh&&v>=h.low+5&&v<=h.high-5;
  });
  $('sequenceBtn').textContent=sequenceActive?`● ${s.cycle_leg>=0?legs[s.cycle_leg]+': ':''}${cyclePhases[s.cycle_phase].toLowerCase()}…`:'▶ Five-leg supported sequence · 28 s';
  $('sequenceBtn').disabled=!connected||!s.sequence_supported||!sequenceReady||active||s.fault||busy||(snapshot.mode==='hardware'&&!$('supported').checked);
  $('sequenceHint').textContent=!connected?'Connect to check the five-leg plan.':!s.sequence_supported?'Install the supported-sequence update with servo power disconnected.':floorActive?'Floor trial active. Keep the catch beneath the body; all joints release at the end.':sequenceActive?'One sequence only; keep every foot clear. All hips return together at the end, then all joints release.':!sequenceReady?'Requires five installed legs with complete calibration and room for each checked step.':active?'Support the body and stop active outputs before starting.':'Ready: right front → left rear → right middle → left front → right rear. Uses the same step sizes as the individual checks.';
  const forwardActive=cycleActive&&s.cycle_forward&&!s.cycle_turn&&!s.cycle_drive;
  const forwardReady=s?.forward_supported&&(count===15||(count===18&&s?.forward_six_supported&&s.forward_six_version===snapshot.forward_six_version));
  $('forwardGeometry').textContent=count===18?'Front legs start with the checked 70-tick thigh lift, keeping their knees at neutral during that lift. Other legs keep their existing lift. Planned forward travel: 35 mm; actual foot clearance and travel still need checking.':'Model targets: 8 mm forward travel and 5 mm foot lift. Actual motion still needs checking.';
  $('crawlGeometry').textContent=`Planned travel is ${count===18?35:8} mm; use a floor marker to judge actual progress.`;
  $('forwardBtn').textContent=forwardActive?`● ${cyclePhases[s.cycle_phase]}…`:`▶ ${count===18?'Six':'Five'}-leg crawl · supported preview · ${count===18?27:23} s`;
  $('forwardBtn').disabled=!connected||!forwardReady||!standReady||active||s.fault||busy||(snapshot.mode==='hardware'&&!$('supported').checked);
  $('forwardHint').textContent=!connected?'Connect to check calibration.':!forwardReady?'Install the matching forward-preview update with servo power disconnected.':s.cycle_repeat&&!s.cycle_drive?'Repeated walk active; finishes in standing hold. Keep the app visible and catch beneath the body.':snapshot.crawl_trial_active?'Floor crawl active. Keep the catch beneath the body; every joint releases at the end.':forwardActive?'One cycle only. Keep the body fully supported and feet clear; all joints release at the end.':!standReady?'Requires complete calibration for every installed leg.':active?'Support the body and stop active outputs before starting.':'Every planned pulse is checked against your saved limits before starting. The movement model still needs an unloaded check on your robot.';
  const crawlTrialActive=forwardActive&&snapshot.crawl_trial_active;
  $('crawlTrialBtn').textContent=crawlTrialActive?`● Floor crawl: ${cyclePhases[s.cycle_phase].toLowerCase()}…`:`▶ ${count===18?'Six':'Five'}-leg forward crawl · floor trial · ${count===18?27:23} s`;
  $('crawlTrialBtn').disabled=!connected||!snapshot.crawl_trial_supported||!forwardReady||!standReady||active||s?.fault||busy||!$('crawlChecked').checked||!$('crawlCatch').checked;
  $('crawlChecked').disabled=active||busy;$('crawlCatch').disabled=active||busy;
  $('crawlTrialHint').textContent=!snapshot.crawl_trial_supported?'Reload the updated app with servo power disconnected.':!connected?'Connect to check calibration.':crawlTrialActive?'One cycle only. Keep the catch beneath the body; all joints release afterward.':!forwardReady||!standReady?'Requires matching crawl firmware and complete calibration.':active?'Wait for outputs to stop before this trial.':'Confirm both checks above. Every planned pulse is checked against saved limits; actual balance and travel depend on the robot.';
  const repeatActive=cycleActive&&s.cycle_repeat&&!s.cycle_drive;
  $('repeatBtn').textContent=repeatActive?`● Walking cycle ${s.repeat_index}${s.repeat_total?' of '+s.repeat_total:' · held from phone'}`:`▶ Walk ${$('repeatCycles').value} cycles, then stand`;
  $('repeatBtn').disabled=!connected||count!==18||!s.repeat_supported||!forwardReady||!standReady||active||s.fault||busy||!$('repeatChecked').checked||!$('repeatCatch').checked;
  $('repeatCycles').disabled=active||busy;$('repeatChecked').disabled=active||busy;$('repeatCatch').disabled=active||busy;
  $('repeatHint').textContent=!connected?'Connect to check calibration.':!s.repeat_supported?'Install the repeat-walking update with servo power disconnected.':count!==18?'Requires all six installed legs.':repeatActive?`Cycle ${s.repeat_index}${s.repeat_total?' of '+s.repeat_total:' · held from phone'}. The legs stay powered with no extra pause between cycles and hold neutral afterward.`:standActive?'Standing hold active. Support the body before Stop.':!standReady||!forwardReady?'Requires complete calibration and matching crawl firmware.':active?'Support the body and stop active outputs before starting.':'Uses the same checked stride and saved calibration. Confirm both checks, then start when ready.';
  const turnActive=cycleActive&&!!s.cycle_turn&&!s.cycle_drive, turnReady=connected&&count===18&&s.turn_supported&&s.turn_version===snapshot.turn_version&&standReady;
  const turnName=maneuverName($('turnDirection').value);
  $('turnPreviewBtn').textContent=turnActive&&!s.turn_hold?'● Movement preview running…':`▶ Preview ${turnName.toLowerCase()} · 28 s`;
  $('turnFloorBtn').textContent=turnActive&&s.turn_hold?'● Moving, then standing…':`▶ ${turnName} once, then stand`;
  $('turnPreviewBtn').disabled=!turnReady||active||s?.fault||busy||(snapshot.mode==='hardware'&&!$('supported').checked);
  $('turnFloorBtn').disabled=!turnReady||!s?.stand_supported||active||s?.fault||busy||!$('turnChecked').checked||!$('turnCatch').checked;
  ['turnDirection','turnChecked','turnCatch'].forEach(id=>$(id).disabled=active||busy);
  $('turnHint').textContent=!connected?'Connect to check calibration.':!s.turn_supported||s.turn_version!==snapshot.turn_version?'Install the movement update with servo power disconnected.':count!==18?'Requires all six installed legs.':!standReady?'Complete calibration for every joint first.':turnActive?`One foot moves at a time, then the body follows. ${s.turn_hold?'Standing hold follows; keep the app visible.':'Keep feet clear; all joints release afterward.'}`:active?'Support the body and stop active outputs before starting.':'Preview the selected direction on the support first. Every planned pulse is checked against saved limits; actual direction, distance and clearance need observing.';
  const driveMode=Number($('driveDirection').value), driveCycles=Number($('driveCycles').value);
  if(Number($('driveGait').value)===1 && (driveMode!==0 || count!==18)) $('driveGait').value='0';
  const driveGait=Number($('driveGait').value);
  if(driveGait===2) $('drivePace').value='3';
  const drivePace=Number($('drivePace').value), needsPreview=drivePace!==0||driveGait!==0;
  const driveActive=cycleActive&&s.cycle_drive, driveName=maneuverName(driveMode);
  const driveCalibrated=count===18&&s?.joints?.length===18&&s.joints.every(j=>j.flags===15&&(j.direction===1||j.direction===-1));
  const driveCapabilities=connected&&s.drive_supported===true&&s.drive_version===DRIVE_VERSION&&snapshot.drive_version===DRIVE_VERSION&&s.forward_supported&&s.forward_six_supported&&s.repeat_supported&&s.stand_supported&&(driveMode===0?s.forward_six_version===snapshot.forward_six_version:s.turn_supported&&s.turn_version===snapshot.turn_version);
  const driveIdle=connected&&!phoneOwned&&!s.armed&&!s.moving&&!s.all_active&&!s.cycle_active&&!s.stand_active&&s.off_confirmed===true;
  const duration=driveDurationMs(driveMode,drivePace,driveCycles,driveGait), firstDuration=driveDurationMs(driveMode,drivePace,1,driveGait);
  const driveReady=driveCapabilities&&driveCalibrated&&duration!==null&&s.boards?.length===2&&s.boards.every(v=>v===true)&&driveIdle&&!s.fault&&!snapshot.error&&!busy&&!snapshot.install.running;
  const driveLocked=phoneOwned||busy||!!(s&&(s.armed||s.moving||s.all_active||s.cycle_active||s.stand_active));
  for(const id of ['driveDirection','driveGait','drivePace','driveCycles','driveSupported','driveChecked','drivePaceChecked','driveCatch'])$(id).disabled=driveLocked;
  $('driveGait').disabled=driveLocked||count!==18;
  for(const option of $('driveGait').options) option.disabled=option.value==='1'&&(driveMode!==0||count!==18);
  $('drivePace').disabled=driveLocked||driveGait===2;
  $('drivePaceRow').hidden=!needsPreview;
  $('driveGaitHint').textContent=driveGait===2?`Coordinated pairs lift and swing together in every direction. ${driveMode===0?'Forward travel keeps the body moving between steps.':driveMode===2?'The pairs place before a full planted push.': 'Turns target 20°; sidesteps target 15 mm. The body advances partway during placement, then completes most travel over all six planted feet.'} Uses a fixed paired pace. Complete a fresh supported preview before a floor run.`:driveGait===1?'Legacy trial: two legs are briefly airborne together during forward travel only. This is not the coordinated-pairs gait. Complete a fresh supported preview for this gait and pace before a floor run.':'Legacy crawl: one leg steps at a time. Pace remains selectable; the joints ease through each movement.';
  const driveTiming=firstDuration===null?'Matching movement timing is unavailable. Install the matching app and firmware.':`${driveGait===2?'Fixed coordinated pace':drivePaceName(drivePace)}: nominally ${Number((firstDuration/1000).toFixed(2))} seconds for one cycle, including the initial and final holds. Actual hardware execution can take longer. Preview first, then try one floor cycle.`;
  $('driveTiming').textContent=driveTiming+' Each run keeps its 1-second initial and final neutral holds; repeated cycles have no extra pause between them.';
  $('driveFloorTiming').textContent=duration===null?'Floor timing unavailable.':`Selected floor run: nominally ${Number((duration/1000).toFixed(2))} seconds for ${driveCycles} ${driveCycles===1?'cycle':'cycles'}, then stand. Actual execution can take longer.`;
  $('drivePreviewBtn').disabled=!driveReady||!$('driveSupported').checked;
  $('driveFloorBtn').disabled=!driveReady||!$('driveChecked').checked||!$('driveCatch').checked||(needsPreview&&!$('drivePaceChecked').checked);
  $('drivePreviewBtn').textContent=driveActive&&!s.drive_hold?'● Supported preview running…':`▶ Preview ${driveName.toLowerCase()} · ${driveGaitName(driveGait).toLowerCase()} · one cycle`;
  $('driveFloorBtn').textContent=driveActive&&s.drive_hold?`● ${maneuverName(s.cycle_turn)} · ${driveGaitName(s.drive_gait)} · cycle ${s.repeat_index}${s.repeat_total?' of '+s.repeat_total:' · held from phone'}`:`▶ ${driveName} ${driveCycles} ${driveCycles===1?'cycle':'cycles'}, then stand`;
  $('driveHint').textContent=!connected?'Connect to check calibration.':!driveCapabilities?'Install the matching walking-controls update with servo power disconnected.':!driveCalibrated?'Requires complete calibration for all 18 joints.':s.fault||snapshot.error?'Resolve the connection or controller fault before starting.':driveActive?`Running ${drivePaceName(s.drive_pace).toLowerCase()}. ${driveGaitName(s.drive_gait)}. ${s.drive_hold?'Standing hold follows.':'All joints release afterward.'}`:standActive?'Standing hold active. Support the body before Stop.':!driveIdle?'Support the body and stop active outputs before starting.':!s.boards?.every(v=>v===true)?'Both servo boards must respond before starting.':duration===null?'Matching movement timing is unavailable.':'Each planned pulse is checked against saved limits. Choose the direction, gait and pace, confirm the relevant checks, then start.';
  $('floorBtn').textContent=floorActive?`● Floor trial: ${cyclePhases[s.cycle_phase].toLowerCase()}…`:'▶ One floor trial · 28 s';
  $('floorBtn').disabled=!connected||!snapshot.floor_trial_supported||!s.sequence_supported||!sequenceReady||active||s.fault||busy||!$('floorSteps').checked||!$('floorCatch').checked;
  $('floorSteps').disabled=active||busy;$('floorCatch').disabled=active||busy;
  $('floorHint').textContent=!snapshot.floor_trial_supported?'The floor-trial app update needs to be loaded with servo power off.':!connected?'Connect to check calibration.':floorActive?'One pass only. Stop releases all joints; the catch must carry the body.':!sequenceReady?'Complete calibration and confirm room for all five steps first.':active?'Wait for outputs to stop before this trial.':'Confirm both checks above. This tests the combined sequence under load; it does not guarantee balance or forward travel.';
  const footActive=cycleActive&&s.cycle_leg>=0&&!s.cycle_step&&!s.cycle_sequence&&!s.cycle_forward;
  const footLarge=footActive?!!s.cycle_large:$('footProfile').value==='clearer';
  const footReady=canCycle(leg,footLarge), footSupported=connected&&s.foot_cycle_supported&&(!footLarge||s.foot_cycle_large_supported);
  $('footProfile').disabled=active||busy;
  $('footTiming').textContent=`Select a leg in the sidebar. With the body fully supported and all feet clear, establish neutral for 2 seconds, lift that thigh and bend its knee over ${footLarge?6:4} seconds, pause for ${footLarge?5:2} seconds, then return over ${footLarge?6:4} seconds. Other joints hold neutral.`;
  $('footBtn').textContent=footActive?`● ${legs[s.cycle_leg]}: ${cyclePhases[s.cycle_phase].toLowerCase()}…`:`▶ ${legs[leg]} · ${footLarge?'clearer lift · 21 s':'lift & return · 14 s'}`;
  $('footBtn').disabled=!footSupported||!footReady||active||s?.fault||busy||(snapshot.mode==='hardware'&&!$('supported').checked);
  $('footHint').textContent=!connected?'Connect, then select a leg in the sidebar.':!footSupported?'Install the updated one-leg firmware with servo power disconnected to use this check.':footActive?'Only this leg bends; other joints hold neutral. All signals release when the check ends.':!footReady?'Complete calibration for all installed joints and leave room inside this leg’s saved limits.':active?'Support the body and stop active outputs before this check.':`${legs[leg]} selected. Its thigh moves ${footLarge?60:30} ticks toward up and knee 15 ticks toward inward, then returns. Keep the body fully supported throughout.`;
  ['centerBtn','saveCenterBtn','identityBtn','direction','extended'].forEach(id=>$(id).disabled=!idle);
  $('identityBtn').textContent=j&&(j.flags&1)?'✓ Joint identity confirmed':'This is the correct joint';
  $('lowBtn').disabled=!idle||s.current>=center;$('highBtn').disabled=!idle||s.current<=center;
  $('clearLimitsBtn').disabled=!idle||!(j?.flags&12);
  $('lowValue').textContent=j&&(j.flags&4)?j.low+' ticks':'Not recorded';
  $('highValue').textContent=j&&(j.flags&8)?j.high+' ticks':'Not recorded';
  $('extended').checked=s?.extended??false;
  let rangeHint=`Available range: ${lower}–${upper} ticks. Wider movement resets after Stop or changing joints.`;
  if(!connected)rangeHint='Connect or choose Demo, then start a servo to enable wider movement.';
  else if(standActive)rangeHint='Standing hold active. Support the body and press Stop before changing calibration.';
  else if(cycleActive)rangeHint='Supported cycle active. Saved limits apply to every joint. Stop before individual calibration.';
  else if(allActive)rangeHint='Combined neutral check is active. Stop before adjusting any individual servo.';
  else if(!active)rangeHint='Outputs are off. Start this servo, then enable wider movement to go beyond the normal range.';
  else if(s.moving)rangeHint='Moving gradually. Range controls become available when this move finishes.';
  else if(s.current<=lower || s.current>=upper) {
    const atLow=s.current<=lower, saved=atLow?(j.flags&4)&&j.low>=lo:(j.flags&8)&&j.high<=hi;
    if(saved)rangeHint=`Saved ${atLow?'lower':'higher'} limit reached (${atLow?lower:upper} ticks). Wider movement keeps this limit. Use “Clear recorded limits” only to recheck its travel.`;
    else if(!s.extended)rangeHint=`${atLow?'Lower':'Higher'} software limit reached. Enable “Allow wider movement” to continue ${atLow?'below '+lo:'above '+hi} ticks.`;
    else rangeHint=`${atLow?'Lower':'Higher'} software cap reached (${atLow?lo:hi} ticks). Further travel needs a separate range check; do not force the joint.`;
  }
  if(connected&&(capLow!==150||capHigh!==500))rangeHint+=' Install the updated firmware for the 150–500 tick range.';
  $('rangeHint').textContent=rangeHint;
  $('motionHint').textContent=allActive?'The pulse shown is this selected joint’s saved center. All installed servos are holding their own centers.':active?(s.moving?'Moving gradually. You can stop at any time.':'Each click changes the commanded pulse. The saved center is a reference, not a measured angle.'):'Starting engages the saved center. That first move can be quick; later adjustments are gradual.';
  if(cycleActive)$('motionHint').textContent=s.cycle_leg>=0?`${legs[s.cycle_leg]} is the only leg moving. Other joints hold neutral; selecting another joint stops the cycle.`:'The pulse shown belongs to the selected joint. All installed legs are participating; selecting another joint stops the cycle.';
  if(sequenceActive)$('motionHint').textContent='One leg steps at a time; earlier hips stay forward until the collective return. The pulse shown belongs to the selected joint. Selecting another joint stops the sequence.';
  if(forwardActive)$('motionHint').textContent='Body shifts coordinate all legs; one foot swings at a time. Motion follows the checked model. Selecting another joint stops it.';
  if(turnActive)$('motionHint').textContent='One foot lifts, moves and lowers at a time; then the body moves over all six planted feet. Selecting another joint stops the movement.';
  if(frontLiftActive)$('motionHint').textContent='Only the two front thighs move. All knees and other joints hold neutral. Selecting another joint stops the check.';
  if(driveActive)$('motionHint').textContent=`Walking controls: ${maneuverName(s.cycle_turn)}. ${pairedDrive?(pairName?pairName+' move together. ':'Two feet step together in coordinated pairs. '):''}${s.drive_hold?'Finishes in standing hold.':'One preview cycle, then automatic release.'} Selecting another joint stops the movement.`;
  if(standActive)$('motionHint').textContent='The pulse shown is the selected joint’s saved center; all installed joints hold their own centers. This commands a pose, not a ground-to-standing motion.';
  $('supportRow').hidden=snapshot.mode==='demo';
  $('identityPrompt').textContent=['Does this control swing the entire '+legs[leg].toLowerCase()+' leg?','Does this control raise and lower the upper leg?','Does this control bend the lower leg at the knee?'][role];
  $('directionLabel').textContent=['When + raises the pulse, the hip moves…','When + raises the pulse, the thigh moves…','When + raises the pulse, the foot moves…'][role];
  const opts=[['Toward the front','Toward the rear'],['Upward','Downward'],['Inward toward the body','Outward away from the body']][role];
  $('direction').options[1].textContent=opts[0];$('direction').options[2].textContent=opts[1];$('direction').value=String(j?.direction??0);
  let completed=0;
  buttons.forEach((b,id)=>{const item=s?.joints[id],done=item&&(item.flags===15)&&item.direction!==0;if(done&&id<count)completed++;b.classList.toggle('active',id===selected);b.disabled=!connected||id>=count||busy||standActive;b.querySelector('.leg-mark').classList.toggle('done',!!done);});
  [...$('legList').children].forEach((c,i)=>{c.classList.toggle('selected',i===leg);c.classList.toggle('missing',i*3>=count);c.querySelector('.leg-heading').disabled=!connected||i*3>=count||busy||standActive;c.querySelector('.leg-heading small').textContent=i*3>=count?'not installed':i===5?'0x60':'0x40';});
  document.querySelectorAll('[data-map]').forEach(e=>{e.classList.toggle('selected',+e.dataset.map===leg);e.classList.toggle('missing',+e.dataset.map*3>=count);});
  $('progressBar').max=count;$('progressBar').value=completed;$('progressText').textContent=`${completed} / ${count}`;$('countLabel').textContent=`${count/3} LEGS · ${count} SERVOS`;
  $('legCount').value=String(count);$('legCount').disabled=!connected||active||busy||s?.fault;
  $('legCount').options[1].disabled=!!s&&!s.boards[1];
  $('demoBtn').disabled=connected||busy||snapshot.install.running;
  $('connectBtn').disabled=connected||busy||snapshot.install.running||!$('powerOff').checked||!$('port').value;
  $('installBtn').disabled=connected||busy||snapshot.install.running||!$('powerOff').checked||!$('port').value||!snapshot.can_install;
  $('disconnectBtn').disabled=!connected||busy;
  $('exportBtn').disabled=!s||busy||snapshot.install.running;
  $('port').disabled=connected||snapshot.install.running;
  $('powerOff').disabled=connected||snapshot.install.running;
  $('installMessage').textContent=snapshot.install.message||'';
  $('exportPath').textContent=snapshot.export_path?'Exported: '+snapshot.export_path:'';
  $('footerStatus').textContent=snapshot.mode==='demo'?'Simulation · local only':snapshot.mode==='hardware'?`0x40 ${s.boards[0]?'online':'missing'} · 0x60 ${s.boards[1]?'online':'missing'} · heartbeat active`:snapshot.mode==='lost'?'Connection lost · disconnect servo battery':'No hardware connected';
  if(phoneOwned) {
    if(connected&&!snapshot.error) {
    $('banner').textContent=s.fault?s.message:`Phone controls active · ${s.gesture_active?(s.gesture_type==='hello'?'left-front hello':'body up/down'):s.hold_recovering?'returning to stand':s.hold_active?'walking while held':standActive?'holding saved neutral':'ready'}. This desktop page only monitors; keep the phone page visible. Stop still releases all joints.`;
    $('footerStatus').textContent='Phone owns motion · USB monitoring only';
    if(s.gesture_active)$('outputBadge').textContent=(s.gesture_type==='hello'?'Hello':'Body up/down')+' · '+s.gesture_phase;
    }
    $('motionHint').textContent='Use the phone to move. Release a direction to return to saved neutral and hold standing.';
    for(const id of ['armBtn','neutralAllBtn','cycleBtn','frontLiftBtn','standBtn','stepBtn','sequenceBtn','forwardBtn','crawlTrialBtn','repeatBtn','turnPreviewBtn','turnFloorBtn','drivePreviewBtn','driveFloorBtn','floorBtn','footBtn','centerBtn','saveCenterBtn','identityBtn','lowBtn','highBtn','clearLimitsBtn','direction','extended','legCount']) $(id).disabled=true;
    for(const b of buttons)b.disabled=true;
    for(const c of $('legList').children)c.querySelector('.leg-heading').disabled=true;
    document.querySelectorAll('[data-delta]').forEach(b=>b.disabled=true);
  }

}
$('stopBtn').onclick=()=>act('stop');
$('armBtn').onclick=()=>act('arm',{supported:$('supported').checked});
$('neutralAllBtn').onclick=()=>act('neutral_all',{supported:$('supported').checked});
$('frontLiftBtn').onclick=()=>act('front_lift',{supported:$('supported').checked});
$('cycleBtn').onclick=()=>act('supported_cycle',{supported:$('supported').checked});
$('standBtn').onclick=()=>act('stand_hold',{supported:$('supported').checked});
$('stepBtn').onclick=()=>act('step_cycle',{leg:Math.floor((snapshot.state?.selected??0)/3),quick:$('stepPace').value==='quick',supported:$('supported').checked});
$('stepPace').onchange=render;
$('forwardBtn').onclick=()=>act('forward_preview',{supported:$('supported').checked});
$('sequenceBtn').onclick=()=>act('supported_sequence',{supported:$('supported').checked});
$('crawlTrialBtn').onclick=()=>act('crawl_trial',{preview_checked:$('crawlChecked').checked,catch_ready:$('crawlCatch').checked});
$('crawlChecked').onchange=render;$('crawlCatch').onchange=render;
$('repeatBtn').onclick=()=>act('repeat_walk',{cycles:Number($('repeatCycles').value),floor_checked:$('repeatChecked').checked,catch_ready:$('repeatCatch').checked});
$('repeatChecked').onchange=render;$('repeatCatch').onchange=render;$('repeatCycles').onchange=render;
$('turnPreviewBtn').onclick=()=>act('turn_preview',{direction:Number($('turnDirection').value),supported:$('supported').checked});
$('turnFloorBtn').onclick=()=>act('turn_floor',{direction:Number($('turnDirection').value),preview_checked:$('turnChecked').checked,catch_ready:$('turnCatch').checked});
$('turnDirection').onchange=()=>{$('turnChecked').checked=false;$('turnCatch').checked=false;render();};
$('turnChecked').onchange=render;$('turnCatch').onchange=render;
$('drivePreviewBtn').onclick=()=>act('drive_preview',{direction:Number($('driveDirection').value),gait:Number($('driveGait').value),cycles:1,pace:selectedDrivePace(),supported:$('driveSupported').checked});
$('driveFloorBtn').onclick=()=>act('drive_floor',{direction:Number($('driveDirection').value),gait:Number($('driveGait').value),cycles:Number($('driveCycles').value),pace:selectedDrivePace(),floor_checked:$('driveChecked').checked,pace_checked:$('drivePaceChecked').checked,catch_ready:$('driveCatch').checked});
$('driveDirection').onchange=$('driveGait').onchange=$('drivePace').onchange=()=>{resetDriveChecks();render();};
$('driveCycles').onchange=()=>{$('driveCatch').checked=false;render();};
for(const id of ['driveSupported','driveChecked','drivePaceChecked','driveCatch'])$(id).onchange=render;

$('floorBtn').onclick=()=>act('floor_trial',{steps_checked:$('floorSteps').checked,catch_ready:$('floorCatch').checked});
$('floorSteps').onchange=render;$('floorCatch').onchange=render;
$('footBtn').onclick=()=>act('foot_cycle',{leg:Math.floor((snapshot.state?.selected??0)/3),larger:$('footProfile').value==='clearer',supported:$('supported').checked});
$('footProfile').onchange=render;
$('centerBtn').onclick=()=>act('center');
$('saveCenterBtn').onclick=()=>act('record',{what:'center'});
$('identityBtn').onclick=()=>act('record',{what:'identity'});
$('lowBtn').onclick=()=>act('record',{what:'low'});$('highBtn').onclick=()=>act('record',{what:'high'});
$('clearLimitsBtn').onclick=()=>act('record',{what:'clear_limits'});
$('direction').onchange=()=>act('direction',{value:Number($('direction').value)});
$('extended').onchange=()=>act('extended',{value:$('extended').checked});
$('legCount').onchange=()=>act('count',{value:Number($('legCount').value)});
$('supported').onchange=render;$('powerOff').onchange=render;$('port').onchange=render;
$('demoBtn').onclick=()=>act('demo');
$('connectBtn').onclick=()=>act('connect',{port:$('port').value,power_off:$('powerOff').checked});
$('disconnectBtn').onclick=()=>act('disconnect');
$('installBtn').onclick=()=>act('install',{port:$('port').value,power_off:$('powerOff').checked});
$('exportBtn').onclick=()=>act('export_file');
async function refreshPorts(){try{const list=await api('/api/ports'),prev=$('port').value;$('port').replaceChildren(element('option','','Select USB port'));$('port').options[0].value='';list.forEach(p=>{const o=element('option','',p.path+' — '+p.name);o.value=p.path;$('port').append(o);});if(list.some(p=>p.path===prev))$('port').value=prev;else if(list.length===1)$('port').value=list[0].path;render();}catch(e){toast(e.message,true);}}
$('refreshBtn').onclick=refreshPorts;
document.querySelectorAll('[data-delta]').forEach(b=>b.onclick=()=>act('jog',{delta:Number(b.dataset.delta)}));
document.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();act('stop');}});
function backgroundStop(){if(snapshot.state?.armed)fetch('/api/action',{method:'POST',headers:{'Content-Type':'application/json','X-Hexa-Key':key},body:JSON.stringify({action:'background_stop'}),keepalive:true}).catch(()=>{});}
async function pulseUi(){if(pulsing||document.hidden)return;pulsing=true;try{await api('/api/action',{action:'pulse'});}catch(e){}finally{pulsing=false;}}
document.addEventListener('visibilitychange',()=>document.hidden?backgroundStop():pulseUi());
window.addEventListener('focus',pulseUi);
window.addEventListener('pagehide',backgroundStop);
setInterval(pulseUi,400);
setInterval(async()=>{if(polling)return;polling=true;try{update(await api('/api/state'));}catch(e){$('banner').textContent='The app service is unavailable. If servo power is connected, disconnect it. The companion firmware has a communication watchdog.';$('banner').className='banner fault';}finally{polling=false;}},600);
render();refreshPorts();api('/api/state').then(update).catch(e=>toast(e.message,true));
