"""知识点清单、批次导航和学习进度。"""

import math
import streamlit as st

from quiz import Usage, VERDICT_LABELS, describe_error
from study_plan import (
    BATCH_SIZE,
    MAX_TOPICS,
    Plan,
    estimate_extraction_tokens,
    estimate_generation_tokens,
    extract_topics,
)


def token_range(low: int, high: int) -> str:
    if high >= 10000:
        return f"{low / 10000:.1f} 万–{high / 10000:.1f} 万 token"
    return f"{low:,}–{high:,} token"


def show_progress(plan: Plan):
    total = len(plan.topics)
    remaining = plan.pending()
    covered = total - len(remaining)
    st.progress(covered / total, text=f"已出题 {covered} / {total} 个知识点 · 覆盖率 {covered * 100 // total}%")
    status = {}
    for n, batch in enumerate(plan.batches, 1):
        for j, i in enumerate(batch.ids):
            verdict = "unanswered"
            if batch.submitted:
                answer = batch.answers[j]
                q = batch.questions[j]
                if q.kind == "short" and answer.strip():
                    verdict = batch.grades[j].verdict if j in batch.grades else "ungraded"
                elif q.kind == "choice" and answer is not None:
                    verdict = "correct" if q.answer == answer else "wrong"
            status[i] = (n, verdict)
    results = [v for _, v in status.values()]
    st.caption(" · ".join(f"{label} {results.count(k)}" for k, label in VERDICT_LABELS.items())
               + f" · 待出题 {len(remaining)}")
    with st.expander("查看每个知识点的练习情况"):
        st.dataframe([
            {"编号": i, "知识点": name, "原文段": n,
             "批次": str(status[i][0]) if i in status else "—",
             "状态": VERDICT_LABELS[status[i][1]] if i in status else "待出题"}
            for i, (n, name) in enumerate(plan.topics, 1)
        ], hide_index=True)
        st.caption("覆盖率按已确认的知识点清单计算，表示已有对应题目，不代表已经掌握。")


