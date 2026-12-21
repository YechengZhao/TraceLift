import pytest


def test_demo_and_assets(client):
    assert client.get("/").status_code == 200
    assert client.get("/ui.js").status_code == 200
    assert client.get("/api/v1/runs/1").json()["status"] == "done"
    assert client.get("/api/v1/runs/9999999").status_code == 404


@pytest.mark.parametrize(
    "index,level,title",
    [
        (0, "stop", "辛普森"),
        (1, "pass", "门槛"),
        (2, "stop", "分流比例异常"),
        (3, "wait", "计数不足"),
    ],
)
def test_cases(investigate, sample, index, level, title):
    case = investigate(sample[index])
    assert case["result"]["level"] == level
    assert title in case["result"]["heading"]
    assert len(case["steps"]) == len({s["tool"] for s in case["steps"]})


def test_simpson_math(investigate, sample):
    run = investigate(sample[0])
    o = {s["tool"]: s["evidence"] for s in run["steps"]}
    assert o["allocation"]["srm_p"] == 1
    assert o["uplift"]["gap"] == pytest.approx(3.30)
    assert o["uplift"]["low"] == pytest.approx(2.313, abs=0.005)
    assert o["segments"]["reversal"]
    assert o["standardize"]["adjusted"] == pytest.approx(-1.35)
    mix = sum(r["contribution"] for r in o["contribution"]["terms"])
    assert mix == pytest.approx(4.65)
    assert mix + o["standardize"]["adjusted"] == pytest.approx(o["uplift"]["gap"])
    assert o["reweight"]["end"] == pytest.approx(-1.2)
    assert o["reweight"]["crossing"] == pytest.approx(73.333333)
    assert len(o["sensitivity"]["removed"]) == 3


def test_tool_paths_depend_on_goal(investigate, sample):
    ordinary = investigate(sample[1])
    robust = investigate(sample[1], focus="robust")
    assert len(ordinary["steps"]) == 3
    assert "sensitivity" in {s["tool"] for s in robust["steps"]}
    assert investigate(sample[1], threshold=5)["result"]["level"] == "wait"


@pytest.mark.parametrize(
    "rows",
    [
        "",
        "same,1,1,2,1\nsame,2,2,2,2",
        "x,10,12,3,0",
        "y,0,0,500,5",
        "x,1.9,1,2,1",
        "x,-2,1,2,1",
        '"x,3,1,3,1',
        ",1,0,1,0",
        "\n".join(f"s{i},1,1,2,2" for i in range(31)),
    ],
)
def test_validation(client, rows):
    form = {"title": "test", "csv_text": "segment,a_n,a_yes,b_n,b_yes\n" + rows}
    assert client.post("/api/v1/runs", json=form).status_code == 422


def test_small_degenerate_single_segment(investigate):
    run = investigate(
        dict(title="zero", csv_text="\ufeffsegment,a_n,a_yes,b_n,b_yes\n一,10,0,10,0"),
        focus="robust",
    )
    assert run["result"]["level"] == "wait"
    assert len(run["steps"]) == 3


def test_review_is_append_only(client, investigate, sample):
    run = investigate(sample[0])
    path = f"/api/v1/runs/{run['id']}"
    review = {"decision": "recheck", "comment": "检查日志 <img>"}
    assert client.post(path + "/review", json=review).status_code == 200
    assert client.post(path + "/review", json={"decision": "ack"}).status_code == 409
    r = client.get(path + "/report")
    assert "要求重查" in r.text and "&lt;img&gt;" in r.text
    assert "attachment" in r.headers["content-disposition"]
    assert client.get(path).json()["review"]["comment"] == review["comment"]


def test_cross_site_denied(client, sample):
    r = client.post(
        "/api/v1/runs", json=sample[0], headers={"sec-fetch-site": "cross-site"}
    )
    assert r.status_code == 403
