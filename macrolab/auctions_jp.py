"""Roadmap item 17, milestone A-3 (decisions 97(8), 98(4)-(6)): Japanese government auctions from the Ministry of
Finance (MoF), English pages.

Sources (probe of decisions 94 and 97):
- the monthly auction calendar, /english/policy/jgbs/auction/calendar/<yymm>e.htm (auction date, issue, links to the
  announcement and the result; a planned auction shows "Detail" without a link);
- announcements (auction, issue and maturity dates; "Offering Amount: About … billion yen");
- results: coupon JGBs, Treasury discount bills and liquidity enhancement auctions (one table each);
- history: Auction_Results_for_JGBs.xls (amounts in 100 million yen), Auction_Results_for_T-bills.xls and
  e-ryudousei_historical_data.xls (billion yen), read with xlrd (decision 98(4)).

Conventions (decision 98(5)-(6)):
- published yields are Japanese simple yields, stored as published: coupon (c + (100 − P) / T) / P with T = actual
  days from issue to maturity / 365, bills (100 − P) / P × 365 / d; the MoF truncates to the published decimals;
- for the curve comparison a semi-annual compound yield is solved from the published lowest accepted price (assumptions
  stated in the output);
- no time of day is published: entries are dated by auction date, "time not published";
- the credit "Source: Ministry of Finance, Japan (Public Data License 1.0)" on every display (decision 97(8)).

Storage: data/auctions/jp.csv and jp.meta.json, git-ignored (decision 95(6)).
"""

from __future__ import annotations

import datetime as dt
import html as _html
import io
import json
import math
import re
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from . import auctions as au

BASE = "https://www.mof.go.jp/english/policy/jgbs/auction/calendar/"
CREDIT = "Source: Ministry of Finance, Japan (Public Data License 1.0)"
YIELD_CONVENTION = "simple yield (Japanese convention)"
# Decision 100(1)-(2): the yield auctions (the 40-year JGB, the Climate Transition Bonds) publish a semi-annual compound
# yield: solved from each published price it reproduces all 96 stored 40-year and all 13 climate yields within the
# price's rounding (largest gaps 0.11 and 0.18 bp); the simple yield reproduces 16 of 96 and 7 of 13.
YIELD_AUCTION_CONVENTION = "semi-annual compound (as published, yield auction)"
TIME_NOTE = "time not published"
CURVE_LABEL = "MoF JGB curve (end of day) vs auction (time not published)"
CLIMATE_NOTE = "Climate Transition Bond vs the conventional JGB curve"
UNIT_NOTE_HISTORY_JGB = "the JGB history file gives amounts in 100 million yen (億円); stored in billion yen (÷ 10)"


class JpAuctionError(RuntimeError):
    pass


def calendar_url(year: int, month: int) -> str:
    return f"{BASE}{year % 100:02d}{month:02d}e.htm"


# ---------------------------------------------------------------------------
# Stored columns: (column, unit)
# ---------------------------------------------------------------------------

COLUMNS: list[tuple[str, str]] = [
    ("country", "text"),
    ("security_id", "issue name and number as MacroLab writes it, e.g. \"10-year JGB No. 384\""),
    ("kind", "jgb, climate, jgbi, tbill, liquidity, floating, other"),
    ("security_desc", "the issue as published on the calendar or result page"),
    ("issue_number", "MoF issue number"),
    ("term", "as published, e.g. 10-Year, 3-month"),
    ("announcement_date", "date"),
    ("auction_date", "date (Tokyo)"),
    ("close_time_local", "empty: not published"),
    ("close_time_note", "\"time not published\""),
    ("issue_date", "date"),
    ("maturity_date", "date"),
    ("status", "planned, announced or result"),
    ("offering_amount", "billion yen (announcements say \"About …\")"),
    ("coupon_rate", "percent"),
    ("competitive_bids", "billion yen"),
    ("accepted", "billion yen"),
    ("bid_to_cover", "ratio computed by MacroLab: competitive bids / bids accepted (the MoF publishes the amounts)"),
    ("lowest_price", "yen per 100 yen face"),
    ("stop_yield", "percent: price auctions, the simple yield (Japanese convention) at the lowest accepted price; yield "
                   "auctions (40-year JGB, Climate Transition Bonds), the highest accepted yield, semi-annual compound "
                   "(decision 100(1)-(2))"),
    ("allotment_at_lowest_pct", "percent"),
    ("average_price", "yen per 100 yen face"),
    ("average_yield", "percent, simple yield (Japanese convention), yield at the average price"),
    ("noncompetitive", "billion yen (non-competitive bids tendered/accepted)"),
    ("nonprice_1", "billion yen (non-price-competitive auction I)"),
    ("nonprice_2", "billion yen (non-price-competitive auction II)"),
    ("highest_spread", "percent, spread from the reference rate (▲ read as minus)"),
    ("average_spread", "percent, spread from the reference rate (▲ read as minus)"),
    ("allotment_at_highest_spread_pct", "percent"),
    ("reopening", "Yes when the announcement says the issue is a reopening (decision 99, C2)"),
    ("yield_convention", "text"),
    ("source", "page or history file"),
    ("source_url", "address (pages) or file name (history)"),
    ("retrieved_utc", "ISO time"),
]
NAMES = [c for c, _ in COLUMNS]
UNITS = dict(COLUMNS)
KEY = ["security_id", "auction_date"]


# ---------------------------------------------------------------------------
# Small parsers
# ---------------------------------------------------------------------------

def _text(fragment: str) -> str:
    return _html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", fragment))).replace("\xa0", " ").strip()


def us_date(s: str) -> str:
    """"11/5/2026" -> "2026-11-05"."""
    m, d, y = (int(x) for x in s.strip().split("/"))
    return dt.date(y, m, d).isoformat()


MONTHS = {m: i for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov",
                                      "Dec"], 1)}


