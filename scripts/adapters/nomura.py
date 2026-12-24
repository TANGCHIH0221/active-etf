# -*- coding: utf-8 -*-
"""野村投信(nomurafunds.com.tw)adapter。

資料源(2026-08-06 探勘):
- POST https://www.nomurafunds.com.tw/API/ETFAPI/api/Fund/GetFundTradeInfo
    body {"Type":1,"Keyword":"","FundNo":"00980A","Date":"2026-08-06"}
    無需 session/token,一般 UA 直接可取。
- Date 是 PCF **公告日**(= 持股日的次一交易日),假日或尚未公告回 Entries=null,
  故由次一交易日起往回試;查特定持股日則用該日的次一交易日。
- 回應 Entries:
    CNavDtStr        持股資料日 '2026/08/05'(CPcfdate 是公告日 T+1,不可用)
    Stocks[]         CStockCode/CStockName/CQuantity/CWeightsPct(已是百分比數值)
    CAnceTotalAv     基金淨資產     CAnceTotalIssues 已發行單位
    CAnceNav         每單位淨值(字串) CBeneficiariesCount 受益人數
"""
import datetime

from trading_calendar import next_session

from .base import (ADAPTERS, DATED, AdapterError, Holding, is_bot_challenge, post,
                   probe_days, to_num, validate_holdings)

TRADEINFO = "https://www.nomurafunds.com.tw/API/ETFAPI/api/Fund/GetFundTradeInfo"


def parse_tradeinfo(d, etf_code):
    """GetFundTradeInfo → (data_date, [Holding], meta);查無資料回三個 None 供重試。"""
    e = d.get("Entries")
    if not e:
        return None, None, None
    rows = e.get("Stocks") or []
    if not rows or not e.get("CNavDtStr"):
        return None, None, None
    holdings = [Holding(code=str(r["CStockCode"]).strip(),
                        name=str(r["CStockName"]).strip(),
                        shares=int(r["CQuantity"]),
                        weight=float(r["CWeightsPct"]))
                for r in rows]
    data_date = e["CNavDtStr"].replace("/", "-")
    meta = {"scale": to_num(e.get("CAnceTotalAv")),
            "units": to_num(e.get("CAnceTotalIssues")),
            "nav_per_unit": to_num(e.get("CAnceNav")),
            "holders": to_num(e.get("CBeneficiariesCount"))}
    return data_date, validate_holdings(holdings, etf_code), meta


def _query(code, day):
    """以公告日查詢;查無資料回三個 None。"""
    r = post(TRADEINFO, json={"Type": 1, "Keyword": "", "FundNo": code,
                              "Date": day.isoformat()},
             headers={"Content-Type": "application/json"})
    if is_bot_challenge(r):
        # 2026-08-08 起野村全站(含首頁)對自動請求以 HTTP 200 回一張驗證圖。
        # 這不是改版也不是程式壞掉,是站方擋自動存取——不嘗試繞過,直接讓
        # 這幾檔走 stale 流程,並把原因說清楚以免被誤判為 adapter 需要修。
        raise AdapterError(
            "nomura: {} 網站啟用機器人驗證(回傳驗證圖非資料),暫時無法取得"
            .format(code))
    try:
        d = r.json()
    except ValueError:
        raise AdapterError("nomura: {} 回非 JSON(改版?)".format(code))
    return parse_tradeinfo(d, code)


def fetch_holdings(etf):
    for day in probe_days():
        found = _query(etf["code"], day)
        if found[1]:
            return found
    raise AdapterError("nomura: {} 連續 8 個交易日無持股資料".format(etf["code"]))


def fetch_on(etf, date):
    return _query(etf["code"], next_session(datetime.date.fromisoformat(date)))


ADAPTERS["nomura"] = fetch_holdings
DATED["nomura"] = fetch_on
