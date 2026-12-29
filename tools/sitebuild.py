"""
sitebuild.py - erzeugt die statischen Teile von schamborski.com aus data/.

Eine einzige Quelle: data/content.json (Eintraege, samt CV-Zeilen im Feld
"cv") und data/site.json (Statement, Auswahl, Kontakt). Daraus entstehen:

    index.html            Statement, ausgewaehlte Arbeiten, Person-JSON-LD
    pages/cv.html         alle CV-Abschnitte, Person-JSON-LD
    works/<id>.html       eine Seite je Arbeit (Kategorie "works")
    pages/teaching.html   Vortraege und Workshops aus data/site.json ("teaching")
    pages/about.html      Kurzbiografie aus data/site.json ("about")
    pages/all.html        Textfassung des Archivs fuer Suchmaschinen und Leser ohne JavaScript
    assets/web/           verkleinerte Bilder (WebP) fuer die Werkseiten
    assets/thumbs/        Vorschaubilder fuer Raster und Startseite
    assets/og/preview.jpg Vorschaubild fuer soziale Netzwerke, 1200 x 630
    sitemap.xml, robots.txt, Favicons, site.webmanifest

In index.html und pages/cv.html wird nur zwischen Markierungen der Form
<!-- build:name --> ... <!-- /build:name --> geschrieben. Alles andere bleibt
von Hand pflegbar. works/ ist vollstaendig generiert.

Aufgerufen wird das ueber:  python3 tools/website.py build
"""

import hashlib
import html
import json
import os
import re
import unicodedata
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(ROOT, "data", "site.json")
THUMB_DIR = os.path.join(ROOT, "assets", "thumbs")
THUMB_MANIFEST = os.path.join(THUMB_DIR, "manifest.json")
OG_IMAGE = "assets/og/preview.jpg"
WORKS_DIR = os.path.join(ROOT, "works")
THUMB_EDGE = 1000
WEB_DIR = os.path.join(ROOT, "assets", "web")
WEB_MANIFEST = os.path.join(WEB_DIR, "manifest.json")
WEB_SIZES = (700, 1400)

# Die Schriften liegen in assets/fonts, damit kein Besuch Daten an Google schickt.
FONTS = '<link rel="stylesheet" href="../css/fonts.css?v=20261008">'


def icons(prefix):
    return (f'<link rel="icon" type="image/svg+xml" href="{prefix}favicon.svg">\n'
            f'    <link rel="icon" type="image/png" sizes="32x32" href="{prefix}favicon-32x32.png">\n'
            f'    <link rel="icon" type="image/png" sizes="16x16" href="{prefix}favicon-16x16.png">\n'
            f'    <link rel="apple-touch-icon" sizes="180x180" href="{prefix}apple-touch-icon.png">\n'
            f'    <link rel="manifest" href="{prefix}site.webmanifest">')


# ------------------------------------------------------------ Hilfsmittel

def load_site():
    with open(SITE, encoding="utf-8") as fh:
        return json.load(fh)


def esc(text):
    return html.escape(str(text or ""), quote=True)


def inline(text):
    """Escaped Text, **fett** wird zu <strong>."""
    return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", esc(text))


def paragraphs(text):
    parts = [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]
    return "\n".join(f"<p>{esc(p).replace(chr(10), '<br>')}</p>" for p in parts)


def years(value):
    """Alle Jahreszahlen in einem Datums- oder Jahresfeld."""
    return [int(y) for y in re.findall(r"(?<!\d)(19\d\d|20\d\d)(?!\d)", str(value or ""))]


def year_range(item):
    ys = years(item.get("year"))
    return (min(ys), max(ys)) if ys else (None, None)


def fs_path(path):
    """content.json-Pfad (evtl. %20, NFC/NFD) -> Datei auf der Platte oder None."""
    if not path or path.startswith("http"):
        return None
    for cand in dict.fromkeys([path, urllib.parse.unquote(path)]):
        for form in ("NFC", "NFD"):
            full = os.path.join(ROOT, unicodedata.normalize(form, cand))
            if os.path.exists(full):
                return full
    return None


def url_path(path):
    """Dateipfad -> URL-sicherer Pfad (Leerzeichen, #, Umlaute)."""
    return urllib.parse.quote(urllib.parse.unquote(path), safe="/")


def article(word):
    return "an" if word[:1].lower() in "aeiou" else "a"


def lower_first(text):
    """'Interactive Object, Edition of 5' -> 'interactive object, edition of 5'.
    Woerter in Grossbuchstaben (VR, LCD) bleiben stehen."""
    return " ".join(w.lower() if w[:1].isupper() and not w[1:2].isupper() else w
                    for w in (text or "").split(" "))


def is_work(item):
    return "works" in (item.get("categories") or [])


def local_images(item):
    out = []
    for p in ([item.get("image")] if item.get("image") else []) + list(item.get("images") or []):
        if p and not p.startswith("http") and p not in out:
            out.append(p)
    return out


def shown_at(item, by_id):
    """Ausstellungen einer Arbeit, aus beiden Richtungen der Querverweise."""
    ids = list(item.get("exhibited_at") or [])
    for other in by_id.values():
        if item["id"] in (other.get("exhibited_works") or []) and other["id"] not in ids:
            ids.append(other["id"])
    return [by_id[i] for i in ids if i in by_id]


def write_if_changed(path, content, written):
    old = None
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            old = fh.read()
    if old != content:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(content)
        written.append(os.path.relpath(path, ROOT))


def replace_block(text, name, content, path):
    pattern = re.compile(
        rf"(<!-- build:{name} -->)(.*?)(\s*<!-- /build:{name} -->)", re.S)
    if not pattern.search(text):
        raise SystemExit(f"Markierung build:{name} fehlt in {os.path.relpath(path, ROOT)}")
    return pattern.sub(lambda m: m.group(1) + "\n" + content + m.group(3), text)


