"""界面脚本的冒烟测试：不开浏览器，用 Streamlit 自带的 AppTest 把 main.py 跑一遍。

生成题目要花 API 额度，所以这里不点真正的「生成题目」，
而是把题目直接放进会话来测答题、批改、计分；模型用假客户端代替，不联网。
"""

import json
from pathlib import Path

import pytest
from fake_api import FakeClient, choice_question, short_question
from pdf_helpers import FakeUpload, make_pdf
from streamlit.testing.v1 import AppTest

import quiz

APP = Path(__file__).resolve().parents[1] / "app" / "main.py"
UPLOAD_MODE = "上传文件（.txt / .md / .pdf）"
GRADE_BUTTON = "AI 批改简答题"


@pytest.fixture
def app() -> AppTest:
    return AppTest.from_file(str(APP), default_timeout=10)


def source_radio(at: AppTest):
    """材料来源控件（分段控件；函数名沿用旧称呼，测试里都在用它）。"""
    return next(s for s in at.segmented_control if s.label == "材料来源")


def generate_button(at: AppTest):
    return next(b for b in at.button if b.label == "生成题目")


def show_quiz(app: AppTest, questions: list) -> AppTest:
    """跳过生成步骤，直接把题目放进会话，用来测答题和批改界面。"""
    at = app.run()
    at.session_state["questions"] = questions
    return at.run()


def option_radios(at: AppTest):
    return [r for r in at.radio if r.label == "选项"]


def answer_box(at: AppTest):
    return next(t for t in at.text_area if t.label == "你的答案")


def submit_button(at: AppTest):
    return next(b for b in at.button if b.label == "提交答案")


def has_grade_button(at: AppTest) -> bool:
    return any(b.label == GRADE_BUTTON for b in at.button)


def use_fake_model(monkeypatch, content: str, calls: list | None = None) -> None:
    """让界面拿到一个假的模型客户端；calls 不为空时会记下每次调用。"""
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")

    def make(*args, **kwargs):
        if calls is not None:
            calls.append(args)
        return FakeClient(content), "test-model"

    monkeypatch.setattr(quiz, "make_client", make)


def answer_and_submit(at: AppTest, written: str) -> None:
    """一道单选（选正确答案 B）+ 一道简答（写 written），然后提交。"""
    option_radios(at)[0].set_value(1)
    answer_box(at).set_value(written)
    submit_button(at).click().run()


def test_regeneration_clears_old_answers_and_reports_shortage(app, monkeypatch):
    use_fake_model(monkeypatch, "{}")
    monkeypatch.setattr(quiz, "stream_questions", lambda *a, **kw: iter([short_question()]))
    at = show_quiz(app, [short_question()])
    answer_box(at).set_value("上一套答案")
    submit_button(at).click().run()
    next(t for t in at.text_area if t.label == "把你的学习材料贴在这里").set_value("对任意一个节点，任一时刻，流入节点的电流之和等于流出节点的电流之和。")
    generate_button(at).click().run()
    assert not at.exception
    assert answer_box(at).value == ""
    assert not at.session_state["submitted"]
    assert any("实际只获得" in w.value for w in at.warning)


def test_partial_generation_does_not_reuse_previous_usage(app, monkeypatch):
    use_fake_model(monkeypatch, "{}")
    def interrupted(*a, **kw):
        yield short_question()
        raise ConnectionError("connection closed")
    monkeypatch.setattr(quiz, "stream_questions", interrupted)
    at = app.run()
    at.session_state["usage"] = quiz.Usage(999, 999)
    next(t for t in at.text_area if t.label == "把你的学习材料贴在这里").set_value("对任意一个节点，任一时刻，流入节点的电流之和等于流出节点的电流之和。")
    generate_button(at).click().run()
    assert not at.exception
    assert "usage" not in at.session_state
    assert len(at.session_state["questions"]) == 1
    assert any("用量未知" in w.value for w in at.warning)


def test_uploaded_file_is_parsed_once_per_session(app, monkeypatch):
    import io
    calls = []
    uploaded = io.BytesIO(b"material")
    uploaded.name = "note.txt"
    monkeypatch.setattr("streamlit.file_uploader", lambda *a, **kw: uploaded)
    import reader
    def read(*a, **kw):
        calls.append(1)
        return "对任意一个节点，任一时刻，流入节点的电流之和等于流出节点的电流之和。"
    monkeypatch.setattr(reader, "read_material", read)
    at = app.run()
    source_radio(at).set_value(UPLOAD_MODE).run()
    at.run()
    assert not at.exception
    assert len(calls) == 1


