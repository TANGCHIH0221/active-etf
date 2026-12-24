# -*- coding: utf-8 -*-
"""補回漏抓的持股日。

固定樣本要求視窗內每個交易日都有持股,少一天整檔就會從 20 日排行消失
(00406A 曾因 12-02 一天沒抓到,1,900 億規模整檔不列入)。漏抓多半是排程延遲或
投信當天晚公布,資料其實還查得到,所以每次更新順手補。

- 只問支援指定日期的投信(adapters.base.DATED);其餘缺口維持「未知」,不推估。
- 回傳的持股日必須與要求完全相同才採用。
- 補回的資料另存 revision(kind=backfill),原始快照一律不覆寫。
"""
import json
from pathlib import Path

import outputs
from adapters import base
from trading_calendar import load_calendar, sessions
from trends import canonical_history

MAX_REQUESTS = 60  # 單次上限,避免對投信網站造成負擔;剩下的下次再補
MAX_TRIES = 3      # 同一天問三次都沒有,就當作投信沒有這份資料


def find_gaps(history_dir, registry, calendar=None):
    """[(date, etf)],新的優先。只看該檔第一筆與最後一筆持股之間。"""
    calendar = calendar or load_calendar()
    records, _, _, _, _ = canonical_history(history_dir, registry)
    held = {}
    for etf, day in records:
        held.setdefault(etf, set()).add(day)
    gaps = []
    for etf, days in held.items():
        if registry[etf].get("adapter") not in base.DATED:
            continue
        expected = sessions(min(days), max(days), calendar) or []
        gaps += [(day, etf) for day in expected if day not in days]
    return sorted(gaps, reverse=True)


def fetch_gaps(gaps, registry, tries, log=print):
    """逐一補抓;回傳 ({date: {etf: entry}}, 更新後的 tries)。單檔失敗不影響其他檔。"""
    found, tries = {}, dict(tries)
    todo = [g for g in gaps if tries.get("{}@{}".format(g[1], g[0]), 0) < MAX_TRIES]
    for day, etf in todo[:MAX_REQUESTS]:
        key = "{}@{}".format(etf, day)
        try:
            got, holdings, meta = base.DATED[registry[etf]["adapter"]](registry[etf], day)
        except Exception as e:  # 補資料是加分項,任何錯誤都不該拖垮當日更新
            log("  ↺ 補抓 {} {} 失敗:{}".format(etf, day, str(e)[:120]))
            continue
        if got != day or not holdings:
            tries[key] = tries.get(key, 0) + 1
            continue
        tries.pop(key, None)
        found.setdefault(day, {})[etf] = {
            "status": "ok", "data_date": day, "events": [], "meta": meta or {},
            "holdings": outputs.holdings_to_json(holdings)}
    return found, tries


def to_documents(history_dir, found):
    """[(path, doc)]:每個日期一份 revision,只含補回的 ETF。"""
    root = Path(history_dir)
    out = []
    for day, etfs in sorted(found.items()):
        same_day = [d for _, d in outputs.iter_snapshots(root) if d.get("date") == day]
        revision = max([d.get("revision", 0) for d in same_day] or [0]) + 1
        out.append((root / "revisions" / "{}-{:04d}.json".format(day, revision),
                    {"date": day, "revision": revision, "kind": "backfill", "etfs": etfs}))
    return out


def run(history_dir, registry, tries_path, log=print):
    """回傳 ([(path, doc)], tries)。不落盤,由主流程一次寫入。"""
    path = Path(tries_path)
    tries = json.loads(path.read_text()) if path.exists() else {}
    gaps = find_gaps(history_dir, registry)
    if not gaps:
        return [], tries
    found, tries = fetch_gaps(gaps, registry, tries, log)
    docs = to_documents(history_dir, found)
    log("補缺口:缺 {} 檔日,補回 {} 檔日".format(
        len(gaps), sum(len(d["etfs"]) for _, d in docs)))
    return docs, tries
