"""Check caret event lifecycle in JavaScript; pixel placement needs a real browser."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from smooth_caret import SMOOTH_CARET_HTML


def run_helper(scenario):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is needed for caret script tests")
    script = SMOOTH_CARET_HTML.split("<script>", 1)[1].split("</script>", 1)[0]
    result = subprocess.run(
        [node, str(Path(__file__).with_name("smooth_caret_harness.cjs"))],
        input=json.dumps({"script": script, "scenario": scenario}),
        capture_output=True, text=True, encoding="utf-8", timeout=10, check=True,
    )
    return json.loads(result.stdout)


def test_focused_caret_stops_measuring_when_idle():
    assert run_helper("idle") == {"extraReads": 0, "pending": 0}


def test_pending_frame_cannot_redisplay_caret_after_window_blur():
    assert run_helper("blur") == {"visible": False}


def test_typing_updates_caret_without_changing_input():
    assert run_helper("interaction") == {"visible": True, "pending": 0, "value": "testx"}


def test_accessibility_fallback_can_be_toggled():
    assert run_helper("reduced-motion") == {"fallback": True, "restored": True, "pending": 0}


def test_page_changes_still_update_caret():
    assert run_helper("page-change") == {"updated": True, "pending": 0}


def test_selection_and_composition_events_preserve_input():
    assert run_helper("composition") == {
        "selected": False, "composing": True, "finished": True, "pending": 0, "value": "test",
    }
