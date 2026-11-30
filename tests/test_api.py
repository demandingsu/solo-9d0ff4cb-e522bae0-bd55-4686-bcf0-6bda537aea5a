"""FastAPI 接口层测试（TestClient 走完整校验与求解链路）。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _post(payload):
    return client.post("/api/legend/arrange", json=payload)


def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_docs_openapi_available():
    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.json").status_code == 200


def test_feasible_chain_zero_labels():
    payload = {
        "pipes": ["P1", "P2", "P3", "P4"],
        "fixed_line_types": [
            {"pipe_id": "P1", "line_type": "solid"}
        ],
        "diagrams": [
            {
                "diagram_id": "图1",
                "label_capacity": 0,
                "confused_pairs": [
                    {"pipe_a": "P1", "pipe_b": "P2"},
                    {"pipe_a": "P2", "pipe_b": "P3"},
                    {"pipe_a": "P3", "pipe_b": "P4"},
                ],
            }
        ],
    }
    r = _post(payload)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["feasible"] is True
    assert body["total_labels"] == 0
    assert body["line_types"]["P1"] == "solid"
    plan = body["diagrams"][0]
    assert plan["monochromatic_pairs"] == []
    assert plan["label_pipe_ids"] == []
    assert plan["used_labels"] == 0
    assert plan["remaining_capacity"] == 0
    assert set(body["legend"].values()) == {"实线", "虚线", "点线"}


def test_k4_minimum_and_dedup_via_api():
    pairs = [
        {"pipe_a": f"P{i}", "pipe_b": f"P{j}"}
        for i in range(1, 5)
        for j in range(i + 1, 5)
    ]
    payload = {
        "pipes": ["P1", "P2", "P3", "P4"],
        "fixed_line_types": [],
        "diagrams": [
            {
                "diagram_id": "K4",
                "label_capacity": 2,
                "confused_pairs": pairs,
            }
        ],
    }
    body = _post(payload).json()
    assert body["feasible"] is True
    assert body["total_labels"] == 2
    plan = body["diagrams"][0]
    assert len(plan["label_pipe_ids"]) == 2
    # 同型线对两端都在补标名单里
    labeled = set(plan["label_pipe_ids"])
    for a, b in plan["monochromatic_pairs"]:
        assert {a, b} <= labeled


def test_cross_diagram_shared_pipe_consistency():
    # P2、P3、P4 同时出现在两张图，线型必须全册一致
    payload = {
        "pipes": ["P1", "P2", "P3", "P4"],
        "fixed_line_types": [
            {"pipe_id": "P1", "line_type": "solid"}
        ],
        "diagrams": [
            {
                "diagram_id": "图1",
                "label_capacity": 1,
                "confused_pairs": [
                    {"pipe_a": "P1", "pipe_b": "P2"},
                    {"pipe_a": "P2", "pipe_b": "P3"},
                    {"pipe_a": "P3", "pipe_b": "P4"},
                ],
            },
            {
                "diagram_id": "图2",
                "label_capacity": 1,
                "confused_pairs": [
                    {"pipe_a": "P1", "pipe_b": "P4"},
                    {"pipe_a": "P3", "pipe_b": "P4"},
                ],
            },
        ],
    }
    body = _post(payload).json()
    assert body["feasible"] is True
    line_types = body["line_types"]
    # 全册只有一份线型表；两张图里同管号的线对判定都基于它
    for plan in body["diagrams"]:
        for a, b in plan["monochromatic_pairs"]:
            assert line_types[a] == line_types[b]
        # 同型线对两端都必须出现在补标名单，且不超名额
        labeled = set(plan["label_pipe_ids"])
        for pair in plan["monochromatic_pairs"]:
            assert set(pair) <= labeled
        assert plan["used_labels"] <= plan["label_capacity"]


def test_insufficient_capacity_returns_reason():
    pairs = [
        {"pipe_a": f"P{i}", "pipe_b": f"P{j}"}
        for i in range(1, 5)
        for j in range(i + 1, 5)
    ]
    payload = {
        "pipes": ["P1", "P2", "P3", "P4"],
        "fixed_line_types": [],
        "diagrams": [
            {
                "diagram_id": "K4图",
                "label_capacity": 1,
                "confused_pairs": pairs,
            }
        ],
    }
    body = _post(payload).json()
    assert body["feasible"] is False
    assert body["line_types"] is None
    assert body["reasons"] and "K4图" in body["reasons"][0]
    diag = body["diagnostics"][0]
    assert diag["over_capacity"] is True
    assert diag["minimum_required_labels"] == 2
    assert diag["label_capacity"] == 1


def test_global_conflict_reports_cross_diagram_reason():
    payload = {
        "pipes": ["P1", "P2", "P3", "P4"],
        "fixed_line_types": [
            {"pipe_id": "P1", "line_type": "solid"},
            {"pipe_id": "P2", "line_type": "dashed"},
            {"pipe_id": "P3", "line_type": "dotted"},
        ],
        "diagrams": [
            {
                "diagram_id": "X",
                "label_capacity": 0,
                "confused_pairs": [{"pipe_a": "P4", "pipe_b": "P1"}],
            },
            {
                "diagram_id": "Y",
                "label_capacity": 0,
                "confused_pairs": [{"pipe_a": "P4", "pipe_b": "P2"}],
            },
            {
                "diagram_id": "Z",
                "label_capacity": 0,
                "confused_pairs": [{"pipe_a": "P4", "pipe_b": "P3"}],
            },
        ],
    }
    body = _post(payload).json()
    assert body["feasible"] is False
    assert any("跨图" in r for r in body["reasons"])
    for diag in body["diagnostics"]:
        assert diag["over_capacity"] is False
        assert diag["minimum_required_labels"] == 0


def test_validation_errors():
    # 超过 12 条管线
    too_many = {
        "pipes": [f"P{i}" for i in range(13)],
        "diagrams": [
            {"diagram_id": "A", "label_capacity": 0, "confused_pairs": []}
        ],
    }
    assert _post(too_many).status_code == 422

    # 引用不存在的管线
    bad_ref = {
        "pipes": ["P1", "P2"],
        "diagrams": [
            {
                "diagram_id": "A",
                "label_capacity": 0,
                "confused_pairs": [{"pipe_a": "P1", "pipe_b": "PX"}],
            }
        ],
    }
    assert _post(bad_ref).status_code == 422

    # 非法线型
    bad_enum = {
        "pipes": ["P1"],
        "fixed_line_types": [{"pipe_id": "P1", "line_type": "wave"}],
        "diagrams": [
            {"diagram_id": "A", "label_capacity": 0, "confused_pairs": []}
        ],
    }
    assert _post(bad_enum).status_code == 422

    # 负名额
    bad_cap = {
        "pipes": ["P1"],
        "diagrams": [
            {"diagram_id": "A", "label_capacity": -1, "confused_pairs": []}
        ],
    }
    assert _post(bad_cap).status_code == 422

    # 自环线对
    self_loop = {
        "pipes": ["P1"],
        "diagrams": [
            {
                "diagram_id": "A",
                "label_capacity": 0,
                "confused_pairs": [{"pipe_a": "P1", "pipe_b": "P1"}],
            }
        ],
    }
    assert _post(self_loop).status_code == 422


def test_fixed_forced_monochromatic_pair_diagnostic():
    # 两条已印定同为实线的线对 + 名额 1 -> 必标 2 个，超额
    payload = {
        "pipes": ["P1", "P2"],
        "fixed_line_types": [
            {"pipe_id": "P1", "line_type": "solid"},
            {"pipe_id": "P2", "line_type": "solid"},
        ],
        "diagrams": [
            {
                "diagram_id": "印刷图",
                "label_capacity": 1,
                "confused_pairs": [{"pipe_a": "P1", "pipe_b": "P2"}],
            }
        ],
    }
    body = _post(payload).json()
    assert body["feasible"] is False
    diag = body["diagnostics"][0]
    assert diag["forced_monochromatic_pairs"] == [["P1", "P2"]]
    assert "已印定同型" in body["reasons"][0]
