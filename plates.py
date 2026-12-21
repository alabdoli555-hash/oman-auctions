# -*- coding: utf-8 -*-
"""
جامع أرقام السيارات المعروضة للبيع في عُمان -> docs/plates.json
يقرأ الصفحات المسموحة فقط (robots.txt) ويحتفظ بالعروض السابقة حتى تتراكم القائمة.
"""
import json
import os
import re
import time
import urllib.robotparser
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

MUSCAT = timezone(timedelta(hours=4))
NOW = datetime.now(MUSCAT)
OUT = "docs/plates.json"
AGENT = "OmanAuctionsBot"
HDR = {"User-Agent": AGENT + "/1.0 (+https://alabdoli555-hash.github.io/oman-auctions/)",
       "Accept-Language": "ar,en;q=0.8"}
KEEP_DAYS = 21          # العرض اللي ما ظهر من جديد خلال هالمدة ينحذف
MAX_DETAILS = 40        # أقصى عدد إعلانات نفتحها من الداخل في المرة الواحدة

SITES = [
    {"key": "sc", "name": "Sooq Cars", "desc": "أحدث الأرقام المضافة",
     "pages": ["https://sooq-cars.com/om/en/plates"], "link": r"/plates/numbers/(\d+)-"},
    {"key": "on", "name": "عُمانيستا", "desc": "سوق عُمانيستا، قسم لوحات السيارات",
     "pages": ["https://omanista.com/sooqc/vehicles/car-plates"], "link": r"/market/listing/(\d+)", "detail": True},
    {"key": "dz", "name": "dubizzle", "desc": "إعلانات أرقام المركبات (OLX سابقًا)",
     "pages": ["https://www.dubizzle.com.om/en/vehicles/q-car-plate-number/",
               "https://www.dubizzle.com.om/en/vehicles/q-plate-number-for-sale/"], "link": r"/ad/.*?ID(\d+)"},
    {"key": "so", "name": "سوق عُماني", "desc": "لوحات سيارات مميزة للبيع",
     "pages": ["https://sooqomani.com/en/listing-category/cars-vehicles/car-plates/"], "link": r"/listing/([^/?#]+)"},
]

DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789.,")
A2L = {"ا": "A", "أ": "A", "إ": "A", "ب": "B", "ح": "H", "د": "D", "ر": "R", "س": "S", "ط": "T",
       "ك": "K", "ل": "L", "م": "M", "و": "W", "ي": "Y", "ى": "Y"}
LET = "ABDHKLMRSTWY"
CUR = r"(?:ر\.?\s?ع\.?|ريال(?:\s+عماني)?|OMR|R\.?O\.?(?![A-Z]))"
CARS = re.compile(r"nissan|toyota|lexus|honda|hyundai|\bkia\b|\bford\b|tiida|corolla|camry|patrol|نيسان|تويوتا|لكزس|هوندا|هيونداي", re.I)


def clean(s):
    return re.sub(r"\s+", " ", (s or "").translate(DIGITS)).strip()


def find_price(text):
    t = clean(re.sub(r"[|\u200e\u200f\u00a0]", " ", text))
    for rx in (CUR + r"\s*(\d[\d,]*(?:\.\d+)?)", r"(\d[\d,]*(?:\.\d+)?)\s*" + CUR):
        m = re.search(rx, t, re.I)
        if m:
            v = float(m.group(1).replace(",", ""))
            return int(v) if v >= 10 else None       # «1 ريال» يعني السعر عند التواصل
    return None


