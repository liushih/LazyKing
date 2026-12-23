import re

QUANTITIES = {
    "MT230194-BK1-XS/S": (52, 29),
    "MT200067-SK3-L2": (67, 30),
    "YD240031-BK1c-M": (81, 24),
    "MT200079-BK1-S": (94, 34),
}
LOGISTICS = re.compile(r"9610联邦IP-C端-ETD-733173319-3KG内\s*[（(]PAK袋[）)]")

def submit_return(ctx):
    page = ctx.page
    page.get_by_text(ctx.vars["app_no"],exact=False).first.wait_for()
    page.get_by_role("button", name="申请退还", exact=True).click()
    dialog = page.locator("section.standard-modal")
    dialog.wait_for()
    dialog.locator("label.el-radio").filter(has_text=re.compile(r"^需要$")).click()
    assert dialog.locator('input[type="radio"][value="true"]').is_checked()
    logistics_field = dialog.locator(".modal-field").filter(has_text="物流方式")
    logistics_field.locator(".el-select__wrapper").click()
    option = page.locator(".requisition-return-logistics .el-select-dropdown__item").filter(has_text=LOGISTICS)
    if not option.count():
        logistics_field.locator(".el-select__input").fill("733173319")
    option.wait_for(timeout=12000)
    logistics_name = option.inner_text().strip()
    option.click()
    assert dialog.locator('table tbody tr').count() == len(QUANTITIES)
    for sku, (available, quantity) in QUANTITIES.items():
        row = dialog.locator("table tbody tr").filter(has_text=sku)
        assert row.locator("td").nth(1).inner_text().strip() == str(available), f"{sku} 的可核销数量已变化"
        row.locator("input").fill(str(quantity))
    with page.expect_response(
        lambda response: response.url.endswith("/requisition/"+str(ctx.vars["app_id"])+"/returns") and response.request.method == "POST",
        timeout=30000,
    ) as submitted:
        dialog.get_by_role("button", name="确认申请退还", exact=True).click()
    payload = submitted.value.json()
    assert payload.get("code") == 200, f"申请退还返回 {payload.get('code')} {payload.get('msg')}"
    dialog.wait_for(state="hidden", timeout=10000)
    data = payload.get("data") or {}
    return {"returnNo": data.get("returnNo"), "status": data.get("status"), "logistics": logistics_name, "total": 117}
