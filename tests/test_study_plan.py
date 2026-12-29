import json

import pytest

from fake_api import FakeClient
from quiz import Usage
from study_plan import (
    MAX_DOCUMENT,
    MAX_TOPICS,
    Plan,
    estimate_extraction_tokens,
    estimate_generation_tokens,
    split_material,
)


def choice(i):
    return dict(topic_id=i, question=f"问题{i}", options=list("ABCD"), answer=1)


def test_split_keeps_tail_and_breaks_at_sentence():
    text = "甲" * 5300 + "。" + "乙" * 6200 + "尾部考点"
    pieces = split_material(text)
    assert pieces[0].endswith("。") and "".join(pieces) == text
    assert max(map(len, pieces)) <= 6000
    with pytest.raises(ValueError):
        split_material("甲" * (MAX_DOCUMENT + 1))


def test_editor_deduplicates_and_preserves_selected_source():
    p = Plan(["甲", "乙"], [["概念一", "概念二"], ["概念一", "概念三"]])
    rows = p.rows()
    assert len(rows) == 3
    rows[0]["选用"] = False
    rows[1]["知识点"] = "补充"
    assert p.selection(rows) == [(1, "补充"), (2, "概念三")]


def test_partial_mixed_batch_retries_only_uncovered():
    p = Plan(["第一段", "末尾内容"], topics=[(1, "甲"), (2, "乙"), (1, "丙")], kind="mixed")
    items = [choice("3"), choice(3), choice(2), choice(9), choice(True),
             dict(choice(1), question="问题3")]
    p.next_batch(FakeClient(json.dumps({"questions": items})), "m", Usage())
    assert p.pending() == [1, 2]
    client = FakeClient(json.dumps({"questions": [
        dict(topic_id=2, question="乙题", reference_answer="参考"), choice(1)]}))
    p.next_batch(client, "m", Usage())
    assert "末尾内容" in client.last_messages[-1]["content"]
    assert p.pending() == [] and p.batches[1].ids == [1, 2]


def test_invalid_batch_does_not_advance():
    p = Plan(["材料"], topics=[(1, "甲")])
    with pytest.raises(ValueError):
        p.next_batch(FakeClient('{"questions":[]}'), "m", Usage())
    assert p.pending() == [1] and not p.batches


def test_mixed_retry_prompt_uses_remaining_topic_types():
    p = Plan(["材料"], topics=[(1, f"考点{i}") for i in range(1, 6)], kind="mixed")
    from study_plan import Batch
    from fake_api import short_question
    p.batches = [Batch([2], [short_question()])]
    client = FakeClient(json.dumps({"questions": [choice(1)]}))
    p.next_batch(client, "m", Usage())
    prompt = client.last_messages[-1]["content"]
    assert "各占一半" not in prompt
    assert "交替出现" not in prompt
    assert '"topic_id": 4' in prompt and '"kind": "short"' in prompt


def test_rows_only_select_first_limit_and_selection_rejects_overflow():
    p = Plan(["甲"], extracted=[[f"考点{i}" for i in range(1, MAX_TOPICS + 5)]])
    rows = p.rows()
    assert len(rows) == MAX_TOPICS + 4
    assert sum(row["选用"] for row in rows) == MAX_TOPICS
    assert len(p.selection(rows)) == MAX_TOPICS
    for row in rows:
        row["选用"] = True
    with pytest.raises(ValueError, match="最多"):
        p.selection(rows)


def test_token_estimates_are_positive_and_scale():
    parts = ["甲" * 100]
    e_low, e_high = estimate_extraction_tokens(parts)
    g_low, g_high = estimate_generation_tokens(parts, [(1, "甲"), (1, "乙")])
    assert 0 < e_low < e_high and 0 < g_low < g_high
    big_low, big_high = estimate_extraction_tokens(["甲" * 6000])
    assert big_low > e_low and big_high > e_high
