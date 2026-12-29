"""doc2quiz：把一段学习材料变成带解析的题目（单选题、简答题）。"""

from __future__ import annotations

import base64
import hashlib
import html
import os
from pathlib import Path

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
from study_plan import MAX_DOCUMENT, Batch, Plan, split_material
from plan_ui import show_plan
from smooth_caret import SMOOTH_CARET_HTML

load_dotenv()

st.set_page_config(page_title="doc2quiz · 学习材料变题目", page_icon="📝", layout="centered")

DIFFICULTY_SHORT = {"easy": "简单", "medium": "中等", "hard": "困难"}

PAGE_CSS = """<style>
:root {
  --dq-blue: #2563EB;
  --dq-blue-dark: #1D4ED8;
  --dq-blue-soft: #EFF6FF;
  --dq-border: #DBEAFE;
  --dq-text: #0F172A;
  --dq-muted: #64748B;
}

html, body, .stApp, [data-testid="stAppViewContainer"] {
  font-family: "PingFang SC", "Microsoft YaHei", "Noto Sans SC", "Segoe UI", system-ui, sans-serif;
}

.hero, .hero * {
  font-family: "KaiTi", "STKaiti", "Kaiti SC", "楷体", "KaiTi_GB2312", "FangSong", "Segoe UI Emoji", "Apple Color Emoji", "Noto Color Emoji", serif !important;
}

.stApp {
  background:
    radial-gradient(circle at 10% 0%, rgba(147, 197, 253, 0.28), transparent 34rem),
    radial-gradient(circle at 100% 12%, rgba(191, 219, 254, 0.38), transparent 30rem),
    #F4F7FE;
  color: var(--dq-text);
}

header[data-testid="stHeader"] {
  background: transparent;
}

.block-container {
  max-width: 880px;
  padding-top: 1.6rem;
  padding-bottom: 4rem;
}

/* ---------- 顶部横幅 ---------- */
.hero {
  background:
    radial-gradient(circle at 88% 16%, rgba(255, 255, 255, 0.20), transparent 11rem),
    radial-gradient(circle at 6% 100%, rgba(255, 255, 255, 0.13), transparent 14rem),
    linear-gradient(135deg, #1D4ED8 0%, #2563EB 58%, #3B82F6 100%);
  border-radius: 24px;
  padding: 2rem 17.5rem 1.9rem 2.2rem;
  color: #FFFFFF;
  box-shadow: 0 18px 40px -22px rgba(37, 99, 235, 0.65);
  margin-bottom: 1.1rem;
  position: relative;
  overflow: hidden;
}
.hero::after {
  content: "";
  position: absolute;
  right: 1.4rem;
  top: 50%;
  transform: translateY(-50%);
  width: 14.5rem;
  height: 14.5rem;
  background-image: url("__HERO_IMAGE__");
  background-size: cover;
  background-position: center;
  background-repeat: no-repeat;
  filter: drop-shadow(0 14px 22px rgba(15, 23, 42, .35));
  opacity: .97;
  z-index: 0;
  pointer-events: none;
}
.hero > * { position: relative; z-index: 1; }
.hero-brand {
  display: flex; align-items: center; gap: .55rem;
  font-weight: 700; font-size: 1.05rem; letter-spacing: .02em;
  opacity: .95; margin-bottom: 1rem;
}
.hero-brand .brand-icon {
  width: 2rem; height: 2rem; display: inline-flex; align-items: center; justify-content: center;
  border-radius: 10px; background: rgba(255, 255, 255, .18); font-size: 1.05rem;
}
.hero-title {
  font-size: 2.15rem; line-height: 1.25; font-weight: 800;
  letter-spacing: -0.02em; margin: 0 0 .7rem;
}
.hero-title .hero-highlight { color: #DBEAFE; }
.hero-desc {
  font-size: .98rem; line-height: 1.7; color: rgba(255, 255, 255, .88);
  margin: 0; max-width: 34rem;
}
.hero-chips { display: flex; flex-wrap: wrap; gap: .5rem; margin-top: 1.1rem; }
.hero-chips span {
  background: rgba(255, 255, 255, .15); border: 1px solid rgba(255, 255, 255, .24);
  color: #fff; border-radius: 999px; padding: .3rem .75rem; font-size: .8rem; line-height: 1.2;
}

/* ---------- 卡片与分区标题 ---------- */
div[data-testid="stVerticalBlockBorderWrapper"] {
  border: 1px solid var(--dq-border) !important;
  border-radius: 18px !important;
  background: #FFFFFF !important;
  box-shadow: 0 12px 32px -26px rgba(37, 99, 235, 0.55);
  padding: 1.05rem 1.15rem 1rem !important;
}

.section-head { display: flex; align-items: flex-start; gap: .75rem; margin: .25rem 0 .85rem; }
.step-badge {
  flex: 0 0 auto; width: 1.75rem; height: 1.75rem; border-radius: 10px;
  background: linear-gradient(135deg, #2563EB, #3B82F6); color: #fff;
  font-weight: 800; font-size: .9rem; display: inline-flex; align-items: center; justify-content: center;
  box-shadow: 0 6px 12px -6px rgba(37, 99, 235, .7);
}
.section-title { font-size: 1.12rem; font-weight: 800; color: var(--dq-text); line-height: 1.35; }
.section-sub { font-size: .82rem; color: var(--dq-muted); margin-top: .15rem; line-height: 1.5; }

.meta-row {
  display: flex; flex-wrap: wrap; justify-content: space-between; gap: .5rem;
  border-top: 1px dashed var(--dq-border); margin-top: .85rem; padding-top: .7rem;
  font-size: .78rem; color: var(--dq-muted);
}

/* ---------- 题目卡片 ---------- */
.q-head { display: flex; align-items: center; gap: .5rem; margin: .1rem 0 .35rem; }
.q-num {
  display: inline-flex; align-items: center; justify-content: center;
  width: 1.65rem; height: 1.65rem; border-radius: 50%;
  background: var(--dq-blue-soft); color: var(--dq-blue-dark);
  font-weight: 800; font-size: .85rem; border: 1px solid #BFDBFE;
}
.q-tag { border-radius: 999px; padding: .14rem .55rem; font-size: .72rem; font-weight: 700; }
.tag-choice { background: #EFF6FF; color: #1D4ED8; border: 1px solid #BFDBFE; }
.tag-short { background: #ECFDF5; color: #047857; border: 1px solid #A7F3D0; }
.q-title {
  font-size: 1rem; font-weight: 700; line-height: 1.65; color: var(--dq-text);
  margin-bottom: .55rem; white-space: pre-wrap;
}

.empty-state {
  background: #FFFFFF; border: 1px dashed #BFDBFE; border-radius: 16px;
  padding: 1.15rem 1.3rem; color: #475569; font-size: .9rem; line-height: 1.6;
  display: flex; gap: .6rem; align-items: center;
}

/* ---------- 控件样式 ---------- */
div.stButton > button, div[data-testid="stFormSubmitButton"] > button {
  border-radius: 12px; min-height: 2.6rem; font-weight: 700;
}
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primaryFormSubmit"] {
  background: linear-gradient(135deg, #2563EB, #1D4ED8);
  border-color: transparent; color: #fff;
  box-shadow: 0 10px 18px -12px rgba(37, 99, 235, .9);
}
[data-testid="stBaseButton-primary"]:hover, [data-testid="stBaseButton-primaryFormSubmit"]:hover {
  background: linear-gradient(135deg, #1D4ED8, #1E40AF); color: #fff;
}
div[data-testid="stSegmentedControl"] button { border-radius: 10px; }

div[data-testid="stTextArea"] textarea {
  border-radius: 12px; background: #FBFDFF;
}
div[data-testid="stFileUploaderDropzone"] {
  border-radius: 14px; border: 1.5px dashed #93C5FD; background: #F8FBFF;
}
div[data-testid="stForm"] div[role="radiogroup"] label {
  border-radius: 10px; padding: .3rem .55rem; transition: background .15s ease;
}
div[data-testid="stForm"] div[role="radiogroup"] label:hover { background: #EFF6FF; }

div[data-testid="stExpander"] {
  border: 1px solid var(--dq-border); border-radius: 14px; background: #FFFFFF;
}
div[data-testid="stExpander"] summary { font-weight: 700; }

div[data-testid="stMetric"] {
  background: linear-gradient(135deg, #EFF6FF, #FFFFFF);
  border: 1px solid #BFDBFE; border-radius: 16px; padding: 1rem 1.2rem;
}
div[data-testid="stMetricLabel"] { color: #475569; font-weight: 600; }
div[data-testid="stMetricValue"] { color: #1D4ED8; font-weight: 800; }

div[data-testid="stAlert"] { border-radius: 12px; }

@media (max-width: 640px) {
  .block-container { padding-left: 1rem; padding-right: 1rem; padding-top: 1rem; }
  .hero { padding: 1.3rem 9.4rem 1.2rem 1.25rem; border-radius: 18px; }
  .hero-title { font-size: 1.45rem; }
  .hero-desc { font-size: .88rem; }
  .hero::after { width: 7.6rem; height: 7.6rem; right: .7rem; }
}

iframe[title="smooth-caret-helper"] { display: none !important; }
</style>"""

