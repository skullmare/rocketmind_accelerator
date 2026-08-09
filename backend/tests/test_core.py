"""Тесты базовых механизмов: токены, лимиты, chunking, стоимость, SSRF."""

from __future__ import annotations

import pytest

from app.ai.llm.cost import CostAccumulator, ModelPricing, cost_for_usage
from app.ai.providers.base import Usage
from app.core.config import Settings
from app.core.errors import AuthenticationError, GuardrailViolation
from app.core.net import assert_url_is_safe
from app.core.rate_limit import RateLimitRule
from app.core.security import (
    SecretBox,
    TokenType,
    create_token,
    decode_token,
    generate_otp_code,
    hash_secret,
    mask_secret,
    verify_secret,
)
from app.knowledge.chunking import split_text
from app.storage.validation import sanitize_filename


@pytest.fixture
def settings() -> Settings:
    return Settings(jwt_secret="test-secret-value-for-unit-tests", app_env="development")


# --- Токены и секреты -------------------------------------------------------


def test_access_token_roundtrip(settings: Settings) -> None:
    token = create_token(
        settings, subject="user-1", token_type=TokenType.access, session_id="session-1"
    )
    payload = decode_token(settings, token, expected=TokenType.access)
    assert payload.subject == "user-1"
    assert payload.session_id == "session-1"


def test_refresh_token_not_accepted_as_access(settings: Settings) -> None:
    """Подмена типа токена должна отклоняться."""
    token = create_token(settings, subject="user-1", token_type=TokenType.refresh, session_id="s")
    with pytest.raises(AuthenticationError, match="тип токена"):
        decode_token(settings, token, expected=TokenType.access)


def test_token_signed_with_other_secret_is_rejected(settings: Settings) -> None:
    other = Settings(jwt_secret="a-completely-different-secret")
    token = create_token(other, subject="u", token_type=TokenType.access, session_id="s")
    with pytest.raises(AuthenticationError):
        decode_token(settings, token, expected=TokenType.access)


def test_otp_code_format() -> None:
    code = generate_otp_code()
    assert len(code) == 6
    assert code.isdigit()


def test_secret_hashing() -> None:
    """Секрет хранится хешем и проверяется в постоянном времени."""
    hashed = hash_secret("123456")
    assert hashed != "123456"
    assert verify_secret(hashed, "123456") is True
    assert verify_secret(hashed, "123457") is False


def test_secret_box_roundtrip() -> None:
    """Секреты интеграций шифруются перед записью в БД."""
    box = SecretBox("любая-строка-ключа-для-теста")
    encrypted = box.encrypt("sk-super-secret")
    assert encrypted != "sk-super-secret"
    assert box.decrypt(encrypted) == "sk-super-secret"


def test_mask_secret_shows_only_tail() -> None:
    assert mask_secret("sk-1234567890abcd").endswith("abcd")
    assert "1234567890" not in mask_secret("sk-1234567890abcd")


# --- Rate limit -------------------------------------------------------------


def test_rate_limit_rule_parsing() -> None:
    assert RateLimitRule.parse("120/minute") == RateLimitRule(120, 60)
    assert RateLimitRule.parse("20/hour") == RateLimitRule(20, 3600)


def test_invalid_rate_limit_rule() -> None:
    with pytest.raises(ValueError, match="Некорректное правило"):
        RateLimitRule.parse("много/иногда")


# --- SSRF -------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/latest/meta-data/",  # метаданные облака
        "https://localhost/admin",
        "https://127.0.0.1:8000/",
        "ftp://example.com/file",
    ],
)
def test_dangerous_urls_are_blocked(url: str) -> None:
    """Инструменты не должны ходить во внутреннюю сеть и по чужим схемам."""
    with pytest.raises(GuardrailViolation):
        assert_url_is_safe(url)


# --- Стоимость --------------------------------------------------------------


def test_cost_calculation() -> None:
    """Стоимость считается по ценам за 1M токенов."""
    pricing = ModelPricing(input_per_1m=3.0, output_per_1m=15.0)
    cost = cost_for_usage(Usage(input_tokens=1_000_000, output_tokens=100_000), pricing)
    assert cost == pytest.approx(3.0 + 1.5)


