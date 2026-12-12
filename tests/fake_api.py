"""测试用的替身：不联网的假模型客户端，以及几道样例题。"""

from __future__ import annotations

from types import SimpleNamespace

from quiz import Question


class FakeClient:
    """模仿 OpenAI 客户端：直接返回预设内容，并记下发出去的消息。"""

    def __init__(self, content: str, prompt_tokens: int = 0, completion_tokens: int = 0) -> None:
        self._content = content
        self._usage = SimpleNamespace(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens)
        self.last_messages: list | None = None
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.last_messages = kwargs["messages"]
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=self._content))],
            usage=self._usage,
        )


def choice_question(answer: int = 1) -> Question:
    """一道单选题样例。"""
    return Question("choice", "列表用哪种符号定义？", ["()", "[]", "{}", "<>"], answer, "列表用方括号。")


def short_question() -> Question:
    """一道简答题样例。"""
    return Question(
        "short",
        "简述基尔霍夫电流定律。",
        [],
        None,
        "抓住「节点」两个字。",
        "流入节点的电流之和等于流出节点的电流之和。",
    )
