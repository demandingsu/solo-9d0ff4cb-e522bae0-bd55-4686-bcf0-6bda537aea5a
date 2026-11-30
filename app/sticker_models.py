"""勘误制贴接口的请求 / 响应模型与输入校验。"""

from __future__ import annotations

import math
from typing import Optional

from pydantic import BaseModel, Field, model_validator

MAX_LABELS = 12


class Rect(BaseModel):
    """页内矩形：左上角 (x, y) 与宽高，边与页边平行。"""

    x: float = Field(..., description="左上角 x 坐标（页内坐标系，向右为正）")
    y: float = Field(..., description="左上角 y 坐标（页内坐标系，向下为正）")
    width: float = Field(..., gt=0, description="宽，必须为正数")
    height: float = Field(..., gt=0, description="高，必须为正数")

    def as_tuple(self) -> tuple[float, float, float, float]:
        return (self.x, self.y, self.width, self.height)


class PipeLabel(BaseModel):
    """一个管号及其实印（旧）字框。"""

    pipe_id: str = Field(..., min_length=1, description="管号")
    old_box: Rect = Field(..., description="该管号当前实印的字框")


class Correction(BaseModel):
    """一处待改管号：给出更正后要印的新字框。"""

    pipe_id: str = Field(..., min_length=1, description="待改管号")
    new_box: Rect = Field(..., description="更正后正确内容的新字框")


class StickerRequest(BaseModel):
    pipe_labels: list[PipeLabel] = Field(
        ...,
        min_length=1,
        max_length=MAX_LABELS,
        description=f"本页全部管号的实印字框，最多 {MAX_LABELS} 个",
    )
    corrections: list[Correction] = Field(
        ..., min_length=1, description="待改管号及其新字框（至少一处）"
    )
    allowed_area: Rect = Field(..., description="可贴的页内矩形，贴片必须完整落在其中")
    forbidden_boxes: list[Rect] = Field(
        default_factory=list, description="不能盖住的图记框"
    )
    max_sticker_width: float = Field(..., gt=0, description="单张贴片宽度上限")
    max_sticker_height: float = Field(..., gt=0, description="单张贴片高度上限")

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    # P1 更正后的新字框加宽，压到邻号 P2 的旧字框，
                    # 一张贴片必须连带完整盖住 P2 并原位重印。
                    "pipe_labels": [
                        {"pipe_id": "P1", "old_box": {"x": 10, "y": 10, "width": 30, "height": 12}},
                        {"pipe_id": "P2", "old_box": {"x": 42, "y": 10, "width": 30, "height": 12}},
                        {"pipe_id": "P3", "old_box": {"x": 10, "y": 40, "width": 30, "height": 12}},
                    ],
                    "corrections": [
                        {"pipe_id": "P1", "new_box": {"x": 10, "y": 10, "width": 36, "height": 12}}
                    ],
                    "allowed_area": {"x": 0, "y": 0, "width": 200, "height": 300},
                    "forbidden_boxes": [
                        {"x": 90, "y": 5, "width": 20, "height": 50}
                    ],
                    "max_sticker_width": 80,
                    "max_sticker_height": 40,
                }
            ]
        }
    }

    @model_validator(mode="after")
    def _validate(self) -> "StickerRequest":
        ids = [item.pipe_id for item in self.pipe_labels]
        if len(set(ids)) != len(ids):
            raise ValueError("pipe_labels 中存在重复管号")

        id_set = set(ids)
        seen: set[str] = set()
        for corr in self.corrections:
            if corr.pipe_id not in id_set:
                raise ValueError(
                    f"corrections 引用了不存在的管号：{corr.pipe_id}"
                )
            if corr.pipe_id in seen:
                raise ValueError(f"管号 {corr.pipe_id} 的更正重复提交")
            seen.add(corr.pipe_id)

        # 所有坐标必须是有限数（拒绝 NaN / Infinity）
        rects: list[Rect] = [self.allowed_area, *self.forbidden_boxes]
        for item in self.pipe_labels:
            rects.append(item.old_box)
        for corr in self.corrections:
            rects.append(corr.new_box)
        for rect in rects:
            for value in (rect.x, rect.y, rect.width, rect.height):
                if not math.isfinite(value):
                    raise ValueError("矩形坐标与尺寸必须是有限数值")
        if not math.isfinite(self.max_sticker_width) or not math.isfinite(
            self.max_sticker_height
        ):
            raise ValueError("贴片宽高上限必须是有限数值")
        return self


# --------------------------------------------------------------------------- #
# 响应
# --------------------------------------------------------------------------- #
class ReprintItem(BaseModel):
    pipe_id: str = Field(..., description="重印管号")
    corrected: bool = Field(
        ..., description="true=按新字框更正；false=未改管号按原位重印"
    )
    print_box: Rect = Field(..., description="本片上该管号应印的正确字框")


class StickerPlan(BaseModel):
    index: int = Field(..., description="贴片序号，从 1 开始")
    rect: Rect = Field(..., description="贴片页内矩形")
    reprints: list[ReprintItem] = Field(
        ..., description="本片重印清单（待改管号按新字框，连带管号原位重印）"
    )


class StickerResponse(BaseModel):
    feasible: bool = Field(..., description="是否存在满足全部约束的制贴方案")
    sticker_count: Optional[int] = Field(
        None, description="贴片张数（已最小化）；排不成时为 null"
    )
    stickers: Optional[list[StickerPlan]] = Field(
        None, description="逐贴片坐标与重印清单，按页内位置确定性排序"
    )
    reasons: Optional[list[str]] = Field(
        None, description="排不成时的原因说明"
    )
