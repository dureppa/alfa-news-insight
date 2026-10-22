import os
from pathlib import Path

import httpx2
import pytest

from recommendations import encoder
from recommendations.encoder import Asset, LocalE5Encoder, download_encoder
from recommendations.news import digest


def test_download_is_pinned_verified_and_idempotent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = "small unit asset"
    asset = Asset(remote="model.onnx", local="model.onnx", size=len(data), sha256=digest(data))
    monkeypatch.setattr(encoder, "ASSETS", (asset,))
    requests: list[httpx2.Request] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(200, content=data.encode())

    with httpx2.Client(transport=httpx2.MockTransport(respond)) as client:
        assert download_encoder(tmp_path, client) == 1
        assert download_encoder(tmp_path, client) == 0
    assert len(requests) == 1
    assert encoder.REVISION in str(requests[0].url)
    assert "authorization" not in requests[0].headers
    assert (tmp_path / "model.onnx").read_text() == data
    assert not (tmp_path / "model.onnx.part").exists()


def test_partial_download_retries_the_same_range_and_checks_server_range(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asset = Asset(remote="model", local="model.onnx", size=3, sha256=digest("yes"))
    monkeypatch.setattr(encoder, "ASSETS", (asset,))
    requests: list[str] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        requests.append(request.headers["range"])
        # A truncated response is retried once; only verified bytes become the model.
        data = b"y" if len(requests) == 1 else b"yes"
        return httpx2.Response(206, content=data, headers={"content-range": "bytes 0-2/3"})

    with httpx2.Client(transport=httpx2.MockTransport(respond)) as client:
        assert download_encoder(tmp_path, client) == 1
    assert requests == ["bytes=0-2", "bytes=0-2"]
    assert (tmp_path / "model.onnx").read_bytes() == b"yes"
    (tmp_path / "model.onnx").unlink()
    with (
        httpx2.Client(
            transport=httpx2.MockTransport(
                lambda request: httpx2.Response(
                    206, content=b"yes", headers={"content-range": "bytes 1-3/3"}
                )
            )
        ) as client,
        pytest.raises(ValueError, match="range"),
    ):
        download_encoder(tmp_path, client)
    assert not (tmp_path / "model.onnx").exists()


@pytest.mark.parametrize("data", [b"bad", b"over the limit"])
def test_corrupt_or_oversize_download_keeps_existing_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, data: bytes
) -> None:
    monkeypatch.setattr(
        encoder,
        "ASSETS",
        (Asset(remote="model", local="model.onnx", size=3, sha256=digest("yes")),),
    )
    target = tmp_path / "model.onnx"
    target.write_bytes(b"old")
    with (
        httpx2.Client(
            transport=httpx2.MockTransport(lambda request: httpx2.Response(200, content=data))
        ) as client,
        pytest.raises(ValueError),
    ):
        download_encoder(tmp_path, client)
    assert target.read_bytes() == b"old"
    assert not target.with_suffix(".onnx.part").exists()


def test_local_encoder_does_not_download_when_weights_are_missing(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="download-encoder"):
        LocalE5Encoder(tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_real_cpu_encoder_handles_russian_and_padding_without_network() -> None:
    directory = os.environ.get("RECOMMENDATIONS_ENCODER_DIR")
    if not directory:
        pytest.skip("Set RECOMMENDATIONS_ENCODER_DIR to test the pinned local weights")
    model = LocalE5Encoder(Path(directory))
    values = model.encode(
        (
            "query: Стоимость банковских кредитов для предприятия, изменение ключевой ставки.",
            "passage: Центральный банк повысил ключевую ставку, кредиты предприятиям могут подорожать.",
            "passage: Завтра ожидается солнечная погода без осадков.",
        )
    )
    assert len(values) == 3 and all(len(vector) == 384 for vector in values)
    assert all(
        sum(value * value for value in vector) == pytest.approx(1.0, abs=1e-5) for vector in values
    )
    similar = sum(a * b for a, b in zip(values[0], values[1], strict=True))
    different = sum(a * b for a, b in zip(values[0], values[2], strict=True))
    assert similar > different
    assert model.encode(()) == ()
    with pytest.raises(ValueError, match="512"):
        model.encode(("passage: " + "новость " * 1000,))
    with pytest.raises(ValueError, match="prefix"):
        model.encode(("Нет префикса",))
