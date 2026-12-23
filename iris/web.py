"""Internet access for answers: free sources only, no accounts or API keys (budget is INR 0).

- search():  Brave Search results page, then DuckDuckGo HTML, then the Wikipedia API
- news():    Google News RSS (headlines with source and date)
- weather(): Open-Meteo (geocoding + current conditions + today's forecast)
- read():    fetch a result page and keep its readable text

Everything fetched here is UNTRUSTED data. It is only ever shown to the model as reference text inside a
clearly marked block; it can never trigger actions. Fetches are limited to public http(s) hosts so a search
result can't point Iris at this laptop or the home network.
"""
from __future__ import annotations

import concurrent.futures as cf
import html
import ipaddress
import json
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, asdict
from html.parser import HTMLParser
from xml.etree import ElementTree

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
MAX_BYTES = 1_500_000


@dataclass
class Result:
    title: str
    url: str
    snippet: str = ""
    source: str = ""     # site or news outlet
    date: str = ""


class WebError(Exception):
    pass


# ---------------------------------------------------------------------------------------- safe fetching
def _public_host(url: str) -> bool:
    p = urllib.parse.urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        return False
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global:
            return False
    return True


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _public_host(newurl):
            raise WebError(f"redirect to a non-public address blocked: {newurl[:80]}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_CheckedRedirects)


def fetch(url: str, timeout: float = 6, accept: str = "text/html,application/xhtml+xml,*/*;q=0.8") -> tuple[str, str]:
    """GET a public URL; returns (text, content_type). Raises WebError."""
    if not _public_host(url):
        raise WebError(f"not a public web address: {url[:80]}")
    ua = "Iris-assistant/1.0 (personal desktop assistant)" if "wikipedia.org" in url else UA
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": accept, "Accept-Language": "en-IN,en;q=0.9"})
    try:
        with _opener.open(req, timeout=timeout) as r:
            ctype = r.headers.get("Content-Type", "")
            raw = r.read(MAX_BYTES)
            charset = r.headers.get_content_charset() or "utf-8"
    except (urllib.error.URLError, OSError, TimeoutError, ValueError) as e:
        raise WebError(str(e)) from e
    return raw.decode(charset, errors="replace"), ctype


# ------------------------------------------------------------------------------------------------ cache
_cache: dict[str, tuple[float, object]] = {}
CACHE_S = 600


def _cached(key: str, fn):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_S:
        return hit[1]
    val = fn()
    _cache[key] = (time.time(), val)
    if len(_cache) > 64:
        for k in sorted(_cache, key=lambda k: _cache[k][0])[:16]:
            _cache.pop(k, None)
    return val


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def _site(url: str) -> str:
    host = urllib.parse.urlsplit(url).hostname or ""
    return host[4:] if host.startswith("www.") else host


# ----------------------------------------------------------------------------------------------- search
_DDG_A = re.compile(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', re.S)
_DDG_SNIP = re.compile(r'<a[^>]+class="result__snippet"[^>]*>(.*?)</a>', re.S)


def _ddg(query: str, n: int) -> list[Result]:
    page, _ = fetch("https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": query, "kl": "in-en"}))
    links, snippets = _DDG_A.findall(page), _DDG_SNIP.findall(page)
    if not links and "anomaly" in page.lower():
        raise WebError("rate-limited (bot check)")
    out = []
    for i, (href, title) in enumerate(links):
        href = html.unescape(href)
        if "uddg=" in href:                                  # DuckDuckGo wraps result links in a redirect
            href = urllib.parse.parse_qs(urllib.parse.urlsplit(href).query).get("uddg", [href])[0]
        if href.startswith("//"):
            href = "https:" + href
        if "duckduckgo.com/y.js" in href or not href.startswith("http"):   # ads
            continue
        out.append(Result(_clean(title), href, _clean(snippets[i]) if i < len(snippets) else "", _site(href)))
        if len(out) >= n:
            break
    return out


_BRAVE = re.compile(
    r'\{title:"((?:[^"\\]|\\.)*)",url:"[^"]*",full_title:[^,]*,description:"((?:[^"\\]|\\.)*)",page_age:(?:"([^"]*)"|void 0)'
    r'.{0,1500}?meta_url:\{scheme:"(\w+)",netloc:"([^"]+)",hostname:"[^"]+",favicon:\w+,path:"((?:[^"\\]|\\.)*)"', re.S)


def _js(s: str) -> str:
    try:
        return json.loads('"' + s + '"')
    except ValueError:
        return s


def _brave(query: str, n: int) -> list[Result]:
    """Brave Search's results page embeds its results as data; links there go through a script redirect, so
    the address is rebuilt from the site + path it shows (the site's home page when Brave shortens the path)."""
    page, _ = fetch("https://search.brave.com/search?" + urllib.parse.urlencode({"q": query, "source": "web"}))
    out = []
    for title, desc, age, scheme, host, path in _BRAVE.findall(page):
        parts = [x.strip() for x in _js(path).split("\u203a") if x.strip()]
        full = parts and not any("\u2026" in x or " " in x for x in parts)
        url = f"{scheme}://{host}/" + ("/".join(parts) if full else "")
        out.append(Result(_clean(_js(title)), url, _clean(_js(desc)), host[4:] if host.startswith("www.") else host,
                          (age or "")[:10]))
        if len(out) >= n:
            break
    return out


