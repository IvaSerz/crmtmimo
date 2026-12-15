# 0.16.0 · 15 декабря 2026

Этап E. Добавлены [протокол для владельца](docs/acceptance.md), tests/acceptance, config/acceptance.py, requirements-postgres.txt и шаг CI. В миграциях подключён адаптер core/guards_v1.py для защитных триггеров PostgreSQL. Исправлены блокировки при принятии приглашения и возврате задания в очередь, обработка уникальности в REST и тест запрета замены записи аудита.

Windows и Python 3.11. На SQLite прошли 122 теста и 4 сценария Playwright. На PostgreSQL 16.10 прошли 65 профильных тестов и сквозной сценарий с восстановлением. Django check, pip check и проверка миграций прошли. Linux CI, хостинг и нагрузка не проверены. Откат к коду и зависимостям 0.15.0 без миграции SQLite. Кластер E временный. Приёмка владельцем отдельно.

# 0.15.0 · 15 декабря 2026

Этап R проверен локально. Добавлены recovery/{__init__,__main__,archive,checks}.py, tests/test_recovery.py, deploy/backup.cron.example и [руководство](docs/recovery.md) с протоколом учения, командами, ключами и возвратом в работу. Изменены scripts/init_local.py, config/settings.py, .gitignore, README, ROADMAP, SECURITY, CHANGELOG и docs/{data,audit-storage}.md. Зависимости и схема не изменились.

Windows и SQLite. Все 122 теста pytest прошли в каждом окружении Python 3.10 и 3.11. Django check, проверка миграций и pip check прошли. Создан и проверен локальный зашифрованный снимок. В отдельном учении с двумя организациями восстановлены файлы, права, решения, цепочки аудита и очередь, повторно проверены изоляция и accepted_count. Возраст снимка в момент сбоя 0,459 с, потеряна одна контрольная запись. Восстановление с функциональными проверками заняло 1,500 с. Это не гарантированные показатели эксплуатации. Внешний перенос, расписание, Linux CI и серверная СУБД не проверялись. Далее E — сквозная приёмка на целевой СУБД.

# 0.14.0 · 15 декабря 2026

Этап M проверен локально. Добавлены delegations/ с миграцией 0001, gateways/mcp/stdio.py, gateways/rest/agents.py, requirements-mcp.txt, tests/mcp_stdio.py и [руководство](docs/mcp.md) с подключением, ограничениями, запуском, обновлением и откатом. Изменены config/settings.py, modules/tasks/services.py, gateways/rest/urls.py, tests/{test_tasks,test_migrations}.py, .github/workflows/check.yml, README, ROADMAP, SECURITY, CHANGELOG и docs/{api.md,openapi.yaml,hosting.md}.

На Windows с SQLite прошёл 121 тест pytest на каждом из Python 3.10 и 3.11. В отдельном окружении 3.11 клиент и сервер mcp 1.30.0 согласовали протокол 2025-11-25 через stdio. Проверены ограничения инструментов, две организации, тайм-аут, повторное чтение, отзыв отдельного разрешения и полной выдачи. Устранена блокировка временной БД в тестовом потоке. Пройдены Django check, проверка схемы OpenAPI и зависимостей, миграция и откат на копии. Локальная БД обновлена после резервного копирования. GitHub Actions, удалённая авторизация MCP, Streamable HTTP и реальный тариф Timeweb не проверены. Далее R — резервное копирование и восстановление.

# 0.13.0 · 15 декабря 2026

Этап 12b реализован и проверен локально. Добавлены modules/tasks/metrics.py, gateways/rest/metrics.py и [руководство](docs/metrics.md) с контрактами, запуском, обновлением и откатом. Изменены config/settings.py, modules/tasks/{manifest,services}.py, gateways/rest/urls.py, frontend/tasks.py, frontend/templates/workspace.html, tests/test_tasks.py, tests/e2e/tasks.spec.js, docs/{api.md,openapi.yaml}, README, ROADMAP и CHANGELOG.

