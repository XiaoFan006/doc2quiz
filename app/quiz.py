"""doc2quiz 核心逻辑：文本截断、调用大模型出题、容错解析 JSON。"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass

from openai import OpenAI

# 长文档先截断：DeepSeek 便宜但不代表不要钱，且过长内容会拖慢响应
MAX_CHARS = 6000

DIFFICULTY_LABELS = {
    "easy": "简单（侧重概念记忆）",
    "medium": "中等（侧重理解与区分）",
    "hard": "困难（侧重推理与易混点辨析）",
}


@dataclass
class Question:
    """一道单选题。"""

    question: str
    options: list[str]
    answer: int  # 正确选项的下标，0 开始
    explanation: str


def check_material(text: str) -> str | None:
    """粗筛输入材料，不合格返回提示语，合格返回 None。

    为什么要筛：模型对垃圾输入也会一本正经地出题（比如数某个字母出现几次），
    既浪费额度又误导用户。这里只在明显不对劲时拦截，不追求精确判断。
    """
    stripped = text.strip()

    if len(stripped) < 30:
        return f"材料太短了（只有 {len(stripped)} 个字符），至少需要 30 个字符。"

    if not re.search(r"[\u4e00-\u9fff]", stripped):
        # 没有中文时，看是否为有意义的英文句子：要求出现空格和常见英文单词
        words = re.findall(r"[A-Za-z]{2,}", stripped)
        if len(words) < 8:
            return "材料里似乎没有可读的内容（中文或完整的英文句子），请检查是否粘贴正确。"

    return None


def truncate_text(text: str, max_chars: int = MAX_CHARS) -> str:
    """去掉首尾空白后按上限截断，避免超长文本浪费额度。"""
    text = text.strip()
    return text[:max_chars]


def build_prompt(text: str, num_questions: int, difficulty: str) -> str:
    """构造出题提示词。严格要求 JSON 输出，并约束答案必须是合法下标。"""
    difficulty_desc = DIFFICULTY_LABELS.get(difficulty, DIFFICULTY_LABELS["medium"])
    return f"""你是一位严谨的大学老师，擅长根据学习材料出题。

请根据下面的材料，出 {num_questions} 道单选题，难度要求：{difficulty_desc}。

硬性要求：
1. 每道题必须有 4 个选项，有且只有一个正确答案。
2. 答案必须是 0 到 3 之间的整数，0 表示 A，1 表示 B，2 表示 C，3 表示 D。
3. 每道题的解析控制在 50 字以内，直接说明为什么选它，不必逐条反驳错误选项。
4. 只输出 JSON，不要输出任何解释性文字，不要使用 Markdown 代码块。

输出格式必须严格如下：
{{
  "questions": [
    {{
      "question": "题目内容",
      "options": ["选项A", "选项B", "选项C", "选项D"],
      "answer": 0,
      "explanation": "解析内容"
    }}
  ]
}}

