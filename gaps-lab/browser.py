"""Contrôle du bundle de production sans modifier Angular ni son DOM."""

import logging
import os
import re
import sys
import threading
from contextlib import contextmanager
from urllib.parse import urlsplit

from fixtures import LAB_NOW, MORE, PAGES, SETTINGS, fixture
from offline import loopback_only
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

logging.getLogger("werkzeug").disabled = True
images = []
issues = set()
errors = []
report = "--html" in sys.argv
widths = (320, 390, 768, 1024, 1440)
storage = (
    """for(let t of ['tv','movies'])localStorage.setItem('gaps-missing-'+t+'-result-view','table')"""
)


def log(*args):
    print(*args, file=sys.stderr, flush=True)


def check(test, msg):
    if not test:
        raise AssertionError(msg)


def issue(number, message):
    issues.add(number)
    log("ECART", number, message)


@contextmanager
def visit(browser, name, scenario=None, *, touch=False):
    app = fixture(name, scenario)
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    ctx = browser.new_context(
        has_touch=touch,
        viewport={"width": 1440, "height": 920},
        locale="en-US",
        timezone_id="Europe/Paris",
        service_workers="block",
        bypass_csp=(name == "about"),
        reduced_motion="reduce",
    )
    try:
        problems = []

        def intercept(route):
            if (
                route.request.url.split("?")[0]
                == "https://api.github.com/repos/primetime43/GAPS-2/releases"
            ):
                route.fulfill(
                    json=[
                        dict(
                            tag_name=f"v2.0.{i}",
                            name=f"Release {i}",
                            body="Lab",
                            published_at="2026-01-01",
                            html_url="https://example.invalid",
                        )
                        for i in range(6)
                    ],
                    headers={"access-control-allow-origin": "*"},
                )
            elif route.request.url.startswith(base + "/"):
                route.continue_()
            else:
                problems.append(("external", urlsplit(route.request.url).hostname))
                route.abort()

        ctx.route("**/*", intercept)
        p = ctx.new_page()
        p.set_default_timeout(6500)
        p.on("pageerror", lambda e: problems.append(("JS", str(e)[:150])))
        p.on(
            "response",
            lambda r: problems.append((r.status, urlsplit(r.url).path)) if r.status >= 400 else None,
        )
        # A frozen Date.now() prevents RxJS debounceTime from completing on search pages.
        if name in ("dashboard", "settings/schedule", "settings/updates"):
            p.clock.set_fixed_time(LAB_NOW)
        p.add_init_script(storage)
        p.goto(base + PAGES[name])
        p.wait_for_function("""() => [...document.styleSheets].some(s =>
            s.href && s.href.startsWith(location.origin + '/styles') &&
            !s.disabled && (!s.media.mediaText || matchMedia(s.media.mediaText).matches) && s.cssRules.length)""")
        yield p
        check(not app.unhandled and not problems, f"HTTP/JS {app.unhandled} {problems}")
    finally:
        ctx.close()
        server.shutdown()
        server.server_close()
        thread.join()


def wait_for_render(p):
    # Wait for the visible posters only. Off-screen images can be lazy-loaded.
    p.evaluate("""async () => {
        await document.fonts.ready;
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        await Promise.all([...document.images].filter(img => {
            const box = img.getBoundingClientRect();
            return img.currentSrc && box.width && box.height && box.bottom > 0 && box.top < innerHeight;
        }).map(img => img.decode()));
    }""")


def snapshot(p, **options):
    wait_for_render(p)
    options.setdefault("animations", "disabled")
    return p.screenshot(**options)


def capture(p, name, label):
    for w in widths:
        p.set_viewport_size(dict(width=w, height=820))
        p.evaluate("() => document.fonts.ready.then(()=>true)")
        diff = p.evaluate("document.documentElement.scrollWidth - innerWidth")
        check(diff <= 1, f"{name} {label} débordement horizontal {diff}px à {w}px")
        if report and w in (320, 390, 1440):
            p.locator("app-result-pagination").first.evaluate("e=>e.scrollIntoView({block:'start'})")
            images.append(
                (
                    f"{name} / {label} / {w}px",
                    snapshot(p, type="jpeg", quality=78, animations="disabled"),
                )
            )
    log("OK", name, label, "largeurs", widths)


def click_tab(p, text):
    p.locator("button").filter(has_text=re.compile(r"^\s*" + text + r"(?:\s*\(|\s*$)")).last.click()


def pagination(p, name):
    rec = name in ("movies", "tmdb", "tvdb")
    main = ("All" if name == "movies" else "Missing") if rec or name=="episodes" else "Results"
    pager = p.locator(".page-picker").first
    expect(pager).to_have_value("1")
    expect(pager.locator("option")).to_have_count(2)
    if rec or name=="episodes":
        controls = p.locator(".page-picker")
        expect(controls).to_have_count(2)
        for tab in (main, "Exclusions"):
            click_tab(p, tab)
            expect(controls.last).to_have_value("1")
            controls.last.select_option("2")
            expect(controls.first).to_have_value("2")
            expect(p.locator(".show-row" if name=="episodes" else ".table-movie-link")).to_have_count(1)
            controls.first.select_option("1")
            expect(controls.last).to_have_value("1")
        click_tab(p, main)
        log(f"OK {name} double pagination")
    if name == "episodes":
        specials = p.locator("#include-specials")
        expect(specials).not_to_be_checked()
        p.locator(".rating-filter-button").click()
        specials.check()
        p.reload()
        expect(specials).to_be_checked()
        p.locator(".rating-filter-button").click()
        specials.uncheck()
    if rec:
        links = p.locator(".table-movie-link")
        expect(links).to_have_count(50)
        labels = links.all_inner_texts()
        check(labels == sorted(labels), "tri global des titres incorrect")
        count = p.locator("table.result-table thead").count()
        if count > 1:
            issue(170, f"{name} {count} en-têtes pour 50 lignes")
        expect(p.locator(".result-row-poster img").first).to_be_visible()
        p.wait_for_function("document.querySelector('.result-row-poster img').naturalWidth>0")
    capture(p, name, "Résultats")
    pager.select_option("2")
    click_tab(p, "Exclusions")
    expect(pager).to_have_value("1")
    expect(pager.locator("option")).to_have_count(2)
    capture(p, name, "Exclusions")
    pager.select_option("2")
    click_tab(p, main)
    expect(pager).to_have_value("2")
    click_tab(p, "Exclusions")
    expect(pager).to_have_value("2")
    p.set_viewport_size(dict(width=320, height=810))
    if name == "episodes":
        action = p.locator(".show-row .exclude-show-button").first
    elif name=="audio-tv":
        p.locator(".audio-exclusion-table .audio-group-toggle").first.click()
        p.locator(".audio-exclusion-table .audio-season-toggle").first.click()
        action=p.locator(".audio-exclusion-table .audio-item .audio-action-cell button").first
    elif rec:
        action = p.locator(".result-row-actions button").first
    else:
        action = p.locator(".audio-exclusion-table .audio-action-cell button").first
    with p.expect_response(
        lambda r: (
            r.request.method in ("PUT", "DELETE") and any(x in r.url for x in ("/ignored", "/exclusions"))
        )
    ) as response:
        action.click()
        if name in ("episodes", "audio-movies", "audio-tv"): p.locator("dialog[open] .btn-confirm").click()
    check(response.value.ok, "échec de la restauration")
    expect(pager).to_be_disabled()
    expect(pager.locator("option")).to_have_count(1)
    expect(p.locator("app-result-pagination nav :is(button,select):enabled")).to_have_count(0)
    click_tab(p, main)
    expect(pager).to_have_value("2")
    log("OK", name, "pages indépendantes et restauration mobile")


