'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const {EventEmitter} = require('node:events');
const code = fs.readFileSync(path.join(__dirname, '../src/steam_library_toolkit/resources/node_bridge/steam_client_collect.cjs'), 'utf8');

async function run(mode, request = {}) {
  let now = 0, user, finishWeb, webCalls = 0;
  const tick = () => new Promise(resolve => setImmediate(resolve));
  const events = [], options = [], loginOptions = [], timers = [];
  const process = new EventEmitter();
  process.stdin = new EventEmitter();
  process.stdin.setEncoding = () => {};
  process.stdout = {write: line => events.push(JSON.parse(line))};
  process.exit = () => {};
  class User extends EventEmitter {
    constructor(opts) {
      super();
      options.push(opts);
      user = this;
      this.steamID = {getSteamID64: () => '76561198000000001'};
      this.picsCache = {packages: {1: {packageinfo: {appids: [10]}}},
        apps: {10: {appinfo: {common: {name: 'Game', type: 'Game'}}}}};
    }
    logOn() {
      queueMicrotask(() => {
        if (mode === 'cm-stalled') return;
        if (mode === 'auth-error') { this.emit('error', {eresult: 5, message: 'secret-refresh-token'}); return; }
        if (mode === 'early-web') this.emit('webSession', '', ['steamLoginSecure=account%7C%7Cprivate-access']);
        const list = [{package_id: 1, owner_id: 1, flags: 0}];
        if (mode === 'early-cache') {
          this.licenses = list;
          this.picsCache.ownershipModified = 1;
          this.emit('ownershipCached');
        }
        this.emit('loggedOn');
        if (mode !== 'web-stalled') this.emit('webSession', '', ['steamLoginSecure=76561198000000001%7C%7Cprivate-access']);
        if (mode === 'licenses-stalled') return;
        this.emit('licenses', list);
        this.licenses = list;
        if (!['cache-stalled', 'slow-web', 'invalid-web', 'web-error'].includes(mode)) this.emit('ownershipCached');
      });
    }
    logOff() {}
    getOwnedPackages() {
      if (mode === 'bad-cache') throw Error('secret-cache');
      return [1];
    }
    getProductInfo() { throw Error('duplicate app download'); }
    _send(header, bytes, callback) {
      if (mode === 'no-playtime') {
        this.latePlaytime = () => callback(Buffer.from('late'), {proto: {eresult: 1}});
        return;
      }
      if (mode === 'unsupported') throw Error('unsupported protocol');
      if (mode === 'denied') return callback(Buffer.from('private-access'), {proto: {eresult: 15}});
      if (mode === 'missing-eresult') return callback(Buffer.from('private-access'), {});
      callback(Buffer.from('response'), {proto: {eresult: 1}});
    }
  }
  class LoginSession extends EventEmitter {
    constructor(platform, opts) {
      super(); loginOptions.push(opts);
      this.steamID = {getSteamID64: () => '76561198000000001'};
      this.refreshToken = 'secret-refresh-token';
    }
    async startWithQR() { queueMicrotask(() => this.emit('authenticated')); return {qrChallengeUrl: 'qr'}; }
    cancelLoginAttempt() {}
  }
  const schema = {
    CPlayer_GetLastPlayedTimes_Request: {encode: () => ({finish: () => Buffer.alloc(0)})},
    CPlayer_GetLastPlayedTimes_Response: {
      decode: () => { if (mode === 'bad-protobuf') throw Error('bad wire'); return {}; },
      toObject: () => ({games: [{appid: 10, playtime_forever: 5}]}),
    },
  };
  const dependencies = {
    './steam_pics_adapter.cjs': require('../src/steam_library_toolkit/resources/node_bridge/steam_pics_adapter.cjs'),
    'steam-user/enums/ELicenseFlags.js': {Expired: 8},
    'node:perf_hooks': {performance: {now: () => now}},
    './steam_web_sources.cjs': {collectWebSources: async () => {
      webCalls++;
      if (mode === 'web-error') throw {code: 'ACCOUNT_MISMATCH'};
      if (mode === 'slow-web') await new Promise(resolve => { finishWeb = resolve; });
      const source = {state: 'complete', completeness: {verified: true}, records: []};
      return {client: source, family: mode === 'invalid-web' ? {state: 'partial'} : source, api: null};
    }},
    './steam_playtime.cjs': require('../src/steam_library_toolkit/resources/node_bridge/steam_playtime.cjs'), 'steam-user': User,
    'steam-session': {LoginSession, EAuthTokenPlatformType: {SteamClient: 1}},
    'qrcode-terminal': {generate: (url, opts, callback) => callback('qr')},
    crypto: require('node:crypto'), 'steam-user/protobufs/generated/_load.js': schema,
    'steam-user/enums/EMsg.js': {ServiceMethodCallFromClient: 151}};
  const sandbox = {process, Buffer, require: name => dependencies[name],
    setTimeout: (callback, ms) => {
      const timer = {callback, at: now + ms, active: true}; timers.push(timer); return timer;
    }, clearTimeout: timer => { timer.active = false; }};
  const licenseModule = {exports: {}};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,
    '../src/steam_library_toolkit/resources/node_bridge/steam_licenses.cjs'), 'utf8'),
  {...sandbox, module: licenseModule});
  dependencies['./steam_licenses.cjs'] = licenseModule.exports;
  vm.runInNewContext(code, sandbox);
  process.stdin.emit('data', JSON.stringify({refresh_token: 'secret-refresh-token', steam_id: '76561198000000001', ...request}));
  process.stdin.emit('end');
  await tick();
  return {events, options, loginOptions, user, webCalls,
    result: () => events.find(e => e.event === 'result'),
    async releaseWeb() { finishWeb(); await tick(); },
    async ready() { user.emit('ownershipCached'); await tick(); },
    async advanceTo(end) {
      while (true) {
        const next = timers.filter(t => t.active && t.at <= end).sort((a, b) => a.at - b.at)[0];
        if (!next) break;
        now = next.at;
        next.active = false;
        next.callback();
        await tick();
      }
      now = end;
    }};
}

