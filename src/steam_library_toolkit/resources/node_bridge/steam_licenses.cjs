'use strict';
const {performance} = require('node:perf_hooks');
const {Expired} = require('steam-user/enums/ELicenseFlags.js');

// App-level differences mean "only via this category"; package evidence also preserves overlap.
function licenseEvidence(user) {
  const allPackages = new Set(user.getOwnedPackages({}));
  const ownPackages = new Set(user.getOwnedPackages({excludeShared: true}));
  const paidPackages = new Set(user.getOwnedPackages({excludeFree: true}));
  const permanentPackages = new Set(user.getOwnedPackages({excludeExpiring: true}));
  const result = new Map();
  const owners = new Map();
  for (const license of user.licenses || []) {
    if (license.flags & Expired) continue;
    if (Number.isInteger(license.package_id) && Number.isInteger(license.owner_id) && license.owner_id > 0) {
      if (!owners.has(license.package_id)) owners.set(license.package_id, new Set());
      owners.get(license.package_id).add(license.owner_id);
    }
  }
  let complete = true;
  for (const id of allPackages) {
    const entry = user.picsCache.packages[id];
    const info = entry?.packageinfo;
    if (entry?.missingToken || !info || typeof info !== 'object' || Array.isArray(info) ||
        (info.appids != null && (!Array.isArray(info.appids) ||
          info.appids.some(appid => !Number.isInteger(appid) || appid <= 0 || appid > 0xffffffff)))) {
      complete = false;
      continue;
    }
    for (const appid of new Set(info.appids || [])) {
      if (!result.has(appid)) result.set(appid, {own: false, shared: false, free: false, expiring: false,
        free_only: true, expiring_only: true, package_ids: [], owner_account_ids: [], method: 'package_filter_evidence'});
      const row = result.get(appid);
      row.own ||= ownPackages.has(id);
      // The same package can have a personal and a borrowed license.
      row.shared ||= !ownPackages.has(id) || owners.get(id)?.size > 1;
      row.free ||= !paidPackages.has(id);
      row.expiring ||= !permanentPackages.has(id);
      // "Only" is true when no qualifying package provides the opposite evidence.
      row.free_only &&= !paidPackages.has(id);
      row.expiring_only &&= !permanentPackages.has(id);
      row.package_ids.push(id);
      for (const owner of owners.get(id) || []) if (!row.owner_account_ids.includes(owner)) row.owner_account_ids.push(owner);
    }
  }
  for (const row of result.values()) row.complete = complete;
  return {byApp: result, complete};
}

// steam-user has already fetched the package contents and their app info when
// ownershipCached fires. Only package evidence is authoritative for licenses.
function cachedLicenses(user) {
  const evidence = licenseEvidence(user);
  if (!evidence.complete) return {licenses: [], license_status: 'partial', license_error_code: 'PICS_PACKAGES_INCOMPLETE'};
  const apps = user.picsCache.apps || {};
  const licenses = [];
  let missingAppInfo = 0;
  for (const [appid, proof] of evidence.byApp) {
    const entry = apps[appid];
    const raw = entry?.appinfo?.common;
    const common = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : null;
    // Keep the legacy counter scoped to absent common sections. Report
    // empty sections and unusable fields separately, once per package app.
    if (!common) missingAppInfo++;
    let detail = 'present';
    const hint = !entry && user.picsAppGaps?.get(appid);
    if (!entry) detail = hint?.reason || 'no_cache';
    else if (!common) detail = 'missing_common';
    else if (!Object.keys(common).length) detail = 'empty_common';
    licenses.push({
      appid, pics_detail: detail, ...(hint?.final ? {pics_final_empty: true} : {}),
      name: typeof common?.name === 'string' ? common.name : '',
      app_type: typeof common?.type === 'string' && common.type || 'unknown',
      shared_only: !proof.own,
      license_evidence: {...proof, shared_only: !proof.own}
    });
  }
  licenses.sort((a, b) => a.appid - b.appid);
  return {licenses, license_status: 'ok', missing_appinfo: missingAppInfo};
}

