'use strict';

// Runs the shipped browser code against an in-memory DOM and API. No server,
// serial device, browser, heartbeat timer, or hardware connection is opened.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const web = path.resolve(__dirname, '../web');
const html = fs.readFileSync(path.join(web, 'index.html'), 'utf8');
const source = fs.readFileSync(path.join(web, 'app.js'), 'utf8');
const clone = value => JSON.parse(JSON.stringify(value));
const pairedData = JSON.parse(fs.readFileSync(path.join(web, '../coordinated_preview.json'), 'utf8'));
const pairedDirections = Object.fromEntries(Object.entries(pairedData.plans).map(([direction, frames]) => {
  const motion = frames.map((frame, index) => frame.offsets.some(value => value !== 0) ? index : -1).filter(index => index >= 0);
  const repeatSamples = Math.min(motion.at(-1) + 1, frames.length - 1) - Math.max(motion[0] - 1, 0);
  return [direction, {version: 12, trajectory_version: pairedData.version, frame_count: frames.length, pause_ms: 1000,
    paces: Array.from({length: 4}, () => ({interval_ms: pairedData.interval_ms, sample_count: frames.length - 1, repeat_sample_count: repeatSamples}))}];
}));

class Element {
  constructor(tag = 'div', text = '') {
    this.tagName = tag.toUpperCase();
    this.nodeType = tag === '#text' ? 3 : 1;
    this.childNodes = [];
    this.attributes = {};
    this.dataset = {};
    this.style = {};
    this.listeners = {};
    this.className = '';
    this.disabled = false;
    this.hidden = false;
    this.checked = false;
    this._text = text;
    this.classList = {
      contains: name => this.className.split(/\s+/).includes(name),
      toggle: (name, enabled) => {
        const names = new Set(this.className.split(/\s+/).filter(Boolean));
        const add = enabled === undefined ? !names.has(name) : enabled;
        if (add) names.add(name); else names.delete(name);
        this.className = [...names].join(' ');
        return add;
      },
    };
  }
  get children() { return this.childNodes.filter(child => child.nodeType === 1); }
  get options() { return this.children.filter(child => child.tagName === 'OPTION'); }
  get value() {
    if (this._value !== undefined) return this._value;
    if (this.tagName === 'SELECT') {
      const chosen = this.options.find(option => 'selected' in option.attributes) || this.options[0];
      return chosen ? chosen.value : '';
    }
    return '';
  }
  set value(value) { this._value = String(value); }
  get textContent() { return this._text + this.childNodes.map(child => child.textContent).join(''); }
  set textContent(text) { this._text = String(text); this.childNodes = []; }
  append(...children) {
    for (const value of children) {
      const child = typeof value === 'string' ? new Element('#text', value) : value;
      child.parentElement = this;
      this.childNodes.push(child);
    }
  }
  replaceChildren(...children) { this.childNodes = []; this._text = ''; this.append(...children); }
  addEventListener(type, listener) { (this.listeners[type] ||= []).push(listener); }
  matches(selector) {
    if (selector.startsWith('.')) return this.classList.contains(selector.slice(1));
    if (selector.startsWith('#')) return this.attributes.id === selector.slice(1);
    const attribute = selector.match(/^\[([^=\]]+)(?:="([^"]*)")?\]$/);
    if (attribute) return attribute[1] in this.attributes && (attribute[2] === undefined || this.attributes[attribute[1]] === attribute[2]);
    return this.tagName === selector.toUpperCase();
  }
  querySelectorAll(selector) {
    const parts = selector.trim().split(/\s+/);
    const candidates = [];
    const descend = parent => { for (const child of parent.children) { candidates.push(child); descend(child); } };
    descend(this);
    return candidates.filter(child => {
      if (!child.matches(parts.at(-1))) return false;
      let parent = child.parentElement;
      for (let i = parts.length - 2; i >= 0; --i) {
        while (parent && !parent.matches(parts[i])) parent = parent.parentElement;
        if (!parent) return false;
        parent = parent.parentElement;
      }
      return true;
    });
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  async dispatch(type, event = {}) {
    if (type === 'click' && this.disabled) return;
    event.target ||= this;
    event.preventDefault ||= () => {};
    if (this['on' + type]) await this['on' + type](event);
    for (const listener of this.listeners[type] || []) await listener(event);
  }
}

function documentFromHtml() {
  const document = new Element('document');
  const byId = new Map();
  const stack = [document];
  const voidTags = new Set(['meta', 'link', 'input', 'br', 'hr', 'img']);
  for (const match of html.matchAll(/<\/?([a-z][\w:-]*)\b([^>]*)>|([^<]+)/gi)) {
    if (!match[1]) { stack.at(-1).append(new Element('#text', match[3])); continue; }
    const tag = match[1].toLowerCase();
    if (match[0].startsWith('</')) {
      const at = stack.map(item => item.tagName).lastIndexOf(tag.toUpperCase());
      if (at > 0) stack.length = at;
      continue;
    }
    const node = new Element(tag);
    for (const attr of match[2].matchAll(/([^\s=]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?/g)) {
      const name = attr[1], value = attr[2] ?? attr[3] ?? attr[4] ?? '';
      node.attributes[name] = value;
      if (name === 'class') node.className = value;
      if (name === 'value' || name === 'content') node[name] = value;
      if (['hidden', 'checked', 'disabled'].includes(name)) node[name] = true;
      if (name.startsWith('data-')) node.dataset[name.slice(5)] = value;
    }
    if (node.attributes.id) byId.set(node.attributes.id, node);
    stack.at(-1).append(node);
    if (!voidTags.has(tag) && !match[0].endsWith('/>')) stack.push(node);
  }
  document.getElementById = id => byId.get(id) || null;
  document.createElement = tag => new Element(tag);
  document.createTextNode = text => new Element('#text', String(text));
  const originalQuery = document.querySelector.bind(document);
  document.querySelector = selector => selector === 'meta[name="hexa-key"]'
    ? document.querySelectorAll('meta').find(node => node.attributes.name === 'hexa-key')
    : originalQuery(selector);
  return document;
}

function fixture() {
  return {
    mode: 'hardware', epoch: 41, error: '', install: {running: false},
    floor_trial_supported: true, crawl_trial_supported: true,
    forward_six_version: 5, turn_version: 3, drive_version: 12,
    drive_profiles: {
      '0': {version:12,trajectory_version:5,frame_count:381,pause_ms:1000,paces:[
        {interval_ms:50,sample_count:380,repeat_sample_count:380},
        {interval_ms:40,sample_count:380,repeat_sample_count:380},
        {interval_ms:20,sample_count:380,repeat_sample_count:380},
        {interval_ms:20,sample_count:209,repeat_sample_count:209}]},
      '1': {version:12,trajectory_version:1,frame_count:341,pause_ms:1000,paces:[
        {interval_ms:50,sample_count:340,repeat_sample_count:340},
        {interval_ms:40,sample_count:340,repeat_sample_count:340},
        {interval_ms:20,sample_count:340,repeat_sample_count:340},
        {interval_ms:20,sample_count:189,repeat_sample_count:189}]},
      '2': {...clone(pairedDirections['0']), directions: clone(pairedDirections)}
    },
    state: {
      protocol: 'HEXACAL1', seq: 3, ok: true, selected: 0,
      armed: false, off_confirmed: true, fault: false, moving: false,
      current: 375, target: 375, extended: false, count: 18, boards: [true, true],
      range_min: 150, range_max: 500, message: 'Outputs disabled',
      neutral_all_supported: true, all_active: false,
      cycle_supported: true, cycle_active: false, cycle_phase: 'off', cycle_leg: -1,
      foot_cycle_supported: true, foot_cycle_large_supported: true, cycle_large: false,
      front_lift_supported: true, cycle_front_lift: false,
      step_cycle_supported: true, cycle_step: false, cycle_quick: false,
      sequence_supported: true, cycle_sequence: false,
      forward_supported: true, forward_six_supported: true, forward_six_version: 5, cycle_forward: false,
      stand_supported: true, stand_active: false,
      repeat_supported: true, cycle_repeat: false, repeat_index: 0, repeat_total: 0,
      turn_supported: true, turn_version: 3, cycle_turn: 0, turn_hold: false,
      drive_supported: true, drive_version: 12, cycle_drive: false, drive_pace: 0, drive_gait: 0, drive_hold: false,
      joints: Array.from({length: 18}, (_, id) => ({id, center: 375, low: 150, high: 500, flags: 15, direction: 1})),
    },
  };
}

async function harness(next = fixture()) {
  const document = documentFromHtml(), window = new Element('window'), requests = [], intervals = [];
  const initial = {mode: 'disconnected', state: null, epoch: 0, install: {running: false}};
  let context;
  const sandbox = {
    document, window, console, setTimeout: () => 1, clearTimeout: () => {},
    setInterval: (callback, delay) => intervals.push({callback, delay}),
    fetch: async (url, options = {}) => {
      const body = options.body ? JSON.parse(options.body) : null;
      requests.push({url, options, body});
      let response;
      if (url === '/api/ports') response = [];
      else if (url === '/api/state') response = initial;
      else if (url === '/api/action') response = clone(vm.runInContext('snapshot', context));
      else throw new Error('Unexpected mocked API path: ' + url);
      return {ok: true, json: async () => response};
    },
  };
  context = vm.createContext(sandbox);
  vm.runInContext(source, context, {filename: path.join(web, 'app.js')});
  // Complete only startup promises. Timers are deliberately never executed.
  for (let i = 0; i < 8; ++i) await Promise.resolve();
  context.update(clone(next));
  requests.length = 0;
  const get = id => {
    const found = document.getElementById(id);
    assert.ok(found, 'Missing shipped HTML element #' + id);
    return found;
  };
  return {
    context, document, window, get, requests, intervals,
    actions: () => requests.filter(request => request.url === '/api/action').map(request => request.body),
    render: () => context.render(),
    update: value => context.update(clone(value)),
    check: (id, checked = true) => { get(id).checked = checked; context.render(); },
    change: async (id, value) => { get(id).value = String(value); await get(id).dispatch('change'); },
    click: async id => get(id).dispatch('click'),
    acknowledge: () => {
      for (const id of ['driveSupported', 'driveChecked', 'drivePaceChecked', 'driveCatch']) get(id).checked = true;
      context.render();
    },
  };
}

async function legacyHarness(next = fixture()) {
  const h = await harness(next);
  await h.change('driveGait', 0);
  await h.change('drivePace', 0);
  return h;
}

const tests = [];
const test = (name, run) => tests.push({name, run});

test('HTML exposes the six directions, four paces, and bounded finite cycle options', async () => {
  const h = await harness();
  for (const id of ['driveGait', 'driveGaitHint', 'driveSupported', 'drivePreviewBtn', 'driveChecked', 'drivePaceChecked', 'drivePaceRow', 'driveCatch', 'driveFloorBtn', 'driveHint', 'driveTiming', 'driveFloorTiming']) h.get(id);
  assert.deepEqual(h.get('driveDirection').options.map(option => Number(option.value)), [0, 1, -1, 2, 3, 4]);
  assert.deepEqual(h.get('drivePace').options.map(option => Number(option.value)), [0, 1, 2, 3]);
  assert.deepEqual(h.get('drivePace').options.map(option => option.textContent), ['Checked pace', 'Faster trial', 'Quick trial', 'Rapid trial']);
  assert.equal(h.get('drivePace').value, '3');
  assert.deepEqual(h.get('driveGait').options.map(option => Number(option.value)), [2, 0, 1]);
  assert.equal(h.get('driveGait').value, '2');
  assert.equal(h.get('drivePace').disabled, true);
  assert.deepEqual(h.get('driveCycles').options.map(option => Number(option.value)), [1, 2, 3, 4, 5]);
  assert.equal(h.get('drivePreviewBtn').disabled, true, 'Hardware preview needs the support acknowledgement');
  assert.equal(h.get('driveFloorBtn').disabled, true, 'Floor motion needs both acknowledgements');
  assert.equal(h.actions().length, 0);
});

test('legacy single-leg routes stay in a closed disclosure below visible paired walking controls', async () => {
  const h = await harness(), legacy = h.get('legacyChecks');
  assert.equal(legacy.tagName, 'DETAILS');
  assert.equal('open' in legacy.attributes, false, 'Legacy checks must be collapsed on load');
  assert.equal(legacy.querySelector('summary').textContent, 'Legacy single-leg commissioning checks');
  assert.match(legacy.textContent, /older checks move one leg at a time and do not use the gait selected above/);
  for (const id of ['forwardPanel', 'crawlTrialPanel', 'repeatPanel', 'turnPanel', 'floorPanel']) {
    assert.equal(legacy.querySelector('#' + id), h.get(id), id + ' must remain inside the legacy disclosure');
  }
  for (const id of ['driveTitle', 'driveGait', 'drivePreviewBtn', 'driveFloorBtn', 'stopBtn']) {
    assert.equal(legacy.querySelector('#' + id), null, id + ' must remain outside legacy controls');
    for (let node = h.get(id); node; node = node.parentElement) {
      assert.notEqual(node.tagName, 'DETAILS', id + ' must be visible without opening a disclosure');
      assert.equal(node.hidden, false);
    }
  }
  assert.ok(html.indexOf('id="driveTitle"') < html.indexOf('id="legacyChecks"'));
  for (const direction of [0, 1, -1, 2, 3, 4]) {
    await h.change('driveDirection', direction);
    assert.equal(h.get('driveGait').value, '2');
  }
  await legacy.dispatch('toggle');
  assert.equal(h.actions().length, 0, 'Browsing legacy checks must never start motion');
});

test('preview sends one cycle for every direction and pace, regardless of chosen floor cycles', async () => {
  for (const direction of [0, 1, -1, 2, 3, 4]) for (const pace of [0, 1, 2, 3]) {
    const h = await legacyHarness();
    await h.change('driveDirection', direction);
    await h.change('drivePace', pace);
    await h.change('driveCycles', 5);
    h.check('driveSupported');
    assert.equal(h.get('drivePreviewBtn').disabled, false);
    await h.click('drivePreviewBtn');
    assert.deepEqual(h.actions(), [{action: 'drive_preview', epoch: 41, direction, cycles: 1, pace, gait: 0, supported: true}]);
  }
});

test('floor sends selected finite cycles and requires preview acknowledgement for every nonzero pace', async () => {
  for (const direction of [0, 1, -1, 2, 3, 4]) for (const pace of [0, 1, 2, 3]) for (const cycles of [1, 5]) {
    const h = await legacyHarness();
    await h.change('driveDirection', direction);
    await h.change('drivePace', pace);
    await h.change('driveCycles', cycles);
    h.check('driveChecked');
    assert.equal(h.get('driveFloorBtn').disabled, true, 'Catch acknowledgement is required');
    h.check('driveCatch');
    assert.equal(h.get('drivePaceRow').hidden, !pace);
    assert.equal(h.get('driveFloorBtn').disabled, !!pace);
    if (pace) h.check('drivePaceChecked');
    assert.equal(h.get('driveFloorBtn').disabled, false);
    await h.click('driveFloorBtn');
    assert.deepEqual(h.actions(), [{action: 'drive_floor', epoch: 41, direction, cycles, pace, gait: 0,
      floor_checked: true, pace_checked: !!pace, catch_ready: true}]);
    assert.equal(h.get('driveCatch').checked, false, 'Each floor attempt requires a fresh catch acknowledgement');
  }
});

test('every start remains disabled when readiness or output state is unsafe', async () => {
  const cases = [
    ['disconnected', n => { n.mode = 'disconnected'; n.state = null; }],
    ['lost link', n => { n.mode = 'lost'; }],
    ['armed', n => { n.state.armed = true; n.state.off_confirmed = false; }],
    ['movement in progress', n => { n.state.moving = true; }],
    ['combined neutral active', n => { n.state.all_active = true; }],
    ['cycle active', n => { n.state.cycle_active = true; }],
    ['standing active', n => { n.state.stand_active = true; }],
    ['shutdown unconfirmed', n => { n.state.off_confirmed = false; }],
    ['faulted', n => { n.state.fault = true; }],
    ['five legs', n => { n.state.count = 15; }],
    ['first board missing', n => { n.state.boards[0] = false; }],
    ['second board missing', n => { n.state.boards[1] = false; }],
    ['incomplete identity', n => { n.state.joints[17].flags = 14; }],
    ['unchecked direction', n => { n.state.joints[17].direction = 0; }],
    ['missing eighteenth calibration', n => { n.state.joints.pop(); }],
    ['drive unavailable', n => { n.state.drive_supported = false; }],
    ['drive firmware mismatch', n => { n.state.drive_version = 13; }],
    ['previous drive firmware', n => { n.state.drive_version = 10; }],
    ['previous slower forward firmware', n => { n.state.drive_version = 9; }],
    ['previous slower forward app', n => { n.drive_version = 9; }],
    ['matching but previous slower forward app and firmware', n => { n.state.drive_version = n.drive_version = 9; }],
    ['previous short forward stride firmware', n => { n.state.drive_version = 8; }],
    ['previous short forward stride app', n => { n.drive_version = 8; }],
    ['matching but previous short forward stride app and firmware', n => { n.state.drive_version = n.drive_version = 8; }],
    ['previous continuous paired firmware', n => { n.state.drive_version = 7; }],
    ['previous continuous paired app', n => { n.drive_version = 7; }],
    ['matching but previous continuous paired app and firmware', n => { n.state.drive_version = n.drive_version = 7; }],
    ['previous coordinated firmware', n => { n.state.drive_version = 6; }],
    ['previous coordinated app', n => { n.drive_version = 6; }],
    ['matching but previous coordinated app and firmware', n => { n.state.drive_version = n.drive_version = 6; }],
    ['previous brief-overlap firmware', n => { n.state.drive_version = n.drive_version = 5; }],
    ['previous drive firmware with inter-cycle pauses', n => { n.state.drive_version = 3; }],
    ['previous drive app with inter-cycle pauses', n => { n.drive_version = 3; }],
    ['matching but previous drive app and firmware', n => { n.state.drive_version = n.drive_version = 3; }],
    ['legacy quick firmware', n => { n.state.drive_version = 2; }],
    ['legacy quick app', n => { n.drive_version = 2; }],
    ['old drive firmware', n => { n.state.drive_version = 1; }],
    ['old drive app', n => { n.drive_version = 1; }],
    ['matching but old drive app and firmware', n => { n.state.drive_version = n.drive_version = 1; }],
    ['drive app metadata absent', n => { delete n.drive_version; }],
  ];
  for (const [reason, mutate] of cases) for (const pace of [0, 3]) {
    const next = fixture(); mutate(next);
    const h = await harness(next); await h.change('drivePace', pace); h.acknowledge();
    assert.equal(h.get('drivePreviewBtn').disabled, true, reason + ': preview');
    assert.equal(h.get('driveFloorBtn').disabled, true, reason + ': floor');
    await h.click('drivePreviewBtn'); await h.click('driveFloorBtn');
    assert.equal(h.actions().length, 0, reason + ': disabled buttons must not submit');
  }
  for (const direction of [0, 1, -1, 2, 3, 4]) {
    const next = fixture();
    if (direction) ++next.state.turn_version; else ++next.state.forward_six_version;
    const h = await harness(next); await h.change('driveDirection', direction); h.acknowledge();
    assert.equal(h.get('drivePreviewBtn').disabled, true, 'Selected trajectory version must match');
    assert.equal(h.get('driveFloorBtn').disabled, true);
  }
  const h = await harness(); h.acknowledge();
  vm.runInContext('busy = true; render()', h.context);
  assert.equal(h.get('drivePreviewBtn').disabled, true);
  assert.equal(h.get('driveFloorBtn').disabled, true);
});

test('direction and pace changes reset acknowledgements without submitting motion', async () => {
  for (const [id, value] of [['driveDirection', -1], ['drivePace', 1], ['drivePace', 2], ['drivePace', 3], ['driveGait', 1]]) {
    const h = await legacyHarness(); h.acknowledge();
    await h.change(id, value);
    for (const check of ['driveChecked', 'drivePaceChecked', 'driveCatch']) assert.equal(h.get(check).checked, false, id + ' must reset ' + check);
    assert.equal(h.get('driveFloorBtn').disabled, true);
    assert.equal(h.actions().length, 0);
  }
  const h = await legacyHarness();
  await h.change('driveCycles', 5);
  for (const id of ['driveSupported', 'driveChecked', 'drivePaceChecked', 'driveCatch']) {
    h.get(id).checked = true;
    await h.get(id).dispatch('change');
  }
  h.render(); h.render();
  assert.equal(h.actions().length, 0, 'Changing controls and rendering cannot start movement');
});

test('switching between all paces requires a fresh matching supported preview', async () => {
  for (const from of [0, 1, 2, 3]) for (const to of [0, 1, 2, 3]) {
    if (from === to) continue;
    const h = await legacyHarness();
    await h.change('drivePace', from); h.acknowledge();
    assert.equal(h.get('driveFloorBtn').disabled, false);
    await h.change('drivePace', to);
    for (const id of ['driveSupported', 'driveChecked', 'drivePaceChecked', 'driveCatch']) {
      assert.equal(h.get(id).checked, false, `Pace ${from} to ${to} must reset ${id}`);
    }
    assert.equal(h.get('driveFloorBtn').disabled, true);
    assert.equal(h.get('drivePreviewBtn').disabled, true);
    assert.equal(h.get('drivePaceRow').hidden, to === 0);
    assert.equal(h.actions().length, 0);
  }
});

test('quick trial explains its relative timing and active status uses actual controller pace', async () => {
  const h = await legacyHarness();
  await h.change('drivePace', 2);
  assert.match(h.get('driveTiming').textContent, /nominally 9\.6 seconds/i);
  assert.match(h.get('driveTiming').textContent, /1-second initial and final neutral holds/i);
  assert.match(h.get('driveTiming').textContent, /actual hardware execution can take longer/i);
  assert.match(h.get('drivePaceRow').textContent, /direction, gait and pace/i);
  assert.equal(h.actions().length, 0);
  for (const [pace, name] of [[0, 'checked pace'], [1, 'faster trial'], [2, 'quick trial'], [3, 'rapid trial']]) {
    const next = fixture();
    Object.assign(next.state, {armed: true, off_confirmed: false, cycle_active: true,
      cycle_forward: true, cycle_drive: true, cycle_repeat: true, cycle_phase: 'lift',
      repeat_index: 1, repeat_total: 1, drive_pace: pace});
    const active = await harness(next);
    assert.equal(active.get('drivePace').value, '3', 'Fresh UI still has its default selection');
    assert.match(active.get('driveHint').textContent, new RegExp('Running ' + name + '\\.', 'i'));
    assert.equal(active.get('drivePreviewBtn').disabled, true);
    assert.equal(active.get('driveFloorBtn').disabled, true);
  }
});

test('rapid trial shows direction-specific nominal timings and hardware timing limits', async () => {
  const h = await legacyHarness();
  await h.change('drivePace', 3);
  for (const direction of [0, 1, -1, 2, 3, 4]) {
    await h.change('driveDirection', direction);
    const timing = h.get('driveTiming').textContent;
    assert.match(timing, direction === 0
      ? /nominally 6\.18 seconds for one cycle/i
      : /nominally 6\.66 seconds for one cycle/i);
    assert.match(timing, /including the initial and final holds/i);
    assert.match(timing, /no extra pause between them/i);
    assert.match(timing, /actual hardware execution can take longer/i);
    assert.match(timing, /Preview first, then try one floor cycle/i);
    assert.equal(h.get('drivePaceRow').hidden, false);
    assert.equal(h.actions().length, 0);
  }
});

test('every pace explains direct repeats while keeping initial and final holds and a finite floor run', async () => {
  const h = await legacyHarness();
  for (const pace of [0, 1, 2, 3]) {
    await h.change('drivePace', pace);
    await h.change('driveCycles', 5);
    assert.match(h.get('driveTiming').textContent, /1-second initial and final neutral holds/i);
    assert.match(h.get('driveTiming').textContent, /repeated cycles have no extra pause between them/i);
    assert.match(h.get('driveGaitHint').textContent, /one leg steps at a time/i);
    assert.doesNotMatch(h.get('driveTiming').textContent, /pauses stay the same|seconds per cycle/i);
    assert.match(h.get('driveFloorBtn').textContent, /5 cycles, then stand/i);
    assert.match(h.get('drivePreviewBtn').textContent, /one cycle/i);
    assert.equal(h.actions().length, 0);
  }
  assert.match(h.get('repeatPanel').textContent, /without releasing the legs or adding a pause between cycles/i);
  assert.match(h.get('repeatPanel').textContent, /finish in standing neutral hold/i);
});

test('selected floor durations account for trimmed repeats across directions and paces', async () => {
  const h = await legacyHarness();
  // Independent expected totals for 1, 2, and 5 cycles, including both holds.
  const totals = [
    {forward: [21, 40, 97], turn: [23.4, 44.6, 108.2], other: [23.4, 44.45, 107.6]},
    {forward: [17.2, 32.4, 78], turn: [19.12, 36.08, 86.96], other: [19.12, 35.96, 86.48]},
    {forward: [9.6, 17.2, 40], turn: [10.56, 19.04, 44.48], other: [10.56, 18.98, 44.24]},
    {forward: [6.18, 10.36, 22.9], turn: [6.66, 11.26, 25.06], other: [6.66, 11.24, 24.98]},
  ];
  for (const pace of [0, 1, 2, 3]) for (const direction of [0, 1, -1, 2, 3, 4]) {
    await h.change('drivePace', pace);
    await h.change('driveDirection', direction);
    const expected = totals[pace][direction === 0 ? 'forward' : Math.abs(direction) === 1 ? 'turn' : 'other'];
    for (const [index, cycles] of [1, 2, 5].entries()) {
      await h.change('driveCycles', cycles);
      assert.equal(h.get('driveFloorTiming').textContent,
        `Selected floor run: nominally ${expected[index]} seconds for ${cycles} ${cycles === 1 ? 'cycle' : 'cycles'}, then stand. Actual execution can take longer.`,
        `Direction ${direction}, pace ${pace}, cycles ${cycles}`);
      assert.match(h.get('drivePreviewBtn').textContent, /one cycle/i);
      assert.equal(h.actions().length, 0, 'Timing changes cannot start movement');
    }
  }
});

test('calibration, installed count, and connection-mode changes reset direction-specific checks', async () => {
  for (const [name, mutate] of [
    ['center', next => { ++next.state.joints[0].center; }],
    ['limits', next => { ++next.state.joints[1].low; }],
    ['direction', next => { next.state.joints[2].direction = -1; }],
    ['identity', next => { next.state.joints[3].flags = 14; }],
    ['count', next => { next.state.count = 15; }],
    ['mode', next => { next.mode = 'demo'; }],
  ]) {
    const h = await harness(); h.acknowledge();
    const next = fixture(); mutate(next); h.update(next);
    for (const id of ['driveChecked', 'drivePaceChecked', 'driveCatch']) assert.equal(h.get(id).checked, false, name + ' must reset ' + id);
    assert.equal(h.actions().length, 0);
  }
  const h = await harness(); h.acknowledge();
  const heartbeat = fixture(); ++heartbeat.state.seq; h.update(heartbeat);
  assert.equal(h.get('driveChecked').checked, true, 'A heartbeat must not erase a valid check');
  assert.equal(h.get('drivePaceChecked').checked, true);
});

test('supported drive preview banner promises release even when firmware reports cycle_repeat', async () => {
  for (const direction of [0, 1, -1, 2, 3, 4]) for (const pace of [0, 3]) {
    const next = fixture();
    Object.assign(next.state, {armed: true, off_confirmed: false, cycle_active: true, cycle_forward: true,
      cycle_drive: true, cycle_repeat: true, repeat_index: 1, repeat_total: 1,
      cycle_turn: direction, cycle_phase: 'lift', cycle_leg: 0, drive_pace: pace, drive_hold: false, turn_hold: false});
    const h = await harness(next);
    assert.match(h.get('banner').textContent, /support/i);
    assert.match(h.get('banner').textContent, /release/i);
    assert.doesNotMatch(h.get('banner').textContent, /standing hold|catch directly/i);
    assert.equal(h.get('drivePreviewBtn').disabled, true);
    assert.equal(h.get('driveFloorBtn').disabled, true);
    for (const id of ['driveDirection', 'drivePace', 'driveCycles', 'driveGait']) assert.equal(h.get(id).disabled, true);
  }
});

test('floor drive and completed standing hold describe their powered end state', async () => {
  const next = fixture();
  Object.assign(next.state, {armed: true, off_confirmed: false, cycle_active: true, cycle_forward: true,
    cycle_drive: true, cycle_repeat: true, repeat_index: 2, repeat_total: 5,
    cycle_turn: 0, cycle_phase: 'advance', drive_pace: 3, drive_hold: true});
  const h = await harness(next);
  assert.match(h.get('banner').textContent, /standing hold/i);
  assert.match(h.get('banner').textContent, /catch/i);
  assert.doesNotMatch(h.get('banner').textContent, /automatic release at the end/i);
  const standing = fixture();
  Object.assign(standing.state, {armed: true, off_confirmed: false, stand_active: true});
  h.update(standing);
  assert.match(h.get('banner').textContent, /standing hold active/i);
  assert.equal(h.get('driveFloorBtn').disabled, true);
  assert.equal(h.actions().length, 0);
});

test('Stop and Escape are global; background events request only a USB-owner stop', async () => {
  const next = fixture(); Object.assign(next.state, {armed: true, off_confirmed: false,
    cycle_active: true, cycle_drive: true, drive_pace: 3, cycle_phase: 'lift'});
  const h = await harness(next);
  vm.runInContext('busy = true; render()', h.context);
  await h.click('stopBtn');
  assert.deepEqual(h.actions().at(-1), {action: 'stop', epoch: 41});
  await h.document.dispatch('keydown', {key: 'Escape'});
  assert.deepEqual(h.actions().at(-1), {action: 'stop', epoch: 41});
  h.document.hidden = true; await h.document.dispatch('visibilitychange');
  assert.deepEqual(h.actions().at(-1), {action: 'background_stop'});
  assert.equal(h.requests.at(-1).options.keepalive, true);
  await h.window.dispatch('pagehide');
  assert.deepEqual(h.actions().at(-1), {action: 'background_stop'});
  assert.equal(h.requests.at(-1).options.keepalive, true);
});

test('visible resume and focus immediately refresh activity without starting motion', async () => {
  const h = await harness(); h.acknowledge();
  h.document.hidden = true;
  await h.document.dispatch('visibilitychange');
  assert.deepEqual(h.actions(), []);
  h.document.hidden = false;
  await h.document.dispatch('visibilitychange');
  assert.deepEqual(h.actions(), [{action: 'pulse'}]);
  await h.window.dispatch('focus');
  assert.deepEqual(h.actions(), [{action: 'pulse'}, {action: 'pulse'}]);
  assert.equal(h.get('driveChecked').checked, true, 'Activity alone must not reset checks');
  assert.equal(h.get('driveCatch').checked, true);
});

test('hidden focus and the unchanged periodic heartbeat never refresh activity', async () => {
  const h = await harness();
  const heartbeat = h.intervals.find(interval => interval.delay === 400);
  assert.ok(heartbeat, 'Keep the existing 400 ms heartbeat cadence');
  h.document.hidden = true;
  await h.window.dispatch('focus');
  await heartbeat.callback();
  assert.deepEqual(h.actions(), []);
  h.document.hidden = false;
  await heartbeat.callback();
  assert.deepEqual(h.actions(), [{action: 'pulse'}]);
});

test('resume events share the pending heartbeat guard and recover after a failed pulse', async () => {
  const h = await harness(), fetch = h.context.fetch;
  const heartbeat = h.intervals.find(interval => interval.delay === 400);
  let rejectPulse;
  h.context.fetch = async (...args) => {
    await fetch(...args);
    return new Promise((resolve, reject) => { rejectPulse = reject; });
  };
  const focus = h.window.dispatch('focus');
  await Promise.resolve();
  await h.document.dispatch('visibilitychange');
  await heartbeat.callback();
  assert.deepEqual(h.actions(), [{action: 'pulse'}], 'Do not overlap heartbeat requests');
  rejectPulse(new Error('Service unavailable'));
  await focus;
  assert.deepEqual(h.actions(), [{action: 'pulse'}], 'A failed pulse must not retry any motion');
  h.context.fetch = fetch;
  await h.window.dispatch('focus');
  assert.deepEqual(h.actions(), [{action: 'pulse'}, {action: 'pulse'}]);
});

test('overlap Checked floor needs a fresh supported preview and includes gait in requests', async () => {
  const preview = await legacyHarness(); await preview.change('driveGait', 1); preview.check('driveSupported');
  await preview.click('drivePreviewBtn');
  assert.deepEqual(preview.actions(), [{action:'drive_preview',epoch:41,direction:0,cycles:1,pace:0,gait:1,supported:true}]);
  const h = await legacyHarness(); await h.change('driveGait', 1); h.check('driveChecked'); h.check('driveCatch');
  assert.equal(h.get('driveFloorBtn').disabled,true); await h.click('driveFloorBtn'); assert.equal(h.actions().length,0);
  h.check('drivePaceChecked'); await h.click('driveFloorBtn');
  assert.equal(h.actions()[0].gait,1); assert.equal(h.actions()[0].pace_checked,true);
});

test('nonforward direction resets overlap without sending movement', async () => {
  const h = await legacyHarness(); await h.change('driveGait',1); h.acknowledge(); await h.change('driveDirection',-1);
  assert.equal(h.get('driveGait').value,'0'); assert.equal(h.get('driveGait').disabled,false);
  assert.equal(h.get('driveGait').options.find(o=>o.value==='1').disabled,true);
  assert.equal(h.get('driveGait').options.find(o=>o.value==='2').disabled,false);
  assert.equal(h.get('drivePaceChecked').checked,false); assert.equal(h.actions().length,0);
});

test('overlap Rapid timing uses generated sample counts across repeated cycles', async () => {
  const h = await legacyHarness(); await h.change('driveGait',1); await h.change('drivePace',3);
  for(const [cycles,seconds] of [[1,5.78],[2,9.56],[5,20.9]]) {
    await h.change('driveCycles',cycles);
    assert.match(h.get('driveFloorTiming').textContent,new RegExp('nominally '+String(seconds).replace('.', '\\.')+' seconds'));
  }
});

test('coordinated pairs remain the default for every direction with a fixed pace', async () => {
  const h=await harness();
  for(const direction of [0,1,-1,2,3,4]) {
    await h.change('driveDirection',direction);
    assert.equal(h.get('driveGait').value,'2');
    assert.equal(h.get('drivePace').value,'3');
    assert.equal(h.get('drivePace').disabled,true);
    assert.equal(h.get('driveGait').options.find(o=>o.value==='2').disabled,false);
    assert.match(h.get('driveGaitHint').textContent,/pairs lift and swing together in every direction/i);
    assert.match(h.get('driveGaitHint').textContent,direction===0
      ? /forward travel keeps the body moving between steps/i
      : direction===2 ? /pairs place before a full planted push/i : /body advances partway during placement/i);
    if(direction!==0) assert.doesNotMatch(h.get('driveGaitHint').textContent,/continuous body|body moving between steps/i);
    assert.equal(h.actions().length,0);
  }
  await h.change('driveGait',0);
  assert.equal(h.get('drivePace').disabled,false,'Legacy pace remains selectable');
});

test('paired preview and floor commands carry gait 2 and fixed pace 3 in all six directions', async () => {
  for(const direction of [0,1,-1,2,3,4]) {
    const preview=await harness(); await preview.change('driveDirection',direction);
    await preview.change('driveCycles',5); preview.check('driveSupported');
    assert.equal(preview.get('drivePreviewBtn').disabled,false);
    await preview.click('drivePreviewBtn');
    assert.deepEqual(preview.actions(),[{action:'drive_preview',epoch:41,direction,cycles:1,pace:3,gait:2,supported:true}]);
    const floor=await harness(); await floor.change('driveDirection',direction); await floor.change('driveCycles',5);
    floor.check('driveChecked'); floor.check('driveCatch');
    assert.equal(floor.get('driveFloorBtn').disabled,true,'Fresh paired preview acknowledgement is required');
    floor.check('drivePaceChecked');
    await floor.click('driveFloorBtn');
    assert.deepEqual(floor.actions(),[{action:'drive_floor',epoch:41,direction,cycles:5,pace:3,gait:2,floor_checked:true,pace_checked:true,catch_ready:true}]);
  }
});

test('paired timing uses each generated direction schedule including neutral repeat trimming', async () => {
  const h=await harness();
  const profiles=fixture().drive_profiles['2'].directions;
  assert.equal(pairedData.version,7,'These controls require the faster forward stride trajectories');
  assert.ok(new Set(Object.values(pairedData.plans).map(frames=>frames.length)).size>1,'Direction schedules have different lengths');
  for(const direction of [0,1,-1,2,3,4]) {
    const frames=pairedData.plans[String(direction)], profile=profiles[String(direction)];
    assert.equal(profile.trajectory_version,pairedData.version);
    assert.equal(frames.length,profile.frame_count);
    assert.equal(profile.paces[3].sample_count,frames.length-1);
    assert.equal(profile.paces[3].interval_ms,pairedData.interval_ms);
    await h.change('driveDirection',direction);
    const firstSeconds=Number(((2000+(frames.length-1)*pairedData.interval_ms)/1000).toFixed(2));
    assert.ok(h.get('driveTiming').textContent.includes(`Fixed coordinated pace: nominally ${firstSeconds} seconds`));
    for(const cycles of [1,2,5]) {
      await h.change('driveCycles',cycles);
      const seconds=Number(((2000+((frames.length-1)+(cycles-1)*profile.paces[3].repeat_sample_count)*pairedData.interval_ms)/1000).toFixed(2));
      assert.equal(h.get('driveFloorTiming').textContent,`Selected floor run: nominally ${seconds} seconds for ${cycles} ${cycles===1?'cycle':'cycles'}, then stand. Actual execution can take longer.`);
    }
  }
});

test('each paired direction reads its supplied profile without using forward or legacy timings', async () => {
  const next=fixture();
  const directions=[0,1,-1,2,3,4];
  for(const [index,direction] of directions.entries()) {
    const profile=next.drive_profiles['2'].directions[String(direction)];
    profile.pause_ms=500;
    Object.assign(profile.paces[3],{interval_ms:25,sample_count:100+index*20,repeat_sample_count:80+index*20});
  }
  delete next.drive_profiles['2'].paces;
  const h=await harness(next);
  for(const [index,direction] of directions.entries()) {
    await h.change('driveDirection',direction);
    await h.change('driveCycles',2);
    assert.ok(h.get('driveTiming').textContent.includes(`nominally ${3.5+index*0.5} seconds`));
    assert.ok(h.get('driveFloorTiming').textContent.includes(`nominally ${5.5+index} seconds`));
    h.acknowledge();
    assert.equal(h.get('drivePreviewBtn').disabled,false);
    assert.equal(h.get('driveFloorBtn').disabled,false);
  }
});

test('paired commands block missing or mismatched timing in every direction', async () => {
  for(const mutate of [
    next=>{delete next.drive_profiles['2'];},
    next=>{next.drive_profiles['2'].version=7;},
    next=>{next.drive_profiles['2'].version=8;},
    next=>{next.drive_profiles['2'].version=9;},
    next=>{next.drive_profiles['2'].trajectory_version=2;},
    next=>{next.drive_profiles['2'].trajectory_version=3;},
    next=>{next.drive_profiles['2'].trajectory_version=4;},
    next=>{delete next.drive_profiles['2'].directions;},
    (next,direction)=>{delete next.drive_profiles['2'].directions[String(direction)];},
    (next,direction)=>{next.drive_profiles['2'].directions[String(direction)].version=7;},
    (next,direction)=>{next.drive_profiles['2'].directions[String(direction)].version=8;},
    (next,direction)=>{next.drive_profiles['2'].directions[String(direction)].version=9;},
    (next,direction)=>{next.drive_profiles['2'].directions[String(direction)].trajectory_version=2;},
    (next,direction)=>{next.drive_profiles['2'].directions[String(direction)].trajectory_version=3;},
    (next,direction)=>{next.drive_profiles['2'].directions[String(direction)].trajectory_version=4;},
    (next,direction)=>{delete next.drive_profiles['2'].directions[String(direction)].paces[3].repeat_sample_count;}
  ]) for(const direction of [0,1,-1,2,3,4]) {
    const next=fixture(); mutate(next,direction); const h=await harness(next);
    await h.change('driveDirection',direction); h.acknowledge();
    assert.equal(h.get('drivePreviewBtn').disabled,true);
    assert.equal(h.get('driveFloorBtn').disabled,true);
    await h.click('drivePreviewBtn'); await h.click('driveFloorBtn');
    assert.equal(h.actions().length,0);
    assert.match(h.get('driveTiming').textContent,/matching movement timing is unavailable/i);
  }
});

test('missing another paired direction leaves the selected matching direction available', async () => {
  for(const direction of [0,1,-1,2,3,4]) {
    const next=fixture();
    delete next.drive_profiles['2'].directions[direction===0?'1':'0'];
    const h=await harness(next); await h.change('driveDirection',direction); h.acknowledge();
    assert.equal(h.get('drivePreviewBtn').disabled,false);
    assert.equal(h.get('driveFloorBtn').disabled,false);
  }
});

test('real paired lift, swing, and lower telemetry names both moving legs in every direction', async () => {
  const groups = [[0, 'Right front + Left rear'], [3, 'Left front + Right rear'], [1, 'Right middle + Left middle']];
  const phases = {lift:'Lifting both feet', swing:'Swinging both feet', lower:'Lowering both feet'};
  for (const direction of [0, 1, -1, 2, 3, 4]) for (const [leg, pair] of groups) for (const [phase, label] of Object.entries(phases)) {
    const next=fixture(); Object.assign(next.state,{armed:true,off_confirmed:false,cycle_active:true,
      cycle_drive:true,drive_gait:2,drive_pace:3,cycle_phase:phase,cycle_leg:leg,cycle_turn:direction,repeat_index:1,repeat_total:1});
    const h=await harness(next);
    assert.equal(h.get('outputBadge').textContent,label);
    assert.ok(h.get('banner').textContent.includes(pair));
    assert.ok(h.get('banner').textContent.includes(label.toLowerCase()));
    assert.ok(h.get('motionHint').textContent.includes(pair + ' move together.'));
    assert.doesNotMatch(h.get('motionHint').textContent,/only leg moving|one foot/i);
    assert.match(h.get('driveHint').textContent,/coordinated leg pairs/i);
    for(const id of ['driveDirection','driveGait','drivePace','driveCycles']) assert.equal(h.get(id).disabled,true);
    assert.equal(h.actions().length,0);
  }
});

test('paired pace cannot be altered by stale DOM values and gait changes invalidate acknowledgements', async () => {
  const h=await harness(); h.acknowledge();
  h.get('drivePace').value='0';
  await h.click('drivePreviewBtn');
  assert.equal(h.actions()[0].pace,3); assert.equal(h.actions()[0].gait,2);
  const clean=await harness(); const saved=clone(fixture().state.joints);
  clean.acknowledge(); await clean.change('driveGait',0);
  for(const id of ['driveSupported','driveChecked','drivePaceChecked','driveCatch']) assert.equal(clean.get(id).checked,false);
  clean.acknowledge(); await clean.change('driveGait',2);
  for(const id of ['driveSupported','driveChecked','drivePaceChecked','driveCatch']) assert.equal(clean.get(id).checked,false);
  assert.deepEqual(clone(vm.runInContext('snapshot.state.joints',clean.context)),saved);
  assert.equal(clean.actions().length,0);
});


test('phone-owned idle and continuous runs lock desktop motion without revoking on hide', async () => {
  for(const running of [false,true]) {
    const next=fixture(); Object.assign(next.state,{control_owner:'phone',phone_supported:true,phone_version:1,
      hold_version:2,hold_active:running,hold_requested:running,hold_id:running?22:0,hold_recovering:false,
      armed:running,off_confirmed:!running,cycle_active:running,cycle_drive:running,cycle_forward:running,
      cycle_repeat:running,repeat_index:running?9:0,repeat_total:0,drive_gait:running?2:0,
      drive_hold:running,drive_pace:running?3:0,cycle_phase:running?'lift':'off'});
    const h=await harness(next); h.acknowledge();
    assert.match(h.get('banner').textContent,/Phone controls active/);
    assert.doesNotMatch(h.get('driveFloorBtn').textContent,/of 0/);
    for(const id of ['armBtn','standBtn','neutralAllBtn','drivePreviewBtn','driveFloorBtn','saveCenterBtn','direction','legCount']) assert.equal(h.get(id).disabled,true,id);
    h.document.hidden=true; await h.document.dispatch('visibilitychange');
    assert.deepEqual(h.actions(),running?[{action:'background_stop'}]:[]);
    await h.click('stopBtn');
    assert.deepEqual(h.actions().at(-1),{action:'stop',epoch:41});
  }
});


test('lost USB keeps error feedback visible despite cached phone ownership', async () => {
  const next=fixture(); next.mode='lost';next.error='Connection lost. Stop is unconfirmed; disconnect the servo battery.';
  next.state.control_owner='phone';
  const h=await harness(next);
  assert.equal(h.get('banner').textContent,next.error);
  assert.match(h.get('footerStatus').textContent,/Connection lost/);
  assert.equal(h.get('driveFloorBtn').disabled,true);
});

(async () => {
  let failures = 0;
  for (const {name, run} of tests) {
    try { await run(); console.log('PASS: ' + name); }
    catch (error) { ++failures; console.error('FAIL: ' + name + '\n' + error.stack); }
  }
  console.log(`${tests.length - failures}/${tests.length} Walking UI behavior groups passed`);
  process.exitCode = failures ? 1 : 0;
})();
