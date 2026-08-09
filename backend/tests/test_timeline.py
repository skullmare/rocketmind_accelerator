"""Тесты свёртки событий в пайплайн хода.

Пайплайн — это то, что пользователь видит вместо «крутилки»: чередование
текста Alex, вызовов инструментов и работы вызванных агентов. Инварианты,
которые здесь проверяются, — прямые требования к интерфейсу:

  * ничего не дублируется (один вызов — одна карточка);
  * ничего не исчезает после завершения (порядок и вложенность сохраняются);
  * видно, какие инструменты вызывал каждый агент.
"""

from __future__ import annotations

from typing import Any

from app.ai.events.timeline import TimelineBuilder, build_timeline
from app.ai.events.types import EventType, RunEventModel

RUN_ID = "11111111-1111-1111-1111-111111111111"


def event(seq: int, event_type: EventType, **payload: Any) -> RunEventModel:
    return RunEventModel(
        seq=seq,
        type=event_type,
        run_id=RUN_ID,
        step_key=payload.get("step_key"),
        agent_key=payload.get("agent_key"),
        payload=payload,
    )


def fold(*events: RunEventModel) -> list[dict[str, Any]]:
    return build_timeline(events)


def test_text_is_split_by_calls() -> None:
    """Текст до вызова и после вызова — разные узлы, порядок сохраняется."""
    nodes = fold(
        event(1, EventType.message_delta, text="Смотрю "),
        event(2, EventType.message_delta, text="рынок."),
        event(3, EventType.tool_started, call_id="c1", tool_key="web_search", tool_name="Поиск"),
        event(4, EventType.tool_finished, call_id="c1", tool_key="web_search", status="ok"),
        event(5, EventType.message_delta, text="Вот что нашёл."),
    )

    assert [node["kind"] for node in nodes] == ["text", "tool", "text"]
    assert nodes[0]["text"] == "Смотрю рынок."
    assert nodes[2]["text"] == "Вот что нашёл."


def test_tool_call_is_not_duplicated() -> None:
    """Пара событий вызова сворачивается в одну карточку, а не в две."""
    nodes = fold(
        event(1, EventType.tool_started, call_id="c1", tool_key="web_search", tool_name="Поиск"),
        event(
            2,
            EventType.tool_finished,
            call_id="c1",
            tool_key="web_search",
            status="ok",
            summary="Найдено 5 источников",
            duration_seconds=3.2,
        ),
    )

    assert len(nodes) == 1
    assert nodes[0]["status"] == "ok"
    assert nodes[0]["summary"] == "Найдено 5 источников"
    assert nodes[0]["duration_seconds"] == 3.2


def test_parallel_calls_of_one_tool_are_separated_by_call_id() -> None:
    """Два одновременных вызова одного инструмента не смешиваются."""
    nodes = fold(
        event(1, EventType.tool_started, call_id="a", tool_key="web_search", tool_name="Поиск"),
        event(2, EventType.tool_started, call_id="b", tool_key="web_search", tool_name="Поиск"),
        event(3, EventType.tool_finished, call_id="b", tool_key="web_search", status="failed"),
        event(4, EventType.tool_finished, call_id="a", tool_key="web_search", status="ok"),
    )

    assert [node["status"] for node in nodes] == ["ok", "failed"]


def test_agent_tools_are_nested_under_agent() -> None:
    """Инструменты вызванного агента видны внутри его карточки."""
    nodes = fold(
        event(
            1,
            EventType.delegation_started,
            step_key="market_1",
            agent_key="market",
            agent_name="Аналитик рынка",
            objective="Оценить объём рынка",
        ),
        event(
            2,
            EventType.tool_started,
            call_id="c1",
            step_key="market_1",
            agent_key="market",
            tool_key="web_search",
            tool_name="Поиск",
            display_input={"query": "объём рынка EdTech"},
        ),
        event(
            3,
            EventType.tool_finished,
            call_id="c1",
            step_key="market_1",
            tool_key="web_search",
            status="ok",
            sources=[{"title": "Отчёт", "url": "https://example.com"}],
        ),
        event(
            4,
            EventType.agent_result,
            step_key="market_1",
            summary="Рынок 12 млрд ₽",
            highlights=["Рост 18% в год"],
        ),
        event(
            5,
            EventType.delegation_finished,
            step_key="market_1",
            status="completed",
            duration_seconds=41.0,
        ),
    )

    assert len(nodes) == 1
    agent = nodes[0]
    assert agent["kind"] == "agent"
    assert agent["status"] == "completed"
    assert agent["summary"] == "Рынок 12 млрд ₽"
    assert agent["highlights"] == ["Рост 18% в год"]
    assert len(agent["children"]) == 1
    assert agent["children"][0]["input"] == {"query": "объём рынка EdTech"}
    assert agent["children"][0]["sources"][0]["url"] == "https://example.com"