def long_date(s: str) -> str:
    """"Nov. 5, 2026" or "November 5, 2026" -> "2026-11-05"."""
    m = re.match(r"([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2}),\s*(\d{4})", s.strip())
    if not m:
        raise JpAuctionError(f"not a date: {s!r}")
    return dt.date(int(m.group(3)), MONTHS[m.group(1)], int(m.group(2))).isoformat()


def number(s: str) -> str:
    """A published number as text: commas and % removed, "▲" read as minus, "-" or "―" as empty."""
    s = (s or "").strip().replace(",", "").replace("%", "")
    if s in ("", "-", "―", "－"):
        return ""
    s = s.replace("▲", "-").replace("+", "")
    float(s)                                   # refuses anything that is not a number
    return s


def kind_of(text: str) -> str:
    t = text.lower()
    if "discount bill" in t:
        return "tbill"
    if "liquidity enhancement" in t:
        return "liquidity"
    if "inflation-indexed" in t:
        return "jgbi"
    if "climate transition" in t:
        return "climate"
    if "floating" in t:
        return "floating"
    if re.match(r"\d+-year", t):
        return "jgb"
    return "other"


def security_id(kind: str, term: str, number_: str, desc: str = "") -> str:
    term = term.strip().lower() if term else ""
    if not number_ and kind != "liquidity":           # a new issue before its number is published
        name = {"tbill": "Treasury Discount Bill", "climate": "Climate Transition Bond", "jgbi": "Inflation-Indexed JGB",
                "floating": "Floating-rate JGB"}.get(kind, "JGB")
        return f"{term} {name} (number not yet published)".strip()
    if kind == "tbill":
        return f"Treasury Discount Bill No. {number_}"
    if kind == "liquidity":
        return "Liquidity Enhancement Auction" + (f" ({desc})" if desc else "")
    if kind == "climate":
        return f"{term} Climate Transition Bond No. {number_}"
    if kind == "jgbi":
        return f"{term} Inflation-Indexed JGB No. {number_}"
    if kind == "floating":
        return f"{term} Floating-rate JGB No. {number_}"
    return f"{term} JGB No. {number_}"


def first_table(page: str) -> list[list[str]]:
    i = page.find("<table")
    j = page.find("</table>", i)
    if i < 0 or j < 0:
        raise JpAuctionError("no table on the page")
    return [[_text(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S)]
            for tr in re.findall(r"<tr.*?</tr>", page[i:j], re.S)]


def _cells(page: str) -> tuple[list[list[str]], list[list[list[str]]]]:
    i = page.find("<table")
    j = page.find("</table>", i)
    rows = re.findall(r"<tr.*?</tr>", page[i:j], re.S)
    text = [[_text(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S)] for tr in rows]
    links = [[[h.strip() for h in re.findall(r'href="([^"]+)"', c)] for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S)]
             for tr in rows]
    return text, links


def parse_calendar(page: str) -> list[dict[str, Any]]:
    """The monthly calendar's government bond and bill table: one entry per auction with its status."""
    text, links = _cells(page)
    if not text or not text[0] or text[0][0] != "Auction Date":
        raise JpAuctionError("calendar table not found")
    out = []
    for cells, lk in zip(text[1:], links[1:]):
        if len(cells) < 4:
            continue
        issue = cells[1]
        ann = lk[2][0] if lk[2] else ""
        res = lk[3][0] if lk[3] else ""
        m = re.search(r"\((\d+)\)\s*$", issue)
        num = m.group(1) if m else ""
        kind = kind_of(issue)
        term_m = re.match(r"(\d+-year)", issue, re.I) or re.search(r"\((\d+-(?:month|year))\)", issue, re.I)
        term = term_m.group(1) if term_m else ""
        bucket = re.search(r"\((remaining maturities of [^)]*)\)", issue)
        out.append({"auction_date": long_date(cells[0]), "security_desc": issue, "kind": kind, "issue_number": num,
                    "term": term, "announcement_url": ann, "result_url": res,
                    "status": "result" if res else ("announced" if ann else "planned"),
                    "security_id": security_id(kind, term, num, bucket.group(1) if bucket else "")})
    return out


# Raised whenever the announcement parser reads more than before: announced rows without an amount are read once more.
# 2: "4. Offering Amount About 500 billion yen" (liquidity announcements, decision 100(3)).
ANNOUNCEMENT_PARSER = 2


def parse_announcement(page: str) -> dict[str, Any]:
    t = _text(re.sub(r"<script.*?</script>|<style.*?</style>", "", page, flags=re.S))
    # the coupon announcements write "Auction Date: …", the liquidity ones "1. Auction Date …" (decision 100(3))
    get = lambda label: re.search(label + r":?\s*([A-Za-z]+\.?\s+\d{1,2},\s*\d{4})", t)
    m_off = re.search(r"Offering Amount:?\s*About\s*([\d,\.]+)\s*billion yen", t)
    m_date = re.search(r"\]\s*([A-Za-z]+ \d{1,2}, \d{4})\s*Ministry of Finance", t)
    out = {"offering_amount": m_off.group(1).replace(",", "") if m_off else "",
           "offering_note": "about (as announced)" if m_off else "",
           "announcement_date": long_date(m_date.group(1)) if m_date else ""}
    for key, label in (("auction_date", "Auction Date"), ("issue_date", "Issue Date"), ("maturity_date", "Maturity Date")):
        m = get(label)
        out[key] = long_date(m.group(1)) if m else ""
    out["reopening"] = "Yes" if re.search(r"reopening issue", t, re.I) else ""
    return out


def _col(header: list[str], *starts: str) -> int | None:
    for i, h in enumerate(header):
        hh = h.replace("\xa0", " ")
        if any(hh.startswith(s) for s in starts):
            return i
    return None


