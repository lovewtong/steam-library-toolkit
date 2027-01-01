'use strict';

// Keep history optional. Loading games, filtering and editing never need a history scan.
function createHealthPanel({byId, libraryQuery, escapeHtml, viewTime, sourceLabels}) {
  const panel = byId('health'), toggle = byId('healthOpen'), body = byId('healthBody');
  const history = byId('healthHistory'), attempts = byId('healthAttempts');
  const game = byId('healthGame'), limit = byId('healthLimit'), days = byId('healthDays');
  const status = byId('healthStatus'), update = byId('healthUpdate');
  const sources = {...sourceLabels, client_last_played_times: '个人游玩记录'};
  const states = {complete:'完整', partial:'部分', unavailable:'不可用', invalid:'无效', account_mismatch:'账号不符'};
  const scopes = {accessible_snapshot:'客户端与家庭库', client_snapshot:'仅客户端', candidate_sources:'独立候选'};
  const outcomes = {ok:'正常', degraded:'降级', failed:'失败', candidate:'候选', busy:'锁占用',
    cancelled:'取消', unfinished:'未确认结束'};
  const stages = {lock:'等待锁', baseline:'读取基线', sources:'读取来源', family:'核对家庭库',
    membership:'核对成员', metadata:'补全资料', comparison:'比较变化', history:'核验历史', publish:'保存结果'};
  const alerts = {playtime_lost:'时长变为未知', minutes_decreased:'时长减少', members_not_observed:'应用本次未见',
    source_coverage_changed:'来源覆盖下降'};
  const bands = [
    ['known_nonzero', '已游玩', '#80e3bf'], ['known_zero', '零分钟', '#7cbff3'],
    ['unknown', '未知', '#627e96'], ['historical', '历史值', '#c7afff'], ['inconsistent', '证据不一致', '#ffcf88']
  ];
  const label = (map, value) => Object.hasOwn(map, value) ? map[value] : '未核验';
  const number = n => Number.isSafeInteger(n) && n >= 0 ? n : '—';
  function percent(n) {
    if (n > 0 && n < .001) return '&lt;0.1%';
    if (n < 1 && n > .999) return '&gt;99.9%';
    return (100 * n).toFixed(1).replace(/\.0$/, '') + '%';
  }
  const elapsed = n => number(n) === '—' ? '耗时未知' : (n / 1000).toFixed(2) + ' 秒';
  const pair = (a, b) => `<div class="healthPair"><span>${a}</span><span>${b}</span></div>`;
  const outcome = key => `<b class="${key === 'ok' ? 'good' : 'warn'}">${label(outcomes,key)}</b>`;
  let generation = 0, runId = null, games = [], mode = 'history', reading = null;

  function invalidate() {
    ++generation;
    body.innerHTML = '';
    status.textContent = '';
    body.setAttribute?.('aria-busy', 'false');
  }
  function close() {
    invalidate();
    panel.hidden = true;
    toggle.setAttribute?.('aria-expanded', 'false');
    game.replaceChildren();
  }
  function bind(run, list) {
    close();
    const eligible = run?.run_id && Object.hasOwn(scopes, run.membership) && run.membership !== 'candidate_sources'
      && ['ok','degraded'].includes(run.status);
    runId = eligible ? run.run_id : null;
    toggle.hidden = !runId;
    games = runId ? list : [];
    limit.value = '10';
    days.value = '7';
  }
  function open(appid = '') {
    if (!runId) return;
    if (panel.hidden) {
      game.replaceChildren(new Option('全库 · 所有应用', ''));
      for (const item of games) game.add(new Option(item.name + ' · ' + item.appid, item.appid));
      toggle.setAttribute?.('aria-expanded', 'true');
      panel.hidden = false;
    }
    game.value = appid;
    const result = load('history');
    if (appid) {
      game.focus({preventScroll: true});
      toggle.scrollIntoView?.({block: 'start'});
    }
    return result;
  }
  toggle.addEventListener('click', () => panel.hidden ? open() : close());
  for (const control of [game,limit]) control.addEventListener('change', () => load('history'));
  days.addEventListener('change', () => load('attempts'));
  history.addEventListener('click', () => load('history'));
  attempts.addEventListener('click', () => load('attempts'));
  update.addEventListener('click', () => load(mode));

  async function load(view) {
    if (!runId || panel.hidden) return;
    invalidate();
    const request = generation, isHistory = view === 'history';
    mode = view;
    history.setAttribute('aria-pressed', String(isHistory));
    attempts.setAttribute('aria-pressed', String(!isHistory));
    limit.hidden = game.hidden = !isHistory;
    days.hidden = isHistory;
    const app = isHistory && game.value ? games.find(g => g.appid === game.value) : null;
    const query = isHistory ? '&limit=' + limit.value + (app ? '&appid=' + encodeURIComponent(app.appid) : '')
                            : '&days=' + days.value;
    status.textContent = isHistory ? '正在核验同账号、同范围的采集历史…' : '正在读取此输出位置的本地日志，可能需要几秒钟…';
    body.setAttribute?.('aria-busy', 'true');
    // The server permits one history scan. A disconnected reader cannot cancel disk I/O.
    // Wait for its response headers, then issue only the most recent selection.
    if (reading) await reading.catch(() => {});
    if (request !== generation) return;
    let active;
    let message = '暂时无法核验。可以重新核验，或收起面板继续浏览。';
    try {
      active = reading = fetch('/api/health' + libraryQuery + '&run_id=' + encodeURIComponent(runId)
        + '&view=' + view + query, {cache:'no-store'});
      const response = await active;
      if (response.status === 409) message = '游戏库已更新。请刷新页面后再查看历史。';
      if (response.status === 429) message = '上次核验仍在进行。请稍后再试。';
      if (!response.ok) throw new Error();
      const report = await response.json();
      if (request !== generation) return;
      if (isHistory) showHistory(report, app);
      else showAttempts(report);
    } catch {
      if (request === generation) status.textContent = message;
    } finally {
      if (reading === active) reading = null;
      if (request === generation) body.setAttribute?.('aria-busy', 'false');
    }
  }

  function bar(counts) {
    const parts = bands.filter(([key]) => number(counts[key]) > 0)
      .map(([key,,color]) => `<i style="flex:${number(counts[key])};--tone:${color}"></i>`);
    return `<div class="healthBar" aria-hidden="true">${parts.join('')}</div>`;
  }
  function overview(sample) {
    const p = sample.playtime, total = sample.library_apps;
    const known = p.known_nonzero + p.known_zero;
    const legend = bands.filter(([key],i) => i < 3 || p[key])
      .map(([key,text,color]) => `<span style="--tone:${color}">${text} ${number(p[key])}</span>`);
    const diff = sample.playtime_changes;
    const notes = [];
    if (diff) {
      notes.push(`较上次有 ${number(diff.unknown_to_known)} 项补回时长，${number(diff.known_to_unknown)} 项变为未知。`);
      if (diff.not_observed_now) notes.push(`${number(diff.not_observed_now)} 个应用本次未见，不能据此判断许可失效。`);
    }
    if (p.conflicts) notes.push('有冲突的记录已计入有数值项，比较分钟数时会跳过。');
    if (sample.sources.web_api !== 'complete' || sample.sources.client_last_played_times !== 'complete') {
      notes.push('个人来源未全部就绪。可按原范围重新采集，再核对缺失项。');
    }
    return `<h2>本次时长覆盖</h2>
      <div><strong class="big">${total ? percent(known / total) : '—'}</strong>${number(known)} / ${number(total)} 个应用有数值</div>
      ${bar(p)}<div class="healthLegend">${legend.join('')}</div>
      ${pair('个人来源冲突',number(p.conflicts))}
      ${pair('许可清单等待', elapsed(sample.pics.wait_ms))}
      ${pair('许可清单缺少应用详情', number(sample.pics.missing_appinfo))}
      <p class="healthMuted">未知不计为零。清单缺详情的应用可能不在当前库中。</p>
      ${notes.map(n => `<p>${n}</p>`).join('')}`;
  }
  function minutes(p) {
    if (!p || p.state === 'unknown') return '未知';
    if (p.state === 'absent') return '本次未见';
    if (p.state === 'inconsistent') return '证据不一致';
    if (p.state === 'historical' && p.minutes == null) return '仅历史记录';
    return (p.state === 'historical' ? '历史值 ' : '') + number(p.minutes) + ' 分钟' + (p.conflict ? ' · 来源冲突' : '');
  }
  function personal(sample, app, last) {
    const now = sample.app_playtime;
    const proof = p => `<p class="healthMuted">${label(sources,p.source)} · ${viewTime(p.observed_at)}</p>`;
    return `<h2>${escapeHtml(app.name)}</h2>
      <div>本次时长</div><strong class="big">${minutes(now)}</strong>
      ${now.source ? proof(now) : ''}
      ${now.state === 'unknown' ? last
        ? `<strong>上次已核验的个人时长 · ${minutes(last)}</strong>${proof(last)}<p>仅供对照，没有填入本次结果。</p>`
        : '<p>这段连续记录中没有可核验的旧值。成员缺席或证据异常时停止追溯。</p>' : ''}
      ${now.conflict ? '<p class="warn">个人来源记录不一致，这次不比较时长增减。</p>' : ''}`;
  }

  function historyRow(s, app) {
    const p = s.playtime, item = s.app_playtime;
    const evidence = app
      ? `${minutes(item)}${item.source ? ' · ' + label(sources,item.source) + ' · 观察于 ' + viewTime(item.observed_at) : ''}`
      : `${number(s.library_apps)} 项 · 未知 ${number(p.unknown)} · 冲突 ${number(p.conflicts)}`;
    const covered = Object.entries(s.sources).filter(([,v]) => v !== 'unknown')
      .map(([k,v]) => label(sources,k) + ' ' + label(states,v));
    const warnings = app ? [] : s.alerts.map(k => label(alerts,k));
    return `<div class="healthRow">
      ${pair(viewTime(s.collected_at) + '　' + outcome(s.status), evidence)}
      ${app ? '' : bar(p)}
      ${warnings.length ? `<span class="warn">${warnings.join(' · ')}</span>` : ''}
      <details><summary>全库采集明细</summary>
        ${covered.join(' · ')}<br>
        已游玩 ${number(p.known_nonzero)} · 零分钟 ${number(p.known_zero)} · 历史值 ${number(p.historical)} · 证据不一致 ${number(p.inconsistent)}<br>
        许可清单等待 ${elapsed(s.pics.wait_ms)} · 缺少详情 ${number(s.pics.missing_appinfo)} · 此后关联失败 ${number(s.matched_failures_after)}
      </details></div>`;
  }

  function showHistory(r, app) {
    const first = r.samples[0], d = r.diagnostics;
    const limited = r.state === 'truncated' ? '更早的记录无法继续核验。'
      : r.reason === 'limit_reached' ? '已到所选上限。' : '更早记录未核验。';
    status.textContent = `同账号 · ${label(scopes,r.membership)} · 已核验 ${number(r.sample_count)} 次采集，覆盖 ${number(r.utc_dates)} 个 UTC 日期。${limited}下方显示本机时间。`;
    const diag = d.state === 'scanned' ? `关联失败 ${number(d.matched)} 次`
      : d.state === 'partial' ? (d.matched == null ? '诊断不全，关联失败次数未知' : `诊断不全，已关联失败 ${number(d.matched)} 次`)
      : d.state === 'limit_exceeded' ? '诊断超过扫描上限' : '未取得可核验的失败诊断';
    const recovery = d.state === 'scanned' && r.latest_recovery_at
      ? `<p class="note">最近一次关联失败后，于 ${viewTime(r.latest_recovery_at)} 恢复正常发布。</p>` : '';
    body.innerHTML = `<div class="healthGrid">
      <div class="healthBrief">${app ? personal(first, app, r.last_known_playtime) : overview(first)}</div>
      <div><h2>${app ? '个人时长记录' : '采集记录'} · 正常 ${number(r.published.ok)} 次，降级 ${number(r.published.degraded)} 次</h2>
        ${r.samples.map(s => historyRow(s, app)).join('')}
        <p class="note">${diag}。这里仅统计能关联到这些采集的失败，按输出位置统计请查看“采集尝试”。</p>${recovery}
      </div></div>`;
  }

  function attemptRow(item) {
    const target = item.outcome !== 'candidate' ? ''
      : item.target === 'requested_candidates' ? '写入指定位置' : '候选库另存';
    const details = [label(scopes,item.scope || 'candidate_sources'), label(stages,item.stage),
      item.outcome === 'candidate' && item.scope ? '退回候选库' : '',
      target, escapeHtml(item.error_code), item.post_publish_issue ? '发布后有异常，请核对当前指针' : ''];
    return `<div class="healthRow">
      ${pair(viewTime(item.started_at) + '　' + outcome(item.outcome), elapsed(item.duration_ms))}
      <span class="healthMuted">${details.filter(Boolean).join(' · ')}</span></div>`;
  }
  function showAttempts(r) {
    status.textContent = `同一输出位置 · 近 ${number(r.days)} 天，按开始时间统计。可能有多个账号，认证前的失败无法归属到当前账号。`;
    if (!['scanned', 'partial'].includes(r.state)) {
      const text = {missing:'没有找到采集日志。旧版本没有记录的尝试无法追溯。',
        limit_exceeded:'日志超过 4,096 项，已停止统计。可用 history archive-attempts 备份后单独查询。',
        unavailable:'无法安全读取日志，请核对路径和文件权限。'};
      body.innerHTML = `<p class="note">${label(text,r.state)}</p>`;
      return;
    }
    const partial = r.state === 'partial', pending = r.counts.unfinished > 0;
    const warn = [partial ? `有 ${number(r.invalid)} 条记录异常` : '', pending ? '有尝试尚未确认结束' : ''].filter(Boolean);
    const groups = Object.entries(r.by_scope).filter(([scope]) => scope !== 'candidate_sources');
    const rates = groups.map(([scope,g]) => {
      const rate = !warn.length && g.eligible > 0 && Number.isFinite(g.current_rate)
        ? `${number(g.current)} / ${number(g.eligible)} · ${percent(g.current_rate)}` : '—';
      return pair(label(scopes,scope), `<strong>${rate}</strong>`);
    });
    const counts = Object.entries({...outcomes, candidate:'候选合计'}).map(([key,text]) => pair(text, `<strong>${number(r.counts[key])}</strong>`));
    const total = Object.values(r.counts).reduce((sum,val) => sum + val, 0);
    body.innerHTML = `<div class="healthGrid">
      <div class="healthBrief"><h2>正式库发布率</h2>
        ${warn.length ? `<p class="warn">${warn.join('，')}，暂停计算比例。</p>` : ''}
        ${rates.join('') || '没有可统计的正式库尝试。'}
        <p class="healthMuted">只统计请求客户端清单的尝试。正常与降级都算发布，失败和退回候选库只计入分母。独立候选、取消和锁占用不参与计算。</p>
        ${counts.join('')}
      </div>
      <div><h2>有效日志 ${number(total)} 条 · 显示最近 ${r.samples.length} 条</h2>
        ${r.samples.map(attemptRow).join('') || '所选时间内没有可展示的记录。'}
        <p class="note">本机时间从 ${viewTime(r.since)} 到 ${viewTime(r.as_of)}。日志只涵盖已记录的尝试。</p>
      </div></div>`;
  }
  return {bind, open, close};
}
