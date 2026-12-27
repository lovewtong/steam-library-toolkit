'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {call, clientLibrary, ownedGames, collectWebSources} = require('../src/steam_library_toolkit/resources/node_bridge/steam_web_sources.cjs');
const {decodePlaytime} = require('../src/steam_library_toolkit/resources/node_bridge/steam_playtime.cjs');
const schema = require('steam-user/protobufs/generated/_load.js');
const account = '76561198000000001';
const accountId = Number(BigInt(account) - 76561197960265728n);
const session = {sessions: [{machine_name: 'desktop', client_instanceid: '123'}]};
const list = ids => ({client_info: {machine_name: 'desktop', local_users: [accountId]},
  apps: ids.map(appid => ({appid, app: 'Game', app_type: 'game'}))});
function fetchSequence(items) {
  return async () => {
    const value = items.shift();
    if (value instanceof Error) throw value;
    assert.notEqual(value, undefined, 'unexpected extra request');
    return Response.json({response: value}, {headers: {'x-eresult': '1'}});
  };
}

test('API accepts shared absent/null/zero/positive time cases without losing other apps', async () => {
  const cases = require('./fixtures/api-time-values.json');
  for (const field of cases.fields) for (const example of cases.valid) {
    const row = {appid: 1, ...(example.present ? {[field]: example.value} : {})};
    const result = await ownedGames('fixture-key', account, true, fetchSequence([
      {game_count: 2, games: [row, {appid: 2, playtime_forever: 7}]}]));
    assert.equal(result.state, 'complete');
    assert.deepEqual(result.records, [{...row, name: ''}, {appid: 2, name: '', playtime_forever: 7}]);
  }
});

test('API rejects shared invalid time values rather than converting them to unknown', async () => {
  const cases = require('./fixtures/api-time-values.json');
  for (const field of cases.fields) for (const value of cases.invalid) {
    await assert.rejects(() => ownedGames('fixture-key', account, true, fetchSequence([
      {game_count: 1, games: [{appid: 1, [field]: value}]}])), {code: 'RESPONSE_INVALID'});
  }
});
test('only stable lists on the same authenticated desktop become complete', async () => {
  const r = await clientLibrary('secret', account, 'desktop', fetchSequence([session, list([10, 20]), list([20, 10]), session]));
  assert.equal(r.state, 'complete');
  assert.equal(r.completeness.semantic_completeness_proven, false);
  assert.equal(r.completeness.verified, true);
});
test('partial, absent, malformed and interrupted responses never become authoritative', async () => {
  const cases = [
    [session, list([10, 20]), list([10])],
    [session, {client_info: {machine_name: 'desktop', local_users: [accountId]}}],
    [session, list([10]), Error('secret URL')],
    [session, list([10, 10])],
    [session, list([10]), list([10]), {sessions: [{machine_name: 'desktop', client_instanceid: '456'}]}],
  ];
  for (const values of cases) await assert.rejects(() => clientLibrary('secret', account, 'desktop', fetchSequence(values)));
});
test('wrong account, wrong machine and ambiguous sessions fail closed', async () => {
  const wrong = list([10]); wrong.client_info.local_users = [999];
  await assert.rejects(() => clientLibrary('secret', account, 'desktop', fetchSequence([session, wrong])), {code: 'ACCOUNT_MISMATCH'});
  for (const sessions of [[], [{machine_name: 'elsewhere'}], [...session.sessions, ...session.sessions]])
    await assert.rejects(() => clientLibrary('secret', account, 'desktop', fetchSequence([{sessions}])));
});
test('explicit empty list and repeated matching confirmation are accepted', async () => {
  const r = await clientLibrary('secret', account, 'desktop', fetchSequence([session, list([]), list([]), session]));
  assert.deepEqual(r.records, []);
});
test('real protobuf decoding distinguishes absent, zero and positive time', () => {
  const type = schema.CPlayer_GetLastPlayedTimes_Response;
  const bytes = type.encode({games: [{appid: 10}, {appid: 20, playtime_forever: 0}, {appid: 30, playtime_forever: 3}]}).finish();
  assert.deepEqual(decodePlaytime(bytes, type).map(g => g.playtime_forever), [null, 0, 3]);
});
test('playtime RPC accepts empty lists but rejects unrecognized, duplicate and invalid observations', () => {
  const type = schema.CPlayer_GetLastPlayedTimes_Response;
  const encode = games => type.encode({games}).finish();
  assert.deepEqual(decodePlaytime(encode([]), type), []);
  assert.throws(() => decodePlaytime(Buffer.from([0x10, 1]), type), /PLAYTIME_RESPONSE_INVALID/);
  for (const games of [[{}], [{appid: 0}], [{appid: -1}], [{appid: 1, playtime_forever: -1}],
    [{appid: 1, playtime_2weeks: -1}], [{appid: 1, playtime_forever: 0}, {appid: 1, playtime_forever: 20}]]) {
    assert.throws(() => decodePlaytime(encode(games), type), /PLAYTIME_RESPONSE_INVALID/);
  }
});
test('owned games requires an array when games is present and rejects duplicate IDs', async () => {
  const owned = body => ownedGames('fixture', account, true, fetchSequence([body]));
  assert.deepEqual((await owned({game_count: 0})).records, []);
  await assert.rejects(() => owned({games: null, game_count: 0}), {code: 'RESPONSE_INVALID'});
  await assert.rejects(() => owned({games: [{appid: 1}, {appid: 1, playtime_forever: 5}]}),
    {code: 'RESPONSE_INVALID'});
});
test('Web API count mismatch is partial and values are whitelisted', async () => {
  await assert.rejects(() => ownedGames('secret', account, true, fetchSequence([{game_count: 3, games: []}])), {state: 'partial'});
  const r = await ownedGames('secret', account, true, fetchSequence([{game_count: 1, games: [{appid: 10, name: 'Game', playtime_forever: 0, token: 'leak'}]}]));
  assert.equal(r.records[0].playtime_forever, 0);
  assert.equal(JSON.stringify(r).includes('leak'), false);
});
test('network errors expose stable codes without exception text or tokens', async () => {
  const r = await collectWebSources('private-token', {machine: 'desktop', use_api: false}, account, async () => {throw Error('private-token');});
  assert.equal(r.client.state, 'unavailable');
  assert.equal(JSON.stringify(r).includes('private-token'), false);
});