def parse_result(page: str, url: str = "", entry: dict | None = None) -> dict[str, Any]:
    """One result page -> a row (fields as published, units in UNITS). `entry` (the calendar line) names the issue:
    its kind, name and description win over the page's (a Climate Transition Bond's result table looks like a JGB's)."""
    tab = first_table(page)
    if len(tab) < 2:
        raise JpAuctionError("result table has no value row")
    h, v = tab[0], tab[1]
    g = lambda *s: (v[i] if (i := _col(h, *s)) is not None and i < len(v) else "")
    r = {c: "" for c in NAMES}
    r.update({"country": "jp", "close_time_note": TIME_NOTE, "status": "result", "source": "page",
              "source_url": url, "yield_convention": YIELD_CONVENTION})
    if _col(h, "Highest Accepted Spread") is not None:                       # liquidity enhancement
        r.update({"kind": "liquidity", "auction_date": us_date(g("Auction Date")), "issue_date": us_date(g("Issue Date")),
                  "competitive_bids": number(g("Amounts of Competitive Bids")), "accepted": number(g("Amounts of Bids Accepted")),
                  "highest_spread": number(g("Highest Accepted Spread")),
                  "allotment_at_highest_spread_pct": number(g("Allotment for Bids at the Highest")),
                  "average_spread": number(g("Average Accepted Spread", " Average Accepted Spread")),
                  "yield_convention": "spread from the reference rate"})
        r["security_id"] = security_id("liquidity", "", "")
    else:
        coupon = _col(h, "Security") is not None
        r.update({"issue_number": g("Issue Number"), "auction_date": us_date(g("Auction Date")),
                  "issue_date": us_date(g("Issue Date")), "maturity_date": us_date(g("Maturity Date")),
                  "competitive_bids": number(g("Amounts of Competitive Bids")), "accepted": number(g("Amounts of Bids Accepted")),
                  # yield auctions (Climate Transition Bonds, the 40-year) publish the highest accepted yield and its price
                  "lowest_price": number(g("Lowest Accepted Price", "Price at the Highest Accepted")),
                  "stop_yield": number(g("Yield at the Lowest", "Highest Accepted Yield")),
                  "allotment_at_lowest_pct": number(g("Allotment for Bids at the Lowest", "Allotment for Bids at the Highest")),
                  "average_price": number(g("Weighted Average Price", "Price at the Weighted Average", "Price at the Average")),
                  "average_yield": number(g("Yield at the Average", "Weighted Average Yield", "Average Accepted Yield")),
                  "nonprice_1": number(g("Amounts of Bids Accepted at the Non-price -competitive Auction Ⅰ",
                                         "Amounts of Non- price  -competitive Auction Ⅰ", "Amounts of Non- price")),
                  "nonprice_2": number(g("Amounts of Bids Accepted at the Non-price -competitive Auction Ⅱ"))})
        if coupon:
            term = g("Security")
            r.update({"term": term, "coupon_rate": number(g("Nominal Coupon")),
                      "noncompetitive": number(g("Amounts of Non-competitive Bids"))})
            r["kind"] = "jgb"
            r["security_id"] = security_id("jgb", term, r["issue_number"])
            r["security_desc"] = f"{term} JGB ({r['issue_number']})"
        else:
            r.update({"kind": "tbill", "security_id": security_id("tbill", "", r["issue_number"])})
            r["security_desc"] = f"Treasury Discount Bills ({r['issue_number']})"
    if entry:
        for k in ("kind", "security_id", "security_desc", "term", "issue_number"):
            if entry.get(k):
                r[k] = entry[k]
        if r["kind"] == "liquidity":
            r["yield_convention"] = "spread from the reference rate"
    if r["competitive_bids"] and r["accepted"] and float(r["accepted"]) > 0:
        r["bid_to_cover"] = f"{float(r['competitive_bids']) / float(r['accepted']):.4f}"
    return r


# ---------------------------------------------------------------------------
# History files (xlrd)
# ---------------------------------------------------------------------------

# Sheets of Auction_Results_for_JGBs.xls stored as history (amounts in 100 million yen): kind and term.
JGB_SHEETS = {"40年債": ("jgb", "40-year"), "30年債": ("jgb", "30-year"), "20年債": ("jgb", "20-year"),
              "10年債": ("jgb", "10-year"), "5年債": ("jgb", "5-year"), "2年債": ("jgb", "2-year"),
              "6年債": ("jgb", "6-year"), "4年債": ("jgb", "4-year"), "GX10年債": ("climate", "10-year"),
              "GX5年債": ("climate", "5-year"), "10年物価連動": ("jgbi", "10-year")}
SKIPPED_SHEETS = {"15変動": "15-year floating-rate JGBs (no stop yield)", "割3年": "3-year discount JGBs (discontinued)",
                  "TB ": "Treasury bills in the JGB file (the T-bills file is used)"}


def _is_date(v) -> bool:
    """An Excel date serial, or a date written as text "m/d/yyyy" (some history rows store dates as text)."""
    return isinstance(v, float) or (isinstance(v, str) and re.fullmatch(r"\s*\d{1,2}/\d{1,2}/\d{4}\s*", v) is not None)


def _xl_date(v, datemode) -> str:
    import xlrd
    if isinstance(v, str):
        return us_date(v)
    return xlrd.xldate_as_datetime(v, datemode).date().isoformat()


def _xl_num(v, scale: float = 1.0) -> str:
    if v in ("", "―", "－", "-") or v is None:
        return ""
    if isinstance(v, str):
        v = v.replace(",", "").strip()
        if not v or v in ("―", "－", "-"):
            return ""
        v = float(v)
    x = float(v) / scale
    return f"{round(x, 6):g}"


def _header_index(sheet, row: int) -> dict[str, int]:
    return {str(sheet.cell_value(row, c)).strip(): c for c in range(sheet.ncols) if str(sheet.cell_value(row, c)).strip()}


