const assert = require('node:assert/strict');
const { randomUUID } = require('node:crypto');
const { readFile } = require('node:fs/promises');
const path = require('node:path');
const { chromium, request } = require('playwright');

const baseURL = process.env.APP_URL || 'http://127.0.0.1';
const password = process.env.DEMO_PASSWORD || 'Gongdan-Demo-2026';
const unique = randomUUID().slice(0, 8);
const roots = path.join(__dirname, 'fixtures');

async function data(result, code = 200) {
  const raw = await result.text();
  assert.equal(result.status(), code, result.url() + '\n' + raw.slice(0, 700));
  return JSON.parse(raw).data;
}

async function login(identifier) {
  const ctx = await request.newContext({ baseURL });
  const token = await data(await ctx.post('/api/v1/auth/login', { data: { identifier, password } }));
  await ctx.dispose();
  return request.newContext({ baseURL, extraHTTPHeaders: { Authorization: 'Bearer ' + token.access } });
}

function multipart(name, buffer, type = 'application/octet-stream') {
  return { file: { name, mimeType: type, buffer } };
}

async function mail(desk) {
  const files = [
    '01-utf8-new.eml', '02-reply.eml', '03-recall.eml', '04-unresolved.eml',
    '05-df-followup.eml', '06-gbk-base64.eml', '07-undeclared-body.eml',
  ];
  const results = [];
  for (const filename of files) {
    const payload = (await readFile(path.join(roots, 'mail', filename))).toString('ascii')
      .replaceAll('@sample.test>', '+' + unique + '@sample.test>')
      .replaceAll('820001', '82' + parseInt(unique.slice(0, 6), 16));
    const kwargs = { multipart: multipart(filename, Buffer.from(payload, 'ascii'), 'message/rfc822') };
    results.push(await data(await desk.post('/api/v1/pending-tickets', kwargs), 201));
    if (filename === files[0]) {
      const duplicate = await data(await desk.post('/api/v1/pending-tickets', kwargs));
      assert.equal(duplicate.duplicate, true);
    }
  }
  const [first, reply, recall, manual, ref, gbk, undeclared] = results;
  assert.equal(first.status, 'created');
  assert.equal(first.ticket, reply.ticket);
  assert.equal(first.ticket, recall.ticket);
  assert.equal(first.ticket, ref.ticket);
  assert.equal(gbk.subject, 'SH-001 设备断电');
  assert.equal(gbk.charset.used, 'gb18030');
  const decoded = await data(await desk.get('/api/v1/pending-tickets/' + undeclared.id));
  assert.equal(decoded.body, '上海门店网络异常。');
  assert.equal(manual.status, 'pending');
  const raw = await desk.get('/api/v1/pending-tickets/' + manual.id + '/raw');
  assert.equal(raw.status(), 200);
  assert.match(raw.headers()['content-disposition'], /attachment/);
  const detail = await data(await desk.get('/api/v1/tickets/' + first.ticket));
  assert.ok(detail.activities.some(row => row.action === 'mail_reply'));
  assert.ok(detail.activities.some(row => row.action === 'mail_recall'));
  const attachment = detail.files.find(file => file.name === 'sample-pos-log.txt');
  assert.ok(attachment);
  const downloaded = await desk.get('/api/v1/tickets/' + first.ticket + '/attachments/' + attachment.id);
  assert.equal(downloaded.status(), 200);
  assert.match(await downloaded.text(), /Fictional POS log/);
  console.log('PASS synthetic email encoding, deduplication, threads, DF reference, recall and review queue');
  return manual;
}