def filter_check(p, name):
    p.locator(".rating-filter-button").click()
    select = p.locator("select.result-library")
    label = "Films" if name == "movies" else "Séries"
    select.select_option(label=label)
    links = p.locator(".table-movie-link")
    expect(links).to_have_count(26)
    click_tab(p, "Exclusions")
    expect(select).to_have_value(label)
    links.first.wait_for()
    values = [int(t[:3]) for t in links.all_inner_texts()]
    check(bool(values), "aucune exclusion")
    if any(v % 2 == 0 for v in values):
        issue(172, f"{name} exclusions hors bibliothèque")
    else:
        check(set(values) == set(range(53, 103, 2)), "exclusions du filtre incomplètes")
    p.locator(".collection-ignore-btn").first.click()
    expect(p.locator(".modal-message")).to_be_visible()
    p.locator(".btn-cancel").click()
    expect(links).to_have_count(len(values))
    log("OK", name, "annulation collective")


def dashboard(p, name):
    row = p.locator(".schedule-row").last
    expect(row).to_contain_text("TV Episodes")
    expect(row).to_contain_text("Last scheduled run")
    for w in widths:
        p.set_viewport_size(dict(width=w, height=820))
        check(p.evaluate("document.documentElement.scrollWidth <= innerWidth+1"), "dashboard trop large")
        if report and w in (390, 1440):
            images.append(
                (f"{name} / {w}px", snapshot(p, type="jpeg", quality=78, animations="disabled"))
            )
        if w < 768:
            toggle = p.locator(".nav-toggle")
            toggle.click()
            expect(toggle).to_have_attribute("aria-expanded", "true")
            p.keyboard.press("Escape")
            expect(toggle).to_have_attribute("aria-expanded", "false")
    expect(row).to_contain_text("Completed with warnings")
    expect(row.locator("app-episode-run-summary")).to_contain_text("1 of 2 TV shows verified")
    if "could not be checked" not in row.inner_text():
        issue(174, "avertissement absent pour un scan partiel")


def navigation(p, name, lang="fr"):
    """Keep translated labels intact on both sides of the mobile breakpoint."""
    expect(p.locator("html")).to_have_attribute("lang", lang)
    title = {"fr": "Tableau de bord", "en": "Dashboard"}[lang]
    links = p.locator("#primary-navigation .nav-link")
    toggle = p.locator(".nav-toggle")
    expect(links.first).to_have_text(title)
    for width in (320, 375, 390, 767, 768, 769, 900, 1024, 1280, 1440, 1920):
        p.set_viewport_size(dict(width=width, height=760))
        if width < 768:
            toggle.click()
        else:
            expect(toggle).not_to_be_visible()
        expect(links.first).to_be_visible()
        metrics = links.evaluate_all("""links => links.map(link => {
            const label = link.querySelector('span');
            const rect = link.getBoundingClientRect();
            return {top: rect.top, fits: rect.left >= 0 && rect.right <= innerWidth &&
                link.scrollWidth <= link.clientWidth + 1 &&
                label.offsetHeight <= parseFloat(getComputedStyle(label).lineHeight) + 1};
        })""")
        check(all(item["fits"] for item in metrics), f"Libellé de navigation tronqué ({lang}, {width}px)")
        if width >= 768:
            check(len({item["top"] for item in metrics}) == 1, f"Menu sur plusieurs lignes ({lang}, {width}px)")
        if report and width in (390, 768, 1440):
            images.append((f"{name} / Menu {lang} / {width}px", snapshot(p,
                type="jpeg", quality=90, animations="disabled",
                clip=dict(x=0, y=0, width=width, height=465 if width < 768 else 160))))
        if width < 768:
            p.keyboard.press("Escape")
            expect(links.first).not_to_be_visible()
            expect(toggle).to_be_focused()
    log("OK", name, "navigation", lang, "11 largeurs")


def extra(p, name):
    if name == "actors":
        p.locator("#actorSearch").fill("Camille")
        item = p.locator(".actor-card").first
        expect(item).to_contain_text("Camille")
        with p.expect_response(lambda r: "/actors/11/gaps" in r.url):
            item.click()
        expect(p.locator("body")).to_contain_text("Cinéma")
    elif name == "similar":
        p.locator("app-similar input[type=text]").first.fill("002")
        expect(p.locator(".seed-card")).to_have_count(1)
        p.locator(".seed-card").first.click()
        expect(p.locator("body")).to_contain_text("004")
    elif name == "about":
        p.locator(".page-picker").first.select_option("2")
        expect(p.locator("body")).to_contain_text("Release 5")
    elif name == "logs":
        p.set_viewport_size(dict(width=320, height=820))
        buttons = p.locator("app-logs button")
        expect(buttons).to_have_count(2)
        check(buttons.evaluate_all("buttons => buttons.every(b => b.offsetWidth && b.getBoundingClientRect().right <= innerWidth)"), "Logs: action hors écran à 320px")
        expect(p.locator("app-logs")).to_contain_text("LAB INFO")
        p.locator("app-logs select").select_option("ERROR")
        expect(p.locator("app-logs")).not_to_contain_text("LAB INFO")
        expect(p.locator("app-logs")).to_contain_text("LAB ERROR")
    elif name == "scan-history":
        rows = p.locator(".history-table tbody tr")
        expect(rows).to_have_count(2)
        p.locator(".filter-btn").nth(1).click()
        expect(rows).to_have_count(1)
        p.locator(".filter-btn").first.click()
        expect(rows).to_have_count(2)
    else:
        section = name.split("/")[1]
        form = p.locator(".tab-content")
        expect(form).to_be_visible()
        if section in ["tmdb", "tvdb", "emby", "jellyfin", "radarr", "sonarr", "plex"]:
            if section == "plex":
                form.locator("button.btn-outline-primary").first.click()
            field = form.locator("input[type=password]").first
            field.fill("LAB-DEMO")
            toggle = field.locator("..").locator("button").first
            toggle.click()
            expect(form.locator("input[type=text]").last).to_have_value("LAB-DEMO")
            form.locator("input[type=text]").last.locator("..").locator("button").first.click()
            expect(form.locator("input[type=password]").first).to_have_value("LAB-DEMO")
        elif section == "imdb":
            p.locator("#imdbDatasetUrl").fill("https://fixture.invalid/data.gz")
            expect(p.locator("#imdbDatasetUrl")).to_have_value("https://fixture.invalid/data.gz")
        elif section == "schedule":
            expect(p.locator("app-schedule-history")).to_contain_text("Completed with warnings")
            expect(p.locator("app-episode-run-summary").first).to_contain_text("1 of 2 TV shows verified")
            p.locator("#scan-schedules-tab").click()
            expect(p.locator("#scan-schedules-panel")).to_be_visible()
            p.locator("#scan-history-tab").click()
            expect(p.locator("#scan-history-panel")).to_be_visible()
        elif section == "notifications":
            p.locator("#emailEnabled").check()
            expect(p.locator("#emailSmtpSecurity")).to_be_visible()
            p.locator("#emailSmtpSecurity").select_option("starttls")
            expect(p.locator("#emailSmtpSecurity")).to_have_value("starttls")
        elif section == "updates":
            expect(form.locator("#update-channel")).to_be_visible()
            form.locator("#update-channel").select_option("develop")
            expect(form).to_contain_text("aaaaaaa")
        elif section == "user-preferences":
            langs = form.locator("select").filter(has=p.locator("option[value=fr]")).first
            langs.select_option("fr")
            expect(langs).to_have_value("fr")
            before = form.locator("button.btn-success").inner_text()
            with p.expect_response(
                lambda r: r.url.endswith("/api/preferences") and r.request.method == "POST"
            ) as res:
                form.locator("button.btn-success").click()
            check(res.value.json().get("language") == "fr", "préférence non enregistrée")
            p.reload()
            expect(langs).to_have_value("fr")
            expect(form.locator("button.btn-success")).not_to_have_text(before)
        else:
            raise AssertionError("section sans scénario")
    for w in widths:
        p.set_viewport_size(dict(width=w, height=820))
        diff = p.evaluate("document.documentElement.scrollWidth - innerWidth")
        if diff > 1:
            problem = p.evaluate(
                """() => [...document.querySelectorAll('body *')].filter(e=>e.getBoundingClientRect().right>innerWidth+2 && e.offsetWidth>0).slice(-4).map(e=>[e.tagName,e.id,e.className].join('.'))"""
            )
            raise AssertionError(f"débordement horizontal de {diff}px à {w}px {problem}")
        if w in (390, 1440) and report:
            images.append(
                (f"{name} / {w}px", snapshot(p, type="jpeg", quality=78, animations="disabled"))
            )
    if name.startswith("settings/"):
        p.set_viewport_size(dict(width=390, height=812))
        menu = p.locator("#settings-section")
        expect(menu).to_be_visible()
        next_section = SETTINGS[(SETTINGS.index(section) + 1) % len(SETTINGS)]
        menu.select_option(next_section)
        expect(p).to_have_url(re.compile("/settings/" + next_section + "$"))
    log("OK", name, "interaction et affichage")