def read_history(folder: Path, retrieved: str) -> tuple[pd.DataFrame, dict[str, Any]]:
    """The three history files -> rows (amounts in billion yen) and a layout report."""
    import xlrd

    folder = Path(folder)
    rows, report = [], {"files": {}, "skipped_sheets": SKIPPED_SHEETS}
    base = {c: "" for c in NAMES}
    base.update({"country": "jp", "close_time_note": TIME_NOTE, "status": "result", "source": "history file",
                 "yield_convention": YIELD_CONVENTION, "retrieved_utc": retrieved})

    p = folder / "Auction_Results_for_JGBs.xls"
    if p.exists():
        b = xlrd.open_workbook(str(p))
        rep = {}
        for sh in b.sheets():
            if sh.name not in JGB_SHEETS:
                continue
            kind, term = JGB_SHEETS[sh.name]
            hx = _header_index(sh, 3)                         # the English header row
            col = lambda *starts: next((c for k, c in hx.items() if any(k.startswith(s) for s in starts)), None)
            c_num, c_auc, c_iss, c_mat, c_cpn = (col("Issue Number"), col("Auction Date"), col("Issue Date"),
                                                 col("Maturity Date"), col("Nominal Coupon"))
            c_off, c_bid, c_acc = col("Offering Amount"), col("Amounts of Competitive Bids"), col("Amounts of Bids Accepted")
            c_avp, c_avy = col("Weighted Average Price"), col("Yield at the Average Price")
            c_lp = col("Lowest Accepted Price", "Price at the Highest Accepted")
            c_ly = col("Yield at the Lowest Accepted", "Highest Accepted Yield")
            n = 0
            for r in range(5, sh.nrows):
                v = sh.cell_value(r, c_auc)
                if not _is_date(v):
                    continue
                num = f"{int(sh.cell_value(r, c_num))}" if isinstance(sh.cell_value(r, c_num), float) else str(sh.cell_value(r, c_num))
                row = dict(base)
                row.update({"kind": kind, "term": term, "issue_number": num,
                            "security_id": security_id(kind, term, num), "security_desc": f"{term} ({num}), {sh.name}",
                            "auction_date": _xl_date(v, b.datemode), "issue_date": _xl_date(sh.cell_value(r, c_iss), b.datemode),
                            "maturity_date": _xl_date(sh.cell_value(r, c_mat), b.datemode),
                            "coupon_rate": _xl_num(sh.cell_value(r, c_cpn)),
                            "offering_amount": _xl_num(sh.cell_value(r, c_off), 10) if c_off is not None else "",
                            "competitive_bids": _xl_num(sh.cell_value(r, c_bid), 10),
                            "accepted": _xl_num(sh.cell_value(r, c_acc), 10),
                            "average_price": _xl_num(sh.cell_value(r, c_avp)) if c_avp is not None else "",
                            "average_yield": _xl_num(sh.cell_value(r, c_avy)) if c_avy is not None else "",
                            "lowest_price": _xl_num(sh.cell_value(r, c_lp)) if c_lp is not None else "",
                            "stop_yield": _xl_num(sh.cell_value(r, c_ly)) if c_ly is not None else "",
                            "source_url": p.name})
                rows.append(row)
                n += 1
            dates = [x["auction_date"] for x in rows[-n:]] if n else []
            rep[sh.name] = {"kind": kind, "term": term, "rows": n, "first": min(dates) if dates else None,
                            "last": max(dates) if dates else None, "header": list(hx)}
        report["files"][p.name] = {"unit": UNIT_NOTE_HISTORY_JGB, "sheets": rep}

    p = folder / "Auction_Results_for_T-bills.xls"
    if p.exists():
        b = xlrd.open_workbook(str(p))
        rep = {}
        for sh in b.sheets():
            hx = _header_index(sh, 2)
            col = lambda *starts: next((c for k, c in hx.items() if any(k.startswith(s) for s in starts)), None)
            c = {k: col(*s) for k, s in {"num": ("Issue Number",), "mat_label": ("Maturity",), "auc": ("Auction Date",),
                                         "iss": ("Issue Date",), "mdate": ("Maturity Date",), "off": ("[A+B]",),
                                         "bid": ("Amounts of Competitive Bids",), "acc": ("Amounts of Bids Accepted",),
                                         "avp": ("Average Price",), "avy": ("Yield at the Average Price",),
                                         "lp": ("Lowest Accepted Price",), "ly": ("Yield at the Lowest Accepted",),
                                         "np1": (" Non-price", "Non-price")}.items()}
            c["mat_label"] = next((cc for k, cc in hx.items() if k == "Maturity"), None)
            n = 0
            for r in range(3, sh.nrows):
                v = sh.cell_value(r, c["auc"]) if c["auc"] is not None else None
                if not _is_date(v):
                    continue
                num = f"{int(sh.cell_value(r, c['num']))}"
                row = dict(base)
                row.update({"kind": "tbill", "issue_number": num, "security_id": security_id("tbill", "", num),
                            "term": str(sh.cell_value(r, c["mat_label"])) if c["mat_label"] is not None else "",
                            "security_desc": f"Treasury Discount Bills ({num})",
                            "auction_date": _xl_date(v, b.datemode),
                            "issue_date": _xl_date(sh.cell_value(r, c["iss"]), b.datemode),
                            "maturity_date": _xl_date(sh.cell_value(r, c["mdate"]), b.datemode),
                            "offering_amount": _xl_num(sh.cell_value(r, c["off"])) if c["off"] is not None else "",
                            "competitive_bids": _xl_num(sh.cell_value(r, c["bid"])),
                            "accepted": _xl_num(sh.cell_value(r, c["acc"])),
                            "average_price": _xl_num(sh.cell_value(r, c["avp"])),
                            "average_yield": _xl_num(sh.cell_value(r, c["avy"])),
                            "lowest_price": _xl_num(sh.cell_value(r, c["lp"])), "stop_yield": _xl_num(sh.cell_value(r, c["ly"])),
                            "nonprice_1": _xl_num(sh.cell_value(r, c["np1"])) if c["np1"] is not None else "",
                            "source_url": p.name})
                rows.append(row)
                n += 1
            dates = [x["auction_date"] for x in rows[-n:]] if n else []
            rep[sh.name.strip()] = {"rows": n, "first": min(dates) if dates else None, "last": max(dates) if dates else None,
                                    "header": list(hx)}
        report["files"][p.name] = {"unit": "billion yen (as in the file's headers)", "sheets": rep}

    p = folder / "e-ryudousei_historical_data.xls"
    if p.exists():
        b = xlrd.open_workbook(str(p))
        sh = b.sheet_by_index(0)
        hx = _header_index(sh, 1)
        col = lambda *starts: next((c for k, c in hx.items() if any(k.startswith(s) for s in starts)), None)
        n = 0
        for r in range(2, sh.nrows):
            v = sh.cell_value(r, col("Auction Date"))
            if not _is_date(v):
                continue
            row = dict(base)
            row.update({"kind": "liquidity", "security_id": security_id("liquidity", "", ""),
                        "security_desc": "Liquidity Enhancement Auction", "auction_date": _xl_date(v, b.datemode),
                        "issue_date": _xl_date(sh.cell_value(r, col("Issue Date")), b.datemode),
                        "competitive_bids": _xl_num(sh.cell_value(r, col("Amounts of Competitive Bids"))),
                        "accepted": _xl_num(sh.cell_value(r, col("Amounts of Bids Accepted"))),
                        "highest_spread": _xl_num(sh.cell_value(r, col("Highest Accepted Spread"))),
                        "allotment_at_highest_spread_pct": _xl_num(sh.cell_value(r, col("Allotment for Bids at the High"))),
                        "average_spread": _xl_num(sh.cell_value(r, col("Average Accepted Spread"))),
                        "yield_convention": "spread from the reference rate", "source_url": p.name})
            rows.append(row)
            n += 1
        dates = [x["auction_date"] for x in rows[-n:]] if n else []
        report["files"][p.name] = {"unit": "billion yen; spreads in percent", "sheets": {sh.name: {
            "rows": n, "first": min(dates) if dates else None, "last": max(dates) if dates else None, "header": list(hx)}}}

    df = pd.DataFrame(rows, columns=NAMES)
    for r in df.index:
        if df.at[r, "competitive_bids"] and df.at[r, "accepted"] and float(df.at[r, "accepted"]) > 0:
            df.at[r, "bid_to_cover"] = f"{float(df.at[r, 'competitive_bids']) / float(df.at[r, 'accepted']):.4f}"
    return df, report


