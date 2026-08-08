"""Тесты базовых механизмов: токены, лимиты, chunking, стоимость, SSRF."""

from __future__ import annotations

import pytest

from app.ai.llm.cost import CostAccumulator, ModelPricing
from app.ai.providers.base import Usage
from app.billing.plans import PlanTier, get_plan, resolve_limits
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
    cost = pricing.cost_for(Usage(input_tokens=1_000_000, output_tokens=100_000))
    assert cost == pytest.approx(3.0 + 1.5)


def test_cost_accumulator_sums_calls() -> None:
    accumulator = CostAccumulator()
    pricing = ModelPricing(input_per_1m=1.0, output_per_1m=2.0)
    accumulator.add(Usage(input_tokens=500_000, output_tokens=500_000), pricing)
    accumulator.add(Usage(input_tokens=500_000, output_tokens=500_000), pricing)
    assert accumulator.cost_usd == pytest.approx(3.0)
    assert accumulator.input_tokens == 1_000_000


# --- Тарифы -----------------------------------------------------------------


def test_free_plan_is_restrictive() -> None:
    limits = get_plan(PlanTier.free).limits
    assert limits.max_projects == 1
    assert limits.max_parallel_runs == 1


def test_unknown_plan_falls_back_to_free() -> None:
    assert get_plan("nonexistent").tier is PlanTier.free


def test_enterprise_overrides_apply() -> None:
    """Индивидуальные условия перекрывают лимиты плана."""
    limits = resolve_limits(PlanTier.business, {"max_projects": 500})
    assert limits.max_projects == 500
    assert limits.max_members == get_plan(PlanTier.business).limits.max_members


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
