'use strict';
// Synthetic protocol payloads and loopback transport only: never authenticate to Steam.
const test = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const net = require('node:net');
const {once} = require('node:events');
const {createRequire} = require('node:module');
const sdkRequire = createRequire(require.resolve('steam-user'));
const SteamUser = require('steam-user');
const schema = require('steam-user/protobufs/generated/_load');

function ownershipTicket() {
  const ticket = Buffer.alloc(50);
  ticket.writeUInt32LE(ticket.length, 0);
  ticket.writeUInt32LE(1, 4);
  ticket.writeBigUInt64LE(76561198000000001n, 8); // Synthetic fixture identity.
  ticket.writeUInt32LE(550, 16);
  ticket.writeUInt32LE(1700000000, 32);
  ticket.writeUInt32LE(2000000000, 36);
  ticket.writeUInt16LE(1, 40);
  ticket.writeUInt32LE(10, 42);
  return ticket;
}

test('SDK ticket dependency preserves CommonJS and unsigned-ticket rejection', () => {
  const ticket = ownershipTicket();
  const parsed = SteamUser.parseAppTicket(ticket, true);
  assert.equal(parsed.appID, 550);
  assert.equal(parsed.steamID.getSteamID64(), '76561198000000001');
  assert.deepEqual(parsed.licenses, [10]);
  assert.equal(SteamUser.parseAppTicket(ticket), null);
  assert.equal(SteamUser.parseAppTicket(ticket.subarray(0, 20), true), null);
});

for (const version of [1, 2]) {
  test(`SDK encrypted ticket v${version} interoperates with SDK protobuf schema`, () => {
    const crypto = sdkRequire('@doctormckay/steam-crypto');
    const {Hashing} = sdkRequire('@doctormckay/stdlib');
    const key = Buffer.alloc(32, 7); // Public synthetic test key; never an account credential.
    const userData = Buffer.from('synthetic-user-data');
    const ticket = ownershipTicket();
    const plain = Buffer.concat([userData, ticket, Buffer.alloc(version === 2 ? 20 : 0)]);
    const envelope = {
      ticket_version_no: version,
      crc_encryptedticket: Hashing.crc32(plain),
      cb_encrypteduserdata: userData.length,
      cb_encrypted_appownershipticket: ticket.length,
      encrypted_ticket: crypto.symmetricEncrypt(plain, key, Buffer.alloc(16)),
    };
    const wire = schema.EncryptedAppTicket.encode(envelope).finish();
    const parsed = SteamUser.parseEncryptedAppTicket(wire, key);
    assert.equal(parsed.appID, 550);
    assert.deepEqual(parsed.licenses, [10]);
    assert.deepEqual(parsed.userData, userData);
    const corrupt = schema.EncryptedAppTicket.encode({...envelope, crc_encryptedticket: 0}).finish();
    assert.equal(SteamUser.parseEncryptedAppTicket(corrupt, key), null);
  });
}

test('updated ZIP dependency retains the SDK CDN decompression contract', async () => {
  const AdmZip = sdkRequire('adm-zip');
  const {unzip} = require('steam-user/components/cdn_compression');
  const archive = new AdmZip();
  const expected = Buffer.from('synthetic Steam metadata payload');
  archive.addFile('fixture.txt', expected);
  const bytes = archive.toBuffer();
  assert.deepEqual(await unzip(bytes), expected);
  await assert.rejects(unzip(bytes.subarray(0, 10)));
});

test('playtime protobuf retains AppID and minute fields after dependency resolution', () => {
  const message = {games: [{appid: 550, playtime_forever: 42, last_playtime: 1700000000}]};
  const proto = schema.CPlayer_GetLastPlayedTimes_Response;
  const decoded = proto.toObject(proto.decode(proto.encode(message).finish()));
  assert.equal(decoded.games[0].appid, 550);
  assert.equal(decoded.games[0].playtime_forever, 42);
  assert.equal(decoded.games[0].last_playtime, 1700000000);
});

