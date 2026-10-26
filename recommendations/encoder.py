"""Pinned E5 ONNX encoder. Only download-encoder accesses the public model host."""

import hashlib
from pathlib import Path
from typing import BinaryIO, cast

import httpx2
import numpy as np
import numpy.typing as npt
from tokenizers import Tokenizer

from agent.contracts import AgentModel

REPOSITORY = "Xenova/multilingual-e5-small"
REVISION = "761b726dd34fb83930e26aab4e9ac3899aa1fa78"
MODEL_ID = f"{REPOSITORY}@{REVISION}:int8:masked-mean:l2:512:v1"
DEFAULT_ENCODER_DIR = Path("recommendations/data/models/multilingual-e5-small")


class Asset(AgentModel):
    remote: str
    local: str
    size: int
    sha256: str


ASSETS = (
    Asset(
        remote="onnx/model_quantized.onnx",
        local="model.onnx",
        size=118308185,
        sha256="f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193",
    ),
    Asset(
        remote="tokenizer.json",
        local="tokenizer.json",
        size=17082730,
        sha256="0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
    ),
)


def verified(path: Path, asset: Asset) -> bool:
    if not path.is_file() or path.stat().st_size != asset.size:
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == asset.sha256


def _download_asset(
    asset: Asset,
    output: BinaryIO,
    client: httpx2.Client,
    *,
    repository: str = REPOSITORY,
    revision: str = REVISION,
) -> None:
    url = f"https://huggingface.co/{repository}/resolve/{revision}/{asset.remote}"
    offset = 0
    while offset < asset.size:
        end = min(offset + 8 * 1024 * 1024, asset.size) - 1
        for attempt in range(2):
            try:
                with client.stream(
                    "GET", url, headers={"Range": f"bytes={offset}-{end}"}
                ) as response:
                    response.raise_for_status()
                    if response.status_code == 206:
                        if (
                            response.headers.get("content-range")
                            != f"bytes {offset}-{end}/{asset.size}"
                        ):
                            raise ValueError("Unexpected model byte range")
                        expected = end - offset + 1
                    elif response.status_code == 200 and offset == 0:
                        expected = asset.size
                    else:
                        raise ValueError("Model host did not honor the byte range")
                    total = 0
                    for chunk in response.iter_bytes(chunk_size=64 * 1024):
                        total += len(chunk)
                        if total > expected:
                            raise ValueError("Model download exceeds pinned size")
                        output.write(chunk)
                    if total != expected:
                        raise httpx2.RemoteProtocolError("Incomplete model byte range")
                offset += total
                break
            except httpx2.HTTPError:
                output.seek(offset)
                output.truncate()
                if attempt:
                    raise


def download_encoder(directory: Path, client: httpx2.Client) -> int:
    """Bounded downloads, exact revision and checksums; no inference API or credentials."""
    directory.mkdir(parents=True, exist_ok=True)
    downloaded = 0
    for asset in ASSETS:
        target = directory / asset.local
        if verified(target, asset):
            continue
        temporary = target.with_suffix(target.suffix + ".part")
        created = False
        try:
            with temporary.open("xb") as output:
                created = True
                _download_asset(asset, output, client)
            if not verified(temporary, asset):
                raise ValueError("Model asset checksum mismatch")
            temporary.replace(target)
            downloaded += 1
        finally:
            if created:
                temporary.unlink(missing_ok=True)
    return downloaded


class LocalE5Encoder:
    model_id = MODEL_ID
    dimension = 384

    def __init__(self, directory: Path = DEFAULT_ENCODER_DIR, *, threads: int = 2) -> None:
        if not 1 <= threads <= 2:
            raise ValueError("Encoder supports one or two CPU threads")
        for asset in ASSETS:
            if not verified(directory / asset.local, asset):
                raise ValueError("Missing or corrupt encoder; run download-encoder explicitly")
        import onnxruntime as ort  # type: ignore[import-untyped]

        ort.disable_telemetry_events()
        self._tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self._tokenizer.no_truncation()
        self._tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        self._session = ort.InferenceSession(
            str(directory / "model.onnx"),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        self._input_names = {item.name for item in self._session.get_inputs()}

    def encode(self, texts: tuple[str, ...]) -> tuple[tuple[float, ...], ...]:
        result: list[tuple[float, ...]] = []
        for offset in range(0, len(texts), 8):
            batch = texts[offset : offset + 8]
            if any(not text.startswith(("query: ", "passage: ")) for text in batch):
                raise ValueError("E5 inputs require query/passage prefixes")
            tokens = self._tokenizer.encode_batch(list(batch))
            if any(len(item.ids) > 512 for item in tokens):
                raise ValueError("Embedding input exceeds 512 tokens; split into smaller passages")
            inputs = {
                "input_ids": np.asarray([item.ids for item in tokens], dtype=np.int64),
                "attention_mask": np.asarray(
                    [item.attention_mask for item in tokens], dtype=np.int64
                ),
                "token_type_ids": np.asarray([item.type_ids for item in tokens], dtype=np.int64),
            }
            hidden = cast(
                npt.NDArray[np.float32],
                self._session.run(
                    ["last_hidden_state"],
                    {key: value for key, value in inputs.items() if key in self._input_names},
                )[0],
            )
            mask = inputs["attention_mask"][..., None]
            pooled = (hidden * mask).sum(axis=1) / mask.sum(axis=1)
            pooled /= np.linalg.norm(pooled, axis=1, keepdims=True)
            result.extend(tuple(float(value) for value in row) for row in pooled)
        return tuple(result)
