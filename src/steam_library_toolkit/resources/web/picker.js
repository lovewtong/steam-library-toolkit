let data = [];
let editor = null, reviewApp = null, reviewAction = null, acceptedPreview = null;
const libraryId = typeof location === 'undefined' ? '0' : new URL(location.href).searchParams.get('library') || '0';
const libraryQuery = '?library=' + encodeURIComponent(libraryId);
const primaryEl = document.getElementById("primary");
const subEl = document.getElementById("sub");
const vibeEl = document.getElementById("vibe");
const intensityEl = document.getElementById("intensity");
const nameEl = document.getElementById("name");
const developersEl = document.getElementById('developers');
const publishersEl = document.getElementById('publishers');
const firstSeenYearEl = document.getElementById('firstSeenYear');
const firstSeenMonthEl = document.getElementById('firstSeenMonth');
const countEl = document.getElementById("count");
const listEl = document.getElementById("list");
const byId = id => document.getElementById(id);
const statusEl = byId('suggestionStatus'), confidenceEl = byId('suggestionConfidence');
const facets = ['timeBand', 'controller', 'multiplayer', 'ownership'].map(id => document.getElementById(id));
const toggle = byId('toggleFilters');
function labelFilters() {
  const active = [primaryEl, subEl, vibeEl, intensityEl, nameEl, developersEl, publishersEl,
                  firstSeenYearEl, firstSeenMonthEl, ...facets].filter(el => el.value.trim()).length;
  toggle.textContent = (toggle.ariaExpanded === 'true' ? '收起' : '展开') + '游戏筛选'
    + (active ? '（已选 ' + active + ' 项）' : '');
}
toggle.addEventListener('click', () => {
  toggle.ariaExpanded = toggle.ariaExpanded === 'true' ? 'false' : 'true';
  labelFilters();
});

function timeBand(game) {
  if (['historical', 'unverified'].includes(game.playtime_state)) return game.playtime_state;
  if (!['known_zero', 'known_nonzero'].includes(game.playtime_state) ||
      !Number.isInteger(game.playtime_minutes) || game.playtime_minutes < 0) return 'unknown';
  return game.playtime_minutes === 0 ? 'zero' : game.playtime_minutes < 120 ? 'short' : 'long';
}

function matchesPlayFacets(game, time, controller, multiplayer, ownership) {
  const tri = value => value === true ? 'yes' : value === false ? 'no' : 'unknown';
  return (!time || timeBand(game) === time) && (!controller || tri(game.is_controller) === controller)
    && (!multiplayer || tri(game.is_multiplayer) === multiplayer) && (!ownership || (game.ownership || 'unknown') === ownership);
}

function renderPlayFacets(game) {
  const tri = value => value === true ? '是' : value === false ? '否' : '未知';
  const prefix = {historical: '历史 ', unverified: '旧格式未核验 '}[game.playtime_state] || '';
  const duration = timeBand(game) === 'unknown' ? '未知' : prefix + game.playtime_minutes + ' 分钟';
  const reasons = {no_personal_record:'个人来源均无记录', field_unreported:'记录缺总时长',
    incomplete_lookup:'个人来源未全部可用', not_requested:'未查询个人来源',
    inconsistent:'证据不一致', conflict:'来源冲突'};
  const sources = {web_api:'Web API', client_last_played_times:'个人游玩记录',
    client_library:'客户端', license_file:'历史快照', licenses:'许可'};
  const reason = Object.hasOwn(reasons, game.playtime_reason) ? reasons[game.playtime_reason] : '';
  const source = Object.hasOwn(sources, game.playtime_source) ? sources[game.playtime_source] : '';
  const note = [reason, source].filter(Boolean).join(' · ');
  const total = note ? duration + '（' + note + '）' : duration;
  return `<div class="meta">时长：${escapeHtml(total)} · 手柄：${tri(game.is_controller)} · 多人：${tri(game.is_multiplayer)}</div>`;
}

function distinct(arr) {
  const s = new Set(arr.filter(Boolean));
  return [...s].sort((a, b) => a.localeCompare(b));
}

function setOptions(el, options) {
  const selected = el.value;
  el.replaceChildren(...options.map(([value, label]) => new Option(label, value)));
  el.value = options.some(([value]) => value === selected) ? selected : '';
}

// Keep saved primary values intact. A category alone says nothing about perspective.
function primaryLabel(value) {
  return value === '射击 (FPS/TPS)' ? '射击' : value;
}

function fillOptions() {
  for (const key of ['primary', 'sub', 'vibe']) {
    const options = distinct(data.map(g => g.analysis?.[key])).map(v => [v, key === 'primary' ? primaryLabel(v) : v]);
    setOptions(byId(key), [['', '全部'], ...options]);
  }
  for (const key of ['developers', 'publishers']) {
    setOptions(byId(key), [['', '全部'], ['unknown', '未知'], ['empty', '明确未列出'],
      ...distinct(data.flatMap(g => g[key] || [])).map(n => ['name:' + n, n])]);
  }
  setOptions(firstSeenYearEl, [['', '全部'], ['unknown', '未知'], ...distinct(data.map(g => g.first_seen_year)).map(y => [y, y])]);
  setOptions(firstSeenMonthEl, [['', '全部'], ...Array.from({length: 12}, (_, i) => [String(i + 1).padStart(2, '0'), (i + 1) + '月'])]);
}

function matchesFirstSeen(game, year, month) {
  return (!year || (game.first_seen_year || 'unknown') === year)
    && (!month || (game.first_seen_month || '').slice(5, 7) === month);
}