_STOP = set("""a an the of in on at to for from by with about is are was were be been am do does did can could would
should will what who whom whose which when where why how many much me my tell please current currently latest now today
right recent recently there it this that these those and or vs""".split())


def _keywords(query: str) -> str:
    """Wikipedia's search matches words, not questions: "how many people live in India" -> "people live India"."""
    words = [w for w in re.findall(r"[\w'-]+", query) if w.lower() not in _STOP]
    return " ".join(words) or query


def _wikipedia(query: str, n: int) -> list[Result]:
    page, _ = fetch("https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
        {"action": "query", "list": "search", "srsearch": _keywords(query), "format": "json", "srlimit": n}),
        accept="application/json")
    return [Result(h["title"], "https://en.wikipedia.org/wiki/" + urllib.parse.quote(h["title"].replace(" ", "_")),
                   _clean(h.get("snippet")), "en.wikipedia.org", h.get("timestamp", "")[:10])
            for h in json.loads(page).get("query", {}).get("search", [])]


# A source that refuses (HTTP 429, bot check) is rested instead of being hit on every question:
# 10 minutes, doubling up to 2 hours while it keeps refusing.
_rest: dict[str, tuple[float, float]] = {}     # engine -> (resting until, last rest length)


def _limited(e: Exception) -> bool:
    t = str(e).lower()
    return "429" in t or "too many" in t or "rate-limited" in t or "403" in t


def search(query: str, n: int = 5) -> list[Result]:
    """Web results for a query: Brave first, then DuckDuckGo, then Wikipedia (each is free and needs no key;
    any of them can rate-limit a busy client, hence the chain)."""
    def run():
        errors = []
        for name, engine in (("brave", _brave), ("ddg", _ddg), ("wikipedia", _wikipedia)):
            until, length = _rest.get(name, (0.0, 0.0))
            if time.time() < until:
                errors.append(f"{name}: resting after a rate limit")
                continue
            try:
                res = engine(query, n)
                _rest.pop(name, None)
                if res:
                    return res
                errors.append(f"{name}: no results")
            except (WebError, ValueError, KeyError) as e:
                if _limited(e):
                    length = min(7200.0, length * 2 or 600.0)
                    _rest[name] = (time.time() + length, length)
                errors.append(f"{name}: {e}")
        raise WebError("; ".join(errors))
    return _cached("s:" + query.lower(), run)


def news(query: str, n: int = 6) -> list[Result]:
    """Recent headlines (Google News RSS, India edition)."""
    def run():
        url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
            {"q": query, "hl": "en-IN", "gl": "IN", "ceid": "IN:en"}) if query else \
            "https://news.google.com/rss?hl=en-IN&gl=IN&ceid=IN:en"
        page, _ = fetch(url, accept="application/rss+xml,text/xml,*/*")
        try:
            root = ElementTree.fromstring(page)
        except ElementTree.ParseError as e:
            raise WebError(f"news feed unreadable: {e}") from e
        out = []
        for item in root.iter("item"):
            title = _clean(item.findtext("title"))
            src = _clean(item.findtext("source"))
            if src and title.endswith(" - " + src):
                title = title[: -len(src) - 3]
            out.append(Result(title, item.findtext("link") or "", "", src, (item.findtext("pubDate") or "")[:16]))
            if len(out) >= n:
                break
        return out
    return _cached("n:" + query.lower(), run)