async function assetFlows(desk, engineer, warehouse, other, store, options) {
  const device = (await data(await desk.get('/api/v1/device-models')))[0];
  const make = async (prefix, state, installed = false) => data(await warehouse.post('/api/v1/assets', {
    data: { name: prefix + ' ' + unique, sn: prefix + '-' + unique, model: device.id, status: state,
      store: installed ? store.id : undefined, customer_group: installed ? undefined : options.groups[0].group_id,
      zone: installed ? undefined : 'A', enabled_on: installed ? '2026-01-10' : null },
  }), 201);
  const old = await make('QA-OLD', 'in_store', true);
  const checked = await make('QA-NEW', 'in_stock');
  const spare = await make('QA-SPARE', 'spare');
  const records = async (asset, kind) => (await data(await warehouse.get('/api/v1/stock-records?size=100'))).results
    .find(row => row.asset_code === asset.code && row.kind === kind && row.status === 'pending');
  for (const each of [checked, spare]) {
    const received = await records(each, 'in');
    assert.ok(received);
    await data(await warehouse.post('/api/v1/stock-records/' + received.id + '/audit', { data: { approved: true } }));
  }
  assert.equal((await other.get('/api/v1/assets/' + checked.code)).status(), 404);
  const catalog = options.services.find(value => value.code === 'ma-replacement').id;
  const issued = await data(await desk.post('/api/v1/tickets', { data: {
    title: 'QA MA ' + unique, store: store.id, category: 'hardware', service: catalog,
    replacement_needed: true, reported_asset: old.id,
  } }), 201);
  assert.ok(issued.due_at);
  const url = '/api/v1/tickets/' + issued.number;
  const choices = await data(await desk.get(url + '/available-actions'));
  const target = choices.assignees.find(person => person.role === '工程师');
  await data(await desk.post(url + '/actions/assign', { data: { assignee: target.id } }));

  const first = await data(await engineer.post(url + '/device/checkout', { data: { key: spare.sn } }));
  assert.equal(first.status, 'active');
  assert.equal((await data(await warehouse.get('/api/v1/assets/' + spare.code))).status, 'pending_arrival');
  await data(await warehouse.post('/api/v1/stock-records/' + first.device.checkout + '/audit', {
    data: { approved: false, note: '测试拒绝后恢复库存' },
  }));
  const rolled = await data(await warehouse.get('/api/v1/assets/' + spare.code));
  assert.equal(rolled.status, 'spare');
  assert.equal(rolled.occupied, null);

  const second = await data(await engineer.post(url + '/device/checkout', { data: { key: checked.sn } }));
  await data(await engineer.patch(url, { data: { departed_at: new Date().toISOString(), arrived_at: new Date().toISOString() } }));
  assert.equal((await engineer.post(url + '/actions/finish', { data: { solution: '未登记' } })).status(), 400);
  await data(await engineer.post(url + '/device/replace', { data: { old_key: old.sn, new_key: checked.sn } }));
  const inbound = await data(await engineer.post(url + '/device/checkin', { data: { condition: '测试坏件' } }));
  assert.ok(inbound.device.checkin);
  const pixel = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a6xsAAAAASUVORK5CYII=', 'base64');
  for (const kind of ['sn', 'position', 'fault_before', 'fault_after']) {
    await data(await engineer.post(url + '/attachments', { multipart: { ...multipart(kind + '.png', pixel, 'image/png'), kind } }), 201);
  }
  const finished = await data(await engineer.post(url + '/actions/finish', { data: { solution: '完成合成设备更换' } }));
  assert.equal(finished.status, 'finished');
  assert.equal((await data(await warehouse.get('/api/v1/assets/' + checked.code))).status, 'in_store');
  assert.equal((await data(await warehouse.get('/api/v1/assets/' + old.code))).status, 'to_repair');
  for (const record of [second.device.checkout, inbound.device.checkin]) {
    const audit = await data(await warehouse.post('/api/v1/stock-records/' + record + '/audit', { data: { approved: true } }));
    assert.equal(audit.status, 'approved');
  }
  const repair = await data(await warehouse.post('/api/v1/repairs/' + old.code, { data: { action: 'start' } }), 201);
  assert.ok(repair.id);
  const firstRepair = await records(old, 'repair_out');
  await data(await warehouse.post('/api/v1/stock-records/' + firstRepair.id + '/audit', { data: { approved: false, note: '驳回维修借出测试' } }));
  assert.equal((await data(await warehouse.get('/api/v1/assets/' + old.code))).status, 'to_repair');
  await data(await warehouse.post('/api/v1/repairs/' + old.code, { data: { action: 'start' } }), 201);
  const repairOut = await records(old, 'repair_out');
  await data(await warehouse.post('/api/v1/stock-records/' + repairOut.id + '/audit', { data: { approved: true } }));
  await data(await warehouse.post('/api/v1/repairs/' + old.code, { data: { action: 'return', result: 'fixed' } }), 201);
  assert.equal((await data(await warehouse.get('/api/v1/assets/' + old.code))).status, 'in_stock');
  const returned = await records(old, 'repair_in');
  await data(await warehouse.post('/api/v1/stock-records/' + returned.id + '/audit', { data: { approved: false, note: '驳回维修返回测试' } }));
  assert.equal((await data(await warehouse.get('/api/v1/assets/' + old.code))).status, 'repairing');
  await data(await warehouse.post('/api/v1/repairs/' + old.code, { data: { action: 'return', result: 'fixed' } }), 201);
  const returnedAgain = await records(old, 'repair_in');
  await data(await warehouse.post('/api/v1/stock-records/' + returnedAgain.id + '/audit', { data: { approved: true } }));
  await data(await desk.post('/api/v1/open-close-records', { data: { kind: 'open', store: store.id, planned_on: '2026-01-15' } }), 201);
  assert.ok((await data(await desk.get('/api/v1/open-close-records'))).results.length);
  console.log('PASS asset registration, scope, stock rejection, MA finish guard, replacement/photos/return, independent audit, repair and open/close records');
}

