# REST API v1 · локальная поставка 0.14.0

Карта API — GET /api/v1/. Формальная спецификация [OpenAPI 3.0.3](openapi.yaml) описывает 67 операций на 54 путях. Авторизованный клиент получает её также по GET /api/v1/schema/ с Accept application/json. Корневой индекс и начальный обмен сессией доступны без входа. Управление выдачами и обычные защищённые ресурсы требуют серверную сессию. Для /api/v1/agent/ нужен отдельный Bearer. См. [делегирование](mcp.md). Прежние /auth/, /files/, /audit/ и /health/ сохранены.

## Подключение

Установить зависимости и запустить сервер по [README](../README.md). При работе в браузере с того же origin можно войти на странице /auth/ и проверить API из консоли. Пример только читает доступные организации и команды.

~~~javascript
const root = "/api/v1/";
const session = await fetch(root + "session/").then(r => r.json());
if (session.authenticated) {
  const page = await fetch(root + "organizations/?limit=10").then(r => r.json());
  for (const org of page.results) {
    const url = root + "organizations/" + org.id + "/teams/?limit=25";
    console.log(org.name, await fetch(url).then(r => r.json()));
  }
}
~~~

Для входа непосредственно через JSON хранить cookie между запросами. Везде ниже пути указаны относительно /api/v1/.

1. GET session/ выдаёт csrf, authenticated и user_id. Для POST, PUT, DELETE отправлять X-CSRFToken с текущим значением csrf. Проверка обязательна и для входа. Для JSON указывать Content-Type application/json.
2. POST session/login/ принимает email, password и необязательный логический enroll. При step=email ввести высланный token через POST session/setup/. При step=confirm сохранить secret в приложении и отправить шестизначный code через POST session/verify/. При step=factor сразу использовать verify/ с TOTP или резервным кодом. Вводить код строкой, сохраняя начальные нули.
3. Только step=authenticated означает завершение входа. Если ответ содержит backup_codes, сохранить их в защищённом месте. Повторить GET session/ после ротации CSRF. Для административных команд требуется свежая 2FA за 15 минут. При истечении выполнить выход и войти заново.
4. GET sessions/ показывает свои сессии. DELETE sessions/{session_id}/ завершает одну сессию, POST session/logout/ завершает текущую. UUID в списке не является значением cookie. POST session/codes/ заменяет коды после проверки пароля и свежего второго фактора.
5. POST password/reset/ и password/confirm/ используются для восстановления. POST invitations/accept/ принимает одноразовый token, для нового пользователя также password. Для действующего аккаунта требуется вход под приглашённым адресом. Локальные письма находятся в private/mail/. Подробнее в [инструкции входа](auth.md).

Пример создания команды в консоли того же сайта, когда известен orgId и имеются разрешения:

~~~javascript
async function createTeam(orgId, name) {
  const { csrf } = await fetch("/api/v1/session/").then(r => r.json());
  const response = await fetch("/api/v1/organizations/" + orgId + "/teams/", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
    body: JSON.stringify({ name })
  });
  return { status: response.status, result: await response.json() };
}
~~~

## Область и фильтры

GET organizations/ выдаёт собственные рабочие пространства. POST organizations/ доступен оператору с соответствующим правом и 2FA и принимает name, administrator_id. Остальные маршруты таблицы имеют префикс organizations/{org}/. Для каждого запроса членство проверяется заново. Идентификаторы субъекта и организации не подменяются полями тела.

