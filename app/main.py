"""doc2quiz：把一段学习材料变成带答案解析的单选题。"""

from __future__ import annotations

import os

import streamlit as st
from dotenv import load_dotenv

from quiz import DIFFICULTY_LABELS, MAX_CHARS, generate_questions, make_client, truncate_text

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


def read_uploaded_file(uploaded) -> str:
    """目前只支持纯文本类文件；PDF 留给下一版。"""
    return uploaded.read().decode("utf-8", errors="ignore")


def reset_session() -> None:
    for key in ("questions", "submitted"):
        st.session_state.pop(key, None)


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

source = st.radio("材料来源", ["直接粘贴文本", "上传 .txt 文件"], horizontal=True)

text = ""
if source == "直接粘贴文本":
    text = st.text_area("把你的学习材料贴在这里", height=240, placeholder="例如一段课本内容、课程笔记……")
else:
    uploaded = st.file_uploader("选择一个文本文件", type=["txt", "md"])
    if uploaded is not None:
        text = read_uploaded_file(uploaded)
        if text:
            st.success(f"已读取 {len(text)} 个字符")

preview = truncate_text(text)
if text and len(text.strip()) > MAX_CHARS:
    st.warning(f"材料较长，只使用前 {MAX_CHARS} 个字符。")

col1, col2 = st.columns([1, 1])
generate_clicked = col1.button("生成题目", type="primary", disabled=not preview, use_container_width=True)
if col2.button("清空", use_container_width=True):
    reset_session()
    st.rerun()

api_key = get_secret("DEEPSEEK_API_KEY")
base_url = get_secret("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
model = get_secret("DEEPSEEK_MODEL", "deepseek-chat")

if generate_clicked:
    if not api_key:
        st.error("没有找到 DEEPSEEK_API_KEY。请复制 .env.example 为 .env 并填入你的 Key。")
    else:
        with st.spinner("正在生成题目……"):
            try:
                client, model_name = make_client(api_key, base_url, model)
                st.session_state.questions = generate_questions(
                    client, model_name, preview, num_questions, difficulty
                )
                st.session_state.submitted = False
                st.session_state.pop("score", None)
            except Exception as exc:  # 网络、额度、解析失败都统一提示，避免界面崩溃
                st.error(f"生成失败：{exc}")

questions = st.session_state.get("questions")
if questions:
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
else:
    st.info("在上方粘贴材料后，点击「生成题目」开始。")