test('license evidence distinguishes overlapping own/shared/free packages', () => {
  const {licenseEvidence} = require('../src/steam_library_toolkit/resources/node_bridge/steam_licenses.cjs');
  const user = {picsCache: {packages: {1: {packageinfo: {appids: [10]}}, 2: {packageinfo: {appids: [10, 20]}}}},
    getOwnedPackages: f => f.excludeShared || f.excludeFree || f.excludeExpiring ? [1] : [1, 2]};
  const evidence = licenseEvidence(user);
  const app = evidence.byApp.get(10);
  assert.equal(app.own, true); assert.equal(app.shared, true); assert.equal(app.free, true);
  assert.deepEqual(app.package_ids, [1, 2]);
  delete user.picsCache.packages[2];
  assert.equal(licenseEvidence(user).complete, false);
});

test('429 retries honor Retry-After and stop at a bounded count', async () => {
  let calls = 0;
  const waits = [];
  const fetcher = async () => ++calls < 3
    ? new Response('', {status: 429, headers: {'retry-after': '2'}})
    : Response.json({response: {game_count: 0, games: []}});
  const result = await ownedGames('canary-private-token', account, true, fetcher, {sleep: async ms => waits.push(ms)});
  assert.equal(result.state, 'complete');
  assert.equal(calls, 3);
  assert.deepEqual(waits, [2000, 2000]);
});

test('auth failures are not retried and transient failures are exhausted safely', async () => {
  let calls = 0;
  await assert.rejects(() => ownedGames('canary-private-token', account, true, async () => {
    calls++; return new Response('', {status: 403});
  }), {code: 'HTTP_403'});
  assert.equal(calls, 1);
  calls = 0;
  await assert.rejects(() => ownedGames('canary-private-token', account, true, async () => {
    calls++; throw Error('canary-private-token');
  }, {sleep: async () => {}}), e => e.code === 'NETWORK_UNAVAILABLE' && e.attempts === 3 && !e.message.includes('canary'));
  assert.equal(calls, 3);
});

test('protocol shape recorder discards all response values and unknown keys', () => {
  const {shape} = require('../src/steam_library_toolkit/resources/node_bridge/steam_protocol_shapes.cjs');
  const value = shape({apps: [{appid: 123456789, app: 'private-name-canary', app_type: 1,
    access_token: 'private-token-canary', 'private-key-canary': 'private-value-canary'}]});
  const encoded = JSON.stringify(value);
  assert.equal(encoded.includes('canary'), false);
  assert.equal(encoded.includes('123456789'), false);
  assert.equal(value.properties.apps.item_shapes[0].properties.appid.type, 'integer');
  assert.equal(value.properties.apps.item_shapes[0].omitted_fields, 2);
});

