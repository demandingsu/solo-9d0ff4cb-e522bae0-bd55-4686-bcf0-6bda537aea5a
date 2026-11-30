# 管网手册图例编排 API

为管网维修手册编排全册统一图例：在 **实线 / 虚线 / 点线** 三种线型下，给每条管线
分配一个全册一致的线型，并对每张图里线型撞车（同型）的易混线对生成最小化的
管号补标清单。

## 业务规则（与需求逐条对应）

1. 整册只用三种线型：`solid`（实线）、`dashed`（虚线）、`dotted`（点线）。
2. 同一管线跨所有图使用同一种线型；已印定的线型（`fixed_line_types`）照用、不可改。
3. 每张图提交若干“易混线对”。若某对线最终线型相同，本图必须给这 **两条管线都补标管号**。
4. 同一管号在一张图只占一个标注名额（集合去重，多条同型边共享端点不重复计数）。
5. 每张图补标数不得超过该图剩余名额 `label_capacity`。
6. 所有图都不超额的前提下，**全册补标管号总数最少**。
7. 排不成就返回 `feasible=false` 并给出可操作的原因，而不是抛 500。

## 目录结构

```
app/
  main.py       FastAPI 入口，/health 与 /api/legend/arrange
  models.py     Pydantic 请求/响应模型与输入校验（含 12 管上限）
  solver.py     回溯求解器、单图局部诊断、不可行原因生成
tests/
  test_solver.py  求解器单元测试
  test_api.py     接口层测试（TestClient 走完整链路）
Dockerfile
docker-compose.yml
requirements.txt / requirements-dev.txt
```

## 启动方式（Docker Compose）

```bash
docker compose up --build
# 打开交互式文档试排
#   Swagger UI : http://localhost:8000/docs
#   ReDoc      : http://localhost:8000/redoc
#   健康检查    : http://localhost:8000/health
```

`/docs` 页面里 `POST /api/legend/arrange` 自带示例请求体，可直接 “Try it out” 试排。

本地非容器方式（开发用）：

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
uvicorn app.main:app --reload
pytest
```

## 请求 / 响应示例

请求：

```json
{
  "pipes": ["P1", "P2", "P3", "P4"],
  "fixed_line_types": [{"pipe_id": "P1", "line_type": "solid"}],
  "diagrams": [
    {
      "diagram_id": "图1",
      "label_capacity": 2,
      "confused_pairs": [
        {"pipe_a": "P1", "pipe_b": "P2"},
        {"pipe_a": "P2", "pipe_b": "P3"},
        {"pipe_a": "P3", "pipe_b": "P4"}
      ]
    }
  ]
}
```

可行响应（节选）：

```json
{
  "feasible": true,
  "total_labels": 0,
  "line_types": {"P1": "solid", "P2": "dashed", "P3": "solid", "P4": "dashed"},
  "line_types_zh": {"P1": "实线", "P2": "虚线", "P3": "实线", "P4": "虚线"},
  "legend": {"solid": "实线", "dashed": "虚线", "dotted": "点线"},
  "diagrams": [
    {
      "diagram_id": "图1",
      "label_capacity": 2,
      "monochromatic_pairs": [],
      "label_pipe_ids": [],
      "used_labels": 0,
      "remaining_capacity": 2
    }
  ]
}
```

不可行响应（节选）：

```json
{
  "feasible": false,
  "reasons": ["图「图3」在现有线型约束下最少需要 2 个管号标注，而标注名额只有 1 个。"],
  "diagnostics": [
    {
      "diagram_id": "图3",
      "label_capacity": 1,
      "minimum_required_labels": 2,
      "over_capacity": true,
      "forced_monochromatic_pairs": []
    }
  ]
}
```

## 实现说明

### 建模

- 三种线型映射为整数 `0/1/2`；全册线型分配就是给最多 12 条管线各选一个值。
- 每张图的易混线对构成一个无向图，边两端颜色相同即“同型”，同型边的两个端点
  都进入该图的必标集合。
- 问题本质：在固定变量（已印定线型）和每图标注容量约束下，求使
  `Σ |各图必标集合|` 最小的三色赋值。

### 求解（`app/solver.py`）

- **带剪枝的回溯搜索**：自由变量按跨图易混边数降序排列（约束强的先赋值），
  固定变量直接预置、不参与分支。
- **增量状态**：每赋一条管线，增量更新涉及图的必标管号集合与全册总数；
  撤销时按“本次实际新增的管号”回滚（集合去重，不能按边数回滚，否则会多减）。
- **剪枝**：任一图超容量即剪；当前总数已不优于已知最优即剪；拿到 0 标注立即收工。
- **贪心初解**：先按局部最小增量贪心跑出一个可行上界，让最优性剪枝尽早生效。
- 规模上限 12 管，理论最坏 3^12 ≈ 53 万分支，配合剪枝实测远小于此。

### 不可行诊断

1. 对每张图单独做一次小规模回溯，求该图在自身约束下的 **最少标注数**；
   超过名额即定位为瓶颈，并标出“两端都已印定且同型”的强制线对。
2. 若各图单独都不超额，则冲突只能来自跨图统一线型约束，
   返回跨图共用管线关系说明。

### 输入校验（Pydantic，422）

- 管线 1–12 条且编号唯一；图编号唯一；线型枚举仅三种。
- 线对 / 固定线型引用的管号必须存在；禁止自环线对、重复线对、重复固定声明。
- 标注名额为非负整数。

## 实测结果

测试环境：Python 3.11（容器镜像为 python:3.12-slim）、FastAPI 0.115、Pydantic 2.10。

- **单元 + 接口测试 16/16 通过**（`pytest`，总耗时约 1.8s）。
- **独立暴力对拍 450 个随机实例**（n ≤ 9、1–4 张图、含容量 0/1 紧约束与固定线型）：
  用穷举 3^n 的参考实现逐例比对可行性判定、最小标注数、增量集合，**0 例不一致**。
- **12 管满员 K12 稠密图**（66 条易混边）求解耗时约 **0.9s**（< 5s 断言通过）；
  理论最小标注 10（两个单色孤立点不标，其余 10 条全标），与求解结果一致。
- **HTTP 端到端实测**（uvicorn 实起服务）：
  - 跨图共用线型：同一批管线出现在两张图，返回全册单一线型表，两图均 0 标注；
  - 标注位不够（K4 名额 1）：`feasible=false`，明确“最少需 2、名额只有 1”；
  - 纯跨图冲突：各图单独均 0 标注即可，全册统一后无解，正确归入跨图约束原因；
  - 已印定同型线对：固定线型照用，两端强制补标；
  - 同管号去重：两条同型边共享端点只占一个名额（3 管 2 边 → 3 个标注而非 4）；
  - 13 条管线等非法输入统一返回 422。

## 未完成项 / 已知限制

- **当前沙箱无 Docker 守护进程且无 root 权限，未能在本机实际执行
  `docker compose up --build`**；`Dockerfile` 与 `docker-compose.yml` 已写好并通过
  YAML 结构校验，容器化启动需在有 Docker 的环境复验（命令见上）。
- 图数量设有软上限 100（`models.py` 中 `MAX_DIAGRAMS`），需求未规定该值，可按需调整。
- 求解器为确定性回溯：相同输入稳定输出同一方案（线型优先序 实→虚→点），
  未提供“返回全部最优方案”的接口；当前只返回一个最优解。
- 暂未做鉴权 / 限流 / 持久化，定位为内网编排工具的无状态计算服务。