async function accountChange(admin) {
  const identifier = 'qa-' + unique + '@sample.test';
  const team = (await data(await admin.get('/api/v1/config/skill-groups'))).results.find(group => group.name.includes('A 区'));
  assert.ok(team);
  await data(await admin.post('/api/v1/config/users', { data: {
    username: 'qa-' + unique, email: identifier, first_name: 'QA', role: 'desk', zone: 'A', skill_groups: [team.id], password,
  } }), 201);
  const connected = await login(identifier);
  const newPassword = 'Changed-' + randomUUID();
  await data(await connected.post('/api/v1/auth/change-password', { data: { current: password, password: newPassword } }));
  assert.equal((await connected.get('/api/v1/me')).status(), 401);
  await connected.dispose();
  const client = await request.newContext({ baseURL });
  await data(await client.post('/api/v1/auth/login', { data: { identifier, password: newPassword } }));
  await data(await client.post('/api/v1/auth/forgot-password', { data: { email: identifier } }));
  await client.dispose();
  console.log('PASS account provisioning, password change, token revocation and recovery request');
}

async function history(admin, desk) {
  const excelName = 'bulk-tickets.xlsx';
  const excel = await readFile(path.join(roots, 'legacy', excelName));
  const preview = await data(await desk.post('/api/v1/tickets/batch/preview', { multipart: multipart(excelName, excel) }), 201);
  assert.equal(preview.counts.ok, 2, JSON.stringify(preview));
  const bulk = await data(await desk.post('/api/v1/tickets/batch/' + preview.id + '/commit'));
  assert.equal(bulk.counts.imported, 2);

  const name = 'tickets-2026-01.csv';
  const original = (await readFile(path.join(roots, 'legacy', name), 'utf8')).replace(/260100([1-4])/g, (_, digit) => 'QA-' + unique + '-' + digit);
  const csv = Buffer.from(original);

  async function prepare(period) {
    const batch = await data(await admin.post('/api/v1/import/batches', { data: { kind: 'ticket', period, start_on: '2026-01-15' } }), 201);
    const root = '/api/v1/import/batches/' + batch.id;
    await data(await admin.post(root + '/files', { multipart: multipart(name, csv) }));
    return [root, await data(await admin.post(root + '/validate'))];
  }
  const [root, validated] = await prepare('month');
  assert.equal(validated.counts.ok, 3, JSON.stringify(validated));
  assert.equal(validated.counts.error, 1);
  await data(await admin.post(root + '/commit'));
  let report;
  for (let attempt = 0; attempt < 30; attempt += 1) {
    report = await data(await admin.get(root + '/report'));
    if (report.status === 'done') break;
    await new Promise(resolve => setTimeout(resolve, 350));
  }
  assert.equal(report.status, 'done', JSON.stringify(report));
  assert.equal(report.counts.imported, 3, JSON.stringify(report));
  const duplicate = (await prepare('day'))[1];
  assert.equal(duplicate.counts.skipped, 3);
  async function importFixture(filepath, kind, transform) {
    const filename = path.basename(filepath);
    const contents = Buffer.from(transform(await readFile(path.join(roots, 'legacy', filename), 'utf8')));
    const batch = await data(await admin.post('/api/v1/import/batches', { data: { kind, period: 'month', start_on: '2026-01-15' } }), 201);
    const prefix = '/api/v1/import/batches/' + batch.id;
    await data(await admin.post(prefix + '/files', { multipart: multipart(filename, contents) }));
    const validated = await data(await admin.post(prefix + '/validate'));
    assert.ok(validated.counts.ok > 0, JSON.stringify(validated));
    await data(await admin.post(prefix + '/commit'));
    for (let attempt = 0; attempt < 30; attempt += 1) {
      const result = await data(await admin.get(prefix + '/report'));
      if (result.status === 'done') return [prefix, result];
      await new Promise(resolve => setTimeout(resolve, 300));
    }
    throw new Error('Historical ' + kind + ' import did not complete');
  }
  const [assetsRoot, assetReport] = await importFixture('assets.json', 'asset', raw => raw
    .replaceAll('LEGACY-SH-', 'LEGACY-' + unique + '-').replaceAll('LEGACY-SN-', 'LEGACY-SN-' + unique + '-'));
  assert.equal(assetReport.counts.imported, 3);
  assert.ok(assetReport.rows.some(row => row.message.includes('待核对')));
  const [stockRoot, stockReport] = await importFixture('stock-2026-01.csv', 'stock', raw => raw
    .replace('LEGACY-STOCK-001', 'LEGACY-STOCK-' + unique)
    .replace('LEGACY-SH-101', 'LEGACY-' + unique + '-101').replace('2601001', 'QA-' + unique + '-1'));
  assert.equal(stockReport.counts.imported, 1);
  const [repairRoot, repairReport] = await importFixture('repairs-2026-01.csv', 'repair', raw => raw
    .replace('LEGACY-REPAIR-001', 'LEGACY-REPAIR-' + unique)
    .replace('LEGACY-SH-101', 'LEGACY-' + unique + '-101'));
  assert.equal(repairReport.counts.imported, 1);
  for (const [prefix, count] of [[repairRoot, 1], [stockRoot, 1], [assetsRoot, 3]]) {
    const rollback = await data(await admin.post(prefix + '/rollback'));
    assert.equal(rollback.counts.rolled_back, count, JSON.stringify(rollback));
  }
  const rolled = await data(await admin.post(root + '/rollback'));
  assert.equal(rolled.counts.rolled_back, 3);
  const reportExcel = await desk.get('/api/v1/reports/tickets?export=xlsx');
  assert.equal(reportExcel.status(), 200);
  assert.match(reportExcel.headers()['content-type'], /spreadsheetml/);
  const preferences = await data(await desk.get('/api/v1/prefs/tickets'));
  const nameForView = 'QA ' + unique;
  await data(await desk.put('/api/v1/prefs/tickets', { data: {
    views: [...preferences.views, { name: nameForView, values: { priority: 'P2' } }], columns: preferences.columns,
  } }));
  assert.ok((await data(await desk.get('/api/v1/prefs/tickets'))).views.some(view => view.name === nameForView));
  await data(await desk.put('/api/v1/prefs/tickets', { data: preferences }));
  console.log('PASS Excel bulk creation, historical tickets/assets/stock/repair import, duplicate skip, rollback, views and reports');
}