Windows и SQLite. Все 119 тестов pytest прошли в каждом окружении Python 3.10 и 3.11. Проверены права, две организации, отключение модуля, повторная доставка через очередь, границы периода, проекция, курсоры и отзыв членства. В браузерном тесте устранена неоднозначность выбора кнопки меню. Все четыре сценария Playwright прошли в Chrome. Проверены OpenAPI, Django, pip и отсутствие новых миграций. Linux CI, серверная СУБД, другие браузеры и нагрузочный профиль не проверялись. Далее этап M — ограниченное чтение через MCP в отдельном окружении.

# 0.12.0 · 15 декабря 2026

Этап 12a реализован и проверен локально. [Права, приёмка, запуск, обновление и возврат](docs/tasks.md). В modules/tasks добавлены reviews.py и миграции 0005–0006, обновлены manifest.py, models.py, services.py и revisions.py. Изменены config/settings.py, gateways/rest/{tasks,urls}.py, frontend/{tasks,views}.py, frontend/templates/{task,rows}.html. Добавлены frontend/templates/reviews.html и tests/test_acceptance_race.py. Обновлены tests/test_tasks.py, tests/e2e/{server.py,tasks.spec.js}, docs/{tasks.md,api.md,openapi.yaml}, README, ROADMAP и CHANGELOG.

Windows и SQLite. Все 116 тестов pytest прошли в каждом окружении Python 3.10 и 3.11. Четыре сценария Playwright прошли в Chrome. Два параллельных обращения к сервису через независимые соединения дали одну приёмку и один конфликт. Проверены цепочка аудита, единственность события, откат транзакции, запрет самоприёмки, чужая организация, 2FA, отзыв доступа, повреждение доказательства, отрицательные и устаревшие проверки. Успешны OpenAPI, Django check, pip check, проверка миграций и возврат на копии БД. Локальная БД обновлена после резервного копирования. Linux CI, другие браузеры и конкурентное выполнение на серверной СУБД не проверялись. Далее 12b — источник данных и accepted_count.

# 0.11.0 · 15 декабря 2026

Этап 11b реализован и проверен локально. [Сдача результата, права, запуск и восстановление](docs/tasks.md). В modules/tasks добавлены revisions.py и миграции 0003–0004, обновлены manifest.py, models.py и services.py. Изменены config/settings.py, gateways/rest/{tasks,urls}.py, frontend/{tasks,views}.py, frontend/templates/task.html и frontend/static/app.css. Добавлен frontend/templates/revisions.html. Обновлены tests/test_tasks.py, tests/e2e/{server.py,tasks.spec.js}, docs/{tasks.md,api.md,openapi.yaml}, README, ROADMAP и CHANGELOG.

В Windows с SQLite прошли все 111 тестов pytest в каждом окружении Python 3.10 и 3.11 и 4 сценария Playwright в Chrome. Проверены конфликт версии между исполнителями, чужие файлы, карантин, повреждение, права доступа, отзыв назначения, атомарность, запрет изменения и удаления истории. Проверки OpenAPI, Django, pip и миграций пройдены. Обновление и возврат проверены на копии. Локальная БД обновлена после резервного копирования. Одновременная сдача из независимых процессов, Linux CI, другие СУБД и браузеры не проверялись. Далее 12a — приёмка после проверки.

# 0.10.0 · 14 декабря 2026

Этап 11a реализован и проверен локально. Добавлены modules/tasks/ с манифестом, моделями, сервисами и миграциями 0001–0002, gateways/rest/tasks.py, frontend/tasks.py, frontend/templates/task.html, tests/test_tasks.py, tests/e2e/tasks.spec.js и [руководство](docs/tasks.md). Обновлены config/settings.py, gateways/rest/urls.py, frontend/views.py, frontend/templates/{matches,rows,workspace}.html, frontend/static/app.css, tests/test_migrations.py, tests/e2e/server.py, docs/{api.md,openapi.yaml}, README, ROADMAP и CHANGELOG. Ядро не изменялось.

Windows и SQLite. Все 108 тестов pytest прошли в каждом из окружений Python 3.10 и 3.11. В Chrome прошли 4 сценария Playwright. Проверены OpenAPI, Django check, pip check, отсутствие неприменённых изменений моделей, обновление и откат на копии БД. Локальные миграции применены после резервного копирования. Проверки включают изоляцию двух организаций с общими пользователями, запрет самоназначения, отзыв доступа, сохранение данных при отключении, отказ аудита и двух разных исполнителей. Внешняя СУБД, Linux CI и другие браузеры не проверялись. Следующий этап 11b — сдача ревизии со ссылкой на доказательство.