# ---------------------------------------------------------------------------
# Agreement, merge, storage
# ---------------------------------------------------------------------------

AGREE_FIELDS = ("issue_date", "maturity_date", "coupon_rate", "competitive_bids", "accepted", "lowest_price",
                "stop_yield", "average_price", "average_yield", "highest_spread", "average_spread")


def _key(r: dict) -> tuple:
    sid = "Liquidity Enhancement Auction" if r["kind"] == "liquidity" else r["security_id"]
    return (r["kind"], sid.lower(), r["auction_date"])


def disagreements(history: pd.DataFrame, pages: pd.DataFrame) -> list[dict[str, Any]]:
    """For every auction in both: fields whose values differ (numbers compared at the published precision)."""
    hp = {_key(r): r for r in history.to_dict("records")}
    out = []
    for p in pages.to_dict("records"):
        h = hp.get(_key(p))
        if h is None:
            continue
        diffs = {}
        for f in AGREE_FIELDS:
            a, b = h.get(f, ""), p.get(f, "")
            if not a or not b:
                continue
            if f.endswith("_date"):
                same = a == b
            else:
                same = abs(float(a) - float(b)) <= 1e-9 * max(1.0, abs(float(b)))
            if not same:
                diffs[f] = {"history": a, "page": b}
        out.append({"key": list(_key(p)), "agree": not diffs, "diffs": diffs})
    return out


def merge(stored: pd.DataFrame | None, new: pd.DataFrame, history: bool = False,
          pages: pd.DataFrame | None = None) -> tuple[pd.DataFrame, dict[str, int]]:
    """Merge by kind + security + auction date. Pages win over history; a history row that disagrees with a page for
    the same auction is not stored (decision 98, brief C3); a result never goes back to announced or planned."""
    stored = stored if stored is not None else pd.DataFrame(columns=NAMES)
    cur = {_key(r): r for r in stored.reindex(columns=NAMES, fill_value="").to_dict("records")}
    counts = {"added": 0, "updated": 0, "history_disagreeing_not_stored": 0}
    bad = set()
    if history and pages is not None:
        bad = {tuple(d["key"]) for d in disagreements(new, pages) if not d["agree"]}
    rank = {"planned": 0, "announced": 1, "result": 2}
    for r in new.to_dict("records"):
        k = _key(r)
        if history and k in bad:
            counts["history_disagreeing_not_stored"] += 1
            continue
        old = cur.get(k)
        if old is None:
            cur[k] = r
            counts["added"] += 1
            continue
        if history and old.get("source") == "page":
            continue
        if rank.get(r["status"], 0) < rank.get(old.get("status"), 0):
            continue
        merged = {**old, **{c: v for c, v in r.items() if v not in ("", None)}}
        if any(str(old.get(c, "")) != str(merged.get(c, "")) for c in NAMES if c != "retrieved_utc"):
            cur[k] = merged
            counts["updated"] += 1
    # A calendar entry listed before its issue number is published is replaced by the numbered row of the same kind,
    # term and auction date once that arrives (decision 99, the first live run).
    numbered = {(r["kind"], str(r.get("term", "")).lower(), r["auction_date"]) for r in cur.values()
                if "(number not yet published)" not in r["security_id"]}
    for k in [k for k, r in cur.items() if "(number not yet published)" in r["security_id"]
              and (r["kind"], str(r.get("term", "")).lower(), r["auction_date"]) in numbered]:
        del cur[k]
        counts["replaced_unnumbered"] = counts.get("replaced_unnumbered", 0) + 1
    df = pd.DataFrame(list(cur.values()), columns=NAMES).fillna("")
    df = df.sort_values(["auction_date", "kind", "security_id"], ascending=[False, True, True], kind="mergesort")
    return df.reset_index(drop=True), counts


