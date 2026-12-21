import json

import httpx
import pytest

from app.core import config
from app.services import planner


def response(name, args=None):
    return httpx.Response(
        200,
        request=httpx.Request("POST", "https://fake.invalid"),
        json={
            "choices": [
                {
                    "message": {
                        "tool_calls": [
                            {
                                "type": "function",
                                "function": {
                                    "name": name,
                                    "arguments": json.dumps(args or {}),
                                },
                            }
                        ]
                    }
                }
            ]
        },
    )


def test_disabled(client, sample):
    assert (
        client.post("/api/v1/runs", json={**sample[0], "mode": "model"}).status_code == 409
    )


def test_optional_call_and_privacy(monkeypatch, investigate, sample):
    monkeypatch.setattr(config, "READY", True)
    expected = iter(["segments", "uplift", "sensitivity", "allocation", "finish"])
    requests = []

    def post(url, **kwargs):
        body = kwargs["json"]
        requests.append(body)
        step = next(expected)
        assert step in [t["function"]["name"] for t in body["tools"]]
        if step == "finish":
            return response(step, proposal(body, "比对曝光日志"))
        return response(step)

    monkeypatch.setattr(planner.httpx, "post", post)
    run = investigate(sample[1], mode="model")
    assert run["result"]["advice"] == "比对曝光日志"
    assert len(requests) == 5 and all(s["source"] == "model" for s in run["steps"])
    text = json.dumps(requests, ensure_ascii=False)
    assert "移动端" not in text and "桌面端" not in text
    assert sample[1]["title"] not in text and "csv_text" not in text


@pytest.mark.parametrize("error", ["finish", "unknown", "bad_argument", "timeout"])
def test_guardrails(error, monkeypatch, investigate, sample):
    monkeypatch.setattr(config, "READY", True)

    def post(*args, **kwargs):
        if error == "timeout":
            raise httpx.ReadTimeout("private endpoint")
        if error == "bad_argument":
            return response("allocation", {"override": True})
        return response(error)

    monkeypatch.setattr(planner.httpx, "post", post)
    run = investigate(sample[0], mode="model")
    assert run["result"]["level"] == "stop"
    assert "本地策略" in run["note"] and "private" not in run["note"]
    assert len(run["steps"]) == 7 and all(s["source"] == "local" for s in run["steps"])


def test_http_protocol(monkeypatch, investigate, sample):
    """用本地协议替身验证真实 HTTP 序列化、响应解析和收尾。"""
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from threading import Thread

    received = []

    class Fake(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            selected = body["tools"][0]["function"]["name"]
            received.append((self.path, selected))
            args = proposal(body, "核对去重日志") if selected == "finish" else {}
            data = response(selected, args).content
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with HTTPServer(("127.0.0.1", 0), Fake) as server:
        monkeypatch.setattr(config, "READY", True)
        monkeypatch.setattr(config, "BASE", f"http://127.0.0.1:{server.server_port}/v1")
        monkeypatch.setattr(config, "MODEL", "simulator")
        task = Thread(target=server.serve_forever, daemon=True)
        task.start()
        try:
            run = investigate(sample[0], mode="model")
        finally:
            server.shutdown()
            task.join()
    assert len(received) == 8 and received[-1] == ("/v1/chat/completions", "finish")
    assert (
        run["result"]["finish_by"] == "model" and run["result"]["advice"] == "核对去重日志"
    )


def proposal(payload, check):
    ctx = json.loads(payload["messages"][-1]["content"])
    return dict(
        check=check,
        ref=next(iter(ctx["references"])),
        tool="uplift",
        hypothesis="曝光不完整",
        against="若日志一致则排除",
    )
