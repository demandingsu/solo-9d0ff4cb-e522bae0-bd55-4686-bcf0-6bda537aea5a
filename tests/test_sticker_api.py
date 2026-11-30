"""勘误制贴接口层测试（TestClient 走完整校验与求解链路）。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from app.sticker_solver import contains, intersects

client = TestClient(app)

URL = "/api/correction/stickers"


def _rect(x, y, w, h):
    return {"x": x, "y": y, "width": w, "height": h}


def _base_payload(**overrides):
    payload = {
        "pipe_labels": [
            {"pipe_id": "P1", "old_box": _rect(10, 10, 30, 12)},
            {"pipe_id": "P2", "old_box": _rect(42, 10, 30, 12)},
            {"pipe_id": "P3", "old_box": _rect(10, 40, 30, 12)},
        ],
        "corrections": [
            {"pipe_id": "P1", "new_box": _rect(10, 10, 36, 12)}
        ],
        "allowed_area": _rect(0, 0, 200, 300),
        "forbidden_boxes": [_rect(90, 5, 20, 50)],
        "max_sticker_width": 80,
        "max_sticker_height": 40,
    }
    payload.update(overrides)
    return payload


def test_sticker_docs_and_openapi_available():
    assert client.get("/docs").status_code == 200
    schema = client.get("/openapi.json").json()
    assert URL in schema["paths"]


def test_sticker_covers_neighbor_and_reprints_in_place():
    """需求点名场景：新字框压到邻号旧字框，连带完整盖住并原位重印。"""
    body = client.post(URL, json=_base_payload()).json()
    assert body["feasible"] is True
    assert body["sticker_count"] == 1
    sticker = body["stickers"][0]
    rect = sticker["rect"]

    # 贴片必须完整盖住 P1、P2 的旧框与 P1 的新框
    assert contains(
        (rect["x"], rect["y"], rect["width"], rect["height"]),
        (10, 10, 30, 12),
    )
    assert contains(
        (rect["x"], rect["y"], rect["width"], rect["height"]),
        (42, 10, 30, 12),
    )
    assert contains(
        (rect["x"], rect["y"], rect["width"], rect["height"]),
        (10, 10, 36, 12),
    )

    reprints = {item["pipe_id"]: item for item in sticker["reprints"]}
    assert set(reprints) == {"P1", "P2"}
    assert reprints["P1"]["corrected"] is True
    assert reprints["P1"]["print_box"] == _rect(10, 10, 36, 12)
    # 未改的 P2 按原位（旧字框位置）重印
    assert reprints["P2"]["corrected"] is False
    assert reprints["P2"]["print_box"] == _rect(42, 10, 30, 12)

    # 贴片不得压图记框、不得超尺寸 / 越界
    assert not intersects(
        (rect["x"], rect["y"], rect["width"], rect["height"]),
        (90, 5, 20, 50),
    )
    assert rect["width"] <= 80 and rect["height"] <= 40
    assert contains((0, 0, 200, 300),
                    (rect["x"], rect["y"], rect["width"], rect["height"]))


def test_two_stickers_share_edge():
    payload = {
        "pipe_labels": [
            {"pipe_id": "A", "old_box": _rect(0, 0, 20, 10)},
            {"pipe_id": "B", "old_box": _rect(0, 10, 20, 10)},
        ],
        "corrections": [
            {"pipe_id": "A", "new_box": _rect(0, 0, 20, 10)},
            {"pipe_id": "B", "new_box": _rect(0, 10, 20, 10)},
        ],
        "allowed_area": _rect(0, 0, 100, 100),
        "forbidden_boxes": [],
        "max_sticker_width": 20,
        "max_sticker_height": 10,
    }
    body = client.post(URL, json=payload).json()
    assert body["feasible"] is True
    assert body["sticker_count"] == 2
    r1 = body["stickers"][0]["rect"]
    r2 = body["stickers"][1]["rect"]
    # 共边不视为压叠
    assert not intersects(
        (r1["x"], r1["y"], r1["width"], r1["height"]),
        (r2["x"], r2["y"], r2["width"], r2["height"]),
    )


def test_infeasible_due_to_size_limit_returns_reason():
    payload = _base_payload(max_sticker_width=50)
    body = client.post(URL, json=payload).json()
    assert body["feasible"] is False
    assert body["stickers"] is None
    assert body["sticker_count"] is None
    assert any("上限" in r for r in body["reasons"])


def test_infeasible_due_to_forbidden_box():
    payload = _base_payload(
        forbidden_boxes=[_rect(30, 10, 10, 12)],
        max_sticker_width=200,
    )
    body = client.post(URL, json=payload).json()
    assert body["feasible"] is False
    assert any("图记框" in r for r in body["reasons"])


def test_overlapping_new_boxes_rejected_with_reason():
    payload = _base_payload(
        corrections=[
            {"pipe_id": "P1", "new_box": _rect(10, 10, 40, 12)},
            {"pipe_id": "P2", "new_box": _rect(20, 10, 40, 12)},
        ]
    )
    body = client.post(URL, json=payload).json()
    assert body["feasible"] is False
    assert any("新字框" in r for r in body["reasons"])


def test_validation_errors_return_422():
    # 超过 12 个管号
    too_many = _base_payload(
        pipe_labels=[
            {"pipe_id": f"T{i}", "old_box": _rect(i, 0, 1, 1)}
            for i in range(13)
        ],
        corrections=[
            {"pipe_id": "T0", "new_box": _rect(0, 0, 1, 1)}
        ],
    )
    assert client.post(URL, json=too_many).status_code == 422

    # 更正引用不存在的管号
    bad_ref = _base_payload(
        corrections=[{"pipe_id": "PX", "new_box": _rect(0, 0, 1, 1)}]
    )
    assert client.post(URL, json=bad_ref).status_code == 422

    # 重复管号
    dup = _base_payload()
    dup["pipe_labels"][1]["pipe_id"] = "P1"
    assert client.post(URL, json=dup).status_code == 422

    # 非正尺寸
    bad_rect = _base_payload(max_sticker_width=0)
    assert client.post(URL, json=bad_rect).status_code == 422

    # 更正重复提交
    dup_corr = _base_payload()
    dup_corr["corrections"].append(
        {"pipe_id": "P1", "new_box": _rect(10, 10, 30, 12)}
    )
    assert client.post(URL, json=dup_corr).status_code == 422


def test_non_finite_values_rejected_at_model_layer():
    # 标准 JSON 无法承载 NaN/Infinity；直接在模型层验证 finite 守卫
    import pytest
    from pydantic import ValidationError

    from app.sticker_models import StickerRequest

    payload = _base_payload()
    payload["allowed_area"]["width"] = float("nan")
    with pytest.raises(ValidationError):
        StickerRequest.model_validate(payload)


def test_full_solution_invariants_via_api():
    """对返回方案做一遍全约束复核。"""
    payload = {
        "pipe_labels": [
            {"pipe_id": f"N{i}", "old_box": _rect(i * 15.0, 60.0, 12.0, 8.0)}
            for i in range(6)
        ],
        "corrections": [
            {"pipe_id": "N0", "new_box": _rect(0, 60, 12, 8)},
            {"pipe_id": "N3", "new_box": _rect(45, 60, 14, 8)},
        ],
        "allowed_area": _rect(0, 0, 300, 200),
        "forbidden_boxes": [_rect(120, 50, 10, 30)],
        "max_sticker_width": 60,
        "max_sticker_height": 30,
    }
    body = client.post(URL, json=payload).json()
    assert body["feasible"] is True, body

    old_map = {item["pipe_id"]: item["old_box"]
               for item in payload["pipe_labels"]}
    new_map = {item["pipe_id"]: item["new_box"]
               for item in payload["corrections"]}

    rects = []
    covered_pipes: set[str] = set()
    for sticker in body["stickers"]:
        r = sticker["rect"]
        rt = (r["x"], r["y"], r["width"], r["height"])
        rects.append(rt)
        assert r["width"] <= 60 and r["height"] <= 30
        assert contains((0, 0, 300, 200), rt)
        assert not intersects(rt, (120, 50, 10, 30))
        for item in sticker["reprints"]:
            pid = item["pipe_id"]
            assert pid not in covered_pipes
            covered_pipes.add(pid)
            # 完整盖住旧框
            ob = old_map[pid]
            assert contains(rt, (ob["x"], ob["y"], ob["width"], ob["height"]))
            if item["corrected"]:
                nb = new_map[pid]
                assert item["print_box"] == nb
                assert contains(
                    rt, (nb["x"], nb["y"], nb["width"], nb["height"])
                )
            else:
                assert item["print_box"] == old_map[pid]

    # 所有待改管号都被盖住
    assert set(new_map) <= covered_pipes
    for i in range(len(rects)):
        for j in range(i + 1, len(rects)):
            assert not intersects(rects[i], rects[j])
