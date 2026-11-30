"""FastAPI 图例编排服务入口。"""

from __future__ import annotations

from fastapi import FastAPI

from .models import PlanRequest, PlanResponse
from .solver import (
    CODE_TO_INT,
    LINE_TYPE_CODES,
    LINE_TYPE_ZH,
    LegendSolver,
    build_diagrams,
    diagnose,
)

app = FastAPI(
    title="管网手册图例编排 API",
    version="1.0.0",
    description=(
        "在实线 / 虚线 / 点线三种线型下，为整册管线统一分配线型，"
        "并给出各图最小化的管号补标清单。\n\n"
        "规则：\n"
        "- 同一管线跨图线型一致；已印定线型照用；\n"
        "- 同图内同型的易混线对，两条管线都要补标管号；\n"
        "- 同一管号在一张图只占一个标注名额；\n"
        "- 各图不得超标注名额，全册补标总数最少。"
    ),
)


@app.get("/health", tags=["系统"])
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post(
    "/api/legend/arrange",
    response_model=PlanResponse,
    tags=["图例编排"],
    summary="编排全册线型并生成各图补标清单",
)
def arrange(req: PlanRequest) -> PlanResponse:
    n = len(req.pipes)
    pipe_index = {pid: i for i, pid in enumerate(req.pipes)}

    fixed: dict[int, int] = {
        pipe_index[item.pipe_id]: CODE_TO_INT[item.line_type.value]
        for item in req.fixed_line_types
    }

    raw_diagrams = [d.model_dump() for d in req.diagrams]
    diagrams = build_diagrams(n, pipe_index, raw_diagrams)

    legend = {code: LINE_TYPE_ZH[color] for color, code in LINE_TYPE_CODES.items()}

    solver = LegendSolver(n, fixed, diagrams)
    solved = solver.solve()

    if solved is None:
        reasons, diagnostics = diagnose(diagrams, fixed, req.pipes)
        return PlanResponse(
            feasible=False,
            legend=legend,
            reasons=reasons,
            diagnostics=diagnostics,
        )

    assignment, label_sets = solved

    line_types = {
        pid: LINE_TYPE_CODES[assignment[i]]
        for i, pid in enumerate(req.pipes)
    }
    line_types_zh = {
        pid: LINE_TYPE_ZH[assignment[i]]
        for i, pid in enumerate(req.pipes)
    }

    diagram_plans = []
    total = 0
    for d, dia in enumerate(diagrams):
        mono = [
            [req.pipes[a], req.pipes[b]]
            for a, b in dia.edges
            if assignment[a] == assignment[b]
        ]
        labels = sorted(label_sets[d], key=lambda i: req.pipes[i])
        label_ids = [req.pipes[i] for i in labels]
        assert len(label_ids) <= dia.capacity, "求解结果超额，逻辑错误"
        total += len(label_ids)
        diagram_plans.append(
            {
                "diagram_id": dia.diagram_id,
                "label_capacity": dia.capacity,
                "monochromatic_pairs": mono,
                "label_pipe_ids": label_ids,
                "used_labels": len(label_ids),
                "remaining_capacity": dia.capacity - len(label_ids),
            }
        )

    assert total == sum(p["used_labels"] for p in diagram_plans)
    return PlanResponse(
        feasible=True,
        total_labels=total,
        line_types=line_types,
        line_types_zh=line_types_zh,
        legend=legend,
        diagrams=diagram_plans,
    )
