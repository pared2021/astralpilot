"""GUI veto 明细验证脚本参数测试。"""

from __future__ import annotations

import pytest

from scripts import verify_gui_veto_evidence as verifier


def test_arguments_accept_existing_report_and_output(tmp_path):
    report = tmp_path / "perception.json"
    report.write_text("{}", encoding="utf-8")

    args = verifier.parse_args([
        "--perception-report", str(report),
        "--out-dir", str(tmp_path / "out"),
    ])

    assert args.perception_report == str(report)
    assert args.out_dir == str(tmp_path / "out")


def test_missing_report_is_rejected(tmp_path):
    with pytest.raises(SystemExit):
        verifier.parse_args([
            "--perception-report", str(tmp_path / "missing.json"),
            "--out-dir", str(tmp_path / "out"),
        ])