# 0.9.0 · 14 декабря 2026

Этап 10 реализован и проверен локально. Добавлены frontend/ с шаблонами, статикой и TypeScript, package.json, package-lock.json, tsconfig.json, playwright.config.js, tests/e2e/, tests/test_workspace.py и [руководство](docs/workspace.md) со снимками. Обновлены config/{settings,urls}.py, core/accounts/{views.py,templates/accounts/access.html}, core/permissions/policy.py, core/paging.py, сервисы организаций, хранилища и справочника, .gitignore, .github/workflows/check.yml, README, ROADMAP, CHANGELOG и docs/architecture.md.

На Windows с SQLite прошли 102 теста pytest в каждом окружении Python 3.10 и 3.11, включая 3 новых теста. Ещё 3 сценария Playwright прошли в Chrome. Проверены npm ci, сборка, Django check, pip check и отсутствие новых миграций. Исправлен поиск кириллицы без учёта регистра. Linux CI и другие браузеры не проверялись. Следующий этап 11a — задачи.

# 0.8.0 · 14 декабря 2026

Этап 09 протестирован локально. [Контракт, запуск, обновление и возврат версии](docs/api.md) и [OpenAPI](docs/openapi.yaml). Добавлены gateways/__init__.py, gateways/rest/{__init__,accounts,auth,base,contracts,errors,middleware,organizations,resources,schema,urls}.py, core/paging.py, tests/test_rest.py и tests/test_rest_live.py. Изменены config/{settings,urls}.py, core/accounts/authentication.py, core/activations.py, core/{audit,objects,organizations,storage}/services.py, core/storage/views.py, modules/directory/services.py, requirements.txt, .github/workflows/check.yml, README, ROADMAP, SECURITY, CHANGELOG и docs/architecture.md.

На Windows с SQLite прошли все 99 тестов на Python 3.11.9 и 3.10.22. Добавлены 12 тестов. Проверены реальный HTTP на loopback, CSRF, TOTP, отзыв членства, списки и счётчики, скрытые объекты, межорганизационные запросы и запись, доступ к файлам, ошибки и совпадение спецификации. В ходе проверки исправлены описание cookie-аутентификации и STATIC_URL тестового сервера. 49 операций на 40 путях. OpenAPI 3.0.3 проверена без предупреждений. Django check и проверка зависимостей без замечаний. Миграций нет. GitHub Actions, внешний хостинг и серверная СУБД не проверялись. Далее 10, дизайн-система.

# 0.7.0 · 14 декабря 2026

Этапы 08a и 08b протестированы локально на SQLite. [Интерфейсы, миграции, ограничения, обновление и восстановление](docs/audit-storage.md). Запуск по README. Добавлены core/audit/ и core/storage/ с миграциями 0001 и 0002, tests/test_audit_storage.py. Обновлены tests/test_migrations.py, core/events/services.py, core/permissions/policy.py, core/accounts/security.py, config/{settings,urls}.py, .env.example, scripts/init_local.py, requirements.txt, README, ROADMAP, SECURITY, CHANGELOG, docs/{access,architecture,audit-storage,data,jobs}.md.

На Windows с Python 3.11.9 и 3.10.22 прошло по 87 тестов. Добавлено 13 сценариев. Проверены запреты UPDATE, DELETE и REPLACE, корреляция, пропущенная запись и контрольная точка, перенос прежних записей, изоляция, отзыв прав, повреждение, усечение и подмена шифротекста, неверный ключ, карантин, квоты, CSRF и заголовки выдачи. check, контроль зависимостей и поиск пропущенных миграций без ошибок. БД скопирована, пробное обновление выполнено. Все четыре миграции применены локально. Ограничения включают отсутствие внешнего WORM и антивируса, поддержку только малых файлов и отсутствие проверки серверной БД. Далее этап 09, REST и OpenAPI.

# 0.6.0 · 14 декабря 2026

