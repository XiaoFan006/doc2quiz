"""上线前复查，覆盖模式切换、清单编辑、跨批次批改和文件完整性。"""

import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import quiz
from fake_api import FakeClient, choice_question, short_question
from study_plan import Batch, Plan


@pytest.fixture
def app():
    return AppTest.from_file(str(Path(__file__).parents[1] / "app" / "main.py"), default_timeout=10)


def mode(at, value):
    next(s for s in at.segmented_control if s.label == "练习模式").set_value(value).run()
    assert not at.exception


def button(at, label):
    return next(b for b in at.button if b.label == label)


def open_plan(at, plan):
    at.run()
    at.session_state["plan"] = plan
    at.session_state["plan_version"] = 1
    mode(at, "知识点全覆盖")


def test_editor_changes_survive_mode_switch(app):
    open_plan(app, Plan(["原文"], [["原始考点", "不需要的考点"]]))
    app.session_state["topics_1"] = {
        "edited_rows": {0: {"知识点": "修改后的考点"}, 1: {"选用": False}},
        "added_rows": [{"选用": True, "原文段": 1, "知识点": "手动新增"}],
        "deleted_rows": [],
    }
    app.run()
    assert not app.exception
    mode(app, "快速出题")
    mode(app, "知识点全覆盖")
    monkey = pytest.MonkeyPatch()
    sent = []
    import study_plan
    def record(plan, *args):
        sent.extend(plan.topics)
        raise ValueError("只检查清单")
    monkey.setattr(study_plan.Plan, "next_batch", record)
    monkey.setattr(quiz, "make_client", lambda *args: (FakeClient("{}"), "test"))
    monkey.setenv("DEEPSEEK_API_KEY", "test")
    try:
        button(app, "确认清单并生成第一批").click().run()
        assert not app.exception
        assert sent == [(1, "修改后的考点"), (1, "手动新增")]
    finally:
        monkey.undo()


def test_cannot_leave_unsubmitted_batch_by_generating_next(app):
    plan = Plan(["原文"], extracted=[["甲", "乙"]], topics=[(1, "甲"), (1, "乙")], batches=[Batch([1], [short_question()])])
    open_plan(app, plan)
    assert button(app, "生成下一批").disabled


def test_mixed_grades_survive_batch_and_mode_switch(app, monkeypatch):
    content = json.dumps({"grades": [{"id": "1", "verdict": "correct", "feedback": None}]})
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test")
    monkeypatch.setattr(quiz, "make_client", lambda *a: (FakeClient(content), "test"))
    plan = Plan(["原文"], extracted=[["甲", "乙", "丙"]], topics=[(1, "甲"), (1, "乙"), (1, "丙")],
                batches=[Batch([1, 2], [choice_question(), short_question()]),
                         Batch([3], [short_question()])], kind="mixed")
    open_plan(app, plan)
    app.radio[0].set_value(1)
    next(t for t in app.text_area if t.label == "你的答案").set_value("答案")
    button(app, "提交答案").click().run()
    button(app, "AI 批改简答题").click().run()
    assert not app.exception and app.metric[0].value == "2 / 2"
    app.selectbox[-1].set_value(1).run()
    next(t for t in app.text_area if t.label == "你的答案").set_value("另一答案")
    button(app, "提交答案").click().run()
    mode(app, "快速出题")
    mode(app, "知识点全覆盖")
    app.selectbox[-1].set_value(0).run()
    assert not app.exception and app.metric[0].value == "2 / 2"
    assert app.radio[0].value == 1
    assert next(t for t in app.text_area if t.label == "你的答案").value == "答案"
    assert plan.batches[1].grades == {}


def test_restart_discards_stale_analysis_error(app):
    open_plan(app, Plan(["原文"]))
    app.session_state["analysis_error"] = "旧材料的错误"
    button(app, "重新开始（清空本次进度）").click().run()
    assert not app.exception
    assert "analysis_error" not in app.session_state


def test_reviewing_old_batch_cannot_bypass_latest_submission(app):
    plan = Plan(["原文"], extracted=[["甲", "乙", "丙"]], topics=[(1, "甲"), (1, "乙"), (1, "丙")],
                batches=[Batch([1], [choice_question()], answers=[1], submitted=True),
                         Batch([2], [short_question()])])
    open_plan(app, plan)
    assert button(app, "生成下一批").disabled


def test_grading_parse_failure_still_counts_reported_usage(app, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test")
    monkeypatch.setattr(quiz, "make_client", lambda *a: (FakeClient("not json", 13, 7), "test"))
    open_plan(app, Plan(["原文"], extracted=[["甲"]], topics=[(1, "甲")],
                        batches=[Batch([1], [short_question()])]))
    next(t for t in app.text_area if t.label == "你的答案").set_value("我的答案")
    button(app, "提交答案").click().run()
    button(app, "AI 批改简答题").click().run()
    assert not app.exception
    assert app.session_state["total_tokens"] == 20
    assert button(app, "AI 批改简答题")
    assert app.session_state["plan"].batches[0].grades == {}


def test_restart_clears_quick_quiz_state_too(app):
    """全覆盖里点重新开始，切回快速出题时不能还留着上一套题目和答案。"""
    plan = Plan(["原文"], extracted=[["甲"]], topics=[(1, "甲")])
    open_plan(app, plan)
    app.session_state["questions"] = [choice_question()]
    app.session_state["submitted"] = True
    app.session_state["answers"] = [1]
    app.session_state["grades"] = {}
    button(app, "重新开始（清空本次进度）").click().run()
    assert not app.exception
    assert "plan" not in app.session_state
    for key in ("questions", "submitted", "answers", "grades"):
        assert key not in app.session_state
