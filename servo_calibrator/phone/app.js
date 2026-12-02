'use strict';

// Control lives only in this page. No queued starts, persisted token, or auto-resume.
(() => {
  const $ = id => document.getElementById(id);
  const directions = [...document.querySelectorAll('[data-direction]')];
  const crouchButton = $('crouch'), heldButtons = [...directions, crouchButton];
  const FIXED_GAIT = 2, FIXED_PACE = 3;
  const labels = {'0':'forward','1':'turn left','-1':'turn right','2':'backward','3':'sidestep left','4':'sidestep right'};
  let token = '', sequence = 0, generation = 0, state = null;
  let online = false, busy = false, beatBusy = false, pollBusy = false;
  let direction = 0, preview = false, lastUptime = null, holdRun = null;

  function notice(message, error = false) {
    $('notice').textContent = message;
    $('notice').classList.toggle('error', error);
  }
  function owned() { return Boolean(token && state?.claimed && state.owner === 'phone'); }
  function editing() { return !busy && !holdRun && !state?.cycle_active && !state?.hold_active && !state?.gesture_active; }
  function matching() { return state?.drive_version === 12 && state?.hold_version === 2 && state?.gesture_version === 1 && state?.count === 18; }
  function available() { return online && matching() && owned() && editing() && state.ready && !state.fault && !document.hidden; }

  function render() {
    const hasControl = owned(), active = Boolean(state?.cycle_active);
    const edit = editing(), ready = available(), compatible = matching();
    // Closing Advanced returns the idle controller to hold-to-walk, never starts a run.
    if (preview && !$('advanced').open && edit) preview = false;
    $('connection').textContent = online ? (state?.fault ? 'Fault' : compatible ? 'Connected' : 'Update required') : 'Offline';
    $('connection').classList.toggle('online', online && compatible && !state?.fault);
    $('connection').classList.toggle('error', Boolean(state?.fault) || (online && !compatible));
    $('control-title').textContent = hasControl ? 'Phone has control' : state?.owner === 'usb' ? 'Laptop has control' : state?.owner === 'phone' ? 'Another phone has control' : 'Connect to your robot';
    $('control-detail').textContent = online && !compatible ? 'This page requires six-leg firmware with drive version 12, hold version 2 and gesture version 1. Install the matching update before moving.' : hasControl ? 'Hold a direction below. Keep this page visible.' : online ? 'Connect once, then hold any direction to move.' : 'Join the HexaBot Wi-Fi network, then open 192.168.4.1.';
    $('claim').textContent = hasControl ? 'Connected' : 'Connect controls';
    $('claim').disabled = !online || !compatible || Boolean(token) || busy || Boolean(state?.armed) || Boolean(state?.fault) || !state?.off_confirmed || state?.owner !== 'none';
    $('release').disabled = !hasControl;
    $('boards').textContent = state ? `0x40 ${state.boards?.[0] ? '✓' : '—'}  ·  0x60 ${state.boards?.[1] ? '✓' : '—'}` : '—';
    $('calibration').textContent = state ? (state.ready ? `${state.count} joints ready` : `${state.count} joints · check calibration`) : '—';
    $('owner').textContent = hasControl ? 'This phone' : state?.owner === 'usb' ? 'Laptop' : state?.owner === 'phone' ? 'Another phone' : 'Not claimed';
    $('activity').textContent = !online ? 'Connection unavailable' : state?.fault ? 'Controller fault' : holdRun?.pressed ? (holdRun.kind === 'crouch' ? 'Crouch · keep holding' : `Walking ${labels[direction]} · keep holding`) : state?.hold_active || holdRun ? 'Returning to stand' : state?.gesture_active ? (state.gesture_type === 'hello' ? 'Hello · left-front wave' : state.gesture_requested ? 'Crouch · keep holding' : 'Returning to stand') : active ? `Preview · coordinated steps · ${state.phase}` : state?.stand_active ? 'Standing hold' : state?.armed ? 'Outputs active' : state?.off_confirmed ? 'Outputs off' : 'Off unconfirmed';
    for (const button of directions) {
      // Keep the pressed button enabled so browsers retain pointer capture.
      button.disabled = holdRun?.button === button && holdRun.pressed ? false : preview ? !edit || !compatible : !ready;
      button.setAttribute('aria-pressed', String(preview ? Number(button.dataset.direction) === direction : Boolean(holdRun?.pressed && holdRun.button === button)));
      button.classList.toggle('holding', Boolean(holdRun?.pressed && holdRun.button === button));
    }
    $('hello').disabled = !ready;
    crouchButton.disabled = holdRun?.button === crouchButton && holdRun.pressed ? false : !ready;
    crouchButton.setAttribute('aria-pressed', String(Boolean(holdRun?.pressed && holdRun.button === crouchButton)));
    crouchButton.classList.toggle('holding', Boolean(holdRun?.pressed && holdRun.button === crouchButton));
    $('mode-floor').disabled = $('mode-preview').disabled = !edit;
    $('mode-floor').setAttribute('aria-pressed', String(!preview));
    $('mode-preview').setAttribute('aria-pressed', String(preview));
    $('drive-hint').textContent = preview ? 'Preview mode: choose a direction, then tap Preview below with every foot clear.' : 'Hold a direction to walk. Release to return to saved neutral and stand.';
    $('gait-info').textContent = 'Latest coordinated gait in all six directions.';
    $('start').hidden = !preview;
    $('start').textContent = `Preview ${labels[direction]} · one cycle`;
    $('start').disabled = !preview || !ready;
    $('stand').disabled = !ready || Boolean(state?.stand_active);
    $('finish-info').textContent = preview ? 'Releases all joints after' : 'Release → stand';
    $('run-time').textContent = compatible ? (preview ? 'Supported preview · one cycle' : 'No cycle limit while held') : 'Matching walking firmware required';
  }

  function dropCapture(run) {
    if (!run || run.pointerId === undefined) return;
    try { run.button.releasePointerCapture(run.pointerId); } catch (_) { /* May already be canceled. */ }
  }
  function forget() {
    const run = holdRun; holdRun = null;
    token = ''; sequence = 0; generation++; busy = false;
    dropCapture(run);
  }
  function reconcileHold() {
    const run = holdRun;
    if (!run || run.startPending || run.finishPending) return;
    const active = run.kind === 'crouch' ? state?.gesture_active && state?.gesture_type === 'crouch' : state?.hold_active;
    const id = run.kind === 'crouch' ? state?.gesture_id : state?.hold_id;
    const requested = run.kind === 'crouch' ? state?.gesture_requested : state?.hold_requested;
    if (!active || Number(id) !== run.id || !requested) {
      run.pressed = false; dropCapture(run);
      if (!state?.cycle_active && !state?.hold_active && !state?.gesture_active) holdRun = null;
    }
  }
  function adopt(data, sentToken) {
    if (!data || data.phone_version !== 1) throw new Error('Phone firmware is not available.');
    if (typeof data.uptime_ms === 'number' && lastUptime !== null && ((data.uptime_ms - lastUptime) | 0) < 0) return;
    lastUptime = data.uptime_ms ?? null;
    state = data; online = true;
    if (token && sentToken === token && (!data.claimed || data.owner !== 'phone' || data.fault)) {
      forget(); notice('Control ended. Support the body, then connect controls again when ready.', true);
    }
    reconcileHold(); render();
  }

  async function request(route, fields = null, auth = token, keepalive = false) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 1000);
    const options = {method:fields ? 'POST' : 'GET', cache:'no-store', signal:controller.signal, headers:{}, keepalive};
    if (auth) options.headers['X-Hexa-Token'] = auth;
    if (fields) {
      options.headers['X-Hexa-Phone'] = '1';
      options.headers['Content-Type'] = 'application/x-www-form-urlencoded';
      options.body = new URLSearchParams({...fields, token:auth});
    }
    try {
      const response = await fetch('/api/phone/' + route, options);
      const data = await response.json();
      if (!response.ok || data.ok === false) {
        const error = new Error(data.message || 'Controller rejected the request.');
        error.state = data; throw error;
      }
      return data;
    } finally { clearTimeout(timeout); }
  }

  async function stop(reason = 'Stop requested. Support the body; the joints release.', quiet = false) {
    const oldToken = token, seq = ++sequence;
    forget(); const epoch = generation;
    if (!quiet) notice(reason);
    render();
    try {
      const data = await request('action', {action:'stop', seq}, oldToken, true);
      if (epoch !== generation) return;
      adopt(data, '');
      if (!quiet) notice(data.off_confirmed ? 'Outputs confirmed off. Connect controls again to move.' : 'Stop sent; outputs off could not be confirmed. Disconnect servo power.', !data.off_confirmed);
    } catch (_) {
      if (epoch !== generation) return;
      online = false; render();
      if (!quiet) notice('Stop is unconfirmed. Support the body and disconnect servo power. Connection loss also triggers the controller timeout.', true);
    }
  }
  async function claim() {
    if (busy || token || !online || !matching() || document.hidden) return;
    busy = true; const epoch = ++generation; render();
    try {
      const data = await request('claim', {}, '');
      if (epoch !== generation || document.hidden) {
        await request('action', {action:'stop', seq:1}, data.token || '', true).catch(() => {}); return;
      }
      if (!/^[a-f0-9]{32}$/i.test(data.token || '')) throw new Error('Invalid control session.');
      token = data.token; sequence = 0; lastUptime = null; adopt(data, token);
      notice('Connected. Hold a direction to walk; release to return to stand.');
    } catch (error) {
      if (epoch === generation) { if (error.state) adopt(error.state, ''); notice(error.message, true); }
    } finally { if (epoch === generation) {busy = false; render();} }
  }

  function selectDirection(value) { direction = value; }
  async function action(name) {
    if (!available() || (name === 'preview' && !preview)) return;
    const auth = token, epoch = generation, seq = ++sequence;
    busy = true; render();
    try {
      const fields = name === 'preview' ? {action:name, seq, direction, gait:FIXED_GAIT, pace:FIXED_PACE, cycles:1} : {action:name, seq};
      const data = await request('action', fields, auth);
      if (epoch !== generation) return;
      adopt(data, auth);
      if (token) notice(name === 'stand' ? 'Holding saved neutral. Support the body before Stop.' : name === 'hello' ? 'Left-front foot raises, waves three times, then returns to saved neutral and stands.' : 'Supported preview running. All joints release at the end.');
    } catch (error) {
      if (epoch !== generation) return;
      if (error.state) {adopt(error.state, auth); notice(error.message, true);}
      else await stop('Connection interrupted. Sending Stop; do not retry movement automatically.');
    } finally { if (epoch === generation) {busy = false; render();} }
  }

  async function beginHold(button, input) {
    const kind = button === crouchButton ? 'crouch' : 'walk';
    if ((preview && kind === 'walk') || !available()) return;
    if (kind === 'walk') selectDirection(Number(button.dataset.direction));
    const run = {kind, id:++sequence, auth:token, epoch:generation, button, ...input, pressed:true, startPending:true, finishPending:false};
    holdRun = run;
    if (run.pointerId !== undefined) { try { button.setPointerCapture(run.pointerId); } catch (_) {} }
    notice(kind === 'crouch' ? 'Hold to rise and lower repeatedly. Release to return to saved neutral and stand.' : `Walking ${labels[direction]} while held. Release to return to stand.`); render();
    try {
      const fields = kind === 'crouch' ? {action:'crouch', seq:run.id} : {action:'hold', seq:run.id, direction, gait:FIXED_GAIT, pace:FIXED_PACE};
      const data = await request('action', fields, run.auth);
      if (run.epoch !== generation || holdRun !== run) return;
      // A finish can arrive first. Never adopt its delayed start's older state.
      if (run.pressed) adopt(data, run.auth);
    } catch (error) {
      if (run.epoch !== generation || holdRun !== run) return;
      if (error.state) {
        const wasPressed = run.pressed;
        run.pressed = false; dropCapture(run);
        adopt(error.state, run.auth);
        if (wasPressed) notice(error.message, true);
        // A rejected late start after release is expected; finish already superseded it.
      } else await stop('Connection interrupted. Sending Stop; reconnect only when ready.');
    } finally {
      run.startPending = false;
      if (run.epoch === generation && holdRun === run) {reconcileHold(); render();}
    }
  }
  async function finishHold() {
    const run = holdRun;
    if (!run?.pressed) return;
    // Remove refresh permission synchronously, before any network await.
    run.pressed = false; run.finishPending = true; dropCapture(run);
    const seq = ++sequence;
    notice('Returning to stand. Keep this page visible.'); render();
    try {
      const data = await request('action', {action:'finish', seq, held_id:run.id}, run.auth, true);
      if (run.epoch === generation && holdRun === run) adopt(data, run.auth);
    } catch (error) {
      if (run.epoch !== generation || holdRun !== run) return;
      // Do not leave an uncertain movement command running after a failed release.
      await stop('Release could not be confirmed. Sending Stop; support the body.');
    } finally {
      run.finishPending = false;
      if (run.epoch === generation && holdRun === run) {reconcileHold(); render();}
    }
  }

  async function heartbeat() {
    if (!token || document.hidden || beatBusy) return;
    beatBusy = true; const auth = token, epoch = generation;
    const fields = holdRun?.pressed ? {held_id:holdRun.id} : {};
    try {
      const data = await request('beat', fields, auth);
      if (epoch === generation) adopt(data, auth);
    } catch (_) {
      if (epoch === generation) await stop('Connection interrupted. Sending Stop; reconnect only when ready.');
    } finally { beatBusy = false; }
  }
  async function poll() {
    if (token || busy || document.hidden || pollBusy) return;
    pollBusy = true; const epoch = generation;
    try {
      const data = await request('state', null, '');
      if (epoch !== generation) return;
      lastUptime = null; adopt(data, '');
    } catch (_) { if (epoch === generation) {online = false; render();} }
    finally {pollBusy = false;}
  }

  function leave() { if (token || busy) void stop('', true); }
  $('claim').addEventListener('click', claim);
  $('stop').addEventListener('click', () => stop());
  $('release').addEventListener('click', () => stop('Disconnecting controls; the joints release.'));
  $('start').addEventListener('click', () => action('preview'));
  $('stand').addEventListener('click', () => action('stand'));
  $('hello').addEventListener('click', () => action('hello'));
  $('hello').addEventListener('keydown', event => {
    if (event.repeat && [' ', 'Enter'].includes(event.key)) event.preventDefault();
  });
  for (const button of heldButtons) {
    button.addEventListener('click', () => {if (button !== crouchButton && preview && editing()) {selectDirection(Number(button.dataset.direction)); render();}});
    button.addEventListener('pointerdown', event => {
      if ((preview && button !== crouchButton) || event.isPrimary === false || (event.button !== undefined && event.button !== 0)) return;
      event.preventDefault(); void beginHold(button, {pointerId:event.pointerId});
    });
    const released = event => {if (holdRun?.button === button && holdRun.pointerId === event.pointerId) void finishHold();};
    button.addEventListener('pointerup', released);
    button.addEventListener('pointercancel', released);
    button.addEventListener('lostpointercapture', released);
    button.addEventListener('pointerleave', released);
    button.addEventListener('pointermove', event => {
      const run = holdRun;
      if (!run?.pressed || run.button !== button || run.pointerId !== event.pointerId) return;
      // Pointer capture retargets events to this button and suppresses pointerleave.
      // Check coordinates too, so sliding a finger off never keeps walking.
      const rect = button.getBoundingClientRect();
      if (event.buttons === 0 || event.clientX < rect.left || event.clientX >= rect.right || event.clientY < rect.top || event.clientY >= rect.bottom) void finishHold();
    });
    button.addEventListener('contextmenu', event => event.preventDefault());
    button.addEventListener('keydown', event => {
      if ((preview && button !== crouchButton) || ![' ', 'Enter'].includes(event.key)) return;
      event.preventDefault(); if (!event.repeat) void beginHold(button, {key:event.key});
    });
  }
  window.addEventListener('pointerup', event => {if (holdRun?.pointerId === event.pointerId) void finishHold();});
  window.addEventListener('pointercancel', event => {if (holdRun?.pointerId === event.pointerId) void finishHold();});
  window.addEventListener('keyup', event => {if (holdRun?.key === event.key) {event.preventDefault(); void finishHold();}});
  window.addEventListener('blur', () => {void finishHold();});
  function mode(next) {if (!editing() || preview === next) return; preview = next; render();}
  $('mode-floor').addEventListener('click', () => mode(false));
  $('mode-preview').addEventListener('click', () => mode(true));
  $('advanced').addEventListener('toggle', render);
  document.addEventListener('visibilitychange', () => {if (document.hidden) leave(); else void poll();});
  window.addEventListener('pagehide', leave);
  window.addEventListener('offline', () => {leave(); online = false; render();});
  window.addEventListener('online', () => poll());
  setInterval(heartbeat, 350);
  setInterval(poll, 1200);
  render(); void poll();
})();