def check_sort_spacing(p, name):
    arrow = p.locator("button.result-direction").first
    filters = p.locator("button.rating-filter-button").first
    a, b = arrow.bounding_box(), filters.bounding_box()
    label = f"{name} / {p.viewport_size['width']}px"
    check(a and b, f"{label} missing sort or filter button")
    check(
        a["x"] + a["width"] <= b["x"] or a["y"] + a["height"] <= b["y"],
        f"{label} sort direction overlaps filters",
    )


def exports_and_sort(p, name):
    import csv
    import xml.etree.ElementTree as ET
    import zipfile

    links = p.locator(".table-movie-link")
    expect(links).to_have_count(50)
    for idx, kind in enumerate(("csv", "xlsx")):
        p.locator("app-recommended [toolbar-actions] .dropdown-toggle").first.click()
        with p.expect_download() as save:
            p.locator("app-recommended [toolbar-actions] .dropdown-item").nth(idx).click()
        item = save.value
        check(item.suggested_filename.endswith("." + kind), "extension inattendue")
        if kind == "csv":
            with item.path().open(encoding="utf-8-sig", newline="") as f:
                records = list(csv.reader(f))
            check(len(records) == 52 and "Cinéma" in str(records[1:]), "contenu CSV incomplet")
        else:
            with zipfile.ZipFile(item.path()) as doc:
                sheet = ET.fromstring(doc.read("xl/worksheets/sheet1.xml"))
                check(len(sheet.findall(".//{*}row")) == 52, "contenu XLSX incomplet")
        item.delete()
    # Le sélecteur global et les en-têtes sont deux chemins distincts.
    before = links.all_inner_texts()
    p.locator("button[data-sort=year]").first.click()
    after = links.all_inner_texts()
    if after == before:
        issue("170-tri", name + " : clic sur Année sans effet sur la liste alternée")
    field = p.locator("select.result-sort").first
    field.select_option("year")
    arrow = p.locator("button.result-direction").first
    check_sort_spacing(p, name)
    for _ in range(2):
        descending = arrow.inner_text().strip() == "↓"
        years = [2020 - int(t[:3]) % 20 for t in links.all_inner_texts()]
        wanted = sorted([2020 - i % 20 for i in range(1, 52)], reverse=descending)
        check(years == wanted[:50], "tri global avant pagination")
        p.locator(".page-picker").first.select_option("2")
        expect(links).to_have_count(1)
        check(2020 - int(links.first.inner_text()[:3]) % 20 == wanted[-1], "dernière ligne du tri")
        p.locator(".page-picker").first.select_option("1")
        expect(links).to_have_count(50)
        arrow.click()
    field.select_option("name")
    if arrow.inner_text().strip() == "↓":
        arrow.click()
    labels = links.all_inner_texts()
    check(labels == sorted(labels), "retour au tri par titre")
    click_tab(p, "Cards")
    expect(links).to_have_count(0)
    click_tab(p, "Table")
    expect(links).to_have_count(50)
    p.reload()
    expect(links).to_have_count(50)
    log("OK", name, "exports CSV/XLSX, tri, affichage mémorisé")



def shared(p, name):
    first, other = ("Films", "Films animés") if name == "movies" else ("Séries", "Séries animées")
    click_tab(p, "Exclusions")
    links = p.locator(".table-movie-link")
    expect(links).to_have_count(50)
    p.locator(".page-picker").first.select_option("2")
    expect(p.locator("body")).to_contain_text("Library information unavailable")
    p.locator(".rating-filter-button").click()
    p.locator("select.result-library").select_option(label=first)
    p.locator(".page-picker").first.select_option("1")
    expect(links).to_have_count(50)
    p.locator(".result-row-actions button").first.click()
    msg = p.locator(".modal-message")
    expect(msg).to_contain_text(other)
    p.locator(".btn-cancel").click()
    p.locator(".collection-ignore-btn").first.click()
    for part in ("51", "Alpha", other):
        expect(msg).to_contain_text(part)
    with p.expect_response(lambda r: r.request.method == "DELETE" and "/ignored" in r.url) as pick:
        p.locator(".btn-confirm").click()
    reply = pick.value
    ids = reply.request.post_data_json["tvdbIds" if name == "tvdb" else "tmdbIds"]
    check(sorted(ids) == list(range(52, 103)), "Périmètre incorrect de restauration")
    check(reply.json()["ignored"] == [1, 2, 999], "Exclusions non ciblées modifiées")
    expect(links).to_have_count(0)
    log("OK", name, "51 restaurations sur deux pages et trois exclusions préservées")


def history_fr(p, name):
    row = p.locator(".history-table tbody tr").first
    expect(row).to_contain_text("Terminée avec des avertissements")
    expect(row).to_contain_text("1 sur 2")
    expect(row).to_contain_text("1 série n’a pas pu être vérifiée")
    if "TV episodes" in row.inner_text():
        issue("historique-fr", "Type de scan en anglais dans le tableau français")
    for w in widths:
        p.set_viewport_size(dict(width=w, height=820))
        p.evaluate("() => document.fonts.ready.then(()=>true)")
        row.evaluate("e=>e.scrollIntoView({block:'center'})")
        check(p.evaluate("document.documentElement.scrollWidth <= innerWidth+1"), "page trop large")
        diff = row.evaluate("e=>{const box=e.closest('table').parentElement; return box.scrollWidth-box.clientWidth}")
        if diff > 1:
            issue("historique-mobile", f"Tableau FR à {w}px, défilement interne de {diff}px")
        if report and w in (320, 390, 1440):
            images.append((f"Historique planifié FR / {w}px", snapshot(p, type="jpeg", quality=78, animations="disabled")))
    log("OK", name, "avertissement en français et mesure du tableau")


