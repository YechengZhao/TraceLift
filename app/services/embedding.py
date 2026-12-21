"""中文稠密向量。模型文件随包分发，推理不访问网络。"""

import hashlib
import os
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path
from threading import Lock

import numpy as np

ROOT = Path(__file__).resolve().parents[1] / "encoder"
REV = "bge-small-zh-v1.5-q8-15b717c3"
LOCK = Lock()


@lru_cache(maxsize=1)
def _load():
    import onnxruntime as ort
    from tokenizers import Tokenizer

    hashes = {
        "bge.onnx": "15b717c382bcb518ba457b93ea6850ede7f4f1cd8937454aa06972366cd19bcc",
        "tokenizer.json": "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26",
    }
    for file, expected in hashes.items():
        if hashlib.sha256((ROOT / file).read_bytes()).hexdigest() != expected:
            raise ValueError("模型校验失败")
    tokenizer = Tokenizer.from_file(str(ROOT / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=512)
    tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
    opt = ort.SessionOptions()
    opt.intra_op_num_threads = 2
    opt.inter_op_num_threads = 1
    model = ort.InferenceSession(
        str(ROOT / "bge.onnx"), opt, providers=["CPUExecutionProvider"]
    )
    return tokenizer, model


def embed(texts, *, query=False):
    if os.getenv("TL_EMBEDDING") == "off":
        raise RuntimeError("已关闭向量检索")
    with LOCK:
        tokenizer, model = _load()
    prefix = "为这个句子生成表示以用于检索相关文章：" if query else ""
    vectors = []
    for start in range(0, len(texts), 8):
        batch = tokenizer.encode_batch([prefix + s for s in texts[start : start + 8]])
        feed = {
            key: np.asarray([getattr(item, field) for item in batch], dtype=np.int64)
            for key, field in (
                ("input_ids", "ids"),
                ("attention_mask", "attention_mask"),
                ("token_type_ids", "type_ids"),
            )
        }
        cls = model.run(None, feed)[0][:, 0, :]
        norm = np.linalg.norm(cls, axis=1, keepdims=True)
        if not np.isfinite(cls).all() or np.any(norm <= 0) or cls.shape[1] != 512:
            raise ValueError("向量无效")
        vectors.extend((cls / norm).astype("<f4"))
    return vectors


# 缓存键不含原文；复盘内容或模型版本改变即失效。


_HISTORY = OrderedDict()


def cached_history(owner, history):
    keys = [
        (owner, h["id"], REV, hashlib.sha256(h["text"].encode()).digest()) for h in history
    ]
    with LOCK:
        vectors = {key: _HISTORY[key] for key in keys if key in _HISTORY}
    todo = [
        (key, h["text"]) for key, h in zip(keys, history, strict=True) if key not in vectors
    ]
    if todo:
        values = embed([text for _, text in todo])
        vectors.update((pair[0], v) for pair, v in zip(todo, values, strict=True))
        with LOCK:
            _HISTORY.update(vectors)
            while len(_HISTORY) > 1024:
                _HISTORY.popitem(last=False)
    return [vectors[key] for key in keys]
