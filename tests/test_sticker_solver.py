"""勘误贴片排料求解器单元测试。"""

from __future__ import annotations

import time

from app.sticker_solver import (
    Candidate,
    StickerPlanner,
    contains,
    intersects,
    union_bbox,
)


def _plan(old, corrections, allowed=(0, 0, 200, 300), forbidden=(),
          max_w=100, max_h=100, ids=None):
    """构造求解器并求解；corrections 为 {管号下标: 新字框}。"""
    n = len(old)
    ids = ids or [f"P{i+1}" for i in range(n)]
    planner = StickerPlanner(
        old_boxes=[tuple(b) for b in old],
        new_boxes={k: tuple(v) for k, v in corrections.items()},
        allowed=tuple(allowed),
        forbidden=[tuple(b) for b in forbidden],
        max_width=max_w,
        max_height=max_h,
        pipe_ids=ids,
    )
    return planner, planner.solve()


# --------------------------------------------------------------------------- #
# 几何原语
# --------------------------------------------------------------------------- #
def test_contains_boundary_inclusive():
    assert contains((0, 0, 10, 10), (0, 0, 10, 10))
    assert contains((0, 0, 10, 10), (2, 3, 4, 5))
    assert not contains((0, 0, 10, 10), (-1, 0, 2, 2))
    # 内框右边恰好贴外框右边，仍算包含
    assert contains((0, 0, 10, 10), (8, 8, 2, 2))


def test_intersects_positive_area_only():
    # 共边、共点不算压叠
    assert not intersects((0, 0, 10, 10), (10, 0, 5, 5))
    assert not intersects((0, 0, 10, 10), (10, 10, 5, 5))
    # 正面积相交才算
    assert intersects((0, 0, 10, 10), (9, 9, 5, 5))
    assert not intersects((0, 0, 10, 10), (20, 20, 5, 5))


def test_union_bbox():
    # 外接右边界 = max(0+10, 5+4)=10；下边界 = max(0+10, 8+6)=14
    assert union_bbox([(0, 0, 10, 10), (5, 8, 4, 6)]) == (0, 0, 10, 14)


# --------------------------------------------------------------------------- #
# 求解器
# --------------------------------------------------------------------------- #
def test_single_correction_one_sticker():
    old = [(10, 10, 30, 12)]
    new = {0: (10, 10, 34, 12)}
    _, res = _plan(old, new)
    assert res.feasible
    assert len(res.stickers) == 1
    rect, members = res.stickers[0]
    assert members == [0]
    # 贴片必须同时完整包含旧框和新框
    assert contains(rect, old[0])
    assert contains(rect, new[0])


def test_sticker_covering_neighbor_must_reprint_neighbor_in_place():
    # P1 新框加宽压到邻号 P2 的旧框：一张片连带 P2，P2 原位重印
    old = [
        (10, 10, 30, 12),   # P1
        (42, 10, 30, 12),   # P2（与 P1 新框正面积相交）
        (10, 40, 30, 12),   # P3 不受影响
    ]
    new = {0: (10, 10, 36, 12)}
    planner, res = _plan(old, new)
    assert res.feasible
    assert len(res.stickers) == 1
    rect, members = res.stickers[0]
    assert members == [0, 1]
    assert contains(rect, old[1])           # 完整盖住 P2 旧框
    assert contains(rect, new[0])
    # 旧框只能被一张片盖：P3 不出现在任何贴片
    all_members = {i for _, ms in res.stickers for i in ms}
    assert 2 not in all_members


def test_sticker_size_limit_blocks_solution():
    old = [(0, 0, 30, 10), (35, 0, 30, 10)]
    new = {0: (0, 0, 40, 10)}  # 连带 P2，最小外接宽 65
    _, res = _plan(old, new, max_w=60)
    assert not res.feasible
    assert res.stickers == []
    assert any("上限" in r for r in res.reasons)


def test_forbidden_box_blocks_solution():
    old = [(0, 0, 30, 10), (35, 0, 30, 10)]
    new = {0: (0, 0, 40, 10)}
    # 图记框正好压在 P2 旧框上，任何完整盖住 P2 的贴片都会压图记框
    _, res = _plan(
        old, new, forbidden=[(40, 2, 10, 6)], max_w=200
    )
    assert not res.feasible
    assert any("图记框" in r for r in res.reasons)


def test_stickers_may_share_edge():
    # 两个待改管号上下排列，贴片恰好共边，合法
    old = [(0, 0, 20, 10), (0, 10, 20, 10)]
    new = {0: (0, 0, 20, 10), 1: (0, 10, 20, 10)}
    _, res = _plan(old, new, max_w=20, max_h=10)
    assert res.feasible
    assert len(res.stickers) == 2
    r1, r2 = res.stickers[0][0], res.stickers[1][0]
    assert not intersects(r1, r2)  # 共边不算压叠


def test_new_boxes_overlap_is_infeasible():
    old = [(0, 0, 20, 10), (30, 0, 20, 10)]
    new = {0: (0, 0, 20, 10), 1: (15, 0, 20, 10)}  # 新框互相压叠
    _, res = _plan(old, new)
    assert not res.feasible
    assert any("新字框" in r and "压叠" in r for r in res.reasons)