# ---------- 页面与设置 ----------


def test_full_plan_resume_generate_and_revisit(app, monkeypatch):
    from test_study_plan import choice
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test")
    replies = iter([
        {"topics": [f"知识点{i}" for i in range(10)]},
        {"bad": []}, {"topics": ["末尾知识点"]},
        {"questions": [choice(i) for i in range(1, 11)]},
        {"questions": [choice(11)]},
    ])
    client = FakeClient("", 10, 5)
    def respond(**kwargs):
        client._content = json.dumps(next(replies))
        return client._create(**kwargs)
    client.chat.completions.create = respond
    monkeypatch.setattr(quiz, "make_client", lambda *args: (client, "test"))
    at = app.run()
    def click(label):
        next(b for b in at.button if b.label == label).click().run()
        assert not at.exception
    next(s for s in at.segmented_control if s.label == "练习模式").set_value("知识点全覆盖").run()
    at.text_area[0].set_value("学习材料。" * 1300)
    click("预览分析范围")
    click("提取知识点")
    assert at.error and len(at.session_state["plan"].extracted) == 1
    click("继续分析")
    click("确认清单并生成第一批")
    assert len(option_radios(at)) == 10
    option_radios(at)[0].set_value(1)
    click("提交答案")
    click("生成下一批")
    assert len(option_radios(at)) == 1 and not at.session_state["plan"].pending()
    at.selectbox[-1].set_value(0).run()
    assert not at.exception and option_radios(at)[0].value == 1
    assert at.metric[0].value == "1 / 10"
    assert at.session_state["total_tokens"] == 75
    click("重新开始（清空本次进度）")
    assert "plan" not in at.session_state


def test_page_loads_without_error(app):
    at = app.run()
    assert not at.exception
    assert source_radio(at).value == "直接粘贴文本"


def test_question_type_option_defaults_to_choice(app):
    at = app.run()
    assert next(s for s in at.segmented_control if s.label == "题型").value == "choice"


def test_empty_material_does_not_call_api(app):
    """没填材料就点生成：只提示，不应报错，也不该发起 API 调用。"""
    at = app.run()
    at.button[0].click().run()
    assert not at.exception
    assert "还没有粘贴材料" in at.warning[0].value
    assert not at.session_state.get("questions")


# ---------- 上传文件 ----------


def test_switch_to_upload_mode(app):
    at = app.run()
    source_radio(at).set_value(UPLOAD_MODE).run()
    assert not at.exception
    assert source_radio(at).value == UPLOAD_MODE


def test_upload_mode_without_file_disables_generate(app):
    at = app.run()
    source_radio(at).set_value(UPLOAD_MODE).run()
    assert not at.exception
    assert generate_button(at).disabled


def test_upload_pdf_enables_generate(app, monkeypatch):
    """模拟用户选了一个 PDF：应显示读取到的字符数，并让「生成题目」可点。"""
    pdf = make_pdf([["Kirchhoff current law at any node is the algebraic sum of currents."]] * 2)
    monkeypatch.setattr("streamlit.file_uploader", lambda *a, **k: FakeUpload("课件.pdf", pdf))

    at = app.run()
    source_radio(at).set_value(UPLOAD_MODE).run()

    assert not at.exception
    assert "已读取" in at.success[0].value
    assert not generate_button(at).disabled


def test_upload_broken_pdf_shows_error(app, monkeypatch):
    monkeypatch.setattr("streamlit.file_uploader", lambda *a, **k: FakeUpload("坏文件.pdf", b"not a pdf"))

    at = app.run()
    source_radio(at).set_value(UPLOAD_MODE).run()

    assert not at.exception
    assert "无法读取这个 PDF" in at.error[0].value
    assert generate_button(at).disabled


# ---------- 答题与批改 ----------


def test_mixed_quiz_uses_text_box_for_short_answer(app):
    at = show_quiz(app, [choice_question(), short_question()])
    assert not at.exception
    assert len(option_radios(at)) == 1
    assert answer_box(at) is not None


