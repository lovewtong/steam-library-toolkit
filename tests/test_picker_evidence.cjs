const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const web = path.join(__dirname, '../src/steam_library_toolkit/resources/web');
const html = fs.readFileSync(path.join(web, 'steam_picker.html'), 'utf8');
const scripts = [...html.matchAll(/<script src="\/(\w+\.js)"><\/script>/g)]
  .map(([, file]) => fs.readFileSync(path.join(web, file), 'utf8'));
function createPage(sources = scripts) {
  const elements = new Map();
  const document = {
    getElementById(id) {
      if (!elements.has(id)) elements.set(id, {
        value: '', events: {},
        addEventListener(event, listener) { this.events[event] = listener; },
        replaceChildren(...options) { this.options = options; },
        add(option) { this.options.push(option); },
        setAttribute(name, value) { this[name] = value; },
        showModal() { this.open = true; },
        close() { this.open = false; },
        focus() {},
      });
      return elements.get(id);
    },
    createElement() {
      return {textContent: '', get innerHTML() {
        return String(this.textContent).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;');
      }};
    },
  };
  function Option(label, value) { this.label = label; this.value = value; }
  const context = vm.createContext({document, Option, setTimeout, clearTimeout, fetch: () => new Promise(() => {})});
  for (const source of sources) vm.runInContext(source, context);
  return {context, elements, el: document.getElementById};
}

const {context, elements} = createPage();

test('play filters intersect and keep unknown, historical and zero distinct', () => {
  const row = {playtime_minutes: 0, playtime_state: 'known_zero', is_controller: false, is_multiplayer: null, ownership: 'shared'};
  assert.ok(context.matchesPlayFacets(row, 'zero', 'no', 'unknown', 'shared'));
  assert.ok(!context.matchesPlayFacets(row, 'zero', 'no', 'no', 'shared'));
  assert.ok(context.matchesPlayFacets({}, 'unknown', 'unknown', 'unknown', 'unknown'));
  assert.ok(!context.matchesPlayFacets({...row, playtime_state:'historical'}, 'zero', '', '', ''));
  assert.ok(context.renderPlayFacets({...row, playtime_state:'historical'}).includes('历史 0 分钟'));
  assert.equal(context.timeBand({playtime_minutes:119, playtime_state:'known_nonzero'}), 'short');
  assert.equal(context.timeBand({playtime_minutes:120, playtime_state:'known_nonzero'}), 'long');
});

test('personal minutes show only closed reason and source labels', () => {
  const render = (playtime_reason, playtime_source) => context.renderPlayFacets({
    playtime_minutes: 0, playtime_state: playtime_source ? 'known_zero' : 'unknown', playtime_reason, playtime_source
  });
  assert.match(render('no_personal_record'), /未知（个人来源均无记录）/);
  assert.match(render('conflict', 'web_api'), /0 分钟（来源冲突 · Web API）/);
  assert.match(render('incomplete_lookup'), /未全部可用/);
  assert.doesNotMatch(render('<private>', 'constructor'), /private|function|constructor/);
});

test('first observation year and month intersect and unknown never becomes 1970', () => {
  const game = {first_seen_year: '2026', first_seen_month: '2026-10', first_seen_at: '2026-10-05T00:00:00+00:00'};
  assert.equal(context.matchesFirstSeen(game, '2026', '10'), true);
  assert.equal(context.matchesFirstSeen(game, '2025', '10'), false);
  assert.equal(context.matchesFirstSeen({}, 'unknown', ''), true);
  assert.equal(context.matchesFirstSeen({}, 'unknown', '01'), false);
  assert.ok(context.renderFirstSeen({}).includes('未知'));
  assert.ok(!context.renderFirstSeen({}).includes('1970'));
  assert.ok(context.renderFirstSeen(game).includes('2026-10-05'));
});
test('borrowed games and family observation dates show their actual source', () => {
  assert.ok(context.renderMembership({ownership: 'shared', membership_source: 'family_library'}).includes('家庭共享 · 家庭库清单'));
  assert.ok(context.renderFirstSeen({first_seen_at: '2026-10-06T00:00:00Z', first_seen_source: 'family_library'}).includes('家庭库清单'));
  assert.ok(context.renderMembership({}).includes('所有权未知'));
});

test('manufacturer filters preserve multiple names and separate unknown from empty and literal names', () => {
  assert.equal(context.matchesManufacturer(['A', 'B'], 'name:B'), true);
  assert.equal(context.matchesManufacturer(['A'], 'name:B'), false);
  assert.equal(context.matchesManufacturer(null, 'unknown'), true);
  assert.equal(context.matchesManufacturer([], 'unknown'), false);
  assert.equal(context.matchesManufacturer([], 'empty'), true);
  assert.equal(context.matchesManufacturer(['unknown'], 'name:unknown'), true);
});

test('manufacturer rendering escapes names and evidence and tolerates old data', () => {
  const result = context.renderManufacturers({developers: ['<img src=x onerror=alert(1)>'], publishers: [],
    manufacturer_evidence: {developers: {source: 'appid_override', reason: '<script>', fetched_at: 'bad'}}});
  assert.ok(result.includes('&lt;img'));
  assert.ok(result.includes('&lt;script&gt;'));
  assert.ok(!result.includes('<img'));
  assert.ok(result.includes('人工校正'));
  assert.ok(result.includes('明确未列出'));
  assert.ok(context.renderManufacturers({}).includes('开发商：未知'));
});

test('picker intersects manufacturer selections with existing filters and shows correct count', () => {
  vm.runInContext(`data = [
    {appid:'1', name:'First', developers:['A','B'], publishers:['P'], analysis:{primary:'Action'}},
    {appid:'2', name:'Second', developers:['B'], publishers:['Q'], analysis:{primary:'Action'}}];`, context);
  elements.get('developers').value = 'name:B';
  elements.get('publishers').value = 'name:P';
  elements.get('primary').value = 'Action';
  context.filter();
  assert.equal(elements.get('count').textContent, '1 款');
  assert.ok(elements.get('list').innerHTML.includes('First'));
  assert.ok(!elements.get('list').innerHTML.includes('Second'));
  elements.get('publishers').value = 'name:Missing';
  context.filter();
  assert.equal(elements.get('count').textContent, '0 款');
});

