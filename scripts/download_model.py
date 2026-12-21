"""可选下载。仅访问指定的公开模型文件并比对 SHA-256。"""

from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen

url = "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/qwen2.5-0.5b-instruct-q4_k_m.gguf"
digest = "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"
target = Path(__file__).resolve().parents[1] / "data" / "qwen.gguf"
target.parent.mkdir(exist_ok=True)
if target.exists():
    raise SystemExit("File exists. No changes made.")
partial = target.with_suffix(".part")
hasher = sha256()
with urlopen(url, timeout=90) as stream, partial.open("wb") as out:
    while block := stream.read(1024 * 1024):
        hasher.update(block)
        out.write(block)
if hasher.hexdigest() != digest:
    raise ValueError("Checksum mismatch. Do not load the downloaded file.")
partial.rename(target)
print("Saved", target)
