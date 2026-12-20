const assert = require('node:assert/strict');
const { randomUUID } = require('node:crypto');
const { chromium, request } = require('playwright');

const baseURL = process.env.APP_URL || 'http://127.0.0.1';
const password = process.env.DEMO_PASSWORD || 'Gongdan-Demo-2026';

async function signIn(page, account) {
  await page.goto('/login');
  await page.getByLabel('账号', { exact: true }).fill(account);
  await page.getByLabel('密码', { exact: true }).fill(password);
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await page.getByRole('heading', { name: '工作台', exact: true }).waitFor();
}

async function apiSession(identifier) {
  const connection = await request.newContext({ baseURL });
  const result = await connection.post('/api/v1/auth/login', { data: { identifier, password } });
  assert.equal(result.status(), 200);
  const { data } = await result.json();
  await connection.dispose();
  return request.newContext({ baseURL, extraHTTPHeaders: { Authorization: 'Bearer ' + data.access } });
}

async function workflow(browser) {
  const desk = await browser.newPage({ baseURL });
  const engineer = await browser.newPage({ baseURL });
  const errors = [];
  for (const page of [desk, engineer]) {
    page.setDefaultTimeout(12000);
    page.on('pageerror', error => errors.push(error.message));
  }

  const title = 'DinD 浏览器验收 ' + randomUUID().slice(0, 8);
  await signIn(desk, 'desk@gongdan.test');
  await desk.getByRole('heading', { name: '近 7 天工单走势' }).waitFor();
  await desk.getByRole('button', { name: '新建工单', exact: true }).click();
  await desk.getByLabel('店铺编号及故障描述').fill(title);
  await desk.getByLabel('描述', { exact: true }).fill('测试从建单到完成的角色切换。');
  await desk.getByText('请选择故障大分类', { exact: true }).click();
  await desk.getByRole('option', { name: '网络故障' }).click();
  await desk.getByRole('button', { name: '提交工单' }).click();
  await desk.getByRole('heading', { name: title }).waitFor();
  const detailPath = new URL(desk.url()).pathname;

  await desk.getByLabel('添加回复').fill('这条内部回复仅员工可见。');
  await desk.getByText('私密回复', { exact: true }).click();
  await desk.getByRole('button', { name: '回复', exact: true }).click();
  await desk.getByText('这条内部回复仅员工可见。', { exact: true }).waitFor();
  await desk.getByRole('button', { name: '指派', exact: true }).click();
  await desk.getByRole('combobox', { name: '处理人' }).click();
  await desk.getByRole('option', { name: '陈明 · 工程师' }).click();
  await desk.getByRole('button', { name: '确认指派' }).click();
  await desk.locator('.detail-meta').getByText('已分配', { exact: true }).waitFor();

  await signIn(engineer, 'engineer');
  await engineer.goto('/tickets?view=assigned_to_me');
  await engineer.getByRole('link', { name: title, exact: true }).click();
  await engineer.getByRole('button', { name: '接单', exact: true }).click();
  await engineer.locator('.detail-meta').getByText('进行中', { exact: true }).waitFor();
  await engineer.getByRole('button', { name: '暂停', exact: true }).click();
  await engineer.getByLabel('暂停原因（选填）').fill('等待门店确认');
  await engineer.getByRole('button', { name: '确认暂停' }).click();
  await engineer.locator('.detail-meta').getByText('暂停', { exact: true }).waitFor();
  await engineer.getByRole('button', { name: '恢复', exact: true }).click();
  await engineer.locator('.detail-meta').getByText('进行中', { exact: true }).waitFor();
  await engineer.getByRole('button', { name: '处理完毕', exact: true }).click();
  await engineer.getByLabel('解决方案', { exact: true }).fill('恢复网络连接并经门店确认。');
  await engineer.getByRole('button', { name: '确认处理完毕' }).click();
  await engineer.locator('.detail-meta').getByText('已完毕', { exact: true }).waitFor();
  await engineer.getByRole('tab', { name: '流转日志' }).click();
  for (const action of ['创建工单', '指派', '接单', '暂停', '恢复', '处理完毕']) {
    await engineer.locator('.timeline').getByText(action, { exact: true }).waitFor();
  }
  assert.deepEqual(errors, []);

  const store = await apiSession('SH-001');
  const other = await apiSession('desk-b');
  const ticket = await store.get('/api/v1' + detailPath);
  assert.equal(ticket.status(), 200);
  const { data } = await ticket.json();
  assert.equal(data.status, 'finished');
  assert.equal(data.activities.some(row => row.private), false);
  assert.deepEqual(data.available_actions, []);
  assert.equal((await other.get('/api/v1' + detailPath)).status(), 404);
  const { data: scoped } = await (await other.get('/api/v1/tickets')).json();
  assert.ok(scoped.results.every(row => row.store.zone === 'B'));
  await store.dispose();
  await other.dispose();
  await desk.close();
  await engineer.close();
}

async function concurrency() {
  const desk = await apiSession('desk');
  const engineer = await apiSession('engineer');
  const { data: { stores } } = await (await desk.get('/api/v1/options')).json();
  const options = {
    data: { title: 'DinD 并发验收 ' + randomUUID().slice(0, 8), category: 'hardware', store: stores[0].id },
    headers: { 'Idempotency-Key': randomUUID() },
  };
  const creates = await Promise.all([
    desk.post('/api/v1/tickets', options),
    desk.post('/api/v1/tickets', options),
  ]);
  assert.deepEqual(creates.map(result => result.status()).sort(), [200, 201]);
  const created = await Promise.all(creates.map(result => result.json()));
  assert.equal(created[0].data.number, created[1].data.number);
  const url = '/api/v1/tickets/' + created[0].data.number;
  const accepts = await Promise.all([desk.post(url + '/actions/accept'), engineer.post(url + '/actions/accept')]);
  assert.deepEqual(accepts.map(result => result.status()).sort(), [200, 409]);
  const winner = accepts[0].status() === 200 ? desk : engineer;
  const finished = await winner.post(url + '/actions/finish', { data: { solution: '并发操作验收完成。' } });
  assert.equal(finished.status(), 200);
  await desk.dispose();
  await engineer.dispose();
}

(async () => {
  const browser = await chromium.launch();
  try {
    await workflow(browser);
    console.log('PASS browser workflow, audit history, private replies, and data scope');
    await concurrency();
    console.log('PASS MySQL idempotent creation and concurrent acceptance');
  } finally {
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