def convention_for(row: dict) -> str:
    """The yield convention by auction method (decisions 98(5), 100(1)-(2))."""
    if row.get("kind") == "liquidity":
        return "spread from the reference rate"
    return YIELD_AUCTION_CONVENTION if is_yield_auction(row) else YIELD_CONVENTION


def normalize(df: pd.DataFrame) -> pd.DataFrame:
    """Each row's `yield_convention` from its auction method (rows stored before decision 100 said simple for all)."""
    if len(df) and "yield_convention" in df.columns:
        df = df.copy()
        df["yield_convention"] = [convention_for(r) for r in df.to_dict("records")]
    return df


def load(base: Path | None = None) -> pd.DataFrame | None:
    p = Path(base if base is not None else au.AUCTION_DIR) / "jp.csv"
    if not p.exists():
        return None
    return normalize(pd.read_csv(p, dtype=str, keep_default_na=False))


def csv_bytes(df: pd.DataFrame) -> bytes:
    df = normalize(df)
    buf = io.StringIO()
    df.to_csv(buf, index=False, lineterminator="\n")
    return buf.getvalue().encode("utf-8")


# ---------------------------------------------------------------------------
# Yields (decision 98(5); brief C4-C5)
# ---------------------------------------------------------------------------

def _days(a: str, b: str) -> int:
    return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days


def simple_yield_coupon(coupon: float, price: float, issue: str, maturity: str) -> float:
    """(c + (100 − P) / T) / P × 100, T = actual days from issue to maturity / 365 (Japanese simple yield, percent)."""
    t = _days(issue, maturity) / 365
    return (coupon + (100 - price) / t) / price * 100


def simple_yield_bill(price: float, issue: str, maturity: str) -> float:
    """(100 − P) / P × 365 / d × 100 (percent), d = days from issue to maturity."""
    return (100 - price) / price * 365 / _days(issue, maturity) * 100


# Decision 99(2): the convention that reproduces more published bill yields (FY2008-FY2026 history, 2026-11-24):
# toward zero 1,198 of 1,410 (85.0%), toward minus infinity for negatives 720 of 1,410 (51.1%).
YIELD_ROUNDING = "truncated toward zero to the published decimals"


def is_yield_auction(row: dict) -> bool:
    """The yield auctions: the 40-year JGB ("Dutch-style yield-competitive auction", its announcement) and the Climate
    Transition Bonds (their tables name the highest accepted yield). Decision 100(1)-(2): their published yield is a
    semi-annual compound yield, compared with the curve as published (99(2)'s derived-price rule withdrawn)."""
    return row.get("kind") == "climate" or (
        row.get("kind") == "jgb" and str(row.get("term", "")).strip().lower().startswith("40-year"))


def convention_test(row: dict, df: pd.DataFrame | None = None) -> dict[str, Any]:
    """Decision 100(1)-(2): the published yield against the semi-annual compound and the simple yield solved from the
    published price; the bound (bp) is half a unit of the price's last digit through dP/dy, plus one unit of the
    yield's last digit (the MoF truncates)."""
    c, p, y = float(row["coupon_rate"]), float(row["lowest_price"]), float(row["stop_yield"])
    reo = reopening_of(row, df)
    dec_p = len(row["lowest_price"].split(".")[1]) if "." in row["lowest_price"] else 0
    dec_y = len(row["stop_yield"].split(".")[1]) if "." in row["stop_yield"] else 0
    comp = compound_yield(p, c, row["issue_date"], row["maturity_date"], reo)["value"]
    simple = simple_yield_coupon(c, p, row["issue_date"], row["maturity_date"])
    up = price_from_yield(y + 0.01, c, row["issue_date"], row["maturity_date"], reo)
    dn = price_from_yield(y - 0.01, c, row["issue_date"], row["maturity_date"], reo)
    bound = abs(0.5 * 10 ** -dec_p / ((up - dn) / 0.02)) * 100 + 10 ** -dec_y * 100
    return {"published": y, "compound": comp, "simple": simple, "compound_bp": (comp - y) * 100,
            "simple_bp": (simple - y) * 100, "bound_bp": bound, "at_par": abs(p - 100) < 1e-9,
            "compound_ok": abs(comp - y) * 100 <= bound, "simple_ok": abs(simple - y) * 100 <= bound}


def truncate(x: float, decimals: int) -> float:
    """The MoF's published yields are truncated toward zero (not rounded) to their decimals: checked on the four page
    values of decisions 97-98, and on negative bill yields in the history (e.g. -0.157975 published -0.1579)."""
    f = 10 ** decimals
    return math.trunc(x * f + (1e-9 if x >= 0 else -1e-9)) / f


def _add_months(d: dt.date, months: int) -> dt.date:
    y, m = divmod(d.month - 1 + months, 12)
    return dt.date(d.year + y, m + 1, min(d.day, 28) if d.day > 28 else d.day)


COMPOUND_ASSUMPTIONS = [
    "settlement = the issue date",
    "coupon dates on the 20th of the maturity month and six months apart",
    "full coupons c/2",
    "a new issue's first coupon pro-rated c × (days from the issue date to the first coupon date) / 365, no accrued "
    "interest at settlement",
    "a reopening's accrued interest c × (days from the last coupon date to settlement) / 365",
    "fractional periods as actual days over actual days in the coupon period",
]


def coupon_schedule(issue: str, maturity: str) -> tuple[dt.date, list[dt.date]]:
    """(the coupon date on or before the issue date, the coupon dates after the issue date up to maturity)."""
    s, m = dt.date.fromisoformat(issue), dt.date.fromisoformat(maturity)
    dates = []
    d = m
    while d > s:
        dates.append(d)
        d = _add_months(d, -6)
    return d, sorted(dates)