test('unavailable experimental playtime protocol still returns license membership', async () => {
  for (const [mode, code] of [['unsupported', 'PLAYTIME_REQUEST_FAILED'], ['denied', 'PLAYTIME_REQUEST_FAILED'],
    ['missing-eresult', 'PLAYTIME_RESPONSE_INVALID'], ['bad-protobuf', 'PLAYTIME_RESPONSE_INVALID']]) {
    const {events, options} = await run(mode);
    const result = events.find(e => e.event === 'result');
    assert.equal(result.license_status, 'ok');
    assert.equal(result.licenses[0].appid, 10);
    assert.equal(result.playtime_status, 'failed');
    assert.equal(result.playtime_error_code, code);
    assert.doesNotMatch(JSON.stringify(result), /private-access|bad wire|unsupported protocol/);
    assert.equal(result.playtimes.length, 0);
    assert.equal(Object.hasOwn(result, 'access_token'), false);
    assert.equal(options[0].dataDirectory, null);
    assert.equal(options[0].renewRefreshTokens, false);
    assert.equal(options[0].changelistUpdateInterval, 0);
  }
});

test('client playtime preserves missing fields as null', async () => {
  const {events} = await run('ok');
  const result = events.find(e => e.event === 'result');
  assert.equal(result.playtime_status, 'ok');
  assert.equal(Object.hasOwn(result, 'playtime_error_code'), false);
  assert.equal(result.missing_appinfo, 0);
  assert.equal(result.playtimes[0].playtime_forever, 5);
  assert.equal(result.playtimes[0].playtime_2weeks, null);
});

test('authentication errors expose only an error code', async () => {
  const {events} = await run('auth-error');
  assert.deepEqual(events.filter(e => e.event === 'error'), [{event: 'error', code: 'CM_UNAVAILABLE', eresult: 5}]);
  assert.equal(JSON.stringify(events).includes('secret-refresh-token'), false);
});

test('configured proxy reaches CM and QR authentication without appearing in progress', async () => {
  const proxy = 'http://private-user:private-password@localhost:7890';
  for (const login of [false, true]) {
    const result = await run('ok', {https_proxy: proxy, login});
    assert.equal(result.options[0].httpProxy, proxy);
    if (login) assert.equal(result.loginOptions[0].httpProxy, proxy);
    assert.equal(JSON.stringify(result.events).includes(proxy), false);
  }
  assert.equal((await run('ok')).options[0].httpProxy, undefined);
});

test('stalled CM connection reports its stage then a bounded connection timeout', async () => {
  const result = await run('cm-stalled');
  assert.deepEqual(result.events, [{event: 'progress', stage: 'connecting_cm'}]);
  await result.advanceTo(60000);
  assert.equal(result.events.at(-1).code, 'CM_CONNECT_TIMEOUT');
  assert.equal(result.events.some(e => e.event === 'result'), false);
});

