"""核心逻辑的离线测试：不联网、不消耗额度。"""

import json

import pytest

from quiz import (
    JsonObjectScanner,
    Question,
    Usage,
    build_prompt,
    check_material,
    extract_json,
    parse_questions,
    truncate_text,
)


def scan(raw: str, step: int = 1) -> list[str]:
    """把文本按 step 长度切块喂给扫描器，返回所有切出的对象。"""
    scanner = JsonObjectScanner()
    out: list[str] = []
    for i in range(0, len(raw), step):
        out.extend(scanner.feed(raw[i : i + step]))
    return out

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


def test_scanner_only_returns_complete_objects():
    assert scan('{"questions": [{"a": 1') == []
    assert scan('{"questions": [{"a": 1}]') == ['{"a": 1}']
    assert scan('{"questions": [{"a": 1}]}') == ['{"a": 1}', '{"questions": [{"a": 1}]}']


def test_scanner_no_duplicates_across_chunks():
    """关键回归：分多次喂、逐字符喂，结果必须一致且不重复。"""
    raw = '{"questions": [{"question": "Q1", "answer": 0}, {"question": "Q2", "answer": 1}]}'
    single = scan(raw, step=len(raw))
    per_char = scan(raw, step=1)
    assert single == per_char
    assert per_char.count('{"question": "Q1", "answer": 0}') == 1


def test_first_question_available_before_outer_closes():
    """核心诉求：外层还没闭合时，第一道题就该已经能拿出来。"""
    raw = '{"questions": [{"question": "Q1", "options": ["A", "B", "C", "D"], "answer": 0},'
    assert scan(raw) == ['{"question": "Q1", "options": ["A", "B", "C", "D"], "answer": 0}']


def test_scanner_ignore_braces_inside_strings():
    raw = '{"question": "用 {花括号} 举例", "options": ["A", "B", "C", "D"], "answer": 0}'
    assert scan(raw) == [raw]


def test_scanner_handle_escaped_quote():
    raw = '{"question": "他说 \\"你好\\"", "options": ["A", "B", "C", "D"], "answer": 0}'
    assert scan(raw) == [raw]


def test_streaming_two_questions_parsed_in_order():
    """模拟流式到达：一次喂一个字符，两题都应被完整解析出来。"""
    from quiz import _normalize_question

    payload = {
        "questions": [
            {"question": "Q1", "options": ["A", "B", "C", "D"], "answer": 0, "explanation": "e1"},
            {"question": "Q2", "options": ["A", "B", "C", "D"], "answer": 2, "explanation": "e2"},
        ]
    }
    raw = json.dumps(payload, ensure_ascii=False)

    found = [
        q
        for obj in scan(raw)
        if (q := _normalize_question(json.loads(obj))) is not None
    ]

    assert [q.question for q in found] == ["Q1", "Q2"]
    assert [q.answer for q in found] == [0, 2]


# ---------- 输入质量检查 ----------

GOOD_CN = "对任意一个节点，任一时刻，流入节点的电流之和等于流出节点的电流之和。"


def test_check_material_accepts_chinese_text():
    assert check_material(GOOD_CN) is None


def test_check_material_accepts_english_sentences():
    text = "A binary search tree is a tree data structure where every node has at most two children."
    assert check_material(text) is None


def test_check_material_rejects_keyboard_mash():
    # 22 个字符合法但没意义，应先被长度规则拦下
    assert check_material("adsnwqjkfnbqwiofqolfkq") is not None
    # 够长但仍是乱敲的字符，应由「可读内容」规则拦下
    issue = check_material("adsnwqjkfnbqwiofqolfkq" * 3)
    assert issue is not None and "可读" in issue


def test_check_material_rejects_too_short():
    issue = check_material("电流")
    assert issue is not None and "太短" in issue


def test_check_material_rejects_empty_and_whitespace():
    assert check_material("") is not None
    assert check_material("     \n\t ") is not None


# ---------- token 用量 ----------


def test_usage_total_and_format():
    u = Usage(prompt_tokens=280, completion_tokens=520)
    assert u.total_tokens == 800
    assert "输入 280 + 输出 520 = 800 token" == str(u)


def test_usage_defaults_to_zero():
    u = Usage()
    assert u.total_tokens == 0