def test_two_separate_corrections_minimum_two_stickers():
    # 两管相距远、无法同片（同片必超宽），最优 2 张
    old = [(0, 0, 20, 10), (80, 0, 20, 10)]
    new = {0: (0, 0, 20, 10), 1: (80, 0, 20, 10)}
    _, res = _plan(old, new, max_w=30)
    assert res.feasible
    assert len(res.stickers) == 2
    rects = [s[0] for s in res.stickers]
    assert not intersects(rects[0], rects[1])


def test_merged_sticker_preferred_when_it_fits():
    # 相邻两管都要改，合并一张即可且不超尺寸 -> 1 张
    old = [(0, 0, 20, 10), (20, 0, 20, 10)]
    new = {0: (0, 0, 20, 10), 1: (20, 0, 20, 10)}
    _, res = _plan(old, new, max_w=40, max_h=10)
    assert res.feasible
    assert len(res.stickers) == 1
    assert res.stickers[0][1] == [0, 1]


def test_partial_overlap_old_box_candidate_rejected():
    # 新框右界 30，与 P2 旧框（x=25 起）正面积相交；完整盖 P2 需外接宽 45。
    # 宽度上限 40 时无解，且候选集合里不能出现“只半盖 P2”的 P0 单管贴片。
    old = [(0, 0, 20, 10), (25, 0, 20, 10)]
    new = {0: (0, 0, 30, 10)}
    planner, res = _plan(old, new, max_w=40)
    assert not res.feasible
    cands = planner._build_candidates()
    assert all(c.mask != 0b01 for c in cands)


def test_allowed_area_violation_reports_reason():
    old = [(90, 0, 20, 10)]
    new = {0: (90, 0, 20, 10)}
    _, res = _plan(old, new, allowed=(0, 0, 100, 50))
    assert not res.feasible
    assert any("可贴范围" in r for r in res.reasons)


def test_no_correction_needs_no_sticker():
    old = [(0, 0, 10, 10), (20, 20, 10, 10)]
    _, res = _plan(old, {})
    assert res.feasible
    assert res.stickers == []


def test_candidate_closure_diagnosis_names_chain():
    # P1 新框压 P2，P2 与 P3 旧框本身贴放导致外接继续吃进 P3
    old = [
        (0, 0, 20, 10),
        (18, 0, 20, 10),
        (36, 0, 20, 10),
    ]
    new = {0: (0, 0, 22, 10)}
    planner = StickerPlanner(old, new, (0, 0, 200, 300), [], 100, 100,
                             ["P1", "P2", "P3"])
    mask, bbox = planner._closure(0)
    assert mask == 0b111
    assert bbox == (0, 0, 56, 10)


def test_twelve_pipes_runs_quickly_and_solution_is_valid():
    # 12 个管号横排、全部待改；构造可两两合并的排布，检查求解耗时与解的合法性
    old = [(i * 22.0, 0.0, 20.0, 10.0) for i in range(12)]
    new = {i: (i * 22.0, 0.0, 20.0, 10.0) for i in range(12)}
    # 最右管号 x 到 262，可贴范围需足够宽
    start = time.perf_counter()
    planner, res = _plan(
        old, new, allowed=(0, 0, 400, 300), max_w=44, max_h=10
    )
    elapsed = time.perf_counter() - start
    assert res.feasible
    assert elapsed < 5.0

    covered: set[int] = set()
    rects = []
    for rect, members in res.stickers:
        rects.append(rect)
        # 尺寸 / 范围 / 互不压叠
        assert rect[2] <= 44 and rect[3] <= 10
        assert contains((0, 0, 400, 300), rect)
        for i in members:
            assert i not in covered  # 旧框不被重复盖
            covered.add(i)
    for a in range(len(rects)):
        for b in range(a + 1, len(rects)):
            assert not intersects(rects[a], rects[b])
    assert covered == set(range(12))
    # 每片至多盖 2 个（宽 44 限制），12 管最少 6 张
    assert len(res.stickers) == 6


def test_individually_feasible_but_combination_blocked():
    # 两个待改管号各自的单管贴片都合法，但任何覆盖它们的贴片（单管或合并）
    # 都会压到同一图记框 -> 单管局部可行、整体无解。
    old = [(0, 0, 20, 10), (40, 0, 20, 10)]
    new = {0: (0, 0, 20, 10), 1: (40, 0, 20, 10)}
    # 图记框竖条贯穿两框之间并与两者都正面积相交
    forbidden = [(15, 2, 30, 6)]
    _, res = _plan(old, new, forbidden=forbidden, max_w=200)
    assert not res.feasible
    assert res.reasons  # 有可操作原因而非空


def test_candidate_generation_hit_equals_mask_invariant():
    old = [(0, 0, 10, 10), (15, 0, 10, 10), (40, 0, 10, 10)]
    new = {0: (0, 0, 12, 10)}
    planner = StickerPlanner(old, new, (0, 0, 200, 300), [], 100, 100,
                             ["P1", "P2", "P3"])
    for cand in planner._build_candidates():
        hit = 0
        for i, box in enumerate(old):
            if intersects(cand.rect, box):
                hit |= 1 << i
        assert hit == cand.mask
        assert isinstance(cand, Candidate)