def test_submit_shows_reference_answer_without_calling_model(app, monkeypatch):
    """默认不批改：提交后只给参考答案让用户自查，不调用模型。"""
    calls: list = []
    use_fake_model(monkeypatch, "{}", calls)

    at = show_quiz(app, [choice_question(), short_question()])
    answer_and_submit(at, "流入等于流出")

    assert not at.exception
    assert calls == []
    assert at.metric[0].value == "1 / 1"  # 简答题还没批改，不计入
    assert any("还没批改" in info.value for info in at.info)
    assert any("流入节点的电流之和等于流出节点的电流之和。" in m.value for m in at.markdown)


def test_grade_button_grades_and_updates_score(app, monkeypatch):
    graded = json.dumps({"grades": [{"id": 1, "verdict": "partial", "feedback": "漏了节点"}]})
    calls: list = []
    use_fake_model(monkeypatch, graded, calls)

    at = show_quiz(app, [choice_question(), short_question()])
    answer_and_submit(at, "流入等于流出")
    assert calls == []

    next(b for b in at.button if b.label == GRADE_BUTTON).click().run()

    assert not at.exception
    assert len(calls) == 1
    assert at.metric[0].value == "1.5 / 2"
    assert not any("还没批改" in info.value for info in at.info)
    assert not has_grade_button(at)  # 批改完按钮消失
    assert any("漏了节点" in info.value for info in at.info)


def test_wrong_short_answer_scores_zero_and_counts(app, monkeypatch):
    """回归：答错的简答题计 0 分并计入总分，不该被当成「未批改」。"""
    graded = json.dumps({"grades": [{"id": 1, "verdict": "wrong", "feedback": "答非所问"}]})
    use_fake_model(monkeypatch, graded)

    at = show_quiz(app, [choice_question(), short_question()])
    answer_and_submit(at, "随便写的")
    next(b for b in at.button if b.label == GRADE_BUTTON).click().run()

    assert not at.exception
    assert at.metric[0].value == "1 / 2"
    assert not any("还没批改" in info.value for info in at.info)


def test_grading_failure_keeps_button_for_retry(app, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")

    def boom(*args, **kwargs):
        raise RuntimeError("Error code: 503 - All upstream accounts are rate limited, please retry later")

    monkeypatch.setattr(quiz, "make_client", boom)

    at = show_quiz(app, [choice_question(), short_question()])
    answer_and_submit(at, "流入等于流出")
    next(b for b in at.button if b.label == GRADE_BUTTON).click().run()

    assert not at.exception
    assert any("简答题自动批改失败" in w.value and "模型服务暂时繁忙" in w.value for w in at.warning)
    assert at.metric[0].value == "1 / 1"
    assert has_grade_button(at)  # 失败后按钮留着，可以重试


def test_resubmitting_discards_previous_grades(app, monkeypatch):
    graded = json.dumps({"grades": [{"id": 1, "verdict": "correct", "feedback": "好"}]})
    calls: list = []
    use_fake_model(monkeypatch, graded, calls)

    at = show_quiz(app, [choice_question(), short_question()])
    answer_and_submit(at, "流入等于流出")
    next(b for b in at.button if b.label == GRADE_BUTTON).click().run()
    assert at.metric[0].value == "2 / 2"

    answer_and_submit(at, "换了一个答案")
    assert len(calls) == 1  # 重新提交不会自动批改
    assert at.metric[0].value == "1 / 1"
    assert has_grade_button(at)


def test_choice_only_quiz_has_no_grade_button(app):
    at = show_quiz(app, [choice_question()])
    option_radios(at)[0].set_value(1)
    submit_button(at).click().run()

    assert not at.exception
    assert at.metric[0].value == "1 / 1"
    assert not has_grade_button(at)


def test_unanswered_short_answer_is_not_sent_for_grading(app, monkeypatch):
    calls: list = []
    use_fake_model(monkeypatch, "{}", calls)

    at = show_quiz(app, [short_question()])
    submit_button(at).click().run()

    assert not at.exception
    assert calls == []
    assert not has_grade_button(at)
    assert any("没有作答" in w.value for w in at.warning)
    assert any("写下答案再提交" in info.value for info in at.info)  # 说明为什么没有批改按钮
    assert at.metric[0].value == "0 / 1"  # 没作答按错误计