async function pages(manual) {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ baseURL });
    const errors = [];
    page.setDefaultTimeout(10000);
    page.on('pageerror', error => errors.push(error.message));
    await page.goto('/login');
    await page.getByLabel('账号', { exact: true }).fill('desk');
    await page.getByLabel('密码', { exact: true }).fill(password);
    await page.getByRole('button', { name: '登录', exact: true }).click();
    await page.getByRole('heading', { name: '工作台', exact: true }).waitFor();
    await page.goto('/tickets/pending');
    await page.getByRole('heading', { name: '待人工建单' }).waitFor();
    await page.getByRole('button', { name: manual.subject, exact: true }).first().click();
    await page.getByRole('button', { name: '补全建单' }).click();
    await page.getByRole('link', { name: /查看工单/ }).waitFor();
    for (const [url, title] of [['/assets', '资产管理'], ['/customers', '客户 / 门店'], ['/reports', '工单报表'], ['/tickets/batch', '批量建单'], ['/notifications', '通知']]) {
      await page.goto(url);
      await page.getByRole('heading', { name: title, exact: true }).waitFor();
    }
    assert.deepEqual(errors, []);
    console.log('PASS browser navigation and manual email conversion');
  } finally { await browser.close(); }
}

(async () => {
  const [desk, engineer, warehouse, admin, other] = await Promise.all(['desk','engineer','warehouse','admin','desk-b'].map(login));
  try {
    const options = await data(await desk.get('/api/v1/options'));
    const store = options.stores[0];
    const manual = await mail(desk);
    await assetFlows(desk, engineer, warehouse, other, store, options);
    await history(admin, desk);
    await pages(manual);
    await accountChange(admin);
  } finally {
    await Promise.all([desk, engineer, warehouse, admin, other].map(ctx => ctx.dispose()));
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