test('picker distinguishes reviewed, inferred, unknown and generated fields', () => {
  const rendered = context.renderEvidence({classification_evidence: {fields: {
    primary: {state: 'reviewed', source: 'appid_override'},
    sub: {state: 'inferred', source: 'known_name'},
    vibe: {state: 'unknown', source: 'reset', reason: 'primary_changed'},
    slogan: {state: 'generated', source: 'template'},
  }}});
  for (const label of ['主类：人工确认', '子类：规则推断', '氛围：待核对', '推荐语：模板生成', '强度：未记录依据']) {
    assert.ok(rendered.includes(label), label);
  }
  assert.ok(context.renderEvidence({}).includes('主类：未记录依据'));
});

test('picker identifies gameplay evidence separately from a reviewed correction', () => {
  const rendered = context.renderEvidence({classification_evidence: {fields: {
    sub: {state: 'inferred', source: 'appid_gameplay', reason: '对战卡牌'},
  }}});
  assert.ok(rendered.includes('子类：规则推断 — AppID 玩法依据；对战卡牌'));
});

test('picker escapes override reasons and references without creating executable links', () => {
  const rendered = context.renderEvidence({classification_evidence: {fields: {
    primary: {state: 'reviewed', reason: '<img src=x onerror=alert(1)>', reference: 'javascript:alert(1)'},
  }}});
  assert.ok(rendered.includes('&lt;img'));
  assert.ok(!rendered.includes('<img'));
  assert.ok(!rendered.includes('href='));
});

const suggestion = {
  decision: 'suggest', confidence: 'high', main_category: '动作/冒险', candidate: '策略', picker_primary: '策略/模拟',
  hits: [{field: 'short_description', term: '塔防游戏', category: '策略'},
    {field: 'about_the_game', term: 'tower defense', category: '策略'}],
  support: ['short_description', 'about_the_game', 'genre', 'title', 'tag:回合制'],
};

test('applied inference filter isolates unreviewed changes and expands the reason', async () => {
  const {context, el} = createPage();
  const games = ['description_rules', 'genre_rules', 'appid_override'].map((source, i) => ({
    appid: String(41 + i), name: 'Game ' + i,
    category_explanation: {category: '模拟经营', source, state: i === 2 ? 'reviewed' : 'inferred'},
    description_preview: i === 2 ? null : {decision: 'unchanged'},
  }));
  const run = {description_preview: {decisions: {unchanged: 2}, rule_version: 'description-v3'}};
  context.fetch = async () => ({ok: true, json: async () => ({games, run})});
  await context.loadLibrary();
  const status = el('suggestionStatus');
  assert.equal(status.options.find(o => o.value === 'inferred').label, '已按描述改类（1）');
  status.value = 'inferred';
  status.events.change();
  assert.equal(el('count').textContent, '1 款');
  assert.match(el('list').innerHTML, /<details open>\s*<summary>分类依据/);
  assert.doesNotMatch(el('list').innerHTML, /Game [12]/);
});

test('category explanation works outside the suggestion queue, including filters and manual preview', async () => {
  const {context, el} = createPage();
  const primary = '射击 (FPS/TPS)';
  const games = [
    {appid: '42', name: 'Orbit', analysis: {primary}, category_explanation: {
      category: '射击', state: 'inferred', source: 'description_rules', reason: '简介和长说明均提到射击玩法。',
      perspective: '俯视', confidence: 'high', rule_version: 'description-v3',
      hits: [{field: 'short_description', term: '双摇杆射击', category: '射击'},
        {field: 'about_the_game', term: '太空射击', category: '射击'}],
      support: ['short_description', 'about_the_game', 'action_genre'],
    }, classification_evidence: {fields: {primary: {state: 'inferred', source: 'description_rules'}}}},
    {appid: '43', name: 'Other', analysis: {primary: '动作/冒险'}},
  ];
  const run = {run_id: 'one', editor: {revision: 'rev', categories: ['射击', '动作/冒险']}};
  const requests = [];
  context.fetch = async (url, init) => {
    if (url === '/api/library?library=0') return {ok: true, json: async () => ({games, run})};
    requests.push({url, body: JSON.parse(init.body)});
    return {ok: true, json: async () => ({before: {primary}, after: {primary: '动作/冒险'}, preview: 'ok'})};
  };
  await context.loadLibrary();
  assert.equal(el('suggestionFilters').hidden, true);
  const option = el('primary').options.find(o => o.label === '射击');
  assert.equal(option.value, primary);
  el('primary').value = option.value;
  el('primary').events.change();
  assert.equal(el('count').textContent, '1 款');
  const result = el('list').innerHTML;
  for (const label of ['Orbit', '表格主类：射击（规则推断）', '视角：俯视', '商店描述规则', '置信度高',
    'description-v3', '简介和长说明均提到射击玩法。', '简介「双摇杆射击」', '长说明「太空射击」',
    '商店类型「动作」', '网页主类：规则推断', 'data-edit="42"', 'https://store.steampowered.com/app/42/']) {
    assert.ok(result.includes(label), label);
  }
  assert.doesNotMatch(result, /Other|FPS|TPS|玩法建议|人工确认|data-adopt|data-keep/);
  el('list').events.click({target: {closest: () => ({dataset: {edit: '42'}})}});
  assert.match(el('reviewHint').textContent, /当前表格主类为射击/);
  assert.equal(el('reviewCategory').value, '');
  assert.equal(el('reviewApply').disabled, true);
  el('reviewCategory').value = '动作/冒险';
  el('reviewReason').value = '已核对核心玩法';
  await el('reviewForm').events.submit({preventDefault() {}});
  assert.match(el('reviewDiff').textContent, /网页主类：射击 → 动作\/冒险/);
  assert.doesNotMatch(el('reviewDiff').textContent, /FPS|TPS/);
  assert.deepEqual(requests, [{url: '/api/review/preview?library=0', body: {
    action: 'edit', revision: 'rev', appid: '42', rule: {main_category: '动作/冒险', reason: '已核对核心玩法'},
  }}]);
  assert.equal(games[0].analysis.primary, primary);
});

test('category evidence distinguishes table decisions, webpage rules and missing perspective', () => {
  const game = {analysis: {primary: '射击 (FPS/TPS)'}, classification_evidence: {
    fields: {primary: {state: 'inferred', source: 'known_name'}}}};
  const render = category_explanation => context.renderEvidence({...game, category_explanation});
  const genre = render({category: '策略', state: 'inferred', source: 'genre_rules', matched_genres: ['strategy', '策略']});
  assert.match(genre, /表格主类：策略（规则推断） · 视角：未知/);
  assert.match(genre, /商店类型规则.*匹配类型.*strategy、策略/s);
  assert.match(genre, /网页主类：射击 · 规则推断 — 名称规则/);
  const unknown = render({category: '其他', state: 'unknown', source: 'unknown', confidence: 'none',
    reason: '描述同时命中多个类别，暂缓分类。', hits: [], support: []});
  assert.match(unknown, /表格主类：其他（待核对）.*描述同时命中多个类别，暂缓分类。/s);
  assert.doesNotMatch(genre + unknown, /人工确认|第一人称|第三人称|置信度|undefined/);
  const reviewed = render({category: '射击', state: 'reviewed', source: 'manual_override', reason: '核对过商店页'});
  assert.match(reviewed, /表格主类：射击（人工确认） · 视角：未知.*核对过商店页/s);
  for (const empty of [undefined, null, {}, {category: ''}]) {
    assert.match(render(empty), /主类：规则推断 — 名称规则/);
    assert.doesNotMatch(render(empty), /表格主类|视角|undefined/);
  }
});

