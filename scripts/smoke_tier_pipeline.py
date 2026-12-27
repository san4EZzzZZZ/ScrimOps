"""Read-only browser test of the tier list, filters and link to builds."""
import os
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright,expect
url=os.environ.get("SCRIMOPS_E2E_URL","http://127.0.0.1:5173/").rstrip("/")+"/"
if urlparse(url).hostname not in ("127.0.0.1","localhost"):raise SystemExit("Local demo only")
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path=os.environ.get("BROWSER_BIN") or None,headless=True,args=["--no-sandbox"])
    for width,height in [(1440,900),(390,844),(320,700)]:
        page=browser.new_page(viewport={"width":width,"height":height})
        page.route("**/*",lambda route:route.continue_() if route.request.url.startswith(url) else route.abort())
        errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
        page.goto(url+"#tiers")
        expect(page.get_by_role("heading",name="Тир-лист чемпионов")).to_be_visible()
        expect(page.locator("[aria-label='Тир S']:visible").first).to_be_visible(timeout=15000)
        expect(page.get_by_text("Демонстрационные данные",exact=False)).to_be_visible()
        assert page.get_by_text("Как рассчитывается тир-лист?",exact=False).count()==0
        if width<900:page.get_by_role("button",name="Фильтры тир-листа",exact=False).click()
        page.get_by_label("Ранг",exact=True).select_option("EMERALD_PLUS")
        page.get_by_label("Роль",exact=True).select_option("UTILITY")
        page.get_by_label("Поиск чемпиона").fill("Zilean")
        expect(page.locator("a[aria-label='Сборки Zilean']:visible").first).to_be_visible(timeout=15000)
        assert page.locator("body").evaluate("el => el.scrollWidth")<=width+1
        page.locator("a[aria-label='Сборки Zilean']:visible").first.click()
        expect(page.get_by_role("heading",name="Сборки чемпионов")).to_be_visible()
        if width<900:page.get_by_role("button",name="Фильтры сборок",exact=False).click()
        expect(page.get_by_label("Ранг",exact=True)).to_have_value("EMERALD_PLUS")
        expect(page.get_by_label("Роль",exact=True)).to_have_value("UTILITY")
        assert not errors,errors
        print(f"{width}px: S tier, rank/role/search, demo label and build filters OK")
        page.close()
    browser.close()
