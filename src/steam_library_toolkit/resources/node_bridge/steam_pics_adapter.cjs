'use strict';
const {ClientPICSProductInfoRequest} = require('steam-user/enums/EMsg.js');

// steam-user 5.3.0 calls app.buffer.toString() even for metadata-only
// responses. Tell its existing job tracker which app details were unavailable
// so it can finish the batch. Package records and credentials are untouched.
function withPicsMetadataGuard(BaseUser) {
  return class extends BaseUser {
    _send(message, payload, callback) {
      if (message !== ClientPICSProductInfoRequest || typeof callback !== 'function') {
        return super._send(message, payload, callback);
      }
      return super._send(message, payload, function (reply, ...args) {
        if (Array.isArray(reply?.apps)) {
          const unavailable = new Set(reply.unknown_appids || []);
          const apps = [];
          for (const app of reply.apps) {
            const buffer = app?.buffer;
            if (buffer?.length && !(buffer.length === 1 && buffer[0] === 0)) {
              apps.push(app);
            } else if (Number.isInteger(app?.appid) && app.appid > 0 && app.appid <= 0xffffffff) {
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
