"""在开发环境新建一张部门领用申请并提交。"""

from __future__ import annotations


def fill(ctx):
    page = ctx.page
    page.get_by_text("新增领用申请", exact=True).wait_for(timeout=20000)
    _choose(page, "领用类型", "部门领用")
    _choose_named(page, "责任人", "徐振南")
    page.wait_for_timeout(500)
    _force_first(page, "所属公司")
    _choose_first(page, "部门")
    _choose(page, "是否研发", "否")
    _choose_typed(page, "来源仓", "普货仓")
    _add_first_sku(page)
    page.locator("table.detail-table tbody input").first.fill("4")
    _field(page, "用途").locator("input").fill("分次出库验证同一SKU")
    page.get_by_role("button", name="保存并提交").click()
    page.get_by_text("已提交审批").wait_for(timeout=30000)
    return {"created": True}


def _field(page, label: str):
    return page.locator(".modal-field").filter(
        has=page.locator(".filter-label", has_text=label)
    ).first


def _choose(page, label: str, option: str):
    _field(page, label).locator(".el-select").click()
    page.get_by_role("option", name=option, exact=True).click()
    page.keyboard.press("Escape")


def _force_first(page, label: str):
    page.keyboard.press("Escape")
    _field(page, label).locator(".el-select").click()
    page.wait_for_function(
        """() => {
          const skip = new Set(['部门领用', '项目领用', '是', '否', '']);
          const lists = [...document.querySelectorAll('.el-select-dropdown')];
          const list = lists.at(-1);
          if (!list) return false;
          return [...list.querySelectorAll('.el-select-dropdown__item')]
            .some(el => !skip.has(el.innerText.trim()));
        }""",
        timeout=10000,
    )
    picked = page.evaluate(
        """() => {
          const lists = [...document.querySelectorAll('.el-select-dropdown')]
            .filter(list => list.querySelector('.el-select-dropdown__item'));
          const list = lists.at(-1);
          const skip = new Set(['部门领用', '项目领用', '是', '否']);
          const item = list && [...list.querySelectorAll('.el-select-dropdown__item')]
            .find(el => !skip.has(el.innerText.trim()));
          if (!item) return '';
          const text = item.innerText.trim();
          item.click();
          return text;
        }"""
    )
    if not picked:
        raise RuntimeError(label + "没有选项")
    page.keyboard.press("Escape")


def _choose_named(page, label: str, name: str):
    page.keyboard.press("Escape")
    _field(page, label).locator(".el-select").click()
    _js_click_item(page, name)


def _choose_typed(page, label: str, keyword: str):
    page.keyboard.press("Escape")
    _field(page, label).locator(".el-select").click()
    page.keyboard.type(keyword)
    page.wait_for_timeout(800)
    _js_click_item(page, keyword)


def _choose_first(page, label: str):
    page.keyboard.press("Escape")
    box = _field(page, label).locator(".el-select")
    text = box.inner_text(timeout=3000)
    if text and "请选择" not in text:
        return
    box.click()
    page.wait_for_timeout(400)
    page.evaluate(
        """() => {
          const lists = [...document.querySelectorAll('.el-select-dropdown')];
          const open = lists.reverse().find(list => list.querySelector('.el-select-dropdown__item'));
          const item = open && open.querySelector('.el-select-dropdown__item');
          if (!item) throw new Error('下拉没有选项');
          item.click();
        }"""
    )
    page.keyboard.press("Escape")


def _add_first_sku(page):
    page.keyboard.press("Escape")
    page.get_by_text("先选来源仓，再搜索SKU").click()
    page.wait_for_timeout(800)
    page.evaluate(
        """() => {
          const lists = [...document.querySelectorAll('.el-select-dropdown')]
            .filter(list => list.querySelector('.el-select-dropdown__item'));
          const item = lists.at(-1)?.querySelector('.el-select-dropdown__item');
          if (!item) throw new Error('来源仓没有可选SKU');
          item.click();
        }"""
    )


def _js_click_item(page, name: str | None):
    page.wait_for_function(
        """(name) => [...document.querySelectorAll('.el-select-dropdown__item')]
          .some(el => !name || el.innerText.includes(name))""",
        arg=name,
        timeout=10000,
    )
    page.evaluate(
        """(name) => {
          const items = [...document.querySelectorAll('.el-select-dropdown__item')]
            .filter(el => !name || el.innerText.includes(name));
          const item = items[items.length - 1];
          if (!item) throw new Error(name || '下拉没有选项');
          item.click();
        }""",
        name,
    )
    page.keyboard.press("Escape")