HERO_HTML = """<div class="hero">
  <div class="hero-brand"><span class="brand-icon">📝</span><span>doc2quiz</span></div>
  <div class="hero-title">把课件、笔记变成<br><span class="hero-highlight">带解析的练习题</span></div>
  <div class="hero-desc">粘贴学习材料或上传 PDF，几秒内生成单选题和简答题；在线作答，自动判分与解析。</div>
  <div class="hero-chips">
    <span>⚡ 流式出题</span>
    <span>🧩 单选 · 简答</span>
    <span>✅ 在线判分</span>
  </div>
</div>"""


def hero_image_uri() -> str:
    """把横幅右边的人物图读成 base64，直接嵌进 CSS（本地和 Streamlit Cloud 都能显示）。"""
    path = Path(__file__).resolve().parent / "assets" / "hero-mascot.png"
    try:
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    except OSError:
        return ""
    return f"data:image/png;base64,{encoded}"


def inject_styles() -> None:
    st.markdown(PAGE_CSS.replace("__HERO_IMAGE__", hero_image_uri()), unsafe_allow_html=True)


def section_header(step: str, title: str, subtitle: str = "") -> None:
    sub = f'<div class="section-sub">{html.escape(subtitle)}</div>' if subtitle else ""
    st.markdown(
        f'<div class="section-head"><span class="step-badge">{html.escape(step)}</span>'
        f'<div><div class="section-title">{html.escape(title)}</div>{sub}</div></div>',
        unsafe_allow_html=True,
    )


