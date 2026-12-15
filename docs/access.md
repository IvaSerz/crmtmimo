# Организации и полномочия · 0.2.0

Внутренний Python API. Передавать доверенного пользователя из серверной аутентификации. Не принимать actor из тела запроса. Для синтетической проверки выполнить python -m pytest tests/test_tenants.py -q внутри окружения с переменными из README.

## Пример вызова из прикладного кода

Предполагаются существующие активные пользователи operator, admin, lead. Оператору требуется глобальное право Django organizations.add_organization. Выдавать его только при настройке платформы.

~~~python
from core.organizations import commands as cmd
from core.organizations.services import members, roles, teams
from core.permissions.policy import allowed

org = cmd.create_organization(operator, "Пример", admin.pk)
member = cmd.add_member(admin, org, lead.pk)
team = cmd.create_team(admin, org, "Проектирование")
cmd.set_team_member(admin, org, team, member, present=True)
role = cmd.create_role(admin, org, "Руководитель проекта",
                       {"teams.read": True, "teams.manage": True}, team=team)
cmd.set_role(admin, org, role, member, assigned=True)
assert allowed(lead, org, "teams.manage", team)
assert teams(lead, org)[0].id == team
assert members(lead, org, team=team)[0].id == member
cmd.update_role(admin, org, role, "Наблюдатель", {"teams.read": True})
assert not allowed(lead, org, "teams.manage", team)
cmd.set_role(admin, org, role, member, assigned=False)
cmd.set_team_member(admin, org, team, member, present=False)
cmd.delete_role(admin, org, role)
cmd.remove_member(admin, org, member)
~~~

## Решения

* Оператор назначает первого администратора явно. Системная роль защищена от изменений и передачи. Глобальный superuser не обходит членство. Существующие организации не получают автоматического администратора при миграции.
* Администратор управляет членствами, ролями и командами. add_member принимает UUID существующей учётной записи в доверенном сценарии. Остальные команды используют UUID членства. Снятие членства удаляет назначения и состав команд. Повторное включение отозванного членства и смена администратора пока не предусмотрены.
* Имена ролей уникальны в организации. Область роли фиксирована при создании. В организации настраиваются members.read, teams.create, teams.read, teams.manage. В команде доступны только последние два. Чтение состава включает email. Управление составом не предоставляет чтения автоматически. members.manage, roles.manage и modules.manage зарезервированы. См. [управление модулями](modules.md).
* Правила True разрешают, False запрещают, отсутствие правила воздерживается. Требуется хотя бы одно разрешение без единого запрета. Локальная роль требует членства в команде. Снятие с команды отменяет её назначения. Менять собственное участие или исключать участников с командными ролями может только администратор. Нельзя назначить роль себе. При изменении правил update_role заменяет весь набор.
* Проверять права внутри каждого сервиса. allowed служит для предварительной проверки. Ошибки доступа и чужой UUID дают PermissionDenied. Будущий HTTP-адаптер должен одинаково отображать их как 404. Ошибки правил дают ValidationError, конфликты уникальности дают IntegrityError.
* Записи атомарны. AccessChange хранит инициатора, организацию, действие, время и UUID целей. Это журнал операций без снимков прежних правил. Полный аудит и outbox запланированы. При блокировках SQLite возможен отказ записи. Нагрузочный режим не проверялся.

## Схема

0002_access добавляет TeamMember(team,member), Role(organization,team?,name,system), Rule(role,action,allow), Assignment(member,role), AccessChange(organization,actor,action,target_id,related_id?). Первые четыре уникальны по парам (team,member), (organization,name), (role,action), (member,role). У всех UUID PK и created_at. Организация связей выводится из родителей.

0003_tenant_guards сравнивает организации обоих концов при INSERT и UPDATE и запрещает перенос родительских строк между организациями. SQLite не поддерживает блокировку строки select_for_update. После перестройки таблиц SQLite проверять сохранность триггеров тестами. Для других СУБД миграция останавливается до реализации эквивалентных ограничений. На новом backend сначала подготовить адаптер миграции на отдельном стенде.

Перед обновлением сохранить БД по README. Проверить migrate --plan, применить migrate, выполнить showmigrations organizations и тесты. Откат схемы к 0001 удаляет назначения и журнал. Для сохранения исходного состояния вернуть копию перед обновлением вместе с предыдущим кодом.

С версии 0.4.0 административные вызовы примера требуют действующей сессии с недавним вторым фактором. Передавать пользователя из проверенного контекста запроса. Для состава и ролей без HTTP использовать изолированные тесты с фикстурой verified. Подробности в [описании входа](auth.md).

С версии 0.7.0 доступны дополнительные правила files.read и files.upload на уровне команды и организации. Право audit.read зарезервировано за администратором организации и требует свежего второго фактора. [Порядок доступа](audit-storage.md).
