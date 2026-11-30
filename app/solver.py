"""图例编排求解器。

业务规则
--------
1. 全册只有三种线型：实线 / 虚线 / 点线。
2. 同一条管线跨所有图必须使用同一种线型；已印定（fixed）的线型照用。
3. 每张图给出若干“易混线对”。若某对线最终线型相同（同型），
   则本图必须给这两条管线都补标管号。
4. 同一管号在一张图内只占一个标注名额（去重）。
5. 每张图的补标数不得超过该图剩余标注名额。
6. 在全部可行方案中，全册补标管号总数最少。

实现上是一个带剪枝的回溯搜索（管线最多 12 条，3^12 可接受），
搜索过程中增量维护每张图当前的同型边与必标管号集合。
"""

from __future__ import annotations

from dataclasses import dataclass

# 线型内部用 0/1/2 表示，取值顺序即无约束时的优先顺序（确定性输出）。
SOLID, DASHED, DOTTED = 0, 1, 2
LINE_TYPES: tuple[int, ...] = (SOLID, DASHED, DOTTED)
LINE_TYPE_CODES: dict[int, str] = {
    SOLID: "solid",
    DASHED: "dashed",
    DOTTED: "dotted",
}
LINE_TYPE_ZH: dict[int, str] = {
    SOLID: "实线",
    DASHED: "虚线",
    DOTTED: "点线",
}
CODE_TO_INT: dict[str, int] = {v: k for k, v in LINE_TYPE_CODES.items()}


@dataclass(frozen=True)
class DiagramData:
    """一张图的求解期结构（管线全部用全局下标表示）。"""

    diagram_id: str
    edges: tuple[tuple[int, int], ...]
    adj: tuple[frozenset[int], ...]  # 长度 = 管线总数
    members: frozenset[int]
    capacity: int


# --------------------------------------------------------------------------- #
# 数据构建
# --------------------------------------------------------------------------- #
def build_diagrams(
    n: int,
    pipe_index: dict[str, int],
    raw_diagrams: list[dict],
) -> list[DiagramData]:
    """把 API 层的原始图数据转成下标结构，并做结构校验。"""
    result: list[DiagramData] = []
    for raw in raw_diagrams:
        adj_sets: list[set[int]] = [set() for _ in range(n)]
        edge_set: set[tuple[int, int]] = set()
        members: set[int] = set()
        for pair in raw["confused_pairs"]:
            a = pipe_index[pair["pipe_a"]]
            b = pipe_index[pair["pipe_b"]]
            if a == b:
                raise ValueError(
                    f"图 {raw['diagram_id']} 存在自环线对：{pair['pipe_a']} 与自身"
                )
            lo, hi = (a, b) if a < b else (b, a)
            if (lo, hi) in edge_set:
                raise ValueError(
                    f"图 {raw['diagram_id']} 中线对 "
                    f"{pair['pipe_a']}/{pair['pipe_b']} 重复提交"
                )
            edge_set.add((lo, hi))
            adj_sets[lo].add(hi)
            adj_sets[hi].add(lo)
            members.add(lo)
            members.add(hi)
        result.append(
            DiagramData(
                diagram_id=raw["diagram_id"],
                edges=tuple(sorted(edge_set)),
                adj=tuple(frozenset(s) for s in adj_sets),
                members=frozenset(members),
                capacity=raw["label_capacity"],
            )
        )
    return result


# --------------------------------------------------------------------------- #
# 单图局部最小补标（不可行诊断用）：忽略其他图，仅尊重本图涉及的已印定线型
# --------------------------------------------------------------------------- #
@dataclass
class LocalResult:
    minimum_labels: int
    cap_feasible: bool
    mono_edges: tuple[tuple[int, int], ...]
    assignment: dict[int, int]


