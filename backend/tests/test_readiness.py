from pathlib import Path

import pytest

from backend.readiness import ready
from recommendations.encoder import Asset


def test_news_readiness_requires_both_model_assets_and_prepared_cards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "backend.readiness.ASSETS",
        (Asset(remote="test", local="test.onnx", size=4, sha256="0" * 64),),
    )
    assert not ready(tmp_path, 1)
    (tmp_path / "test.onnx").write_bytes(b"part")
    assert not ready(tmp_path, 0)
    assert ready(tmp_path, 1)
    (tmp_path / "test.onnx").write_bytes(b"incomplete")
    assert not ready(tmp_path, 1)