def test_cost_accumulator_sums_calls() -> None:
    accumulator = CostAccumulator()
    pricing = ModelPricing(input_per_1m=1.0, output_per_1m=2.0)
    accumulator.add(Usage(input_tokens=500_000, output_tokens=500_000), pricing)
    accumulator.add(Usage(input_tokens=500_000, output_tokens=500_000), pricing)
    assert accumulator.cost_rub == pytest.approx(3.0)
    assert accumulator.input_tokens == 1_000_000


# --- Chunking ---------------------------------------------------------------


def test_chunking_respects_size() -> None:
    text = "\n\n".join(f"Абзац номер {i}. " + "Текст. " * 40 for i in range(20))
    chunks = split_text(text, chunk_size=500, overlap=50)
    assert len(chunks) > 1
    assert all(len(chunk.content) <= 700 for chunk in chunks)


def test_chunking_of_short_text() -> None:
    chunks = split_text("Короткий документ.", chunk_size=1000, overlap=100)
    assert len(chunks) == 1
    assert chunks[0].content == "Короткий документ."


def test_chunking_of_empty_text() -> None:
    assert split_text("   \n\n  ", chunk_size=1000, overlap=100) == []


def test_invalid_chunk_parameters() -> None:
    with pytest.raises(ValueError, match="overlap"):
        split_text("текст", chunk_size=100, overlap=100)


# --- Файлы ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected_absent"),
    [
        ("../../etc/passwd", ".."),
        ("отчёт/../../secret.pdf", ".."),
        ("file\x00.pdf", "\x00"),
    ],
)
def test_filename_sanitization(raw: str, expected_absent: str) -> None:
    """Имя файла не должно позволять выход за пределы каталога."""
    assert expected_absent not in sanitize_filename(raw)


# --- Конфигурация CORS ------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("http://localhost:3000", ["http://localhost:3000"]),
        ("https://a.com, https://b.com", ["https://a.com", "https://b.com"]),
        ('["*"]', ["*"]),
        ("'[\"*\"]'", ["*"]),
        ('["https://a.com","https://b.com"]', ["https://a.com", "https://b.com"]),
    ],
)
def test_cors_origins_accept_both_formats(raw: str, expected: list[str]) -> None:
    """CORS_ORIGINS принимает и список через запятую, и JSON-массив.

    Регрессия: раньше значение без JSON-скобок роняло старт приложения
    с SettingsError ещё до валидатора.
    """
    assert Settings(cors_origins=raw).cors_origins == expected


def test_wildcard_origin_is_detected() -> None:
    assert Settings(cors_origins='["*"]').allow_any_origin is True
    assert Settings(cors_origins="https://a.com").allow_any_origin is False


def test_default_model_is_inexpensive() -> None:
    """Агенты по умолчанию стартуют на дешёвой модели."""
    settings = Settings()
    assert settings.default_model == "openai/gpt-4.1-mini"
    assert settings.utility_model == settings.default_model


def test_single_provider_key_covers_all_ai() -> None:
    """Языковые модели и эмбеддинги идут через один провайдер — RouterAI.

    Отдельных ключей и адресов для эмбеддингов быть не должно: их наличие
    означало бы вторую точку конфигурации для того же самого сервиса.
    """
    fields = set(Settings.model_fields)
    assert {"embedding_api_key", "embedding_base_url", "planner_model"} & fields == set()
    assert Settings().embedding_model.startswith("openai/")


def test_embedding_dimensions_match_database_column() -> None:
    """Размерность эмбеддингов совпадает с типом колонки в базе.

    Расхождение проявилось бы только при индексации документа — ошибкой
    вставки вектора. Дешевле поймать его здесь.
    """
    from app.db.models.knowledge import EMBEDDING_DIM

    assert Settings().embedding_dimensions == EMBEDDING_DIM


# --- Учёт фактической стоимости --------------------------------------------


def test_provider_reported_cost_wins() -> None:
    """Фактическая стоимость от провайдера важнее расчёта по прайс-листу.

    Иначе итог в системе расходится со счётом RouterAI: прайс-лист не знает
    про кэширование промпта и актуальные цены.
    """
    accumulator = CostAccumulator()
    pricing = ModelPricing(input_per_1m=100.0, output_per_1m=100.0)

    spent = accumulator.add(
        Usage(input_tokens=1_000_000, output_tokens=1_000_000, cost_rub=0.0123), pricing
    )

    assert spent == pytest.approx(0.0123)
    assert accumulator.cost_rub == pytest.approx(0.0123)


