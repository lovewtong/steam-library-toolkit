// Private NDJSON bridge. Never log credentials, cookies, or raw exceptions.
'use strict';
const {withPicsMetadataGuard} = require('./steam_pics_adapter.cjs');
const SteamUser = withPicsMetadataGuard(require('steam-user'));
const {LoginSession, EAuthTokenPlatformType} = require('steam-session');
const qr = require('qrcode-terminal');
const crypto = require('crypto');
const {collectWebSources} = require('./steam_web_sources.cjs');
const {decodePlaytime} = require('./steam_playtime.cjs');
const {waitForPics} = require('./steam_licenses.cjs');
const {performance} = require('node:perf_hooks');

const emit = event => process.stdout.write(JSON.stringify(event) + '\n');
let user, loginSession, done = false;
function fail(error) {
  if (done) return;
  done = true;
  const safeCodes = ['ACCOUNT_MISMATCH', 'CM_CONNECT_TIMEOUT', 'WEB_SESSION_TIMEOUT'];
  emit({event: 'error', code: safeCodes.includes(error?.code) ? error.code : 'CM_UNAVAILABLE',
    eresult: Number.isInteger(error?.eresult) ? error.eresult : null});
  user?.logOff();
  loginSession?.cancelLoginAttempt();
  setTimeout(() => process.exit(1), 100);
}
process.on('uncaughtException', fail);
process.on('unhandledRejection', fail);
let input = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', chunk => input += chunk);
process.stdin.on('end', async () => {
  try {
    const request = JSON.parse(input);
    input = '';
    const connectionOptions = request.https_proxy ? {httpProxy: request.https_proxy} : {};
    if (request.login) {
      emit({event: 'progress', stage: 'qr_login'});
      loginSession = new LoginSession(EAuthTokenPlatformType.SteamClient, connectionOptions);
      loginSession.loginTimeout = 120000;
      const ready = new Promise((resolve, reject) => {
        loginSession.once('authenticated', resolve);
        loginSession.once('error', reject);
        loginSession.once('timeout', () => reject(new Error('timeout')));
      });
      const result = await loginSession.startWithQR();
      qr.generate(result.qrChallengeUrl, {small: true}, text => emit({event: 'qr', qr: text}));
      await ready;
      const identity = loginSession.steamID.getSteamID64();
      if (request.steam_id && identity !== request.steam_id) throw {code: 'ACCOUNT_MISMATCH'};
      request.refresh_token = loginSession.refreshToken;
      request.steam_id = identity;
      emit({event: 'credentials', steam_id: identity, refresh_token: request.refresh_token});
      loginSession.cancelLoginAttempt();
    }
    user = new SteamUser({dataDirectory: null, autoRelogin: false, enablePicsCache: true,
      // One snapshot per process. The separate changelist poll can race the
      // ownership read on slow runs and refresh entries from another instant.
      changelistUpdateInterval: 0, picsCacheAll: false, saveAppTickets: false, renewRefreshTokens: false, webCompatibilityMode: true,
      ...connectionOptions});
    const timing = {};
    const connecting = performance.now();
    const connectTimer = setTimeout(() => fail({code: 'CM_CONNECT_TIMEOUT'}), 60000);
    let identity, started, access, webTimer, web, pics, playtimes, lastStage;
    const elapsed = () => Math.round(performance.now() - started);
    function progress() {
      if (done || !identity) return;
      let stage;
      if (timing.web_session_ms == null) stage = 'waiting_web_session';
      else if (!web) stage = 'reading_web_sources';
      else if (!pics) stage = timing.license_list_ms == null ? 'waiting_license_list' : 'waiting_pics_cache';
      else if (!playtimes) stage = 'waiting_playtimes';
      else return;
      if (stage !== lastStage) emit({event: 'progress', stage});
      lastStage = stage;
    }
    function finish() {
      if (done) return;
      if (!web || !pics || !playtimes) return progress();
      if (user.steamID?.getSteamID64() !== identity) return fail({code: 'ACCOUNT_MISMATCH'});
      done = true;
      timing.authenticated_ms = elapsed();
      emit({event: 'result', steam_id: identity, ...web, ...pics, ...playtimes,
        client_timing: timing,
        overview_probe: {state: 'protocol_incompatible', error_code: 'APP_OVERVIEW_NOT_EXPOSED_BY_CLIENTCOMM'}});
      user.logOff();
      setTimeout(() => process.exit(0), 100);
    }
    async function startWeb() {
      if (done || !identity || !access || timing.web_session_ms != null) return;
      clearTimeout(webTimer);
      timing.web_session_ms = elapsed();
      progress();
      const token = access;
      access = null;
      const start = performance.now();
      try {
        web = await collectWebSources(token, request, identity);
        timing.web_sources_ms = Math.round(performance.now() - start);
        finish();
      } catch (error) { fail(error); }
    }
    user.on('error', fail);
    user.once('webSession', (sessionId, cookies) => {
      if (done) return;
      const cookie = cookies.find(c => c.startsWith('steamLoginSecure='));
      if (!cookie) return fail({});
      access = decodeURIComponent(cookie.split(';')[0].slice('steamLoginSecure='.length)).split('||')[1];
      if (!access) return fail({});
      startWeb();
    });
    user.once('loggedOn', () => {
      if (done) return;
      clearTimeout(connectTimer);
      identity = user.steamID.getSteamID64();
      if (request.steam_id && identity !== request.steam_id) return fail({code: 'ACCOUNT_MISMATCH'});
      started = performance.now();
      timing.cm_ms = Math.round(started - connecting);
      emit({event: 'progress', stage: 'authenticated'});
      webTimer = setTimeout(() => fail({code: 'WEB_SESSION_TIMEOUT'}), 110000);
      waitForPics(user, {started, timing, timeout: request.pics_timeout_ms, progress,
        canStopEarly: () => web?.client?.state === 'complete' && web.client.completeness?.verified === true &&
          (request.use_family === false || (web.family?.state === 'complete' && web.family.completeness?.verified === true))
      }).then(result => {
        if (done) return;
        pics = result;
        if (pics.license_error_code?.endsWith('_TIMEOUT')) {
          emit({event: 'progress', stage: 'pics_timeout'});
          lastStage = null;
        }
        finish();
      });
      startWeb();
      function recordPlaytime(rows, errorCode) {
        if (done || playtimes) return;
        clearTimeout(timer);
        timing.playtime_ms = elapsed();
        playtimes = errorCode
          ? {playtimes: [], playtime_status: 'failed', playtime_error_code: errorCode}
          : {playtimes: rows, playtime_status: 'ok'};
        finish();
      }
      const timer = setTimeout(() => recordPlaytime(null, 'PLAYTIME_TIMEOUT'), 15000);
      try {
        // steam-user does not register this RPC in _sendUnified; encode/decode explicitly.
        const schema = require('steam-user/protobufs/generated/_load.js');
        const EMsg = require('steam-user/enums/EMsg.js');
        user._send({msg: EMsg.ServiceMethodCallFromClient,
          proto: {target_job_name: 'Player.ClientGetLastPlayedTimes#1'}},
        schema.CPlayer_GetLastPlayedTimes_Request.encode({min_last_played: 0}).finish(), (raw, header) => {
          if (done || playtimes) return;
          if (!Number.isInteger(header?.proto?.eresult)) return recordPlaytime(null, 'PLAYTIME_RESPONSE_INVALID');
          if (header.proto.eresult !== 1) return recordPlaytime(null, 'PLAYTIME_REQUEST_FAILED');
          let rows;
          try {
            rows = decodePlaytime(raw, schema.CPlayer_GetLastPlayedTimes_Response);
          } catch (_) { return recordPlaytime(null, 'PLAYTIME_RESPONSE_INVALID'); }
          recordPlaytime(rows);
        });
      } catch (_) { recordPlaytime(null, 'PLAYTIME_REQUEST_FAILED'); }
    });
    // A distinct session ID avoids replacing the desktop session on the same IP.
    emit({event: 'progress', stage: 'connecting_cm'});
    user.logOn({refreshToken: request.refresh_token, logonID: crypto.randomBytes(4).readUInt32LE(0),
      machineName: 'Steam Library Toolkit'});
  } catch (error) { fail(error); }
});
