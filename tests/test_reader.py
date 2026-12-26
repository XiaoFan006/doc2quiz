"""文件读取的离线测试：不联网。PDF 用例现场生成，不依赖外部文件。"""

import pytest
from pdf_helpers import FakeUpload, make_pdf

from reader import ReadError, decode_text, extract_pdf_text, normalize_cjk, read_material


# ---------- PDF ----------


def test_pdf_single_page_text_is_extracted():
    data = make_pdf([["Kirchhoff current law says the sum of currents at a node is zero."]])
    assert "Kirchhoff current law" in extract_pdf_text(data)


def test_pdf_multiple_pages_are_all_read():
    data = make_pdf([[f"page {i} marker"] for i in range(5)])
    text = extract_pdf_text(data)
    for i in range(5):
        assert f"page {i} marker" in text


def test_pdf_stops_once_enough_text():
    data = make_pdf([[f"page {i:03d} " + "x" * 80] for i in range(200)])
    text = extract_pdf_text(data, max_chars=1000)
    assert "page 000" in text
    # 每页约 90 字符，攒够 1000 就该停，后面的页不该被读出来
    assert "page 012" not in text
    assert len(text) < 2000


def test_pdf_without_text_raises():
    with pytest.raises(ReadError, match="扫描"):
        extract_pdf_text(make_pdf([[]]))


def test_invalid_pdf_raises():
    with pytest.raises(ReadError, match="无法读取"):
        extract_pdf_text(b"this is not a pdf")


def test_kangxi_radicals_are_normalized():
    # 真实 PDF 里测到的：「一」「入」「瓦」被存成了外形相同的康熙部首
    assert normalize_cjk("第\u2f00章 流\u2f0a \u2f61特") == "第一章 流入 瓦特"


def test_normalize_cjk_leaves_other_characters_alone():
    # 只动康熙部首，全角标点等原有写法保持不变
    text = "电流之和为零（KCL），即 ∑I=0。"
    assert normalize_cjk(text) == text


# ---------- 文本文件 ----------


def test_decode_utf8():
    assert decode_text("电流之和为零".encode("utf-8")) == "电流之和为零"


def test_decode_utf8_with_bom():
    assert decode_text("电流之和为零".encode("utf-8-sig")) == "电流之和为零"


def test_decode_gbk_falls_back():
    # Windows 记事本另存的中文文件常见编码
    assert decode_text("电流之和为零".encode("gbk")) == "电流之和为零"


# ---------- 按类型分发 ----------


def test_read_material_pdf():
    data = make_pdf([["Kirchhoff voltage law says the sum of voltages around a loop is zero."]])
    text = read_material(FakeUpload("课件.PDF", data))
    assert "Kirchhoff voltage law" in text


def test_read_material_txt():
    text = read_material(FakeUpload("note.txt", "电压之和为零".encode("gbk")))
    assert text == "电压之和为零"


def test_oversized_upload_rejected(monkeypatch):
    monkeypatch.setattr("reader.MAX_FILE_BYTES", 10)
    with pytest.raises(ReadError, match="超过"):
        read_material(FakeUpload("note.txt", b"a" * 11))


def test_pdf_page_limit_before_later_text(monkeypatch):
    monkeypatch.setattr("reader.MAX_PDF_PAGES", 2)
    with pytest.raises(ReadError, match="拆分"):
        extract_pdf_text(make_pdf([[], [], ["late text"]]), max_chars=100)
