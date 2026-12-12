"""界面脚本的冒烟测试：不开浏览器，用 Streamlit 自带的 AppTest 把 main.py 跑一遍。

出题要花 API 额度，所以这里最多走到「即将调用模型」之前的那一步。
"""

from pathlib import Path

import pytest
from pdf_helpers import FakeUpload, make_pdf
from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[1] / "app" / "main.py"
UPLOAD_MODE = "上传文件（.txt / .md / .pdf）"


@pytest.fixture
def app() -> AppTest:
    return AppTest.from_file(str(APP), default_timeout=10)


def source_radio(at: AppTest):
    return next(r for r in at.radio if r.label == "材料来源")


def generate_button(at: AppTest):
    return next(b for b in at.button if b.label == "生成题目")


def test_page_loads_without_error(app):
    at = app.run()
    assert not at.exception
    assert source_radio(at).value == "直接粘贴文本"


def test_switch_to_upload_mode(app):
    at = app.run()
    source_radio(at).set_value(UPLOAD_MODE).run()
    assert not at.exception
    assert source_radio(at).value == UPLOAD_MODE


def test_empty_material_does_not_call_api(app):
    """没填材料就点生成：只提示，不应报错，也不该发起 API 调用。"""
    at = app.run()
    at.button[0].click().run()
    assert not at.exception
    assert "还没有粘贴材料" in at.warning[0].value
    assert not at.session_state.get("questions")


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