function renderFirstSeen(game) {
  const at = game.first_seen_at;
  const label = at ? at.slice(0, 10) + '（UTC）' : '未知';
  const source = {saved_client_snapshot: '历史客户端快照', client_library: '客户端清单',
    family_library: '家庭库清单', saved_family_snapshot: '历史家庭库快照'}[game.first_seen_source] || '没有观察记录';
  return `<div class="meta">首次观察：${escapeHtml(label)} · ${escapeHtml(source)}</div>`;
}

function matchesManufacturer(names, selected) {
  if (!selected) return true;
  if (selected === 'unknown') return names == null;
  if (selected === 'empty') return Array.isArray(names) && names.length === 0;
  return Array.isArray(names) && names.includes(selected.slice(5));
}

function renderManufacturers(game) {
  const labels = {developers: '开发商', publishers: '发行商'};
  const sources = {store_api: '商店直取', store_cache: '商店缓存', appid_override: '人工校正', legacy: '旧数据，来源未核验', unknown: '未知'};
  return Object.entries(labels).map(([key, label]) => {
    const names = game[key];
    const field = game.manufacturer_evidence?.[key] || {};
    const value = names == null ? '未知' : names.length ? names.join('、') : '明确未列出';
    const observed = typeof field.fetched_at === 'number' ? new Date(field.fetched_at * 1000) : null;
    const info = [sources[field.source] || '来源未记录', field.reason, field.reference,
      observed && Number.isFinite(observed.getTime()) ? '观察时间：' + observed.toISOString() : null].filter(Boolean).join('；');
    return `<div class="meta">${label}：${escapeHtml(value)} <span>（${escapeHtml(info)}）</span></div>`;
  }).join('');
}

const decisionLabels = {
  suggest: '建议改类', unchanged: '与当前主类一致', conflict: '命中多个类别', guarded: '依据不足',
  no_signal: '未命中玩法词', reviewed: '主类已人工确认', historical: '仅有历史记录',
  unavailable: '缺少描述', invalid: '记录无效', version_mismatch: '规则版本不一致'
};
const tagDecisions = {...decisionLabels, conflict: '类别冲突', no_signal: '未命中玩法线索', unavailable: '缺少可用依据'};
const levels = {high: '高', medium: '中', low: '低'};
const supportLabels = {short_description: '简介', about_the_game: '长说明', genre: '商店类型',
  action_genre: '商店类型「动作」', title: '游戏名称'};

function wasInferred(game) {
  const info = game.category_explanation;
  return info?.source === 'description_rules' && info.state === 'inferred';
}

// A tag preview already includes the description decision, even when it defers a change.
function suggestionFor(game) {
  return game.tag_preview ?? game.description_preview;
}

function originalCategory(game) {
  return game.description_preview?.main_category ?? game.category_explanation?.category;
}

function tagTime(seconds) {
  const stamp = Number.isFinite(seconds) && seconds > 0 ? new Date(seconds * 1000) : null;
  return stamp && Number.isFinite(stamp.getTime()) ? stamp.toISOString().slice(0, 19).replace('T', ' ') + ' UTC' : '未知';
}

function setupSuggestions(descriptions, tags) {
  const report = tags ?? descriptions;
  byId('suggestionFilters').hidden = !report;
  if (!report) {
    statusEl.value = confidenceEl.value = '';
    return;
  }
  const previews = data.map(suggestionFor).filter(Boolean);
  const counts = tags ? Object.create(null) : report.decisions || {};
  const byLevel = tags ? Object.create(null) : report.suggestion_confidence;
  if (tags) {
    for (const {decision, confidence} of previews) {
      counts[decision] = (counts[decision] || 0) + 1;
      if (decision === 'suggest') byLevel[confidence] = (byLevel[confidence] || 0) + 1;
    }
  }
  const options = [['', '全部游戏'], ['queue', `全部待复核项（${previews.length}）`]];
  const inferred = data.filter(wasInferred).length;
  if (inferred || statusEl.value === 'inferred') {
    options.push(['inferred', `已按描述改类（${inferred}）`]);
  }
  for (const [value, label] of Object.entries(tags ? tagDecisions : decisionLabels)) {
    if (counts[value] || value === 'suggest' || value === statusEl.value) {
      options.push([value, `${label}（${counts[value] || 0}）`]);
    }
  }
  setOptions(statusEl, options);
  const breakdown = counts.suggest && byLevel
    ? '（' + Object.entries(levels).map(([key, label]) => label + ' ' + (byLevel[key] || 0)).join('、') + '）' : '';
  const note = editor ? '须人工预览并确认' : '只读浏览';
  const usable = tags?.states?.present || 0;
  const coverage = tags && (tags.scope > 0 && !usable
    ? '标签不可用，仅参考描述。请检查缓存路径、时间或格式（v41）'
    : `Steam 标签前 5 位，可用 ${usable}/${tags.scope}`);
  const source = tags && coverage + ' · 本地读取时间 ' + tagTime(tags.read_at);
  byId('suggestionInfo').textContent = [`本库有 ${counts.suggest || 0} 条改类建议${breakdown}`, note,
    source, tags?.rule_version, descriptions?.rule_version].filter(Boolean).join(' · ');
  updateConfidence();
}

function updateConfidence() {
  confidenceEl.disabled = !['', 'queue', 'suggest'].includes(statusEl.value);
  if (confidenceEl.disabled) confidenceEl.value = '';
}

function matchesSuggestion(game, status, confidence) {
  if (status === 'inferred') return wasInferred(game);
  const p = suggestionFor(game);
  if (status && (!p || (status !== 'queue' && p.decision !== status))) return false;
  return !confidence || (p?.decision === 'suggest' && p.confidence === confidence);
}