test('suggested perspective and deferral reasons stay separate from current evidence', () => {
  const game = {appid: '42', category_explanation: {
    category: '动作/冒险', state: 'inferred', source: 'genre_rules', perspective: '未知'},
    description_preview: {...suggestion, candidate: '射击', picker_primary: '射击 (FPS/TPS)',
      perspective: '第三人称', reason: '简介明确说明第三人称射击。'}};
  const current = context.renderEvidence(game);
  const preview = context.renderSuggestion(game);
  assert.match(current, /表格主类：动作\/冒险.*视角：未知/);
  assert.doesNotMatch(current, /第三人称|建议改为|href=/);
  assert.match(preview, /建议改为射击.*描述视角.*第三人称.*简介明确说明第三人称射击。/s);
  assert.doesNotMatch(preview, /FPS|TPS|网页主类为射击/);
  const guarded = context.renderSuggestion({description_preview: {
    decision: 'guarded', main_category: '其他', reason: '只有长说明中的缩写，缺少旁证。'}});
  assert.match(guarded, /依据不足.*只有长说明中的缩写，缺少旁证。/s);
  assert.doesNotMatch(guarded, /候选主类|data-adopt|data-keep|描述视角/);
});

test('category details escape text and ignore malformed evidence and invalid store IDs', () => {
  const bad = '<img src=x onerror=alert(1)>';
  const info = {category: bad, reason: bad, rule_version: bad, matched_genres: [null, bad],
    support: ['tag:' + bad, null], hits: [null, {term: bad, category: bad}], perspective: bad, source: bad};
  const details = context.renderEvidence({appid: '1" onclick="oops', category_explanation: info});
  const preview = context.renderSuggestion({description_preview: {...info, decision: 'conflict'}});
  for (const result of [details, preview]) {
    assert.match(result, /原因<\/dt><dd>&lt;img/);
    assert.match(result, /标签「&lt;img/);
    assert.doesNotMatch(result, /<img|href=|onclick=|undefined/);
  }
});

test('description details escape display text and only link to the numeric AppID', () => {
  const game = {appid: '42', description_preview: {...suggestion, reference: 'javascript:alert(42)'}};
  const rendered = context.renderSuggestion(game);
  for (const label of ['原表主类', '动作/冒险', '候选主类', '策略/模拟', '置信度高',
    '简介「塔防游戏」', '长说明「tower defense」', '旁证', '商店类型', '游戏名称', '标签「回合制」',
    'href="https://store.steampowered.com/app/42/"', 'rel="noopener noreferrer"']) assert.ok(rendered.includes(label), label);
  assert.doesNotMatch(rendered, /javascript:|data-adopt|data-keep|<details[^>]* open/);
  assert.equal(context.renderSuggestion({}), '');
  const bad = '<img src=x onerror=alert(1)>';
  const hostile = context.renderSuggestion({appid: '42" onclick="alert(1)', description_preview: {
    ...suggestion, main_category: bad, candidate: bad, picker_primary: bad, hits: [{term: bad, category: bad}], support: ['tag:' + bad],
  }});
  assert.match(hostile, /&lt;img/);
  assert.doesNotMatch(hostile, /<img|href=|onclick=/);
  for (const id of ['0', '0001', '-2', '1.0', '4294967296', null]) assert.equal(context.validAppId(id), false);
});

test('description filters intersect, distinguish queue from all games and reset with old runs', async () => {
  const {context, el} = createPage();
  const games = ['high', 'medium', 'low'].map((confidence, i) => ({
    appid: String(i + 1), name: 'Game ' + i, developers: ['A'], description_preview: {...suggestion, confidence}
  }));
  games.push({appid: '4', name: 'Conflict', description_preview: {decision: 'conflict', hits: []}}, {appid: '5', name: 'Outside'});
  const run = {description_preview: {decisions: {suggest: 3, conflict: 1}, rule_version: 'description-v2',
    suggestion_confidence: {high: 1, medium: 1, low: 1}}};
  context.fetch = async () => ({ok: true, json: async () => ({games, run})});
  await context.loadLibrary();
  assert.equal(el('count').textContent, '5 款');
  assert.equal(el('suggestionFilters').hidden, false);
  assert.match(el('suggestionInfo').textContent, /3 条改类建议（高 1、中 1、低 1）.*只读浏览.*description-v2/);
  assert.doesNotMatch(el('list').innerHTML, /data-edit|data-adopt|data-keep/);
  el('suggestionStatus').value = 'queue';
  el('suggestionStatus').events.change();
  assert.equal(el('count').textContent, '4 款');
  assert.doesNotMatch(el('list').innerHTML, /Outside/);
  el('suggestionStatus').value = 'suggest';
  el('suggestionStatus').events.change();
  assert.equal(el('count').textContent, '3 款');
  for (const [index, confidence] of ['high', 'medium', 'low'].entries()) {
    el('suggestionConfidence').value = confidence;
    el('suggestionConfidence').events.change();
    assert.equal(el('count').textContent, '1 款');
    assert.ok(el('list').innerHTML.includes('Game ' + index));
    assert.match(el('list').innerHTML, /<details class="suggestion" open>/);
  }
  el('developers').value = 'unknown';
  context.filter();
  assert.equal(el('count').textContent, '0 款');
  el('suggestionStatus').value = 'conflict';
  el('suggestionStatus').events.change();
  assert.equal(el('suggestionConfidence').value, '');
  assert.equal(el('suggestionConfidence').disabled, true);
  assert.equal(el('count').textContent, '1 款');
  assert.match(el('list').innerHTML, /命中多个类别/);
  context.fetch = async () => ({ok: true, json: async () => ({games: [{appid: '1', name: 'Old'}], run: {}})});
  await context.loadLibrary();
  assert.equal(el('suggestionFilters').hidden, true);
  assert.equal(el('count').textContent, '1 款');
  assert.doesNotMatch(el('list').innerHTML, /玩法建议/);
  context.fetch = async () => ({ok: true, json: async () => ({games: [], run: {}})});
  await context.loadLibrary();
  assert.equal(el('count').textContent, '0 款');
  assert.equal(el('undoBar').hidden, true);
});