def tv_audio_demo(p,name):
    profile=p.locator("#audio-profile")
    expect(profile).to_have_value("sample")
    pagers=p.locator(".page-picker")
    shows=p.locator(".audio-group-table-row")
    seasons=p.locator(".audio-season-row")
    episodes=p.locator(".audio-episodes .audio-item")
    tabs=p.locator("[aria-controls=audio-advanced-filters]")
    expect(pagers).to_have_count(2)
    expect(p.locator(".audio-shows thead")).to_have_count(1)
    def snap(label):
        for width in (320,375,390,575,576,767,768,900,991,992,1024,1280,1440,1920):
            p.set_viewport_size(dict(width=width,height=1000))
            p.evaluate("() => document.fonts.ready.then(()=>true)")
            p.locator("#audio-results").evaluate("e=>e.scrollIntoView({block:'start'})")
            check(p.evaluate("document.documentElement.scrollWidth <= innerWidth+1"),f"{label} document {width}")
            bad=p.locator(".audio-table-wrap,.audio-shows .btn,.audio-row-actions,.audio-results-toolbar,.audio-table-title,.audio-group-toggle,.audio-unavailable,.audio-season-toggle").evaluate_all("aa=>aa.filter(e=>e.clientWidth && e.scrollWidth>e.clientWidth+1).map(e=>[e.className,e.scrollWidth,e.clientWidth]).slice(0,4)")
            check(not bad,f"{label} {width} {bad}")
            if width>=992:
                check(p.locator(".audio-shows thead .audio-library-cell").first.evaluate("e=>(()=>{let r=document.createRange(); r.selectNodeContents(e); return r.getClientRects().length===1})()"),f"{label} {width} colonne bibliothèque")
            if episodes.count() and width < 992:
                indent=episodes.first.evaluate("row=>row.querySelector('strong').getBoundingClientRect().left-row.getBoundingClientRect().left")
                check(indent>=30,f"{label} {width} retrait épisode {indent}")
            if report and width in (320,390,768,1440):
                images.append((f"{name} / {label} / {width}px",snapshot(p, type="jpeg",quality=90,animations="disabled")))
    expect(shows.first).to_contain_text("Breaking Bad")
    shows.first.locator(".audio-group-toggle").press("Enter")
    expect(seasons.first.locator(".audio-status-badge")).to_have_text("Problèmes")
    seasons.first.locator(".audio-season-toggle").press("Space")
    expect(episodes).to_have_count(2)
    expect(episodes.first).to_contain_text("Conforme")
    expect(episodes.last).to_contain_text("S01E02")
    expect(episodes.last).to_contain_text("français")
    expect(shows).to_have_count(50)
    snap("Saisons")
    p.locator(".audio-grouping button").last.click()
    expect(p.locator(".audio-flat .audio-item")).to_have_count(50)
    expect(p.locator(".audio-flat .audio-membership").first).to_be_visible()
    p.locator(".audio-grouping button").first.click()
    expect(episodes).to_have_count(2)
    p.get_by_role("button",name="Cartes",exact=True).click()
    expect(p.locator(".audio-group-expanded .audio-item")).to_have_count(2)
    p.get_by_role("button",name="Tableau",exact=True).click()
    expect(episodes).to_have_count(2)
    tabs.click()
    snap("Filtres")
    tabs.click()
    pagers.last.select_option("2")
    expect(pagers.first).to_have_value("2")
    if report:
        pagers.last.evaluate("e=>e.closest('nav').scrollIntoView({block:'end'})")
        images.append(("audio-tv / Fin / 1440px",snapshot(p, type="jpeg",quality=90,animations="disabled")))
    click_tab(p,"Exclusions")
    expect(pagers.first).to_be_disabled()
    expect(pagers.last).to_be_disabled()
    shows.first.locator(".audio-group-toggle").click()
    seasons.first.locator(".audio-season-toggle").click()
    expect(episodes).to_have_count(2)
    expect(seasons.nth(1)).to_contain_text("Rétablir la saison")
    snap("Règles")
    p.set_viewport_size(dict(width=320,height=810))
    seasons.nth(1).locator("td button").click()
    p.locator("dialog[open] .btn-confirm").click()
    expect(seasons).to_have_count(1)
    expect(episodes).to_have_count(2)
    episodes.first.locator(".audio-action-cell button").click()
    p.locator("dialog[open] .btn-confirm").click()
    expect(episodes).to_have_count(1)
    expect(episodes.first).to_contain_text("S01E04")
    shows.filter(has_text="Stranger Things").locator(".audio-action-cell button").click()
    p.locator("dialog[open] .btn-confirm").click()
    expect(shows).to_have_count(2)
    click_tab(p,"Résultats")
    expect(pagers.first).to_have_value("2")
    pagers.first.select_option("1")
    search=p.locator("#audio-query")
    search.fill("Ce jour-là")
    expect(shows).to_have_count(1)
    shows.first.locator(".audio-group-toggle").click()
    seasons.first.locator(".audio-season-toggle").click()
    expect(episodes.first).to_contain_text("À vérifier")
    snap("Piste inconnue")
    search.fill("")
    tabs.click()
    p.locator("#audio-advanced-filters input[type=checkbox]").last.check()
    expect(shows.filter(has_text="Breaking Bad")).to_have_count(1)
    expect(shows.filter(has_text="Titans")).to_have_count(0)
    profile.select_option("original")
    click_tab(p,"Exclusions")
    expect(shows).to_have_count(1)
    expect(shows.first).to_contain_text("Titans")
    log("OK audio séries, deux profils, 14 largeurs, double pagination, recherche, incohérences, restauration isolée aux trois niveaux")

def audio_demo(p,name):
    profile=p.locator("#audio-profile")
    expect(profile).to_have_value("sample")
    pagers=p.locator(".page-picker")
    movies=p.locator(".audio-movies .audio-item")
    heads=p.locator(".audio-collection")
    expect(pagers).to_have_count(2)
    expect(heads.first).to_contain_text("Dune")
    expect(heads.nth(1)).to_contain_text("2 bibliothèques")
    expect(p.locator(".audio-movies thead")).to_have_count(1)
    def snap(label):
        for width in (320,375,390,575,576,767,768,900,991,992,1024,1280,1440,1920):
            p.set_viewport_size(dict(width=width,height=1000))
            p.evaluate("() => document.fonts.ready.then(()=>true)")
            p.locator("#audio-results").evaluate("e=>e.scrollIntoView({block:'start'})")
            check(p.evaluate("document.documentElement.scrollWidth <= innerWidth+1"),f"{label} document {width}")
            bad=p.locator(".audio-table-wrap,.audio-collection-heading,.audio-movies .btn,.audio-row-actions,.audio-results-toolbar,.audio-table-title,.audio-group-toggle,.audio-unavailable").evaluate_all("aa=>aa.filter(e=>e.clientWidth && e.scrollWidth>e.clientWidth+1).map(e=>[e.className,e.scrollWidth,e.clientWidth]).slice(0,4)")
            check(not bad,f"{label} {width} {bad}")
            if report and width in (320,390,768,1440):
                images.append((f"{name} / {label} / {width}px",snapshot(p, type="jpeg",quality=90,animations="disabled")))
    snap("Collections")
    heads.first.locator(".audio-group-toggle").press("Enter")
    expect(heads.first.locator(".audio-group-toggle")).to_have_attribute("aria-expanded","false")
    heads.first.locator(".audio-group-toggle").press("Space")
    version=p.locator(".audio-versions").first
    version.locator("summary").click()
    expect(version).to_contain_text("2160")
    version.locator("summary").click()
    heads.nth(1).locator(".btn-outline-warning").click()
    expect(p.locator("dialog[open]")).to_contain_text("Films animés")
    p.keyboard.press("Escape")
    expect(heads).to_have_count(4)
    expect(movies.filter(has_text="Spotlight")).to_have_count(0)
    expect(pagers.first).to_be_disabled()
    p.locator(".audio-grouping button").nth(1).click()
    expect(movies).to_have_count(50)
    expect(movies.filter(has_text="Spotlight")).to_have_count(1)
    expect(pagers.first).to_be_disabled()
    p.locator(".audio-grouping button").last.click()
    expect(movies.filter(has_text="Spotlight")).to_have_count(1)
    pagers.last.select_option("2")
    expect(pagers.first).to_have_value("2")
    if report:
        pagers.last.evaluate("e=>e.closest('nav').scrollIntoView({block:'end'})")
        images.append(("audio-movies / Fin / 1440px",snapshot(p, type="jpeg",quality=90,animations="disabled")))
    click_tab(p,"Exclusions")
    expect(pagers.first).to_be_disabled()
    expect(movies).to_have_count(6)
    expect(p.locator(".audio-unavailable")).to_contain_text("Voyage oublié")
    snap("Exclusions groupées")
    advanced=p.locator("[aria-controls=audio-advanced-filters]")
    advanced.click()
    grouped=p.locator(".audio-grouping button").last
    grouped.click()
    expect(grouped).to_have_attribute('aria-pressed','true')
    advanced.click()
    expect(heads).to_have_count(0)
    snap("Héritage")
    inherited=movies.filter(has_text="Tron").first
    inherited.locator("button").click()
    expect(p.locator("dialog[open]")).to_contain_text("2 films")
    p.keyboard.press("Escape")
    expect(movies).to_have_count(6)
    click_tab(p,"Résultats")
    expect(pagers.first).to_have_value("2")
    pagers.first.select_option("1")
    advanced.click()
    snap("Filtres")
    grouped.click()
    expect(grouped).to_have_attribute('aria-pressed','true')
    advanced.click()
    snap("Films")
    click_tab(p,"Exclusions")
    inherited.locator("button").click()
    p.locator("dialog .btn-confirm").click()
    expect(movies).to_have_count(4)
    profile.select_option("original")
    expect(heads.first).to_contain_text("Spider-Man")
    click_tab(p,"Exclusions")
    expect(heads.first).to_contain_text("Dune")
    log("OK audio films, deux profils, 14 largeurs, héritage, annulation et restauration, pagination")