test('upgraded undici ProxyAgent supports retry and cancellation over loopback', async () => {
  const {fetch, ProxyAgent} = require('undici');
  const {ownedGames} = require('../src/steam_library_toolkit/resources/node_bridge/steam_web_sources.cjs');
  let calls = 0, tunnels = 0;
  const sockets = new Set();
  const origin = http.createServer((request, response) => {
    if (request.url.startsWith('/wait')) return;
    calls++;
    response.writeHead(calls === 1 ? 503 : 200, {'content-type': 'application/json', 'retry-after': '0'});
    response.end(JSON.stringify({response: {game_count: 1, games: [{appid: 550, name: 'Fixture'}]}}));
  });
  const proxy = http.createServer();
  for (const server of [origin, proxy]) {
    server.on('connection', socket => { sockets.add(socket); socket.on('close', () => sockets.delete(socket)); });
    server.listen(0, '127.0.0.1');
    await once(server, 'listening');
  }
  proxy.on('connect', (request, client, head) => {
    assert.equal(request.url, `127.0.0.1:${origin.address().port}`);
    tunnels++;
    const upstream = net.connect(origin.address().port, '127.0.0.1', () => {
      client.write('HTTP/1.1 200 Connection Established\r\n\r\n');
      if (head.length) upstream.write(head);
      upstream.pipe(client); client.pipe(upstream);
    });
    sockets.add(upstream);
    upstream.on('close', () => sockets.delete(upstream));
    upstream.on('error', () => client.destroy());
    client.on('error', () => upstream.destroy());
  });
  const dispatcher = new ProxyAgent(`http://127.0.0.1:${proxy.address().port}`);
  const url = `http://127.0.0.1:${origin.address().port}`;
  try {
    const result = await ownedGames('synthetic-token', '76561198000000001', true,
      (_url, options) => fetch(url, {...options, dispatcher}), {sleep: async () => {}});
    assert.equal(result.state, 'complete');
    assert.deepEqual(result.records, [{appid: 550, name: 'Fixture'}]);
    assert.equal(calls, 2);
    assert.ok(tunnels >= 1);
    await assert.rejects(fetch(url + '/wait', {dispatcher, signal: AbortSignal.timeout(100)}),
      error => error.name === 'TimeoutError');
  } finally {
    await dispatcher.destroy();
    for (const socket of sockets) socket.destroy();
    await Promise.all([origin, proxy].map(server => new Promise(resolve => server.close(resolve))));
  }
});

const {withPicsMetadataGuard} = require('../src/steam_library_toolkit/resources/node_bridge/steam_pics_adapter.cjs');
const EMsg = require('steam-user/enums/EMsg.js');

test('PICS guard completes a multipart SDK request despite missing app details', async t => {
  // Bound the SDK's hour-long timer if a regression leaves any ID outstanding.
  const {Promises} = sdkRequire('@doctormckay/stdlib');
  const original = Promises.timeoutCallbackPromise;
  t.mock.method(Promises, 'timeoutCallbackPromise', (_, ...args) => original(1000, ...args));

  const vdf = Buffer.from('"appinfo"\n{\n"common"\n{\n"name" "Fixture"\n}\n}\0');
  const frames = [
    {apps: [{appid: 10}, {appid: 20, buffer: vdf}, {appid: 20}], response_pending: true},
    {apps: [{appid: 30, buffer: Buffer.alloc(0)}, {appid: 40, buffer: Buffer.of(0)},
      {appid: 50, missing_token: true}], unknown_appids: [60], unknown_packageids: [99], response_pending: false},
  ];
  const proto = schema.CMsgClientPICSProductInfoResponse;
  const sent = [];
  class OfflineUser extends SteamUser {
    _send(message, payload, callback) {
      sent.push(message);
      assert.equal(sent.length, 1);
      assert.equal(message, EMsg.ClientPICSProductInfoRequest);
      for (const frame of frames) {
        // The SDK decodes an omitted bytes field as null and an explicit empty one as Buffer(0).
        const reply = SteamUser._decodeProto(proto, proto.encode(frame).finish());
        callback.call(this, reply, {msg: EMsg.ClientPICSProductInfoResponse}, null);
      }
    }
  }
  const GuardedUser = withPicsMetadataGuard(OfflineUser);
  const user = new GuardedUser({dataDirectory: null, enablePicsCache: true});
  const result = await user.getProductInfo([10, 20, 30, 40, 50, 60], [99], true);
  assert.deepEqual(sent, [EMsg.ClientPICSProductInfoRequest]);
  assert.deepEqual(result.unknownApps.sort((a, b) => a - b), [10, 30, 40, 50, 60]);
  assert.deepEqual(result.unknownPackages, [99]);
  assert.deepEqual(Object.keys(result.apps), ['20']);
  assert.deepEqual(Object.keys(user.picsCache.apps), ['20']);
  assert.equal(user.picsCache.apps[20].appinfo.common.name, 'Fixture');
});