def show_plan(difficulty, kind, connect, add_usage, render_quiz, clear):
    plan = st.session_state.plan
    version = st.session_state.plan_version
    count = len(plan.parts)
    done = len(plan.extracted)
    with st.container(border=True):
        st.subheader("学习材料")
        st.caption(f"共 {sum(map(len, plan.parts))} 个字符 · {count} 段 · 进度仅在本次会话中保留")
        if count > 1:
            st.caption("请核对分段原文，尤其是 PDF 中的图片、表格和跨段内容。")
        with st.expander("查看分段原文"):
            n = st.selectbox("原文段", range(1, count + 1))
            st.text(plan.parts[n - 1])
        st.button("重新开始（清空本次进度）", on_click=clear)

    usage = Usage()
    if done < count:
        error = st.session_state.pop("analysis_error", None)
        if error:
            st.error(error)
        st.info(f"已分析 {done} / {count} 段。剩余材料预计调用模型 {count - done} 次，出题另计。")
        e_low, e_high = estimate_extraction_tokens(plan.parts[done:])
        st.caption(f"提取阶段预计再消耗约 {token_range(e_low, e_high)}（估算，实际随模型输出浮动）")
        if not st.button("继续分析" if done else "提取知识点", type="primary"):
            return
        progress = st.progress(done / count)
        try:
            conn = connect()
            if not conn:
                st.error("请先配置 API Key。")
                return
            for i in range(done, count):
                progress.progress(i / count, text=f"正在分析第 {i + 1} / {count} 段")
                plan.extracted.append(extract_topics(*conn, plan.parts[i], usage))
        except Exception as exc:
            st.session_state.analysis_error = f"第 {len(plan.extracted) + 1} 段分析失败，已保留前面各段。{describe_error(exc)}"
        finally:
            add_usage(usage)
        st.rerun()

    if not plan.topics:
        st.subheader("确认知识点清单")
        st.caption("双击可修改，取消勾选可跳过，在表尾可新增。请对照原文检查遗漏及同义项。开始出题后清单和设置固定。")
        empty = [str(i) for i, names in enumerate(plan.extracted, 1) if not names]
        if empty:
            st.warning(f"第 {'、'.join(empty)} 段未提取到知识点，请核对并手动补充。")
        all_rows = plan.rows()
        if len(all_rows) > MAX_TOPICS:
            st.warning(
                f"共提取到 {len(all_rows)} 个知识点，单次最多选用 {MAX_TOPICS} 个；"
                "超出部分已默认不勾选，请自行取舍。"
            )
        editor_key = f"topics_{version}"
        if editor_key not in st.session_state:
            # 控件切换模式后会被 Streamlit 清理，从独立草稿恢复。
            # 同一次编辑期间保持输入表不变，避免重复应用编辑记录。
            plan.editor_source = plan.draft if plan.draft is not None else (
                plan.rows() or [{"选用": True, "原文段": 1, "知识点": ""}]
            )
        edited = st.data_editor(
            plan.editor_source, num_rows="dynamic", hide_index=True, key=editor_key,
            column_config={
                "选用": st.column_config.CheckboxColumn(default=True),
                "原文段": st.column_config.NumberColumn(min_value=1, max_value=count, step=1, default=1),
                "知识点": st.column_config.TextColumn(width="large", max_chars=200),
            },
        )
        plan.draft = edited
        try:
            selected = plan.selection(edited)
        except ValueError as exc:
            st.warning(str(exc))
            return
        total = len(selected)
        batches = math.ceil(total / BATCH_SIZE)
        st.write(f"已选 {total} / {MAX_TOPICS} 个知识点 · 预计 {total} 道题，至少 {batches} 批")
        g_low, g_high = estimate_generation_tokens(plan.parts, selected)
        st.caption(f"出题预计调用模型 {batches} 批，消耗约 {token_range(g_low, g_high)}（估算，不含简答批改和失败重试）")
        if not st.button("确认清单并生成第一批", type="primary", disabled=not total):
            return
        plan.topics, plan.difficulty, plan.kind = selected, difficulty, kind
    else:
        summary = st.container()
        notice = st.session_state.pop("batch_notice", None)
        if notice:
            st.warning(notice)
        if plan.batches:
            if len(plan.batches) > 1:
                plan.current = st.selectbox(
                    "切换批次（仅保留已提交的答案）", range(len(plan.batches)),
                    index=plan.current, format_func=lambda i: f"第 {i + 1} 批",
                    key=f"batch_{version}_{len(plan.batches)}",
                )
            batch = plan.batches[plan.current]
            st.subheader(f"第 {plan.current + 1} 批 · {len(batch.ids)} 道题")
            render_quiz(batch.questions, batch)
        with summary:
            show_progress(plan)
        if not plan.pending():
            st.success("清单中的知识点均已出题，可切换批次复习。")
            return
        unsubmitted = any(not b.submitted for b in plan.batches)
        if unsubmitted:
            st.caption("生成下一批前，请先切换到尚未提交的批次并提交答案。")
        if not st.button("生成下一批" if plan.batches else "重试第一批", type="primary",
                         disabled=unsubmitted):
            return

    size = min(BATCH_SIZE, len(plan.pending()))
    try:
        conn = connect()
        if not conn:
            raise ValueError("请先配置 API Key。")
        with st.spinner(f"正在为 {size} 个知识点出题……"):
            plan.next_batch(*conn, usage)
        missing = size - len(plan.batches[-1].ids)
        if missing:
            st.session_state.batch_notice = f"本批有 {missing} 个知识点未获得有效题目，下一批会优先补出。"
    except Exception as exc:
        st.session_state.batch_notice = f"出题失败，已保留进度。{describe_error(exc)}"
    finally:
        add_usage(usage)
    st.rerun()