# ---------------------------------------------------------------------------------------------- weather
_WMO = {0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "fog",
        51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 61: "light rain", 63: "rain", 65: "heavy rain",
        71: "light snow", 73: "snow", 75: "heavy snow", 80: "rain showers", 81: "rain showers",
        82: "violent rain showers", 95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with hail"}


# Old names people still say; the geocoder only knows the official ones ("Bangalore" found a town in Pakistan).
CITY_ALIASES = {"bangalore": "Bengaluru", "bombay": "Mumbai", "madras": "Chennai", "calcutta": "Kolkata",
                "gurgaon": "Gurugram", "poona": "Pune", "mysore": "Mysuru", "trivandrum": "Thiruvananthapuram",
                "baroda": "Vadodara", "benares": "Varanasi", "banaras": "Varanasi", "pondicherry": "Puducherry",
                "cochin": "Kochi", "mangalore": "Mangaluru", "belgaum": "Belagavi", "calicut": "Kozhikode",
                "allahabad": "Prayagraj", "simla": "Shimla", "vizag": "Visakhapatnam", "hubli": "Hubballi"}


def weather(place: str, country: str = "IN") -> dict:
    """Current weather and today's range for a place name. Raises WebError if the place isn't found."""
    place = CITY_ALIASES.get(place.strip().lower(), place.strip())

    def run():
        geo, _ = fetch("https://geocoding-api.open-meteo.com/v1/search?" +
                       urllib.parse.urlencode({"name": place, "count": 10, "language": "en"}), accept="application/json")
        hits = json.loads(geo).get("results") or []
        if not hits:
            raise WebError(f"couldn't find a place called {place!r}")
        # "Bangalore" alone first matched a small town in Pakistan: prefer the owner's country, then the
        # biggest place of that name (anyone asking about another country names it: "Paris, Texas").
        g = max(hits, key=lambda h: (h.get("country_code") == country, h.get("population") or 0))
        fc, _ = fetch("https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode({
            "latitude": g["latitude"], "longitude": g["longitude"], "timezone": "auto", "forecast_days": 1,
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code"}),
            accept="application/json")
        d = json.loads(fc)
        cur, day = d["current"], d["daily"]
        return {
            "place": ", ".join(x for x in (g.get("name"), g.get("admin1"), g.get("country")) if x),
            "time": cur.get("time"),
            "now": _WMO.get(cur.get("weather_code"), "unknown"),
            "temp_c": cur.get("temperature_2m"), "feels_like_c": cur.get("apparent_temperature"),
            "humidity_pct": cur.get("relative_humidity_2m"), "wind_kmh": cur.get("wind_speed_10m"),
            "today": _WMO.get(day["weather_code"][0], "unknown"),
            "min_c": day["temperature_2m_min"][0], "max_c": day["temperature_2m_max"][0],
            "rain_chance_pct": day["precipitation_probability_max"][0],
            "source": "Open-Meteo", "url": f"https://open-meteo.com/en/docs#latitude={g['latitude']}&longitude={g['longitude']}",
        }
    return _cached("w:" + place.lower(), run)


# --------------------------------------------------------------------------------------- reading a page
class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "header", "footer", "form", "aside", "iframe", "button", "select"}
    KEEP = {"p", "li", "h1", "h2", "h3", "td", "th", "blockquote", "dd", "pre"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.depth = 0
        self.buf: list[str] = []
        self.blocks: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.KEEP:
            self._flush()

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        elif tag in self.KEEP:
            self._flush()

    def handle_data(self, data):
        if not self.skip:
            self.buf.append(data)

    def _flush(self):
        t = re.sub(r"\s+", " ", "".join(self.buf)).strip()
        self.buf = []
        if len(t) >= 40 or (self.blocks and 15 <= len(t) and t[-1:] in ".:"):
            self.blocks.append(t)


def readable(page: str, limit: int = 1500) -> str:
    p = _Text()
    try:
        p.feed(page)
        p.close()
    except Exception:  # malformed html: keep what was parsed
        pass
    p._flush()
    out, size = [], 0
    for b in p.blocks:
        if b in out:
            continue
        out.append(b)
        size += len(b) + 1
        if size >= limit:
            break
    return "\n".join(out)[:limit]


def _wiki_summary(url: str, limit: int) -> str | None:
    """Wikipedia articles: the plain-text introduction (a few KB instead of a 1 MB page, so it arrives in well
    under a second). The whole intro, not just the first paragraph: results such as a final's winner are often
    in the second paragraph."""
    p = urllib.parse.urlsplit(url)
    if not (p.hostname or "").endswith("wikipedia.org") or not p.path.startswith("/wiki/"):
        return None
    title = urllib.parse.unquote(p.path[len("/wiki/"):])
    page, _ = fetch(f"https://{p.hostname}/w/api.php?" + urllib.parse.urlencode(
        {"action": "query", "prop": "extracts", "exintro": 1, "explaintext": 1, "redirects": 1,
         "titles": title, "format": "json"}), accept="application/json")
    pages = json.loads(page).get("query", {}).get("pages", {})
    text = " ".join((pg.get("extract") or "") for pg in pages.values())
    return re.sub(r"\s+", " ", text).strip()[:limit]


def read(url: str, limit: int = 1500, timeout: float = 4) -> str:
    def run():
        wiki = _wiki_summary(url, limit)
        if wiki is not None:
            return wiki
        page, ctype = fetch(url, timeout=timeout)
        if "html" not in ctype and "text/plain" not in ctype:
            return ""
        return readable(page, limit) if "html" in ctype else page[:limit]
    return _cached(f"r:{limit}:{url}", run)


def gather(query: str, n: int = 5, read_top: int = 2, deadline_s: float = 4.5) -> list[dict]:
    """Search, then read the top pages in parallel (each page gets what time is left). Returns sources with
    `text` (page extract, or the snippet if the page couldn't be read in time)."""
    results = search(query, n)
    sources = [asdict(r) | {"text": ""} for r in results]
    if read_top and sources:
        pool = cf.ThreadPoolExecutor(max_workers=read_top)
        deep = [s for s in sources if urllib.parse.urlsplit(s["url"]).path.strip("/")][:read_top]
        futs = {pool.submit(read, s["url"]): s for s in deep}
        try:
            for f in cf.as_completed(futs, timeout=deadline_s):
                try:
                    futs[f]["text"] = f.result()
                except Exception:
                    pass
        except cf.TimeoutError:
            pass
        pool.shutdown(wait=False, cancel_futures=True)
    return sources