test('missing PICS bodies report one hint per licensed app, final cache wins across frames', async t => {
  const {Promises} = sdkRequire('@doctormckay/stdlib');
  const original = Promises.timeoutCallbackPromise;
  t.mock.method(Promises, 'timeoutCallbackPromise', (_, ...args) => original(1000, ...args));
  const common = Buffer.from('"appinfo"\n{\n"common"\n{\n"name" "Fixture"\n}\n}\0');
  const proto = schema.CMsgClientPICSProductInfoResponse;
  const frames = [
    {apps: [{appid: 10}, {appid: 20}, {appid: 30}], response_pending: true, meta_data_only: true},
    {apps: [{appid: 10, buffer: common}, {appid: 20, missing_token: true}, {appid: 40, size: 32},
      {appid: 50}, {appid: 99}], http_host: 'private.invalid', http_min_size: 24,
      unknown_appids: [60], response_pending: false},
  ];
  let sent = 0;
  class OfflineUser extends SteamUser {
    _send(message, payload, callback) {
      assert.equal(message, EMsg.ClientPICSProductInfoRequest);
      assert.equal(++sent, 1);
      for (const frame of frames) {
        callback.call(this, SteamUser._decodeProto(proto, proto.encode(frame).finish()));
      }
    }
  }
  const User = withPicsMetadataGuard(OfflineUser);
  const user = new User({dataDirectory: null, enablePicsCache: true, changelistUpdateInterval: 0});
  const ids = [10, 20, 30, 40, 50, 60];
  await user.getProductInfo(ids, [], true);
  assert.equal(sent, 1);
  assert.equal(user.picsAppGaps.has(99), false);
  user.licenses = [{package_id: 1}];
  user.getOwnedPackages = () => [1];
  user.picsCache.packages[1] = {packageinfo: {appids: [...ids, 10, 70, 80, 90]}};
  user.picsCache.apps[70] = {appinfo: {common: {}}};
  user.picsCache.apps[80] = {appinfo: {}};
  user.picsCache.ownershipModified = Date.now();
  const {waitForPics} = require('../src/steam_library_toolkit/resources/node_bridge/steam_licenses.cjs');
  const result = await waitForPics(user, {started: performance.now(), timing: {}, timeout: 1000, progress() {}});
  assert.equal(result.license_status, 'ok');
  assert.equal(result.missing_appinfo, 7);
  assert.equal(result.licenses[0].name, 'Fixture');
  assert.equal(result.licenses[1].name, '');
  assert.deepEqual(result.licenses.map(r => r.pics_detail), ['present', 'empty_body_token',
    'empty_body_metadata', 'empty_body_http', 'empty_body', 'server_unknown', 'empty_common',
    'missing_common', 'no_cache']);
  assert.deepEqual(result.licenses.filter(r => r.pics_final_empty).map(r => r.appid), [20, 40, 50]);
  assert.equal(JSON.stringify(result).includes('private.invalid'), false);
});

test('PICS guard preserves package data, callback context and non-PICS RPCs', () => {
  const header = {msg: EMsg.ClientPICSProductInfoResponse};
  const reply = {apps: [{appid: 10, buffer: null}], packages: [{packageid: 42}], response_pending: true};
  const next = () => {};
  const send = {msg: EMsg.ServiceMethodCallFromClient, proto: {target_job_name: 'Player.ClientGetLastPlayedTimes#1'}};
  const payload = Buffer.from('fixture');
  class OfflineUser {
    _send(message, body, callback) {
      if (message === EMsg.ClientPICSProductInfoRequest) return callback.call(this, reply, header, next);
      assert.equal(message, send);
      assert.equal(body, payload);
      assert.equal(callback, next);
      return 123;
    }
  }
  const GuardedUser = withPicsMetadataGuard(OfflineUser);
  const user = new GuardedUser();
  const value = user._send(EMsg.ClientPICSProductInfoRequest, {}, function (result, received, respond) {
    assert.equal(this, user);
    assert.equal(received, header);
    assert.equal(respond, next);
    assert.deepEqual(result.unknown_appids, [10]);
    assert.deepEqual(result.apps, []);
    assert.equal(result.packages, reply.packages);
    assert.equal(result.response_pending, true);
    return 42;
  });
  assert.equal(value, 42);
  assert.equal(user._send(send, payload, next), 123);
});