Этапы 07a и 07b протестированы локально. [Контракты, повторные попытки, Cron, миграции и восстановление](docs/jobs.md). Запуск по README. Добавлены core/events/, core/jobs/ с миграциями 0001 и 0002, deploy/cron.example, tests/test_jobs.py, tests/test_worker_process.py. Изменены config/settings.py, core/activations.py, core/organizations/commands.py, core/objects/services.py, core/accounts/tickets.py и modules/directory/services.py. Документация в README, ROADMAP, SECURITY, CHANGELOG, docs/{jobs,architecture,data,hosting}.md.

На Windows с SQLite прошли все 74 теста на каждом из Python 3.11.9 и 3.10.22. Добавлено 14 тестов. Проверены откат, повторная доставка, отзыв полномочий, изоляция, пауза модулей, лимиты, карантин и ручной повтор. На временной файловой базе процесс завершён внутри обработчика до квитанции, затем срок аренды сдвинут в прошлое. Два запуска команды оставили один результат и одну квитанцию. Django check и проверка миграций без замечаний. Копия создана, обновление проверено на копии и применено локально, integrity_check успешен, foreign_key_check пуст. Команда run_jobs на пустой очереди завершилась штатно. Ошибок тестов не осталось. Реальный Cron, серверные БД и внешние эффекты не проверялись. Далее 08a и 08b, аудит и защищённые файлы.

# 0.5.0 · 14 декабря 2026

Этап 06 протестирован на SQLite. [Интерфейс, решения, ограничения и восстановление](docs/objects.md). Запуск по README. Добавлены core/objects/ и tests/test_objects.py, адаптер modules/directory/binding.py и миграция directory.0002. Изменены config/settings.py, core/{contracts,registry,activations}.py, modules/directory/{manifest,services}.py, tests/test_migrations.py, README, ROADMAP, SECURITY, CHANGELOG, docs/{objects,data,modules}.md. Исправлен порядок журнала через core/organizations/models.py, organizations.0005 и tests/test_activations.py.

Первый прогон на 3.10 выявил случайную сортировку одновременных переходов по UUID. Добавлен порядковый номер и тест с одинаковыми метками времени. После исправления на Windows с Python 3.11.9 и 3.10.22 прошло по 60 тестов. Проверены отказы прямых записей, встречная гонка двух соединений, изоляция двух организаций и отдельных команд, смешанные циклы, архив и возврат профиля без потери связей. check и makemigrations --check --dry-run без ошибок. Создана резервная копия, выполнено пробное обновление на копии. Публичный API и серверные БД не проверялись. Далее 07a, транзакционный outbox.

# 0.4.0 · 14 декабря 2026

Этапы 05a и 05b протестированы локально. [Устройство, интерфейс, миграции и возврат версии](docs/auth.md), запуск по README. Изменены config/{settings,urls}.py, .env.example, requirements.txt, core/accounts/ включая шаблоны, миграцию и clean_access, core/identity/{models,assurance}.py и 0002, core/organizations/commands.py, core/permissions/policy.py, scripts/init_local.py, tests/{conftest,test_accounts,test_migrations,test_tenants,test_activations}.py и документация README, SECURITY, ROADMAP, CHANGELOG, docs/{access,modules,data,auth}.md.

Windows и SQLite. Python 3.11.9 и 3.10.22 прошли по 49 тестов. Добавлено 13 сценариев. Тесты организаций используют подготовленные сессии. Тесты входа проходят реальные шаги Django через тестовый клиент и почту в памяти. Проверены CSRF, смена прав, отзыв сессий, приглашения, сброс, повтор TOTP и резервного кода, срок 2FA и ограничения запросов. check, контроль зависимостей и поиск пропущенных миграций без ошибок. Создана локальная копия. После обновления integrity_check успешен, foreign_key_check пуст. Временный WSGI на loopback вернул 200 для /auth/ и /health/. Постоянный сервер не запущен. SMTP, боевые СУБД, автоматизация браузера и внешний аудит не проверялись. Следующий этап 06, реестр объектов и связи.

# 0.3.0 · 14 декабря 2026

