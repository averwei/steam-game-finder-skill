#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""steam_find.py - 免 API Key 的 Steam 商店选游戏脚本。

子命令:
  tags   串标签名/ID 校验并解析成 Steam 标签
  search 按标签 + 条件筛游戏(价格/好评率/评测数/发售年/中文支持)
  like   按一款游戏找相似游戏(Steam 官方"更多类似" + 标签重合度排序)
  info   单款游戏的商店详情与标签

只用标准库: python steam_find.py --help
"""

import argparse
import json
import os
import re
import sys
import tempfile
import time
import unicodedata
import urllib.parse
import urllib.request
from html import unescape

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
TAG_CACHE_TTL = 7 * 86400
_PROXY = None
SORT_MAP = {
    "relevance": "",
    "reviews": "Reviews_DESC",
    "rating": "Reviews_DESC",
    "release": "Released_DESC",
    "new": "Released_DESC",
    "price_asc": "Price_ASC",
    "price_desc": "Price_DESC",
}


# ------------------------------------------------------------------ http
def _detect_proxy():
    """优先环境变量, 其次 Windows 系统代理(Clash 等), 否则直连"""
    for key in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy", "HTTP_PROXY", "http_proxy"):
        val = os.environ.get(key)
        if val:
            return val
    if os.name == "nt":
        try:
            import winreg

            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
            )
            enabled = winreg.QueryValueEx(key, "ProxyEnable")[0]
            server = winreg.QueryValueEx(key, "ProxyServer")[0]
            if enabled and server:
                if "=" in server:  # http=host:port;https=host:port
                    parts = dict(p.split("=", 1) for p in server.split(";") if "=" in p)
                    server = parts.get("https") or parts.get("http") or ""
                if server:
                    return server if "://" in server else "http://" + server
        except Exception:  # noqa: BLE001
            pass
    return None


_OPENER = None


def _opener():
    global _OPENER
    if _OPENER is None:
        proxy = _PROXY if _PROXY is not None else _detect_proxy()
        if proxy:
            _OPENER = urllib.request.build_opener(
                urllib.request.ProxyHandler({"http": proxy, "https": proxy})
            )
        else:
            _OPENER = urllib.request.build_opener()
    return _OPENER


def fetch(url, timeout=30, retries=3):
    err = None
    for i in range(retries):
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"},
            )
            with _opener().open(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001
            err = exc
            time.sleep(1.5 * (i + 1))
    hint = ""
    if "store.steampowered.com" in url:
        hint = " (国内直连商店常被阻断, 检查 Clash 等代理是否开启)"
    raise SystemExit("[steam_find] 请求失败: %s (%s)%s" % (url, err, hint))


def fetch_json(url):
    return json.loads(fetch(url))


# ------------------------------------------------------------------ tags
def _cached_json(url, filename, ttl=TAG_CACHE_TTL):
    cache = os.path.join(tempfile.gettempdir(), filename)
    if os.path.exists(cache) and time.time() - os.path.getmtime(cache) < ttl:
        try:
            with open(cache, encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:  # noqa: BLE001
            pass
    data = fetch_json(url)
    try:
        with open(cache, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
    except Exception:  # noqa: BLE001
        pass
    return data


def all_tags():
    """官方英文标签表(用于把用户/模型给的英文标签名解析成 tagid)"""
    return _cached_json(
        "https://store.steampowered.com/tagdata/populartags/english", "steam_find_tags_en.json"
    )


def resolve_tags(names):
    """把 ['Roguelike','Farming Sim', 1716] 解析成 [{'tagid':..,'name':..}]"""
    tags = all_tags()
    by_lower = {t["name"].lower(): t for t in tags}
    out, problems = [], []
    for raw in names:
        key = str(raw).strip().lower()
        if not key:
            continue
        if key.isdigit():
            hit = next((t for t in tags if str(t["tagid"]) == key), None)
            out.append(hit or {"tagid": int(key), "name": key})
            continue
        if key in by_lower:
            out.append(by_lower[key])
            continue
        cands = [t for t in tags if key in t["name"].lower()]
        if len(cands) == 1:
            out.append(cands[0])
        elif cands:
            problems.append("  '%s' 有歧义, 候选: %s" % (raw, ", ".join(c["name"] for c in cands[:8])))
        else:
            loose = [t for t in tags if all(w in t["name"].lower() for w in key.split())]
            if len(loose) == 1:
                out.append(loose[0])
            else:
                problems.append("  '%s' 未找到(Steam 标签用官方英文名, 先查 references/tag-playbook.md)" % raw)
    if problems:
        raise SystemExit("[steam_find] 标签解析失败:\n" + "\n".join(problems))
    return out


# ------------------------------------------------------------------ parse
def _num(text, default=0):
    try:
        return int(str(text).replace(",", "").strip())
    except (TypeError, ValueError):
        return default


def _iso_date(text):
    """'2016 年 2 月 26 日' / 'Feb 26, 2016' -> '2016-02-26'"""
    text = (text or "").strip()
    m = re.search(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})", text)
    if m:
        return "%s-%02d-%02d" % (m.group(1), int(m.group(2)), int(m.group(3)))
    m = re.search(r"([A-Za-z]{3})\w*\s+(\d{1,2}),?\s+(\d{4})", text)
    m2 = re.search(r"(\d{1,2})\s+([A-Za-z]{3})\w*,?\s+(\d{4})", text)
    months = {mm: i for i, mm in enumerate(
        ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}
    if m and m.group(1)[:3] in months:
        return "%s-%02d-%02d" % (m.group(3), months[m.group(1)[:3]], int(m.group(2)))
    if m2 and m2.group(2)[:3] in months:
        return "%s-%02d-%02d" % (m2.group(3), months[m2.group(2)[:3]], int(m2.group(1)))
    return text[:24]


def _clean(text):
    return unescape(re.sub(r"<[^>]+>", " ", text or "")).strip()


TAG_NAMES_BY_ID = {}


def tag_names_for_ids(ids):
    """tagid -> 中文标签名(中文表缺失时退回英文)"""
    global TAG_NAMES_BY_ID
    if not TAG_NAMES_BY_ID:
        names = {str(t["tagid"]): t["name"] for t in all_tags()}
        try:
            zh = _cached_json(
                "https://store.steampowered.com/tagdata/populartags/schinese",
                "steam_find_tags_zh.json",
            )
            names.update({str(t["tagid"]): t["name"] for t in zh})
        except SystemExit:
            pass
        TAG_NAMES_BY_ID = names
    return [TAG_NAMES_BY_ID.get(str(i), str(i)) for i in ids]


def load_results_html(raw):
    """search/results?infinite=1 返回的是 {"success":1,"results_html":...}"""
    try:
        data = json.loads(raw)
    except ValueError:
        return raw
    if isinstance(data, dict) and "results_html" in data:
        return data["results_html"]
    return raw


def parse_search_rows(html):
    rows = []
    for part in html.split('<a href="https://store.steampowered.com/app/')[1:]:
        chunk = part.split("</a>")[0]
        m = re.match(r"(\d+)/", chunk)
        if not m:
            continue
        appid = m.group(1)

        tagids = []
        tids_m = re.search(r'data-ds-tagids="\[([\d,\s]*)\]"', chunk)
        if tids_m:
            tagids = [t for t in re.split(r"[,\s]+", tids_m.group(1)) if t]

        name_m = re.search(r'<span class="title">(.*?)</span>', chunk, re.S)
        name = _clean(name_m.group(1)) if name_m else ""
        if not name:
            continue

        rel_m = re.search(r'class="[^"]*search_released[^"]*"[^>]*>(.*?)</div>', chunk, re.S)
        release = _clean(rel_m.group(1)) if rel_m else ""

        tip_m = re.search(r'data-tooltip-html="(.*?)"', chunk, re.S)
        tip = unescape(tip_m.group(1)) if tip_m else ""
        label = ""
        pct, count = None, 0
        if tip:
            pct_m = re.search(r"(\d+)\s*%", tip)
            pct = _num(pct_m.group(1)) if pct_m else None
            numbers = [int(n.replace(",", "")) for n in re.findall(r"[\d][\d,]*", tip)]
            numbers = [n for n in numbers if n > (pct or 0) and n > 100]
            count = max(numbers) if numbers else 0
            label = tip.split("<br>")[0].strip()

        price_final = None
        pf_m = re.search(r'data-price-final="(\d+)"', chunk)
        if pf_m:
            price_final = _num(pf_m.group(1))
        price_txt = ""
        price_m = re.search(r'class="discount_final_price">(.*?)</div>', chunk, re.S)
        if price_m:
            price_txt = _clean(price_m.group(1))
        if not price_txt and "免费" in chunk:
            price_txt = "免费开玩"
        orig_m = re.search(r'class="discount_original_price">(.*?)</div>', chunk, re.S)
        original_txt = _clean(orig_m.group(1)) if orig_m else ""

        disc_m = re.search(r'data-discount="(-?\d+)"', chunk)
        discount = _num(disc_m.group(1)) if disc_m else 0

        platforms = [p for p in ("win", "mac", "linux") if 'platform_img %s' % p in chunk]

        rows.append(
            {
                "appid": appid,
                "name": name,
                "price_cents": price_final,
                "price": (price_final / 100.0) if price_final is not None else None,
                "price_text": price_txt,
                "original_price_text": original_txt,
                "discount_pct": abs(discount),
                "review_pct": pct,
                "review_count": count,
                "review_label": label,
                "release": _iso_date(release),
                "platforms": platforms,
                "tag_ids": tagids,
                "tags": tag_names_for_ids(tagids) if tagids else [],
                "url": "https://store.steampowered.com/app/%s" % appid,
            }
        )
    return rows


def appdetails(appids, cc="cn", lang="schinese"):
    """逐个查询(Steam 现在对 appids 逗号列表返回 400)"""
    out = {}
    for aid in [str(a) for a in appids]:
        url = "https://store.steampowered.com/api/appdetails?appids=%s&cc=%s&l=%s" % (
            aid,
            cc,
            lang,
        )
        try:
            data = fetch_json(url)
        except SystemExit:
            raise
        except Exception:  # noqa: BLE001
            data = {}
        item = data.get(aid) or {}
        if item.get("success") and item.get("data"):
            out[aid] = item["data"]
        time.sleep(0.45)
    return out


def app_page_meta(appid, cc="cn", lang="schinese"):
    """从商店页面抓标签 + 好评率(全部评测优先, 否则最近评测)"""
    meta = {"tags": [], "review_pct": None, "review_count": 0, "review_label": ""}
    try:
        html = fetch("https://store.steampowered.com/app/%s/?cc=%s&l=%s" % (appid, cc, lang))
    except SystemExit:
        return meta

    seen, tags = set(), []
    for t in re.findall(r'class="app_tag"[^>]*>\s*(.*?)\s*</a>', html, re.S):
        t = _clean(t)
        if t and t.lower() not in seen:
            seen.add(t.lower())
            tags.append(t)
    meta["tags"] = tags[:15]

    rows = []
    for block in html.split('class="user_reviews_summary_row"')[1:]:
        block = block[:1200]
        tip_m = re.search(r'data-tooltip-html="([^"]*)"', block)
        lab_m = re.search(r'class="game_review_summary[^"]*"[^>]*>([^<]+)<', block)
        sub_m = re.search(r'class="subtitle column">([^<]+)<', block)
        tip = unescape(tip_m.group(1)) if tip_m else ""
        pct_m = re.search(r"(\d+)\s*%", tip)
        nums = [int(n.replace(",", "")) for n in re.findall(r"[\d][\d,]*", tip)]
        pct = _num(pct_m.group(1)) if pct_m else None
        nums = [n for n in nums if n > (pct or 0) and n > 30]
        rows.append({
            "subtitle": _clean(sub_m.group(1)) if sub_m else "",
            "label": _clean(lab_m.group(1)) if lab_m else "",
            "pct": pct,
            "count": max(nums) if nums else 0,
        })
    if rows:
        # "全部评测" 行没有小标题, 用评测数最大的那行代表总体口碑
        pick = max(rows, key=lambda r: r["count"] or 0)
        meta.update(review_pct=pick["pct"], review_count=pick["count"], review_label=pick["label"])
    return meta


def app_tags(appid, cc="cn", lang="schinese"):
    return app_page_meta(appid, cc=cc, lang=lang)["tags"]


def resolve_app(query, cc="cn"):
    """游戏名或 AppID -> (appid, 显示名); 名字完全匹配优先, 避免 'Hades' 命中续作"""
    q = str(query).strip()
    if q.isdigit():
        return q, q
    data = fetch_json(
        "https://store.steampowered.com/api/storesearch/?term=%s&l=schinese&cc=%s"
        % (urllib.parse.quote(q), cc)
    )
    items = data.get("items") or []
    if not items:
        raise SystemExit("[steam_find] 搜不到 '%s', 换个更正式的名字试试" % q)

    def norm(s):
        return re.sub(r"[™®:：\-–—\s]+", "", str(s)).lower()

    want = norm(q)
    for item in items:
        if norm(item.get("name", "")) == want:
            return str(item["id"]), item.get("name", q)
    for item in items:
        if want and want in norm(item.get("name", "")):
            return str(item["id"]), item.get("name", q)
    return str(items[0]["id"]), items[0].get("name", q)


# ------------------------------------------------------------------ filters
def keep(row, args):
    if args.min_review and (row.get("review_pct") or 0) < args.min_review:
        return False
    if args.min_reviews and (row.get("review_count") or 0) < args.min_reviews:
        return False
    if args.max_price is not None:
        price = row.get("price")
        if price is None:
            return False
        if price > args.max_price:
            return False
    if args.min_year:
        m = re.search(r"(19|20)\d{2}", row.get("release") or "")
        if not m or int(m.group(0)) < args.min_year:
            return False
    return True


# ------------------------------------------------------------------ output
def _width(text):
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def _pad(text, width):
    text = str(text)
    return text + " " * max(0, width - _width(text))


def print_table(rows, show_tags=False):
    if not rows:
        print("(没有符合条件的游戏, 试试放宽 --min-review / --min-reviews / --max-price)")
        return
    head = ["AppID", "游戏", "价格", "好评", "评测数", "发售"]
    if show_tags:
        head.append("标签")
    data = []
    for r in rows:
        price = r.get("price_text") or ("%.2f" % r["price"] if r.get("price") is not None else "—")
        if r.get("discount_pct"):
            price = "-%d%% %s" % (r["discount_pct"], price)
        review = "%d%%" % r["review_pct"] if r.get("review_pct") else "—"
        count = "{:,}".format(r["review_count"]) if r.get("review_count") else "—"
        line = [
            r["appid"],
            r["name"][:42],
            price[:16],
            review,
            count,
            (r.get("release") or "—")[:12],
        ]
        if show_tags:
            tags_txt, used = [], 0
            for t in (r.get("tags") or [])[:6]:
                if used + _width(t) + 2 > 46:
                    break
                tags_txt.append(t)
                used += _width(t) + 2
            line.append(", ".join(tags_txt))
        data.append(line)
    widths = [max(_width(str(h)), *[_width(str(row[i])) for row in data]) for i, h in enumerate(head)]
    print("  ".join(_pad(h, widths[i]) for i, h in enumerate(head)))
    print("  ".join("─" * w for w in widths))
    for row in data:
        print("  ".join(_pad(c, widths[i]) for i, c in enumerate(row)))


def emit(rows, args, show_tags=False):
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        print_table(rows, show_tags=show_tags)


# ------------------------------------------------------------------ commands
def cmd_tags(args):
    tags = resolve_tags(args.names)
    for t in tags:
        print("%-10s %s" % (t["tagid"], t["name"]))
    if not tags:
        raise SystemExit("[steam_find] 没有解析出标签")


def cmd_search(args):
    tag_names = [t for t in (args.tags or []) if t]
    if not tag_names:
        raise SystemExit("[steam_find] search 需要 --tags, 例如 --tags \"Roguelike,Action Roguelike\"")
    tags = resolve_tags(tag_names)
    tag_ids = ",".join(str(t["tagid"]) for t in tags)

    base = (
        "https://store.steampowered.com/search/results/?query&start={start}&count=100"
        "&dynamic_data=&sort_by={sort}&tags={tags}&category1=998&infinite=1&cc={cc}"
    )
    params = []
    if args.max_price is not None:
        params.append("maxprice=%d" % int(args.max_price))
    if args.lang:
        params.append("supportedlang=%s" % args.lang)
    if args.specials:
        params.append("specials=1")
    extra = ("&" + "&".join(params)) if params else ""

    sort = SORT_MAP.get(args.sort, "")
    exclude_ids = {str(t["tagid"]) for t in resolve_tags(args.exclude)} if args.exclude else set()
    found, seen = [], set()
    for page in range(max(1, args.pages)):
        url = base.format(start=page * 100, sort=sort, tags=tag_ids, cc=args.cc) + extra
        rows = parse_search_rows(load_results_html(fetch(url)))
        for row in rows:
            if row["appid"] in seen:
                continue
            seen.add(row["appid"])
            if exclude_ids and set(row.get("tag_ids") or []) & exclude_ids:
                continue
            if keep(row, args):
                found.append(row)
        if len(rows) < 100:
            break
        time.sleep(0.6)

    if args.sort == "rating":
        found.sort(key=lambda r: (r.get("review_pct") or 0, r.get("review_count") or 0), reverse=True)
    elif args.sort == "reviews":
        found.sort(key=lambda r: r.get("review_count") or 0, reverse=True)
    elif args.sort == "price_asc":
        found.sort(key=lambda r: (r.get("price") if r.get("price") is not None else 10**9))
    elif args.sort == "price_desc":
        found.sort(key=lambda r: (r.get("price") if r.get("price") is not None else -1), reverse=True)

    found = found[: args.limit]
    if not args.json:
        print("查询: 标签 = %s%s" % (" AND ".join(t["name"] for t in tags), extra.replace("&", " ") ))
        if exclude_ids:
            print("排除: %s" % ", ".join(t["name"] for t in resolve_tags(args.exclude)))
        print()
    emit(found, args, show_tags=True)


def cmd_like(args):
    anchor_id, anchor_name = resolve_app(args.app, cc=args.cc)
    anchor_tags = app_tags(anchor_id, cc=args.cc, lang=args.lang_out)
    html = fetch(
        "https://store.steampowered.com/recommended/morelike/app/%s/?cc=%s&l=%s"
        % (anchor_id, args.cc, args.lang_out)
    )
    ids, seen = [], {anchor_id}
    for aid in re.findall(r'data-ds-appid="(\d+)"', html):
        if aid not in seen:
            seen.add(aid)
            ids.append(aid)
    if not ids:
        raise SystemExit("[steam_find] Steam 没给出 '%s' 的相似列表" % anchor_name)

    pool = ids[: args.pool]
    details = appdetails(pool, cc=args.cc, lang=args.lang_out)

    rows = []
    for aid in pool:
        d = details.get(aid)
        if not d or d.get("type") != "game":
            continue
        price_ov = d.get("price_overview") or {}
        row = {
            "appid": aid,
            "name": d.get("name", ""),
            "price": (price_ov.get("final", 0) / 100.0) if price_ov else (0.0 if d.get("is_free") else None),
            "price_text": price_ov.get("final_formatted", "免费" if d.get("is_free") else ""),
            "discount_pct": price_ov.get("discount_percent", 0),
            "review_count": (d.get("recommendations") or {}).get("total", 0),
            "review_pct": None,
            "release": _iso_date((d.get("release_date") or {}).get("date", "")),
            "genres": [g.get("description") for g in (d.get("genres") or [])],
            "short_description": re.sub(r"<[^>]+>", "", d.get("short_description", "")),
            "url": "https://store.steampowered.com/app/%s" % aid,
            "tags": [],
            "overlap": [],
        }
        rows.append(row)

    if args.with_tags and rows:
        rows = rows[: max(args.limit, 8)]
        anchor_set = {t.lower() for t in anchor_tags}
        for row in rows:
            meta = app_page_meta(row["appid"], cc=args.cc, lang=args.lang_out)
            row["tags"] = meta["tags"]
            row["overlap"] = [t for t in meta["tags"] if t.lower() in anchor_set]
            if meta["review_pct"]:
                row["review_pct"] = meta["review_pct"]
                row["review_label"] = meta["review_label"]
                row["review_count"] = meta["review_count"] or row["review_count"]
        rows.sort(key=lambda r: (len(r["overlap"]), r.get("review_count") or 0), reverse=True)
    else:
        rows.sort(key=lambda r: r.get("review_count") or 0, reverse=True)

    rows = [r for r in rows if keep(r, args)][: args.limit]
    if not args.json:
        print("锚点: %s (AppID %s)" % (anchor_name, anchor_id))
        if anchor_tags:
            print("它的标签: %s" % ", ".join(anchor_tags[:10]))
        print()
    emit(rows, args, show_tags=True)


def cmd_info(args):
    appid, name = resolve_app(args.app, cc=args.cc)
    detail = (appdetails([appid], cc=args.cc, lang=args.lang_out) or {}).get(appid, {})
    meta = app_page_meta(appid, cc=args.cc, lang=args.lang_out)
    tags = meta["tags"]
    price_ov = detail.get("price_overview") or {}
    info = {
        "appid": appid,
        "name": detail.get("name", name),
        "type": detail.get("type"),
        "price": price_ov.get("final_formatted") or ("免费" if detail.get("is_free") else "—"),
        "discount_pct": price_ov.get("discount_percent", 0),
        "release": (detail.get("release_date") or {}).get("date"),
        "developers": detail.get("developers"),
        "publishers": detail.get("publishers"),
        "genres": [g.get("description") for g in (detail.get("genres") or [])],
        "categories": [c.get("description") for c in (detail.get("categories") or [])][:12],
        "tags": tags,
        "review_count": (detail.get("recommendations") or {}).get("total"),
        "review_pct": meta["review_pct"],
        "review_label": meta["review_label"],
        "metacritic": (detail.get("metacritic") or {}).get("score"),
        "languages": re.sub(r"<[^>]+>", "", detail.get("supported_languages", "") or ""),
        "short_description": re.sub(r"<[^>]+>", "", detail.get("short_description", "") or ""),
        "url": "https://store.steampowered.com/app/%s" % appid,
    }
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return
    print("%s  (AppID %s)" % (info["name"], appid))
    print("价格: %s%s    好评: %s%s    发售: %s    媒体评分: %s"
          % (info["price"],
             " (-%d%%) " % info["discount_pct"] if info["discount_pct"] else "",
             ("%d%%" % info["review_pct"]) if info["review_pct"] else "—",
             " / %s" % info["review_label"] if info["review_label"] else "",
             info["release"] or "—",
             info["metacritic"] or "—"))
    print("评测数: %s" % ("{:,}".format(info["review_count"]) if info["review_count"] else "—"))
    print("类型: %s" % ", ".join(info["genres"] or []))
    print("标签: %s" % ", ".join(tags or []))
    print("开发/发行: %s / %s" % (", ".join(info["developers"] or []), ", ".join(info["publishers"] or [])))
    print("简介: %s" % info["short_description"][:200])
    print("链接: %s" % info["url"])


# ------------------------------------------------------------------ cli
def main():
    p = argparse.ArgumentParser(description="免 Key 的 Steam 选游戏脚本")
    sub = p.add_subparsers(dest="cmd", required=True)

    t = sub.add_parser("tags", help="解析标签名/ID")
    t.add_argument("names", nargs="+", help="标签名(英文官方名)或 tagid")

    def common(sp):
        sp.add_argument("--cc", default="cn", help="区域, 默认 cn(人民币)")
        sp.add_argument("--lang-out", default="schinese", help="商店文案语言, 默认 schinese")
        sp.add_argument("--json", action="store_true", help="输出 JSON")
        sp.add_argument("--min-review", type=int, default=None, help="最低好评率 %%, 如 85")
        sp.add_argument("--min-reviews", type=int, default=None, help="最低评测数, 如 500")
        sp.add_argument("--max-price", type=float, default=None, help="最高价格(该区域货币), 0 = 只要免费")
        sp.add_argument("--min-year", type=int, default=None, help="最早发售年份, 如 2020")
        sp.add_argument("--exclude", nargs="*", default=[], help="排除含这些标签的游戏, 如 --exclude Horror")
        sp.add_argument("--proxy", default=None, help="代理地址, 如 http://127.0.0.1:7890; 默认读环境变量/系统代理")
        sp.add_argument("--no-proxy", dest="no_proxy", action="store_true", help="强制直连")

    s = sub.add_parser("search", help="按标签筛游戏")
    s.add_argument("--tags", nargs="+", required=True, help="标签名, 多个 = 同时满足(AND)")
    s.add_argument("--limit", type=int, default=10)
    s.add_argument("--pages", type=int, default=2, help="翻页数, 每页 100 条")
    s.add_argument("--sort", default="relevance",
                   choices=["relevance", "reviews", "rating", "release", "price_asc", "price_desc"])
    s.add_argument("--lang", default=None, help="要求支持的语言, 如 schinese / english")
    s.add_argument("--specials", action="store_true", help="只看打折")
    common(s)

    l = sub.add_parser("like", help="按游戏找相似游戏")
    l.add_argument("--app", required=True, help="游戏名或 AppID")
    l.add_argument("--limit", type=int, default=8)
    l.add_argument("--pool", type=int, default=24, help="候选池大小, 默认 24")
    l.add_argument("--with-tags", dest="with_tags", action="store_true", default=True,
                   help="抓标签并按重合度排序(默认开)")
    l.add_argument("--no-tags", dest="with_tags", action="store_false")
    common(l)

    i = sub.add_parser("info", help="单款游戏详情")
    i.add_argument("--app", required=True, help="游戏名或 AppID")
    common(i)

    args = p.parse_args()
    global _PROXY
    if getattr(args, "no_proxy", False):
        _PROXY = ""
    elif getattr(args, "proxy", None):
        _PROXY = args.proxy
    if args.cmd == "tags":
        cmd_tags(args)
    elif args.cmd == "search":
        cmd_search(args)
    elif args.cmd == "like":
        cmd_like(args)
    elif args.cmd == "info":
        cmd_info(args)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