def episodes_demo(p,name):
    pagers=p.locator(".page-picker")
    rows=p.locator(".show-row")
    expect(rows).to_have_count(50)
    expect(pagers).to_have_count(2)
    expect(rows.first).to_contain_text("Breaking Bad")
    import csv, zipfile
    def export(index):
        p.locator(".episode-results .dropdown-toggle").click()
        with p.expect_download() as download:
            p.locator(".episode-results .dropdown-item").nth(index).click()
        return download.value.path()
    with open(export(0), encoding="utf-8-sig") as file:
        episodes_export=list(csv.DictReader(file))
    check(len(episodes_export)==56, "export CSV incomplet")
    with zipfile.ZipFile(export(1)) as workbook:
        check(workbook.read("xl/worksheets/sheet1.xml").count(b"<row ")==57, "export Excel incomplet")
    p.locator(".rating-filter-button").click()
    p.locator("#episode-sort").select_option("episodes")
    p.locator(".episode-sort button").click()
    p.locator("#episode-year").select_option("2008")
    expect(rows).to_have_count(1)
    with open(export(0), encoding="utf-8-sig") as file:
        filtered=list(csv.DictReader(file))
    check(len(filtered)==2 and all(r["Year"]=="2008" for r in filtered), "filtre export épisodes")
    p.locator(".reset-filters").click()
    p.locator("#episode-sort").select_option("default")
    p.locator(".rating-filter-button").click()
    expect(rows).to_have_count(50)
    def snap(label):
        for width in (320,375,390,575,576,767,768,900,991,992,1024,1280,1440,1920):
            p.set_viewport_size(dict(width=width,height=1000))
            p.evaluate("() => document.fonts.ready.then(()=>true)")
            p.locator(".episode-results").evaluate("e=>e.scrollIntoView({block:'start'})")
            check(p.evaluate("document.documentElement.scrollWidth <= innerWidth+1"),f"document {width}")
            bad=p.locator(".show-list,.episode-action,.season-action,.show-action,.show-toggle,.episode-status-filter,.episode-details,.episode-results .btn").evaluate_all("aa=>aa.filter(e=>e.scrollWidth>e.clientWidth+1).map(e=>[e.className,e.scrollWidth,e.clientWidth]).slice(0,4)")
            check(not bad,f"{label} {width} {bad}")
            if width<768:
                following=p.locator(".show-open + tr + .show-row")
                check(following.count()==(2 if label=="Saison exclue" else 1) and following.evaluate_all("rows=>rows.every(e=>parseFloat(getComputedStyle(e).borderTopWidth)===15 && getComputedStyle(e).borderTopStyle!='none')"),f"{label} {width} séparation entre séries")
                if label!="Saison exclue":
                    status=p.locator(".season-episodes tr").first.locator("td:first-child span:not(.episode-number):visible,td:nth-child(3):visible span")
                    check(status.count()==1 and status.evaluate("e=>e.getClientRects().length===1"),f"{label} {width} statut coupé")
            if report and width in (320,390,576,767,768,1440):
                images.append((f"episodes / {label} / {width}px",snapshot(p, type="jpeg",quality=90,animations="disabled")))
    rows.first.locator(".show-toggle").press("Enter")
    p.locator(".season-toggle").first.press("Space")
    expect(p.locator(".episode-number").first).to_have_text("S01E02")
    expect(rows).to_have_count(50)
    tabs=p.locator(".episode-results .episode-view")
    expect(tabs).to_have_count(3)
    tabs.first.click()
    expect(p.locator(".episode-number")).to_have_count(3)
    tabs.last.click()
    expect(p.locator(".episode-number")).to_have_count(2)
    snap("Saisons")
    pagers.last.select_option("2")
    expect(pagers.first).to_have_value("2")
    expect(rows).to_have_count(5)
    if report:
        pagers.last.evaluate("e=>e.closest('nav').scrollIntoView({block:'end'})")
        images.append(("episodes / Fin / 1440px",snapshot(p, type="jpeg",quality=90,animations="disabled")))
    click_tab(p,"Exclusions")
    expect(rows).to_have_count(3)
    expect(pagers.last).to_be_disabled()
    expect(pagers.first).to_be_disabled()
    rows.first.locator(".show-toggle").click()
    p.locator(".season-toggle").first.click()
    expect(p.locator(".episode-number").first).to_have_text("S02E01")
    expect(p.locator(".show-table .episode-view")).to_have_count(0)
    expect(tabs).to_have_count(3)
    snap("Règles")
    p.set_viewport_size(dict(width=320,height=810))
    p.locator(".episode-action button").first.click()
    p.locator("dialog[open] .btn-confirm").click()
    expect(p.locator(".episode-number")).to_have_count(1)
    expect(p.locator(".episode-number")).to_have_text("S02E02")
    rows.nth(1).locator(".show-toggle").click()
    snap("Saison exclue")
    p.locator(".season-action button").click()
    p.locator("dialog[open] .btn-confirm").click()
    expect(rows).to_have_count(2)
    rows.last.locator(".show-action button").click()
    p.locator("dialog[open] .btn-confirm").click()
    expect(rows).to_have_count(1)
    click_tab(p,"Manquants")
    expect(pagers.last).to_have_value("2")
    pagers.first.select_option("1")
    expect(pagers.last).to_have_value("1")
    p.locator(".rating-filter-button").click()
    p.locator("#include-specials").check()
    rows.nth(1).locator(".show-toggle").click()
    expect(p.locator(".season-toggle")).to_have_count(3)
    log("OK épisodes, 14 largeurs, double pagination, restauration isolée, saison et série, spéciaux")

def series_demo(p,name):
    links=p.locator(".table-movie-link")
    sections=p.locator(".result-section")
    pagers=p.locator(".page-picker")
    source="Recommandé à partir de Breaking Bad" if name=="tmdb" else "Franchise · Breaking Bad"
    expect(links).to_have_count(50)
    expect(sections.first).to_contain_text(source)
    p.locator(".rating-filter-button").click()
    group=p.locator("#recSeriesGroup")
    group.select_option(label=next(label for label in group.locator("option").all_text_contents() if "Breaking Bad" in label))
    p.locator("#recSeriesYear").select_option("2015")
    expect(links).to_have_count(1)
    expect(links.first).to_contain_text("Better Call Saul")
    p.locator(".reset-filters").click()
    expect(links).to_have_count(50)
    p.locator(".rating-filter-button").click()
    expect(p.locator(".result-table thead")).to_have_count(1)
    expect(pagers).to_have_count(2)
    expect(p.locator(".result-sort option:checked")).to_have_text("Série source" if name=="tmdb" else "Franchise")
    expect(p.locator(".result-table tbody").first).to_contain_text("Better Call Saul")
    expect(p.locator(".result-libraries").first).to_contain_text("Séries · "+("TMDB" if name=="tmdb" else "TheTVDB"))
    expect(p.locator(".result-table tbody").nth(1)).to_contain_text("Tony & Ziva")
    p.wait_for_function("document.querySelector('.result-row-poster img').naturalWidth>0")
    def capture_demo(label):
        for width in (320,375,390,575,576,767,768,900,991,992,1024,1280,1440,1920):
            p.set_viewport_size(dict(width=width,height=890))
            p.evaluate("() => document.fonts.ready.then(()=>true)")
            pagers.first.evaluate("e=>e.closest('nav').scrollIntoView({block:'start'})")
            check(p.evaluate("document.documentElement.scrollWidth <= innerWidth+1"),f"document {width}")
            bad=p.locator(".result-table-wrap,.result-row-actions,.result-section,.collection-table-toggle,.result-row-title,.collection-ignore-btn").evaluate_all("aa=>aa.filter(e=>e.scrollWidth>e.clientWidth+1).map(e=>[e.className,e.scrollWidth,e.clientWidth]).slice(0,4)")
            check(not bad,f"{label} {width} {bad}")
            if report and width in (320,390,768,1440):
                images.append((f"{name} / {label} / {width}px",snapshot(p, type="jpeg",quality=90,animations="disabled")))
    capture_demo("Séries")
    sections.first.locator(".collection-ignore-btn").click()
    expect(p.locator(".modal-message")).to_contain_text("Breaking Bad")
    p.locator(".btn-cancel").click()
    pagers.last.select_option("2")
    expect(pagers.first).to_have_value("2")
    if report:
        pagers.last.evaluate("e=>e.closest('nav').scrollIntoView({block:'end'})")
        images.append((f"{name} / Fin / 1440px",snapshot(p, type="jpeg",quality=90,animations="disabled")))
    pagers.first.select_option("1")
    click_tab(p,"Exclusions")
    expect(links).to_have_count(3)
    expect(sections.first).to_contain_text("NCIS")
    capture_demo("Exclusions groupées")
    p.locator(".result-sort").first.select_option("year")
    capture_demo("Restauration")
    click_tab(p,"Manquants")
    expect(links).to_have_count(50)
    expect(sections).to_have_count(0)
    expect(p.locator(".result-group-name")).to_have_count(50)
    capture_demo("Tri global")
    log(f"OK {name} groupes, tri global, exclusions, double pagination, 14 largeurs")

