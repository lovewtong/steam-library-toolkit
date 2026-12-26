'use strict';
const {ClientPICSProductInfoRequest} = require('steam-user/enums/EMsg.js');

// steam-user 5.3.0 calls app.buffer.toString() even for metadata-only
// responses. Tell its existing job tracker which app details were unavailable
// so it can finish the batch. Package records and credentials are untouched.
// Preserve a bounded hint for requested IDs only. Never retain or follow a
// server-supplied host. A usable entry in the final cache wins over every hint.
function emptyBodyHint(app, reply) {
  if (app.missing_token) return 'empty_body_token';
  if (reply.meta_data_only) return 'empty_body_metadata';
  if (reply.http_host && reply.http_min_size > 0 && app.size >= reply.http_min_size) return 'empty_body_http';
  return 'empty_body';
}

function withPicsMetadataGuard(BaseUser) {
  return class extends BaseUser {
    _send(message, payload, callback) {
      if (message !== ClientPICSProductInfoRequest || typeof callback !== 'function') {
        return super._send(message, payload, callback);
      }
      const requested = new Set((payload.apps || []).map(app => app.appid));
      const hints = this.picsAppGaps ??= new Map();
      return super._send(message, payload, function (reply, ...args) {
        for (const id of reply?.unknown_appids || []) {
          if (requested.has(id)) hints.set(id, {reason: 'server_unknown'});
        }
        if (Array.isArray(reply?.apps)) {
          const unavailable = new Set(reply.unknown_appids || []);
          const apps = [];
          for (const app of reply.apps) {
            const buffer = app?.buffer;
            if (buffer?.length && !(buffer.length === 1 && buffer[0] === 0)) {
              apps.push(app);
            } else if (Number.isInteger(app?.appid) && app.appid > 0 && app.appid <= 0xffffffff) {
              if (requested.has(app.appid)) {
                hints.set(app.appid, {reason: emptyBodyHint(app, reply), final: reply.response_pending === false});
              }
              unavailable.add(app.appid);
            }
          }
          if (apps.length !== reply.apps.length) {
            for (const app of apps) unavailable.delete(app.appid);
            reply = {...reply, apps, unknown_appids: [...unavailable]};
          }
        }
        return callback.call(this, reply, ...args);
      });
    }
  };
}

module.exports = {withPicsMetadataGuard};
