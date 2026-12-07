"""doc2quiz 核心逻辑：文本截断、调用大模型出题、容错解析 JSON。"""

from __future__ import annotations

import json
import re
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
3. 每道题都要给出解析，说明为什么选这个答案、其他选项错在哪里。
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


def parse_questions(payload: dict) -> list[Question]:
    """把 JSON 转成 Question 列表，同时校验字段合法性。

    模型偶尔会给出 3 个选项、答案越界或缺少字段，这里直接跳过坏题而不是崩溃。
    """
    items = payload.get("questions")
    if not isinstance(items, list):
        raise ValueError("返回结果缺少 questions 列表")

    questions: list[Question] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            question = str(item["question"]).strip()
            options = [str(o).strip() for o in item["options"]]
            answer = int(item["answer"])
            explanation = str(item.get("explanation", "")).strip()
        except (KeyError, TypeError, ValueError):
            continue

        if not question or len(options) != 4 or not 0 <= answer < len(options):
            continue
        questions.append(Question(question, options, answer, explanation))

    if not questions:
        raise ValueError("模型没有返回任何有效题目")
    return questions


def make_client(api_key: str, base_url: str, model: str) -> tuple[OpenAI, str]:
    """创建 DeepSeek 客户端。DeepSeek 兼容 OpenAI 接口，只换 base_url 即可。"""
    return OpenAI(api_key=api_key, base_url=base_url), model


def generate_questions(
    client: OpenAI,
    model: str,
    text: str,
    num_questions: int,
    difficulty: str,
) -> list[Question]:
    """调用大模型生成题目。"""
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": "你是严格的出题工具，只输出合法 JSON。"},
            {"role": "user", "content": build_prompt(text, num_questions, difficulty)},
        ],
        temperature=0.7,
    )
    return parse_questions(extract_json(response.choices[0].message.content or ""))
