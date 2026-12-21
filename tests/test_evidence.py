import base64
import json
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core import config
from app.main import app
from app.services import embedding, planner
from app.services.knowledge import blocks
from app.services.ranking import rank

KB = "/api/v1/knowledge"
RUN = "/api/v1/runs"


def document(text):
    return dict(
        filename="运营复盘.md",
        tags=["mix"],
        payload=base64.b64encode(text.encode()).decode(),
    )


def test_offline_encoder():
    a, b = embedding.embed(["支付重试", "老客短信"])
    assert len(a) == 512 and a @ a == pytest.approx(1, abs=1e-5)
    assert a @ b < 0.99


def test_split_long_text():
    text = "# 第一页\n" + "a" * 400 + "\n## 下一节\n结束"
    _, parts = blocks("x.md", document(text)["payload"])
    assert [len(t) for h, t in parts] == [320, 128, 2]
    assert "下一节" in parts[2][0]


def test_pdf():
    import io

    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    out = io.BytesIO()
    w = PdfWriter()
    p = w.add_blank_page(width=300, height=400)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    p[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
    )
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 14 Tf 10 10 Td (review) Tj ET")
    p[NameObject("/Contents")] = stream
    w.write(out)
    _, parts = blocks("demo.pdf", base64.b64encode(out.getvalue()).decode())
    assert parts[0][1] == "review" and "1 页" in parts[0][0]


@pytest.mark.parametrize("f", ["a.png", "a.pdf", "../a.md", "a.csv"])
def test_invalid_docs(client, f):
    assert client.post(KB, json={**document("text"), "filename": f}).status_code == 422


def test_store_isolation_dedup_snapshot(client, sample, investigate):
    other = TestClient(app)
    assert (
        other.post(
            "/api/v1/auth/register",
            json=dict(name="u" + uuid4().hex[:8], password="secret1234"),
        ).status_code
        == 201
    )
    d = document("# 来源\n渠道投放复盘ZX4289，召回短信偏向老客。")
    first = client.post(KB, json=d)
    assert first.status_code == 201
    assert client.post(KB, json=d).status_code == 409
    query = {"text": "ZX4289", "mode": "bm25"}
    assert client.post(KB + "/search", json=query).json()["hits"][0]["kind"] == "document"
    assert not other.post(KB + "/search", json=query).json()["hits"]
    path = KB + "/" + first.json()["digest"] + "/remove"
    assert other.post(path, json={}).status_code == 404
    case = investigate(sample[0], context="召回短信偏向老客")
    assert client.post(path, json={}).status_code == 200
    assert not client.post(KB + "/search", json=query).json()["hits"]
    assert "ZX4289" in client.get(f"{RUN}/{case['id']}/report").text


def test_lesson_not_private_comment(client, investigate, sample):
    case = investigate(sample[0])
    data = dict(decision="ack", comment="private1245", lesson="核对召回短信版本 SC19876")
    client.post(f"{RUN}/{case['id']}/review", json=data).raise_for_status()
    text = client.post(KB + "/search", json=dict(text="SC19876", mode="bm25")).text
    assert "SC19876" in text and "private1245" not in text


def test_without_vectors(client, monkeypatch):
    monkeypatch.setenv("TL_EMBEDDING", "off")
    data = client.post(KB + "/search", json=dict(text="分流比例")).json()
    assert data["degraded"] and data["hits"] and not data["encoder"]
    assert client.post(KB, json=document("临时测试")).status_code == 503


@pytest.mark.parametrize("flag", [True, False])
def test_assist_permission(client, sample, monkeypatch, investigate, flag):
    monkeypatch.setattr(config, "READY", True)
    received = []

    def fake(url, **kw):
        body = kw["json"]
        assert len(body["tools"]) == 1
        ctx = json.loads(body["messages"][-1]["content"])
        received.append(ctx)
        prop = dict(
            ref=next(iter(ctx["references"])),
            tool="uplift",
            hypothesis="渠道不同",
            against="分渠道占比一致",
            check="按投放批次查名单",
        )
        return reply("finish", prop)

    monkeypatch.setattr(planner.httpx, "post", fake)
    run = investigate(sample[0], mode="assist", context="业务敏感背景", share_evidence=flag)
    assert run["metrics"]["calls"] == 1 and not run["metrics"]["fallback"]
    assert ("业务敏感背景" in str(received)) == flag
    assert "private1245" not in str(received)
    if not flag:
        assert all(key.startswith("H") for key in received[0]["references"])
    assert run["result"]["diagnosis"]["items"][0]["source"] == "model"


def reply(name, args):
    return httpx.Response(
        200,
        request=httpx.Request("POST", "http://localhost"),
        json={
            "choices": [
                {
                    "message": {
                        "tool_calls": [
                            {"function": {"name": name, "arguments": json.dumps(args)}}
                        ]
                    }
                }
            ],
            "usage": {"completion_tokens": 1, "prompt_tokens": 1},
        },
    )


@pytest.mark.parametrize("bad_ref", [True, False])
def test_one_follow_up(monkeypatch, sample, investigate, bad_ref):
    monkeypatch.setattr(config, "READY", True)
    searches = []

    def model(url, **kw):
        names = [t["function"]["name"] for t in kw["json"]["tools"]]
        if "search" in names:
            searches.append(1)
            return reply("search", {"query": "观察周期"})
        if "finish" in names:
            ctx = json.loads(kw["json"]["messages"][1]["content"])
            key = "fake_id" if bad_ref else next(iter(ctx["references"]))
            return reply(
                "finish",
                dict(
                    ref=key,
                    tool="uplift",
                    hypothesis="周期偏短",
                    against="覆盖完整周期",
                    check="核对实验起止时间",
                ),
            )
        return reply(names[0], {})

    monkeypatch.setattr(planner.httpx, "post", model)
    run = investigate(sample[1], mode="model")
    assert searches == [1] and run["metrics"]["fallback"] == bad_ref
    assert run["result"]["retrieval"]["follow_up"] == "观察周期"
    assert run["result"]["level"] == "pass"


def test_no_overlap():
    assert not rank(
        [dict(tags=["mix"], title="a", text="b")], "c", ["general"], mode="tags"
    )


def test_private_endpoints(client):
    anon = TestClient(app)
    assert anon.get(KB).status_code == 401
    assert anon.post(KB + "/search", json={"text": "hello"}).status_code == 401
