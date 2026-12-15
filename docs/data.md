# Модель и эволюция

Человек связан с организацией через членство. Команда объединяет членства одной организации. Роль даёт действия в области. Задача представлена одним объектом реестра, её ревизия объединяет результат, доказательства и решение. Связь хранит только концы и вид. Решение порождает событие и запись аудита.

## Первая физическая схема

Точное DDL выводит sqlmigrate. Во всех трёх организационных таблицах и у пользователя UUID PK. Django создаёт индексы FK. Уникальные ограничения одновременно служат индексами.

| Таблица | Основные колонки | Инварианты |
|---|---|---|
| identity_user | email varchar(254), password varchar(128), is_active bool, date_joined datetime | unique email в нижнем регистре, стандартные поля AbstractUser без username |
| organizations_organization | name varchar(160), created_at datetime, archived_at datetime null | имя не идентификатор |
| organizations_membership | organization_id FK, user_id FK, active bool, created_at datetime | unique(user_id, organization_id), PROTECT |
| organizations_team | organization_id FK, name varchar(120), created_at datetime | unique(organization_id,name), PROTECT |

## Следующие миграции (проект). Фактическая схема 0002–0003 описана в [решении по доступу](access.md)

Каждая строка имеет UUID id, org FK и created_at UTC. Для ссылок внутри организации добавить UNIQUE(org,id) на родителе и составной FK (org,ref) на ребёнке через отдельное DDL для целевой СУБД. До этого запретить такие записи вне проверенного сервиса.

| Таблица | Поля и индексы |
|---|---|
| team_member | team FK, membership FK, U(org,team,membership) |
| role, grant_rule, assignment | role.name U в org, grant_rule U(role,action), assignment U(org,member,role,scope_type,scope_id), корневая область равна org |
| activation | module varchar(64), enabled bool, U(org,module) |
| object_ref | kind varchar(80), revision bigint, archived_at nullable, I(org,kind,archived_at) |
| edge | source,target FK object_ref, kind, U(org,source,kind,target), CHECK source!=target, I(org,target) |
| task | object FK unique, title, assignee и reviewer FK member, state, revision, I(org,assignee,state) |
| blob, evidence | blob.key unique, sha256 char(64), size bigint, status. evidence(task FK, revision, blob FK, author FK) |
| decision | task FK, revision, reviewer FK, verdict, U(org,task,revision) |
| audit | actor, action, object_id, correlation UUID, I(org,created_at), только добавление |
| outbox, job | event_type, version, object_id, revision, job U(org,event,consumer), attempts, lease_until, available_at, status, I(status,available_at) |

Переход задачи через UPDATE с ожидаемой ревизией, конфликт возвращает 409. Вставка зависимости сериализуется блокировкой организации и проверкой достижимости. Архив скрывает концы и связи, история сохраняется. JSON только для расширений с версионированной схемой.

## Обновление и восстановление

1. Сверить showmigrations и migrate --plan, проверить свободное место и блокировки. Остановить запись и обработчики, снять согласованные копии БД и закрытых файлов с контрольными суммами. Секреты хранить отдельно. Проверить восстановление на отдельной БД той же версии.
2. Expand добавляет совместимые nullable поля. Migrate заполняет пакетами с контрольной точкой и повторным запуском, сверяет количества и сироты. Переключить чтение после сверки. Contract удаляет старые поля отдельным согласованным релизом после окна отката.
3. При сбое остановить запись, вернуть совместимый код либо восстановить снимок в новую БД с соответствующей версией файлов. Сверить миграции, FK, хеши, изоляцию и очередь до переключения. Для MySQL не полагаться на транзакционный откат DDL.
4. Kanboard импортировать через staging, dry-run и U(org,source,kind,external_id). Проверить повторный импорт, связи, вложения и отчёт расхождений. Исходник оставить доступным только для чтения.

## Активация модулей

Физическая схема organizations.0004 и directory.0001 описана в [решении 04b](modules.md).

## Сессии и второй фактор

Схема accounts.0001_initial, identity.0002_loginsession, sessions.0001_initial и порядок восстановления описаны в [документации входа](auth.md).

## Реестр и связи

Фактические таблицы Record и Edge, ограничения и интеграция профилей описаны в [решении 06](objects.md). Миграция organizations.0005_transition_order задаёт порядковый номер новым записям переключения модулей. Для ранее существовавших записей сохранён порядок времени и UUID, поскольку точный порядок при совпадении времён неизвестен.

## Outbox и очередь

events_outbox хранит событие с первичным UUID, FK организации и инициатора, UUID корреляции и предмета, версией, ревизией, модулем, временем события, сроком и маркером распределения. Индекс по dispatched_at, available_at и id. jobs_job наследует организацию через защищённый FK события, UNIQUE(event,consumer). Индексы по статусу и сроку выдачи или аренды. CHECK требует токен и срок только у leased. jobs_receipt использует FK задания как первичный ключ. jobs_eventcount уникальна по организации и типу события. Снимки этих таблиц восстанавливаются совместно. [Работа с очередью](jobs.md).

## Аудит и файлы

audit_seal связан один к одному с organizations_accesschange. Позиция уникальна внутри организации, есть индекс по организации и корреляции. storage_blob содержит UUID, ссылки на организацию, команду и загрузившего пользователя, неизменяемые метаданные, зашифрованные байты и состояние. Индекс по организации, команде, состоянию и дате. Миграции и проверка целостности описаны в [инструкции](audit-storage.md).

## Этап R

Версия 0.15.0 включает [команды backup, verify и restore для SQLite](recovery.md). Там же описаны проверка триггеров, исключаемые данные, работа с ключами и локальные измерения времени восстановления.

## Этап E

На чистом PostgreSQL 16 [адаптер миграций v1](../core/guards_v1.py) переводит фиксированные шаблоны защитных триггеров в функции PL/pgSQL с ограниченным search_path. Неизвестный шаблон прерывает миграцию. Для SQLite сохраняется исходный SQL. При введении новых форм триггеров нужны отдельные операции для обоих движков и тесты нарушения ограничений. [Протокол E](acceptance.md) описывает проверку переноса данных и цепочек аудита между двумя БД.
