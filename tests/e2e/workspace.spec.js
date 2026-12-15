const {test, expect} = require('@playwright/test');
const button = (page,name) => page.getByRole('button',{name,exact:true});
const errors = [];
test.beforeEach(({page})=>{
  errors.length=0;
  page.on('pageerror', e=>errors.push(e.message));
  page.on('console', m=>{if(m.type()==='error' && !m.text().includes('404'))errors.push(m.text());});
});
test.afterEach(()=>expect(errors).toEqual([]));

async function login(page, admin=false){
  await page.goto('/');
  await page.locator('[autocomplete=username]').fill((admin?'admin':'reader')+'@example.org');
  await page.locator('[autocomplete=current-password]').fill('Browser-only-123!');
  await button(page,'Войти').click();
  if(admin){
    await page.locator('[name=code]').fill('b'.repeat(32));
    await button(page,'Подтвердить').click();
  }
  await expect(page.locator('h1')).toHaveText('Обзор');
}
async function fit(page,width){
  await page.setViewportSize({width,height:width>900?940:844});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
}
test('Права администратора, темы и размеры панели',async({page})=>{
  await login(page,true);
  await expect(page.locator('nav a')).toHaveCount(9);
  await page.screenshot({path:'test-results/light.png'});
  await button(page,'Тёмная тема').click();
  await page.reload();
  await expect(button(page,'Тёмная тема')).toHaveAttribute('aria-pressed','true');
  await page.screenshot({path:'test-results/dark.png'});
  await page.locator('#resize').press('ArrowRight');
  await expect(page.locator('aside')).toHaveCSS('width','268px');
  await button(page,'Меню').click();
  await expect(page.locator('aside')).toHaveCSS('width','78px');
  await button(page,'Меню').click();
  await button(page,'Светлая тема').click();
  for(const w of [1101,1024,801,768,390,320]) await fit(page,w);
  await fit(page,390);
  await page.screenshot({path:'test-results/mobile.png',fullPage:true});
  await fit(page,1440);
  for (const link of await page.locator('nav a').all()){
    const name=await link.getAttribute('aria-label');
    await link.click();
    await expect(page.locator('h1')).toHaveText(name);
  }
  await page.locator('nav a').first().click();
  await button(page,'Создать команду').click();
  await page.getByLabel('Название команды').fill('Новая команда');
  await button(page,'Создать').click();
  await expect(page.locator('main')).toContainText('Новая команда');
});
test('Область роли, поиск и смена контекста',async({page})=>{
  await login(page);
  const base=page.url().replace('overview/','');
  await expect(page.locator('nav a')).toHaveText(['Обзор','Команды','Реестр объектов','Файлы','Справочник']);
  await expect(page.locator('main')).not.toContainText('Аэродинамика');
  for(const key of ['audit','members','roles','modules']){
    expect((await page.request.get(base+key+'/')).status()).toBe(404);
  }
  await page.keyboard.press('Control+k');
  const input=page.locator('#palette input');
  await expect(input).toBeFocused();
  await input.fill('Аэро');
  await expect(page.locator('#results')).toHaveText('Ничего не найдено');
  await input.fill('СИСТЕМНЫЙ');
  await expect(page.locator('#results')).toContainText('Системный анализ');
  await input.press('ArrowDown');
  await page.keyboard.press('Enter');
  await expect(page.locator('h1')).toHaveText('Системный анализ');
  const query=new URL(page.url()).search;
  await button(page,'Сменить организацию').click();
  await page.getByRole('link',{name:'Центр оптики'}).click();
  await expect(page.locator('nav a')).toHaveCount(1);
  await expect(page.locator('main')).not.toContainText('Системный анализ');
  await expect(page).toHaveURL(/overview\/$/);
  const other=page.url().replace('overview/','');
  expect((await page.request.get(other+'teams/'+query)).status()).toBe(404);
  expect(await (await page.request.get(other+'search/?q=анализ')).text()).not.toContain('Системный анализ');
});
test('Мобильная навигация и возврат фокуса',async({page})=>{
  await fit(page,320);
  await login(page);
  await expect(page.locator('nav')).toBeHidden();
  await button(page,'Меню').click();
  await expect(page.locator('nav')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(button(page,'Меню')).toBeFocused();
  await button(page,'Меню').click();
  await page.locator('nav a',{hasText:'Справочник'}).click();
  await expect(page.locator('main')).toContainText('Анализ систем');
  await fit(page,320);
});