test('live field-shape fixture records actual client and API presence without scalar values', () => {
  const fixture = require('./fixtures/protocol-shapes.windows.json');
  assert.equal(fixture.origin, 'live_windows_local_session');
  assert.equal(fixture.scope, 'allowlisted_field_types_only');
  const lists = fixture.observations.filter(o => o.method === 'GetClientAppList');
  assert.equal(lists.length, 2);
  assert.deepEqual(lists[0].response, lists[1].response);
  for (const observation of lists) {
    assert.equal(observation.response.properties.apps.type, 'array');
    assert.equal(observation.response.properties.client_info.properties.local_users.type, 'array');
  }
  const api = fixture.observations.find(o => o.method === 'GetOwnedGames');
  assert.equal(api.response.properties.game_count.type, 'integer');
  assert.equal(api.response.properties.games.type, 'array');
});

test('shape collection is explicit and does not change source reconciliation', async () => {
  const fetcher = async url => {
    const response = url.includes('GetAllClientLogonInfo') ? session :
      url.includes('GetClientAppList') ? list([10]) : {game_count: 0, games: []};
    return Response.json({response});
  };
  const regular = await collectWebSources('private-token-canary', {machine: 'desktop', use_family: false}, account, fetcher);
  assert.equal(Object.hasOwn(regular, 'protocol_shapes'), false);
  const captured = await collectWebSources('private-token-canary', {machine: 'desktop', use_family: false, capture_protocol_shapes: true}, account, fetcher);
  assert.deepEqual(captured.client, regular.client);
  assert.deepEqual(captured.api, regular.api);
  assert.equal(captured.protocol_shapes.observations.length, 5);
  assert.equal(JSON.stringify(captured.protocol_shapes).includes('private-token-canary'), false);
});

