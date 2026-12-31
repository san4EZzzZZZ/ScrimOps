"""Read-only browser regression with synthetic API responses, not live Riot data."""
import os
from urllib.parse import urlparse, parse_qs
from playwright.sync_api import sync_playwright, expect

url=os.getenv("SCRIMOPS_E2E_URL","http://127.0.0.1:5173/").rstrip("/")+"/"
if urlparse(url).hostname not in ("127.0.0.1","localhost"):
    raise SystemExit("Local fixture only")
old,new="16.24","17.1"
j={"champion":"Zilean","champion_id":26,"role":"UTILITY","games":250,"tier":"S",
   "win_rate":55,"pick_rate":2.5,"ban_rate":1.5,"lane_games":50}
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path=os.getenv("BROWSER_BIN") or None,headless=True,args=["--no-sandbox"])
    for width,height in [(1440,900),(390,844),(320,700)]:
        page=browser.new_page(viewport={"width":width,"height":height})
        calls=[]; errors=[]; page.on("pageerror",lambda e:errors.append(str(e)))
        def route(r):
            u=urlparse(r.request.url)
            if not r.request.url.startswith(url):
                return r.abort()
            if u.path=="/api/v1/auth/me":
                return r.fulfill(status=401,json={"detail":"Not signed in"})
            if u.path!="/api/v1/lol/champions/tiers":
                return r.continue_()
            q={k:v[0] for k,v in parse_qs(u.query).items()}; calls.append(q)
            mode=q["mode"]
            p=new if q["patch"]=="auto" else q["patch"]
            if mode=="aram_mayhem":
                body={"patch":"unknown","available_patches":[],"source":"riot_unavailable","tiers":[]}
            elif q["platform"]=="euw":
                body={"patch":"DEMO","available_patches":["DEMO"],"source":"demo","tiers":[]}
            else:
                sliced=q["rank"]=="EMERALD_PLUS" and q["role"]=="UTILITY"
                rows=([j] if p==old or not sliced else [])
                if q["rank"]=="DIAMOND_PLUS" and p==new:rows=[dict(j,tier=None,games=12)]
                if mode=="aram":rows=[]
                body={"patch":p,"available_patches":[new,old],"source":"stored_matches","tiers":rows}
            return r.fulfill(json={**body,**{k:q[k] for k in ("mode","role","rank","platform")},
                                "matches_analyzed":25,"observations":250})
        page.route("**/*",route)
        page.goto(url+"#tiers")
        expect(page.get_by_role("heading",name="Тир-лист чемпионов")).to_be_visible()
        expect(page.get_by_role("link",name="Сборки Zilean")).to_be_visible()
        button=page.get_by_role("button",name="Открыть патч "+old)
        expect(button).to_have_count(0)
        # A search with no matching champion is not an empty tier slice.
        page.get_by_label("Поиск чемпиона").fill("NoSuchChampion")
        expect(page.get_by_text("Чемпион не найден.")).to_be_visible()
        expect(button).to_have_count(0)
        page.get_by_label("Поиск чемпиона").fill("")
        toggle=page.get_by_role("button",name="Фильтры тир-листа",exact=False)
        if width<900:toggle.click()
        page.get_by_label("Ранг",exact=True).select_option("EMERALD_PLUS")
        page.get_by_label("Роль",exact=True).select_option("UTILITY")
        expect(button).to_be_visible()
        expect(page.get_by_label("Патч",exact=True)).to_have_value("auto")
        assert not any(c["patch"]==old for c in calls)
        expect(page.locator(".tier-scope")).to_contain_text(new)
        if width<900:toggle.click()
        expect(button).to_be_visible()
        assert page.locator("body").evaluate("el => el.scrollWidth")<=width+1
        button.click()
        expect(page.locator(".tier-scope")).to_contain_text(old)
        expect(page.get_by_role("link",name="Сборки Zilean")).to_be_visible()
        expect(button).to_have_count(0)
        assert calls[-1]=={"platform":"ru","mode":"ranked","role":"UTILITY","rank":"EMERALD_PLUS","patch":old}
        if width<900:toggle.click()
        expect(page.get_by_label("Патч",exact=True)).to_have_value(old)
        page.get_by_label("Патч",exact=True).select_option("auto")
        expect(button).to_be_visible()
        # Null tiers are distinct from an absent row but still need the hint.
        page.get_by_label("Ранг",exact=True).select_option("DIAMOND_PLUS")
        expect(page.get_by_role("link",name="Сборки Zilean")).to_be_visible()
        expect(button).to_be_visible()
        page.get_by_label("Сервер",exact=True).select_option("euw")
        expect(page.get_by_text("Нет реальных данных Riot")).to_be_visible()
        expect(button).to_have_count(0)
        page.get_by_label("Сервер",exact=True).select_option("ru")
        page.get_by_role("button",name="ARAM",exact=True).click()
        expect(page.get_by_text("Пока недостаточно матчей для выбранных фильтров.")).to_be_visible()
        expect(button).to_have_count(0)
        page.get_by_role("button",name="ARAM: Хаос",exact=True).click()
        expect(page.get_by_text("Riot не предоставляет матчи",exact=False)).to_be_visible()
        expect(button).to_have_count(0)
        assert not errors,errors
        print(f"{width}px: explicit previous patch, filter retention, search/null/demo/ARAM isolation OK")
        page.close()
    browser.close()
