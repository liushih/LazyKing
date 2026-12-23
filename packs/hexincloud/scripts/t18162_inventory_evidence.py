"""T-18162 手工数据库存流水核对：给截图加标题与重点框，并生成说明文档。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
from _project_paths import workspace_dir

from PIL import Image, ImageDraw, ImageFont

RAW_DIR = workspace_dir() / "browser" / "probes" / "t18162-inventory-20261222"
OUT = RAW_DIR.parent / "t18162-inventory-evidence-20261222"
FONT_BOLD = r"C:/Windows/Fonts/msyhbd.ttc"


def annotate(src_name: str, dst_name: str, title: str, groups: list[tuple[int, int]]) -> None:
    rows = json.loads((RAW_DIR / "rows.json").read_text(encoding="utf-8"))
    key = src_name.removesuffix(".png")
    boxes = rows[key]["boxes"]
    image = Image.open(RAW_DIR / src_name).convert("RGB")
    w, _ = image.size
    max_bottom = max(b[1] + b[3] for b in boxes)
    crop_h = min(image.size[1], max_bottom + 55)
    image = image.crop((0, 0, w, crop_h))
    bar = 64
    canvas = Image.new("RGB", (w, crop_h + bar), "#0f172a")
    canvas.paste(image, (0, bar))
    draw = ImageDraw.Draw(canvas)
    title_font = ImageFont.truetype(FONT_BOLD, 25)
    draw.text((22, 16), title, font=title_font, fill="#ffffff")
    tag_font = ImageFont.truetype(FONT_BOLD, 18)
    for num, (start, end) in enumerate(groups, start=1):
        top = boxes[start][1]
        bottom = boxes[end][1] + boxes[end][3]
        x = 70
        bw = min(2430, w - x - 30)
        y2 = top - 2 + bar
        bh = bottom - top + 4
        draw.rounded_rectangle([x, y2, x + bw, y2 + bh], radius=6, outline="#f97316", width=4)
        r = 15
        cx, cy = x + 6, y2 + 6
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill="#f97316")
        tag = str(num)
        tb = draw.textbbox((0, 0), tag, font=tag_font)
        draw.text((cx - (tb[2] - tb[0]) / 2, cy - (tb[3] - tb[1]) / 2 - 2), tag, font=tag_font, fill="#ffffff")
    OUT.mkdir(parents=True, exist_ok=True)
    canvas.save(OUT / dst_name)


def main() -> None:
    annotate(
        "01-order-JG202612221003.png",
        "01-加工计划JG202612221003流水总览.png",
        "库存流水 01｜加工计划 JG202612221003 共 10 条流水：按时间从下往上对应 6 个业务动作",
        [(8, 9), (7, 7), (6, 6), (4, 5), (3, 3), (0, 2)],
    )
    annotate(
        "02-relation-PK261222001004.png",
        "02-加工出库拣货-PK261222001004.png",
        "库存流水 02｜加工出库拣货 PK261222001004：原料已拣数量 16 → 21（+5）",
        [(0, 0)],
    )
    annotate(
        "03-relation-JGCK202612221004.png",
        "03-加工出库发货-JGCK202612221004.png",
        "库存流水 03｜加工出库发货 JGCK202612221004：已占 217→212（-5）、已拣 21→16（-5）",
        [(0, 1)],
    )
    annotate(
        "04-order-RK202612221003.png",
        "04-加工入库-RK202612221003.png",
        "库存流水 04｜加工入库 RK202612221003：上架（可用 0→5、待上架 5→0）；收货（待上架 0→5）",
        [(0, 1), (2, 2)],
    )
    annotate(
        "05-order-BO20261222001004.png",
        "05-包裹补占-BO20261222001004.png",
        "库存流水 05｜上架后自动补占包裹 BO20261222001004：可用 5→0、已占 0→5、缺货 5→0",
        [(0, 2)],
    )
    annotate(
        "06-order-WOS26122201402.png",
        "06-B2D拣货缺货-WOS26122201402.png",
        "库存流水 06｜B2D 出库 WOS26122201402：缺货冲减（可用+2、缺货+2、已占-2）；拣货（已拣+3）",
        [(0, 2), (3, 3)],
    )

    md = """# T-18162 手工单库存流水核对说明（2026-12-22）

- 环境：test
- 单据：手工订单 `TTS261222001003`（店铺单号 `T18162MAN0789FB`）→ 纯委外加工计划 `JG202612221003`
- 关联单据：加工出库单 `JGCK202612221004`（拣货单 `PK261222001004`）、加工单 `JGD202612221003`、加工入库单 `RK202612221003`、包裹 `BO20261222001004`、B2D 销售出库单 `WOS26122201402`
- 页面入口：**仓储 → 库存 → 库存操作流水**（`/wms/stock/inventoryTransaction`）

## 核对方法

对每条流水核对三件事：
1. 算术关系：`变动前数量 ± 本次变动数量 = 变动后数量`；
2. 同一次业务动作的各库存字段流水成组、方向一致（如预占=可用减、已占加）；
3. 流水与对应业务单据动作（计划审核/拣货/发货/入库上架/B2D 拣货缺货/计划回写/补占）一一对应。

## 逐步截图与说明