def find_plates(text):
    """كل الأرقام في النص مع رموزها: [{"n":"758","l":"RR"}, ...]"""
    t = clean(text)
    t = re.sub(r"\d[\d,]*(?:\.\d+)?\s*" + CUR, " ", t, flags=re.I)          # أسعار
    t = re.sub(CUR + r"\s*\d[\d,]*(?:\.\d+)?", " ", t, flags=re.I)
    t = re.sub(r"(?:السعر|سعر|بسعر|المطلوب|مطلوب|price|آخر|اخر)\W{0,4}\d[\d,.]*", " ", t, flags=re.I)
    t = re.sub(r"\+?\d[\d\s-]{6,}\d(?!\d)", lambda m: " " if len(re.sub(r"\D", "", m[0])) in (8, 11, 13) and
               re.search(r"\d{7,}|^\+?968|^[79]\d{3}[\s-]\d{4}$", m[0]) else m[0], t)     # هواتف
    t = re.sub(r"\d+\s*-?\s*digits?", " ", t, flags=re.I)
    t = re.sub(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{4}\b|\b\d{4}-\d{2}-\d{2}\b|\d{1,2}:\d{2}(:\d{2})?", " ", t)
    ar = "[" + "".join(A2L) + "]"
    en = "[" + LET + "]"
    code = rf"(?:{ar}(?:[\s/\-]?(?!و[\s/]*\d){ar})?(?![\u0621-\u064A])|{en}(?:[\s/\-]?{en})?(?![A-Za-z]))"
    out, seen = [], set()
    for m in re.finditer(rf"(?<![\d.,])(\d{{1,5}})(?![\d]|[.,]\d)", t):
        n = m.group(1)
        if n.startswith("0"):
            continue
        after = re.match(rf"[\s/\\\-\"'()«»*]{{0,3}}({code})", t[m.end():])
        before = re.search(rf"(?:^|[\s(\"'])({code})[\s/\\\-]{{1,2}}$", t[:m.start()])
        c = (after or before)
        l = re.sub(r"[\s/\-]", "", c.group(1)) if c else ""
        l = "".join(A2L.get(x, x) for x in l)
        if len(n) < 3 and not l and not re.search(r"رقم\s*\W?\s*$|number\s*$", t[:m.start()], re.I):
            continue                                # رقم قصير بدون رمز: غالبًا مو لوحة
        if n in seen and not l:
            continue
        if (n, l) in seen:
            continue
        out = [p for p in out if not (p["n"] == n and not p["l"])]
        seen |= {n, (n, l)}
        out.append({"n": n, "l": l})
    return out[:12]


def ago(text):
    """«4 days ago» أو «قبل 3 أسابيع» -> وقت تقريبي"""
    t = clean(text).lower()
    m = re.search(r"(\d+)\s*(minute|hour|day|week|month)s?\s*ago", t)
    if m:
        k = {"minute": 1 / 1440, "hour": 1 / 24, "day": 1, "week": 7, "month": 30}[m[2]]
        return NOW - timedelta(days=int(m[1]) * k)
    m = re.search(r"(20\d\d)-(\d\d)-(\d\d)[ t](\d\d):(\d\d)", t)
    if m:
        try:
            return datetime(*map(int, m.groups()), tzinfo=MUSCAT)
        except ValueError:
            pass
    return None


class Web:
    def __init__(self):
        self.s = requests.Session()
        self.s.headers.update(HDR)
        self.robots = {}

    def allowed(self, url):
        base = "{0.scheme}://{0.netloc}".format(urlparse(url))
        if base not in self.robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                r = self.s.get(base + "/robots.txt", timeout=20)
                if r.status_code == 200:
                    rp.parse(r.text.splitlines())
                elif r.status_code in (404, 410):
                    rp.parse([])
                else:
                    rp = None                       # الموقع رافض: ما نقرأ منه
            except requests.RequestException:
                rp = None
            self.robots[base] = rp
        rp = self.robots[base]
        return bool(rp and rp.can_fetch(AGENT, url))

    def get(self, url):
        if not self.allowed(url):
            raise RuntimeError("robots.txt لا يسمح")
        r = self.s.get(url, timeout=30)
        time.sleep(1.5)
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code}")
        r.encoding = "utf-8"
        return r.text


def cards(html, base, link_rx):
    """كل إعلان: الرابط + نص الكرت (أكبر عنصر يحوي هذا الإعلان وحده)"""
    soup = BeautifulSoup(html, "html.parser")
    for x in soup(["script", "style", "noscript"]):
        x.decompose()
    got = {}
    for a in soup.find_all("a", href=True):
        url = urljoin(base, a["href"]).split("#")[0]
        m = re.search(link_rx, url)
        if not m:
            continue
        el = a
        while el.parent and el.parent.name not in ("body", "html", "[document]"):
            ids = {mm.group(1) for x in el.parent.find_all("a", href=True)
                   if (mm := re.search(link_rx, urljoin(base, x["href"])))}
            if len(ids) > 1:
                break
            el = el.parent
        h = el.find(["h1", "h2", "h3", "h4"])
        titles = [clean(x) for x in (h.get_text(" ") if h else "", a.get("title") or "", a.get_text(" ")) if clean(x)]
        text = clean(el.get_text(" | "))
        if m.group(1) not in got or len(text) > len(got[m.group(1)]["text"]):
            got[m.group(1)] = {"id": m.group(1), "url": url, "title": titles[0] if titles else "", "text": text}
    return list(got.values())


def detail(web, url):
    soup = BeautifulSoup(web.get(url), "html.parser")
    h = soup.find("h1")
    metas = [m.get("content") or "" for m in soup.find_all("meta")
             if (m.get("name") or m.get("property")) in ("description", "og:description")]
    return clean(h.get_text(" ") if h else ""), clean(" . ".join(metas))


