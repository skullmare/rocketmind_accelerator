"""Проверка живости фонового воркера.

Воркер живёт в том же образе, что и API, и наследовал его HEALTHCHECK —
запрос к `/health` по HTTP. Но arq веб-сервер не поднимает, поэтому проверка
не могла пройти в принципе: контейнер вечно висел в статусе `unhealthy`.
Постоянно красная проверка хуже отсутствующей — по ней нельзя отличить
работающий воркер от зависшего.

Живость arq видна в Redis: воркер раз в `health_check_interval` секунд
записывает ключ состояния со сроком жизни чуть больше интервала. Ключ на
месте — цикл воркера крутится; ключ истёк — процесс жив, но обработку не ведёт.

Запуск: `python -m app.workers.health`; код возврата 0 — здоров, 1 — нет.
"""

from __future__ import annotations

import asyncio
import dataclasses
import sys

from arq import create_pool
from arq.constants import default_queue_name, health_check_key_suffix

from app.core.config import get_settings
from app.workers.queue import redis_settings

HEALTH_CHECK_KEY = f"{default_queue_name}{health_check_key_suffix}"


async def is_alive() -> bool:
    """Записал ли воркер отметку о своём состоянии за последний интервал."""
    # Повторы подключения проверке не нужны: недоступный Redis — это и есть
    # ответ, а укладываться она должна в короткий таймаут Docker.
    connection = dataclasses.replace(redis_settings(get_settings()), conn_retries=1)
    pool = await create_pool(connection)
    try:
        return bool(await pool.exists(HEALTH_CHECK_KEY))
    finally:
        await pool.aclose()


def main() -> int:
    try:
        return 0 if asyncio.run(is_alive()) else 1
    except Exception as exc:  # noqa: BLE001 - проверке нельзя падать трассировкой
        print(f"worker health check failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
