import csv
import io
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

HEADER = ["segment", "a_n", "a_yes", "b_n", "b_yes"]


def parse_rows(content: str) -> list[dict]:
    reader = csv.reader(io.StringIO(content.lstrip("\ufeff")), strict=True)
    if next(reader, None) != HEADER:
        raise ValueError("首行应为 " + ",".join(HEADER))
    seen, rows = set(), []
    for line, row in enumerate(reader, 2):
        if not row:
            continue
        if len(row) != 5 or not all(
            re.fullmatch(r"[0-9]{1,8}", x.strip()) for x in row[1:]
        ):
            raise ValueError(f"第 {line} 行需要一个人群名和四个非负整数，每项最多八位")
        name = row[0].strip()
        if not 1 <= len(name) <= 24 or not name.isprintable() or name in seen:
            raise ValueError(f"第 {line} 行人群名重复、为空、超过24字或含控制字符")
        a, x, b, y = map(int, row[1:])
        if min(a, b) < 1 or x > a or y > b:
            raise ValueError(f"第 {line} 行各组样本量必须大于零，转化人数不能超过样本量")
        seen.add(name)
        rows.append(dict(zip(HEADER, [name, a, x, b, y], strict=True)))
    if not 1 <= len(rows) <= 30:
        raise ValueError("支持 1 至 30 个互斥人群")
    return rows


class NewRun(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=64)
    csv_text: str = Field(min_length=1, max_length=32000)
    expected_b: float = Field(default=50, ge=5, le=95, allow_inf_nan=False)
    threshold: float = Field(default=0.5, ge=0, le=50, allow_inf_nan=False)
    mode: Literal["local", "model", "assist"] = "local"
    focus: Literal["launch", "robust"] = "launch"
    context: str = Field(
        default="", max_length=300, description="可选业务背景，仅用于本地检索"
    )
    share_evidence: bool = False

    @field_validator("csv_text")
    @classmethod
    def check_data(cls, text):
        try:
            parse_rows(text)
        except csv.Error:
            raise ValueError("CSV 引号格式错误") from None
        return text


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    decision: Literal["ack", "recheck"]
    comment: str = Field(default="", max_length=300)
    lesson: str = Field(
        default="", max_length=240, description="可供本账号后续检索的脱敏复盘摘要"
    )