const tagSuggestion = {
  source: 'steam_appinfo', rule_version: 'tag-preview-v1', state: 'present', updated_at: 1700000000,
  decision: 'suggest', candidate: '射击', picker_primary: '射击 (FPS/TPS)', basis: 'tags', confidence: 'low',
  reason: '请核对标签是否代表核心玩法。', matches: [{rank: 5, tag_id: 1774, name: 'Shooter', category: '射击'}],
};

test('combined decisions control filters and drafts, while conflicts retain both sources for manual review', async () => {
  const {context, el} = createPage();
  const games = [
    {appid: '1', name: 'Conflict', description_preview: {...suggestion, reason: '描述依据示例', perspective: '俯视'},
      tag_preview: {...tagSuggestion, decision: 'conflict', candidate: null, picker_primary: null, confidence: 'none',
        basis: 'tags_and_description', reason: '标签与描述指向多个主类。'}},
    {appid: '2', name: 'Tags', category_explanation: {category: '动作/冒险'}, tag_preview: tagSuggestion},
    {appid: '3', name: 'Text', description_preview: suggestion, tag_preview: {...tagSuggestion, state: 'historical',
      basis: 'description', candidate: '策略', picker_primary: '策略/模拟', confidence: 'high', reason: '沿用描述判断。'}},
  ];
  const run = {editor: {revision: 'rev', categories: ['动作/冒险', '策略', '射击'], undo_appid: '1'},
    description_preview: {decisions: {suggest: 2}, suggestion_confidence: {high: 2}, rule_version: 'description-v3'},
    tag_preview: {rule_version: 'tag-preview-v1', source: 'steam_appinfo', read_at: 1700003600, scope: 3,
      advisory_only: true, states: {present: 2, historical: 1}, decisions: {conflict: 1, suggest: 2}}};
  const calls = [];
  context.fetch = async (url, init) => {
    if (url === '/api/library?library=0') return {ok: true, json: async () => ({games, run})};
    calls.push({url, body: JSON.parse(init.body)});
    return {ok: true, json: async () => ({before: {}, after: {}, preview: 'ok'})};
  };
  await context.loadLibrary();
  const select = (key, value) => { el(key).value = value; el(key).events.change(); };
  const click = (key, id) => el('list').events.click({target: {closest: () => ({dataset: {[key]: id}})}});
  assert.match(el('suggestionInfo').textContent, /2 条改类建议（高 1、中 0、低 1）.*前 5 位.*2023-11-14 23:13:20 UTC.*tag-preview-v1.*description-v3/);
  assert.match(el('suggestionInfo').textContent, /可用 2\/3/);
  assert.equal(el('suggestionStatus').options.find(o => o.value === 'conflict').label, '类别冲突（1）');
  select('suggestionStatus', 'conflict');
  assert.equal(el('count').textContent, '1 款');
  const result = el('list').innerHTML;
  for (const label of ['类别冲突', '标签与描述指向多个主类。', 'Steam 本地缓存（appinfo.vdf）',
    '2023-11-14 22:13:20 UTC', '第 5 位「Shooter」（ID 1774）→ 射击', '俯视', '描述依据示例',
    '简介「塔防游戏」→ 策略', 'data-edit="1"']) assert.ok(result.includes(label), label);
  assert.doesNotMatch(result, /建议改为|候选主类|data-adopt|data-keep/);
  assert.match(el('undoBar').innerHTML, /data-undo="1"/);
  click('adopt', '1');
  click('keep', '1');
  assert.ok(!el('reviewDialog').open);
  click('edit', '1');
  assert.equal(el('reviewCategory').value, '');
  el('reviewClose').events.click();
  select('suggestionStatus', 'suggest');
  select('suggestionConfidence', 'high');
  assert.equal(el('count').textContent, '1 款');
  assert.match(el('list').innerHTML, /建议改为策略.*仅描述.*仅供历史参考.*data-adopt="3"/s);
  select('suggestionConfidence', 'low');
  assert.equal(el('count').textContent, '1 款');
  assert.match(el('list').innerHTML, /建议改为射击.*置信度低.*data-adopt="2"/s);
  assert.doesNotMatch(el('list').innerHTML, /FPS|TPS/);
  click('keep', '2');
  assert.equal(el('reviewCategory').value, '动作/冒险');
  el('reviewClose').events.click();
  click('adopt', '2');
  assert.equal(el('reviewCategory').value, '射击');
  assert.equal(el('reviewReason').value, '');
  assert.equal(el('reviewApply').disabled, true);
  assert.equal(calls.length, 0);
  el('reviewReason').value = '核对核心玩法';
  await el('reviewForm').events.submit({preventDefault() {}});
  assert.deepEqual(calls, [{url: '/api/review/preview?library=0', body: {
    action: 'edit', revision: 'rev', appid: '2', rule: {main_category: '射击', reason: '核对核心玩法'},
  }}]);
  context.setupSuggestions(run.description_preview, {...run.tag_preview, states: {invalid: 3}});
  assert.match(el('suggestionInfo').textContent, /标签不可用，仅参考描述/);
});

test('tag evidence escapes text and never revives a deferred description suggestion', () => {
  const {context} = createPage();
  vm.runInContext("editor = {categories: ['动作/冒险', '策略', '射击']}", context);
  const bad = '<img src=x onerror=alert(1)>';
  for (const decision of ['unchanged', 'reviewed', 'no_signal', 'guarded', 'historical', 'unavailable']) {
    const game = {appid: '42', description_preview: suggestion, tag_preview: {...tagSuggestion, decision,
      reason: bad, updated_at: null, matches: [null, {rank: 1, name: bad, category: bad, tag_id: 1},
        {rank: 6, name: 'Outside', category: '射击', tag_id: 2}]}};
    const rendered = context.renderSuggestion(game);
    assert.match(rendered, /&lt;img.*更新时间 未知.*第 1 位「&lt;img.*→ &lt;img/s);
    assert.doesNotMatch(rendered, /<img|Outside|undefined|1970|建议改为|data-adopt|data-keep/);
    assert.ok(!context.matchesSuggestion(game, 'suggest', 'high'));
    assert.ok(context.matchesSuggestion(game, decision, ''));
  }
});

