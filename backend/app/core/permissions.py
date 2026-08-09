"""Права доступа к административной панели.

Права — это не роли. Роль (`roles`) — набор прав, который администратор
собирает сам; право — атомарная возможность, зашитая в код, потому что за
каждым правом стоит конкретный набор маршрутов API. Поэтому список прав
хранится здесь, а не в базе: добавление права всегда сопровождается кодом,
который его проверяет.

Значение права попадает в JSON роли строкой (`agents.manage`). Формат
`раздел.действие` выбран, чтобы список читался и группировался без словаря
соответствий.
"""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum

#: Ключ и название системной роли. Роль создаётся при инициализации системы,
#: получает все права и назначается первому пользователю. Её нельзя удалить
#: и нельзя отредактировать: иначе администратор способен одним действием
#: лишить систему единственного полного доступа.
SYSTEM_ROLE_KEY = "system_administrator"
SYSTEM_ROLE_NAME = "Системный администратор"
SYSTEM_ROLE_DESCRIPTION = (
    "Полный доступ ко всем разделам администрирования. "
    "Системная роль: её нельзя изменить или удалить."
)


class Permission(StrEnum):
    """Право доступа к разделу администрирования."""

    agents_manage = "agents.manage"
    tools_manage = "tools.manage"
    models_manage = "models.manage"
    knowledge_manage = "knowledge.manage"
    roles_manage = "roles.manage"
    users_manage = "users.manage"
    billing_manage = "billing.manage"
    audit_view = "audit.view"


#: Человекочитаемые названия и пояснения — единственный источник подписей
#: для интерфейса: список прав приходит с сервера вместе с ними, и форма
#: роли не может разойтись с тем, что реально проверяется.
PERMISSION_LABELS: dict[Permission, str] = {
    Permission.agents_manage: "Управление агентами",
    Permission.tools_manage: "Управление инструментами",
    Permission.models_manage: "Управление моделями",
    Permission.knowledge_manage: "Управление базами знаний",
    Permission.roles_manage: "Управление ролями",
    Permission.users_manage: "Управление пользователями",
    Permission.billing_manage: "Управление балансами пользователей",
    Permission.audit_view: "Просмотр обзора и журнала аудита",
}

PERMISSION_DESCRIPTIONS: dict[Permission, str] = {
    Permission.agents_manage: "Создание, настройка и удаление агентов, их инструментов и знаний.",
    Permission.tools_manage: "Включение и выключение инструментов агентов.",
    Permission.models_manage: "Подключение моделей OpenRouter и обновление цен.",
    Permission.knowledge_manage: "Базы знаний платформы: документы, загрузка, переиндексация.",
    Permission.roles_manage: "Создание ролей и наборов прав администрирования.",
    Permission.users_manage: "Список пользователей, выдача ролей, отключение учётных записей.",
    Permission.billing_manage: "Просмотр и пополнение личных балансов пользователей.",
    Permission.audit_view: "Сводка по платформе и журнал административных действий.",
}

ALL_PERMISSIONS: frozenset[Permission] = frozenset(Permission)


def parse_permissions(values: Iterable[object]) -> list[Permission]:
    """Разбирает список прав из JSON, отбрасывая неизвестные значения.

    Неизвестное право не ошибка, а след прошлой версии: право могли убрать
    из кода, а роль в базе про него ещё помнит. Молча игнорировать такую
    строку безопаснее, чем ронять запрос — доступ она всё равно не даёт.
    """
    known = {permission.value: permission for permission in Permission}
    seen: dict[Permission, None] = {}
    for value in values:
        permission = known.get(str(value))
        if permission is not None:
            seen[permission] = None
    return list(seen)
