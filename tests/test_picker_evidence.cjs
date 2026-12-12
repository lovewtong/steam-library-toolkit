const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const html = fs.readFileSync(path.join(__dirname, '../src/steam_library_toolkit/resources/web/steam_picker.html'), 'utf8');
const elements = new Map();
const document = {
  getElementById(id) {
    if (!elements.has(id)) elements.set(id, {value: '', addEventListener() {}});
    return elements.get(id);
  },
  createElement() {
    return {textContent: '', get innerHTML() {
      return String(this.textContent).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;');
    }};
  },
};
const context = vm.createContext({document, fetch: () => new Promise(() => {})});
vm.runInContext(html.match(/<script>([\s\S]*?)<\/script>/)[1], context);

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
