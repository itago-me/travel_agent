"""阶段 10 A1：把「需求缺什么」明确告诉模型。

## 为什么需要这一层

工具 schema（``TransportSearchRequest`` 等）已经把出发地、目的地、日期、人数
声明为必填，模型从 JSON Schema 的 ``required`` 能看出来。**但它看不出「缺了
该问还是该猜」。**

后果很具体：模型可以用一个臆造的日期把工具调用填满，工具会成功返回，结果是
顾问从未要求过的行程——而且没有任何地方记录"这个日期是猜的"。

这里补的就是这一层：每轮把「已确认 / 缺失」写进 system prompt，并明确要求
先追问。它和已有的「方案版本 id 注入」是同一类设计——那个模式已经证明有效
（修掉了模型复用旧版本 id 的问题）。

## 边界

- 已有选定方案时不再提示（方案都做完了，再追问只会打断顾问）；
- 只提示，不阻断：工具仍可调用，是否追问由模型判断；
- 不校验日期是否合理（那是另一个问题，需要单独的 validator）。
"""

from __future__ import annotations

import json

import pytest

from travel_agent.agent_context import (
    REQUIRED_REQUIREMENT_FIELDS,
    _render_requirement_gaps,
    build_memory_context,
    requirement_gaps,
)


def _memory(requirements: dict, **extra):
    return build_memory_context(
        {"current_trip_requirements": requirements, **extra}
    )


# ---------------------------------------------------------------------------
# requirement_gaps：纯函数，划分已确认与缺失
# ---------------------------------------------------------------------------


def test_every_planning_field_is_covered_by_the_constant():
    """字段清单是这条链路的单一事实来源，顺序即追问优先级。"""
    keys = [key for key, _ in REQUIRED_REQUIREMENT_FIELDS]

    assert keys == [
        "destination",
        "origin",
        "start_date",
        "end_date",
        "traveler_count",
    ]


def test_nothing_confirmed_means_everything_is_missing():
    confirmed, missing = requirement_gaps({})

    assert confirmed == []
    assert len(missing) == len(REQUIRED_REQUIREMENT_FIELDS)


def test_partially_filled_requirements_report_only_the_gaps():
    confirmed, missing = requirement_gaps(
        {"destination": "杭州", "traveler_count": 2}
    )

    assert confirmed == ["目的地", "出行人数"]
    assert missing == ["出发地", "出发日期", "返程日期"]


def test_zero_traveler_count_counts_as_missing():
    """0 人没法查询；按缺失处理比让模型拿 0 去打工具更安全。"""
    _, missing = requirement_gaps({"traveler_count": 0})

    assert "出行人数" in missing


def test_empty_string_counts_as_missing():
    _, missing = requirement_gaps({"origin": ""})

    assert "出发地" in missing


def test_complete_requirements_report_no_gaps():
    confirmed, missing = requirement_gaps(
        {
            "destination": "杭州",
            "origin": "北京",
            "start_date": "2026-05-01",
            "end_date": "2026-05-04",
            "traveler_count": 2,
        }
    )

    assert missing == []
    assert len(confirmed) == 5


# ---------------------------------------------------------------------------
# 渲染：给模型看的文本
# ---------------------------------------------------------------------------


def test_rendered_text_names_both_confirmed_and_missing_fields():
    text = _render_requirement_gaps(_memory({"destination": "杭州"}))

    assert "已确认 目的地" in text
    assert "缺失 出发地、出发日期、返程日期、出行人数" in text


def test_rendered_text_forbids_guessing():
    """关键的一句：明确说不要自行假设，而不是只说"这些字段必填"。"""
    text = _render_requirement_gaps(_memory({}))

    assert "必须先向顾问确认" in text
    assert "不要自行假设" in text


def test_nothing_is_rendered_when_requirements_are_complete():
    """全部确认时不多说一句，避免每轮都重复同样的提示。"""
    memory = _memory(
        {
            "destination": "杭州",
            "origin": "北京",
            "start_date": "2026-05-01",
            "end_date": "2026-05-04",
            "traveler_count": 2,
        }
    )

    assert _render_requirement_gaps(memory) == ""


def test_nothing_is_rendered_once_a_version_is_selected():
    """方案已选定就不再追问：缺的字段多半是"客户没提但方案做完了"。"""
    memory = _memory(
        {"destination": "杭州"}, selected_itinerary_version_id="version-1"
    )

    assert _render_requirement_gaps(memory) == ""


# ---------------------------------------------------------------------------
# 中间件：真的进了 system prompt
# ---------------------------------------------------------------------------