# ------------------------------------------------------------ Bilder

def thumb_rel(item_id):
    return f"assets/thumbs/{item_id}.jpg"


def load_manifest():
    try:
        with open(THUMB_MANIFEST, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def expected_thumbs(items):
    """id -> Titelbildpfad fuer alle Eintraege mit lokalem Titelbild."""
    out = {}
    for item in items:
        img = item.get("image")
        if img and not img.startswith("http") and fs_path(img):
            out[item["id"]] = img
    return out


def build_thumbs(items, written):
    from PIL import Image, ImageOps
    manifest = load_manifest()
    want = expected_thumbs(items)
    os.makedirs(THUMB_DIR, exist_ok=True)
    for iid, src in want.items():
        dest = os.path.join(ROOT, thumb_rel(iid))
        entry = manifest.get(iid) or {}
        if entry.get("src") == src and os.path.exists(dest):
            continue
        im = Image.open(fs_path(src))
        im.draft("RGB", (THUMB_EDGE * 2, THUMB_EDGE * 2))
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGB", im.size, "white")
            bg.paste(im, mask=im.split()[-1])
            im = bg
        else:
            im = im.convert("RGB")
        im.thumbnail((THUMB_EDGE, THUMB_EDGE), Image.LANCZOS)
        im.save(dest, "JPEG", quality=82, optimize=True, progressive=True)
        manifest[iid] = {"src": src, "w": im.width, "h": im.height}
        written.append(os.path.relpath(dest, ROOT))
    for iid in list(manifest):
        if iid not in want:
            stale = os.path.join(ROOT, thumb_rel(iid))
            if os.path.exists(stale):
                os.remove(stale)
            del manifest[iid]
            written.append(f"entfernt: {thumb_rel(iid)}")
    write_if_changed(THUMB_MANIFEST,
                     json.dumps(dict(sorted(manifest.items())), indent=1, ensure_ascii=False) + "\n",
                     written)
    return manifest


def load_web():
    try:
        with open(WEB_MANIFEST, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def build_web(items, written):
    """Verkleinerte WebP-Fassungen aller Bilder auf den Werkseiten. Originale bleiben."""
    from PIL import Image, ImageOps
    old = load_web()
    new = {}
    os.makedirs(WEB_DIR, exist_ok=True)
    for item in items:
        if not is_work(item):
            continue
        for p in local_images(item):
            src = fs_path(p)
            if p in new or not src or src.lower().endswith((".gif", ".svg")):
                continue
            size = os.path.getsize(src)
            entry = old.get(p)
            if entry and entry["bytes"] == size and all(
                    os.path.exists(os.path.join(ROOT, f)) for f, _ in entry["files"]):
                new[p] = entry
                continue
            im = ImageOps.exif_transpose(Image.open(src))
            im = im.convert("RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB")
            stem = f"{item['id']}-{hashlib.md5(p.encode()).hexdigest()[:8]}"
            files = []
            for w in sorted({min(w, im.width) for w in WEB_SIZES}):
                rel = f"assets/web/{stem}-{w}.webp"
                small = im if w == im.width else im.resize((w, round(im.height * w / im.width)), Image.LANCZOS)
                small.save(os.path.join(ROOT, rel), "WEBP", quality=82, method=5)
                files.append([rel, w])
                written.append(rel)
            new[p] = {"bytes": size, "w": im.width, "h": im.height, "files": files}
    keep = {os.path.basename(f) for e in new.values() for f, _ in e["files"]} | {"manifest.json"}
    for f in os.listdir(WEB_DIR):
        if f not in keep:
            os.remove(os.path.join(WEB_DIR, f))
            written.append(f"entfernt: assets/web/{f}")
    write_if_changed(WEB_MANIFEST, json.dumps(dict(sorted(new.items())), indent=1, ensure_ascii=False) + "\n", written)


def img_attrs(path, sizes, web):
    """src, srcset und Masse fuer ein Bild auf einer Seite eine Ebene unter der Wurzel."""
    e = web.get(path)
    if not e:
        return f'src="../{url_path(path)}"'
    srcset = ", ".join(f"../{f} {w}w" for f, w in e["files"])
    return (f'src="../{e["files"][-1][0]}" srcset="{srcset}" sizes="{sizes}" '
            f'width="{e["w"]}" height="{e["h"]}"')


def build_og_image(site, written):
    from PIL import Image, ImageOps
    dest = os.path.join(ROOT, OG_IMAGE)
    marker = dest + ".src"
    src = site.get("og_image_source")
    if os.path.exists(dest) and os.path.exists(marker) and open(marker).read() == src:
        return
    im = ImageOps.exif_transpose(Image.open(fs_path(src))).convert("RGB")
    im = ImageOps.fit(im, (1200, 630), Image.LANCZOS)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    im.save(dest, "JPEG", quality=85, optimize=True)
    with open(marker, "w") as fh:
        fh.write(src)
    written.append(OG_IMAGE)


def build_icons(site, written):
    """Favicons einmalig anlegen: magentafarbenes N auf Weiss."""
    from PIL import Image, ImageDraw, ImageFont
    magenta = "#C026D3"
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
           '<rect width="64" height="64" rx="10" fill="#fff"/>'
           f'<text x="32" y="47" text-anchor="middle" font-family="Helvetica, Arial, sans-serif" '
           f'font-size="44" font-weight="300" fill="{magenta}">N</text></svg>\n')
    write_if_changed(os.path.join(ROOT, "favicon.svg"), svg, written)
    fonts = ["/System/Library/Fonts/HelveticaNeue.ttc", "/System/Library/Fonts/Helvetica.ttc"]

    def draw(size):
        im = Image.new("RGB", (size, size), "white")
        d = ImageDraw.Draw(im)
        font = None
        for f in fonts:
            if os.path.exists(f):
                font = ImageFont.truetype(f, int(size * 0.72))
                break
        font = font or ImageFont.load_default()
        box = d.textbbox((0, 0), "N", font=font)
        x = (size - (box[2] - box[0])) / 2 - box[0]
        y = (size - (box[3] - box[1])) / 2 - box[1]
        d.text((x, y), "N", fill=magenta, font=font)
        return im

    targets = {"favicon-16x16.png": 16, "favicon-32x32.png": 32, "apple-touch-icon.png": 180,
               "android-chrome-192x192.png": 192, "android-chrome-512x512.png": 512}
    for name, size in targets.items():
        dest = os.path.join(ROOT, name)
        if not os.path.exists(dest):
            draw(size).save(dest)
            written.append(name)
    ico = os.path.join(ROOT, "favicon.ico")
    if not os.path.exists(ico):
        draw(64).save(ico, sizes=[(16, 16), (32, 32), (48, 48)])
        written.append("favicon.ico")
    manifest = {
        "name": site["name"],
        "short_name": site["name"],
        "icons": [
            {"src": "/android-chrome-192x192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "/android-chrome-512x512.png", "sizes": "512x512", "type": "image/png"},
        ],
        "theme_color": "#ffffff",
        "background_color": "#ffffff",
        "display": "browser",
    }
    write_if_changed(os.path.join(ROOT, "site.webmanifest"),
                     json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", written)


# ------------------------------------------------------------ Rendering

def cv_rows(items, section):
    rows = []
    for item in items:
        for row in item.get("cv") or []:
            if row.get("section") == section:
                rows.append((row.get("order", 0), row, item))
    rows.sort(key=lambda r: r[0])
    return rows


def people(names, site):
    """Namen, durch Komma getrennt, mit Link auf ihre Seite, wenn bekannt."""
    links = site.get("people_links") or {}
    return ", ".join(f'<a href="{esc(links[n])}" rel="noopener">{esc(n)}</a>' if n in links else esc(n)
                     for n in names.split(", "))


def render_studied_with(site):
    """Kuenstlerische Professor:innen und Mentor:innen, getrennt von den Kursen."""
    data = site.get("studied_with")
    if not data:
        return []
    out = ['            <section class="cv-section" id="cv-studied-with">',
           f'                <h2>{esc(data["title"])}</h2>']
    for date, name, text in data["rows"]:
        out += ['                <div class="cv-item">',
                f'                    <div class="cv-year">{esc(date)}</div>',
                f'                    <div class="cv-details">\n                        <strong>{people(name, site)}</strong><br>\n                        {esc(text)}\n                    </div>',
                '                </div>']
    return out + ["            </section>", ""]


def render_courses(site):
    """Kurse nach Themen, zum Aufklappen."""
    data = site.get("courses")
    if not data:
        return []
    out = ['            <section class="cv-section cv-courses" id="cv-courses">',
           f'                <h2>{esc(data["title"])}</h2>']
    for group, rows in data["groups"]:
        out += ["                <details>", f"                    <summary>{esc(group)}</summary>"]
        for date, title, teacher in rows:
            out += ['                    <div class="cv-item">',
                    f'                        <div class="cv-year">{esc(date)}</div>',
                    f'                        <div class="cv-details">{esc(title)}<br>with {people(teacher, site)}</div>',
                    '                    </div>']
        out.append("                </details>")
    return out + ["            </section>", ""]


def render_cv(items, site):
    out = []
    for key, title in site["cv_sections"]:
        rows = cv_rows(items, key)
        if not rows:
            continue
        out.append(f'            <section class="cv-section" id="cv-{key}">')
        out.append(f"                <h2>{esc(title)}</h2>")
        for _, row, item in rows:
            details = "<br>\n                        ".join(inline(l) for l in row["lines"])
            out.append(f'                <div class="cv-item" data-id="{esc(item["id"])}">')
            out.append(f'                    <div class="cv-year">{esc(row["date"])}</div>')
            out.append(f'                    <div class="cv-details">\n                        {details}\n                    </div>')
            out.append("                </div>")
        out.append("            </section>")
        out.append("")
        if key == (site.get("studied_with") or {}).get("after"):
            out += render_studied_with(site)
    out += render_courses(site)
    return "\n".join(out).rstrip()


def plain(lines):
    return re.sub(r"\*\*", "", " ".join(lines)).replace("( ", "(").strip()


def person_jsonld(items, site):
    base = site["base_url"]
    awards = [f"{plain(row['lines'])} ({row['date']})"
              for _, row, _ in cv_rows(items, "recognition")]
    by_id = {i["id"]: i for i in items}
    works = []
    for iid in site.get("featured") or []:
        w = by_id.get(iid)
        if w:
            works.append({"@type": "VisualArtwork", "name": w["title"],
                          "dateCreated": str(year_range(w)[0]),
                          "artform": w.get("type") or None,
                          "url": f"{base}/works/{iid}.html"})
    data = {
        "@context": "https://schema.org",
        "@type": "Person",
        "@id": base + "/#person",
        "name": site["name"],
        "alternateName": site.get("alternate_name"),
        "url": base + "/",
        "mainEntityOfPage": base + "/pages/about.html",
        "image": f"{base}/{url_path(site['about']['image'])}",
        "email": site["email"],
        "jobTitle": site["job_title"],
        "description": site["meta_description"],
        "knowsAbout": site.get("knows_about"),
        "sameAs": [site["instagram"]] + [u for _, u in site.get("profiles") or []],
        "affiliation": {"@type": "CollegeOrUniversity", "name": site["affiliation"]},
        "alumniOf": [{"@type": "CollegeOrUniversity", "name": n,
                      "address": {"@type": "PostalAddress", "addressCountry": c}}
                     for n, c in site["alumni_of"]],
        "award": awards,
        "workExample": works,
    }
    body = json.dumps(data, indent=2, ensure_ascii=False)
    return ('    <script type="application/ld+json">\n' + body + "\n    </script>")


def render_statement(site):
    return "\n".join(f"            <p>{esc(p)}</p>" for p in site["statement"])


def render_featured(items, site, manifest):
    by_id = {i["id"]: i for i in items}
    out = []
    for iid in site.get("featured") or []:
        w = by_id.get(iid)
        if not w:
            continue
        t = manifest.get(iid) or {}
        size = f' width="{t["w"]}" height="{t["h"]}"' if t else ""
        year = esc(w["year"])
        out.append(
            f'                <li>\n'
            f'                    <a href="works/{esc(iid)}.html">\n'
            f'                        <img src="{thumb_rel(iid)}" alt="{esc(w["title"])}, '
            f'{esc(lower_first(w.get("type") or "work"))} by Nickii Schamborski, {year}" '
            f'loading="lazy" decoding="async"{size}>\n'
            f'                        <span class="work-caption"><span class="work-title">{esc(w["title"])}</span>'
            f'<span class="work-meta">{year} · {esc(w.get("type") or "")}</span></span>\n'
            f'                    </a>\n'
            f'                </li>')
    return "\n".join(out)


def summary(item, by_id):
    kind = lower_first(item.get("type") or "work")
    text = f"{item['title']} is {article(kind)} {kind} by Nickii Schamborski, {item['year'].replace('/', '–')}."
    shows = shown_at(item, by_id)
    if shows:
        text += " Shown at " + "; ".join(
            f"{s['title']} ({s['year']})" for s in shows) + "."
    return text


def meta_text(item, by_id):
    """Beschreibung fuer Suchergebnisse: was es ist, dann worum es geht."""
    first = f"{item['title']} is {article(lower_first(item.get('type') or 'work'))} {lower_first(item.get('type') or 'work')} by Nickii Schamborski, {item['year'].replace('/', '–')}."
    about = re.sub(r"\s+", " ", item.get("description") or "").strip()
    if not about:
        return summary(item, by_id)
    if len(about) > 200:
        cut = about[:200]
        end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
        about = cut[:end + 1] if end > 60 else cut[:cut.rfind(" ")].rstrip(",;:") + " …"
    return about if about.startswith(item["title"] + " is ") else f"{first} {about}"


def work_jsonld(item, by_id, site):
    base = site["base_url"]
    imgs = [f"{base}/{url_path(p)}" for p in local_images(item)]
    data = {
        "@context": "https://schema.org",
        "@type": "VisualArtwork",
        "name": item["title"],
        "url": f"{base}/works/{item['id']}.html",
        "creator": {"@type": "Person", "@id": base + "/#person", "name": site["name"], "url": base + "/"},
        "dateCreated": str(year_range(item)[0]),
        "artform": item.get("type") or None,
        "description": item.get("description") or summary(item, by_id),
        "image": imgs or None,
    }
    if item.get("collaborators"):
        data["contributor"] = [{"@type": "Person", "name": c["name"], **({"url": c["url"]} if c.get("url") else {})}
                               for c in item["collaborators"]]
    if item.get("video_link"):
        data["sameAs"] = [item["video_link"]]
    if item.get("more_links"):
        data["subjectOf"] = [{"@type": "WebPage", "name": l["label"], "url": l["url"]} for l in item["more_links"]]
    data = {k: v for k, v in data.items() if v}
    return json.dumps(data, indent=2, ensure_ascii=False)


def render_loops(item):
    """Kurze stumme Videos, die wie GIFs von selbst laufen (auch auf dem Handy)."""
    figs = "\n".join(
        f'            <figure class="work-loop">\n'
        f'                <video src="../{url_path(l["src"])}" poster="../{url_path(l["poster"])}" '
        f'width="480" height="480" muted loop playsinline preload="none" aria-label="{esc(l["alt"])}"></video>\n'
        f'                <figcaption>{esc(l["caption"])}<span class="work-loop-round" aria-hidden="true"></span></figcaption>\n'
        f'            </figure>' for l in item["loops"])
    note = f'        <p class="work-loops-note">{esc(item["loops_note"])}</p>\n' if item.get("loops_note") else ""
    return (f'        <section class="work-loops" aria-label="Loops">\n        <div class="work-loops-grid">\n{figs}\n        </div>\n{note}'
            '        <button type="button" class="work-loops-toggle" aria-pressed="false">Pause loops</button>\n'
            '        </section>\n        <script src="../js/work-loops.js?v=20261228b" defer></script>\n')


def render_overview(item):
    o = item.get("overview")
    if not o:
        return ""
    alt = (item.get("image_alts") or {}).get(o["image"], item["title"])
    return (f'        <figure class="work-overview">\n'
            f'            <a href="../{url_path(o["large"])}"><img src="../{url_path(o["image"])}" alt="{esc(alt)} Opens the large version." loading="lazy" decoding="async"></a>\n'
            f'            <figcaption><strong>{esc(o["count"])}</strong> {esc(o["caption"])} <a href="../{url_path(o["large"])}">Open large</a></figcaption>\n'
            f'        </figure>\n')


def render_process(item):
    """Entstehung: Storyboard, Versuche, verworfene Bilder. Daten in item["process"]."""
    proc = item.get("process")
    if not proc:
        return ""
    out = f'        <section class="work-process" id="process">\n            <h2>Process</h2>\n            <p class="work-process-text">{esc(proc["intro"])}</p>\n'
    for part in proc["parts"]:
        layout = part["layout"]
        out += (f'            <div class="process-part">\n                <h3>{esc(part["title"])}</h3>\n'
                f'                <p class="work-process-text">{esc(part["text"])}</p>\n'
                f'                <div class="process-{layout}">\n')
        for im in part["images"]:
            tag = (f'<img src="../{url_path(im["src"])}" width="{im["w"]}" height="{im["h"]}" '
                   f'alt="{esc(im["alt"])}" loading="lazy" decoding="async">')
            if part.get("phone"):
                tag = f'<picture><source media="(max-width: 700px)" srcset="../{url_path(part["phone"])}">{tag}</picture>'
            big = part.get("large") or (im["src"] if layout in ("wide", "single") else None)
            if big:
                tag = f'<a href="../{url_path(big)}">{tag}</a>'
            cap = f'<figcaption>{esc(im["caption"])}</figcaption>' if im.get("caption") else ""
            out += f'                    <figure>{tag}{cap}</figure>\n'
        out += "                </div>\n            </div>\n"
    return out + "        </section>\n"


def render_work(item, by_id, site, prev_next):
    base = site["base_url"]
    iid = item["id"]
    title = item["title"]
    summ = summary(item, by_id)
    meta = meta_text(item, by_id)
    web = load_web()
    imgs = local_images(item)
    n = len(imgs)
    credit = item.get("image_credit")
    figures = []
    for i, p in enumerate(imgs, start=1):
        # Beschreibt das Bild, wo es eine Beschreibung gibt, sonst nennt es nur das Werk
        alt = f"{title} ({item['year']}), {lower_first(item.get('type') or 'work')} by Nickii Schamborski, image {i} of {n}"
        if (item.get("image_alts") or {}).get(p):
            alt = f"{item['image_alts'][p]} {title} ({item['year']}) by Nickii Schamborski."
        overview = item.get("overview") or {}
        if p == overview.get("image") or p in [l.get("image") for l in item.get("loops") or []]:
            continue  # steht als grosses Raster am Ende oder laeuft schon als Loop
        cap = (item.get("image_captions") or {}).get(p) or f"Image {i} of {n}"
        cap += f" · {credit}" if credit else ""
        loading = 'fetchpriority="high"' if i == 1 else 'loading="lazy"'
        sizes = "(max-width: 1100px) 88vw, 930px" if i == 1 else "(max-width: 768px) 88vw, 460px"
        figures.append(
            f'            <figure class="work-figure{" is-lead" if i == 1 else ""}">\n'
            f'                <img {img_attrs(p, sizes, web)} alt="{esc(alt)}" {loading} decoding="async">\n'
            f'                <figcaption>{esc(cap)}</figcaption>\n'
            f'            </figure>')
    facts = [("Year", item["year"].replace("/", "–")), ("Type", item.get("type")),
             ("Specs", item.get("specs")), ("Institution / place", item.get("institution"))]
    if item.get("collaborators"):
        facts.append(("Collaborators", "; ".join(
            c["name"] + (f" ({c['role']})" if c.get("role") else "") for c in item["collaborators"])))
    for role, name in (item.get("credits") or {}).items():
        if name:
            facts.append((role.replace("_", " ").capitalize(), name))
    fact_html = "\n".join(
        f"                <dt>{esc(k)}</dt><dd>{esc(v)}</dd>" for k, v in facts if v)
    shows = shown_at(item, by_id)
    shows_html = ""
    if shows:
        lis = "\n".join(
            f'                <li><a href="../pages/all.html?item={esc(s["id"])}">{esc(s["title"])}</a>'
            f', {esc(s.get("institution") or "")} ({esc(s["year"])})</li>' for s in shows)
        shows_html = f'        <section class="work-shows">\n            <h2>Shown at</h2>\n            <ul>\n{lis}\n            </ul>\n        </section>\n'
    links = []
    if item.get("video_link"):
        links.append(f'<a href="{esc(item["video_link"])}" rel="noopener">Watch video ↗</a>')
    if item.get("link") and item.get("link") != item.get("video_link") and item["link"].startswith("http"):
        links.append(f'<a href="{esc(item["link"])}" rel="noopener">Link ↗</a>')
    for l in item.get("more_links") or []:
        links.append(f'<a href="{esc(l["url"])}" rel="noopener">{esc(l["label"])} ↗</a>')
    links_html = ("        <p class=\"work-links\">" + " · ".join(links) + "</p>\n") if links else ""
    desc = ""
    if item.get("description"):
        desc += f'        <section class="work-text" lang="en">\n            <h2>About the work</h2>\n{paragraphs(item["description"])}\n        </section>\n'
    if item.get("description_de"):
        desc += f'        <section class="work-text" lang="de">\n            <h2>Zur Arbeit</h2>\n{paragraphs(item["description_de"])}\n        </section>\n'
    # Reihenfolge: Hauptbild, Text, dann die weiteren Bilder. Mit Loops: Hauptbild, Text, Loops, Bilder, Raster.
    def gallery(figs):
        return ('        <div class="work-gallery">\n' + "\n".join(figs) + "\n        </div>\n") if figs else ""
    body = gallery(figures[:1]) + desc + gallery(figures[1:]) if desc else gallery(figures)
    if item.get("loops"):
        body = ('        <div class="work-gallery">\n' + figures[0] + "\n        </div>\n" + desc + render_loops(item)
                + '        <div class="work-gallery is-dense">\n' + "\n".join(figures[1:]) + "\n        </div>\n"
                + render_overview(item))
    body += render_process(item)
    prev, nxt = prev_next
    pager = '        <nav class="work-pager" aria-label="More works">\n'
    if prev:
        pager += f'            <a href="{esc(prev["id"])}.html" rel="prev">← {esc(prev["title"])}</a>\n'
    pager += '            <a href="../pages/all.html?filter=works">All works</a>\n'
    if nxt:
        pager += f'            <a href="{esc(nxt["id"])}.html" rel="next">{esc(nxt["title"])} →</a>\n'
    pager += "        </nav>\n"
    og = f"{base}/{url_path(imgs[0])}" if imgs else f"{base}/{OG_IMAGE}"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <!-- Generiert von tools/website.py build aus data/content.json. Nicht von Hand aendern. -->
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{esc(title)} ({esc(item['year'])}){esc(', ' + item['type'] if item.get('type') else '')} by Nickii Schamborski</title>
    <meta name="description" content="{esc(meta)}">
    <link rel="canonical" href="{base}/works/{esc(iid)}.html">
    <meta property="og:title" content="{esc(title)} - Nickii Schamborski">
    <meta property="og:description" content="{esc(meta)}">
    <meta property="og:type" content="article">
    <meta property="og:url" content="{base}/works/{esc(iid)}.html">
    <meta property="og:image" content="{esc(og)}">
    <meta name="twitter:card" content="summary_large_image">
    {FONTS}
    {icons('../')}
    <link rel="stylesheet" href="../css/style.css?v=20261008">
    <link rel="stylesheet" href="../css/work.css?v=20261229c">
    <script type="application/ld+json">
{work_jsonld(item, by_id, site)}
    </script>
</head>
<body class="work-page">
    <a class="skip-link" href="#main">Skip to content</a>
    <header class="work-header">
        <p class="site-name"><a href="../index.html">Nickii Schamborski</a></p>
        <nav class="work-nav" aria-label="Main">
            <a href="../pages/all.html?filter=works">Works</a>
            <a href="../pages/all.html?filter=all">Archive</a>
            <a href="../pages/teaching.html">Lectures</a>
            <a href="../pages/about.html">About</a>
            <a href="../pages/cv.html">CV</a>
        </nav>
    </header>
    <main id="main" class="work-main">
        <h1>{esc(title)}</h1>
        <p class="work-kicker">{esc(item['year'].replace('/', '–'))} · {esc(item.get('type') or '')}</p>
        <p class="work-summary">{esc(summ)}</p>
{body}        <section class="work-facts">
            <h2>Details</h2>
            <dl>
{fact_html}
            </dl>
        </section>
{shows_html}{links_html}{pager}    </main>
    <footer>
        <a href="../assets/pdfs/Nickii-Schamborski-Portfolio-02-2025-hq.pdf">Portfolio PDF (19 MB)</a> |
        <a href="../newsletter/">Newsletter</a> |
        <a href="../impressum.html">Impressum</a> |
        <a href="../datenschutz.html">Datenschutz</a> |
        <a href="mailto:{esc(site['email'])}">Contact</a>
    </footer>
</body>
</html>
"""


def render_about(items, site):
    a = site["about"]
    base = site["base_url"]
    by_id = {i["id"]: i for i in items}
    web = load_web()
    person = json.loads(re.search(r"\{.*\}", person_jsonld(items, site), re.S).group(0))
    del person["@context"]
    ld = json.dumps({"@context": "https://schema.org", "@type": "ProfilePage",
                     "url": f"{base}/pages/about.html", "mainEntity": person}, indent=2, ensure_ascii=False)
    paras = "\n".join(f"            <p>{esc(p)}</p>" for p in a["paragraphs"])
    works = "\n".join(
        f'                <li><a href="../works/{w}.html">{esc(by_id[w]["title"])}</a>, '
        f'{esc(lower_first(by_id[w].get("type") or "work"))} ({esc(by_id[w]["year"].replace("/", "–"))})</li>'
        for w in a["works"] if w in by_id)
    links = "\n".join(f'                <li><a href="{esc(u)}" rel="me noopener">{esc(n)}</a></li>'
                      for n, u in [["Instagram", site["instagram"]]] + (site.get("mentions") or []) + site["profiles"])
    img = f'{base}/{url_path(a["image"])}'
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <!-- Generiert von tools/website.py build aus data/site.json ("about"). Nicht von Hand aendern. -->
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>About Nickii Schamborski – Media Artist</title>
    <meta name="description" content="{esc(a['meta'])}">
    <link rel="canonical" href="{base}/pages/about.html">
    <meta property="og:title" content="About Nickii Schamborski – Media Artist">
    <meta property="og:description" content="{esc(a['meta'])}">
    <meta property="og:type" content="profile">
    <meta property="og:url" content="{base}/pages/about.html">
    <meta property="og:image" content="{esc(img)}">
    <meta name="twitter:card" content="summary_large_image">
    {FONTS}
    {icons('../')}
    <link rel="stylesheet" href="../css/style.css?v=20261008">
    <link rel="stylesheet" href="../css/work.css?v=20261229c">
    <script type="application/ld+json">
{ld}
    </script>
</head>
<body class="work-page">
    <a class="skip-link" href="#main">Skip to content</a>
    <header class="work-header">
        <p class="site-name"><a href="../index.html">Nickii Schamborski</a></p>
        <nav class="work-nav" aria-label="Main">
            <a href="all.html?filter=works">Works</a>
            <a href="all.html?filter=all">Archive</a>
            <a href="teaching.html">Lectures</a>
            <a href="about.html" aria-current="page">About</a>
            <a href="cv.html">CV</a>
        </nav>
    </header>
    <main id="main" class="work-main">
        <h1>About</h1>
        <div class="about-top">
            <figure class="work-figure">
                <img {img_attrs(a["image"], "(max-width: 768px) 88vw, 360px", web)} alt="{esc(a['image_alt'])}" fetchpriority="high" decoding="async">
                <figcaption>{esc(a['image_credit'])}</figcaption>
            </figure>
            <div class="work-text">
{paras}
            </div>
        </div>
        <section class="work-shows">
            <h2>Selected works</h2>
            <ul>
{works}
            </ul>
        </section>
        <section class="work-shows">
            <h2>Elsewhere</h2>
            <ul>
{links}
            </ul>
        </section>
        <p class="work-links"><a href="teaching.html">Lectures &amp; Workshops</a> · <a href="../statement.html">Statement</a> · <a href="cv.html">CV</a> · <a href="mailto:{esc(site['email'])}">{esc(site['email'])}</a></p>
    </main>
    <footer>
        <a href="../assets/pdfs/Nickii-Schamborski-Portfolio-02-2025-hq.pdf">Portfolio PDF (19 MB)</a> |
        <a href="../newsletter/">Newsletter</a> |
        <a href="../impressum.html">Impressum</a> |
        <a href="../datenschutz.html">Datenschutz</a> |
        <a href="mailto:{esc(site['email'])}">Contact</a>
    </footer>
</body>
</html>
"""


def render_teaching(items, site):
    a = site["teaching"]
    base = site["base_url"]
    by_id = {i["id"]: i for i in items}
    web = load_web()
    ld = json.dumps({"@context": "https://schema.org", "@type": "WebPage", "name": a["title"],
                     "url": f"{base}/pages/teaching.html", "description": a["meta"],
                     "about": {"@type": "Person", "@id": base + "/#person", "name": site["name"], "url": base + "/"}},
                    indent=2, ensure_ascii=False)
    mail = esc(site["email"])
    intro = "\n".join("            <p>" + esc(p).replace(mail, f'<a href="mailto:{mail}">{mail}</a>') + "</p>" for p in a["intro"])
    figs = "\n".join(
        f'            <figure class="work-figure">\n'
        f'                <img {img_attrs(p, "(max-width: 768px) 88vw, 460px", web)} alt="{esc(alt)}" decoding="async">\n'
        f'                <figcaption>{esc(cap)}</figcaption>\n            </figure>' for p, alt, cap in a["images"])
    blocks = []
    for head, ids in a["sections"]:
        rows = []
        for iid in ids:
            e = by_id.get(iid)
            if not e:
                continue
            text = a["short"].get(iid) or e.get("description") or e.get("specs") or ""
            title = re.sub(r"^(Lecture|Workshop|Artist Talk and Workshop): ", "", e["title"])
            rows.append(f'                <li>\n                    <h3><a href="all.html?item={esc(iid)}">{esc(title)}</a></h3>\n'
                        f'                    <p class="teach-meta">{esc(e["year"].replace("/", "–").replace("-", "–"))} · {esc(e.get("institution") or "")}</p>\n'
                        f'                    <p>{esc(text)}</p>\n                </li>')
        blocks.append(f'        <section class="work-shows teach-list">\n            <h2>{esc(head)}</h2>\n            <ul>\n' + "\n".join(rows) + "\n            </ul>\n        </section>")
    sections = "\n".join(blocks)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <!-- Generiert von tools/website.py build aus data/site.json ("teaching"). Nicht von Hand aendern. -->
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{esc(a['title'])} - Nickii Schamborski</title>
    <meta name="description" content="{esc(a['meta'])}">
    <link rel="canonical" href="{base}/pages/teaching.html">
    <meta property="og:title" content="{esc(a['title'])} - Nickii Schamborski">
    <meta property="og:description" content="{esc(a['meta'])}">
    <meta property="og:type" content="website">
    <meta property="og:url" content="{base}/pages/teaching.html">
    <meta property="og:image" content="{base}/{url_path(a["images"][0][0])}">
    <meta name="twitter:card" content="summary_large_image">
    {FONTS}
    {icons('../')}
    <link rel="stylesheet" href="../css/style.css?v=20261008">
    <link rel="stylesheet" href="../css/work.css?v=20261229c">
    <script type="application/ld+json">
{ld}
    </script>
</head>
<body class="work-page">
    <a class="skip-link" href="#main">Skip to content</a>
    <header class="work-header">
        <p class="site-name"><a href="../index.html">Nickii Schamborski</a></p>
        <nav class="work-nav" aria-label="Main">
            <a href="all.html?filter=works">Works</a>
            <a href="all.html?filter=all">Archive</a>
            <a href="teaching.html" aria-current="page">Lectures</a>
            <a href="about.html">About</a>
            <a href="cv.html">CV</a>
        </nav>
    </header>
    <main id="main" class="work-main">
        <h1>{esc(a['title'])}</h1>
        <div class="work-text teach-intro">
{intro}
        </div>
        <div class="work-gallery teach-photos">
{figs}
        </div>
{sections}
        <p class="work-links"><a href="mailto:{mail}">Invite Nickii</a> · <a href="cv.html">CV</a> · <a href="about.html">About</a></p>
    </main>
    <footer>
        <a href="../assets/pdfs/Nickii-Schamborski-Portfolio-02-2025-hq.pdf">Portfolio PDF (19 MB)</a> |
        <a href="../newsletter/">Newsletter</a> |
        <a href="../impressum.html">Impressum</a> |
        <a href="../datenschutz.html">Datenschutz</a> |
        <a href="mailto:{esc(site['email'])}">Contact</a>
    </footer>
</body>
</html>
"""


def render_archive(items):
    """Das ganze Archiv als Text. Mit JavaScript ersetzt das Raster diese Liste."""
    out = []
    for i in sorted(items, key=sort_key, reverse=True):
        href = f"../works/{i['id']}.html" if is_work(i) else f"?item={i['id']}"
        facts = " · ".join(esc(x) for x in (i["year"].replace("/", "–"), i.get("type"), i.get("specs"), i.get("institution")) if x)
        row = [f'            <article class="archive-text" id="{esc(i["id"])}">',
               f'                <h2><a href="{esc(href)}">{esc(i["title"])}</a></h2>',
               f'                <p>{facts}</p>']
        if i.get("description"):
            row.append(f'                <p>{esc(re.sub(chr(92) + "s+", " ", i["description"]).strip())}</p>')
        if i.get("collaborators"):
            row.append("                <p>With " + ", ".join(
                f'<a href="{esc(c["url"])}" rel="noopener">{esc(c["name"])}</a>' if c.get("url") else esc(c["name"])
                for c in i["collaborators"]) + "</p>")
        for m in i.get("more_links") or []:
            row.append(f'                <p><a href="{esc(m["url"])}" rel="noopener">{esc(m["label"])} ↗</a></p>')
        if (i.get("link") or "").startswith("http"):
            row.append(f'                <p><a href="{esc(i["link"])}" rel="noopener">{esc(i.get("institution") or "Link")} ↗</a></p>')
        out.append("\n".join(row + ["            </article>"]))
    return "\n".join(out)


def sort_key(item):
    y = year_range(item)[1] or 0
    date = item.get("sort_date") or f"{y}-00"
    return (int(date[:4]), date)


def works_in_order(items):
    return sorted([i for i in items if is_work(i)], key=sort_key, reverse=True)


def render_sitemap(items, site):
    base = site["base_url"]
    urls = ["/", "/pages/about.html", "/pages/teaching.html", "/pages/all.html", "/pages/cv.html", "/newsletter/",
            "/statement.html", "/impressum.html", "/datenschutz.html"]
    urls += [f"/works/{w['id']}.html" for w in works_in_order(items)]
    body = "\n".join(f"  <url><loc>{base}{u}</loc></url>" for u in urls)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            f"{body}\n</urlset>\n")


def render_robots(site):
    return f"User-agent: *\nAllow: /\n\nSitemap: {site['base_url']}/sitemap.xml\n"


# ------------------------------------------------------------ Gesamtlauf

def outputs(items, site, manifest):
    """Alle Textausgaben als {pfad: inhalt}. Dient build und check."""
    out = {}
    by_id = {i["id"]: i for i in items}
    idx_path = os.path.join(ROOT, "index.html")
    with open(idx_path, encoding="utf-8") as fh:
        idx = fh.read()
    idx = replace_block(idx, "jsonld", person_jsonld(items, site), idx_path)
    # Statement und Auswahl stehen nur auf der Startseite, wenn die
    # Markierungen dort vorhanden sind. Ohne sie bleibt sie bei Name und Menue.
    if "<!-- build:statement -->" in idx:
        idx = replace_block(idx, "statement", render_statement(site), idx_path)
    if "<!-- build:featured -->" in idx:
        idx = replace_block(idx, "featured", render_featured(items, site, manifest), idx_path)
    out[idx_path] = idx

    # Das Statement steht auf einer eigenen Seite, die Startseite verlinkt sie.
    st_path = os.path.join(ROOT, "statement.html")
    if os.path.exists(st_path):
        with open(st_path, encoding="utf-8") as fh:
            st = fh.read()
        out[st_path] = replace_block(st, "statement", render_statement(site).replace("            <p>", "        <p>"), st_path)

    cv_path = os.path.join(ROOT, "pages", "cv.html")
    with open(cv_path, encoding="utf-8") as fh:
        cv = fh.read()
    cv = replace_block(cv, "jsonld", person_jsonld(items, site), cv_path)
    cv = replace_block(cv, "cv", render_cv(items, site), cv_path)
    out[cv_path] = cv

    all_path = os.path.join(ROOT, "pages", "all.html")
    with open(all_path, encoding="utf-8") as fh:
        out[all_path] = replace_block(fh.read(), "archive", render_archive(items), all_path)
    out[os.path.join(ROOT, "pages", "about.html")] = render_about(items, site)
    out[os.path.join(ROOT, "pages", "teaching.html")] = render_teaching(items, site)

    works = works_in_order(items)
    for n, w in enumerate(works):
        prev = works[n - 1] if n > 0 else None
        nxt = works[n + 1] if n + 1 < len(works) else None
        out[os.path.join(WORKS_DIR, f"{w['id']}.html")] = render_work(w, by_id, site, (prev, nxt))
    out[os.path.join(ROOT, "sitemap.xml")] = render_sitemap(items, site)
    out[os.path.join(ROOT, "robots.txt")] = render_robots(site)
    return out


def build(items):
    site = load_site()
    written = []
    manifest = build_thumbs(items, written)
    build_web(items + [{"id": "about", "categories": ["works"], "image": site["about"]["image"]},
                       {"id": "teaching", "categories": ["works"], "images": [i[0] for i in site["teaching"]["images"]]}], written)
    build_og_image(site, written)
    build_icons(site, written)
    outs = outputs(items, site, manifest)
    for path, content in outs.items():
        write_if_changed(path, content, written)
    if os.path.isdir(WORKS_DIR):
        for f in os.listdir(WORKS_DIR):
            full = os.path.join(WORKS_DIR, f)
            if f.endswith(".html") and full not in outs:
                os.remove(full)
                written.append(f"entfernt: works/{f}")
    return written


def stale_outputs(items):
    """Pfade, deren Inhalt nicht mehr zu data/ passt. Fuer check."""
    site = load_site()
    manifest = load_manifest()
    stale = []
    for path, content in outputs(items, site, manifest).items():
        try:
            with open(path, encoding="utf-8") as fh:
                if fh.read() != content:
                    stale.append(os.path.relpath(path, ROOT))
        except OSError:
            stale.append(os.path.relpath(path, ROOT) + " (fehlt)")
    want = expected_thumbs(items)
    for iid, src in want.items():
        entry = manifest.get(iid)
        if not entry or entry.get("src") != src or not os.path.exists(os.path.join(ROOT, thumb_rel(iid))):
            stale.append(thumb_rel(iid))
    for iid in manifest:
        if iid not in want:
            stale.append(f"{thumb_rel(iid)} (verwaist)")
    return stale