def price_from_yield(y_pct: float, coupon: float, issue: str, maturity: str, reopening: bool) -> float:
    """Clean price per 100 from a semi-annual compound yield under COMPOUND_ASSUMPTIONS."""
    settle = dt.date.fromisoformat(issue)
    prev, dates = coupon_schedule(issue, maturity)
    y = y_pct / 100
    frac = (dates[0] - settle).days / (dates[0] - prev).days
    pv = 0.0
    for k, d in enumerate(dates):
        if k == 0 and not reopening:
            cf = coupon * (d - settle).days / 365
        else:
            cf = coupon / 2
        if d == dates[-1]:
            cf += 100
        pv += cf / (1 + y / 2) ** (frac + k)
    accrued = coupon * (settle - prev).days / 365 if reopening else 0.0
    return pv - accrued


def compound_yield(price: float, coupon: float, issue: str, maturity: str, reopening: bool) -> dict[str, Any]:
    """Solve the semi-annual compound yield from the published (clean) price: bracketing (Brent) to 1e-10, repriced."""
    from scipy.optimize import brentq

    f = lambda y: price_from_yield(y, coupon, issue, maturity, reopening) - price
    y = brentq(f, -5.0, 50.0, xtol=1e-12, rtol=1e-14, maxiter=500)
    reprice = price_from_yield(y, coupon, issue, maturity, reopening)
    if abs(reprice - price) >= 1e-8:
        raise JpAuctionError(f"reprice check failed: {reprice} vs {price}")
    return {"value": y, "reprice": reprice, "assumptions": COMPOUND_ASSUMPTIONS, "reopening": reopening}


# ---------------------------------------------------------------------------
# The curve comparison (brief C6)
# ---------------------------------------------------------------------------

def reopening_of(row: dict, df: pd.DataFrame | None) -> bool:
    """A reopening when the announcement says so, or when the same issue was auctioned earlier (stored rows)."""
    if row.get("reopening") == "Yes":
        return True
    if df is None or not row.get("issue_number"):
        return False
    same = df[(df["security_id"] == row["security_id"]) & (df["auction_date"] < row["auction_date"])]
    return len(same) > 0


def compare(row: dict, curve: pd.DataFrame | None, df: pd.DataFrame | None = None) -> dict[str, Any] | None:
    if row.get("status") != "result":
        return None
    kind = row.get("kind")
    if kind == "liquidity":
        return {"value": None, "reason": "priced as a yield spread"}
    if kind == "jgbi":
        return {"value": None, "reason": "MacroLab stores no Japanese real curve"}
    if kind not in ("jgb", "climate", "tbill"):
        return {"value": None, "reason": f"no curve comparison for {kind}"}
    if curve is None:
        return {"value": None, "reason": "MoF JGB curve not stored"}
    if not row.get("lowest_price") or not row.get("maturity_date") or not row.get("issue_date"):
        return {"value": None, "reason": "no lowest accepted price published"}
    years = au.remaining_years(row["issue_date"], row["maturity_date"])
    price = float(row["lowest_price"])
    if kind == "tbill":
        d = _days(row["issue_date"], row["maturity_date"])
        simple = simple_yield_bill(price, row["issue_date"], row["maturity_date"])
        value = au.bill_semiannual(simple, d, 365)
        conv = {"auction_field": "stop_yield", "published_stop_yield": float(row["stop_yield"]) if row["stop_yield"] else None,
                "simple_from_price": simple, "conversion": "simple yield converted to semi-annual compounding (365 basis)",
                "days": d}
    else:
        reo = reopening_of(row, df)
        if is_yield_auction(row) and row.get("stop_yield"):
            # Decision 100(1)-(2): a yield auction publishes a semi-annual compound yield; compared as published.
            value = float(row["stop_yield"])
            conv = {"auction_field": "stop_yield", "published_stop_yield": value, "compound_yield": value,
                    "reopening": reo, "yield_basis": "published", "conversion": YIELD_AUCTION_CONVENTION}
        else:
            cy = compound_yield(price, float(row["coupon_rate"]), row["issue_date"], row["maturity_date"], reo)
            value = cy["value"]
            conv = {"auction_field": "stop_yield",
                    "published_stop_yield": float(row["stop_yield"]) if row["stop_yield"] else None,
                    "compound_yield": value, "assumptions": cy["assumptions"], "reopening": reo,
                    "yield_basis": "solved from the lowest accepted price",
                    "conversion": "semi-annual compound yield solved from the lowest accepted price"}
    got = au.curve_at(curve, row["auction_date"], years)
    if got.get("value") is None and kind == "tbill":
        return {"value": None, "reason": got.get("reason", "outside the curve"), **conv}
    out = {"curve": "MoF JGB curve", "auction_value": value, "unit": "percent", "label": CURVE_LABEL,
           "maturity_basis": "remaining time to maturity from the issue date, actual days / 365.25",
           "interpolation": "PCHIP on that day's published yields, no extrapolation", **conv, **got}
    if kind == "climate":
        out["note"] = CLIMATE_NOTE
    return out


# ---------------------------------------------------------------------------
# Rows from the calendar, announcements and results; the store
# ---------------------------------------------------------------------------

INDEX_URL = BASE + "index.htm"
MAX_REQUESTS = 6                 # per run (decision 98, brief C7)


def curl_status(url: str, dest: Path) -> int:
    """One GET without following redirects (decision 96(5): a redirect to another host is a refusal); the HTTP status
    (0 when no answer). Only 200 is accepted by the refresh."""
    from . import net
    from .curves import USER_AGENT
    dest.parent.mkdir(parents=True, exist_ok=True)
    r = net.run_curl(["-4", "-sS", "--max-time", "60", "-A", USER_AGENT, "-o", str(dest), "-w", "%{http_code}", url],
                     capture_output=True, text=True)
    return int(r.stdout.strip()) if r.stdout.strip().isdigit() else 0


