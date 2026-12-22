import json, os, re, urllib.request
from html.parser import HTMLParser
from urllib.parse import urljoin

BASE = "https://firestormgames.co.uk/"
PAGES = ["card-games/dragonball-super-card-game",
         "collectables/dragonball-z-collectables",
         "latest-and-pre-release/?show=pre-release",
         "latest-and-pre-release/?show=new-release"]
PRODUCT = re.compile(r"https://(www\.)?firestormgames\.co\.uk/[^/?#]*dragon-?ball[^/?#]*$", re.I)
HART = "https://gamersathart.co.uk/wp-json/wc/store/v1/products?search=dragon+ball&per_page=100"
SUMMON = "https://gamesummon.co.uk/wp-json/wc/store/v1/products?search=dragon+ball&per_page=100"
REPUBLIC = "https://www.tabletoprepublic.com/store-products-sitemap.xml"

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (personal stock alert)"})
    return urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")

class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.url, self.text, self.found = None, [], {}
    def handle_starttag(self, tag, attrs):
        if tag == "a":
            url = urljoin(BASE, dict(attrs).get("href") or "")
            self.url, self.text = (url if PRODUCT.match(url) else None), []
    def handle_data(self, data):
        if self.url:
            self.text.append(data)
    def handle_endtag(self, tag):
        if tag == "a" and self.url:
            text = " ".join(" ".join(self.text).split())
            if "in stock" in text.lower():
                self.found[self.url] = {"name": text, "buyable": "unavailable" not in text.lower()}
            self.url = None

def firestorm():
    found = {}
    for page in PAGES:
        parser = Links()
        parser.feed(get(BASE + page))
        found.update(parser.found)
    if not found:
        raise ValueError("no products found")
    return found

def woo(url):
    return {p["permalink"]: {"name": p["name"], "buyable": p["is_in_stock"] and p["is_purchasable"]}
            for p in json.loads(get(url))}

def hart():
    return woo(HART)

def summon():
    return woo(SUMMON)

def republic():
    # New listings only: the sitemap has no stock levels
    urls = re.findall(r"<loc>(.*?)</loc>", get(REPUBLIC))
    if not urls:
        raise ValueError("no products in sitemap")
    return {u: {"name": u.rsplit("/", 1)[-1].replace("-", " "), "buyable": False}
            for u in urls if re.search(r"dragon-?ball", u, re.I)}

def notify(title, message, link):
    body = {"topic": os.environ["NTFY_TOPIC"], "title": title,
            "message": message, "click": link, "priority": 5}
    urllib.request.urlopen(urllib.request.Request("https://ntfy.sh/", json.dumps(body).encode()), timeout=30)

def main():
    if os.environ.get("TEST") == "true":
        notify("Test alert", "Notifications are working", BASE)
    existed = os.path.exists("seen.json")
    seen = json.load(open("seen.json")) if existed else {}
    done = seen.setdefault("_sites", ["firestorm"] if existed else [])
    ok = 0
    for site in (firestorm, hart, republic, summon):
        key = site.__name__
        try:
            found = site()
        except Exception as error:
            print(f"::warning::{key} check failed: {error}")
            continue
        ok += 1
        print(key, len(found), "Dragon Ball products")
        for url, item in found.items():
            old = seen.get(url)
            if key in done:
                if old is None:
                    notify("New Dragon Ball listing", f"{key}: {item['name']}", url)
                elif item["buyable"] and not old["buyable"]:
                    notify("Dragon Ball now available", f"{key}: {item['name']}", url)
            seen[url] = item
        if key not in done:
            done.append(key)
    json.dump(seen, open("seen.json", "w"), indent=1, sort_keys=True)
    if not ok:
        raise SystemExit("All site checks failed")

if __name__ == "__main__":
    main()
