"""Alex — центральный агент.

Alex не является отдельным классом-исполнителем: его поведение реализует
`ConversationEngine` (`app/ai/orchestration/engine.py`), а его личность —
системный промпт, модель и настройки — хранится в БД и редактируется
администратором. Здесь остаётся то, что нужно вокруг него:

  * `AgentCapability` — строка каталога агентов, которую Alex видит при выборе
    исполнителя. Каталог строится из активных агентов БД, поэтому новый агент
    становится доступен Alex сразу после создания, без изменения кода;
  * `generate_conversation_title` — короткий заголовок чата по первой реплике.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.ai.llm.gateway import LLMGateway, ModelBinding
from app.ai.providers.base import ChatMessage, CompletionRequest, Role
from app.core.logging import get_logger

log = get_logger(__name__)

MAX_TITLE_CHARS = 60


@dataclass(frozen=True, slots=True)
class AgentCapability:
    """Описание агента для каталога, который видит Alex."""

    key: str
    name: str
    description: str
    category: str
    capabilities: list[str]

    def render(self) -> str:
        skills = "; ".join(self.capabilities) if self.capabilities else "—"
        return (
            f"- `{self.key}` — {self.name} [{self.category}]\n"
            f"  Назначение: {self.description}\n"
            f"  Умеет: {skills}"
        )


def render_team_catalog(capabilities: list[AgentCapability]) -> str:
    """Каталог команды для системной части промпта Alex.

    Каталог кладётся в промпт, а не только в схему инструмента: модель выбирает
    исполнителя тем охотнее, чем раньше узнаёт, что он вообще существует.
    Агенты сгруппированы по категориям — так короткий список читается как
    структура компетенций, а не как перечень ключей.
    """
    if not capabilities:
        return ""

    by_category: dict[str, list[AgentCapability]] = {}
    for capability in capabilities:
        by_category.setdefault(capability.category, []).append(capability)

    blocks = [
        f"[{category}]\n" + "\n".join(item.render() for item in items)
        for category, items in by_category.items()
    ]
    return (
        "ТВОЯ КОМАНДА\n"
        "Каждого из них ты вызываешь через `delegate_to_agent`, указав ключ агента.\n\n"
        + "\n\n".join(blocks)
    )


async def generate_conversation_title(
    gateway: LLMGateway, binding: ModelBinding, first_message: str
) -> str:
    """Формирует заголовок чата по первому сообщению пользователя.

    Выполняется дешёвой служебной моделью: заголовок не стоит того, чтобы
    тратить на него бюджет основной модели.
    """
    snippet = first_message.strip()[:1000]
    if not snippet:
        return "Новый проект"

    try:
        result = await gateway.complete(
            CompletionRequest(
                model=binding.model_key,
                messages=[
                    ChatMessage(
                        role=Role.system,
                        content=(
                            "Придумай короткий заголовок для рабочего чата по тексту "
                            "первого сообщения. До 6 слов, без кавычек и точки в конце. "
                            "Только заголовок, ничего больше."
                        ),
                    ),
                    ChatMessage(role=Role.user, content=snippet),
                ],
                temperature=0.3,
                max_output_tokens=40,
            ),
            binding,
            context="alex:title",
            agent_key="alex",
        )
    except Exception as exc:  # noqa: BLE001 - заголовок не критичен
        log.warning("title_generation_failed", error=str(exc))
        return snippet[:MAX_TITLE_CHARS]

    title = result.content.strip().strip('"').strip()
    return (title or snippet)[:MAX_TITLE_CHARS]
