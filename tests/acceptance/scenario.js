const {chromium, expect} = require('@playwright/test');
const {execFileSync} = require('node:child_process');
const {createHash} = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const work = name => path.join(process.env.E_WORK, name);
const read = name => JSON.parse(fs.readFileSync(work(name), 'utf8'));
const save = (name, value) => fs.writeFileSync(work(name), JSON.stringify(value));
const token = email => fs.readFileSync(work(createHash('sha256').update(email).digest('hex')), 'utf8');
const password = 'Acceptance-only-456!';
const session = '/api/v1/session/';
const orgs = '/api/v1/organizations/';
const restored = process.env.E_PHASE === 'restore';
const baseURL = process.env.E_URL;
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
let browser;

async function api(page, url, method='GET', data, status=200, multipart) {
  const headers = {};
  if (method !== 'GET') headers['X-CSRFToken'] = (await api(page, session)).csrf;
  const response = await page.request.fetch(url, {method, headers, data, multipart});
  expect(response.status(), method+' '+url).toBe(status);
  if (status !== 204) return response.json();
}

async function login(name, enroll=false) {
  const page = await browser.newPage({baseURL});
  page.setDefaultTimeout(7500);
  const email = name+'@example.org';
  const result = await api(page, session+'login/', 'POST', {email, password, enroll});
  if (result.step === 'authenticated') {
    expect(enroll).toBe(false);
    return page;
  }
  if (!restored) {
    expect(result.step).toBe('email');
    const setup = await api(page, session+'setup/', 'POST', {token:token(email)});
    save(name+'.json', {secret:setup.secret});
  }
  const {secret, step} = read(name+'.json');
  while ((restored && Math.floor(Date.now()/30000) <= step) || Date.now()%30000 > 28800) await delay(500);
  const code = execFileSync(process.env.E_PYTHON,
    ['-c','import sys,pyotp; print(pyotp.TOTP(sys.stdin.read()).now())'],
    {input:secret,encoding:'utf8'}).trim();
  expect((await api(page, session+'verify/', 'POST', {code})).step).toBe('authenticated');
  if (!restored) save(name+'.json', {secret, step:Math.floor(Date.now()/30000)});
  return page;
}

async function provision() {
  const ids = read('ids.json');
  const operator = await login('operator', true);
  const create = async name => (await api(operator, orgs, 'POST',
    {name, administrator_id:ids[name]}, 201)).id;
  const org = await create('admin');
  const other = await create('other');
  const root = orgs+org+'/';
  const admin = await login('admin', true);
  const team = (await api(admin, root+'teams/', 'POST', {name:'Оптика'}, 201)).id;
  const teams = root+'teams/'+team+'/';
  await api(admin, root+'modules/tasks/', 'PUT', {enabled:true}, 204);
  const record = await api(admin, root+'objects/', 'POST', {kind:'core.team', team, local_id:team});
  const object = root+'objects/'+record.ref.object_id+'/';
  for (const [name, permissions] of Object.entries({
    lead:{'teams.manage':true}, worker:{'files.read':true,'files.upload':true}, reviewer:{'files.read':true}
  })) {
    const email = name+'@example.org';
    await api(admin, root+'invitations/', 'POST', {email}, 202);
    const guest = await browser.newPage({baseURL});
    await api(guest, '/api/v1/invitations/accept/', 'POST', {token:token(email),password}, 204);
    await guest.close();
    const member = (await api(admin, root+'members/?q='+encodeURIComponent(email))).results[0].id;
    await api(admin, teams+'members/'+member+'/', 'PUT', undefined, 204);
    const rules = {'teams.read':true,...permissions};
    const role = (await api(admin, root+'roles/', 'POST', {name,team,rules}, 201)).id;
    await api(admin, root+'roles/'+role+'/members/'+member+'/', 'PUT', undefined, 204);
  }
  const lead = await login('lead', true);
  await lead.goto('/w/'+org+'/tasks/');
  await lead.getByText('Создать задачу').click();
  await lead.getByLabel('Название задачи').fill('Сверить образцы');
  await lead.getByLabel('Ожидаемый результат').fill('Таблица измерений');
  await lead.getByLabel('worker@example.org').check();
  await lead.getByRole('button',{name:'Поставить задачу'}).click();
  await lead.getByLabel('Проверяющий').selectOption({label:'reviewer@example.org'});
  await lead.getByRole('button',{name:'Назначить проверяющего'}).click();
  await expect(lead.getByText('Проверяющий — reviewer@example.org')).toBeVisible();
  const task = new URL(lead.url()).searchParams.get('task');
  const card = '/w/'+org+'/tasks/?task='+task;
  const worker = await login('worker');
  const files = teams+'files/';
  const file = (await api(worker, files, 'POST', undefined, 202,
    {file:{name:'result.txt',mimeType:'text/plain',buffer:Buffer.from('sample result')}})).id;
  await expect.poll(async()=> (await worker.request.get(files+file+'/')).status(), {timeout:15000}).toBe(200);
  await worker.goto(card);
  await worker.getByRole('combobox').selectOption({index:1});
  await worker.getByLabel('Описание результата').fill('Измерения сведены в таблицу');
  await worker.getByRole('button',{name:'Сдать ревизию № 1'}).click();
  await expect(worker.locator('article')).toContainText('Измерения сведены в таблицу');
  const reviewer = await login('reviewer', true);
  await reviewer.goto(card);
  await reviewer.getByLabel('Проверка ревизии').selectOption('yes');
  await reviewer.getByLabel('Пояснение').fill('Сверены все образцы');
  await reviewer.getByRole('button',{name:'Сохранить проверку'}).click();
  await reviewer.getByText('Принять задачу').click();
  await reviewer.getByRole('button',{name:'Подтвердить приёмку'}).click();
  await expect(reviewer.getByText('Задача принята · ревизия № 1')).toBeVisible();
  const detail = root+'tasks/'+task+'/';
  const review = (await api(reviewer, detail+'reviews/')).results[0].id;
  await api(reviewer, detail+'acceptance/', 'POST', {review,revision:1}, 409);
  save('case.json',{root, other, task, card, detail, object, file, download:files+file+'/'});
  return {admin,lead,worker};
}

