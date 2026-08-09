"""Шлюз к языковым моделям.

Единственная точка, через которую система обращается к LLM. Здесь собраны все
сквозные заботы, которые иначе расползлись бы по агентам:

  * выбор модели по конфигурации агента (с фолбэком на модель по умолчанию);
  * повторные попытки с экспоненциальной задержкой;
  * circuit breaker;
  * учёт токенов и стоимости;
  * передача каждого вызова в биллинг — деньги списываются сразу, а не по
    итогам хода: ход может длиться минуты и завершиться аварийно, но
    провайдеру уже заплачено;
  * контроль бюджета запуска — превышение прерывает работу;
  * структурное логирование каждого вызова.

Агент вызывает `complete()` и не знает ни про retry, ни про цены, ни про
провайдера, ни про баланс компании.
"""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol

from app.ai.llm.circuit_breaker import CircuitBreaker
from app.ai.llm.cost import CostAccumulator, ModelPricing
from app.ai.providers.base import (
    CompletionRequest,
    CompletionResult,
    LLMProvider,
    StreamChunk,
    Usage,
)
from app.core.errors import ExternalServiceError
from app.core.logging import get_logger

log = get_logger(__name__)

MAX_ATTEMPTS = 3
BASE_BACKOFF_SECONDS = 1.5


@dataclass(frozen=True, slots=True)
class ModelBinding:
    """Модель вместе с параметрами и ценой — то, что нужно для одного вызова."""

    model_key: str
    pricing: ModelPricing
    temperature: float = 0.4
    max_output_tokens: int = 4096
    supports_tools: bool = True


class UsageSink(Protocol):
    """Приёмник потребления: сюда шлюз отдаёт каждый выполненный вызов.

    Протокол, а не конкретный класс биллинга: слой AI не должен знать ни про
    баланс компании, ни про сессию БД. В тестах на его место встаёт заглушка.
    """

    async def on_llm_call(
        self,
        *,
        model_key: str,
        pricing: ModelPricing,
        usage: Usage,
        cost_usd: float,
        agent_key: str | None,
    ) -> None: ...

    async def on_tool_call(
        self, *, tool_key: str, cost_usd: float, agent_key: str | None
    ) -> None: ...