def test_pricelist_used_when_provider_is_silent() -> None:
    accumulator = CostAccumulator()
    pricing = ModelPricing(input_per_1m=1.0, output_per_1m=3.0)

    spent = accumulator.add(Usage(input_tokens=1_000_000, output_tokens=1_000_000), pricing)

    assert spent == pytest.approx(4.0)


def test_usage_parsing_reads_openai_style_counters() -> None:
    """OpenAI-совместимый ответ: prompt_tokens / completion_tokens."""
    from app.ai.providers.routerai import parse_usage

    usage = parse_usage(
        {
            "prompt_tokens": 1200,
            "completion_tokens": 300,
            "prompt_tokens_details": {"cached_tokens": 800},
        }
    )

    assert usage.input_tokens == 1200
    assert usage.output_tokens == 300
    assert usage.cached_input_tokens == 800


def test_usage_parsing_reads_routerai_style_counters() -> None:
    """RouterAI документирует счётчики как input_tokens / output_tokens.

    Какое из двух написаний придёт, зависит от модели и апстрим-провайдера,
    поэтому адаптер обязан понимать оба: иначе часть вызовов уехала бы
    в биллинг с нулевым потреблением.
    """
    from app.ai.providers.routerai import parse_usage

    usage = parse_usage(
        {
            "input_tokens": 1200,
            "output_tokens": 300,
            "total_tokens": 1500,
            "input_tokens_details": {"cached_tokens": 800},
        }
    )

    assert usage.input_tokens == 1200
    assert usage.output_tokens == 300
    assert usage.cached_input_tokens == 800


def test_usage_parsing_without_cost() -> None:
    """Стоимость RouterAI в ответе не возвращает — её считает прайс-лист."""
    from app.ai.providers.routerai import parse_usage

    assert parse_usage({"prompt_tokens": 10, "completion_tokens": 5}).cost_rub is None
    assert parse_usage(None).total == 0


# --- Идентификаторы ---------------------------------------------------------


def test_slugify_transliterates_cyrillic() -> None:
    """Название базы знаний на русском превращается в валидный идентификатор."""
    from app.core.text import slugify

    assert slugify("Методологии продаж B2B") == "metodologii-prodazh-b2b"
    assert slugify("ООО «Ромашка»") == "ooo-romashka"
    assert slugify("!!!") == ""


# --- Веб-поиск --------------------------------------------------------------


def test_web_search_reads_provider_annotations() -> None:
    """Источники берутся из annotations — единого формата RouterAI.

    RouterAI приводит цитаты всех поисковых моделей к этому виду, поэтому
    разбор не зависит от того, какая модель обслужила запрос.
    """
    from app.ai.tools.web_search import extract_sources

    sources = extract_sources(
        {
            "annotations": [
                {
                    "type": "url_citation",
                    "url_citation": {
                        "url": "https://example.com/report",
                        "title": "Отчёт по рынку",
                    },
                }
            ]
        },
        {},
    )

    assert sources == [{"title": "Отчёт по рынку", "url": "https://example.com/report"}]


def test_web_search_falls_back_to_legacy_fields() -> None:
    """Прежние форматы ответа тоже разбираются — на случай смены модели."""
    from app.ai.tools.web_search import extract_sources

    sources = extract_sources({}, {"citations": ["https://example.com/a"]})
    assert sources[0]["url"] == "https://example.com/a"


def test_web_search_deduplicates_sources() -> None:
    """Один и тот же URL не должен показываться пользователю дважды."""
    from app.ai.tools.web_search import extract_sources

    sources = extract_sources(
        {"annotations": [{"url_citation": {"url": "https://a.com", "title": "A"}}]},
        {"citations": [{"url": "https://a.com", "title": "A"}]},
    )
    assert len(sources) == 1


def test_web_search_model_goes_through_routerai() -> None:
    """Отдельного ключа Perplexity быть не должно: поиск идёт через RouterAI."""
    fields = set(Settings.model_fields)
    assert {"perplexity_api_key", "perplexity_base_url", "perplexity_model"} & fields == set()
    assert Settings().web_search_model == "perplexity/sonar"
