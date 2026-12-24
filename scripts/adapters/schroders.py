# -*- coding: utf-8 -*-
"""施羅德投信(schroders.com)adapter。

資料源(2026-12-24 探勘):官網「ETF 專區 → 基金頁 → 申購買回清單」背後的公開 JSON。
- GET https://fev2-vite.schdr.eu-central-1.isgdigital.com/api/v1/getEtfPcfAndFundHoldings
      ?isin=<ISIN>&externalId=<內部代碼>&location=tw&channel=etf&language=zh-tw
  ISIN 與聯博同樣由代號算出(見 ab.isin_for);externalId 少帶會回 400,無法推算,
  新基金要從官網基金頁網址的 externalId 參數抄進 EXTERNAL_IDS。
- 所有標籤與數值都是 **HTML 片段**(實體編碼 + <span>),要先還原成純文字。
- subscriptionRedemption.items[]:attribute = netAssets / navPerUnitTMinus1 /
  totalOutstandingUnits,各自帶 asOfDate(DD.MM.YYYY)= 基準日。
  heading 裡的「公告日」是 T+1,不可用。
- holdings.groups[]:只取標題為「股票」的那組;rows = [代號, 名稱, 股數, 金額, 權重%],
  代號帶交易所尾碼(2330.TW / 6223.TWO)。
- 只給最新一份,帶日期參數會被忽略,故不支援補歷史。
"""
import datetime
import html
import re

from .ab import isin_for
from .base import (ADAPTERS, AdapterError, Holding, get, to_num,
                   validate_holdings)

API = ("https://fev2-vite.schdr.eu-central-1.isgdigital.com/api/v1/"
       "getEtfPcfAndFundHoldings")
EXTERNAL_IDS = {"00419A": "SCHDR_F00002KHVY"}
TAG_RE = re.compile(r"<[^>]+>")


def _text(value):
    return TAG_RE.sub("", html.unescape(str(value or ""))).strip()


def _amount(value):
    return to_num(_text(value).replace("新台幣", ""))


def parse_pcf(d, etf_code):
    """getEtfPcfAndFundHoldings → (data_date, [Holding], meta)。"""
    section = d.get("fxPcfSubscriptionRedemptionSection") or {}
    items = {i.get("attribute"): i
             for i in (section.get("subscriptionRedemption") or {}).get("items") or []}
    groups = [g for g in (section.get("holdings") or {}).get("groups") or []
              if _text(g.get("title")) == "股票"]
    as_of = (items.get("netAssets") or {}).get("asOfDate")
    if not groups or not as_of:
        raise AdapterError("schroders: {} 找不到股票明細或基準日(改版?)".format(etf_code))
    columns = [_text(c) for c in groups[0].get("columns") or []]
    if columns[:3] != ["股票代號", "股票名稱", "股數"] or "權重" not in columns[-1]:
        raise AdapterError("schroders: {} 持股欄位改變 {}".format(etf_code, columns))
    data_date = datetime.datetime.strptime(as_of, "%d.%m.%Y").date().isoformat()
    holdings = []
    for row in groups[0].get("rows") or []:
        cells = [_text(c) for c in row]
        code, _, venue = cells[0].partition(".")
        holdings.append(Holding(code=code if venue in ("TW", "TWO") else cells[0],
                                name=cells[1],
                                shares=int(float(cells[2].replace(",", ""))),
                                weight=float(cells[-1].rstrip("%"))))

    def pick(name):
        return _amount((items.get(name) or {}).get("value"))

    meta = {"scale": pick("netAssets"), "units": pick("totalOutstandingUnits"),
            "nav_per_unit": pick("navPerUnitTMinus1"), "holders": None}
    return data_date, validate_holdings(holdings, etf_code), meta


def fetch_holdings(etf):
    code = etf["code"]
    if code not in EXTERNAL_IDS:
        raise AdapterError("schroders: {} 尚未登錄 externalId".format(code))
    r = get(API, params={"isin": isin_for(code), "externalId": EXTERNAL_IDS[code],
                         "location": "tw", "channel": "etf", "language": "zh-tw"})
    try:
        d = r.json()
    except ValueError:
        raise AdapterError("schroders: {} 回非 JSON(改版?)".format(code))
    return parse_pcf(d, code)


ADAPTERS["schroders"] = fetch_holdings
