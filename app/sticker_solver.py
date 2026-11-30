"""单页勘误贴片排料求解器。

业务规则
--------
1. 一页最多 12 个管号；每个管号有一个实印（旧）字框，待改管号另外给新字框。
2. 贴片是边与页边平行的矩形：
   - 必须完整落在「可贴矩形」内，宽 / 高不得超过上限；
   - 与图记框、其他贴片之间不得有正面积压叠（共边、点接触允许）；
   - 只要压到任何旧字框（正面积相交），就必须完整盖住该字框，
     并在本片按该管号的正确字框重印：待改管号用新字框，未改管号用原字框。
3. 每个待改管号的旧字框必须被某张贴片完整盖住并在该片重印；
   未改管号只有被贴片带盖时才需要原位重印。
4. 更正后各管号的正确字框（新字框）两两不得压叠。
5. 在全部可行方案中贴片张数最少；排不出给出原因。

关键观察（候选贴片有限化）
--------------------------
一组管号 S 共用一张贴片时，贴片必须包含 S 内全部旧字框与新字框的最小外接矩形
R(S)。只要 R(S) 本身合法，取它就不会比任何更大的贴片差——它压到的旧字框集合
最小。R(S) 合法当且仅当：

  a) R(S) 完整落在可贴矩形内，且宽、高不超过上限；
  b) R(S) 不与任何图记框正面积相交；
  c) R(S) 压到的旧字框集合恰好是 S。多压到的管号也必须完整盖住，
     那种情况对应更大的子集，由其自身的候选覆盖。

n <= 12，非空子集至多 2^12 - 1 = 4095 个，枚举全部子集即可得到所有候选贴片，
再用迭代加深 DFS（配合贪心上界剪枝）求覆盖全部待改管号的最少不互压组合。
"""

from __future__ import annotations

from dataclasses import dataclass

# 页内矩形统一用 (x, y, width, height) 表示，坐标原点在可贴区域左上角方向，
# x 向右、y 向下；所有边与页边平行。
Rect = tuple[float, float, float, float]


# --------------------------------------------------------------------------- #
# 几何原语：压叠一律按“正面积相交”判定，共边 / 共点不算压叠
# --------------------------------------------------------------------------- #
def contains(outer: Rect, inner: Rect) -> bool:
    """outer 是否完整包含 inner（边界重合算包含，允许共边）。"""
    ox, oy, ow, oh = outer
    ix, iy, iw, ih = inner
    return (
        ix >= ox
        and iy >= oy
        and ix + iw <= ox + ow
        and iy + ih <= oy + oh
    )


def intersects(a: Rect, b: Rect) -> bool:
    """两个矩形是否有正面积相交；仅共边 / 共点返回 False。"""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return (
        ax < bx + bw
        and bx < ax + aw
        and ay < by + bh
        and by < ay + ah
    )


def union_bbox(rects: list[Rect]) -> Rect:
    """若干矩形的最小外接矩形。"""
    x1 = min(r[0] for r in rects)
    y1 = min(r[1] for r in rects)
    x2 = max(r[0] + r[2] for r in rects)
    y2 = max(r[1] + r[3] for r in rects)
    return (x1, y1, x2 - x1, y2 - y1)


@dataclass(frozen=True)
class Candidate:
    """一张候选贴片：盖住 mask 中的全部管号，取其最小外接矩形。"""

    mask: int
    rect: Rect


@dataclass
class SolveResult:
    feasible: bool
    # 每张贴片 = (贴片矩形, 该片重印管号的下标列表)
    stickers: list[tuple[Rect, list[int]]]
    reasons: list[str]