function validAppId(id) {
  return typeof id === 'string' && /^[1-9][0-9]{0,9}$/.test(id) && Number(id) <= 0xffffffff;
}

function canReviewSuggestion(game) {
  const p = suggestionFor(game), original = originalCategory(game);
  return validAppId(game.appid) && p?.decision === 'suggest' && p.candidate !== original
    && editor?.categories?.includes(p.candidate) && editor.categories.includes(original);
}

function storeLink(game) {
  return validAppId(game.appid)
    ? `<a href="https://store.steampowered.com/app/${game.appid}/" target="_blank" rel="noopener noreferrer">Steam 商店 ↗ · AppID ${game.appid}</a>` : '';
}

function perspectiveLabel(value) {
  return ['第一人称', '第三人称', '俯视', '侧视', '多视角'].includes(value) ? value : '未知';
}

function renderRuleDetails(p, reasonLabel = '原因') {
  const genres = Array.isArray(p.matched_genres) ? p.matched_genres.filter(s => typeof s === 'string' && s) : [];
  const hits = Array.isArray(p.hits) ? p.hits.filter(h => typeof h?.term === 'string' && h.term).map(h =>
    `${supportLabels[h.field] || '描述'}「${h.term}」→ ${h.category || '未知'}`) : [];
  const support = Array.isArray(p.support) ? p.support.filter(s => typeof s === 'string' && s
    && !['short_description', 'about_the_game'].includes(s)).map(s =>
      s.startsWith('tag:') ? '标签「' + s.slice(4) + '」' : supportLabels[s] || s) : [];
  return [
    typeof p.reason === 'string' && p.reason && `<dt>${escapeHtml(reasonLabel)}</dt><dd>${escapeHtml(p.reason)}</dd>`,
    genres.length && `<dt>匹配类型</dt><dd>${escapeHtml(genres.join('、'))}</dd>`,
    hits.length && `<dt>命中词</dt><dd>${hits.map(escapeHtml).join('<br>')}</dd>`,
    support.length && `<dt>旁证</dt><dd>${escapeHtml(support.join('、'))}</dd>`,
  ].filter(Boolean).join('');
}

function renderTagDetails(p) {
  const basis = {tags: '标签', tags_and_description: '标签与描述', description: '仅描述', none: '暂无'}[p.basis] || '未知';
  const state = {present: '已读取', empty: '为空', missing: '缺失', historical: '仅供历史参考',
    invalid: '记录无效', identity_mismatch: '应用身份不符', not_game: '非游戏'}[p.state] || '未知';
  const source = p.source === 'steam_appinfo' ? 'Steam 本地缓存（appinfo.vdf）' : '来源未知';
  const matches = Array.isArray(p.matches) ? p.matches.filter(m =>
    Number.isInteger(m?.rank) && m.rank >= 1 && m.rank <= 5 && Number.isInteger(m.tag_id)
    && typeof m.name === 'string' && typeof m.category === 'string').map(m =>
      escapeHtml(`第 ${m.rank} 位「${m.name}」（ID ${m.tag_id}）→ ${m.category}`)) : [];
  return `<dt>判断依据</dt><dd>${escapeHtml(basis)}</dd>
    ${typeof p.reason === 'string' && p.reason ? `<dt>判断原因</dt><dd>${escapeHtml(p.reason)}</dd>` : ''}
    <dt>标签来源</dt><dd>${source} · ${escapeHtml(state)} · 记录更新时间 ${tagTime(p.updated_at)}</dd>
    <dt>前 5 位命中</dt><dd>${matches.join('<br>') || '无可用匹配'}</dd>`;
}

function renderSuggestion(game, expanded = false) {
  const p = suggestionFor(game), desc = game.description_preview;
  if (!p) return '';
  const suggested = p.decision === 'suggest' && p.candidate;
  const candidate = primaryLabel(p.candidate);
  const picker = primaryLabel(p.picker_primary);
  const level = levels[p.confidence] || '未知';
  const status = (game.tag_preview ? tagDecisions : decisionLabels)[p.decision] || '暂无建议';
  const summary = suggested
    ? `<strong>建议改为${escapeHtml(candidate)}</strong> · 置信度${escapeHtml(level)}`
    : escapeHtml(status);
  const actions = canReviewSuggestion(game)
    ? `<button type="button" class="highlight" data-adopt="${game.appid}">采纳建议</button>
       <button type="button" data-keep="${game.appid}">保留原类</button>` : '';
  return `<details class="suggestion"${expanded ? ' open' : ''}>
    <summary>玩法建议 · ${summary}</summary>
    <dl>
      <dt>原表主类</dt><dd>${escapeHtml(primaryLabel(originalCategory(game)) || '未知')}</dd>
      ${suggested ? `<dt>候选主类</dt><dd>${escapeHtml(candidate)}${picker && picker !== candidate ? '（网页主类为' + escapeHtml(picker) + '）' : ''}</dd>` : ''}
      ${game.tag_preview ? renderTagDetails(p) : ''}
      ${desc?.perspective ? `<dt>描述视角</dt><dd>${perspectiveLabel(desc.perspective)}</dd>` : ''}
      ${desc ? renderRuleDetails(desc, game.tag_preview ? '描述说明' : '原因') : ''}
    </dl>
    <div class="actions">${storeLink(game)}${actions}</div>
  </details>`;
}

function renderUndo() {
  const bar = byId('undoBar');
  const game = validAppId(editor?.undo_appid) && data.find(g => g.appid === editor.undo_appid);
  bar.hidden = !game;
  bar.innerHTML = game ? `<span>上次校正 · ${escapeHtml(game.name)}（AppID ${game.appid}）</span>
    <button type="button" data-undo="${game.appid}">撤回上次校正</button>` : '';
}

