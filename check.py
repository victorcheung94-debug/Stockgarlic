import json, os, re, urllib.request
from html.parser import HTMLParser
from urllib.parse import urljoin

BASE = "https://firestormgames.co.uk/"
PAGES = ["card-games/dragonball-super-card-game",
         "collectables/dragonball-z-collectables",
         "latest-and-pre-release/?show=pre-release",
         "latest-and-pre-release/?show=new-release"]
# Product links sit at the top level and contain "dragon-ball" or "dragonball"
PRODUCT = re.compile(r"https://(www\.)?firestormgames\.co\.uk/[^/?#]*dragon-?ball[^/?#]*$", re.I)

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
            if "in stock" in text.lower():  # the product card, not the VIEW button
                self.found[self.url] = {"name": text, "buyable": "unavailable" not in text.lower()}
            self.url = None

def notify(title, message, link):
    body = {"topic": os.environ["NTFY_TOPIC"], "title": title,
            "message": message, "click": link, "priority": 5}
    urllib.request.urlopen(urllib.request.Request("https://ntfy.sh/", json.dumps(body).encode()), timeout=30)

def main():
    if os.environ.get("TEST") == "true":
        notify("Test alert", "Notifications are working", BASE)
    found = {}
    for page in PAGES:
        req = urllib.request.Request(BASE + page, headers={"User-Agent": "Mozilla/5.0 (personal stock alert)"})
        parser = Links()
        parser.feed(urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace"))
        found.update(parser.found)
    if not found:
        raise SystemExit("No products found: the site may have changed or blocked the check")
    first_run = not os.path.exists("seen.json")
    seen = {} if first_run else json.load(open("seen.json"))
    for url, item in found.items():
        old = seen.get(url)
        if not first_run:
            if old is None:
                notify("New Dragon Ball listing", item["name"], url)
            elif item["buyable"] and not old["buyable"]:
                notify("Dragon Ball now available", item["name"], url)
        seen[url] = item
    json.dump(seen, open("seen.json", "w"), indent=1, sort_keys=True)
    print(len(found), "products checked")

main()
