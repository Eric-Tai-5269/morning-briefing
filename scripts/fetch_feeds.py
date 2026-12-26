"""每天抓 BBC、半島電視台、NHK 的 RSS，篩掉舊聞後存成 data/feeds.json 給晨報排程讀。

只用 Python 標準函式庫。單一來源失敗會記在 errors，不影響其他來源；全部失敗才算失敗，
這時不覆寫舊檔。
"""
import datetime as dt
import email.utils
import html
import json
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

OUT = "data/feeds.json"
BBC = "https://feeds.bbci.co.uk/"
# 群組, 來源, 網址, 保留幾小時內, 最多幾則
FEEDS = [
    ("頭條", "BBC", BBC + "news/world/rss.xml", 48, 18),
    ("頭條", "Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml", 48, 15),
    ("科技", "BBC", BBC + "news/technology/rss.xml", 96, 15),
    ("運動", "BBC", BBC + "sport/rss.xml", 48, 15),
    ("教育心理", "BBC", BBC + "news/education/rss.xml", 168, 12),
    ("教育心理", "BBC", BBC + "news/health/rss.xml", 96, 10),
    ("日文新聞", "NHK", "https://news.web.nhk/n-data/conf/na/rss/cat0.xml", 48, 10),
]


def clean(text, limit):
    text = re.sub(r"<[^>]+>", " ", html.unescape(text or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def download(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; rss-reader)"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return ET.fromstring(r.read())
        except Exception:
            if attempt == 2:
                raise
            time.sleep(3 * (attempt + 1))


def read(feed, now):
    group, source, url, hours, limit = feed
    items = []
    for it in download(url).iter("item"):
        try:
            when = email.utils.parsedate_to_datetime(it.findtext("pubDate"))
        except (TypeError, ValueError):
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=dt.timezone.utc)
        link = (it.findtext("link") or "").split("?")[0].strip()
        title = clean(it.findtext("title"), 200)
        if not title or not link.startswith("https://") or now - when > dt.timedelta(hours=hours):
            continue
        # 半島的 all.xml 混了影片與評論，只留新聞與運動
        if source == "Al Jazeera" and re.search(r"aljazeera\.com/(video|opinions|program|gallery|podcasts)", link):
            continue
        if source == "BBC" and re.search(r"/(videos|iplayer|sounds)/", link):
            continue
        g = "運動" if source == "Al Jazeera" and "/sports/" in link else group
        items.append((when, g, {"source": source, "title": title, "desc": clean(it.findtext("description"), 400),
                                "url": link, "time": when.astimezone(TPE).strftime("%Y-%m-%d %H:%M")}))
    items.sort(key=lambda x: x[0], reverse=True)
    return items[:limit]


TPE = dt.timezone(dt.timedelta(hours=8))


def main():
    now = dt.datetime.now(dt.timezone.utc)
    groups, errors, seen, ok = {}, [], set(), 0

    def job(feed):
        try:
            return feed, read(feed, now), None
        except Exception as e:
            return feed, [], f"{type(e).__name__}: {e}"

    with ThreadPoolExecutor(len(FEEDS)) as pool:
        for feed, items, err in pool.map(job, FEEDS):
            if err:
                errors.append({"source": feed[1], "url": feed[2], "error": err[:200]})
                print("失敗", feed[1], feed[2], err)
                continue
            ok += 1
            print("成功", feed[1], feed[0], len(items), "則")
            for _, g, item in items:
                if item["url"] not in seen:
                    seen.add(item["url"])
                    groups.setdefault(g, []).append(item)
    if not ok or not seen:
        sys.exit("所有來源都沒有抓到新聞，保留舊的 " + OUT)
    out = {"generated": now.astimezone(TPE).strftime("%Y-%m-%d %H:%M"), "errors": errors, "groups": groups}
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
        f.write("\n")
    print("共", len(seen), "則，寫入", OUT)


if __name__ == "__main__":
    main()
