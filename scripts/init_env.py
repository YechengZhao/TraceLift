"""为 Docker Compose 生成本机密钥。不会覆盖已有配置。"""

import os
import secrets
from pathlib import Path

target = Path(__file__).resolve().parents[1] / ".env"
try:
    fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
except FileExistsError:
    print(".env already exists. Retaining existing credentials.")
else:
    with os.fdopen(fd, "w", encoding="utf-8") as output:
        for key in [
            "TL_MYSQL_ROOT",
            "TL_MYSQL_PASSWORD",
            "TL_REDIS_PASSWORD",
            "TL_JWT_SECRET",
        ]:
            print(key + "=" + secrets.token_hex(32), file=output)
        output.write("# Optional model service\nTL_BASE_URL=\nTL_MODEL=\nTL_API_KEY=\n")
    print("Created .env - keep it private.")
