const {test, expect} = require('@playwright/test');

async function login(page, name){
  await page.goto('/');
  await page.locator('[autocomplete=username]').fill(name+'@example.org');
  await page.locator('[autocomplete=current-password]').fill('Browser-only-123!');
  await page.getByRole('button',{name:'Войти'}).click();
  if(name === 'irina' || name === 'oleg'){
    await page.locator('[name=code]').fill((name === 'irina'?'c':'d').repeat(32));
    await page.getByRole('button',{name:'Подтвердить'}).click();
  }
  await expect(page.locator('h1')).toHaveText('Обзор');
}

test('Постановка задачи и доступ двух исполнителей', async({page,browser,baseURL})=>{
  await login(page,'irina');
  await page.getByRole('link',{name:'Задачи',exact:true}).click();
  await page.getByText('Создать задачу').click();
  await page.getByLabel('Название задачи').fill('Сверить результаты расчёта');
  await page.getByLabel('Ожидаемый результат').fill('Таблица отклонений по каждому образцу');
  for(const name of ['pavel','alex']) await page.getByLabel(name+'@example.org').check();
  await page.getByRole('button',{name:'Поставить задачу'}).click();
  await expect(page.locator('.task .row')).toHaveCount(2);
  const url = page.url();
  await page.getByLabel('Проверяющий').selectOption({label:'oleg@example.org'});
  await page.getByRole('button',{name:'Назначить проверяющего'}).click();
  await expect(page.getByText('Проверяющий — oleg@example.org')).toBeVisible();
  for(const name of ['alex','pavel','reader']){
    const actor = await browser.newPage({baseURL,viewport:{width:360,height:800}});
    await login(actor,name);
    if(name === 'reader'){
      await expect(actor.locator('nav')).not.toContainText('Задачи');
      expect((await actor.request.get(url)).status()).toBe(404);
    }else{
      const menu = actor.getByRole('button',{name:'Меню',exact:true});
      await expect(menu).toHaveAttribute('aria-expanded','false');
      await menu.click();
      await actor.getByRole('link',{name:'Задачи',exact:true}).click();
      await expect(actor.getByText('Создать задачу')).toHaveCount(0);
      await actor.getByText('Сверить результаты расчёта').click();
      await expect(actor.locator('.task')).toContainText('Таблица отклонений по каждому образцу');
      if(name === 'alex'){
        await actor.getByRole('combobox').selectOption({index:1});
        await actor.getByLabel('Описание результата').fill('Измерения сведены в таблицу');
        await actor.getByRole('button',{name:'Сдать ревизию № 1'}).click();
      }
      await expect(actor.locator('article')).toContainText('Измерения сведены в таблицу');
      const evidence = await actor.getByText('Скачать доказательство').getAttribute('href');
      expect(await (await actor.request.get(evidence)).text()).toBe('sample result');
      expect(await actor.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
    }
    await actor.close();
  }
  await page.reload();
  await expect(page.locator('article')).toContainText('Ревизия № 1');
  await expect(page.getByText('Скачать доказательство')).toHaveCount(0);
  const reviewer = await browser.newPage({baseURL});
  await login(reviewer,'oleg');
  await reviewer.goto(url);
  await expect(reviewer.getByText('Принять задачу')).toHaveCount(0);
  await reviewer.getByLabel('Проверка ревизии').selectOption('yes');
  await reviewer.getByLabel('Пояснение').fill('Сверены все образцы');
  await reviewer.getByRole('button',{name:'Сохранить проверку'}).click();
  await reviewer.getByText('Принять задачу').click();
  await reviewer.getByRole('button',{name:'Подтвердить приёмку'}).click();
  await expect(reviewer.getByText('Задача принята · ревизия № 1')).toBeVisible();
  await reviewer.getByText('К списку задач',{exact:false}).click();
  await expect(reviewer.getByText(/Принято с начала месяца/)).toHaveCount(0);
  await page.getByText('К списку задач',{exact:false}).click();
  await expect(page.getByText(/Принято с начала месяца/)).toContainText('· 1');
  await reviewer.close();
});