def announcement_term(page: str) -> str:
    m = re.search(r"Announcement of ([\d]+-year)", _text(page), re.I)
    return m.group(1).lower() if m else ""


def entry_row(e: dict, retrieved: str, ann: dict | None = None) -> dict[str, Any]:
    """A calendar entry as a planned or announced row (results come from their own pages)."""
    r = {c: "" for c in NAMES}
    r.update({"country": "jp", "close_time_note": TIME_NOTE, "status": e["status"] if e["status"] != "result" else "announced",
              "source": "page", "source_url": (e.get("announcement_url") or "") if ann is not None else "",
              "retrieved_utc": retrieved,
              "yield_convention": YIELD_CONVENTION if e["kind"] != "liquidity" else "spread from the reference rate"})
    for k in ("kind", "security_id", "security_desc", "term", "issue_number", "auction_date"):
        r[k] = e.get(k, "")
    if ann:
        r.update({k: ann[k] for k in ("announcement_date", "issue_date", "maturity_date", "offering_amount", "reopening")
                  if ann.get(k)})
    return r


def calendar_urls_for(today: dt.date, index_page: str | None = None) -> list[str]:
    """This month's calendar page; in the last 7 days of a month also next month's, when the index lists it."""
    urls = [calendar_url(today.year, today.month)]
    nxt = (today.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    if (nxt - today).days <= 7 and index_page is not None:
        u = calendar_url(nxt.year, nxt.month)
        name = u.rsplit("/", 1)[1]
        if name in index_page:
            urls.append(u)
    return urls


def store_items(df: pd.DataFrame, meta: dict, base: Path) -> list[tuple[Path, bytes]]:
    base = Path(base)
    return [(base / "jp.csv", csv_bytes(df)), (base / "jp.meta.json", (json.dumps(meta, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))]


def meta_fields(df: pd.DataFrame, extra: dict | None = None) -> dict[str, Any]:
    res = df[df["status"] == "result"]
    return {"source": "Ministry of Finance, Japan (English pages and history files)", "credit": CREDIT,
            "decision": "roadmap item 17, A-3; decisions 97(8), 98(4)-(6); git-ignored, local",
            "units": UNITS, "yield_convention": f"{YIELD_CONVENTION}; yield auctions (40-year JGB, Climate Transition "
                                                f"Bonds): {YIELD_AUCTION_CONVENTION} (decision 100(1)-(2))",
            "time_note": TIME_NOTE,
            "truncation": "published yields are truncated toward zero to their decimals (not rounded)",
            "yield_rounding": YIELD_ROUNDING,
            "rows": int(len(df)), "by_status": {k: int(v) for k, v in df["status"].value_counts().items()},
            "by_kind": {k: int(v) for k, v in df["kind"].value_counts().items()},
            "first_auction_date": df["auction_date"].min() if len(df) else None,
            "last_auction_date": df["auction_date"].max() if len(df) else None,
            "latest_result_date": res["auction_date"].max() if len(res) else None, **(extra or {})}


def load_from_dir(folder: Path, retrieved: str, stored: pd.DataFrame | None = None) -> tuple[pd.DataFrame, dict]:
    """Saved pages (cal_*.html, ann_*.html, res_*.html) and the three history files in `folder` -> merged rows and a
    report. History rows that disagree with a page for the same auction are not stored."""
    folder = Path(folder)
    pages = []
    for p in sorted(folder.glob("res_*.html")):
        r = parse_result(p.read_text(encoding="utf-8", errors="replace"), p.name)
        r["retrieved_utc"] = retrieved
        pages.append(r)
    pages_df = pd.DataFrame(pages, columns=NAMES)
    anns = {}
    for p in sorted(folder.glob("ann_*.html")):
        t = p.read_text(encoding="utf-8", errors="replace")
        a = parse_announcement(t)
        anns[(a["auction_date"], announcement_term(t))] = a
    cal_rows = []
    for p in sorted(folder.glob("cal_*.html")):
        for e in parse_calendar(p.read_text(encoding="utf-8", errors="replace")):
            if e["status"] == "result":
                continue                               # results come from their pages (or the history)
            a = anns.get((e["auction_date"], e["term"].lower()))
            cal_rows.append(entry_row(e, retrieved, a))
    df, c1 = merge(stored, pd.DataFrame(cal_rows, columns=NAMES))
    df, c2 = merge(df, pages_df)
    hist, report = read_history(folder, retrieved)
    dis = disagreements(hist, pages_df)
    df, c3 = merge(df, hist, history=True, pages=pages_df)
    report.update({"agreement": dis, "counts": {"calendar": c1, "pages": c2, "history": c3}})
    return df, report


def diagnostic(df: pd.DataFrame, curve: pd.DataFrame | None, since: str | None = None) -> dict[str, Any]:
    """Decision 97(2) for Japan: auction − curve (bp) by kind (jgb without the 40-year, jgb 40-year, climate, tbill),
    as `auctions.diagnostic` (decision 100, B5: the 40-year separately)."""
    rows: dict[str, list] = {k: [] for k in ("jgb", "jgb_40y", "climate", "tbill")}
    for r in df.to_dict("records"):
        if r["kind"] not in rows or (since and r["auction_date"] < since):
            continue
        key = "jgb_40y" if r["kind"] == "jgb" and is_yield_auction(r) else r["kind"]
        try:
            c = compare(r, curve, df)
        except (JpAuctionError, ValueError):
            continue
        if not c or c.get("value") is None:
            continue
        rows[key].append({"bp": (c["auction_value"] - c["value"]) * 100, "held": bool(c.get("held_at_end")),
                                "moved": bool(c.get("moved"))})
    return {k: {**au._stats([x["bp"] for x in xs]), "held_at_end": sum(x["held"] for x in xs),
                "earlier_curve_date": sum(x["moved"] for x in xs)} for k, xs in rows.items()}
