"""T-18162 关键证据截图：加标题条与重点框，并生成证据说明文档。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
from _project_paths import workspace_dir, workspace_scripts_dir

from PIL import Image, ImageDraw, ImageFont

PROBES = workspace_dir() / "browser" / "probes"
OUT = PROBES / "t18162-evidence-20261222"
STATE_FILE = workspace_scripts_dir() / "t18162_state.json"
FONT_BOLD = r"C:/Windows/Fonts/msyhbd.ttc"
FONT_REG = r"C:/Windows/Fonts/msyh.ttc"

# src, dst, 标题, 证据说明, 重点框[(x, y, w, h), ...]
SHOTS: list[dict] = []


def shot(src: str, dst: str, title: str, desc: str, boxes: list[tuple[int, int, int, int]] | None = None):
    SHOTS.append({"src": src, "dst": dst, "title": title, "desc": desc, "boxes": boxes or []})


def annotate(item: dict) -> Path | None:
    src = PROBES / item["src"]
    if not src.exists():
        return None
    OUT.mkdir(parents=True, exist_ok=True)
    image = Image.open(src).convert("RGB")
    w, h = image.size
    bar = 64
    canvas = Image.new("RGB", (w, h + bar), "#0f172a")
    canvas.paste(image, (0, bar))
    draw = ImageDraw.Draw(canvas)
    title_font = ImageFont.truetype(FONT_BOLD, 21)
    draw.text((22, 18), item["title"], font=title_font, fill="#ffffff")
    for i, (x, y, bw, bh) in enumerate(item["boxes"], start=1):
        y2 = y + bar
        draw.rounded_rectangle([x, y2, x + bw, y2 + bh], radius=5, outline="#f97316", width=4)
        tag = str(i)
        r = 13
        cx, cy = x + 4, y2 + 4
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill="#f97316")
        tag_font = ImageFont.truetype(FONT_BOLD, 16)
        bbox = draw.textbbox((0, 0), tag, font=tag_font)
        draw.text((cx - (bbox[2] - bbox[0]) / 2, cy - (bbox[3] - bbox[1]) / 2 - 2), tag, font=tag_font, fill="#ffffff")
    out = OUT / item["dst"]
    canvas.save(out)
    return out


def main() -> None:
    shot(
        "t18162-plan-list-JG202612221001.png",
        "01-缺货后-加工计划列表.png",
        "证据 01｜缺货后加工计划：回到加工中，计划/完工/已出库不变，未转仓+2、缺货 2",
        "加工计划 JG202612221001 在 B2D 拣货缺货后由「已完成」回到「加工中」。"
        "数量区显示：计划 5、缺货 2、已转 5、未转 2、已出库 5；完工数仍为 5（未回退）。",
        [(284, 338, 86, 28), (526, 314, 152, 84)],
    )
    shot(
        "t18162-plan-detail-JG202612221001.png",
        "02-缺货后-加工计划详情.png",
        "证据 02｜缺货后加工计划详情：摘要 计划 5 / 已转仓 5 / 未转仓 2 / 已出库 5",
        "详情顶部完成判定提示「还有 2 件未转仓」；摘要为加工中、计划 5、已转仓 5、未转仓 2、已出库 5，"
        "未转仓数按转仓日志现算。",
        [(176, 84, 250, 22), (176, 122, 918, 46)],
    )
    shot(
        "t18162-outbound-query-WOS26122201334.png",
        "03-缺货后-B2D出库单查询.png",
        "证据 03｜缺货后 B2D 出库单：WOS26122201334 状态「缺货异常」",
        "出库单查询按出库单号 WOS26122201334 查到 B2D 销售出库单，出库数量 5，出库状态「缺货异常」。",
        [(386, 318, 166, 26)],
    )
    shot(
        "t18162-plan-remake-list-JG202612221001.png",
        "04-补做完成-加工计划列表.png",
        "证据 04｜补做 2 件上架并完工后：计划已完成，计划数 5、完工数 7、未转 0、缺货 0",
        "补做 2 件走完加工出库、发厂、回货、加工入库上架并完成加工单后，原加工计划回到「已完成」；"
        "计划数保持 5，完工数增加到 7，未转 0、缺货 0；列表未出现「流水异常」。",
        [(292, 338, 86, 28), (526, 314, 152, 84), (656, 314, 122, 44)],
    )
    shot(
        "t18162-plan-remake-detail-JG202612221001.png",
        "05-补做完成-加工计划详情.png",
        "证据 05｜补做完成详情：状态已完成，计划 5、已转仓 7、未转仓 0、已出库 7",
        "计划详情摘要显示已完成，委外加工·厦门普货仓，计划 5、已转仓 7、未转仓 0、已出库 7。",
        [(176, 122, 918, 46)],
    )
    shot(
        "t18162-outbound-query-WOS26122201334-wait-confirm.png",
        "06-补占用后-B2D出库待业务确认.png",
        "证据 06｜加工后 SKU 到货补占用后：B2D 出库进入「待业务确认」",
        "库存轮询补齐 B2D 包裹缺货占用后，出库单 WOS26122201334 状态由「缺货异常」变为「待业务确认」。",
        [(386, 318, 200, 26)],
    )
    shot(
        "t18162-package-wait-biz-dialog-BO20261222001002-继续发货.png",
        "07-包裹-补货处理确认弹窗.png",
        "证据 07｜包裹「补货处理确认」：处理方式选择「继续发货」",
        "包裹 BO20261222001002 处于待业务确认，行内「更多 → 补货处理确认」弹出确认框，处理方式选择「继续发货」。",
        [(430, 430, 160, 30)],
    )
    shot(
        "t18162-outbound-query-WOS26122201334-after-continue.png",
        "08-继续发货后-B2D出库回缺货异常.png",
        "证据 08｜选择继续发货后：出库单回到缺货异常并生成补拣单（2 件）",
        "确认继续发货后，出库单 WOS26122201334 回到「缺货异常」，按缺件数 2 生成补拣单，原 3 件已拣保留。",
        [(386, 318, 166, 26)],
    )
    shot(
        "t18162-repick-picked-WOS26122201334.png",
        "09-补拣完成.png",
        "证据 09｜补拣 2 件完成：补拣单拣货完成，进入后续核单装箱",
        "在拣货列表对补拣单拣 2 件并保存完成，提示「已保存并拣货完成」。",
        [(500, 300, 240, 120)],
    )
    shot(
        "t18162-outbound-query-WOS26122201334-after-repick.png",
        "10-补拣后-B2D出库进入核单后续状态.png",
        "证据 10｜补拣完成后：B2D 出库单进入核单/装箱后续状态",
        "补拣完成后出库单离开缺货异常，进入待核单/装箱后续状态；原拣货明细缺货已冲减为 0。",
        [(386, 318, 220, 26)],
    )

    written = []
    for item in SHOTS:
        path = annotate(item)
        if path:
            written.append(item["dst"])
    state = {}
    if STATE_FILE.exists():
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))

    lines = [
        "# T-18162 关键证据截图（全新单据）",
        "",
        "> 数据均通过正常业务接口/页面生成，不直接写业务表。",
        "",
        "## 本次全新单据",
        "",
        "| 对象 | 单号 |",
        "|------|------|",
        f"| B2D 订单 | {state.get('order_no', '-')}（外部单号 {state.get('external_no', '-')}） |",
        f"| 纯委外加工计划 | {state.get('plan_no', '-')} |",
        f"| 包裹 | {state.get('package_no', '-')} |",
        f"| B2D 出库单 | {state.get('sale_out_no', '-')} |",
        f"| 首轮加工出库单 | {state.get('process_out_no', '-')} |",
        f"| 首轮拣货单 | {state.get('picking_order_no', '-')} |",
        f"| 补做加工出库单 | {state.get('remake_out_no', '-')} |",
        f"| 补做加工单 | {state.get('remake_process_order_no', '-')} |",
        f"| 补做拣货单 | {state.get('remake_pick_order_no', '-')} |",
        "",
        "## 截图与说明",
        "",
    ]
    for item in SHOTS:
        if item["dst"] in written:
            lines.extend([
                f"### {item['title']}",
                "",
                f"![{item['title']}]({item['dst']})",
                "",
                item["desc"],
                "",
            ])
    lines.extend([
        "## 关键落库数据（全新单据）",
        "",
        "| 节点 | 加工计划 | 计划行（计划/完工/已转/已出库/占用/缺货/审核缺货） | B2D 出库 |",
        "|------|----------|-----------------------------------------------------------|----------|",
        "| 拣货缺货（实拣 3 缺 2） | 加工中 PROCESSING | 5 / 5 / 5 / 5 / 0 / 2 / 2 | 缺货异常 LACK_ERROR |",
        "| 库存轮询补占加工前 SKU（09:22） | 加工中 PROCESSING | 5 / 5 / 5 / 5 / 2 / 0 / 0 | 缺货异常 LACK_ERROR |",
        "| 补做 2 件上架并完工 | 已完成 FINISHED | 5 / 7 / 7 / 7 / 0 / 0 / 0 | 缺货异常 LACK_ERROR |",
        "",
        "- 缺货当时 B2D 捡货明细：原拣货单实拣 3、缺货 2；预占明细 `SALES_OUT` 3/3，`PACKAGE_SHORTAGE` 计划 2、实占 0。",
        "- 补占后库存：加工前 SKU 可用 385→383、已占 172→174、缺货 2→0；补做上架后加工后 SKU 可用 4、已占 3、已拣 3、缺货 2。",
        "",
        "## 第 4 节 B2D 补占用的当前观察",
        "",
        "加工后 SKU 补做上架后（可用 4、缺货 2），在观察窗口内 B2D 出库 `WOS26122201334` 仍为 `LACK_ERROR`、"
        "包裹待业务确认未置 Y、`PACKAGE_SHORTAGE` 预占实占仍为 0；`wms_pick_shortage` 存在状态为 `OPEN`、"
        "缺货类型 `04` 的待复核记录（缺货异常锁）。因此「待业务确认 → 继续发货/作废 → 补拣」分支在本次全新单据上尚未触发，"
        "需确认是否要先完成缺货异常复核/盘点，还是自动补占应豁免该缺货锁。",
        "",
    ])
    (OUT / "证据说明.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"dir": str(OUT), "written": written}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