def question_header(i: int, q: Question) -> str:
    if q.kind == "short":
        tag = '<span class="q-tag tag-short">简答题</span>'
    else:
        tag = '<span class="q-tag tag-choice">单选题</span>'
    return (
        f'<div class="q-head"><span class="q-num">{i}</span>{tag}</div>'
        f'<div class="q-title">{html.escape(q.question)}</div>'
    )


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


def read_uploaded(uploaded, limit=MAX_CHARS) -> str:
    """只在当前用户会话中复用最近一次文件解析结果。"""
    if not hasattr(uploaded, "getvalue"):
        return read_material(uploaded, limit)
    data = uploaded.getvalue()
    identity = (uploaded.name, hashlib.sha256(data).hexdigest(), limit)
    cached = st.session_state.get("material_cache")
    if cached is not None and cached[0] == identity:
        return cached[1]
    uploaded.seek(0)
    text = read_material(uploaded, limit)
    st.session_state.material_cache = (identity, text)
    return text


def queue_clear() -> None:
    """清空按钮：标记下次 rerun 时重置界面，避免直接改 session_state 报错。"""
    st.session_state["_do_clear"] = True


def apply_pending_clear(full: bool) -> None:
    """在控件渲染之前执行清空，否则 Streamlit 不允许修改已实例化控件对应的状态。"""
    if st.session_state.pop("_do_clear", False):
        # 快速出题的作答状态无论哪种模式都一起清掉，避免切回去时旧题目还在。
        reset_session()
        st.session_state.pop("generation_notice", None)
        if full:
            st.session_state.pop("plan", None)
            st.session_state.pop("batch_notice", None)
            st.session_state.pop("analysis_error", None)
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


def grade_in_session(questions: list[Question], answers: list, indexes: list[int], state) -> dict[int, Grade]:
    """批改 indexes 指定的简答题，返回 {题目下标: 批改结果}。

    批改不了（没配 Key、网络失败等）时给出提示并返回空字典，
    这些题保持「未批改」，不计入得分，按钮会留着让用户重试。
    """
    usage = Usage()
    try:
        conn = make_api_client()
        if conn is None:
            st.warning("没有配置 API Key，没法批改简答题，请对照参考答案自查。")
            return {}
        client, model_name = conn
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
    finally:
        add_usage(usage)

    state.grade_usage = usage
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


