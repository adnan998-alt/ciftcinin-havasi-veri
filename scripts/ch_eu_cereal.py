"""European Commission DG AGRI weekly cereal prices, with original price stages.

Official endpoint documentation:
https://agridata.ec.europa.eu/extensions/API_Documentation/cereals.html
Only explicitly EUR/tonne entries from EU member states are emitted.
"""
from __future__ import annotations
import argparse
import datetime as dt
import json
import math
from pathlib import Path
import re
import time
import urllib.parse
import urllib.request
import urllib.error
from collections import defaultdict

URL = "https://api.tech.ec.europa.eu/agrifood/api/cereal/prices"
SOURCE = "European Commission, DG AGRI"
SOURCE_URL = "https://agridata.ec.europa.eu/Extensions/DataPortal/cereals.html"
COUNTRIES = {
    "AT": "Avusturya", "BE": "Belçika", "BG": "Bulgaristan",
    "HR": "Hırvatistan", "CY": "Kıbrıs", "CZ": "Çekya",
    "DK": "Danimarka", "EE": "Estonya", "FI": "Finlandiya",
    "FR": "Fransa", "DE": "Almanya", "EL": "Yunanistan", "GR": "Yunanistan",
    "HU": "Macaristan", "IE": "İrlanda", "IT": "İtalya",
    "LV": "Letonya", "LT": "Litvanya", "LU": "Lüksemburg",
    "MT": "Malta", "NL": "Hollanda", "PL": "Polonya",
    "PT": "Portekiz", "RO": "Romanya", "SK": "Slovakya",
    "SI": "Slovenya", "ES": "İspanya", "SE": "İsveç",
}
BATCHES = ["FR,DE,RO,BG,PL,HU", "AT,BE,CZ,ES,IT,NL,PT,SK", "DK,EE,FI,EL,HR,IE,LT,LV,SE,SI"]
PRODUCT_CODES = "BLT,MAI,ORGFOUR,DUR"
PRODUCT_NAMES = {
    "soft wheat": "Yumuşak buğday", "milling wheat": "Ekmeklik buğday",
    "bread wheat": "Ekmeklik buğday", "wheat": "Buğday",
    "durum wheat": "Makarnalık buğday", "feed wheat": "Yemlik buğday",
    "maize": "Mısır", "feed maize": "Yemlik mısır",
    "feed barley": "Yemlik arpa", "barley": "Arpa", "malting barley": "Maltlık arpa",
}
def unpack(value):
    if isinstance(value, list):
        for item in value:
            yield from unpack(item)
    elif isinstance(value, dict) and 'memberStateCode' in value:
        yield value
    else:
        raise ValueError("Unexpected API record or payload")

def date_of(s):
    return dt.datetime.strptime(s, "%d/%m/%Y").date()

def parse_price(value, unit):
    if str(unit).strip().upper() not in {"TONNES", "TONNE", "T", "EUR/T", "EUR/TONNE"}:
        raise ValueError("Unsupported unit")
    if not isinstance(value, str):
        raise ValueError("Currency not explicit")
    # API documents EUR price strings (e.g. €175.00).
    val = re.fullmatch(r"\s*(?:€|EUR)\s*(\d+(?:[.,]\d{1,2})?)\s*", value)
    if not val:
        val = re.fullmatch(r"\s*(\d+(?:[.,]\d{1,2})?)\s*(?:€|EUR)\s*", value)
    if not val:
        raise ValueError("Unsupported price or currency")
    p = float(val.group(1).replace(",", "."))
    if not math.isfinite(p) or p <= 0:
        raise ValueError("Invalid price")
    return p

