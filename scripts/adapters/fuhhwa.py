# -*- coding: utf-8 -*-
"""復華投信(fhtrust.com.tw)adapter。

資料源(2026-08-05 探勘):
- GET https://www.fhtrust.com.tw/api/fundList?ec001=3
    ETF 清單;etf002=股票代號 ↔ fundID(如 00991A ↔ ETF23)。
- GET https://www.fhtrust.com.tw/api/assets?fundID=ETF23&qDate=2026/08/05
    result[0].detail[] 持股(ftype='股票':stockid/stockname/qshare 千分位字串/
    prate_addaccint '14.638%');result[0].dDate 為資料日。
    非交易日/未來日回 dDate=None、detail 空 → 逐日往回試(最多 7 天)。
"""
import datetime

from .base import (ADAPTERS, DATED, AdapterError, Holding, get, probe_days,
                   to_num, validate_holdings)

FUNDLIST = "https://www.fhtrust.com.tw/api/fundList?ec001=3"
ASSETS = "https://www.fhtrust.com.tw/api/assets"

_fund_map = None


def parse_fund_map(fundlist_json):
    return {(f.get("etf002") or "").strip(): f["fundID"]
            for f in fundlist_json.get("result", []) if f.get("etf002")}


def parse_assets(d, etf_code):
    """assets 回應 → (data_date, [Holding], meta);無資料回 (None, None, None) 供重試。

    復華 assets 端點不含受益人數(holders 給 None)。"""
    results = d.get("result") or []
    if not results:
        return None, None, None
    r = results[0]
    detail = r.get("detail") or []
    rows = [x for x in detail if x.get("ftype") == "股票" and (x.get("stockid") or "").strip()]
    if not rows or not r.get("dDate"):
        return None, None, None
    holdings = [Holding(code=x["stockid"], name=x["stockname"],
                        shares=int(x["qshare"].replace(",", "")),
                        weight=float(x["prate_addaccint"].rstrip("%")))
                for x in rows]
    data_date = r["dDate"].replace("/", "-")
    meta = {"scale": to_num(r.get("pcf_FundNav")),
            "units": to_num(r.get("pcf_FundQissue")),
            "nav_per_unit": to_num(r.get("pcf_Fundpnav")),
            "holders": None}
    return data_date, validate_holdings(holdings, etf_code), meta


def _query(code, day):
    """以持股日查詢;非交易日或尚未上傳回三個 None。"""
    global _fund_map
    if _fund_map is None:
        _fund_map = parse_fund_map(get(FUNDLIST).json())
    if code not in _fund_map:
        raise AdapterError("fuhhwa: {} 不在 fundList".format(code))
    d = get(ASSETS, params={"fundID": _fund_map[code],
                            "qDate": day.strftime("%Y/%m/%d")}).json()
    return parse_assets(d, code)


def fetch_holdings(etf):
    for day in probe_days():
        found = _query(etf["code"], day)
        if found[1]:
            return found
    raise AdapterError("fuhhwa: {} 連續 8 個交易日無持股資料".format(etf["code"]))


def fetch_on(etf, date):
    return _query(etf["code"], datetime.date.fromisoformat(date))


ADAPTERS["fuhhwa"] = fetch_holdings
DATED["fuhhwa"] = fetch_on