// A cache fill has no public request identifier. Reject a changed license list
// during the fill instead of interpreting the old response against new owners.
function licenseKey(list) {
  return list.map(item => [item.package_id, item.owner_id, item.flags].join(':')).sort().join(',');
}

function cacheProgress(cache) {
  const packages = Object.values(cache?.packages || {});
  const apps = Object.values(cache?.apps || {});
  return [packages.length, apps.length,
    packages.filter(p => p?.packageinfo && !p.missingToken).length,
    apps.filter(a => a?.appinfo && !a.missingToken).length].join('/');
}

// Each process owns one authenticated session. steam-user has no per-request
// abort here. Detach on settlement and never read a late snapshot.
function waitForPics(user, {started, timeout, timing, canStopEarly, progress}) {
  const limit = timeout ?? 110000;
  timing.pics_limit_ms = limit;
  return new Promise(resolve => {
    let settled = false, checkpoint, previousProgress, listKey;
    const elapsed = () => performance.now() - started;
    function finish(result) {
      if (settled) return;
      settled = true;
      clearTimeout(hardStop);
      if (checkpoint) clearTimeout(checkpoint);
      user.off('licenses', listReady);
      user.off('ownershipCached', cacheReady);
      timing.pics_ms = Math.round(elapsed());
      resolve(result);
    }
    function expired() {
      finish({licenses: [], license_status: 'failed',
        license_error_code: timing.license_list_ms == null ? 'PICS_LIST_TIMEOUT' : 'PICS_CACHE_TIMEOUT'});
    }
    function listReady(list) {
      if (elapsed() >= limit) return expired();
      if (!Array.isArray(list) || list.some(item => !Number.isInteger(item?.package_id))) {
        return finish({licenses: [], license_status: 'failed', license_error_code: 'PICS_CACHE_INVALID'});
      }
      const key = licenseKey(list);
      if (listKey != null && listKey !== key) {
        return finish({licenses: [], license_status: 'partial', license_error_code: 'PICS_LIST_CHANGED'});
      }
      listKey = key;
      timing.license_list_ms ??= Math.round(elapsed());
      progress();
    }
    function cacheReady() {
      if (elapsed() >= limit) return expired();
      try {
        if (listKey == null || !Array.isArray(user.licenses) || licenseKey(user.licenses) !== listKey) {
          return finish({licenses: [], license_status: 'partial', license_error_code: 'PICS_LIST_CHANGED'});
        }
        const snapshot = cachedLicenses(user);
        if (elapsed() >= limit) return expired();
        finish(snapshot);
      } catch (_) {
        finish({licenses: [], license_status: 'failed', license_error_code: 'PICS_CACHE_INVALID'});
      }
    }
    // Optional evidence gets at least 45 s. Only end early after a complete
    // membership read and a full 15 s sample with no visible cache growth.
    function sample() {
      if (settled) return;
      const current = (listKey == null ? 'pending:' : 'received:') + cacheProgress(user.picsCache);
      if (current === previousProgress && canStopEarly()) {
        timing.pics_idle_cutoff_ms = Math.round(elapsed());
        return expired();
      }
      previousProgress = current;
      checkpoint = setTimeout(sample, 15000);
    }
    const hardStop = setTimeout(expired, Math.max(0, limit - elapsed()));
    if (timeout == null) checkpoint = setTimeout(sample, 30000);
    user.on('licenses', listReady);
    user.once('ownershipCached', cacheReady);
    // steam-user starts each login with licenses=null and no on-disk cache.
    if (Array.isArray(user.licenses)) listReady(user.licenses);
    if (!settled && user.picsCache?.ownershipModified) cacheReady();
  });
}

module.exports = {licenseEvidence, waitForPics};