Этап 04b протестирован локально. [Решения, обновление и восстановление](docs/modules.md). Запуск по README. Новый сервис core/activations.py, изменения config/settings.py, core/registry.py, core/permissions/policy.py, core/organizations/models.py, миграция organizations.0004_module_activation. Добавлены modules/directory с миграцией 0001 и modules/directory_export. Обновлены README, ROADMAP, SECURITY, CHANGELOG, docs/{data,access,modules}.md.

tests/test_activations.py и tests/test_migrations.py проверяют изоляцию, сохранение описаний, фильтрацию экспорта, конфликт версий, цикл, отказ журнала, параллельный повтор, обновление прежних ролей и откат временной базы. Windows, SQLite, Python 3.11.9 и 3.10.22. На каждом интерпретаторе прошли 36 тестов, check и проверка миграций без замечаний. Локальная копия проверена до обновления. Обе миграции применены, integrity_check успешен, foreign_key_check пуст. Известных падающих тестов нет. Серверная СУБД и CI не проверены. Следующий этап 05a, вход, сессии, приглашения и восстановление.

# 0.2.0 · 14 декабря 2026

Этапы 03a, 03b и 04a протестированы локально в объёме [описания сервисов](docs/access.md). Изменены core/organizations/{models,commands,services}.py, миграции 0002_access и 0003_tenant_guards, core/permissions/{__init__,policy}.py, tests/test_tenants.py, README, ROADMAP, SECURITY, CHANGELOG, docs/{access,data}.md.

На Windows с SQLite прошли все 26 тестов на каждом из Python 3.10.22 и 3.11.9, включая 11 новых сценариев. Проверены общая учётная запись в двух организациях, списки, отказ самоназначения, отзыв, прямые попытки смешать организации через ORM, откат и повторное применение схемы на временной базе. check и makemigrations --check --dry-run без замечаний. Перед локальным migrate сделана SQLite-копия с проверкой integrity_check. Обе миграции применены. Запуск и возврат версии описаны в README и docs/access.md. Тесты конкуренции, CI и серверные СУБД не проверены. Известных падающих тестов нет. Далее 04b, активация модулей по организациям.

# 0.1.0 · 14 декабря 2026

## Протокол итерации

| Этап и статус | Изменённые файлы и решение | Миграции и проверка | Ограничение и следующий шаг |
|---|---|---|---|
| 00 · реализуется | docs/{architecture,data,hosting}.md, SECURITY.md, ROADMAP.md, CHANGELOG.md. Модульный монолит | Нет. Осмотр пустого каталога, версий ПО и публичной документации | Проверка аккаунта заблокирована отсутствием доступа. Дополнить протокол тарифа |
| 01 · локально протестировано | README.md, CONTRIBUTING.md, AGENTS.md, .gitignore, .env.example, .github/workflows/check.yml, requirements.txt, pytest.ini, manage.py, config/*.py, tests/test_health.py, tests/test_wsgi.py | Системные auth и contenttypes. HTTP через loopback, 405, безопасная ошибка 503 | Actions не запускался. Проверить Linux |
| 02 · реализуется | core/{__init__,contracts,registry}.py, tests/test_registry.py. Чистая проверка графа | Нет. Независимые наборы, цикл, отсутствующие модули, конфликты версий и прав | Реестры провайдеров и сохранение активации впереди |
| 03 · реализуется | core/identity и core/organizations со всеми Python-файлами, tests/test_access.py, tests/test_migrations.py | Обе 0001_initial. Создание, откат на пустой временной базе и повтор. Email, Argon2id, уникальность, отзыв, архив, одна SQL-выборка | Нет состава команд, ролей и публичного входа. Следующий срез 03a–04a |

Windows, SQLite, Python 3.11.9 и 3.10.22. На каждом интерпретаторе 15 тестов прошли, manage.py check без замечаний, makemigrations --check --dry-run без изменений, uv pip check без конфликтов. Первичная фиксация зависимостей 3.11 исключала 3.10. Версии asgiref и pycparser скорректированы перед итоговым прогоном. Известных падающих тестов нет. Испытания production, нагрузки и восстановления пользовательских данных не проводились.

Общие инструкции запуска, обновления и возврата версии для всех строк находятся в [README](README.md). Для документации без изменения БД достаточно вернуть предыдущую редакцию. Приёмка этапов владельцем не проводилась.