async function main() {
  browser = await chromium.launch({channel:process.env.E2E_CHANNEL || (process.platform==='win32'?'chrome':undefined)});
  const {admin,lead,worker} = restored ?
    {admin:await login('admin'),lead:await login('lead'),worker:await login('worker')} : await provision();
  const {root,other,task,card,detail,object,file,download} = read('case.json');
  const outsider = await login('other', true);
  expect((await api(outsider,orgs)).results.map(o=>o.id)).toEqual([other]);
  const audit = root+'audit/?action=tasks.accepted';
  const period = new URLSearchParams({start:new Date(Date.now()-86400000).toISOString(),end:new Date().toISOString()});
  const metric = root+'metrics/accepted_count/?'+period;
  await api(admin,object);
  for (const url of [detail,object,download,audit,metric,card,detail+'revisions/'])
    expect((await outsider.request.get(url)).status(),url).toBe(404);
  async function check() {
    const list = await api(lead, root+'tasks/');
    expect(list.count).toBe(1);
    expect(list.results[0]).toMatchObject({id:task,accepted:true,revision:1});
    const revisions = await api(worker,detail+'revisions/');
    expect(revisions.count).toBe(1);
    expect(revisions.results[0]).toMatchObject({number:1,evidence:file,
      sha256:createHash('sha256').update('sample result').digest('hex')});
    const journal = await api(admin,audit);
    expect(journal.count).toBe(1);
    expect(journal.results[0]).toMatchObject({target:task,related:revisions.results[0].id});
    expect(await api(lead,metric)).toMatchObject({value:1,sources:[{object_id:task,revision:1}]});
    expect(await (await worker.request.get(download)).text()).toBe('sample result');
    await worker.goto(card);
    await expect(worker.getByText('Задача принята · ревизия № 1')).toBeVisible();
  }
  await check();
  if (!restored) {
    await api(admin, root+'modules/tasks/', 'PUT', {enabled:false}, 204);
    for (const url of [detail,metric,card]) expect((await lead.request.get(url)).status(),url).toBe(404);
    await api(admin, root+'modules/tasks/', 'PUT', {enabled:true}, 204);
    await check();
  }
}
main().catch(error=>{console.error(error);process.exitCode=1;}).finally(()=>browser?.close());