test('compact filter summary keeps hidden selections visible and library choice tracks the active generation', async () => {
  const {context, el} = createPage();
  vm.runInContext("choices = [{id:'0', name:'First', run_id:'prior'}, {id:'1', name:'Second', run_id:'other'}]", context);
  context.fetch = async () => ({ok: true, json: async () => ({games: [], run: {run_id: 'saved'}})});
  await context.loadLibrary();
  assert.deepEqual(Array.from(el('libraryChoice').options, o => o.label), ['First · saved', 'Second · other']);
  el('toggleFilters').events.click();
  assert.equal(el('toggleFilters').ariaExpanded, 'true');
  el('name').value = 'Game';
  el('name').events.input();
  el('toggleFilters').events.click();
  assert.equal(el('toggleFilters').ariaExpanded, 'false');
  assert.match(el('toggleFilters').textContent, /已选 1 项/);
  el('name').value = '';
  el('name').events.input();
  assert.doesNotMatch(el('toggleFilters').textContent, /已选/);
});

for (const action of ['adopt', 'keep']) {
  test(`${action} prefills a draft, requires a new reason and preview, then leaves undo outside the filter`, async () => {
    const {context, el} = createPage();
    const rule = {reason: '已核对厂商', developers: ['Example']};
    const game = {appid: '42', name: 'Example', review_rule: rule, description_preview: suggestion};
    const run = {editor: {revision: 'first', categories: ['动作/冒险', '策略']}, description_preview: {decisions: {suggest: 1}}};
    const calls = [];
    context.fetch = async (url, init) => {
      if (url === '/api/library?library=0') return {ok: true, json: async () => ({games: [game], run})};
      if (url === '/api/libraries') return {ok: true, json: async () => []};
      const body = JSON.parse(init.body);
      calls.push({url, body});
      if (url === '/api/review/apply?library=0') {
        run.editor = {...run.editor, revision: 'second', undo_appid: game.appid};
        run.run_id = 'rNEW';
        run.description_preview = {decisions: {}};
        delete game.description_preview;
        return {ok: true, json: async () => ({run_id: run.run_id, warnings: []})};
      }
      return {ok: true, json: async () => ({before: {}, after: {}, preview: 'verified', rule: body.rule})};
    };
    await context.loadLibrary();
    el('suggestionStatus').value = 'suggest';
    el('suggestionConfidence').value = 'high';
    context.filter();
    assert.match(el('list').innerHTML, /data-adopt="42"/);
    assert.match(el('list').innerHTML, /data-keep="42"/);
    const click = (area, key) => el(area).events.click({target: {closest: () => ({dataset: {[key]: '42'}})}});
    const submit = () => el('reviewForm').events.submit({preventDefault() {}});
    click('list', 'edit');
    assert.equal(el('reviewReason').value, rule.reason);
    el('reviewClose').events.click();
    click('list', action);
    const expected = action === 'adopt' ? suggestion.candidate : suggestion.main_category;
    assert.equal(el('reviewCategory').value, expected);
    assert.equal(el('reviewReason').value, '');
    assert.equal(el('reviewFields').open, true);
    assert.deepEqual(JSON.parse(el('reviewExtra').value), {developers: ['Example']});
    el('reviewReason').value = '  ';
    await submit();
    assert.equal(el('reviewApply').disabled, true);
    assert.equal(calls.length, 0);
    el('reviewReason').value = '已核对玩法与厂商';
    await submit();
    assert.equal(calls[0].url, '/api/review/preview?library=0');
    assert.deepEqual(calls[0].body.rule, {main_category: expected, reason: '已核对玩法与厂商', developers: ['Example']});
    assert.equal(el('reviewApply').disabled, false);
    el('reviewReason').value += '。';
    el('reviewForm').events.input();
    assert.equal(el('reviewApply').disabled, true);
    await submit();
    await el('reviewApply').events.click();
    assert.equal(calls[2].url, '/api/review/apply?library=0');
    assert.deepEqual(calls[2].body, {...calls[1].body, preview: 'verified'});
    assert.equal(el('reviewDialog').open, false);
    assert.match(el('reviewReceipt').textContent, /已保存校正结果.*运行 rNEW/);
    assert.equal(el('reviewReceipt').className, '');
    assert.equal(el('suggestionStatus').value, 'suggest');
    assert.equal(el('suggestionConfidence').value, 'high');
    assert.equal(el('count').textContent, '0 款');
    assert.equal(el('undoBar').hidden, false);
    assert.match(el('undoBar').innerHTML, /data-undo="42"/);
    click('undoBar', 'undo');
    assert.equal(el('reviewApply').disabled, true);
    await submit();
    assert.deepEqual(calls[3].body, {appid: '42', action: 'undo', revision: 'second'});
  });
}

for (const readback of [null, 'rOTHER', 'rNEW']) {
  test(`save receipt preserves the saved run and warnings across readback ${readback} only for the active library`, async () => {
    const {context, el} = createPage();
    const original = {run_id: 'rOLD', editor: {revision: 'old', undo_appid: '42', categories: ['策略']}};
    let applied = false;
    context.fetch = async url => {
      if (url === '/api/library?library=0') {
        if (applied && !readback) return {ok: false};
        const run = applied ? {run_id: readback} : original;
        return {ok: true, json: async () => ({games: [{appid: '42', name: 'Test'}], run})};
      }
      if (url === '/api/libraries') return {ok: true, json: async () => [{id: '0', name: 'A'}, {id: '1', name: 'B'}]};
      if (url === '/api/review/preview?library=0') return {ok: true, json: async () => ({before: {}, after: {}, preview: 'verified', rule: null})};
      assert.equal(url, '/api/review/apply?library=0');
      applied = true;
      return {ok: true, json: async () => ({run_id: 'rNEW', warnings: ['COMPAT_EXPORT_FAILED', '<other>']})};
    };
    await context.loadLibrary();
    el('undoBar').events.click({target: {closest: () => ({dataset: {undo: '42'}})}});
    await el('reviewForm').events.submit({preventDefault() {}});
    await el('reviewApply').events.click();
    assert.equal(el('reviewDialog').open, false);
    assert.equal(el('undoBar').hidden, true);
    const receipt = el('reviewReceipt');
    assert.equal(receipt.hidden, false);
    assert.equal(receipt.className, 'warning');
    assert.match(receipt.textContent, /已保存撤回结果.*运行 rNEW/);
    assert.match(receipt.textContent, /兼容副本写入失败.*COMPAT_EXPORT_FAILED/);
    assert.match(receipt.textContent, /保存告警：<other>/);
    assert.equal(receipt.innerHTML, undefined);
    if (!readback) {
      assert.match(receipt.textContent, /重新读取游戏库失败.*勿重复提交/);
      assert.equal(el('count').textContent, '0 款');
    } else if (readback === 'rOTHER') {
      assert.match(receipt.textContent, /回读的运行（rOTHER）.*不一致/);
      assert.match(el('run').textContent, /rOTHER/);
    } else {
      assert.doesNotMatch(receipt.textContent, /不一致|重新读取游戏库失败/);
    }
    context.location = {};
    el('libraryChoice').value = '1';
    el('libraryChoice').events.change();
    assert.equal(context.location.search, '?library=1');
    assert.equal(receipt.hidden, true);
    assert.equal(receipt.textContent, '');
  });
}

