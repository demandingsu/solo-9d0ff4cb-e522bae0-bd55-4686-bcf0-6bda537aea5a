"""求解器单元测试。"""

from __future__ import annotations

from app.solver import (
    DASHED,
    DOTTED,
    SOLID,
    LegendSolver,
    build_diagrams,
    local_minimum,
)


def _build(n_pipes, fixed_map, raw_diagrams):
    pipe_index = {f"P{i+1}": i for i in range(n_pipes)}
    fixed = {pipe_index[k]: v for k, v in fixed_map.items()}
    diagrams = build_diagrams(n_pipes, pipe_index, raw_diagrams)
    return fixed, diagrams


def test_three_colorable_needs_zero_labels():
    # 4 条管线一条链，3 色足够 -> 0 标注
    fixed, diagrams = _build(
        4,
        {},
        [
            {
                "diagram_id": "A",
                "label_capacity": 0,
                "confused_pairs": [
                    {"pipe_a": "P1", "pipe_b": "P2"},
                    {"pipe_a": "P2", "pipe_b": "P3"},
                    {"pipe_a": "P3", "pipe_b": "P4"},
                ],
            }
        ],
    )
    assignment, labels = LegendSolver(4, fixed, diagrams).solve()
    assert labels[0] == set()
    for a, b in ((0, 1), (1, 2), (2, 3)):
        assert assignment[a] != assignment[b]


def test_k4_needs_exactly_two_labels_and_respects_dedup():
    # K4：3 色染 4 点必有一条同型边 -> 2 个管号（去重），不是 4 个
    pairs = [
        (i, j) for i in range(1, 5) for j in range(i + 1, 5)
    ]
    fixed, diagrams = _build(
        4,
        {},
        [
            {
                "diagram_id": "K4",
                "label_capacity": 2,
                "confused_pairs": [
                    {"pipe_a": f"P{i}", "pipe_b": f"P{j}"} for i, j in pairs
                ],
            }
        ],
    )
    result = LegendSolver(4, fixed, diagrams).solve()
    assert result is not None
    _, labels = result
    assert len(labels[0]) == 2


def test_fixed_line_types_are_respected():
    fixed, diagrams = _build(
        3,
        {"P1": DASHED, "P2": DASHED, "P3": DOTTED},
        [
            {
                "diagram_id": "A",
                "label_capacity": 2,
                "confused_pairs": [
                    {"pipe_a": "P1", "pipe_b": "P2"},
                    {"pipe_a": "P2", "pipe_b": "P3"},
                ],
            }
        ],
    )
    assignment, labels = LegendSolver(3, fixed, diagrams).solve()
    assert assignment[0] == DASHED
    assert assignment[1] == DASHED
    assert assignment[2] == DOTTED
    # P1/P2 已印定同型，必须标两个；P2/P3 不同型
    assert labels[0] == {0, 1}


def test_cross_diagram_same_pipe_same_color():
    fixed, diagrams = _build(
        4,
        {"P1": SOLID},
        [
            {
                "diagram_id": "A",
                "label_capacity": 1,
                "confused_pairs": [
                    {"pipe_a": "P1", "pipe_b": "P2"},
                    {"pipe_a": "P2", "pipe_b": "P3"},
                ],
            },
            {
                "diagram_id": "B",
                "label_capacity": 1,
                "confused_pairs": [
                    {"pipe_a": "P2", "pipe_b": "P4"},
                    {"pipe_a": "P3", "pipe_b": "P4"},
                ],
            },
        ],
    )
    result = LegendSolver(4, fixed, diagrams).solve()
    assert result is not None
    assignment, labels = result
    # 每图的同型边两端颜色确实相同（全局赋值天然一致）
    for dia, label_set in zip(diagrams, labels):
        for a, b in dia.edges:
            if assignment[a] == assignment[b]:
                assert {a, b} <= label_set
        assert len(label_set) <= dia.capacity
    # P1 固定实线，其他管线不得与固定值冲突
    assert assignment[0] == SOLID


def test_global_conflict_each_diagram_locally_feasible():
    # P1/P2/P3 固定三色；P4 在三张图分别需要避开一种颜色，
    # 每张图单独都能 0 标注，合起来没有任何颜色可用。
    fixed, diagrams = _build(
        4,
        {"P1": SOLID, "P2": DASHED, "P3": DOTTED},
        [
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
    )
    assert LegendSolver(4, fixed, diagrams).solve() is None
    # 各图局部诊断都应是“0 个即可、不超额”
    for dia in diagrams:
        local = local_minimum(dia, fixed)
        assert local.minimum_labels == 0
        assert local.cap_feasible


def test_capacity_too_small_returns_none():
    pairs = [(i, j) for i in range(1, 5) for j in range(i + 1, 5)]
    fixed, diagrams = _build(
        4,
        {},
        [
            {
                "diagram_id": "K4",
                "label_capacity": 1,
                "confused_pairs": [
                    {"pipe_a": f"P{i}", "pipe_b": f"P{j}"} for i, j in pairs
                ],
            }
        ],
    )
    assert LegendSolver(4, fixed, diagrams).solve() is None
    local = local_minimum(diagrams[0], fixed)
    assert local.minimum_labels == 2


def test_twelve_pipes_dense_runs_quickly():
    import time

    pairs = [(i, j) for i in range(1, 13) for j in range(i + 1, 13)]
    fixed, diagrams = _build(
        12,
        {},
        [
            {
                "diagram_id": "K12",
                "label_capacity": 12,
                "confused_pairs": [
                    {"pipe_a": f"P{i}", "pipe_b": f"P{j}"} for i, j in pairs
                ],
            }
        ],
    )
    start = time.perf_counter()
    result = LegendSolver(12, fixed, diagrams).solve()
    elapsed = time.perf_counter() - start
    assert result is not None
    assignment, labels = result
    # K12 用 3 色：单元素颜色类内没有同型边、不产生标注，其余点全标。
    # 最小化标注 = 最大化“单色孤立点”，最多 2 个（两类各 1 个），故最小 10。
    assert len(labels[0]) == 10
    assert len(set(assignment)) == 3
    assert elapsed < 5.0
