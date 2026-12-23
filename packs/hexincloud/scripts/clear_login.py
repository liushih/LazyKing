"""清掉当前浏览器登录态，让下一轮流程按配置的账号重新登录。"""

from __future__ import annotations


def clear(ctx) -> None:
    page = ctx.page
    page.evaluate("localStorage.removeItem('Admin-Token')")
    page.goto(ctx.vars["BASE_URL"].rstrip("/") + "/login")