test('save receipt recognizes published warnings, deduplicates and preserves unrelated codes', () => {
  const {context, el} = createPage();
  const warning = 'COMPAT_EXPORT_FAILED：兼容副本写入失败，完整结果已保存在运行目录';
  const saved = {run_id: 'next', warnings: [warning, warning, 'COMPAT_EXPORT_FAILED', 'COMPAT_EXPORT_FAILED_OTHER']};
  context.showReceipt({action: 'edit', appid: '1'}, saved, saved);
  const receipt = el('reviewReceipt');
  assert.equal(receipt.className, 'warning');
  assert.equal(receipt.textContent.split('兼容副本写入失败').length, 2);
  assert.match(receipt.textContent, /运行目录（COMPAT_EXPORT_FAILED）。/);
  assert.match(receipt.textContent, /保存告警：COMPAT_EXPORT_FAILED_OTHER/);
  assert.ok(!receipt.textContent.includes(warning));
});

test('HTML text escaping handles punctuation, Unicode and nulls without creating DOM elements', () => {
  const {context} = createPage();
  context.document.createElement = () => assert.fail('per-field DOM allocation');
  assert.equal(context.escapeHtml('中文 & <x "y" \'z\'>'), '中文 &amp; &lt;x &quot;y&quot; &#39;z&#39;&gt;');
  assert.equal(context.escapeHtml('&lt;'), '&amp;lt;');
  assert.equal(context.escapeHtml(null), '');
  assert.equal(context.escapeHtml(0), '0');
});

test('name filtering coalesces typing and respects IME, Enter, immediate filters and failed reloads', async () => {
  const {context, el} = createPage();
  const pending = new Map();
  let timer = 0;
  context.setTimeout = (callback, delay) => {
    assert.ok(delay > 0 && delay <= 300);
    pending.set(++timer, callback);
    return timer;
  };
  context.clearTimeout = id => pending.delete(id);
  vm.runInContext("data = [{appid:'1', name:'Alpha'}, {appid:'2', name:'Alpine'}, {appid:'3', name:'中文'}]", context);
  context.filter();
  const input = el('name');
  for (const value of ['A', 'Al', 'Alp', 'Alph']) {
    input.value = value;
    input.events.input();
  }
  assert.equal(pending.size, 1);
  assert.equal(el('count').textContent, '3 款');
  pending.values().next().value();
  assert.equal(el('count').textContent, '1 款');
  assert.match(el('list').innerHTML, /Alpha/);
  input.value = 'Al';
  input.events.input();
  input.events.compositionstart();
  input.events.input({isComposing: true});
  assert.equal(pending.size, 0);
  input.value = '中文';
  input.events.compositionend();
  input.events.keydown({key: 'Enter'});
  assert.equal(pending.size, 0);
  assert.match(el('list').innerHTML, /中文/);
  input.value = 'Al';
  input.events.input();
  el('primary').events.change();
  assert.equal(el('count').textContent, '2 款');
  assert.equal(pending.size, 0);
  input.events.input();
  context.fetch = async () => ({ok: false});
  await context.loadLibrary();
  assert.equal(pending.size, 0);
  assert.match(el('list').textContent, /请检查采集结果/);
});

function sampleActivity(changes) {
  return {operation: 'browser_classification_edit', app_count: 2, saved_at:'2026-04-04T10:00:00Z',
    collected_at:'2025-03-03T10:00:00Z', failure:{stage:'family',error_code:'FAMILY_SOURCE_FAILED',finished_at:'2026-03-03T10:00:00Z'},
    sources:{family_library:{state:'complete',count:2},web_api:{state:'unavailable',count:null}},
    comparison:{state:'complete',previous_at:'2024-02-02T10:00:00Z',
      counts:{previous:2,current:2,retained:2},changes}};
}

test('activity separates local save, collection and failure, deduplicates and isolates review', () => {
  const {context, el} = createPage();
  const before = {app_type:'game',ownership:'shared',family_evidence:{owner_count:2,own:false}};
  const after = {app_type:'application',ownership:'account_license',license_evidence:{own:true,free_only:true}};
  const changes = [
    {name:'Alpha',appid:10,events:['shared_to_account','license_sources_changed','app_type_changed'],before,after},
    {name:'Beta',appid:11,events:['ownership_unknown'],before:{app_type:'game'},after:{app_type:'game'}}
  ];
  context.renderActivity({membership:'accessible_snapshot',status:'degraded'},sampleActivity(changes));
  assert.match(el('scope').textContent,/家庭库.*不完整/);
  assert.match(el('sourceStates').innerHTML,/完整 · 2 条/);
  assert.doesNotMatch(el('sourceStates').innerHTML,/不可用 · 0 条/);
  assert.match(el('latest').innerHTML,/2025.*本地校正.*2026/s);
  assert.match(el('failedAttempt').textContent,/读取家庭库失败/);
  assert.match(el('comparison').innerHTML,/总数未变.*变化\s+1 项/s);
  context.openTimeline('changed');
  assert.match(el('events').innerHTML,/Alpha.*仅共享.*本账号许可.*仅免费/s);
  assert.doesNotMatch(el('events').innerHTML,/Beta/);
  context.openTimeline('review');
  assert.match(el('events').innerHTML,/Beta/);
  assert.doesNotMatch(el('events').innerHTML,/Alpha/);
  context.openTimeline('evidence');
  assert.match(el('eventCount').textContent,/1 \/ 1/);
  el('kindFilter').value='game';
  el('kindFilter').events.change();
  assert.match(el('eventCount').textContent,/0 \/ 0/);
});

