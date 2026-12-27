'use strict';
// Decode without protobuf defaults: absent, explicit zero and nonzero stay distinct.
function decodePlaytime(raw, type) {
  const bytes = Buffer.isBuffer(raw) ? raw : raw.toBuffer();
  const body = type.toObject(type.decode(bytes), {longs: String, defaults: false});
  // The sole response field is repeated games. An empty list encodes to zero
  // bytes. Nonempty data with no recognized games is not a confirmed empty list.
  if (bytes.length && !body.games?.length) throw Error('PLAYTIME_RESPONSE_INVALID');
  const ids = new Set();
  return (body.games || []).map(g => {
    if (!Number.isInteger(g.appid) || g.appid <= 0 || g.appid > 0xffffffff || ids.has(g.appid))
      throw Error('PLAYTIME_RESPONSE_INVALID');
    ids.add(g.appid);
    const row = {appid: g.appid};
    for (const [source, target] of Object.entries({playtime_forever: 'playtime_forever',
      playtime_2weeks: 'playtime_2weeks', last_playtime: 'rtime_last_played'})) {
      const value = Object.hasOwn(g, source) ? g[source] : null;
      if (value !== null && (!Number.isInteger(value) || value < 0 || value > 0xffffffff))
        throw Error('PLAYTIME_RESPONSE_INVALID');
      row[target] = value;
    }
    return row;
  });
}
module.exports = {decodePlaytime};