def make(site, c, extra=""):
    title = c["title"]
    if site["key"] == "sc":                          # الرقم والرمز في الرابط نفسه
        m = re.search(r"/numbers/\d+-(\d{1,5})((?:-[a-z])*)/?$", c["url"])
        plates = [{"n": m[1], "l": m[2].replace("-", "").upper()}] if m else []
        title = "رقم " + m[1] if m else title
    else:
        plates = find_plates(title) or find_plates(extra)
    p = ago(c["text"])
    price = find_price(c["text"])
    if price is None and site["key"] == "on":        # عُمانيستا: السعر آخر خانة وبدون عملة
        m = re.search(r"\|\s*(\d[\d,]*)(?:\.\d+)?\s*$", c["text"])
        v = int(m[1].replace(",", "")) if m else 0
        price = v if v >= 10 else None
    return {"id": f"{site['key']}-{c['id']}", "src": site["name"], "title": title[:140], "plates": plates,
            "price": price, "com": bool(re.search(r"تجاري|commercial", title + " " + extra, re.I)),
            "posted": p.isoformat(timespec="minutes") if p else None, "url": c["url"]}


def run_site(web, site, old):
    items, budget = [], MAX_DETAILS
    for page in site["pages"]:
        for c in cards(web.get(page), page, site["link"]):
            if CARS.search(c["title"]):
                continue                             # سيارة مع رقمها، مو رقم لحاله
            it = make(site, c)
            prev = old.get(it["id"])
            if not it["plates"] and prev and prev.get("checked"):
                it["plates"], it["checked"] = prev["plates"], True
            elif not it["plates"] and site.get("detail") and budget > 0:
                budget -= 1
                try:
                    _, desc = detail(web, c["url"])
                    it = make(site, c, desc)
                    it["checked"] = True
                except (RuntimeError, requests.RequestException):
                    pass
            items.append(it)
    return items


def merge(old, fresh):
    now = NOW.isoformat(timespec="minutes")
    out = dict(old)
    for it in fresh:
        prev = old.get(it["id"], {})
        it["first_seen"] = prev.get("first_seen") or now
        it["last_seen"] = now
        if prev.get("posted") and site_relative(it):
            it["posted"] = prev["posted"]            # «قبل أسبوع» يتغير كل مرة، نثبت أول قراءة
        if it["price"] is None and prev.get("price"):
            it["price"] = prev["price"]              # ما انقرأ السعر هالمرة، نخلي المعروف
        if prev.get("price") and it["price"] and prev["price"] != it["price"]:
            it["was"] = prev["price"]
        elif prev.get("was"):
            it["was"] = prev["was"]
        out[it["id"]] = it
    limit = (NOW - timedelta(days=KEEP_DAYS)).isoformat(timespec="minutes")
    live = {i["src"] for i in fresh if not i["id"].startswith("seed-")}
    rows = [i for i in out.values() if i["last_seen"] >= limit and not (i["id"].startswith("seed-") and i["src"] in live)]
    rows.sort(key=lambda i: i.get("posted") or i["first_seen"], reverse=True)
    uniq, seen = [], {}
    for i in rows:                                   # نفس الرقم والسعر مكرر في نفس المنصة
        k = (i["src"], json.dumps(sorted(p["n"] for p in i["plates"])), i["price"]) if i["plates"] else i["id"]
        if k not in seen:
            seen[k] = i
            uniq.append(i)
        elif not any(p["l"] for p in seen[k]["plates"]):
            seen[k]["plates"] = i["plates"]          # نسخة فيها الرمز
    return uniq


def site_relative(it):
    return it["src"] in ("dubizzle", "سوق عُماني")


def main():
    old = {}
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            old = {i["id"]: i for i in json.load(f)["items"]}
    web, fresh, status = Web(), [], {}
    for s in SITES:
        try:
            got = run_site(web, s, old)
            fresh += got
            status[s["name"]] = "ok" if got else "لا توجد عروض مقروءة"
        except (RuntimeError, requests.RequestException) as e:
            status[s["name"]] = str(e)[:120]
    if not fresh:
        raise SystemExit("ما انقرأت أي منصة: " + json.dumps(status, ensure_ascii=False))
    write(merge(old, fresh), status)


def write(items, status):
    sources = [{"name": s["name"], "desc": s["desc"], "url": s["pages"][0], "ok": status.get(s["name"]) == "ok",
                "count": sum(i["src"] == s["name"] for i in items)} for s in SITES]
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"updated": NOW.isoformat(timespec="seconds"), "items": items, "sources": sources,
                   "status": status}, f, ensure_ascii=False, indent=0)
    print(len(items), "عرض", json.dumps(status, ensure_ascii=False))


if __name__ == "__main__":
    main()