test('absent games are inert and escaped, searched across all batches and filtered separately', () => {
  const {context,el} = createPage();
  const rows = Array.from({length:32}, (_,i)=>({name:'<img src=x>&'+i,appid:9100+i,events:['absent'],
    before:{app_type:'game'},after:null}));
  const activity=sampleActivity(rows);
  activity.comparison.counts={previous:32,current:0,retained:0};
  context.renderActivity({},activity);
  context.openTimeline('absent');
  assert.match(el('eventCount').textContent,/30 \/ 32/);
  assert.doesNotMatch(el('events').innerHTML,/<img|steam:|data-edit|9131/);
  assert.match(el('events').innerHTML,/&lt;img src=x&gt;&amp;.*未出现/s);
  el('moreEvents').events.click();
  assert.match(el('events').innerHTML,/9131/);
  assert.equal(el('moreEvents').hidden,true);
  el('changeSearch').value='9131';
  el('changeSearch').events.input();
  assert.match(el('eventCount').textContent,/1 \/ 1/);
  context.closeTimeline();
  assert.equal(el('timeline').hidden,true);
});

test('unavailable history is not a zero change result and never keeps previous controls or notices',()=>{
  const {context,el}=createPage();
  context.renderActivity({},sampleActivity([]));
  assert.ok(el('metrics').innerHTML);
  context.renderActivity({}, {operation:'classification_rebuild',app_count:2,
    comparison:{state:'unavailable',counts:null,reason:'scope_changed',changes:[]}});
  assert.match(el('comparison').textContent,/范围不同/);
  assert.match(el('latest').innerHTML,/无法确认.*重新分类/s);
  assert.equal(el('metrics').innerHTML,'');
  assert.equal(el('failedAttempt').hidden,true);
  assert.equal(el('sourceInfo').hidden,true);
  context.renderActivity({},null);
  assert.equal(el('activity').hidden,true);
});

test('late responses and failed reloads cannot restore stale history',async()=>{
  const {context,el}=createPage();
  let finish;
  context.fetch=()=>new Promise(resolve=>{finish=resolve;});
  const stale=context.loadLibrary();
  const response=(id,activity)=>({ok:true,json:async()=>({games:[],run:{run_id:id,status:'ok'},activity})});
  context.fetch=async()=>response('current',null);
  await context.loadLibrary();
  finish(response('old',sampleActivity([])));
  await stale;
  assert.match(el('run').textContent,/current/);
  assert.equal(el('activity').hidden,true);
  context.fetch=async()=>response('with-history',sampleActivity([]));
  await context.loadLibrary();
  assert.equal(el('failedAttempt').hidden,false);
  context.fetch=async()=>({ok:false});
  await context.loadLibrary();
  assert.equal(el('activity').hidden,true);
  assert.equal(el('failedAttempt').textContent,'');
});

test('personal license distinguishes a shared copy, no shared copy and unavailable evidence', () => {
  const {context}=createPage();
  const display = (own, shared) => context.renderObservation('上次采集', {
    app_type:'game', ownership:own?'account_license':'shared',license_evidence:{own,shared}
  });
  assert.match(display(true,true),/也有共享/);
  assert.match(display(true,false),/未见共享/);
  for (const unknown of [null, undefined]) {
    assert.match(display(true,unknown),/共享情况未知/);
    assert.doesNotMatch(display(true,unknown),/未见共享/);
  }
  assert.doesNotMatch(display(false,true),/未见共享|也有共享|共享情况未知|共享标记未记录/);
  assert.match(display(false,null),/仅共享.*共享标记未记录/);
});

test('coverage notes, degraded source and failure guidance belong only to the active library', () => {
  const {context,el}=createPage();
  const activity=sampleActivity([]);
  activity.sources.licenses = {state:'unavailable',count:null};
  activity.failure_hint = '按原范围重试。';
  activity.comparison.evidence_notes = ['本次有 3 项少了许可清单证据。','仅凭来源增减无法判断许可是否转移。'];
  context.renderActivity({status:'degraded'},activity);
  assert.equal(el('sourceNotice').hidden,false);
  assert.match(el('sourceNotice').textContent,/许可清单/);
  assert.match(el('failedAttempt').textContent,/家庭库失败.*按原范围重试/);
  assert.equal(el('evidenceContext').textContent,activity.comparison.evidence_notes.join(''));
  context.renderActivity({}, {sources:{licenses:{state:'complete',count:0}},
    comparison:{state:'unavailable',reason:'history_unverified'}});
  for (const id of ['sourceNotice','evidenceContext','failedAttempt']) {
    assert.equal(el(id).hidden,true);
    assert.equal(el(id).textContent,'');
  }
  context.renderActivity({}, {...activity, collected_at:null, failure:null,
    comparison:{state:'unavailable',reason:'unverified_collection'}});
  assert.equal(el('sourceNotice').hidden,true);
  assert.equal(el('failedAttempt').hidden,true);
  assert.equal(el('evidenceContext').hidden,true);
});

test('missing optional health script cannot break game browsing',async()=>{
  const {context,el}=createPage(scripts.slice(-1));
  context.fetch=async()=>({ok:true,json:async()=>({games:[],run:{run_id:'current'},activity:sampleActivity([])})});
  await context.loadLibrary();
  assert.equal(el('healthOpen').hidden,true);
  assert.match(el('run').textContent,/current/);
  assert.equal(el('activity').hidden,false);
});

// The picker boots with only the current library. Expensive views are opened explicitly.
function healthFixture() {
  const page = createPage();
  const {context,el} = page;
  const runs = {run_id:'a'.repeat(32),status:'ok',membership:'accessible_snapshot'};
  const app = {name:'<img src=x>',appid:'33'};
  const requests = [];
  const clock = {minutes:0,source:'web_api',observed_at:'2026-05-10T02:00:00Z'};
  const sample = {collected_at:'2026-05-11T03:00:00Z',library_apps:4,status:'ok',alerts:['playtime_lost'],
    sources:{client_last_played_times:'complete',web_api:'complete'},
    playtime:{known_zero:1,known_nonzero:2,unknown:1,inconsistent:0,conflicts:1,historical:0},
    playtime_changes:{unknown_to_known:1,known_to_unknown:1},matched_failures_after:null,
    pics:{wait_ms:0,missing_appinfo:null},app_playtime:{state:'unknown'}};
  const report = {state:'available',reason:'limit_reached',membership:runs.membership,sample_count:1,
    utc_dates:1,published:{ok:1,degraded:0},samples:[sample],diagnostics:{state:'partial',matched:null},
    last_known_playtime:clock,latest_recovery_at:sample.collected_at};
  const log = {state:'scanned',days:7,counts:{ok:1,degraded:1,failed:1,unfinished:0},
    samples:[{outcome:'failed',stage:'membership',error_code:'<script>',scope:'client_snapshot'}],
    by_scope:{client_snapshot:{eligible:3,current:2,current_rate:2/3},
      candidate_sources:{eligible:0,current:0,current_rate:null}}};
  const api = vm.runInContext('health',context);
  api.bind(runs,[app]);
  context.fetch=async(url,opts)=>{
    requests.push(url);
    assert.equal(opts.cache,'no-store');
    return {ok:true,json:async()=>url.includes('view=attempts')?log:report};
  };
  return {...page, api, requests, report, log, app, runs, body:()=>el('healthBody').innerHTML};
}