### 01 加工计划 JG202612221003 流水总览（10 条）
![01](01-加工计划JG202612221003流水总览.png)

按业务时间从下往上（图中编号 ①→⑥，分别对应页面从下往上的分组）：

| 编号 | 时间 | 动作 | 流水字段与变化 | 核对结论 |
|---|---|---|---|---|
| ① | 10:06:04 | 计划审核占用原料（计划） | 可用库存 383→378（-5）；已占数量 172→177（+5） | 正确：转仓前预占 5 件加工前 SKU |
| ② | 10:06:24 | 包裹 `BO20261222001004` 对加工后 SKU 缺货初始化 | 缺货数量 0→5（+5） | 正确：加工后 SKU `WSWb61008-BK01s-PLS-2@TTS261222001003(1)` 尚未生产入库，包裹预占挂缺 5 |
| ③ | 10:14:06 | 加工出库拣货 `PK261222001004` | 已拣数量 16→21（+5） | 正确：拣 5 件原料 |
| ④ | 10:34:12 | 加工出库发货 `JGCK202612221004` | 已占数量 217→212（-5）；已拣数量 21→16（-5） | 正确：发货同时核销已占与已拣 |
| ⑤ | 11:20:10 | B2D 拣货缺货回写计划 | 缺货数量 0→2（+2），按加工前 SKU 记缺 | 正确：缺 2 件打回加工中，计划占用不变、只记原料缺货 2 |
| ⑥ | 11:22:09 | 缺货补占（库存轮询） | 可用库存 338→336（-2）；已占数量 212→214（+2）；缺货数量 2→0（-2） | 正确：为计划重新占用 2 件加工前 SKU，计划缺货清零 |

### 02 加工出库拣货 `PK261222001004`
![02](02-加工出库拣货-PK261222001004.png)

- 10:14:06 拣货 5 件原料：已拣数量 `16 → 21`（+5），算术正确。
- 其余库存字段未变，符合「拣货只累计已拣、发货时才核销占用」的规则。

### 03 加工出库发货 `JGCK202612221004`
![03](03-加工出库发货-JGCK202612221004.png)

- 10:34:12 发货：已占数量 `217 → 212`（-5）、已拣数量 `21 → 16`（-5），成对出现，算术正确。
- 与加工单 `JGD202612221003` 提交/回货及后续入库时间线一致。

### 04 加工入库 `RK202612221003`（SKU 转换入库）
![04](04-加工入库-RK202612221003.png)

| 顺序 | 时间 | 动作 | 流水 | 核对结论 |
|---|---|---|---|---|
| ①（图中上方两行） | 10:59:02 | 上架 | 可用库存 0→5（+5）；待上架数 5→0（-5） | 正确：5 件加工后 SKU 上架转为可用 |
| ②（图中下方一行） | 10:58:40 | 收货 | 待上架数 0→5（+5） | 正确：加工回货入库先记待上架 |

### 05 包裹 `BO20261222001004` 自动补占
![05](05-包裹补占-BO20261222001004.png)

- 10:59:02（加工入库上架后自动触发）：可用库存 `5 → 0`（-5）、已占数量 `0 → 5`（+5）、缺货数量 `5 → 0`（-5）。
- 与 01 图第 ② 步的缺货初始化 5 正好对冲，算术正确、业务闭环。

### 06 B2D 出库 `WOS26122201402` 拣货缺货
![06](06-B2D拣货缺货-WOS26122201402.png)

- 11:20:10 拣货 3 件：已拣数量 `0 → 3`（+3），正确。
- 11:20:10 缺货冲减 2 件：已占数量 `5 → 3`（-2）、缺货数量 `0 → 2`（+2）、可用库存 `0 → 2`（+2），与 `SALES_OUT + SHORTAGE_DEDUCT` 规则（已占-、缺货+、可用+）一致，算术正确。
- 对应出库单 `WOS26122201402` 状态 `LACK_ERROR`，缺货记录 2 件。

## 当前库存汇总与流水末值核对（test 环境实测查询）

| SKU | 可用库存 | 已占 | 已拣 | 缺货 | 与流水末值 |
|---|---:|---:|---:|---:|---|
| `WSWb61008-BK01s-PLS-2`（加工前） | 336 | 214 | 16 | 0 | 一致（末条 11:22:09） |
| `WSWb61008-BK01s-PLS-2@TTS261222001003(1)`（加工后） | 2 | 3 | 3 | 2 | 一致（末条 11:20:10） |

## 特别说明

1. 01 图第 ② 步的「缺货初始化 5」是包裹在加工后 SKU 尚未入库时的预占缺口，不是异常流水；入库上架后由 05 图自动补占清零。
2. 11:22:09 的补占流水是 **11:22 定时轮询**自动执行的。我在 11:32 通过 SnailJob OpenAPI 手动触发的批次 `14091330` 也执行成功（终态 3），但当时计划缺货已清零，所以没有新增补占流水。
3. 截至最后一次流水 11:22:09，计划 `JG202612221003` 已重新占用 2 件加工前 SKU；下一步在加工计划点「转至仓库」填 2，继续补做流程。
"""
    (OUT / "库存流水核对说明.md").write_text(md, encoding="utf-8")
    print("written", OUT)


if __name__ == "__main__":
    main()