class _RecordingHandler:
    """捕获传给模型的 ModelRequest。"""

    def __init__(self):
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        return "ok"


class _StateMessage:
    def __init__(self, content):
        self.content = content


@pytest.fixture
def middleware():
    from travel_agent.agent_context import TravelMemoryMiddleware

    return TravelMemoryMiddleware(model=None)


def _run(middleware, state):
    from langchain_core.messages import SystemMessage

    from travel_agent.agent_context import TravelMemoryContext  # noqa: F401
    from langchain.agents.middleware.types import ModelRequest

    handler = _RecordingHandler()
    request = ModelRequest(
        model=None,
        system_message=SystemMessage(content="基础提示"),
        messages=[],
        state=state,
    )
    middleware.wrap_model_call(request, handler)
    return handler.requests[0].system_message.content


def test_middleware_injects_gaps_even_with_no_other_memory(middleware):
    """这条是重点：原本没有任何记忆时也不会注入；现在缺口提示独立成块。"""
    content = _run(middleware, {"current_trip_requirements": {}})

    assert "方案所需信息" in content
    assert "必须先向顾问确认" in content


def test_middleware_injects_alongside_existing_memory(middleware):
    content = _run(
        middleware,
        {
            "current_trip_requirements": {"destination": "杭州"},
            "conversation_summary": "客户想去杭州。",
        },
    )

    assert "本轮明确需求" in content
    assert "缺失 出发地、出发日期、返程日期、出行人数" in content


def test_middleware_omits_the_memory_block_but_keeps_the_gap_block(middleware):
    """完全没有记忆时不注入记忆块，但缺口提示仍在。"""
    content = _run(middleware, {})

    assert "本轮明确需求" not in content
    assert "方案所需信息" in content


def test_middleware_drops_the_gap_block_once_plan_is_selected(middleware):
    """需求齐全且已选定方案：不再出现缺口提示。

    记忆块仍会注入（``current_requirements`` 非空），所以断言的是「没有缺口
    提示」而不是「prompt 完全没变」——后者会与既有行为冲突。
    """
    content = _run(
        middleware,
        {
            "current_trip_requirements": {
                "destination": "杭州",
                "origin": "北京",
                "start_date": "2026-05-01",
                "end_date": "2026-05-04",
                "traveler_count": 2,
            },
            "selected_itinerary_version_id": "version-1",
        },
    )

    assert "方案所需信息" not in content
    assert "必须先向顾问确认" not in content


# ---------------------------------------------------------------------------
# 端到端：经过真正的 agent 装配，这段文本确实到达模型
# ---------------------------------------------------------------------------


def test_gap_prompt_reaches_the_model_through_the_agent(monkeypatch, tmp_path):
    """前面的测试直接调中间件；这条走 create_agent_app，证明它真被装上。"""
    from langgraph.checkpoint.memory import InMemorySaver

    from travel_agent.agent import AgentSettings, create_agent_app

    monkeypatch.setattr(
        "travel_agent.agent._import_chat_openai",
        lambda: _recording_chat_model_factory(),
    )
    agent = create_agent_app(
        tmp_path / "travel.db",
        AgentSettings(model_name="offline"),
        tools=[],
        checkpointer=InMemorySaver(),
    )

    result = agent.invoke(
        {
            "current_trip_requirements": {"destination": "杭州"},
            "messages": [{"role": "user", "content": "帮我看看酒店"}],
        },
        {"configurable": {"thread_id": "gap-thread"}},
    )

    system_prompt = json.loads(result["messages"][-1].content)[0]["content"]
    assert "方案所需信息" in system_prompt
    assert "缺失 出发地、出发日期、返程日期、出行人数" in system_prompt


def _recording_chat_model_factory():
    """把模型实际收到的 messages 原样回显，便于断言 system prompt。"""
    from typing import Any

    from langchain_core.language_models.chat_models import BaseChatModel
    from langchain_core.messages import AIMessage
    from langchain_core.outputs import ChatGeneration, ChatResult

    class Recording(BaseChatModel):
        @property
        def _llm_type(self) -> str:
            return "recording"

        def bind_tools(self, tools, **kwargs):
            return self

        def _generate(self, messages, stop=None, run_manager=None, **kwargs: Any):
            return ChatResult(
                generations=[
                    ChatGeneration(
                        message=AIMessage(
                            content=json.dumps(
                                [
                                    {"type": m.type, "content": m.content}
                                    for m in messages
                                ],
                                ensure_ascii=False,
                            )
                        )
                    )
                ]
            )

    return lambda **kwargs: Recording()