test('connection timer is cancelled after authentication and missing web session is distinguished', async () => {
  const result = await run('web-stalled');
  await result.advanceTo(60000);
  assert.equal(result.events.some(e => e.event === 'error'), false);
  await result.advanceTo(110000);
  assert.equal(result.events.at(-1).code, 'WEB_SESSION_TIMEOUT');
});

test('stalled licenses do not block other sources past the collection deadline', async () => {
  const result = await run('licenses-stalled');
  await result.advanceTo(110000);
  assert.equal(result.events.at(-1).event, 'result');
  assert.equal(result.events.at(-1).license_status, 'failed');
});

test('web starts exactly once after account verification without waiting for PICS', async () => {
  const before = await run('early-web', {steam_id: '76561198000000002'});
  assert.equal(before.webCalls, 0);
  assert.equal(before.events.at(-1).code, 'ACCOUNT_MISMATCH');
  const mismatch = await run('web-error');
  assert.equal(mismatch.events.at(-1).code, 'ACCOUNT_MISMATCH');
  await mismatch.ready();
  assert.equal(mismatch.result(), undefined);
  const r = await run('cache-stalled');
  assert.equal(r.webCalls, 1);
  assert.equal(r.events.at(-1).stage, 'waiting_pics_cache');
  await r.advanceTo(12000);
  await r.ready();
  const result = r.result();
  assert.equal(result.client_timing.pics_ms, 12000);
  assert.equal(result.client_timing.authenticated_ms, 12000);
  assert.equal(result.client_timing.web_sources_ms, 0);
  assert.equal(result.licenses[0].name, 'Game');
  assert.equal(result.licenses[0].license_evidence.free_only, false);
  assert.equal(JSON.stringify(r.events).includes('private-access'), false);
});

test('automatic wait distinguishes missing list and stalled cache, with a 45s floor', async () => {
  for (const [mode, code] of [['licenses-stalled', 'PICS_LIST_TIMEOUT'], ['cache-stalled', 'PICS_CACHE_TIMEOUT']]) {
    const r = await run(mode);
    await r.advanceTo(44999);
    assert.equal(r.result(), undefined);
    await r.advanceTo(45000);
    assert.equal(r.result().license_error_code, code);
    assert.equal(r.result().client_timing.pics_ms, 45000);
    assert.equal(r.result().client_timing.pics_idle_cutoff_ms, 45000);
    assert.equal(r.result().client.state, 'complete');
    assert.equal(r.result().family.state, 'complete');
    assert.deepEqual(r.result().licenses, []);
    assert.equal(r.user.listenerCount('ownershipCached'), 0);
    assert.equal(r.user.listenerCount('licenses'), 0);
  }
});

test('visible PICS progress earns another interval, still capped at 110s', async () => {
  const r = await run('cache-stalled');
  await r.advanceTo(36000);
  r.user.picsCache.apps[11] = {};
  await r.advanceTo(51000);
  await r.ready();
  assert.equal(r.result().license_status, 'ok');
  assert.equal(r.result().client_timing.pics_ms, 51000);
  const slow = await run('cache-stalled');
  for (let t = 31000; t < 110000; t += 15000) {
    await slow.advanceTo(t);
    slow.user.picsCache.packages[t] = {};
  }
  await slow.advanceTo(109999);
  assert.equal(slow.result(), undefined);
  await slow.advanceTo(110000);
  assert.equal(slow.result().license_error_code, 'PICS_CACHE_TIMEOUT');
});

test('a pending or unverified membership does not shorten the PICS wait', async () => {
  for (const mode of ['slow-web', 'invalid-web']) {
    const r = await run(mode);
    await r.advanceTo(81000);
    await r.ready();
    if (mode === 'slow-web') await r.releaseWeb();
    assert.equal(r.result().license_status, 'ok');
    assert.equal(r.result().client_timing.pics_ms, 81000);
  }
});

test('explicit PICS budget freezes the result, including while web calls are pending', async () => {
  for (const ms of [1000, 110000]) {
    const r = await run('slow-web', {pics_timeout_ms: ms});
    await r.advanceTo(ms);
    assert.equal(r.result(), undefined);
    const count = r.events.length;
    await r.ready();
    assert.equal(r.events.length, count);
    await r.advanceTo(ms + 4000);
    await r.releaseWeb();
    assert.equal(r.result().license_status, 'failed');
    assert.equal(r.result().client_timing.pics_ms, ms);
    assert.equal(r.result().client_timing.web_sources_ms, ms + 4000);
    assert.equal(r.result().client_timing.authenticated_ms, ms + 4000);
    assert.equal(r.events.filter(e => e.event === 'result').length, 1);
  }
  const strict = await run('cache-stalled', {pics_timeout_ms: 110000});
  await strict.advanceTo(90000);
  await strict.ready();
  assert.equal(strict.result().license_status, 'ok');
});