// Use actual Fetch bodies and a one-connection dispatcher. A leaked response
// prevents the following request from starting, even when the error was caught.
async function loopback(t, handler) {
  const http = require('node:http');
  const {once} = require('node:events');
  const {fetch, Agent} = require('undici');
  const sockets = new Set(), seen = [], responses = [];
  const server = http.createServer((request, response) => {
    seen.push(request.url);
    if (request.url === '/ok') {
      response.end(JSON.stringify({response: {name: '测试 🎮'}}));
    } else handler(request, response);
  });
  server.on('connection', socket => {
    sockets.add(socket);
    socket.on('close', () => sockets.delete(socket));
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  const dispatcher = new Agent({connections: 1, pipelining: 1});
  t.after(async () => {
    await dispatcher.destroy();
    for (const socket of sockets) socket.destroy();
    await new Promise(resolve => server.close(resolve));
  });
  const base = `http://127.0.0.1:${server.address().port}`;
  const invoke = (path, policy = {}) => call('FixtureService', 'Fixture', 'synthetic-token', {},
    async (_url, options) => {
      const response = await fetch(base + path, {...options, dispatcher});
      responses.push(response);
      return response;
    }, {deadline: Date.now() + 3000, ...policy});
  const assertRecovered = async () => {
    assert.deepEqual(await invoke('/ok'), {name: '测试 🎮'});
    assert.ok(responses.every(response => !response.body.locked), 'reader locks must be released');
  };
  return {invoke, assertRecovered, seen, responses};
}

for (const example of [
  {name: 'terminal HTTP error', status: 403, headers: {}, code: 'HTTP_403'},
  {name: 'Steam error header', status: 200, headers: {'x-eresult': '2'}, code: 'STEAM_REQUEST_FAILED'},
]) {
  test(`real ${example.name} cancels an open body before the next single-connection request`, async t => {
    const transport = await loopback(t, (_request, response) => {
      response.writeHead(example.status, example.headers);
      response.write('unfinished error body'); // Deliberately never end the response.
    });
    await assert.rejects(transport.invoke('/error'), {code: example.code});
    assert.deepEqual(transport.seen, ['/error']);
    await transport.assertRecovered();
    assert.deepEqual(transport.seen, ['/error', '/ok']);
  });
}

for (const status of [503, 429]) {
  test(`real HTTP ${status} releases an open body before retry and succeeds`, async t => {
    let requests = 0;
    const transport = await loopback(t, (_request, response) => {
      if (++requests === 1) {
        response.writeHead(status, {'retry-after': '0'});
        response.write('unfinished retry body');
      } else response.end(JSON.stringify({response: {ok: true}}));
    });
    const waits = [];
    assert.deepEqual(await transport.invoke('/retry', {sleep: async ms => waits.push(ms)}), {ok: true});
    assert.equal(requests, 2);
    assert.equal(waits.length, 1);
    await transport.assertRecovered();
  });
}

test('real HTTP retry exhaustion releases the final open body and preserves the error', async t => {
  const transport = await loopback(t, (_request, response) => {
    response.writeHead(503, {'retry-after': '0'});
    response.write('unfinished retry body');
  });
  await assert.rejects(transport.invoke('/retry', {sleep: async () => {}}), {code: 'HTTP_503', attempts: 3});
  assert.equal(transport.seen.length, 3);
  await transport.assertRecovered();
});

test('real oversized Content-Length is rejected before waiting for the body', async t => {
  const transport = await loopback(t, (_request, response) => {
    response.writeHead(200, {'content-length': String(8 * 1024 * 1024 + 1)});
    response.write('{'); // No more bytes arrive; the header must cause rejection.
  });
  await assert.rejects(transport.invoke('/large'), {code: 'HTTP_RESPONSE_TOO_LARGE', state: 'invalid'});
  assert.equal(transport.seen.length, 1);
  await transport.assertRecovered();
});

for (const compressed of [false, true]) {
  test(`real ${compressed ? 'compressed' : 'chunked'} JSON is capped by decoded bytes`, async t => {
    const data = JSON.stringify({response: {padding: 'x'.repeat(8 * 1024 * 1024)}});
    const payload = compressed ? require('node:zlib').gzipSync(data) : Buffer.from(data);
    if (compressed) assert.ok(payload.length < 8 * 1024 * 1024);
    const transport = await loopback(t, (_request, response) => {
      response.writeHead(200, compressed ? {'content-encoding': 'gzip', 'content-length': payload.length} : {});
      response.write(payload);
      response.end();
    });
    await assert.rejects(transport.invoke('/large'), {code: 'HTTP_RESPONSE_TOO_LARGE', state: 'invalid'});
    assert.equal(transport.seen.length, 1);
    await transport.assertRecovered();
  });
}

test('real JSON exactly at the decoded byte limit is accepted', async t => {
  const overhead = Buffer.byteLength(JSON.stringify({response: {padding: ''}}));
  const padding = 'x'.repeat(8 * 1024 * 1024 - overhead);
  const transport = await loopback(t, (_request, response) => {
    response.end(JSON.stringify({response: {padding}}));
  });
  assert.equal((await transport.invoke('/boundary')).padding.length, padding.length);
  await transport.assertRecovered();
});

test('real malformed JSON is invalid and does not strand a reader or connection', async t => {
  const transport = await loopback(t, (_request, response) => response.end('{bad json'));
  await assert.rejects(transport.invoke('/invalid'), {code: 'RESPONSE_INVALID', state: 'invalid'});
  await transport.assertRecovered();
});

test('real body deadline cancels a stalled response and releases its reader', async t => {
  const transport = await loopback(t, (_request, response) => {
    response.writeHead(200, {'content-type': 'application/json'});
    response.write('{"response":');
  });
  await assert.rejects(transport.invoke('/stall', {deadline: Date.now() + 500}),
    {code: 'RESPONSE_INVALID', state: 'invalid'});
  assert.equal(transport.seen.length, 1);
  await transport.assertRecovered();
});

test('body cleanup errors never replace the safe source error or expose response details', async () => {
  const response = {status: 403, headers: new Headers(), body: {cancel: async () => {
    throw Error('private-token-canary');
  }}};
  await assert.rejects(call('Fixture', 'Fixture', 'synthetic-token', {}, async () => response),
    error => error.code === 'HTTP_403' && !error.message.includes('canary'));
});

test('JSON-only responses cannot bypass the streamed body limit', async () => {
  let jsonCalled = false;
  await assert.rejects(call('Fixture', 'Fixture', 'synthetic-token', {}, async () => ({
    status: 200, headers: new Headers(), json: async () => {jsonCalled = true; return {response: {ok: true}};},
  })), {code: 'RESPONSE_INVALID', state: 'invalid'});
  assert.equal(jsonCalled, false);
});