class LLMGateway:
    """Надёжный вызов моделей с учётом бюджета."""

    def __init__(
        self,
        provider: LLMProvider,
        *,
        breaker: CircuitBreaker | None = None,
        accumulator: CostAccumulator | None = None,
        max_cost_usd: float | None = None,
        usage_sink: UsageSink | None = None,
    ) -> None:
        self._provider = provider
        self._breaker = breaker
        self._accumulator = accumulator or CostAccumulator()
        self._max_cost_usd = max_cost_usd
        self._usage_sink = usage_sink

    @property
    def usage(self) -> CostAccumulator:
        return self._accumulator

    async def complete(
        self,
        request: CompletionRequest,
        binding: ModelBinding,
        *,
        context: str = "",
        agent_key: str | None = None,
    ) -> CompletionResult:
        """Выполняет запрос к модели с retry, учётом стоимости и бюджета."""
        self._assert_budget_available()
        if self._breaker is not None:
            await self._breaker.ensure_closed()

        started = time.monotonic()
        result = await self._complete_with_retry(request, context)
        duration = time.monotonic() - started

        spent = self._accumulator.add(result.usage, binding.pricing)
        log.info(
            "llm_call",
            context=context,
            model=result.model,
            input_tokens=result.usage.input_tokens,
            output_tokens=result.usage.output_tokens,
            cost_usd=round(spent, 6),
            run_cost_usd=round(self._accumulator.cost_usd, 6),
            duration_seconds=round(duration, 3),
            finish_reason=result.finish_reason,
        )
        await self._report_usage(binding, result, spent, agent_key)
        self._assert_budget_available()
        return result

    async def stream(
        self,
        request: CompletionRequest,
        binding: ModelBinding,
        *,
        context: str = "",
        agent_key: str | None = None,
    ) -> AsyncIterator[StreamChunk]:
        """Потоковый вызов модели.

        Retry здесь не применяется намеренно: часть ответа уже могла уйти
        пользователю, и повтор дал бы дублирующийся текст. Ошибка соединения
        поднимается вызывающему коду, который решает, что показать.
        """
        self._assert_budget_available()
        if self._breaker is not None:
            await self._breaker.ensure_closed()

        started = time.monotonic()
        final: CompletionResult | None = None
        try:
            async for chunk in self._provider.stream(request):
                if chunk.is_final:
                    final = chunk.final
                yield chunk
        except ExternalServiceError:
            if self._breaker is not None:
                await self._breaker.record_failure()
            raise

        if self._breaker is not None:
            await self._breaker.record_success()

        if final is not None:
            spent = self._accumulator.add(final.usage, binding.pricing)
            log.info(
                "llm_stream",
                context=context,
                model=final.model,
                input_tokens=final.usage.input_tokens,
                output_tokens=final.usage.output_tokens,
                cost_usd=round(spent, 6),
                run_cost_usd=round(self._accumulator.cost_usd, 6),
                duration_seconds=round(time.monotonic() - started, 3),
                tool_calls=len(final.tool_calls),
            )
            await self._report_usage(binding, final, spent, agent_key)

    async def record_tool_cost(
        self, *, tool_key: str, cost_usd: float, agent_key: str | None = None
    ) -> None:
        """Учитывает стоимость платного вызова инструмента.

        Инструменты вроде веб-поиска обращаются к провайдеру сами, минуя шлюз,
        но платит за них та же компания. Учёт идёт здесь, чтобы «потрачено на
        ход» считалось в одном месте, а бюджет останавливал работу независимо
        от того, на что именно ушли деньги.
        """
        if cost_usd <= 0:
            return

        self._accumulator.add_flat(cost_usd)
        log.info(
            "tool_cost",
            tool=tool_key,
            agent=agent_key,
            cost_usd=round(cost_usd, 6),
            run_cost_usd=round(self._accumulator.cost_usd, 6),
        )
        if self._usage_sink is not None:
            try:
                await self._usage_sink.on_tool_call(
                    tool_key=tool_key, cost_usd=cost_usd, agent_key=agent_key
                )
            except Exception as exc:  # noqa: BLE001 - учёт не должен ронять ход
                log.error("tool_usage_report_failed", tool=tool_key, error=str(exc))

    async def _report_usage(
        self,
        binding: ModelBinding,
        result: CompletionResult,
        cost_usd: float,
        agent_key: str | None,
    ) -> None:
        """Передаёт выполненный вызов в биллинг.

        Сбой учёта не отменяет уже полученный ответ: пользователю он не виден,
        а расхождение видно в логах — терять ответ модели из-за ошибки записи
        было бы худшим исходом.
        """
        if self._usage_sink is None:
            return
        try:
            await self._usage_sink.on_llm_call(
                model_key=result.model or binding.model_key,
                pricing=binding.pricing,
                usage=result.usage,
                cost_usd=cost_usd,
                agent_key=agent_key,
            )
        except Exception as exc:  # noqa: BLE001 - учёт не должен ронять ход
            log.error("usage_report_failed", model=result.model, error=str(exc))

    async def _complete_with_retry(
        self, request: CompletionRequest, context: str
    ) -> CompletionResult:
        last_error: Exception | None = None

        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                result = await self._provider.complete(request)
            except ExternalServiceError as exc:
                last_error = exc
                if self._breaker is not None:
                    await self._breaker.record_failure()
                if attempt == MAX_ATTEMPTS:
                    break
                delay = self._backoff_delay(attempt)
                log.warning(
                    "llm_retry",
                    context=context,
                    attempt=attempt,
                    delay_seconds=round(delay, 2),
                    error=str(exc),
                )
                await asyncio.sleep(delay)
            else:
                if self._breaker is not None:
                    await self._breaker.record_success()
                return result

        raise ExternalServiceError(
            "Не удалось получить ответ модели после нескольких попыток"
        ) from last_error

    @staticmethod
    def _backoff_delay(attempt: int) -> float:
        """Экспоненциальная задержка с джиттером — против синхронных повторов."""
        # Джиттер служит разведению повторов во времени, а не защите секретов,
        # поэтому обычного генератора достаточно.
        return BASE_BACKOFF_SECONDS * (2 ** (attempt - 1)) * (0.5 + random.random())  # noqa: S311

    def _assert_budget_available(self) -> None:
        """Прерывает работу, если бюджет запуска исчерпан."""
        if self._max_cost_usd is None:
            return
        if self._accumulator.cost_usd >= self._max_cost_usd:
            raise BudgetExhausted(
                f"Исчерпан бюджет запуска: {self._accumulator.cost_usd:.4f} USD "
                f"из {self._max_cost_usd:.2f} USD"
            )


class BudgetExhausted(Exception):
    """Бюджет запуска исчерпан — дальнейшие вызовы модели запрещены."""