let nameTimer = null;
function cancelNameFilter() {
  if (nameTimer !== null) clearTimeout(nameTimer);
  nameTimer = null;
}
function scheduleNameFilter(event) {
  cancelNameFilter();
  labelFilters();
  if (!event?.isComposing) nameTimer = setTimeout(filter, 150);
}
function filter() {
  cancelNameFilter();
  labelFilters();
  const primary = primaryEl.value.trim();
  const sub = subEl.value.trim();
  const vibe = vibeEl.value.trim();
  const intensity = intensityEl.value.trim();
  const name = nameEl.value.trim().toLowerCase();
  const status = statusEl.value, confidence = confidenceEl.value;
  const selections = facets.map(el => el.value);
  const filtered = data.filter(g => {
    const a = g.analysis || {};
    if (!matchesSuggestion(g, status, confidence)) return false;
    if (!matchesPlayFacets(g, ...selections)) return false;
    if (!matchesFirstSeen(g, firstSeenYearEl.value, firstSeenMonthEl.value)) return false;
    if (!matchesManufacturer(g.developers, developersEl.value) || !matchesManufacturer(g.publishers, publishersEl.value)) return false;
    if (primary && (a.primary || '').trim() !== primary) return false;
    if (sub && (a.sub || '').trim() !== sub) return false;
    if (vibe && (a.vibe || '').trim() !== vibe) return false;
    if (intensity && (a.intensity || '').trim() !== intensity) return false;
    if (name && !(g.name || "").toLowerCase().includes(name)) return false;
    return true;
  });
  countEl.textContent = filtered.length + " 款";
  listEl.innerHTML = filtered.map(g => {
    const a = g.analysis || {};
    const actions = validAppId(g.appid) ? `<div class="actions">
      ${editor ? '<button type="button" data-edit="' + g.appid + '">校正分类</button>' : ''}
      ${!byId('healthOpen').hidden ? '<button type="button" data-clock="' + g.appid + '">时长记录</button>' : ''}
      <a href="steam://rungameid/${g.appid}">在 Steam 中打开</a>
    </div>` : '';
    return `<div class="game">
      <div class="game-info">
        <span class="name">${escapeHtml(g.name)}</span>
        <div class="meta">${[primaryLabel(a.primary), a.sub, a.vibe, a.intensity].map(v => escapeHtml(v || '')).join(' · ')}</div>
        <div class="slogan">${escapeHtml(g.classification_evidence?.fields?.slogan?.source === 'template'
          ? (a.slogan || '').replace('：射击 (FPS/TPS)，', '：射击，') : a.slogan || '')}</div>
        ${renderMembership(g)}${renderPlayFacets(g)}${renderManufacturers(g)}${renderFirstSeen(g)}
        ${renderEvidence(g)}${renderSuggestion(g, status || confidence)}
      </div>
      ${actions}
    </div>`;
  }).join("") || '<p class="count">没有符合条件的游戏，请调整筛选条件。</p>';
}

const entities = {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'};
function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>"']/g, ch => entities[ch]);
}

function renderMembership(game) {
  const ownership = {account_license: '本账号许可', shared: '家庭共享', unknown: '所有权未知'}[game.ownership] || '所有权未知';
  const source = {client_library: '客户端清单', family_library: '家庭库清单'}[game.membership_source] || '来源未核验';
  return `<div class="meta">${escapeHtml(ownership)} · ${escapeHtml(source)}（采集时观察）</div>`;
}

function renderEvidence(game) {
  const info = game.category_explanation;
  const category = typeof info?.category === 'string' && primaryLabel(info.category.trim());
  const primary = primaryLabel(game.analysis?.primary);
  const fields = game.classification_evidence?.fields || {};
  const labels = {primary: category ? '网页主类' : '主类', sub: '子类', vibe: '氛围', intensity: '强度', slogan: '推荐语'};
  const states = {reviewed: '人工确认', inferred: '规则推断', unknown: '待核对', generated: '模板生成'};
  const sources = {appid_override: 'AppID 校正', manual_override: '人工校正', known_name: '名称规则',
                   genre_rules: '商店类型规则', description_rules: '商店描述规则',
                   name_genre_rules: '名称与类型规则', appid_gameplay: 'AppID 玩法依据',
                   template: '通用模板', reset: '原细项已失效', default: '默认值', unknown: '依据不足'};
  const reasons = {primary_changed: '主类已改变，原细项待重新核对', not_reviewed: '尚未核对',
                   no_recognized_genre: '缺少可识别的类型标签'};
  const entries = Object.entries(labels).map(([key, label]) => {
    const f = fields[key] || {};
    const reason = category && f.reason === info.reason ? '' : reasons[f.reason] || f.reason;
    const value = key === 'primary' && category && primary && primary !== category ? escapeHtml(primary) + ' · ' : '';
    const explanation = [sources[f.source], reason, f.reference].filter(Boolean).join('；');
    return `<div>${label}：${value}${escapeHtml(states[f.state] || '未记录依据')}${explanation ? ' — ' + escapeHtml(explanation) : ''}</div>`;
  }).join('');
  if (!category) return `<details class="meta"><summary>分类依据</summary>${entries}</details>`;
  const level = levels[info.confidence];
  const source = [sources[info.source] || '来源未记录', level && '置信度' + level, info.rule_version].filter(Boolean).join(' · ');
  const store = !suggestionFor(game) && storeLink(game);
  return `<details${statusEl.value === 'inferred' && wasInferred(game) ? ' open' : ''}>
    <summary>分类依据 · 表格主类：${escapeHtml(category)}（${escapeHtml(states[info.state] || '待核对')}） · 视角：${perspectiveLabel(info.perspective)}</summary>
    <dl><dt>来源</dt><dd>${escapeHtml(source)}</dd>${renderRuleDetails(info)}</dl>
    <div class="meta">${entries}</div>
    ${store ? `<div class="actions">${store}</div>` : ''}
  </details>`;
}