test('health is opt-in, follows the selected run and keeps partial diagnostics unknown',async()=>{
  const {api,requests,report,body,el,runs}=healthFixture();
  assert.equal(requests.length,0);
  assert.equal(el('health').hidden,true);
  await el('healthOpen').events.click();
  assert.equal(requests[0],'/api/health?library=0&run_id='+runs.run_id+'&view=history&limit=10');
  assert.match(body(),/75%.*3 \/ 4/);
  assert.match(body(),/零分钟 1/);
  assert.match(body(),/冲突 1/);
  assert.match(body(),/关联失败次数未知/);
  assert.doesNotMatch(body(),/恢复正常发布/);
  assert.match(el('healthStatus').textContent,/所选上限/);
  report.state='truncated';
  report.diagnostics={state:'scanned',matched:1};
  el('healthLimit').value='20';
  await el('healthLimit').events.change();
  assert.match(requests.at(-1),/limit=20$/);
  assert.match(el('healthStatus').textContent,/无法继续核验/);
  assert.match(body(),/恢复正常发布/);
  for (const run of [null,{...runs,membership:'candidate_union'},{...runs,status:'legacy_unverified'}]){
    api.bind(run,[]);
    assert.equal(el('healthOpen').hidden,true);
    assert.equal(body(),'');
    await api.open();
  }
  assert.equal(requests.length,2);
});

test('a game drilldown labels historical zero without backfilling, HTML or unrelated library alerts',async()=>{
  const {api,report,body,el,requests}=healthFixture();
  await api.open('33');
  assert.match(requests.at(-1),/appid=33$/);
  assert.match(body(),/&lt;img src=x&gt;.*本次时长.*未知.*上次已核验的个人时长 · 0 分钟.*Web API.*没有填入/s);
  assert.doesNotMatch(body(),/<img|时长变为未知/);
  report.samples[0].app_playtime={state:'historical',minutes:null};
  await el('healthUpdate').events.click();
  assert.match(body(),/仅历史记录/);
  assert.doesNotMatch(body(),/上次已核验|null 分钟/);
  await el('healthAttempts').events.click();
  assert.doesNotMatch(requests.at(-1),/appid=|limit=/);
});

test('attempt windows, partial totals and unfinished attempts cannot invent a publication rate',async()=>{
  const {api,log,body,el,requests}=healthFixture();
  await api.open();
  await el('healthAttempts').events.click();
  assert.match(body(),/2 \/ 3 · 66\.7%/);
  assert.match(el('healthStatus').textContent,/多个账号/);
  assert.doesNotMatch(body(),/<script>/);
  assert.match(body(),/&lt;script&gt;/);
  el('healthDays').value='30';
  const scope = log.by_scope.client_snapshot;
  for (const [n,shown] of [[4095,'&gt;99.9%'],[1,'&lt;0.1%'],[0,'0%'],[4096,'100%']]) {
    Object.assign(scope,{current:n,eligible:4096,current_rate:n/4096});
    await el('healthUpdate').events.click();
    assert.ok(body().includes(n+' / 4096 · '+shown));
  }
  log.counts.unfinished=1;
  await el('healthDays').events.change();
  assert.match(requests.at(-1),/view=attempts&days=30$/);
  assert.match(body(),/未确认结束/);
  assert.doesNotMatch(body(),/%/);
  log.counts.unfinished=0;
  log.state='partial';log.invalid=1;
  await el('healthUpdate').events.click();
  assert.match(body(),/记录异常/);
  assert.doesNotMatch(body(),/%/);
  for(const state of ['missing','limit_exceeded','unavailable']){
    log.state=state;
    await el('healthUpdate').events.click();
    assert.doesNotMatch(body(),/正式库发布率|%|有效日志/);
  }
});

test('candidate target controls where data landed, not whether the attempt is eligible',async()=>{
  const {api,log,body,el}=healthFixture();
  await api.open();
  const sample = log.samples[0] = {outcome:'candidate',target:'candidates',stage:'publish',scope:null};
  await el('healthAttempts').events.click();
  assert.match(body(),/独立候选 · 保存结果 · 候选库另存/);
  Object.assign(sample,{scope:'client_snapshot',target:'requested_candidates'});
  await el('healthUpdate').events.click();
  assert.match(body(),/仅客户端 · 保存结果 · 退回候选库 · 写入指定位置/);
});

test('rapid changes reuse one scan slot and a late result cannot repopulate a closed or rebound view',async()=>{
  const {api,context,el,body,requests,report,runs}=healthFixture();
  const normal=context.fetch;
  let finish;
  context.fetch=()=>new Promise(resolve=>{finish=()=>resolve({ok:true,json:async()=>report});});
  const first=api.open();
  context.fetch=normal;
  const superseded=el('healthAttempts').events.click();
  el('healthLimit').value='5';
  const latest=el('healthLimit').events.change();
  assert.equal(requests.length,0);
  finish();
  await Promise.all([first,superseded,latest]);
  assert.equal(requests.length,1);
  assert.match(requests[0],/limit=5$/);
  for (const close of [()=>api.close(),()=>api.bind({...runs,run_id:'b'.repeat(32)},[])]){
    context.fetch=()=>new Promise(resolve=>{finish=()=>resolve({ok:true,json:async()=>report});});
    const slow=api.open();
    close();
    finish();
    await slow;
    assert.equal(body(),'');
    assert.equal(el('health').hidden,true);
  }
});

test('health query errors clear the previous view and never print server error text',async()=>{
  const {api,context,body,el}=healthFixture();
  await api.open();
  assert.ok(body());
  for (const [status,pattern] of [[409,/刷新页面/],[429,/稍后再试/],[503,/暂时无法/]]) {
    context.fetch=async()=>({ok:false,status,json:async()=>({error:'PRIVATE'})});
    await el('healthUpdate').events.click();
    assert.equal(body(),'');
    assert.match(el('healthStatus').textContent,pattern);
    assert.doesNotMatch(el('healthStatus').textContent,/PRIVATE/);
  }
});