def test_parallel_agents_keep_their_own_tools() -> None:
    """Инструменты двух одновременно работающих агентов не перемешиваются."""
    nodes = fold(
        event(1, EventType.delegation_started, step_key="a1", agent_key="a", agent_name="Первый"),
        event(2, EventType.delegation_started, step_key="b1", agent_key="b", agent_name="Второй"),
        event(3, EventType.tool_started, call_id="t1", step_key="a1", tool_key="web_search"),
        event(4, EventType.tool_started, call_id="t2", step_key="b1", tool_key="web_search"),
        event(
            5,
            EventType.tool_finished,
            call_id="t2",
            step_key="b1",
            tool_key="web_search",
            status="ok",
        ),
        event(6, EventType.delegation_finished, step_key="b1", status="completed"),
        event(
            7,
            EventType.tool_finished,
            call_id="t1",
            step_key="a1",
            tool_key="web_search",
            status="ok",
        ),
        event(8, EventType.delegation_finished, step_key="a1", status="completed"),
    )

    first, second = nodes
    assert [node["step_key"] for node in nodes] == ["a1", "b1"]
    assert len(first["children"]) == len(second["children"]) == 1
    assert first["children"][0]["call_id"] == "t1"
    assert second["children"][0]["call_id"] == "t2"


def test_full_pipeline_order_is_preserved() -> None:
    """Сценарий из нескольких кругов: порядок узлов повторяет ход работы."""
    nodes = fold(
        event(1, EventType.message_delta, text="Разберёмся."),
        event(2, EventType.tool_started, call_id="c1", tool_key="update_plan"),
        event(3, EventType.tool_finished, call_id="c1", tool_key="update_plan", status="ok"),
        event(
            4,
            EventType.plan_updated,
            steps=[{"id": "1", "title": "Изучить рынок", "status": "in_progress"}],
        ),
        event(5, EventType.delegation_started, step_key="s1", agent_key="a", agent_name="Первый"),
        event(6, EventType.delegation_finished, step_key="s1", status="completed"),
        event(7, EventType.message_delta, text="Первые выводы."),
        event(8, EventType.delegation_started, step_key="s2", agent_key="b", agent_name="Второй"),
        event(9, EventType.delegation_started, step_key="s3", agent_key="c", agent_name="Третий"),
        event(10, EventType.delegation_finished, step_key="s2", status="completed"),
        event(11, EventType.delegation_finished, step_key="s3", status="completed"),
        event(12, EventType.artifact_ready, artifact_id="f1", kind="pdf", title="Отчёт"),
        event(13, EventType.message_delta, text="Готово."),
        event(14, EventType.run_finished, status="completed"),
    )

    assert [node["kind"] for node in nodes] == [
        "text",
        "tool",
        "plan",
        "agent",
        "text",
        "agent",
        "agent",
        "artifact",
        "text",
    ]


def test_plan_updates_in_place() -> None:
    """Повторные обновления плана не плодят карточки."""
    nodes = fold(
        event(1, EventType.plan_updated, steps=[{"id": "1", "title": "Шаг", "status": "pending"}]),
        event(2, EventType.message_delta, text="Работаю."),
        event(3, EventType.plan_updated, steps=[{"id": "1", "title": "Шаг", "status": "done"}]),
    )

    plans = [node for node in nodes if node["kind"] == "plan"]
    assert len(plans) == 1
    assert plans[0]["items"][0]["status"] == "done"
    # План остаётся на своём месте в ленте, а не переезжает в конец.
    assert nodes[0]["kind"] == "plan"


def test_unfinished_work_is_marked_interrupted() -> None:
    """Отмена хода закрывает всё, что осталось в работе."""
    nodes = fold(
        event(1, EventType.delegation_started, step_key="s1", agent_key="a", agent_name="Первый"),
        event(2, EventType.tool_started, call_id="c1", step_key="s1", tool_key="web_search"),
        event(3, EventType.tool_started, call_id="c2", tool_key="knowledge_search"),
        event(4, EventType.run_cancelled, reason="Остановлено пользователем"),
    )

    agent, tool = nodes
    assert agent["status"] == "interrupted"
    assert agent["children"][0]["status"] == "interrupted"
    assert tool["status"] == "interrupted"


def test_repeated_events_are_idempotent() -> None:
    """Повтор событий после переподключения не ломает структуру."""
    events = [
        event(1, EventType.delegation_started, step_key="s1", agent_key="a", agent_name="Первый"),
        event(2, EventType.tool_started, call_id="c1", step_key="s1", tool_key="web_search"),
        event(
            3,
            EventType.tool_finished,
            call_id="c1",
            step_key="s1",
            tool_key="web_search",
            status="ok",
        ),
    ]
    once = build_timeline(events)
    twice = build_timeline([*events, *events])

    assert len(twice) == 1
    assert len(twice[0]["children"]) == len(once[0]["children"]) == 1


def test_node_ids_are_stable() -> None:
    """Идентификаторы узлов выводятся из seq — одинаковы на сервере и клиенте."""
    nodes = fold(
        event(7, EventType.message_delta, text="Привет"),
        event(8, EventType.tool_started, call_id="c1", tool_key="web_search"),
    )
    assert [node["id"] for node in nodes] == ["e7", "e8"]


def test_leaked_content_is_removed_from_saved_text() -> None:
    """Сохранённый текст проходит ту же проверку, что и итоговый ответ."""
    nodes = fold(event(1, EventType.message_delta, text="Ключ sk-abcdefghijklmnopqrstuvwxyz"))
    assert "sk-abcdefghijklmnopqrstuvwxyz" not in nodes[0]["text"]
    assert "[удалено]" in nodes[0]["text"]


def test_empty_text_nodes_are_dropped() -> None:
    """Пустые фрагменты не попадают в сохранённый пайплайн."""
    builder = TimelineBuilder()
    builder.apply(event(1, EventType.message_delta, text="   "))
    assert build_timeline([event(1, EventType.message_delta, text="   ")]) == []
    assert len(builder.nodes) == 1