primaryEl.addEventListener("change", filter);
subEl.addEventListener("change", filter);
vibeEl.addEventListener("change", filter);
intensityEl.addEventListener("change", filter);
nameEl.addEventListener('compositionstart', cancelNameFilter);
nameEl.addEventListener('compositionend', scheduleNameFilter);
nameEl.addEventListener('input', scheduleNameFilter);
nameEl.addEventListener('keydown', event => {
  if (event.key === 'Enter' && !event.isComposing && nameTimer !== null) filter();
});
developersEl.addEventListener('change', filter);
publishersEl.addEventListener('change', filter);
firstSeenYearEl.addEventListener('change', filter);
firstSeenMonthEl.addEventListener('change', filter);
statusEl.addEventListener('change', () => { updateConfidence(); filter(); });
confidenceEl.addEventListener('change', filter);
facets.forEach(el => el.addEventListener('change', filter));

const dialog = byId('reviewDialog'), form = byId('reviewForm'), diff = byId('reviewDiff'), apply = byId('reviewApply');
function clearPreview() { acceptedPreview = null; apply.disabled = true; diff.textContent = ''; }
form.addEventListener('input', clearPreview);
byId('reviewClose').addEventListener('click', () => dialog.close());
listEl.addEventListener('click', event => {
  const id = event.target.closest('button[data-clock]')?.dataset.clock;
  if (validAppId(id)) return health.open(id);
  openReview(event);
});
byId('undoBar').addEventListener('click', openReview);
function openReview(event) {
  const target = event.target.closest('button[data-edit],button[data-undo],button[data-adopt],button[data-keep]');
  if (!target || !editor) return;
  const {edit, undo, adopt, keep} = target.dataset;
  const id = undo || adopt || keep || edit;
  const game = data.find(g => g.appid === id);
  if (!game || !validAppId(id) || (undo && undo !== editor.undo_appid)) return;
  const suggestion = adopt || keep;
  if (suggestion && !canReviewSuggestion(game)) return;
  clearPreview();
  reviewAction = undo ? 'undo' : 'edit';
  reviewApp = game;
  const {main_category, reason, ...extra} = reviewApp.review_rule || {};
  const p = suggestionFor(game), original = originalCategory(game);
  const title = undo ? '撤回分类校正' : adopt ? '采纳建议' : keep ? '保留原类' : '校正分类';
  byId('reviewTitle').textContent = `${title} · ${game.name}（AppID ${id}）`;
  const hasExtra = Object.keys(extra).length > 0;
  byId('reviewFields').open = Boolean(suggestion && hasExtra);
  const current = primaryLabel(game.category_explanation?.category);
  byId('reviewHint').textContent = suggestion
    ? `原表主类为${primaryLabel(original)}，建议改为${primaryLabel(p.candidate)}。请填写依据并预览。确认后，所选主类将标为人工确认。`
      + (hasExtra ? '已保留其他字段，请一并核对并在依据中说明。' : '')
    : current && !undo ? `当前表格主类为${current}。请核对玩法，填写依据并预览。` : '';
  byId('ruleInputs').hidden = reviewAction === 'undo';
  byId('reviewReason').disabled = byId('reviewCategory').disabled = reviewAction === 'undo';
  byId('reviewCategory').replaceChildren(new Option('请选择主类', ''), ...editor.categories.map(c => new Option(primaryLabel(c), c)));
  byId('reviewCategory').value = adopt ? p.candidate : keep ? original : main_category || '';
  byId('reviewReason').value = suggestion ? '' : reason || '';
  byId('reviewExtra').value = JSON.stringify(extra, null, 2);
  dialog.showModal();
  if (suggestion) byId('reviewReason').focus();
}
function currentChange() {
  const change = {action: reviewAction, revision: editor.revision, appid: reviewApp.appid};
  if (reviewAction === 'edit') {
    const reason = byId('reviewReason').value.trim();
    if (!reason || !byId('reviewCategory').value) throw new Error('请选择主类并填写校正依据。');
    const extra = JSON.parse(byId('reviewExtra').value || '{}');
    if (!extra || Array.isArray(extra) || typeof extra !== 'object') throw new Error('附加规则需要 JSON 对象。');
    change.rule = {...extra, main_category: byId('reviewCategory').value, reason};
  }
  return change;
}
async function reviewRequest(route, body) {
  const response = await fetch('/api/review/' + route + libraryQuery, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const result = await response.json();
  if (!response.ok) throw new Error(result.message || '请求未完成，请刷新后重试。');
  return result;
}
form.addEventListener('submit', async event => {
  event.preventDefault(); clearPreview();
  try {
    const change = currentChange(), result = await reviewRequest('preview', change);
    if (!dialog.open || JSON.stringify(change) !== JSON.stringify(currentChange())) return;
    const labels = {main_category:'表格主类', primary:'网页主类', sub:'细分流派', vibe:'氛围', intensity:'强度', slogan:'推荐语', developers:'开发商', publishers:'发行商'};
    const differences = Object.keys(labels).filter(k => JSON.stringify(result.before[k]) !== JSON.stringify(result.after[k]));
    const display = (row, key) => (key === 'primary' || key === 'main_category' ? primaryLabel(row[key]) : row[key]) ?? '未知';
    diff.textContent = differences.map(k => labels[k] + '：' + display(result.before, k) + ' → ' + display(result.after, k)).join('\n') || '分类值相同，本次更新校正依据。';
    diff.textContent += '\n生效规则：' + JSON.stringify(result.rule, null, 2);
    acceptedPreview = {...change, preview: result.preview}; apply.disabled = false;
  } catch (error) { clearPreview(); diff.textContent = error.message; }
});
const receipt = byId('reviewReceipt');
function showReceipt(request, saved, current) {
  const action = request.action === 'undo' ? '撤回' : '校正';
  const lines = [`已保存${action}结果 · AppID ${request.appid} · 运行 ${saved.run_id}`];
  const warnings = Array.isArray(saved.warnings) ? saved.warnings : [];
  lines.push(...new Set(warnings.map(warning => /^COMPAT_EXPORT_FAILED(?:[：:]|$)/.test(warning)
    ? '兼容副本写入失败，完整结果已保存在运行目录（COMPAT_EXPORT_FAILED）。'
    : '保存告警：' + warning)));
  if (!current) {
    lines.push('重新读取游戏库失败，请刷新页面核对已保存的运行，勿重复提交。');
  } else if (current.run_id !== saved.run_id) {
    lines.push(`回读的运行（${current.run_id || '运行号未知'}）与本次保存的运行不一致。下方展示的是回读结果。`);
  }
  receipt.className = lines.length > 1 ? 'warning' : '';
  receipt.textContent = lines.join('\n');
  receipt.hidden = false;
}
apply.addEventListener('click', async () => {
  if (!acceptedPreview) return;
  const request = acceptedPreview;
  clearPreview();
  form.inert = true;
  diff.textContent = '正在保存…';
  try {
    const saved = await reviewRequest('apply', request);
    diff.textContent = `已保存运行 ${saved.run_id}，正在重新读取游戏库…`;
    const current = await loadLibrary();
    showReceipt(request, saved, current);
    dialog.close();
    if (receipt.className === 'warning') receipt.scrollIntoView?.({block: 'nearest'});
  } catch (error) { diff.textContent = error.message; }
  finally { form.inert = false; }
});
dialog.addEventListener('cancel', event => { if (form.inert) event.preventDefault(); });

const eventLabels = {
  added: '新增', absent: '本次缺席', shared_to_account: '共享转本账号', account_to_shared: '本账号转共享',
  app_type_changed: '应用类型变化', ownership_unknown: '许可证据不足', ownership_conflict: '许可证据冲突',
  ownership_incomparable: '证据渠道不可比', member_source_changed: '清单来源变化',
  app_type_resolved: '类型已补明', app_type_unavailable: '类型变为未知', app_type_source_changed: '类型来源变化',
  license_sources_changed: '许可证据渠道变化', license_evidence_changed: '许可证据内容变化'
};
const groups = {
  changed: ['added', 'absent', 'shared_to_account', 'account_to_shared', 'app_type_changed'],
  review: ['ownership_unknown', 'ownership_conflict', 'ownership_incomparable'],
  evidence: ['member_source_changed', 'app_type_resolved', 'app_type_unavailable', 'app_type_source_changed',
    'license_sources_changed', 'license_evidence_changed']
};
const groupLabels = {changed: '名单、许可或类型变化', review: '许可待核对', evidence: '证据变化'};
const sourceLabels = {client_library: '客户端', family_library: '家庭库', licenses: '许可清单',
  license_file: '许可文件', local_appinfo: '本机 Steam 缓存', store_cache: '商店缓存', store_api: '商店', web_api: 'Web API'};
const typeLabels = {game: '游戏', demo: '试玩版', application: '软件', tool: '工具', beta: '测试版',
  dlc: 'DLC', unknown: '类型未知', video: '视频', music: '音乐'};
const health = typeof createHealthPanel === 'function'
  ? createHealthPanel({byId, libraryQuery, escapeHtml, viewTime, sourceLabels})
  : {bind() { byId('healthOpen').hidden = true; }, open() {}};
const eventFilter = byId('eventFilter'), kindFilter = byId('kindFilter'), search = byId('changeSearch');
const timeline = byId('timeline'), metrics = byId('metrics');
let activityRows = [];
const batchSize = 30;
let visibleEvents = batchSize;
function matchesEvent(row, key) {
  return row.events.some(event => groups[key] ? groups[key].includes(event) : event === key);
}
function viewTime(value) {
  if (!value || !Number.isFinite(Date.parse(value))) return '时间未知';
  return new Date(value).toLocaleString('zh-CN', {year:'numeric', month:'2-digit', day:'2-digit',
    hour:'2-digit', minute:'2-digit', second:'2-digit', hour12:false});
}
function renderObservation(title, row) {
  if (!row) return `<div class="observation"><strong>${title}</strong><br>未出现</div>`;
  const owner = {account_license:'本账号许可', shared:'仅共享', unknown:'许可未确认'}[row.ownership] || '许可未确认';
  const reason = {conflict:'证据冲突', missing_evidence:'缺少证据', unconfirmed:'未确认归属'}[row.ownership_reason];
  const evidence = [], family = row.family_evidence, license = row.license_evidence;
  if (family) evidence.push(`家庭库 · ${family.own ? '含本账号' : '仅共享'} · ${family.owner_count} 位持有者`);
  if (license) {
    const flags = [license.own ? '含本账号' : '仅共享'];
    if (license.own) {
      flags.push(license.shared === true ? '也有共享' : license.shared === false ? '未见共享' : '共享情况未知');
    } else if (license.shared == null) {
      flags.push('共享标记未记录');
    }
    const flag = (v, label) => v === true ? '仅' + label : v === false ? '非全部' + label : label + '情况未知';
    flags.push(flag(license.free_only, '免费'), flag(license.expiring_only, '限时'));
    evidence.push('许可清单 · ' + flags.join(' · '));
  }
  const lines = [owner + (reason ? ' · ' + reason : ''),
    `清单来源 · ${sourceLabels[row.membership_source] || '未知'}`,
    `${typeLabels[row.app_type] || row.app_type} · 类型来源 ${sourceLabels[row.app_type_source] || '未知'}`,
    ...evidence];
  return `<div class="observation"><strong>${title}</strong><br>${lines.map(escapeHtml).join('<br>')}</div>`;
}
function renderEvents(reset = true) {
  if (reset) visibleEvents = batchSize;
  const term = search.value.trim().toLowerCase(), kind = kindFilter.value;
  const rows = activityRows.filter(row => matchesEvent(row, eventFilter.value)
    && (!kind || ((row.after || row.before).app_type === 'game') === (kind === 'game'))
    && (!term || row.name.toLowerCase().includes(term) || String(row.appid).includes(term)));
  const shown = rows.slice(0, visibleEvents);
  byId('eventCount').textContent = `显示 ${shown.length} / ${rows.length} 项`;
  byId('moreEvents').hidden = shown.length >= rows.length;
  byId('events').innerHTML = shown.map(row => {
    const labels = row.events.map(event => eventLabels[event]).join(' · ');
    return `<details><summary><strong>${escapeHtml(row.name || '名称未知')}</strong>
      <small>AppID ${escapeHtml(row.appid)}</small>　<span>${escapeHtml(labels)}</span></summary>
      <div class="observations">${renderObservation('上次采集', row.before)}${renderObservation('本次采集', row.after)}</div></details>`;
  }).join('') || '<p>没有符合条件的记录。</p>';
  for (const button of byId('activity').querySelectorAll?.('button[data-event]') || []) {
    button.setAttribute('aria-pressed', String(button.dataset.event === eventFilter.value));
  }
}
function closeTimeline() {
  timeline.hidden = true;
  byId('events').innerHTML = '';
  for (const button of byId('activity').querySelectorAll?.('button[data-event]') || []) button.setAttribute('aria-pressed', 'false');
}
function openTimeline(key) {
  search.value = kindFilter.value = '';
  eventFilter.value = key;
  timeline.hidden = false;
  renderEvents();
  eventFilter.focus();
}
byId('activity').addEventListener('click', event => {
  const key = event.target.closest('button[data-event]')?.dataset.event;
  if (key) {
    if (!timeline.hidden && key === eventFilter.value) closeTimeline();
    else openTimeline(key);
  }
});
byId('closeTimeline').addEventListener('click', () => {
  closeTimeline();
  byId('activity').querySelector('button[data-event]:enabled')?.focus();
});
byId('moreEvents').addEventListener('click', () => { visibleEvents += batchSize; renderEvents(false); });
search.addEventListener('input', () => renderEvents());
for (const element of [eventFilter, kindFilter]) element.addEventListener('change', () => renderEvents());
function resetActivity() {
  health.bind(null, []);
  closeTimeline();
  activityRows = [];
  byId('eventNote').hidden = true;
  byId('activity').hidden = true;
  metrics.innerHTML = byId('comparison').innerHTML = byId('latest').innerHTML = byId('libraryTotal').innerHTML = '';
  for (const id of ['sourceNotice', 'evidenceContext', 'failedAttempt']) {
    byId(id).hidden = true;
    byId(id).textContent = '';
  }
  byId('sourceInfo').hidden = true;
  byId('sourceInfo').open = false;
  byId('sourceStates').innerHTML = '';
  byId('scope').textContent = search.value = '';
  byId('eventCount').textContent = kindFilter.value = '';
  eventFilter.replaceChildren();
}
function renderActivity(run, activity) {
  resetActivity();
  if (!activity) return;
  byId('activity').hidden = false;
  health.bind(activity.collected_at ? run : null, data);
  const {operation, collected_at, saved_at, failure, comparison} = activity;
  const scope = {accessible_snapshot: '客户端与家庭库', client_snapshot: '仅客户端'}[run.membership];
  byId('scope').textContent = (scope || '采集范围未核验') + (run.status === 'degraded' ? ' · 部分来源不完整' : '');
  byId('libraryTotal').innerHTML = `<strong>${data.length}</strong> 款游戏　共 ${escapeHtml(activity.app_count)} 个应用`;
  const saved = {browser_classification_edit: '本地校正', browser_classification_undo: '撤回校正',
    metadata_enrichment: '元数据补全', classification_rebuild: '重新分类'}[operation] || '保存';
  const last = collected_at ? '最近成功采集　' + viewTime(collected_at) : '无法确认最近成功采集时间';
  byId('latest').innerHTML = `<strong>${escapeHtml(last)}</strong>`
    + (collected_at && operation === 'collection' ? '显示本机时间' : escapeHtml(saved + '　' + viewTime(saved_at) + '（本机时间）'));
  const sources = {...sourceLabels, client_last_played_times:'最近游玩记录'};
  const states = {complete:'完整', partial:'部分', unavailable:'不可用', account_mismatch:'账号不符', invalid:'无效'};
  const rows = Object.entries(activity.sources || {});
  byId('sourceInfo').hidden = !rows.length;
  byId('sourceStates').innerHTML = rows.map(([key, item]) => {
    const count = Number.isInteger(item.count) ? ' · ' + item.count + ' 条' : '';
    return `<span><strong>${escapeHtml(sources[key])}</strong>　${escapeHtml(states[item.state] || '未核验')}${count}</span>`;
  }).join('');
  const licenseState = activity.sources?.licenses?.state;
  if (collected_at && ['partial', 'unavailable', 'invalid'].includes(licenseState)) {
    const notice = byId('sourceNotice');
    notice.textContent = '本次未取得完整的许可清单。可继续浏览已核验的应用，部分许可归属可能未知。稍后按原范围重新采集即可核对。';
    notice.hidden = false;
  }
  if (failure) {
    const stage = {family:'读取家庭库', membership:'核对清单', metadata:'补全元数据', comparison:'比较清单',
      history:'核验历史', publish:'保存结果'}[failure.stage] || '采集';
    const notice = byId('failedAttempt');
    notice.textContent = `${viewTime(failure.finished_at)}　${stage}失败（${failure.error_code}），仍显示上次成功采集的清单。`
      + (activity.failure_hint || '');
    notice.hidden = false;
  }
  const info = byId('comparison');
  if (comparison.state !== 'complete') {
    info.textContent = ({
      no_verified_previous: '没有可核验的上次采集。下次在同一位置、同一范围采集成功后可以比较。',
      scope_changed: '两次采集范围不同，无法比较。请使用相同的家庭库设置。',
      order_unverified: '无法确认两次采集的先后顺序，暂不比较。',
      unverified_collection: '此库缺少已核验的采集记录，无法比较变化。',
      original_unavailable: '当前是派生结果，无法在本地核验原始采集。请打开原始游戏库。'
    })[comparison.reason] || '历史记录缺失或校验未通过，无法比较。可以使用原始备份核对。';
    return;
  }
  if (comparison.evidence_notes?.length) {
    const context = byId('evidenceContext');
    context.textContent = comparison.evidence_notes.join('');
    context.hidden = false;
  }
  activityRows = comparison.changes;
  byId('eventNote').hidden = false;
  const {previous, current, retained} = comparison.counts;
  const keys = {...groupLabels, ...eventLabels};
  const counts = Object.fromEntries(Object.keys(keys).map(k => [k, activityRows.filter(r => matchesEvent(r, k)).length]));
  const total = current === previous ? `总数未变（${current} 个应用）` : `应用 ${previous} → ${current}`;
  const label = `${total}，两次均在 ${retained} 项`;
  info.innerHTML = `<span>对比 ${escapeHtml(viewTime(comparison.previous_at))}　<strong>${escapeHtml(label)}</strong></span>
    <button type="button" aria-pressed="false" data-event="changed" aria-controls="timeline" ${counts.changed ? '' : 'disabled'}>名单、许可或类型变化　${counts.changed} 项</button>`;
  metrics.innerHTML = ['added','absent','shared_to_account','account_to_shared','evidence','review'].map(key =>
    `<button type="button" data-event="${key}" aria-pressed="false" aria-controls="timeline" ${counts[key] ? '' : 'disabled'}>
      ${keys[key]} <b>${counts[key]}</b></button>`).join('');
  setOptions(eventFilter, Object.keys(keys).filter(k => counts[k]).map(k => [k, `${keys[k]}（${counts[k]}）`]));
}

const select = byId('libraryChoice');
select.addEventListener('change', () => {
  receipt.hidden = true;
  receipt.textContent = '';
  ++requestNumber;
  resetActivity();
  location.search = '?library=' + encodeURIComponent(select.value);
});
let choices = [], activeRun = null;
function renderChoices() {
  if (!choices.length) return;
  select.replaceChildren(...choices.map(c => {
    const run = c.id === libraryId && activeRun ? activeRun : c;
    return new Option([c.name, run.account, run.run_id || run.status].filter(Boolean).join(' · '), c.id);
  }));
  select.value = libraryId;
  byId('libraryLabel').hidden = false;
}

let requestNumber = 0;
async function loadLibrary() {
  const pending = ++requestNumber;
  resetActivity();
  try {
    const response = await fetch('/api/library' + libraryQuery, {cache: 'no-store'});
    if (!response.ok) throw new Error('library unavailable');
    const json = await response.json();
    if (pending !== requestNumber) return null;
    data = json.games;
    const run = json.run;
    activeRun = run;
    renderActivity(run, json.activity);
    renderChoices();
    editor = run.editor || null;
    document.getElementById('run').textContent = run.run_id
      ? `账号 ${run.account || '未知'} · 运行 ${run.run_id}` + (json.activity ? '' : ' · 状态 ' + run.status)
      : '旧格式分类：未核验实时来源，请采集后使用 --input 指定运行。';
    fillOptions();
    setupSuggestions(run.description_preview, run.tag_preview);
    renderUndo();
    filter();
    return run;
  } catch {
    if (pending !== requestNumber) return null;
    resetActivity();
    cancelNameFilter();
    data = [];
    activeRun = {status: '读取失败'};
    renderChoices();
    editor = null;
    setupSuggestions(null);
    renderUndo();
    countEl.textContent = '0 款';
    document.getElementById('run').textContent = '读取失败，未显示未校验的数据。';
    listEl.textContent = '请检查采集结果和 --input；需由 steam_picker.py --serve 提供本页面。';
    return null;
  }
}
fetch('/api/libraries?active=' + encodeURIComponent(libraryId), {cache: 'no-store'}).then(r => r.json()).then(result => {
  if (Array.isArray(result)) {
    choices = result;
    renderChoices();
  }
}).catch(() => {});
loadLibrary();
