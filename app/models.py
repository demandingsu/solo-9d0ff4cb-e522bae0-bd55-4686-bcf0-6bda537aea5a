"""API 请求 / 响应模型与输入校验。"""

from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, model_validator

MAX_PIPES = 12
MAX_DIAGRAMS = 100  # 软上限，防止滥用；业务上没有硬性要求。


class LineType(str, Enum):
    solid = "solid"
    dashed = "dashed"
    dotted = "dotted"


class FixedLineType(BaseModel):
    pipe_id: str = Field(..., min_length=1, description="管线编号")
    line_type: LineType = Field(..., description="已印定的线型，必须照用")


class ConfusedPair(BaseModel):
    pipe_a: str = Field(..., min_length=1, description="易混管线 A 的管号")
    pipe_b: str = Field(..., min_length=1, description="易混管线 B 的管号")


class DiagramInput(BaseModel):
    diagram_id: str = Field(..., min_length=1, description="图纸编号")
    label_capacity: int = Field(
        ..., ge=0, description="本图剩余可补标的管号名额（同管号只占一个）"
    )
    confused_pairs: list[ConfusedPair] = Field(
        default_factory=list, description="本图易混线对"
    )


class PlanRequest(BaseModel):
    pipes: list[str] = Field(
        ...,
        min_length=1,
        max_length=MAX_PIPES,
        description=f"全册管线编号，最多 {MAX_PIPES} 条",
    )
    fixed_line_types: list[FixedLineType] = Field(
        default_factory=list, description="已印定线型，求解时不得改动"
    )
    diagrams: list[DiagramInput] = Field(
        ..., min_length=1, max_length=MAX_DIAGRAMS, description="各图信息"
    )

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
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
                            "label_capacity": 2,
                            "confused_pairs": [
                                {"pipe_a": "P1", "pipe_b": "P4"},
                                {"pipe_a": "P3", "pipe_b": "P4"},
                            ],
                        },
                    ],
                }
            ]
        }
    }

    @model_validator(mode="after")
    def _validate(self) -> "PlanRequest":
        # 管线编号唯一
        if len(set(self.pipes)) != len(self.pipes):
            raise ValueError("pipes 中存在重复管线编号")
        pipe_set = set(self.pipes)

        # 已印定线型：引用合法、不重复
        seen_fixed: set[str] = set()
        for item in self.fixed_line_types:
            if item.pipe_id not in pipe_set:
                raise ValueError(
                    f"fixed_line_types 引用了不存在的管线：{item.pipe_id}"
                )
            if item.pipe_id in seen_fixed:
                raise ValueError(
                    f"管线 {item.pipe_id} 的已印定线型重复提交"
                )
            seen_fixed.add(item.pipe_id)

        # 图编号唯一
        diagram_ids = [d.diagram_id for d in self.diagrams]
        if len(set(diagram_ids)) != len(diagram_ids):
            raise ValueError("diagrams 中存在重复的 diagram_id")

        # 线对引用必须落在全册管线内
        for dia in self.diagrams:
            for pair in dia.confused_pairs:
                if pair.pipe_a not in pipe_set:
                    raise ValueError(
                        f"图 {dia.diagram_id} 的线对引用了不存在的管线："
                        f"{pair.pipe_a}"
                    )
                if pair.pipe_b not in pipe_set:
                    raise ValueError(
                        f"图 {dia.diagram_id} 的线对引用了不存在的管线："
                        f"{pair.pipe_b}"
                    )
                if pair.pipe_a == pair.pipe_b:
                    raise ValueError(
                        f"图 {dia.diagram_id} 的线对不能是同一条管线："
                        f"{pair.pipe_a}"
                    )
        return self


# --------------------------------------------------------------------------- #
# 响应
# --------------------------------------------------------------------------- #
class DiagramDiagnostic(BaseModel):
    diagram_id: str
    label_capacity: int
    minimum_required_labels: int
    over_capacity: bool
    forced_monochromatic_pairs: list[list[str]]


class DiagramPlan(BaseModel):
    diagram_id: str = Field(..., description="图纸编号")
    label_capacity: int = Field(..., description="本图标注名额")
    monochromatic_pairs: list[list[str]] = Field(
        ..., description="本图最终同型、需靠管号区分的易混线对"
    )
    label_pipe_ids: list[str] = Field(
        ..., description="本图需要补标管号的管线（去重后，不超名额）"
    )
    used_labels: int = Field(..., description="实际占用标注名额")
    remaining_capacity: int = Field(..., description="剩余标注名额")


class PlanResponse(BaseModel):
    feasible: bool = Field(..., description="是否存在满足全部约束的方案")
    total_labels: Optional[int] = Field(
        None, description="全册补标管号总数（各图计数之和，已最小化）"
    )
    line_types: Optional[dict[str, str]] = Field(
        None, description="全册线型：管号 -> solid/dashed/dotted"
    )
    line_types_zh: Optional[dict[str, str]] = Field(
        None, description="全册线型中文名：管号 -> 实线/虚线/点线"
    )
    legend: dict[str, str] = Field(
        ..., description="线型代码到中文名的对照（整册统一图例）"
    )
    diagrams: Optional[list[DiagramPlan]] = Field(
        None, description="各图补标清单"
    )
    reasons: Optional[list[str]] = Field(
        None, description="排不成时的原因说明"
    )
    diagnostics: Optional[list[DiagramDiagnostic]] = Field(
        None, description="排不成时各图的局部诊断数据"
    )