def collections_demo(p, name):
    links=p.locator(".table-movie-link")
    sections=p.locator(".result-section")
    pagers=p.locator(".page-picker")
    expect(links).to_have_count(50)
    expect(sections.first).to_contain_text("2 titres")
    expect(p.locator(".result-table tbody").nth(1)).to_contain_text("Conjuring 2")
    expect(pagers).to_have_count(2)
    expect(p.locator(".result-sort option:checked")).to_have_text("Collection")
    expect(sections.first).to_contain_text("Alien")
    expect(sections.locator("img")).to_have_count(0)
    expect(p.locator(".result-table tbody").first).to_contain_text("Aliens, le retour")
    expect(p.locator(".result-table tbody").first).not_to_contain_text("Conjuring")
    p.wait_for_function("document.querySelector('.result-row-poster img').naturalWidth>0")
    def capture_demo(label):
        for width in (320,375,390,575,576,767,768,900,991,992,1024,1280,1440,1920):
            p.set_viewport_size(dict(width=width,height=890))
            p.evaluate("() => document.fonts.ready.then(()=>true)")
            pagers.first.evaluate("e=>e.closest('nav').scrollIntoView({block:'start'})")
            check(p.evaluate("document.documentElement.scrollWidth <= innerWidth+1"),f"document {width}")
            bad=p.locator(".result-table-wrap,.result-row-actions,.result-section,.collection-table-toggle,.result-row-title,.collection-ignore-btn").evaluate_all("aa=>aa.filter(e=>e.scrollWidth>e.clientWidth+1).map(e=>[e.className,e.scrollWidth,e.clientWidth]).slice(0,4)")
            check(not bad,f"{label} {width} {bad}")
            if report and width in (320,390,768,1440):
                images.append((f"movies / {label} / {width}px",snapshot(p, type="jpeg",quality=90,animations="disabled")))
    capture_demo("Collections")
    toggles=p.locator(".collection-table-toggle")
    toggles.first.press("Enter")
    expect(toggles.first).to_have_attribute("aria-expanded","false")
    sections.first.locator(".collection-ignore-btn").click()
    expect(p.locator(".modal-message")).to_contain_text("Alien")
    p.locator(".btn-cancel").click()
    expect(toggles.first).to_have_attribute("aria-expanded","false")
    toggles.first.press("Space")
    pagers.last.select_option("2")
    expect(pagers.first).to_have_value("2")
    expect(links).to_have_count(3)
    expect(sections.first).to_contain_text("Star Wars")
    expect(sections.first).to_contain_text("8 titres")
    if report:
        pagers.last.evaluate("e=>e.closest('nav').scrollIntoView({block:'end'})")
        images.append(("movies / Fin / 1440px",snapshot(p, type="jpeg",quality=90,animations="disabled")))
    pagers.first.select_option("1")
    click_tab(p,"Exclusions")
    expect(sections.first).to_contain_text("Alien")
    capture_demo("Exclusions groupées")
    p.locator(".result-sort").first.select_option("year")
    expect(p.locator(".result-row-actions .collection-ignore-btn").first).to_have_text("Rétablir la collection")
    capture_demo("Restauration")
    click_tab(p,"Manquants")
    expect(links).to_have_count(50)
    expect(sections).to_have_count(0)
    expect(p.locator(".result-row-actions .collection-ignore-btn").first).to_have_text("Exclure la collection")
    expect(p.locator(".result-row-title").first).to_contain_text("Bibliothèque")
    capture_demo("Tri global")
    log("OK collections, tri global, exclusions, double pagination, 14 largeurs")

def check_confirmation(p, name):
    """Check cancellation before any exclusion write, including keyboard focus."""
    writes = []

    def record(request):
        if request.method in ("POST", "PUT", "DELETE", "PATCH") and any(
            part in request.url for part in ("/ignored", "/exclusions")
        ):
            writes.append(request.method)

    expect(p.locator(".page-picker").first).to_be_visible()
    p.on("request", record)
    if not name.startswith("audio-"):
        expect(p.locator("body")).to_contain_text(re.compile(r"Dernière vérification\s+2 janv\. 2026"))
    if name in ("movies", "tvdb"):
        expect(p.locator(".advanced-toggle")).to_contain_text("Options d’analyse")

    for excluded in (False, True):
        if excluded:
            click_tab(p, "Exclusions")
        action = r"^(Rétablir|Tout rétablir|Restaurer)" if excluded else r"^(Exclure|Tout exclure)"
        for mode in ("Tableau", "Cartes"):
            p.get_by_role("button", name=mode, exact=True).first.click()
            trigger = p.get_by_role("button", name=re.compile(action, re.I)).first
            dialog = p.locator("dialog[open]")
            for width in (390, 1440):
                p.set_viewport_size(dict(width=width, height=820))
                trigger.press("Enter")
                expect(dialog).to_be_visible()
                expect(dialog.locator(".modal-message")).not_to_be_empty()
                cancel = dialog.get_by_role("button", name="Annuler", exact=True)
                expect(cancel).to_be_focused()
                check(dialog.evaluate("e => e.scrollWidth <= e.clientWidth + 1"), "Confirmation tronquée")
                if report and not excluded and mode == "Tableau" and width == 390:
                    images.append((f"{name} / Confirmation / 390px", snapshot(p, type="jpeg", quality=86)))
                p.keyboard.press("Tab")
                expect(dialog.locator(".btn-confirm")).to_be_focused()
                if width == 390:
                    p.keyboard.press("Escape")
                else:
                    p.mouse.click(2, 2)
                expect(dialog).to_have_count(0)
                expect(trigger).to_be_focused()
                check(not writes, f"Écriture après annulation sur {name} en {mode}")
    if name == "audio-movies":
        click_tab(p, "Résultats")
        p.locator("#audio-query").fill("Deuxième")
        poster = p.locator(".audio-group-toggle img")
        expect(poster).to_have_count(1)
        for _ in range(2):
            poster.scroll_into_view_if_needed()
            poster.evaluate("e => e.decode()")
            expect(poster).to_be_visible()
            p.locator(".audio-group-toggle").first.click()
    log("OK", name, "confirmations en français, focus, annulation et retour au déclencheur")


CONTROL_WIDTHS = (320, 375, 390, 427, 575, 576, 767, 768, 900, 1024, 1280, 1440, 1920)