def normalize(raw, today):
    grouped = defaultdict(dict)
    for r in unpack(raw):
        try:
            code = str(r["memberStateCode"]).strip().upper()
            country = str(r["memberStateName"]).strip()
            product = str(r["productName"]).strip()
            market = str(r["marketName"]).strip()
            stage = str(r["stageName"]).strip()
            if code not in COUNTRIES or not all((country, product, market, stage)) or any(x.lower() in ("none","null") for x in (country,product,market,stage)):
                continue
            start = date_of(r["beginDate"])
            end = date_of(r["endDate"])
            if end < today-dt.timedelta(days=75) or end > today or (end-start).days != 6:
                continue
            price = parse_price(r["price"], r["unit"])
            key = (code, country, product, market, stage)
            # A duplicate with a conflicting value is deliberately excluded.
            if end in grouped[key] and grouped[key][end] != price:
                grouped[key][end] = None
            else:
                grouped[key][end] = price
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    out = []
    for (code,country,product,market,stage), bydate in grouped.items():
        if not bydate: continue
        latest = max(bydate)
        price = bydate[latest]
        if price is None or latest < today-dt.timedelta(days=45): continue
        prior_date = latest-dt.timedelta(days=7)
        prev = bydate.get(prior_date)
        history = [dict(date=date.isoformat(), price=p) for date,p in sorted(bydate.items()) if p is not None and date>=latest-dt.timedelta(days=30)]
        out.append(dict(country=code,country_en=country,country_tr=COUNTRIES[code],
                        product=product,product_tr=PRODUCT_NAMES.get(product.lower(),product),
                        market=market,stage=stage,date=latest.isoformat(),price=price,
                        currency="EUR",unit="t",change_percent=None if prev is None else round(100*(price-prev)/prev,2),
                        history=history))
    out.sort(key=lambda r:(r["country"],r["product"],r["market"],r["stage"]))
    return out

def fetch(codes,today):
    params=dict(memberStateCodes=codes,productCodes=PRODUCT_CODES,
                beginDate=(today-dt.timedelta(days=56)).strftime("%d/%m/%Y"),
                endDate=today.strftime("%d/%m/%Y"))
    url = URL+"?"+urllib.parse.urlencode(params,safe=",/")
    req=urllib.request.Request(url,headers={"Accept":"application/json","User-Agent":"CiftcininHavasi/2.0 market-data"})
    with urllib.request.urlopen(req,timeout=55) as resp:
        raw=resp.read(12_000_001)
        if len(raw)>12_000_000: raise ValueError("Response too large")
        return list(unpack(json.loads(raw.decode("utf-8-sig"))))

def make_snapshot(raw,today):
    rows=normalize(raw,today)
    countries={r["country"] for r in rows}
    if len(rows)<8 or len(countries)<3:
        raise ValueError(f"Too little valid data: {len(rows)} markets / {len(countries)} countries")
    if max(r["date"] for r in rows)<(today-dt.timedelta(days=21)).isoformat():
        raise ValueError("No recent weekly observation in the past 21 days")
    return dict(format="ch-eu-cereal/1",source=SOURCE,source_url=SOURCE_URL,
                generated=today.isoformat(),count=len(rows),country_count=len(countries),prices=rows)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--input",type=Path,help="Use locally downloaded raw EU API JSON")
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    today=dt.date.today()
    if args.input:
        doc=make_snapshot(json.loads(args.input.read_text(encoding="utf-8-sig")),today)
    else:
        records=[]
        for codes in BATCHES:
            try:
                values=fetch(codes,today)
                records.extend(values)
                print(codes, len(values),flush=True)
            except Exception as exc:
                print(codes,"SKIP",str(exc),flush=True)
            time.sleep(2)
        doc=make_snapshot(records,today)
    if args.out.exists():
        try:
            prev=json.loads(args.out.read_text(encoding="utf-8-sig"))
            if prev.get("format")=="ch-eu-cereal/1":
                if max(r["date"] for r in doc["prices"]) < max(r["date"] for r in prev["prices"]):
                    raise ValueError("New snapshot is older; keeping existing data")
        except (KeyError,AttributeError,json.JSONDecodeError):
            pass
    args.out.parent.mkdir(parents=True,exist_ok=True)
    tmp=args.out.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc,ensure_ascii=False,separators=(",",":"))+"\n",encoding="utf-8")
    tmp.replace(args.out)
    print("EU CEREAL OK",doc["count"],"markets",doc["country_count"],"countries")
    print("LATEST OBSERVATION",max(r["date"] for r in doc["prices"]))
if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        print("EU MARKET ERROR:", exc, flush=True)
        raise SystemExit(1)
