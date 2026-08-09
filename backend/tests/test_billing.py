"""Тесты биллинга: расчёт стоимости, каталог моделей, приём платежей.

Проверяется то, что нельзя починить постфактум: неверно посчитанная
стоимость превращается в неверный счёт, а доверие к телу уведомления
платёжного провайдера — в бесплатное пополнение баланса.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.ai.llm.gateway import LLMGateway, ModelBinding
from app.ai.providers.base import (
    ChatMessage,
    CompletionRequest,
    CompletionResult,
    Role,
    Usage,
)
from app.ai.providers.catalog import (
    agent_capable_models,
    is_agent_capable,
    parse_catalog_model,
)
from app.billing.pricing import TokenPrices, to_money
from app.billing.usage import UsageService
from app.billing.yookassa import extract_payment_id, parse_payment
from app.core.errors import ValidationError
from app.schemas.billing import TopUpIn

# --- Стоимость токенов ------------------------------------------------------


def test_cost_is_counted_per_million_tokens() -> None:
    prices = TokenPrices(input_per_1m=3.0, output_per_1m=15.0)
    assert prices.cost_rub(1_000_000, 100_000) == pytest.approx(3.0 + 1.5)


def test_cost_of_free_model_is_zero() -> None:
    assert TokenPrices(0.0, 0.0).cost_rub(500_000, 500_000) == 0.0


def test_calculated_cost_becomes_money_without_conversion() -> None:
    """Цены RouterAI рублёвые, поэтому пересчёта по курсу быть не должно."""
    assert to_money(50.0) == Decimal("50.0000")


def test_tiny_call_is_not_rounded_away() -> None:
    """Вызов дешевле копейки должен списываться, а не пропадать.

    Регрессия-предохранитель: округление до копеек обнулило бы стоимость
    коротких служебных вызовов, и работа стала бы частично бесплатной.
    """
    amount = to_money(0.002)
    assert amount > Decimal("0")
    assert amount == Decimal("0.0020")


def test_zero_or_negative_cost_gives_zero_rubles() -> None:
    assert to_money(0.0) == Decimal("0")
    assert to_money(-1.0) == Decimal("0")


# --- Каталог моделей RouterAI -----------------------------------------------


def _catalog_entry(**overrides: object) -> dict:
    entry = {
        "id": "openai/gpt-4.1-mini",
        "name": "GPT-4.1 mini",
        "description": "Быстрая модель",
        "context_length": 128_000,
        # RouterAI отдаёт цену числом, в рублях за один токен.
        "pricing": {"prompt": 4.273e-05, "completion": 0.00017091},
        "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
        "supported_parameters": ["tools", "response_format", "temperature"],
    }
    entry.update(overrides)
    return entry


def test_model_without_tool_calling_is_not_offered() -> None:
    """Агент без инструментов не работает — такая модель в списке не нужна."""
    assert not is_agent_capable(_catalog_entry(supported_parameters=["temperature"]))


def test_embedding_model_is_not_offered() -> None:
    entry = _catalog_entry(
        architecture={"input_modalities": ["text"], "output_modalities": ["embedding"]},
        supported_parameters=[],
    )
    assert not is_agent_capable(entry)


def test_image_only_model_is_not_offered() -> None:
    entry = _catalog_entry(
        architecture={"input_modalities": ["image"], "output_modalities": ["image"]}
    )
    assert not is_agent_capable(entry)


def test_text_model_with_tools_is_offered() -> None:
    assert is_agent_capable(_catalog_entry())


def test_catalog_prices_are_converted_to_price_per_million() -> None:
    """RouterAI публикует цену за один токен, система хранит за 1M."""
    model = parse_catalog_model(_catalog_entry())
    assert model.input_price_per_1m == pytest.approx(42.73)
    assert model.output_price_per_1m == pytest.approx(170.91)


def test_catalog_prices_are_read_from_string_form_too() -> None:
    """Строковая запись прайса тоже разбирается — формат её допускает."""
    model = parse_catalog_model(
        _catalog_entry(pricing={"prompt": "0.00004273", "completion": "0.00017091"})
    )
    assert model.input_price_per_1m == pytest.approx(42.73)
    assert model.output_price_per_1m == pytest.approx(170.91)


def test_catalog_model_without_price_is_free() -> None:
    model = parse_catalog_model(_catalog_entry(pricing={}))
    assert model.input_price_per_1m == 0.0
    assert model.output_price_per_1m == 0.0


def test_max_output_tokens_is_derived_from_context() -> None:
    """RouterAI не публикует потолок ответа — он выводится из контекста.

    У модели с крошечным контекстом просить 8k токенов ответа нельзя:
    вызов упал бы ошибкой провайдера ещё до генерации.
    """
    assert parse_catalog_model(_catalog_entry()).max_output_tokens == 8_192
    assert parse_catalog_model(_catalog_entry(context_length=4_096)).max_output_tokens == 4_096


def test_model_without_context_length_gets_a_default() -> None:
    model = parse_catalog_model(_catalog_entry(context_length=0))
    assert model.context_window == 128_000


def test_catalog_is_filtered_and_sorted_by_name() -> None:
    raw = [
        _catalog_entry(id="z/model", name="Zeta"),
        _catalog_entry(id="a/model", name="Alpha"),
        _catalog_entry(id="n/no-tools", name="Nope", supported_parameters=[]),
    ]
    models = agent_capable_models(raw)
    assert [model.display_name for model in models] == ["Alpha", "Zeta"]


# --- Платежи ----------------------------------------------------------------


def test_only_payment_id_is_taken_from_notification() -> None:
    """Из уведомления берётся идентификатор, а не сумма и статус.

    Иначе поддельное уведомление «оплачено на миллион» пополнило бы баланс
    без единого рубля от провайдера.
    """
    notification = {
        "event": "payment.succeeded",
        "object": {"id": "2f0-abc", "status": "succeeded", "amount": {"value": "1000000.00"}},
    }
    assert extract_payment_id(notification) == "2f0-abc"


def test_notification_without_payment_id_is_rejected() -> None:
    with pytest.raises(ValidationError):
        extract_payment_id({"event": "payment.succeeded", "object": {}})


def test_payment_response_is_parsed() -> None:
    payment = parse_payment(
        {
            "id": "2f0-abc",
            "status": "pending",
            "amount": {"value": "500.00", "currency": "RUB"},
            "confirmation": {"confirmation_url": "https://yoomoney.ru/checkout"},
        }
    )
    assert payment.amount_rub == Decimal("500.00")
    assert payment.confirmation_url == "https://yoomoney.ru/checkout"
    assert not payment.is_succeeded


def test_topup_amount_must_be_positive() -> None:
    from pydantic import ValidationError as PydanticValidationError

    with pytest.raises(PydanticValidationError):
        TopUpIn(amount_rub=Decimal("0"))


# --- Списание за каждый вызов -----------------------------------------------


class _RecordingSink:
    """Заглушка приёмника потребления: запоминает, что ей отдали."""

    def __init__(self) -> None:
        self.llm_calls: list[dict[str, object]] = []
        self.tool_calls: list[dict[str, object]] = []

    async def on_llm_call(self, **payload: object) -> None:
        self.llm_calls.append(payload)

    async def on_tool_call(self, **payload: object) -> None:
        self.tool_calls.append(payload)


class _StubProvider:
    """Провайдер, возвращающий заранее заданный результат."""

    def __init__(self, result: CompletionResult) -> None:
        self._result = result

    async def complete(self, request: CompletionRequest) -> CompletionResult:
        return self._result

    async def stream(self, request: CompletionRequest):  # pragma: no cover - не используется
        raise NotImplementedError

    async def aclose(self) -> None:
        return None


def _request() -> CompletionRequest:
    return CompletionRequest(
        model="openai/gpt-4.1-mini",
        messages=[ChatMessage(role=Role.user, content="Привет")],
    )


async def test_every_llm_call_is_reported_to_billing() -> None:
    """Списание идёт на каждом ответе модели, а не по итогам хода.

    Ход длится минутами и может завершиться аварийно — провайдеру к этому
    моменту уже заплачено.
    """
    sink = _RecordingSink()
    result = CompletionResult(
        content="ответ",
        usage=Usage(input_tokens=1_000, output_tokens=500, cost_rub=0.01),
        model="openai/gpt-4.1-mini",
    )
    gateway = LLMGateway(_StubProvider(result), usage_sink=sink)
    binding = ModelBinding(
        model_key="openai/gpt-4.1-mini",
        pricing=TokenPrices(input_per_1m=0.4, output_per_1m=1.6),
    )

    await gateway.complete(_request(), binding, agent_key="alex")
    await gateway.complete(_request(), binding, agent_key="market_analyst")

    assert len(sink.llm_calls) == 2
    assert sink.llm_calls[0]["cost_rub"] == pytest.approx(0.01)
    assert sink.llm_calls[1]["agent_key"] == "market_analyst"


async def test_provider_cost_wins_over_price_list() -> None:
    """Фактическая стоимость от провайдера точнее расчёта по прайсу.

    Прайс не знает про кэширование промпта, поэтому расчётом мы бы выставили
    счёт, расходящийся со счётом RouterAI.
    """
    sink = _RecordingSink()
    result = CompletionResult(
        content="ответ",
        usage=Usage(input_tokens=1_000_000, output_tokens=0, cost_rub=0.05),
        model="openai/gpt-4.1-mini",
    )
    gateway = LLMGateway(_StubProvider(result), usage_sink=sink)
    binding = ModelBinding(
        model_key="openai/gpt-4.1-mini",
        pricing=TokenPrices(input_per_1m=0.4, output_per_1m=1.6),
    )

    await gateway.complete(_request(), binding)

    assert sink.llm_calls[0]["cost_rub"] == pytest.approx(0.05)


async def test_paid_tool_call_is_billed_too() -> None:
    """Веб-поиск обращается к провайдеру сам, но платит за него та же компания."""
    sink = _RecordingSink()
    gateway = LLMGateway(
        _StubProvider(CompletionResult(content="", usage=Usage())), usage_sink=sink
    )

    await gateway.record_tool_cost(tool_key="web_search", cost_rub=0.005, agent_key="alex")

    assert sink.tool_calls == [{"tool_key": "web_search", "cost_rub": 0.005, "agent_key": "alex"}]
    assert gateway.usage.cost_rub == pytest.approx(0.005)


async def test_free_tool_call_is_not_billed() -> None:
    """Бесплатный инструмент не должен порождать запись и списание."""
    sink = _RecordingSink()
    gateway = LLMGateway(
        _StubProvider(CompletionResult(content="", usage=Usage())), usage_sink=sink
    )

    await gateway.record_tool_cost(tool_key="knowledge_search", cost_rub=0.0)

    assert sink.tool_calls == []


# --- Отчёты биллинга --------------------------------------------------------


class _OneShotResult:
    """Результат запроса, который читается один раз — как курсор SQLAlchemy."""

    def __init__(self, rows: list[object]) -> None:
        self._rows = iter(rows)

    def __iter__(self):
        return self._rows

    def all(self) -> list[object]:
        return list(self._rows)


class _ReportSession:
    """Сессия, отдающая заранее заданные строки разбивки и названий агентов."""

    def __init__(self, grouped: list[object], agents: list[tuple[str, str]]) -> None:
        self._results = [_OneShotResult(grouped), _OneShotResult(agents)]

    async def execute(self, statement: object) -> _OneShotResult:
        return self._results.pop(0)


async def test_breakdown_returns_rows_it_has_read() -> None:
    """Разбивка расходов не должна теряться по дороге.

    Регрессия: строки читались в список, а собирался ответ повторным проходом
    по уже исчерпанному курсору. Раздел «Расходы по агентам» приезжал пустым,
    хотя журнал вызовов был полон.
    """
    from app.core.config import Settings

    row = SimpleNamespace(
        key="market_analyst",
        cost_rub=Decimal("2.0"),
        input_tokens=1_000,
        output_tokens=500,
        calls=3,
    )
    service = UsageService(
        _ReportSession([row], [("market_analyst", "Аналитик рынка")]),  # type: ignore[arg-type]
        Settings(jwt_secret="test-secret-value-for-unit-tests"),
    )

    rows = await service.breakdown(uuid.uuid4())

    assert [item["key"] for item in rows] == ["market_analyst"]
    assert rows[0]["label"] == "Аналитик рынка"
    assert rows[0]["calls"] == 3


async def test_billing_failure_does_not_lose_model_answer() -> None:
    """Сбой учёта не отменяет уже полученный ответ модели.

    Потерять оплаченный ответ из-за ошибки записи — худший исход, чем
    расхождение в биллинге, которое видно в логах.
    """

    class _BrokenSink(_RecordingSink):
        async def on_llm_call(self, **payload: object) -> None:
            raise RuntimeError("БД недоступна")

    result = CompletionResult(content="ответ", usage=Usage(input_tokens=10, output_tokens=5))
    gateway = LLMGateway(_StubProvider(result), usage_sink=_BrokenSink())

    completed = await gateway.complete(
        _request(),
        ModelBinding(model_key="m", pricing=TokenPrices(1.0, 1.0)),
    )

    assert completed.content == "ответ"
