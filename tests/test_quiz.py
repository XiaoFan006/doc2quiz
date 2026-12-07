"""核心逻辑的离线测试：不联网、不消耗额度。"""

import json

import pytest

from quiz import Question, build_prompt, extract_json, parse_questions, truncate_text

VALID = {
    "questions": [
        {
            "question": "Python 中列表用哪个符号定义？",
            "options": ["()", "[]", "{}", "<>"],
            "answer": 1,
            "explanation": "列表使用方括号。",
        }
    ]
}


def test_truncate_text():
    assert truncate_text("  abc  ") == "abc"
    assert len(truncate_text("x" * 100, 10)) == 10


def test_prompt_contains_params():
    prompt = build_prompt("材料", 5, "hard")
    assert "5 道" in prompt and "困难" in prompt and "材料" in prompt


def test_extract_plain_json():
    assert extract_json(json.dumps(VALID)) == VALID


def test_extract_fenced_json():
    raw = "好的，结果如下：\n```json\n" + json.dumps(VALID) + "\n```\n"
    assert extract_json(raw) == VALID


def test_extract_json_with_chatter():
    raw = "以下是题目：" + json.dumps(VALID) + " 希望有帮助。"
    assert extract_json(raw) == VALID


def test_extract_invalid_raises():
    with pytest.raises(ValueError):
        extract_json("抱歉，我无法完成")


def test_parse_valid():
    questions = parse_questions(VALID)
    assert len(questions) == 1
    assert isinstance(questions[0], Question)
    assert questions[0].answer == 1


def test_parse_skips_bad_items():
    payload = {
        "questions": [
            {"question": "缺选项", "options": ["A", "B"], "answer": 0},
            {"question": "答案越界", "options": ["A", "B", "C", "D"], "answer": 9},
            {"question": "正常题", "options": ["A", "B", "C", "D"], "answer": 2, "explanation": ""},
        ]
    }
    questions = parse_questions(payload)
    assert [q.question for q in questions] == ["正常题"]


def test_parse_empty_raises():
    with pytest.raises(ValueError):
        parse_questions({"questions": []})