材料：
---
{text}
---"""


def extract_json(raw: str) -> dict:
    """从模型输出里抠出 JSON。

    真实场景中模型可能返回 Markdown 代码块、前后带解释文字，
    所以这里做三层容错：直接解析 → 去代码块 → 截取第一个花括号区间。
    """
    raw = raw.strip()

    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass

    fenced = re.search(r"```(?:json)?\s*(.*?)```", raw, re.S)
    if fenced:
        try:
            return json.loads(fenced.group(1).strip())
        except json.JSONDecodeError:
            pass

    start, end = raw.find("{"), raw.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(raw[start : end + 1])
        except json.JSONDecodeError:
            pass

    raise ValueError("模型返回的内容不是合法 JSON，无法解析")


def _normalize_question(item: object) -> Question | None:
    """校验单道题，字段不合法返回 None（丢弃坏题而不是让页面崩掉）。"""
    if not isinstance(item, dict):
        return None
    try:
        question = str(item["question"]).strip()
        options = [str(o).strip() for o in item["options"]]
        answer = int(item["answer"])
        explanation = str(item.get("explanation", "")).strip()
    except (KeyError, TypeError, ValueError):
        return None

    if not question or len(options) != 4 or not 0 <= answer < len(options):
        return None
    return Question(question, options, answer, explanation)


def parse_questions(payload: dict) -> list[Question]:
    """把 JSON 转成 Question 列表，同时校验字段合法性。

    模型偶尔会给出 3 个选项、答案越界或缺少字段，这里直接跳过坏题而不是崩溃。
    """
    items = payload.get("questions")
    if not isinstance(items, list):
        raise ValueError("返回结果缺少 questions 列表")

    questions = [q for item in items if (q := _normalize_question(item)) is not None]
    if not questions:
        raise ValueError("模型没有返回任何有效题目")
    return questions


def make_client(api_key: str, base_url: str, model: str) -> tuple[OpenAI, str]:
    """创建 DeepSeek 客户端。DeepSeek 兼容 OpenAI 接口，只换 base_url 即可。"""
    return OpenAI(api_key=api_key, base_url=base_url), model


class JsonObjectScanner:
    """增量式 JSON 对象扫描器。

    流式输出时 JSON 是一段段到达的，不可能等整个响应结束再解析，
    否则「边生成边显示」就变回了干等。

    做法：内部维护一个栈记录每个 `{` 的位置，遇到 `}` 就切出一段配平的对象。
    关键点是**只扫描新增的部分**，否则每来一个片段把全量重扫一遍，
    同一道题会被反复切出来，导致题目重复显示。
    """

    def __init__(self) -> None:
        self.buffer = ""
        self.stack: list[int] = []
        self.pos = 0
        self.in_string = False
        self.escaped = False

    def feed(self, delta: str) -> Iterator[str]:
        """追加新片段，返回本次新完成的完整对象。"""
        self.buffer += delta

        while self.pos < len(self.buffer):
            i = self.pos
            ch = self.buffer[i]

            if self.in_string:
                if self.escaped:
                    self.escaped = False
                elif ch == "\\":
                    self.escaped = True
                elif ch == '"':
                    self.in_string = False
            elif ch == '"':
                self.in_string = True
            elif ch == "{":
                self.stack.append(i)
            elif ch == "}" and self.stack:
                begin = self.stack.pop()
                yield self.buffer[begin : i + 1]

            self.pos += 1


@dataclass
class Usage:
    """一次调用的 token 用量。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    def __str__(self) -> str:
        return f"输入 {self.prompt_tokens} + 输出 {self.completion_tokens} = {self.total_tokens} token"


def stream_questions(
    client: OpenAI,
    model: str,
    text: str,
    num_questions: int,
    difficulty: str,
    usage: Usage | None = None,
) -> Iterator[Question]:
    """流式生成题目：每产生一道完整题目就立刻 yield 出来。

    界面可以在第一道题出来时就开始渲染，不用等全部生成完。
    传入 usage 对象时，调用结束后它会被填入本次的真实用量。
    """
    stream = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": "你是严格的出题工具，只输出合法 JSON。"},
            {"role": "user", "content": build_prompt(text, num_questions, difficulty)},
        ],
        temperature=0.7,
        stream=True,
        # 流式请求默认不返回用量，必须显式要求，否则拿不到 token 数
        stream_options={"include_usage": True},
    )

    scanner = JsonObjectScanner()
    yielded = 0
    for chunk in stream:
        # 有些服务商会单独发一个只带 usage 的收尾 chunk，没有 choices
        if getattr(chunk, "usage", None):
            if usage is not None:
                usage.prompt_tokens = chunk.usage.prompt_tokens or 0
                usage.completion_tokens = chunk.usage.completion_tokens or 0

        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta.content or ""
        if not delta:
            continue

        for raw_obj in scanner.feed(delta):
            # 外层 {"questions": [...]} 也会被切出来，但它没有 question 字段，会被过滤掉
            try:
                payload = json.loads(raw_obj)
            except json.JSONDecodeError:
                continue
            question = _normalize_question(payload)
            if question is not None:
                yielded += 1
                yield question

    if yielded == 0:
        raise ValueError("模型没有返回有效题目，请重试或换一段材料")


def generate_questions(
    client: OpenAI,
    model: str,
    text: str,
    num_questions: int,
    difficulty: str,
) -> list[Question]:
    """一次性生成全部题目（供测试与命令行使用）。"""
    return list(stream_questions(client, model, text, num_questions, difficulty))