def local_minimum(dia: DiagramData, fixed: dict[int, int]) -> LocalResult:
    """求一张图在自身约束下最少需要几个管号标注。"""
    members = sorted(dia.members)
    assignment: dict[int, int] = dict(fixed)
    free = [i for i in members if i not in fixed]

    labels: set[int] = set()
    best_labels: set[int] | None = None
    best_mono: tuple[tuple[int, int], ...] = ()

    def labels_for_edges() -> tuple[set[int], list[tuple[int, int]]]:
        lab: set[int] = set()
        mono: list[tuple[int, int]] = []
        for a, b in dia.edges:
            if assignment.get(a) == assignment.get(b):
                mono.append((a, b))
                lab.add(a)
                lab.add(b)
        return lab, mono

    def dfs(k: int) -> None:
        nonlocal best_labels, best_mono
        if best_labels is not None and len(labels) >= len(best_labels):
            return
        if k == len(free):
            lab, mono = labels_for_edges()
            if best_labels is None or len(lab) < len(best_labels):
                best_labels = lab
                best_mono = tuple(mono)
            return
        i = free[k]
        for color in LINE_TYPES:
            assignment[i] = color
            dfs(k + 1)
            del assignment[i]

    dfs(0)
    assert best_labels is not None  # 至少存在一个完整赋值
    cap_feasible = len(best_labels) <= dia.capacity
    return LocalResult(
        minimum_labels=len(best_labels),
        cap_feasible=cap_feasible,
        mono_edges=best_mono,
        assignment=dict(assignment),
    )


# --------------------------------------------------------------------------- #
# 全册回溯求解
# --------------------------------------------------------------------------- #
class LegendSolver:
    def __init__(
        self,
        n: int,
        fixed: dict[int, int],
        diagrams: list[DiagramData],
    ) -> None:
        self.n = n
        self.m = len(diagrams)
        self.diagrams = diagrams
        # 已印定线型直接预置；自由变量在搜索中赋值。
        self.assignment: list[int] = [-1] * n
        for idx, color in fixed.items():
            self.assignment[idx] = color
        self.fixed = dict(fixed)

        # 增量状态：每张图当前的必标管号集合，以及全册补标总数。
        self.labels: list[set[int]] = [set() for _ in range(self.m)]
        self.total_labels = 0

        self.best: int | None = None
        self.best_assignment: list[int] | None = None
        self.best_labels: list[set[int]] | None = None

        incident = [0] * n
        for dia in diagrams:
            for a, b in dia.edges:
                incident[a] += 1
                incident[b] += 1
        # 固定变量不参与分支；自由变量按跨图易混边数降序，约束强的先赋值。
        self.order: list[int] = sorted(
            (i for i in range(n) if i not in fixed),
            key=lambda i: (-incident[i], i),
        )

    # ---------------- 增量赋值 / 撤销 ---------------- #
    def _apply(self, i: int, color: int) -> list[tuple[int, list[int]]]:
        """把管线 i 赋为 color，返回撤销凭证。仅在 i 原为未赋值时调用。

        labels 是集合：一条管号哪怕因多条同型边被要求标注，也只占一个名额，
        因此凭证按“本次实际新增的管号”记账，而不是按同型边数记账。
        """
        tokens: list[tuple[int, list[int]]] = []
        for d, dia in enumerate(self.diagrams):
            if i not in dia.members:
                continue
            added: list[int] = []
            for j in dia.adj[i]:
                if self.assignment[j] == color:
                    # i 与已赋同色的 j 构成同型边，两端都需标注。
                    if i not in self.labels[d] and i not in added:
                        added.append(i)
                    if j not in self.labels[d] and j not in added:
                        added.append(j)
            for p in added:
                self.labels[d].add(p)
            self.total_labels += len(added)
            tokens.append((d, added))
        return tokens

    def _undo(self, tokens: list[tuple[int, list[int]]]) -> None:
        for d, added in tokens:
            for p in added:
                self.labels[d].discard(p)
            self.total_labels -= len(added)

    def _over_capacity(self) -> bool:
        return any(
            len(self.labels[d]) > dia.capacity
            for d, dia in enumerate(self.diagrams)
        )

    def _initialize_fixed_edges(self) -> None:
        """固定变量不经过 _apply，需预先统计“两端都已印定”的同型边。"""
        for d, dia in enumerate(self.diagrams):
            for a, b in dia.edges:
                ca = self.assignment[a]
                cb = self.assignment[b]
                if ca != -1 and ca == cb:
                    self.labels[d].add(a)
                    self.labels[d].add(b)
        self.total_labels = sum(len(s) for s in self.labels)

    # ---------------- 贪心初解，尽快给出上界 ---------------- #
    def _greedy_seed(self) -> None:
        history: list[tuple[int, list[tuple[int, list[int]]]]] = []
        for i in self.order:
            best_color: int | None = None
            best_total = None
            # 试算每种颜色：apply -> 检查 -> 干净撤销
            for color in LINE_TYPES:
                tokens = self._apply(i, color)
                self.assignment[i] = color
                if not self._over_capacity():
                    if best_total is None or self.total_labels < best_total:
                        best_total = self.total_labels
                        best_color = color
                # 注意：先撤销赋值再 _undo，否则邻边匹配会漏掉
                self.assignment[i] = -1
                self._undo(tokens)
            if best_color is None:
                # 贪心走进死胡同，撤销已做赋值，交给完整回溯。
                for _, tokens in reversed(history):
                    self._undo(tokens)
                for i2, _ in history:
                    self.assignment[i2] = -1
                return
            # 用选中的颜色重新 apply，拿到与当前状态一致的撤销凭证
            tokens = self._apply(i, best_color)
            self.assignment[i] = best_color
            history.append((i, tokens))
        if not self._over_capacity():
            self.best = self.total_labels
            self.best_assignment = self.assignment.copy()
            self.best_labels = [s.copy() for s in self.labels]
        # 撤销贪心状态，保持求解入口状态干净。
        for _, tokens in reversed(history):
            self._undo(tokens)
        for i2, _ in history:
            self.assignment[i2] = -1

    # ---------------- 回溯 ---------------- #
    def _dfs(self, k: int) -> None:
        if self.best == 0:
            return  # 理论下界，立即收工
        if self.best is not None and self.total_labels >= self.best:
            return
        if self._over_capacity():
            return
        if k == len(self.order):
            self.best = self.total_labels
            self.best_assignment = self.assignment.copy()
            self.best_labels = [s.copy() for s in self.labels]
            return
        i = self.order[k]
        for color in LINE_TYPES:
            tokens = self._apply(i, color)
            self.assignment[i] = color
            self._dfs(k + 1)
            self.assignment[i] = -1
            self._undo(tokens)

    def solve(self) -> tuple[list[int], list[set[int]]] | None:
        self._initialize_fixed_edges()
        self._greedy_seed()
        self._dfs(0)
        if self.best_assignment is None:
            return None
        return self.best_assignment, self.best_labels  # type: ignore[return-value]


