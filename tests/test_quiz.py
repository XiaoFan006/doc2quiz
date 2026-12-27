"""核心逻辑的离线测试：不联网、不消耗额度。"""

import json

import pytest
from fake_api import FakeClient, choice_question, short_question

from quiz import (
    Grade,
    JsonObjectScanner,
    Question,
    Usage,
    build_prompt,
    check_material,
    describe_error,
    extract_json,
    grade_short_answers,
    parse_questions,
    score_quiz,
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

SHORT_ITEM = {
    "question": "简述基尔霍夫电流定律。",
    "reference_answer": "流入节点的电流之和等于流出节点的电流之和。",
    "explanation": "抓住节点。",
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
    assert questions[0].kind == "choice"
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


# ---------- 题型 ----------


def test_prompt_defaults_to_choice():
    prompt = build_prompt("材料", 5, "hard")
    assert "5 道单选题" in prompt and "reference_answer" not in prompt


def test_short_prompt_asks_for_reference_answers():
    prompt = build_prompt("材料", 3, "easy", "short")
    assert "3 道简答题" in prompt and "reference_answer" in prompt


def test_mixed_prompt_contains_both_formats():
    prompt = build_prompt("材料", 4, "easy", "mixed")
    assert "交替" in prompt and "options" in prompt and "reference_answer" in prompt


def test_parse_short_answer_question():
    (question,) = parse_questions({"questions": [SHORT_ITEM]})
    assert question.kind == "short"
    assert question.reference_answer == SHORT_ITEM["reference_answer"]
    assert question.options == [] and question.answer is None


def test_parse_mixed_keeps_order():
    questions = parse_questions({"questions": [SHORT_ITEM, VALID["questions"][0], SHORT_ITEM]})
    assert [q.kind for q in questions] == ["short", "choice", "short"]


def test_short_question_without_reference_is_dropped():
    with pytest.raises(ValueError):
        parse_questions({"questions": [{"question": "没有参考答案", "explanation": "x"}]})


def test_reference_answer_in_answer_field_is_accepted():
    # 模型偶尔不按格式，把参考答案写进 answer 字段
    (question,) = parse_questions({"questions": [{"question": "题目", "answer": "参考答案文本"}]})
    assert question.kind == "short" and question.reference_answer == "参考答案文本"


# ---------- 简答题批改 ----------

GRADED = json.dumps(
    {
        "grades": [
            {"id": 1, "verdict": "correct", "feedback": "要点齐全"},
            {"id": 2, "verdict": "PARTIAL", "feedback": "漏了节点"},
        ]
    }
)


def test_grade_parses_verdicts_in_order():
    grades = grade_short_answers(
        FakeClient(GRADED), "test-model", [(short_question(), "甲"), (short_question(), "乙")]
    )
    assert [(g.verdict, g.feedback) for g in grades] == [("correct", "要点齐全"), ("partial", "漏了节点")]


def test_grade_marks_invalid_or_missing_as_ungraded():
    content = json.dumps({"grades": [{"id": 1, "verdict": "maybe"}, "不是对象"]})
    grades = grade_short_answers(FakeClient(content), "test-model", [(short_question(), "a")] * 3)
    assert [g.verdict for g in grades] == ["ungraded"] * 3


def test_grade_keeps_wrong_verdict():
    """回归：答错是 0 分，但必须是「已批改」，不能被当成未能批改。"""
    content = json.dumps({"grades": [{"id": 1, "verdict": "wrong", "feedback": "答非所问"}]})
    grades = grade_short_answers(FakeClient(content), "test-model", [(short_question(), "a")])
    assert [(g.verdict, g.feedback) for g in grades] == [("wrong", "答非所问")]
    assert score_quiz([short_question()], ["a"], {0: grades[0]}) == (0.0, 1, 0, 0)


def test_grade_sends_questions_and_answers():
    client = FakeClient('{"grades": []}')
    grade_short_answers(client, "test-model", [(short_question(), "我写的答案")])
    sent = client.last_messages[-1]["content"]
    assert "流入节点的电流之和等于流出节点的电流之和。" in sent
    assert "我写的答案" in sent


def test_grade_records_usage():
    usage = Usage()
    grade_short_answers(FakeClient("{}", 300, 40), "test-model", [(short_question(), "a")], usage=usage)
    assert usage.total_tokens == 340


# ---------- 计分 ----------


def test_score_mixed_quiz():
    questions = [choice_question(), short_question(), short_question()]
    answers = [1, "答得对", "答对一半"]
    grades = {1: Grade("correct"), 2: Grade("partial")}
    # 单选 1 分 + 简答 1 分 + 简答答对一半 0.5 分
    assert score_quiz(questions, answers, grades) == (2.5, 3, 0, 0)


def test_score_counts_unanswered_as_wrong():
    assert score_quiz([choice_question(), short_question()], [None, ""], {}) == (0.0, 2, 2, 0)


def test_score_excludes_ungraded_short_answers():
    assert score_quiz([choice_question(), short_question()], [1, "答案"], {}) == (1.0, 1, 0, 1)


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


# ---------- 报错提示 ----------


def test_describe_error_rate_limit():
    # 中转接口实际返回过的报错
    exc = RuntimeError("Error code: 503 - All upstream accounts are rate limited, please retry later")
    assert "繁忙" in describe_error(exc)


def test_describe_error_by_status_code():
    class HttpError(Exception):
        def __init__(self, status: int) -> None:
            super().__init__("something went wrong")
            self.status_code = status

    assert "API Key" in describe_error(HttpError(401))
    assert "额度不足" in describe_error(HttpError(402))
    assert "繁忙" in describe_error(HttpError(429))


def test_describe_error_network():
    assert "连不上" in describe_error(ConnectionError("Connection error."))


def test_describe_error_keeps_unknown_message():
    assert describe_error(ValueError("模型返回的内容不是合法 JSON")) == "模型返回的内容不是合法 JSON"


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


@pytest.mark.parametrize("answer", [True, 1.9, None, "A", {}, []])
def test_choice_rejects_invalid_answer_types(answer):
    item = dict(VALID["questions"][0], answer=answer)
    with pytest.raises(ValueError):
        parse_questions({"questions": [item]})


def test_numeric_string_answer_remains_choice():
    item = dict(VALID["questions"][0], answer="1")
    q = parse_questions({"questions": [item]})[0]
    assert q.kind == "choice" and q.answer == 1


@pytest.mark.parametrize("options", [[], None])
def test_short_question_accepts_empty_options(options):
    q = parse_questions({"questions": [dict(SHORT_ITEM, options=options)]})[0]
    assert q.kind == "short" and q.reference_answer == SHORT_ITEM["reference_answer"]


@pytest.mark.parametrize("options", [["A", "B"], ["A", "A", "C", "D"], ["A", "", "C", "D"]])
def test_invalid_nonempty_choices_do_not_fall_back_to_short(options):
    with pytest.raises(ValueError):
        parse_questions({"questions": [dict(SHORT_ITEM, options=options, answer=0)]})


def test_grade_accepts_numeric_string_ids_and_null_feedback():
    from quiz import parse_grades
    grades = parse_grades({"grades": [
        {"id": "2", "verdict": "wrong", "feedback": None},
        {"id": "1", "verdict": "correct", "feedback": 123},
    ]}, 2)
    assert [(g.verdict, g.feedback) for g in grades] == [("correct", ""), ("wrong", "")]


@pytest.mark.parametrize("identifier", [True, False, "0", "3", "1.0", "-1", "one", "1" * 5000])
def test_grade_rejects_invalid_ids(identifier):
    from quiz import parse_grades
    assert parse_grades({"grades": [{"id": identifier, "verdict": "correct"}]}, 2)[0].verdict == "ungraded"


def test_grade_duplicate_numeric_string_id_is_not_scored():
    from quiz import parse_grades
    grades = parse_grades({"grades": [
        {"id": 1, "verdict": "correct"}, {"id": "1", "verdict": "wrong"},
    ]}, 1)
    assert grades[0].verdict == "ungraded"


@pytest.mark.parametrize("options", [["A", "A", "C", "D"], ["A", " ", "C", "D"], "ABCD", [1, 2, 3, 4]])
def test_choice_rejects_bad_options(options):
    with pytest.raises(ValueError):
        parse_questions({"questions": [dict(VALID["questions"][0], options=options)]})


def test_grades_match_ids_when_middle_result_missing():
    from quiz import parse_grades
    grades = parse_grades({"grades": [
        {"id": 3, "verdict": "wrong"},
        {"id": 1, "verdict": "correct"},
    ]}, 3)
    assert [g.verdict for g in grades] == ["correct", "ungraded", "wrong"]


def test_duplicate_or_missing_grade_ids_are_not_scored():
    from quiz import parse_grades
    grades = parse_grades({"grades": [
        {"id": 1, "verdict": "correct"},
        {"id": 1, "verdict": "wrong"},
        {"verdict": "correct"},
        {"id": True, "verdict": "correct"},
    ]}, 2)
    assert [g.verdict for g in grades] == ["ungraded", "ungraded"]


def test_stream_filters_wrong_type_duplicates_and_excess_and_closes():
    from types import SimpleNamespace
    from quiz import stream_questions

    class Stream:
        closed = False
        def __iter__(self):
            items = [SHORT_ITEM, VALID["questions"][0], VALID["questions"][0],
                     dict(VALID["questions"][0], question="第二题")]
            yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(
                content=json.dumps({"questions": items})))], usage=None)
            yield SimpleNamespace(choices=[], usage=SimpleNamespace(prompt_tokens=10, completion_tokens=20))
        def close(self):
            self.closed = True

    stream = Stream()
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: stream)))
    usage = Usage()
    questions = list(stream_questions(client, "test", "材料", 1, "easy", usage=usage))
    assert len(questions) == 1 and questions[0].kind == "choice"
    assert stream.closed and usage.total_tokens == 30


def test_stream_closes_when_connection_fails():
    from types import SimpleNamespace
    from quiz import stream_questions

    class Stream:
        closed = False
        def __iter__(self):
            raise ConnectionError("断开")
            yield
        def close(self):
            self.closed = True

    stream = Stream()
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: stream)))
    with pytest.raises(ConnectionError):
        list(stream_questions(client, "test", "材料", 3, "easy"))
    assert stream.closed


def test_grading_rejects_oversized_answer_before_api_call():
    from quiz import MAX_ANSWER_CHARS
    client = FakeClient('{}')
    with pytest.raises(ValueError, match="最多"):
        grade_short_answers(client, "test", [(short_question(), "字" * (MAX_ANSWER_CHARS + 1))])
    assert client.last_messages is None