def render_quiz(questions: list[Question], batch: Batch | None = None) -> None:
    """渲染答题表单与判分结果。"""
    state = batch or st.session_state
    version = st.session_state.get("quiz_version", 0)
    if batch:
        version = f"plan_{st.session_state.plan_version}_{st.session_state.plan.current}"
    with st.form(f"quiz_form_{version}", border=False):
        answers = []
        for i, q in enumerate(questions, start=1):
            with st.container(border=True):
                if batch:
                    topic_id = batch.ids[i - 1]
                    st.caption(f"考点 {topic_id} · {st.session_state.plan.topics[topic_id - 1][1]}")
                st.markdown(question_header(i, q), unsafe_allow_html=True)
                previous = state.answers[i - 1] if getattr(state, "submitted", False) else None
                if q.kind == "short":
                    answers.append(
                        st.text_area(
                            "你的答案",
                            key=f"short_{version}_{i}",
                            value=previous or "",
                            height=110,
                            max_chars=MAX_ANSWER_CHARS,
                            placeholder="用自己的话写出要点……",
                        )
                    )
                else:
                    answers.append(
                        st.radio(
                            "选项",
                            options=range(len(q.options)),
                            format_func=lambda idx, opts=q.options: f"{chr(65 + idx)}. {opts[idx]}",
                            index=previous,
                            key=f"choice_{version}_{i}",
                            label_visibility="collapsed",
                        )
                    )
        submitted = st.form_submit_button("提交答案", type="primary", use_container_width=True)

    if submitted:
        state.submitted = True
        state.answers = answers
        # 重新提交后旧的批改结果作废，要重新批改
        state.grades = {}
        state.grade_usage = None

    if not getattr(state, "submitted", False):
        return

    section_header("4", "成绩与解析", "简答题未批改时不计入总分，可对照参考答案自查或点 AI 批改")

    # 判分用的是提交那一刻的答案快照，之后改动表单里的选项不影响这次结果
    answers = state.answers
    grades = state.grades

    # 简答题默认不批改：先给出参考答案让用户自查，想批改再点按钮（会多一次模型调用）
    pending = pending_indexes(questions, answers, grades)
    short_total = sum(1 for q in questions if q.kind == "short")
    short_answered = sum(1 for i, q in enumerate(questions) if q.kind == "short" and str(answers[i]).strip())
    if pending and st.button("AI 批改简答题", type="primary", help="把已作答的简答题交给模型批改，会多一次模型调用。"):
        grades.update(grade_in_session(questions, answers, pending, state))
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

    grade_usage = getattr(state, "grade_usage", None)
    if grade_usage is not None:
        st.caption(f"本次批改消耗：{grade_usage}")

    for i, q in enumerate(questions, start=1):
        if q.kind == "short":
            render_short_review(i, q, str(answers[i - 1]), grades.get(i - 1))
        else:
            render_choice_review(i, q, answers[i - 1])


inject_styles()
st.markdown(HERO_HTML, unsafe_allow_html=True)
st.iframe(SMOOTH_CARET_HTML, width=1, height=1, tab_index=-1, alt="smooth-caret-helper")