# --------------------------------------------------------------------------- #
# 不可行诊断
# --------------------------------------------------------------------------- #
def diagnose(
    diagrams: list[DiagramData],
    fixed: dict[int, int],
    pipe_ids: list[str],
) -> tuple[list[str], list[dict]]:
    """排不成时给出可操作的原因。"""
    reasons: list[str] = []
    diagnostics: list[dict] = []
    all_locally_feasible = True

    for dia in diagrams:
        local = local_minimum(dia, fixed)
        forced_pairs = [
            (a, b)
            for a, b in dia.edges
            if fixed.get(a) is not None and fixed.get(a) == fixed.get(b)
        ]
        diagnostics.append(
            {
                "diagram_id": dia.diagram_id,
                "label_capacity": dia.capacity,
                "minimum_required_labels": local.minimum_labels,
                "over_capacity": not local.cap_feasible,
                "forced_monochromatic_pairs": [
                    [pipe_ids[a], pipe_ids[b]] for a, b in forced_pairs
                ],
            }
        )
        if not local.cap_feasible:
            all_locally_feasible = False
            pair_text = (
                "；其中已印定同型的线对 "
                + "、".join(
                    f"{pipe_ids[a]}↔{pipe_ids[b]}" for a, b in forced_pairs
                )
                if forced_pairs
                else ""
            )
            reasons.append(
                f"图「{dia.diagram_id}」在现有线型约束下最少需要 "
                f"{local.minimum_labels} 个管号标注，而标注名额只有 "
                f"{dia.capacity} 个{pair_text}。"
            )

    if all_locally_feasible:
        # 各图单独都能排下，冲突只能来自跨图统一线型约束。
        shared: dict[str, set[str]] = {}
        for d1, dia1 in enumerate(diagrams):
            for d2 in range(d1 + 1, len(diagrams)):
                if dia1.members & diagrams[d2].members:
                    shared.setdefault(dia1.diagram_id, set()).add(
                        diagrams[d2].diagram_id
                    )
                    shared.setdefault(diagrams[d2].diagram_id, set()).add(
                        dia1.diagram_id
                    )
        share_text = "；".join(
            f"图「{k}」与图「{'、'.join(sorted(v))}」共用管线"
            for k, v in sorted(shared.items())
        )
        reasons.append(
            "每张图单独排布都不超额，但同一管线跨图必须保持同一线型，"
            "全册统一分配后不存在满足所有图标注名额的方案。"
            + (f"跨图共用关系：{share_text}。" if share_text else "")
        )
    return reasons, diagnostics