test('unavailable app metadata retains package evidence, incomplete packages never confer it', async () => {
  const r = await run('cache-stalled');
  delete r.user.picsCache.apps[10];
  await r.ready();
  assert.equal(r.result().licenses[0].app_type, 'unknown');
  assert.equal(r.result().missing_appinfo, 1);
  assert.equal(r.result().license_status, 'ok');
  for (const entry of [undefined, {missingToken: true, packageinfo: {appids: [10]}},
    {packageinfo: {appids: [NaN]}}, {packageinfo: {appids: '10'}}]) {
    const partial = await run('cache-stalled');
    partial.user.picsCache.packages[1] = entry;
    await partial.ready();
    assert.equal(partial.result().license_status, 'partial');
    assert.equal(partial.result().license_error_code, 'PICS_PACKAGES_INCOMPLETE');
    assert.deepEqual(partial.result().licenses, []);
  }
  const bad = await run('bad-cache');
  assert.equal(bad.result().license_error_code, 'PICS_CACHE_INVALID');
  assert.equal(JSON.stringify(bad.events).includes('secret-cache'), false);
});

test('playtime expires independently and never delays an already finished web check', async () => {
  const r = await run('no-playtime');
  assert.equal(r.webCalls, 1);
  assert.equal(r.events.at(-1).stage, 'waiting_playtimes');
  await r.advanceTo(15000);
  assert.equal(r.result().playtime_status, 'failed');
  assert.equal(r.result().playtime_error_code, 'PLAYTIME_TIMEOUT');
  r.user.latePlaytime();
  assert.equal(r.events.filter(e => e.event === 'result').length, 1);
  assert.equal(r.result().playtimes.length, 0);
  assert.equal(r.result().license_status, 'ok');
  assert.equal(r.result().client_timing.playtime_ms, 15000);
});

test('only a matching cache from this login is accepted, including early readiness', async () => {
  const early = await run('early-cache');
  assert.equal(early.result().license_status, 'ok');
  const r = await run('cache-stalled');
  r.user.emit('licenses', r.user.licenses);
  assert.equal(r.result(), undefined);
  r.user.emit('licenses', [{package_id: 1, owner_id: 2, flags: 0}]);
  await r.ready();
  assert.equal(r.result().license_error_code, 'PICS_LIST_CHANGED');
  assert.deepEqual(r.result().licenses, []);
  const switched = await run('cache-stalled');
  switched.user.steamID = {getSteamID64: () => '76561198000000002'};
  await switched.ready();
  assert.equal(switched.events.at(-1).code, 'ACCOUNT_MISMATCH');
  assert.equal(switched.result(), undefined);
  const changed = await run('cache-stalled');
  changed.user.licenses[0].flags = 8;
  await changed.ready();
  assert.equal(changed.result().license_error_code, 'PICS_LIST_CHANGED');
});

test('a missing token filled in place counts as progress even if cache size is constant', async () => {
  const r = await run('cache-stalled');
  r.user.picsCache.packages[1].missingToken = true;
  await r.advanceTo(31000);
  r.user.picsCache.packages[1].missingToken = false;
  await r.advanceTo(50000);
  await r.ready();
  assert.equal(r.result().license_status, 'ok');
  assert.equal(r.result().client_timing.pics_idle_cutoff_ms, undefined);
});

test('one package can have two current owners, but expired copies are ignored', () => {
  const {licenseEvidence} = require('../src/steam_library_toolkit/resources/node_bridge/steam_licenses.cjs');
  const user = {picsCache: {packages: {1: {packageinfo: {appids: [10]}}}},
    licenses: [{package_id: 1, owner_id: 1, flags: 0}, {package_id: 1, owner_id: 2, flags: 0}],
    getOwnedPackages: f => f.excludeShared ? [1] : [1, 1]};
  const proof = licenseEvidence(user).byApp.get(10);
  assert.deepEqual(proof.package_ids, [1]);
  assert.equal(proof.shared, true);
  assert.equal(proof.own, true);
  user.licenses[1].flags = 8;
  const single = licenseEvidence(user).byApp.get(10);
  assert.equal(single.shared, false);
  assert.deepEqual(single.owner_account_ids, [1]);
});