def check_select_width(locator, context):
    """Measure the selected text with the rendered font, excluding the arrow padding."""
    failure = locator.evaluate("""async el => {
        await document.fonts.ready;
        const css = getComputedStyle(el);
        const ctx = document.createElement('canvas').getContext('2d');
        ctx.font = css.font;
        const label = el.selectedOptions[0]?.text.trim();
        const available = el.clientWidth - parseFloat(css.paddingLeft) - parseFloat(css.paddingRight);
        const bounds = el.getBoundingClientRect();
        if (bounds.left < -1 || bounds.right > innerWidth + 1 ||
            document.documentElement.scrollWidth > innerWidth + 1) return 'débordement horizontal';
        if (!label || ctx.measureText(label).width > available + 1) return 'libellé tronqué : ' + label;
    }""")
    check(not failure, f"{context} : {failure}")


def control_snapshot(locator, label):
    if report:
        locator.evaluate("el => el.scrollIntoView({block: 'center', behavior: 'instant'})")
        wait_for_render(locator.page)
        images.append((label, locator.screenshot(type="jpeg", quality=90, animations="disabled")))


def library_filters(p, name):
    expect(p.locator(".page-picker").first).to_be_visible()
    library = p.locator("#audio-result-library, #recLibrary, #episode-library")
    for tab in ("Résultats", "Exclusions"):
        if tab == "Exclusions":
            click_tab(p, tab)
        if not library.is_visible():
            p.locator("button.rating-filter-button[aria-expanded=false], "
                      "button[aria-controls=audio-advanced-filters][aria-expanded=false]").first.click()
        expect(library).to_be_visible()
        expect(library.locator("option:checked")).to_have_text("Toutes")
        for width in CONTROL_WIDTHS:
            p.set_viewport_size(dict(width=width, height=820))
            label = f"{name} / Bibliothèque {tab} / {width}px"
            check_select_width(library, label)
            if width == 320:
                control_snapshot(library.locator(".."), label)
        p.set_viewport_size(dict(width=390, height=820))
        expect(library.locator("option").nth(1)).to_be_attached()
        library.select_option(index=1)
        expect(library).to_have_attribute("title", library.locator("option:checked").inner_text())
        library.select_option(value="")
        expect(library).to_have_attribute("title", "Toutes les bibliothèques analysées")
    log("OK", name, "bibliothèques, sélection et retour à Toutes")


def dropdown_options(p, name):
    expect(p.locator(".page-picker").first).to_be_visible()
    audio = name.startswith("audio-")
    selectors = ("#audio-view", "#audio-sort") if audio else (".result-sort",)
    count = 0
    for width in (*CONTROL_WIDTHS, 360, 361, 420, 421):
        p.set_viewport_size(dict(width=width, height=820))
        if name in ("movies", "tmdb", "tvdb"):
            check_sort_spacing(p, name)
        for selector in (*selectors, "#audio-profile") if audio else selectors:
            field = p.locator(selector)
            label = f"{name} / {selector} / {width}px"
            check_select_width(field, label)
            if width == 320 and selector != "#audio-view":
                control_snapshot(field.locator(".."), label)
    p.set_viewport_size(dict(width=320, height=820))
    for selector in selectors:
        field = p.locator(selector)
        options = field.locator("option:not(:disabled)").evaluate_all("aa => aa.map(o => o.value)")
        check(bool(options), f"{name} {selector} vide")
        for value in options:
            field.select_option(value=value)
            expect(field).to_have_value(value)
            check_select_width(field, f"{name} {selector} {value} à 320px")
            count += 1
    log("OK", name, count, "options de tri et d’affichage")


def season_actions(p, name):
    expect(p.locator(".page-picker").first).to_be_visible()
    for tab, action in (("Résultats", "Exclure la saison"), ("Exclusions", "Rétablir la saison")):
        if tab == "Exclusions":
            click_tab(p, tab)
        for mode in ("Tableau", "Cartes"):
            p.get_by_role("button", name=mode, exact=True).first.click()
            group = p.locator(".audio-group-toggle").first
            if group.get_attribute("aria-expanded") == "false":
                group.click()
            row = p.locator(".audio-season-row:has(td button)").first
            button = row.locator("td button")
            toggle = row.locator(".audio-season-toggle")
            expect(button).to_have_text(action)
            for width in (320, 375, 390, 427, 480, 575, 576, 767, 768, 900, 991, 992, 1440):
                p.set_viewport_size(dict(width=width, height=820))
                label = f"{name} / {mode} {action} / {width}px"
                check(button.evaluate("""b => {
                    const range = document.createRange();
                    range.selectNodeContents(b);
                    const th = b.closest('tr').querySelector('th').getBoundingClientRect();
                    const box = b.getBoundingClientRect();
                    return range.getClientRects().length === 1 && b.scrollWidth <= b.clientWidth + 1
                        && (th.right <= box.left + 1 || th.bottom <= box.top + 1)
                        && box.right <= innerWidth + 1 && document.documentElement.scrollWidth <= innerWidth + 1;
                }"""), label)
                if width in (320, 390):
                    control_snapshot(row, label)
            # Keep touch focus and hover from the previous width out of the snapshots.
            for width in (320, 390):
                p.set_viewport_size(dict(width=width, height=820))
                state = toggle.get_attribute("aria-expanded")
                button.tap()
                dialog = p.locator("dialog[open]")
                expect(dialog).to_be_visible()
                p.keyboard.press("Escape")
                expect(dialog).to_be_hidden()
                expect(toggle).to_have_attribute("aria-expanded", state)
                expect(button).to_have_text(action)
    log("OK", name, "actions de saison, lisibilité et annulation tactile")


def reset_controls(p, name):
    query = p.locator("input[type=search]:visible,input[type=text]:visible").first
    reset = p.locator(".reset-filters:visible").first
    for width in (1440, 390, 320):
        p.set_viewport_size(dict(width=width, height=820))
        query.fill("a")
        expect(reset).to_have_text("Réinitialiser")
        expect(reset).to_have_class(re.compile(r"\bbtn-outline-light\b"))
        reset.evaluate("e => e.scrollIntoView({block:'center'})")
        expect(reset).to_be_in_viewport(ratio=1)
        expect(reset).to_have_css("font-size", "16px")
        expect(reset).to_have_css("height", "38px")
        if report and width == 390:
            images.append((f"{name} / Réinitialiser / {width}px", snapshot(p, type="jpeg", quality=86)))
        reset.click()
        expect(query).to_have_value("")
    log("OK", name, "réinitialisation et style sur 3 largeurs")


def audio_touch_cards(p, name):
    expect(p.locator(".page-picker").first).to_be_visible()
    p.get_by_role("button", name="Cartes", exact=True).first.click()
    modes = p.locator(".audio-grouping button")
    movies = name == "audio-movies"
    expect(modes).to_have_count(3 if movies else 2)
    cards = p.locator(".audio-result-list.audio-card-grid > article")
    sizes = {}
    for tab in ("Résultats", "Exclusions"):
        if tab == "Exclusions":
            if movies:
                modes.nth(1).click()
                cards.first.locator(".audio-card-action button").click()
                p.locator("dialog[open] .btn-confirm").click()
                expect(p.locator("dialog[open]")).to_have_count(0)
            click_tab(p, tab)
        for index in range(modes.count()):
            mode = modes.nth(index)
            mode.click()
            label = mode.inner_text().strip()
            expect(cards.first).to_be_visible()
            for width in (320, 390, 427, 575, 576, 768, 1440):
                p.set_viewport_size(dict(width=width, height=820))
                context = f"{name} / {tab} / {label} / {width}px"
                cover = cards.first.locator(".audio-poster").first
                size = cover.evaluate("e => [e.offsetWidth, e.offsetHeight]")
                check(size == sizes.setdefault(width, size) and min(size) > 0, context + " jaquette")
                check(cards.evaluate_all("rs => rs.every(r => r.scrollWidth <= r.clientWidth + 1)"),
                      context + " débordement")
                actions = cards.locator(".audio-card-action .btn:visible")
                if index or not movies:
                    expect(cards.locator(".audio-card-action a.btn").first).to_be_visible()
                check(actions.evaluate_all("""buttons => buttons.length && buttons.every(b => {
                    const range = document.createRange();
                    range.selectNodeContents(b);
                    const text = range.getBoundingClientRect(), box = b.getBoundingClientRect();
                    return box.height >= 44 && (b.tagName !== 'A' || box.width >= 44)
                        && Math.abs(text.top + text.bottom - box.top - box.bottom) <= 4
                        && b.scrollWidth <= b.clientWidth + 1;
                })"""), context + " action tactile tronquée ou décentrée")
                if report and width == 427:
                    actions.first.evaluate("e => e.scrollIntoView({block:'center'})")
                    images.append((context, snapshot(p, type="jpeg", quality=86)))
    log("OK", name, "cartes et actions tactiles sur 7 largeurs")


