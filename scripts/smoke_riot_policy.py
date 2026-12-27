"""Read-only browser smoke of the two new public policy screens in demo mode."""
import os
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright,expect
url=os.environ.get("SCRIMOPS_E2E_URL","http://127.0.0.1:5173/").rstrip("/")+"/"
if urlparse(url).hostname not in ("127.0.0.1","localhost"):
    raise SystemExit("Local demo only")
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path=os.environ.get("BROWSER_BIN") or None,headless=True,args=["--no-sandbox"])
    for width,height in [(1440,900),(390,844),(320,700)]:
        page=browser.new_page(viewport={"width":width,"height":height})
        page.route("**/*",lambda route:route.continue_() if route.request.url.startswith(url) else route.abort())
        errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
        page.goto(url)
        expect(page.get_by_role("heading",name="Возможности ScrimOps")).to_be_visible()
        expect(page.get_by_text("ScrimOps is not endorsed by Riot Games",exact=False)).to_be_visible()
        for label in ["Данные и приватность","Условия"]:
            page.locator("footer").get_by_role("link",name=label,exact=True).click()
            expect(page.get_by_role("heading",name="Данные и приватность" if label=="Данные и приватность" else "Условия использования")).to_be_visible()
            expect(page.get_by_role("heading",name="Связь с оператором")).to_be_visible()
            assert page.locator("body").evaluate("el => el.scrollWidth")<=width+1
        assert not errors,errors
        print(f"{width}px: guest/footer/privacy/terms OK")
        page.close()
    browser.close()
