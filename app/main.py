"""doc2quiz：把一段学习材料变成带答案解析的单选题。"""

from __future__ import annotations

import os

import streamlit as st
from dotenv import load_dotenv

from quiz import (
    DIFFICULTY_LABELS,
    MAX_CHARS,
    Question,
    Usage,
    check_material,
    make_client,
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


def reset_session() -> None:
    for key in ("questions", "submitted", "score", "usage"):
        st.session_state.pop(key, None)


def queue_clear() -> None:
    """清空按钮：标记下次 rerun 时重置界面，避免直接改 session_state 报错。"""
    st.session_state["_do_clear"] = True


def apply_pending_clear() -> None:
    """在控件渲染之前执行清空，否则 Streamlit 不允许修改已实例化控件对应的状态。"""
    if st.session_state.pop("_do_clear", False):
        reset_session()
        st.session_state.pop("pasted_text", None)


def render_quiz(questions: list[Question]) -> None:
    """渲染答题表单与判分结果。"""
    st.divider()
    with st.form("quiz_form"):
        answers = []
        for i, q in enumerate(questions, start=1):
            st.markdown(f"**{i}. {q.question}**")
            choice = st.radio(
                "选项",
                options=range(len(q.options)),
                format_func=lambda idx, opts=q.options: f"{chr(65 + idx)}. {opts[idx]}",
                index=None,
                key=f"q_{i}",
                label_visibility="collapsed",
            )
            answers.append(choice)
            st.write("")
        submitted = st.form_submit_button("提交答案")

    if submitted:
        unanswered = sum(1 for a in answers if a is None)
        score = sum(1 for q, a in zip(questions, answers) if a == q.answer)
        st.session_state.submitted = True
        st.session_state.score = (score, len(questions), unanswered)

    if st.session_state.get("submitted"):
        score, total, unanswered = st.session_state.score
        if unanswered:
            st.warning(f"还有 {unanswered} 道题没有作答，未作答按错误计算。")
        st.metric("得分", f"{score} / {total}")

        for i, q in enumerate(questions, start=1):
            chosen = answers[i - 1]
            with st.expander(f"第 {i} 题 · {'✅ 正确' if chosen == q.answer else '❌ 错误'}"):
                st.markdown(f"**题目**：{q.question}")
                for idx, opt in enumerate(q.options):
                    mark = "✅" if idx == q.answer else ("❌" if idx == chosen else "　")
                    st.markdown(f"{mark} {chr(65 + idx)}. {opt}")
                st.info(f"解析：{q.explanation or '（模型未提供解析）'}")


st.title("📝 doc2quiz")
st.caption("把课件、笔记或文章变成带解析的单选题")

with st.sidebar:
    st.header("设置")
    num_questions = st.slider("题目数量", min_value=3, max_value=10, value=5)
    difficulty = st.radio(
        "难度",
        options=list(DIFFICULTY_LABELS),
        format_func=lambda k: DIFFICULTY_LABELS[k],
        index=1,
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
        help="PDF 只支持文字版；扫描件、纯图片的 PDF 提取不到文字。",
    )
    if uploaded is not None:
        try:
            text = read_material(uploaded, MAX_CHARS)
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

api_key = get_secret("DEEPSEEK_API_KEY")
base_url = get_secret("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
model = get_secret("DEEPSEEK_MODEL", "deepseek-chat")

if generate_clicked:
    if not api_key:
        st.error("没有找到 DEEPSEEK_API_KEY。请复制 .env.example 为 .env 并填入你的 Key。")
    else:
        st.divider()
        status = st.status("正在生成题目……", expanded=False)
        progress = st.progress(0.0, text=f"已生成 0 / {num_questions} 道题")
        collected: list[Question] = []
        usage = Usage()

        try:
            client, model_name = make_client(api_key, base_url, model)
            for question in stream_questions(
                client, model_name, preview, num_questions, difficulty, usage=usage
            ):
                collected.append(question)
                progress.progress(
                    min(len(collected) / num_questions, 1.0),
                    text=f"已生成 {len(collected)} / {num_questions} 道题",
                )
                # 每出来一道就渲染一道，用户不用干等
                with status.container():
                    st.markdown(f"**{len(collected)}. {question.question}**")
                    for idx, opt in enumerate(question.options):
                        st.markdown(f"　{chr(65 + idx)}. {opt}")

            progress.empty()
            status.update(
                label=f"生成完成，共 {len(collected)} 道题 · 本次消耗 {usage.total_tokens} token",
                state="complete",
            )
            st.session_state.questions = collected
            st.session_state.usage = usage
            st.session_state["total_tokens"] = st.session_state.get("total_tokens", 0) + usage.total_tokens
            st.session_state.submitted = False
            st.session_state.pop("score", None)
            # 重新渲染一次，把上面预览区换成正式答题表单
            st.rerun()
        except Exception as exc:  # 网络、额度、解析失败都统一提示，避免界面崩溃
            progress.empty()
            status.update(label="生成失败", state="error")
            if collected:
                st.warning(f"只生成了 {len(collected)} 道题就中断了。")
                st.session_state.questions = collected
                st.session_state.submitted = False
            st.error(f"生成失败：{exc}")

questions = st.session_state.get("questions")
if questions:
    usage = st.session_state.get("usage")
    if usage is not None:
        st.caption(f"本次生成消耗：{usage}")
    render_quiz(questions)
else:
    st.info("在上方粘贴材料或上传文件，然后点击「生成题目」。")