def standalone_cards(p, name):
    """Compare standalone movie covers with collection cards at the same width."""
    expect(p.locator(".page-picker").first).to_be_visible()
    p.get_by_role("button", name="Cartes", exact=True).first.click()
    grouping = p.locator(".audio-grouping button")
    cards = p.locator(".audio-standalone")
    for width in (320, 390, 575, 576, 768, 1440):
        p.set_viewport_size(dict(width=width, height=880))
        grouping.first.click()
        reference = p.locator(".audio-group-toggle .audio-poster").first
        expect(reference).to_be_visible()
        size = reference.evaluate("e => [e.offsetWidth, e.offsetHeight]")
        grouping.nth(1).click()
        expect(cards.first).to_be_visible()
        check(cards.first.locator(".audio-poster").evaluate(
            "e => [e.offsetWidth, e.offsetHeight]") == size, f"Format de jaquette à {width}px")
        check(cards.evaluate_all("rows => rows.every(e => e.scrollWidth <= e.clientWidth + 1)"),
              f"Carte hors collection tronquée à {width}px")
        expect(cards.first.locator(".audio-status-badge")).to_be_visible()
        if report and width in (390, 1440):
            cards.first.evaluate("e => e.scrollIntoView({block:'start'})")
            images.append((f"{name} / Hors collection / {width}px", snapshot(p, type="jpeg", quality=86)))
    title = cards.first.locator(".audio-card-info > strong").inner_text()
    cards.first.locator(".audio-card-action button").click()
    p.locator("dialog[open] .btn-confirm").click()
    expect(cards.filter(has_text=title)).to_have_count(0)
    click_tab(p, "Exclusions")
    grouping.nth(1).click()
    excluded = cards.filter(has_text=title)
    expect(excluded).to_have_count(1)
    excluded.locator(".audio-card-action button").click()
    p.locator("dialog[open] .btn-confirm").click()
    expect(excluded).to_have_count(0)
    click_tab(p, "Résultats")
    expect(cards.filter(has_text=title)).to_have_count(1)
    log("OK", name, "cartes hors collection, exclusion et rétablissement")


def card_pagination(p, name):
    """125 independent groups per tab, two automatic loads and keyboard fallback."""
    pagers = p.locator(".page-picker")
    return_page = "2"
    cards = p.locator({
        "episodes": ".show-row",
        "audio-movies": ".audio-group-card",
        "audio-tv": ".audio-group-card",
    }.get(name, ".collection-stack-tile"))
    more = p.get_by_role("button", name="Afficher plus", exact=True)
    for excluded, width in ((False, 1440), (True, 390)):
        p.set_viewport_size(dict(width=width, height=860))
        if excluded:
            click_tab(p, "Exclusions")
        expect(pagers).to_have_count(2)
        expect(pagers.first.locator("option")).to_have_count(3)
        pagers.last.select_option("2")
        expect(pagers.first).to_have_value("2")
        p.get_by_role("button", name="Cartes", exact=True).first.click()
        expect(pagers).to_have_count(0)
        expect(cards).to_have_count(60)
        first = cards.first.inner_text()
        expect(more).to_be_visible()
        if excluded:
            more.evaluate("e => e.focus({preventScroll:true})")
            p.keyboard.press("Enter")
        else:
            p.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
        expect(cards).to_have_count(120)
        # Allow the observer to see the loader leave the viewport before scrolling again.
        expect(more).not_to_be_in_viewport()
        p.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve(true))))")
        p.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
        expect(cards).to_have_count(125)
        expect(more).to_have_count(0)
        check(cards.first.inner_text() == first, "La première carte a été remplacée")
        check(len(set(cards.all_inner_texts())) == 125, "Doublons dans les cartes")
        check(p.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), "Cartes hors écran")
        if report:
            cards.last.scroll_into_view_if_needed()
            images.append((f"{name} / Carte 125 / {width}px", snapshot(p, type="jpeg", quality=84)))
        p.get_by_role("button", name="Tableau", exact=True).first.click()
        expect(pagers).to_have_count(2)
        expect(pagers.first).to_have_value(return_page)
        expect(pagers.last).to_have_value(return_page)
        pagers.first.select_option("3")
        expect(pagers.last).to_have_value("3")
        pagers.last.select_option("1")
        expect(pagers.first).to_have_value("1")
    log("OK", name, "cartes 60/120/125, pagination double, retour en page", return_page)


def run():
    loopback_only()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.getenv("LAB_CHROME", "/usr/bin/chromium"),
            args=["--no-sandbox", "--disable-gpu", "--disable-background-networking",
                  "--disable-partial-raster", "--run-all-compositor-stages-before-draw"],
        )
        try:
            tests = [(name, pagination) for name in PAGES if name != "dashboard" and name not in MORE]
            tests += [(name, filter_check) for name in ("movies", "tvdb", "tmdb")]
            tests += [(name, exports_and_sort) for name in ("movies", "tvdb", "tmdb")]
            tests += [(name, shared) for name in ("movies", "tvdb", "tmdb")]
            tests.append(("settings/schedule", history_fr))
            tests.append(("dashboard", dashboard))
            tests.append(("dashboard", navigation))
            tests += [(name, extra) for name in MORE]
            if "--exports" in sys.argv:
                tests = [case for case in tests if case[1] == exports_and_sort]
            tests.insert(0,("episodes", episodes_demo))
            tests.insert(0,("audio-movies", audio_demo))
            tests.insert(0,("audio-tv", tv_audio_demo))
            tests.extend([("movies", collections_demo),("tmdb",series_demo),("tvdb",series_demo)])
            demos = {"movies": "collections", "tvdb": "series", "tmdb": "series",
                     "episodes": "episodes", "audio-movies": "sound", "audio-tv": "sound-tv"}
            if "--exports" not in sys.argv:
                tests.extend((name, test) for name in demos for test in (check_confirmation, card_pagination))
                tests.append(("audio-movies", standalone_cards))
                tests.extend((name, case) for name in demos for case in (reset_controls, library_filters, dropdown_options))
                tests.append(("audio-tv", season_actions))
                tests.extend((name, audio_touch_cards) for name in ("audio-movies", "audio-tv"))
            for name, test in tests:
                try:
                    scenario = {tv_audio_demo:"sound-tv",audio_demo:"sound",episodes_demo:"episodes",series_demo:"series",collections_demo: "collections", shared: "shared", history_fr: "history-fr"}.get(test)
                    if test == navigation:
                        scenario = "history-fr"
                    elif test in (check_confirmation, standalone_cards, reset_controls, audio_touch_cards,
                                  library_filters, dropdown_options, season_actions):
                        scenario = demos[name]
                    elif test == card_pagination:
                        scenario = "cards"
                    with visit(browser, name, scenario, touch=test in (audio_touch_cards, season_actions)) as p:
                        test(p, name)
                        if test == dashboard:
                            navigation(p, name, "en")
                except Exception as e:
                    errors.append(f"{name} / {test.__name__} : {str(e)[:380]}")
                    log("ECHEC", errors[-1])
        finally:
            browser.close()
    log(
        "BILAN INTERFACE",
        len(tests) - len(errors),
        "parcours exécutés sans erreur technique sur",
        len(tests),
        "écarts",
        sorted(issues, key=str),
    )
    if report:
        from review import render

        print(render(images, issues, errors, len(tests)))
    return 1 if errors else 2 if issues else 0


if __name__ == "__main__":
    sys.exit(run())
