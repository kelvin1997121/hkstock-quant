"""Dashboard must distinguish old cached reports from the new evaluation engine."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js required for dashboard check")
def test_legacy_snapshot_gets_explicit_pending_refresh_notice():
    html = (Path(__file__).resolve().parents[1] / "docs" / "index.html").read_text()
    js = "function evaluationStatusText" + html.split("function evaluationStatusText", 1)[1].split("function render(d)", 1)[0]
    js += "\nconsole.log(JSON.stringify([evaluationStatusText({}),evaluationStatusText({evaluation_asof:null}),evaluationStatusText({evaluation_asof:'2026-12-21'})]));"
    result = json.loads(subprocess.run(["node", "-e", js], check=True, capture_output=True, text=True).stdout)
    assert "舊版" in result[0] and "下一次自動更新" in result[0]
    assert "未有已完成收市" in result[1]
    assert "2026-12-21" in result[2]
    assert "舊版記錄；候選可計分數未提供" in html
    assert "cl.pick_n ?? cl.n" not in html