| Ресурс | Использование |
|---|---|
| teams/, teams/{team}/ | Поиск q по имени, создание и чтение видимой команды |
| members/, teams/{team}/members/ | Поиск q по email после ограничения области. Для операций использовать UUID членства |
| invitations/, members/{member}/ | Приглашение по почте и отзыв членства |
| teams/{team}/members/{member}/ | PUT добавляет, DELETE снимает участника |
| roles/, roles/{role}/ | Поиск q по имени. Создание, полная замена правил и имени, удаление |
| roles/{role}/members/{member}/ | PUT выдаёт, DELETE отзывает роль |
| modules/, modules/{key}/, module-history/ | Отбор enabled=true или false, PUT с логическим enabled, история |
| objects/, objects/{obj}/ | Регистрация, чтение, фильтры kind и team |
| objects/{obj}/links/, links/{edge}/ | Отбор kind, добавление и удаление связи |
| objects/{obj}/archive/, objects/{obj}/restore/, teams/{team}/archive/ | POST с ожидаемой revision, просмотр архива команды |
| agent-grants/, agent-grants/{grant_id}/, agent-grants/{grant_id}/scopes/{scope}/ | [Выдача и отзыв временного доступа](mcp.md) |
| sources/tasks.acceptances/, metrics/accepted_count/ | [Источник, проекция, курсоры и число принятых задач за период](metrics.md) |
| tasks/{task}/reviewer/, reviews/, acceptance/ | [Назначение проверяющего, заключения и окончательная приёмка](tasks.md) |
| tasks/{task}/revisions/ | [Сдача и история ревизий](tasks.md) с контролем base_revision и прав на файл |
| tasks/, tasks/{task}/ | [Постановка задачи](tasks.md), список с поиском q по названию и чтение доступной карточки |
| directory/, directory/{team}/, directory/export/ | Поиск q по имени, запись описания, выгрузка JSON только доступных команд |
| audit/ | Фильтры correlation и action, требуется audit.read и свежая 2FA |
| teams/{team}/files/, teams/{team}/files/{file_id}/ | Поиск q по имени, POST multipart/form-data с одним полем file, скачивание после проверки |

Постраничный ответ содержит count, next, previous и results. Параметры limit от 1 до 100 (по умолчанию 25) и offset от 0 до 2147483648. next и previous — относительные пути с фильтрами или null. Списки фильтруются по правам до подсчёта и среза. Неизвестные и повторяющиеся параметры выборки отклоняются. q означает поиск подстроки. Для SQLite регистр не-ASCII символов может влиять на совпадение. Страницы не фиксируют единый снимок между запросами. Выгрузка directory/export/ возвращает полный массив JSON без пагинации, доступна только при включённом расширении.

Файлы проходят [карантин](audit-storage.md). После ответа 202 нужен [воркер](jobs.md). Выдача файла возвращает application/octet-stream с Content-Disposition attachment. Для записи сессий, организаций, ролей и файлов произвольные поля запросов не допускаются. Секреты не помещать в URL.

## Ответы и ошибки

Все ответы v1 получают Cache-Control с no-store и X-Request-ID. Этот серверный UUID передаётся в аудит и outbox для записанных действий. Успешная запись может вернуть 204 с пустым телом. Пример ошибки валидации:

~~~json
{
  "error": {
    "code": "invalid_input",
    "message": "Проверьте параметры запроса.",
    "fields": {"limit": ["max_value"]},
    "request_id": "aab1a9c5-67f5-4311-81a2-913989fa7632"
  }
}
~~~

Клиенту следует ориентироваться на HTTP-статус и code. Поле fields содержит доступные коды ошибок полей и может быть пустым.

| HTTP | Причина |
|---|---|
| 400 | Ошибочный JSON, фильтр или данные |
| 401 | Нет подтверждённой сессии |
| 403 | Ошибка CSRF либо отказ в публичной процедуре входа |
| 404 | Ресурс отсутствует, закрыт, недоступен по текущим правам или версия не поддерживается |
| 405, 406, 415 | Метод или формат не поддерживается |
| 409 | Конфликт уникальности, stale_revision, cycle или invalid_module_graph |
| 413 | Превышен размер тела HTTP-запроса |
| 429 | Исчерпан лимит операции с учётной записью |
| 500, 503 | Внутренняя ошибка или временная недоступность |

## Проверка и обновление

Версия определяется пространством имён URL в DRF. Несовместимые изменения требуют отдельной версии и параллельной проверки клиентов. Спецификация генерируется drf-spectacular из тех же сериализаторов и маршрутов. При изменении контракта обновить снимок и проверить diff.

~~~powershell
$p = ".venv\Scripts\python.exe"
& $p manage.py spectacular --api-version v1 --validate --fail-on-warn --file docs/openapi.yaml
& $p -m pytest tests/test_rest.py tests/test_rest_live.py -q
~~~

Проверяется валидация схемы и её совпадение с файлом без данных организаций. В тесте live_server клиент с cookie и CSRF работает через loopback на отдельной тестовой БД. Миграций этапа 09 нет. Для возврата остановить сервер, вернуть код и окружение версии 0.7.0. Записанные операции продолжают существовать в общей БД. Не откатывать пользовательские данные из-за смены версии шлюза.

Для пилота остаются проверка HTTPS и proxy, нагрузочные испытания, проверка серверной СУБД и независимый аудит. В версии v1 используются сессии Django. Токены внешних агентов, сторонний OAuth и MCP относятся к последующим этапам.
