"""doc2quiz：把一段学习材料变成带解析的题目（单选题、简答题）。"""

from __future__ import annotations

import os
import hashlib

import streamlit as st
from dotenv import load_dotenv

from quiz import (
    DIFFICULTY_LABELS,
    MAX_CHARS,
    MAX_ANSWER_CHARS,
    QUESTION_TYPE_LABELS,
    VERDICT_LABELS,
    Grade,
    Question,
    Usage,
    check_material,
    describe_error,
    grade_short_answers,
    is_graded,
    make_client,
    score_quiz,
    stream_questions,
    truncate_text,
)
from reader import ReadError, read_material

load_dotenv()

st.set_page_config(page_title="doc2quiz", page_icon="📝", layout="centered")


def get_secret(name: str, default: str = "") -> str:
    """优先读环境变量，其次读 Streamlit Cloud 的 secrets。"""
    value = os.getenv(name)
    if value:
        return value
    try:
        return st.secrets.get(name, default)
    except Exception:
        return default


def make_api_client():
    """返回 (client, model)；没有配置 Key 时返回 None。"""
    api_key = get_secret("DEEPSEEK_API_KEY")
    if not api_key:
        return None
    return make_client(
        api_key,
        get_secret("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        get_secret("DEEPSEEK_MODEL", "deepseek-flash"),
    )


def add_usage(usage: Usage) -> None:
    st.session_state["total_tokens"] = st.session_state.get("total_tokens", 0) + usage.total_tokens


def reset_session() -> None:
    for key in ("questions", "submitted", "usage", "grade_usage", "answers", "grades"):
        st.session_state.pop(key, None)


def save_questions(questions: list[Question], usage: Usage | None) -> None:
    reset_session()
    st.session_state["quiz_version"] = st.session_state.get("quiz_version", 0) + 1
    st.session_state.questions = questions
    st.session_state.submitted = False
    if usage is not None:
        st.session_state.usage = usage


def read_uploaded(uploaded) -> str:
    """只在当前用户会话中复用最近一次文件解析结果。"""
    if not hasattr(uploaded, "getvalue"):
        return read_material(uploaded, MAX_CHARS)
    data = uploaded.getvalue()
    identity = (uploaded.name, hashlib.sha256(data).hexdigest())
    cached = st.session_state.get("material_cache")
    if cached is not None and cached[0] == identity:
        return cached[1]
    uploaded.seek(0)
    text = read_material(uploaded, MAX_CHARS)
    st.session_state.material_cache = (identity, text)
    return text


def queue_clear() -> None:
    """清空按钮：标记下次 rerun 时重置界面，避免直接改 session_state 报错。"""
    st.session_state["_do_clear"] = True


def apply_pending_clear() -> None:
    """在控件渲染之前执行清空，否则 Streamlit 不允许修改已实例化控件对应的状态。"""
    if st.session_state.pop("_do_clear", False):
        reset_session()
        st.session_state.pop("pasted_text", None)
        st.session_state.pop("material_cache", None)
        st.session_state["upload_version"] = st.session_state.get("upload_version", 0) + 1


def pending_indexes(
    questions: list[Question], answers: list, grades: dict[int, Grade]
) -> list[int]:
    """已作答、但还没有有效批改结果的简答题下标。"""
    return [
        i
        for i, q in enumerate(questions)
        if q.kind == "short" and str(answers[i]).strip() and not is_graded(grades, i)
    ]


def grade_in_session(questions: list[Question], answers: list, indexes: list[int]) -> dict[int, Grade]:
    """批改 indexes 指定的简答题，返回 {题目下标: 批改结果}。

    批改不了（没配 Key、网络失败等）时给出提示并返回空字典，
    这些题保持「未批改」，不计入得分，按钮会留着让用户重试。
    """
    try:
        conn = make_api_client()
        if conn is None:
            st.warning("没有配置 API Key，没法批改简答题，请对照参考答案自查。")
            return {}
        client, model_name = conn
        usage = Usage()
        with st.spinner("正在批改简答题……"):
            found = grade_short_answers(
                client, model_name, [(questions[i], str(answers[i])) for i in indexes], usage=usage
            )
    except Exception as exc:  # 网络、额度、解析失败都统一提示，避免页面崩溃
        st.warning(
            f"简答题自动批改失败：{describe_error(exc)}。"
            "可以稍后再点一次「AI 批改简答题」，或先对照参考答案自查。"
        )
        return {}

    add_usage(usage)
    st.session_state.grade_usage = usage
    return dict(zip(indexes, found))


def format_score(value: float) -> str:
    """整数就不带小数点，带半分的保留一位。"""
    return str(int(value)) if value.is_integer() else f"{value:.1f}"


def render_choice_review(i: int, q: Question, chosen) -> None:
    correct = chosen == q.answer
    with st.expander(f"第 {i} 题 · {'✅ 正确' if correct else '❌ 错误'}"):
        st.markdown(f"**题目**：{q.question}")
        for idx, opt in enumerate(q.options):
            mark = "✅" if idx == q.answer else ("❌" if idx == chosen else "　")
            st.markdown(f"{mark} {chr(65 + idx)}. {opt}")
        st.info(f"解析：{q.explanation or '（模型未提供解析）'}")


def render_short_review(i: int, q: Question, answer: str, grade: Grade | None) -> None:
    if not answer.strip():
        verdict = "unanswered"
    elif grade is None:
        verdict = "ungraded"
    else:
        verdict = grade.verdict

    # 简答题的批改结果默认展开：没批改时要对照参考答案自查，批改后要看批改意见
    with st.expander(f"第 {i} 题 · {VERDICT_LABELS[verdict]}", expanded=True):
        st.markdown(f"**题目**：{q.question}")
        st.markdown(f"**你的答案**：{answer.strip() or '（未作答）'}")
        st.markdown(f"**参考答案**：{q.reference_answer}")
        if grade is not None and grade.feedback:
            st.info(f"批改意见：{grade.feedback}")
        elif q.explanation:
            st.info(f"解析：{q.explanation}")


def render_quiz(questions: list[Question]) -> None:
    """渲染答题表单与判分结果。"""
    st.divider()
    with st.form("quiz_form"):
        answers = []
        for i, q in enumerate(questions, start=1):
            st.markdown(f"**{i}. {q.question}**")
            if q.kind == "short":
                answers.append(
                    st.text_area("你的答案", key=f"short_{st.session_state.get('quiz_version', 0)}_{i}", height=110, max_chars=MAX_ANSWER_CHARS, placeholder="用自己的话写出要点……")
                )
            else:
                answers.append(
                    st.radio(
                        "选项",
                        options=range(len(q.options)),
                        format_func=lambda idx, opts=q.options: f"{chr(65 + idx)}. {opts[idx]}",
                        index=None,
                        key=f"choice_{st.session_state.get('quiz_version', 0)}_{i}",
                        label_visibility="collapsed",
                    )
                )
            st.write("")
        submitted = st.form_submit_button("提交答案")

    if submitted:
        st.session_state.submitted = True
        st.session_state.answers = answers
        # 重新提交后旧的批改结果作废，要重新批改
        st.session_state.grades = {}
        st.session_state.pop("grade_usage", None)

    if not st.session_state.get("submitted"):
        return

    # 判分用的是提交那一刻的答案快照，之后改动表单里的选项不影响这次结果
    answers = st.session_state.answers
    grades = st.session_state.grades

    # 简答题默认不批改：先给出参考答案让用户自查，想批改再点按钮（会多一次模型调用）
    pending = pending_indexes(questions, answers, grades)
    short_total = sum(1 for q in questions if q.kind == "short")
    short_answered = sum(1 for i, q in enumerate(questions) if q.kind == "short" and str(answers[i]).strip())
    if pending and st.button("AI 批改简答题", type="primary", help="把已作答的简答题交给模型批改，会多一次模型调用。"):
        grades.update(grade_in_session(questions, answers, pending))
        pending = pending_indexes(questions, answers, grades)
        if not pending:
            # 按钮在批改之前就已经画出来了，重画一次它才会消失
            st.rerun()

    score, total, unanswered, _ = score_quiz(questions, answers, grades)

    if unanswered:
        st.warning(f"还有 {unanswered} 道题没有作答，未作答按错误计算。")
    if pending:
        st.info("简答题还没批改，未计入得分。可以对照下面的参考答案自查，或点「AI 批改简答题」。")
    elif short_total and not short_answered:
        # 一道简答题都没写：不说明的话，用户会奇怪为什么没有批改按钮
        st.info("简答题还没有写答案。在上方文本框里写下答案再提交，就会出现「AI 批改简答题」按钮。")
    st.metric("得分", f"{format_score(score)} / {total}" if total else "—")

    grade_usage = st.session_state.get("grade_usage")
    if grade_usage is not None:
        st.caption(f"本次批改消耗：{grade_usage}")

    for i, q in enumerate(questions, start=1):
        if q.kind == "short":
            render_short_review(i, q, str(answers[i - 1]), grades.get(i - 1))
        else:
            render_choice_review(i, q, answers[i - 1])


st.title("📝 doc2quiz")
st.caption("把课件、笔记或文章变成带解析的题目")

with st.sidebar:
    st.header("设置")
    num_questions = st.slider("题目数量", min_value=3, max_value=10, value=5)
    difficulty = st.radio(
        "难度",
        options=list(DIFFICULTY_LABELS),
        format_func=lambda k: DIFFICULTY_LABELS[k],
        index=1,
    )
    question_type = st.radio(
        "题型",
        options=list(QUESTION_TYPE_LABELS),
        format_func=lambda k: QUESTION_TYPE_LABELS[k],
        index=0,
        help="简答题需要自己写答案。提交后先给出参考答案，想批改可以再点按钮（会多一次模型调用）。",
    )
    st.divider()
    st.caption(f"材料最多读取前 {MAX_CHARS} 个字符")
    spent = st.session_state.get("total_tokens", 0)
    st.caption(f"本次会话累计消耗：{spent} token")

source = st.radio("材料来源", ["直接粘贴文本", "上传文件（.txt / .md / .pdf）"], horizontal=True)

apply_pending_clear()

generate_clicked = False
text = ""

if source == "直接粘贴文本":
    # 文本框放在 form 里：Streamlit 只在失焦或提交时才同步内容，
    # 所以「生成题目」直接做成 form 的提交按钮，一次到位，
    # 不会出现「按钮已亮但内容还没同步」的空档。
    with st.form("paste_form", border=False):
        text = st.text_area(
            "把你的学习材料贴在这里",
            height=240,
            placeholder="例如一段课本内容、课程笔记……",
            key="pasted_text",
        )
        col1, col2 = st.columns([2, 1])
        generate_clicked = col1.form_submit_button(
            "生成题目",
            type="primary",
            use_container_width=True,
        )
        clear_clicked = col2.form_submit_button("清空", use_container_width=True)
    if clear_clicked:
        queue_clear()
        st.rerun()
else:
    uploaded = st.file_uploader(
        "选择文件",
        type=["txt", "md", "pdf"],
        key=f"upload_{st.session_state.get('upload_version', 0)}",
        help="PDF 只支持文字版；扫描件、纯图片的 PDF 提取不到文字。",
    )
    if uploaded is not None:
        try:
            text = read_uploaded(uploaded)
        except ReadError as exc:
            st.error(str(exc))
        if text:
            st.success(f"已读取 {len(text)} 个字符")

    col1, col2 = st.columns([2, 1])
    generate_clicked = col1.button(
        "生成题目",
        type="primary",
        disabled=not text.strip(),
        use_container_width=True,
    )
    if col2.button("清空", use_container_width=True):
        queue_clear()
        st.rerun()

preview = truncate_text(text)
material_issue = check_material(preview) if preview else None

if text and len(text.strip()) > MAX_CHARS:
    st.warning(f"材料较长，只使用前 {MAX_CHARS} 个字符。")
if generate_clicked and not preview:
    st.warning("还没有粘贴材料，请先在输入框里粘贴内容再生成。")
    generate_clicked = False
if generate_clicked and material_issue:
    st.warning(material_issue)
    generate_clicked = False
    material_issue = None

if generate_clicked:
    try:
        conn = make_api_client()
    except Exception as exc:
        st.error(f"接口配置有误：{describe_error(exc)}")
        st.stop()
    if conn is None:
        st.error("没有找到 DEEPSEEK_API_KEY。请复制 .env.example 为 .env 并填入你的 Key。")
    else:
        client, model_name = conn
        st.divider()
        status = st.status("正在生成题目……", expanded=False)
        progress = st.progress(0.0, text=f"已生成 0 / {num_questions} 道题")
        collected: list[Question] = []
        usage = Usage()

        try:
            for question in stream_questions(
                client,
                model_name,
                preview,
                num_questions,
                difficulty,
                question_type=question_type,
                usage=usage,
            ):
                collected.append(question)
                progress.progress(
                    min(len(collected) / num_questions, 1.0),
                    text=f"已生成 {len(collected)} / {num_questions} 道题",
                )
                # 每出来一道就渲染一道，用户不用干等
                with status.container():
                    kind = "简答" if question.kind == "short" else "单选"
                    st.markdown(f"**{len(collected)}. [{kind}] {question.question}**")
                    for idx, opt in enumerate(question.options):
                        st.markdown(f"　{chr(65 + idx)}. {opt}")

            add_usage(usage)
            progress.empty()
            status.update(
                label=f"生成完成，共 {len(collected)} 道题 · 本次消耗 {usage.total_tokens} token",
                state="complete",
            )
            save_questions(collected, usage)
            if len(collected) != num_questions:
                st.session_state.generation_notice = f"请求 {num_questions} 道题，实际只获得 {len(collected)} 道有效题目，可以重新生成。"
            elif question_type == "mixed" and len({q.kind for q in collected}) < 2:
                st.session_state.generation_notice = "模型未按要求同时生成单选题和简答题，可以重新生成。"
            # 重新渲染一次，把上面预览区换成正式答题表单
            st.rerun()
        except Exception as exc:  # 网络、额度、解析失败都统一提示，避免界面崩溃
            progress.empty()
            status.update(label="生成失败", state="error")
            if collected:
                st.warning(f"只生成了 {len(collected)} 道题就中断了。")
                add_usage(usage)
                save_questions(collected, usage if usage.total_tokens else None)
                if not usage.total_tokens:
                    st.warning("连接中断，本次生成用量未知。")
            st.error(f"生成失败：{describe_error(exc)}")

questions = st.session_state.get("questions")
notice = st.session_state.pop("generation_notice", None)
if notice:
    st.warning(notice)
if questions:
    usage = st.session_state.get("usage")
    if usage is not None:
        st.caption(f"本次生成消耗：{usage}")
    render_quiz(questions)
else:
    st.info("在上方粘贴材料或上传文件，然后点击「生成题目」。")