with st.container(border=True):
    section_header("1", "出题设置", "快速出题适合小测，全覆盖模式按知识点分批练习")
    full = st.segmented_control("练习模式", ["快速出题", "知识点全覆盖"], default="快速出题") == "知识点全覆盖"
    apply_pending_clear(full)
    locked = full and bool(getattr(st.session_state.get("plan"), "topics", None))
    col_num, col_diff, col_type = st.columns([0.9, 0.95, 1.35])
    with col_num:
        if full:
            st.caption("每个知识点 1 题 · 每批最多 10 题")
        else:
            num_questions = st.slider("题目数量", min_value=3, max_value=10, value=5)
    with col_diff:
        difficulty = st.segmented_control(
            "难度",
            disabled=locked,
            options=list(DIFFICULTY_LABELS),
            format_func=lambda k: DIFFICULTY_SHORT.get(k, k),
            default=st.session_state.plan.difficulty if locked else "medium",
            key="plan_difficulty" if locked else "difficulty",
            help="简单侧重概念记忆；中等侧重理解与区分；困难侧重推理与易混点辨析",
        )
    with col_type:
        question_type = st.segmented_control(
            "题型",
            disabled=locked,
            options=list(QUESTION_TYPE_LABELS),
            format_func=lambda k: QUESTION_TYPE_LABELS[k],
            default=st.session_state.plan.kind if locked else "choice",
            key="plan_kind" if locked else "kind",
            help="简答题需要自己写答案。提交后先给出参考答案，想批改可以再点按钮（会多一次模型调用）。",
        )
    difficulty = difficulty or "medium"
    question_type = question_type or "choice"
    spent = st.session_state.get("total_tokens", 0)
    limit_label = f"分段分析 · 最多 {MAX_DOCUMENT} 个字符" if full else f"材料最多读取前 {MAX_CHARS} 个字符"
    st.markdown(
        f'<div class="meta-row"><span>📄 {limit_label}</span>'
        f'<span>🪙 本次会话累计消耗：{spent} token</span></div>',
        unsafe_allow_html=True,
    )

if full and "plan" in st.session_state:
    show_plan(difficulty, question_type, make_api_client, add_usage, render_quiz, queue_clear)
    st.stop()

with st.container(border=True):
    section_header("2", "放入学习材料", "粘贴一段文字，或上传 .txt / .md / .pdf（PDF 仅支持文字版）")
    source = st.segmented_control(
        "材料来源",
        ["直接粘贴文本", "上传文件（.txt / .md / .pdf）"],
        default="直接粘贴文本",
        label_visibility="collapsed",
    )
    source = source or "直接粘贴文本"

    action = "预览分析范围" if full else "生成题目"

    generate_clicked = False
    text = ""

    if source == "直接粘贴文本":
        # 文本框放在 form 里：Streamlit 只在失焦或提交时才同步内容，
        # 所以「生成题目」直接做成 form 的提交按钮，一次到位，
        # 不会出现「按钮已亮但内容还没同步」的空档。
        with st.form("paste_form", border=False):
            text = st.text_area(
                "把你的学习材料贴在这里",
                height=220,
                placeholder="例如一段课本内容、课程笔记……",
                key="pasted_text",
            )
            col1, col2 = st.columns([3, 1])
            generate_clicked = col1.form_submit_button(
                action,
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
                text = read_uploaded(uploaded, MAX_DOCUMENT + 1 if full else MAX_CHARS)
            except ReadError as exc:
                st.error(str(exc))
            if text:
                st.success(f"已读取 {len(text)} 个字符")

        col1, col2 = st.columns([3, 1])
        generate_clicked = col1.button(
            action,
            type="primary",
            disabled=not text.strip(),
            use_container_width=True,
        )
        if col2.button("清空", use_container_width=True):
            queue_clear()
            st.rerun()

preview = text.strip() if full else truncate_text(text)
material_issue = check_material(preview) if preview else None

if not full and text and len(text.strip()) > MAX_CHARS:
    st.warning(f"材料较长，只使用前 {MAX_CHARS} 个字符。")
if generate_clicked and not preview:
    st.warning("还没有粘贴材料，请先在输入框里粘贴内容再生成。")
    generate_clicked = False
if generate_clicked and material_issue:
    st.warning(material_issue)
    generate_clicked = False
    material_issue = None

if full:
    if generate_clicked:
        try:
            st.session_state.plan = Plan(split_material(preview))
            st.session_state.plan_version = st.session_state.get("plan_version", 0) + 1
            st.rerun()
        except ValueError as exc:
            st.warning(str(exc))
    st.caption("预览不消耗额度。确认后逐段提取知识点，可编辑清单再生成题目。")
    st.stop()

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
        section_header("3", "正在生成题目", "边生成边显示，第一道题几秒内就会出现")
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
    section_header("3", "在线答题", f"共 {len(questions)} 道题 · 提交后自动判分，简答题可对照参考答案或让 AI 批改")
    usage = st.session_state.get("usage")
    if usage is not None:
        st.caption(f"本次生成消耗：{usage}")
    render_quiz(questions)
else:
    st.markdown(
        '<div class="empty-state"><span>👆</span>'
        '<span>在上方粘贴学习材料或上传文件，点击「生成题目」，生成的题目会出现在这里。</span></div>',
        unsafe_allow_html=True,
    )
