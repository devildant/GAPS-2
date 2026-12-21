"""Contrôle du bundle de production sans modifier Angular ni son DOM."""

import logging
import os
import re
import sys
import threading
from contextlib import contextmanager
from urllib.parse import urlsplit

from fixtures import MORE, PAGES, SETTINGS, fixture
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
def visit(browser, name, scenario=None):
    app = fixture(name, scenario)
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    ctx = browser.new_context(
        viewport={"width": 1440, "height": 920},
        locale="en-US",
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
                    p.screenshot(type="jpeg", quality=78, animations="disabled"),
                )
            )
    log("OK", name, label, "largeurs", widths)


def click_tab(p, text):
    p.locator("button").filter(has_text=re.compile(r"^\s*" + text + r"(?:\s*\(|\s*$)")).last.click()


def pagination(p, name):
    rec = name in ("movies", "tmdb", "tvdb")
    main = ("All" if name == "movies" else "Missing") if rec else "Results"
    pager = p.locator(".page-picker").first
    expect(pager).to_have_value("1")
    expect(pager.locator("option")).to_have_count(2)
    if name == "episodes":
        specials = p.locator("#include-specials")
        expect(specials).not_to_be_checked()
        specials.check()
        p.reload()
        expect(specials).to_be_checked()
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
        p.locator(".show-toggle").first.click()
        action = p.locator(".exclude-show-button").first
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
    check(response.value.ok, "échec de la restauration")
    expect(pager).to_be_disabled()
    expect(pager.locator("option")).to_have_count(1)
    expect(p.locator("app-result-pagination nav :is(button,select):enabled")).to_have_count(0)
    click_tab(p, main)
    expect(pager).to_have_value("2")
    log("OK", name, "pages indépendantes et restauration mobile")


def filter_check(p, name):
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
                (f"{name} / {w}px", p.screenshot(type="jpeg", quality=78, animations="disabled"))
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
                (f"{name} / {w}px", p.screenshot(type="jpeg", quality=78, animations="disabled"))
            )
    if name.startswith("settings/"):
        p.set_viewport_size(dict(width=390, height=812))
        menu = p.locator("#settings-section")
        expect(menu).to_be_visible()
        next_section = SETTINGS[(SETTINGS.index(section) + 1) % len(SETTINGS)]
        menu.select_option(next_section)
        expect(p).to_have_url(re.compile("/settings/" + next_section + "$"))
    log("OK", name, "interaction et affichage")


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
            images.append((f"Historique planifié FR / {w}px", p.screenshot(type="jpeg", quality=78, animations="disabled")))
    log("OK", name, "avertissement en français et mesure du tableau")


def run():
    loopback_only()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.getenv("LAB_CHROME", "/usr/bin/chromium"),
            args=["--no-sandbox", "--disable-gpu", "--disable-background-networking"],
        )
        try:
            tests = [(name, pagination) for name in PAGES if name != "dashboard" and name not in MORE]
            tests += [(name, filter_check) for name in ("movies", "tvdb", "tmdb")]
            tests += [(name, exports_and_sort) for name in ("movies", "tvdb", "tmdb")]
            tests += [(name, shared) for name in ("movies", "tvdb", "tmdb")]
            tests.append(("settings/schedule", history_fr))
            tests.append(("dashboard", dashboard))
            tests += [(name, extra) for name in MORE]
            if "--exports" in sys.argv:
                tests = [case for case in tests if case[1] == exports_and_sort]
            for name, test in tests:
                try:
                    scenario = {shared: "shared", history_fr: "history-fr"}.get(test)
                    with visit(browser, name, scenario) as p:
                        test(p, name)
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