class StickerPlanner:
    """单页贴片排料求解器，管号全部用 0..n-1 的下标表示。"""

    def __init__(
        self,
        old_boxes: list[Rect],
        new_boxes: dict[int, Rect],
        allowed: Rect,
        forbidden: list[Rect],
        max_width: float,
        max_height: float,
        pipe_ids: list[str],
    ) -> None:
        self.n = len(old_boxes)
        self.old_boxes = old_boxes
        self.new_boxes = dict(new_boxes)
        self.allowed = allowed
        self.forbidden = forbidden
        self.max_width = max_width
        self.max_height = max_height
        self.pipe_ids = pipe_ids
        self.corrected_mask = sum(1 << i for i in new_boxes)
        self._all_candidates: list[Candidate] = []

    # ---------------- 候选生成 ---------------- #
    def _rect_is_legal(self, rect: Rect) -> bool:
        """贴片自身硬约束：可贴范围、尺寸上限、避让全部图记框。"""
        if not contains(self.allowed, rect):
            return False
        if rect[2] > self.max_width or rect[3] > self.max_height:
            return False
        return not any(intersects(rect, f) for f in self.forbidden)

    def _build_candidates(self) -> list[Candidate]:
        """枚举全部非空子集，保留满足规则 a/b/c 的候选贴片。"""
        candidates: list[Candidate] = []
        full = (1 << self.n) - 1
        mask = 1
        while mask <= full:
            # 不含任何待改管号的子集没有存在意义
            if mask & self.corrected_mask:
                rects: list[Rect] = []
                for i in range(self.n):
                    if mask & (1 << i):
                        rects.append(self.old_boxes[i])
                        if i in self.new_boxes:
                            rects.append(self.new_boxes[i])
                bbox = union_bbox(rects)
                if self._rect_is_legal(bbox):
                    hit = 0
                    for i, old in enumerate(self.old_boxes):
                        if intersects(bbox, old):
                            hit |= 1 << i
                    # 压到的旧字框必须全部在本组内并被完整盖住
                    if hit == mask:
                        candidates.append(Candidate(mask=mask, rect=bbox))
            mask += 1
        return candidates

    # ---------------- 迭代加深搜索 ---------------- #
    def _greedy_lower_bound(self, covered: int, candidates: list[Candidate]) -> int:
        """剩余待盖管号的贪心贴片数下界（每次贪覆盖最多剩余管号的候选）。"""
        remaining = self.corrected_mask & ~covered
        count = 0
        while remaining:
            best_gain = 0
            best_mask = 0
            for cand in candidates:
                gain = (cand.mask & remaining).bit_count()
                if gain > best_gain:
                    best_gain = gain
                    best_mask = cand.mask
            if best_gain == 0:
                # 有管号没有任何候选能盖：下界给一个必然超限的大数
                return self.n + 1
            remaining &= ~best_mask
            count += 1
        return count

    def _search(
        self,
        covered: int,
        placed: list[Candidate],
        slots_left: int,
        anchors: list[list[Candidate]],
    ) -> list[Candidate] | None:
        """在还能放 slots_left 张贴片的预算下，求覆盖全部待改管号的组合。"""
        remaining = self.corrected_mask & ~covered
        if not remaining:
            return placed
        if slots_left == 0:
            return None
        if self._greedy_lower_bound(covered, self._all_candidates) > slots_left:
            return None

        # 固定从编号最小的未盖待改管号分支，消除组间排列冗余
        first = (remaining & -remaining).bit_length() - 1
        for cand in anchors[first]:
            if cand.mask & covered:
                # 已盖管号不能再被另一张贴片带盖（旧字框只能被完整盖一次）
                continue
            if any(intersects(cand.rect, p.rect) for p in placed):
                continue
            result = self._search(
                covered | cand.mask,
                placed + [cand],
                slots_left - 1,
                anchors,
            )
            if result is not None:
                return result
        return None

    def solve(self) -> SolveResult:
        # 没有待改管号：不需要任何贴片
        if not self.new_boxes:
            return SolveResult(True, [], [])

        # 前置校验：新字框两两不得正面积压叠
        new_items = sorted(self.new_boxes.items())
        for a in range(len(new_items)):
            i, box_i = new_items[a]
            for b in range(a + 1, len(new_items)):
                j, box_j = new_items[b]
                if intersects(box_i, box_j):
                    return SolveResult(
                        feasible=False,
                        stickers=[],
                        reasons=[
                            f"管号 {self.pipe_ids[i]} 与 {self.pipe_ids[j]} 的新字框"
                            "互相压叠，更正后各管号字框不得压叠，无法制贴。"
                        ],
                    )

        candidates = self._build_candidates()
        self._all_candidates = candidates

        # 每个待改管号的分支候选（含该管号者），按覆盖管号数升序：
        # 优先试最小外接贴片（少连带未改管号），更大的闭包组作为退路。
        anchors: list[list[Candidate]] = [[] for _ in range(self.n)]
        for cand in sorted(
            candidates, key=lambda c: (c.mask.bit_count(), c.mask)
        ):
            bit = cand.mask
            while bit:
                low = bit & -bit
                anchors[low.bit_length() - 1].append(cand)
                bit -= low

        # 单管连候选都不存在的硬性不可行，优先给出可操作原因
        reasons = self._explain(candidates)
        if any(
            not any(c.mask & (1 << i) for c in candidates)
            for i in self.new_boxes
        ):
            return SolveResult(False, [], reasons)

        # 迭代加深：从 1 张试到待改管号数（每片至少盖一个待改管号）
        upper = self.corrected_mask.bit_count()
        for slots in range(1, upper + 1):
            found = self._search(0, [], slots, anchors)
            if found is not None:
                stickers = [
                    (
                        cand.rect,
                        sorted(
                            i
                            for i in range(self.n)
                            if cand.mask & (1 << i)
                        ),
                    )
                    for cand in found
                ]
                return SolveResult(True, stickers, [])

        if not reasons:
            reasons.append(
                "在贴片宽高上限、可贴范围与图记框避让约束下，"
                "不存在互不压叠且能完整盖住全部待改旧字框的贴片组合。"
            )
        return SolveResult(False, [], reasons)

    # ---------------- 不可行原因诊断 ---------------- #
    def _closure(self, start: int) -> tuple[int, Rect]:
        """从单管出发反复并入“外接矩形新压到的旧字框”，得到闭包组。"""
        mask = 1 << start
        while True:
            rects: list[Rect] = []
            for i in range(self.n):
                if mask & (1 << i):
                    rects.append(self.old_boxes[i])
                    if i in self.new_boxes:
                        rects.append(self.new_boxes[i])
            bbox = union_bbox(rects)
            hit = 0
            for i, old in enumerate(self.old_boxes):
                if intersects(bbox, old):
                    hit |= 1 << i
            if hit == mask:
                return mask, bbox
            mask = hit

    def _explain(self, candidates: list[Candidate]) -> list[str]:
        """针对每个无候选可盖的待改管号，定位最具体的几何瓶颈。"""
        reasons: list[str] = []
        for i in self.new_boxes:
            if any(c.mask & (1 << i) for c in candidates):
                continue
            mask, bbox = self._closure(i)
            members = [
                self.pipe_ids[j]
                for j in range(self.n)
                if mask & (1 << j)
            ]
            pid = self.pipe_ids[i]
            if not contains(self.allowed, bbox):
                reasons.append(
                    f"管号 {pid} 的贴片必须连带盖住 {('、'.join(members))}，"
                    "其最小外接矩形超出可贴范围，无法制贴。"
                )
            elif bbox[2] > self.max_width or bbox[3] > self.max_height:
                reasons.append(
                    f"管号 {pid} 的贴片必须连带盖住 {('、'.join(members))}，"
                    f"最小外接矩形尺寸 {bbox[2]:g}×{bbox[3]:g} 超过贴片上限 "
                    f"{self.max_width:g}×{self.max_height:g}，无法制贴。"
                )
            else:
                hit_forbidden = [
                    f for f in self.forbidden if intersects(bbox, f)
                ]
                if hit_forbidden:
                    reasons.append(
                        f"管号 {pid} 的贴片必须连带盖住 {('、'.join(members))}，"
                        "其最小外接矩形压到不能盖住的图记框，无法制贴。"
                    )
                else:
                    reasons.append(
                        f"管号 {pid} 的贴片必须连带盖住 {('、'.join(members))}，"
                        "但连带管号无法被同一贴片完整覆盖，无法制贴。"
                    )
        # 去重保序
        seen: set[str] = set()
        unique: list[str] = []
        for r in reasons:
            if r not in seen:
                seen.add(r)
                unique.append(r)
        return unique
