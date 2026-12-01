# -*- coding: utf-8 -*-
"""板ラダーの『長期チャート』用のデータを取り直す(日足の終値だけ)。
使い方: python tools/ita_long_data.py   → docs/ita/data/long.json を書き換える
出どころ: Yahoo Finance の公開チャートデータ(GC=F = NY金先物の期近つなぎ / JPY=X = ドル円)。売買の判断に使う正確な値ではなく、長い目で形を見るためのもの"""
import json, os, time, urllib.request, datetime

SYMS = {"gold": ("GC=F", "ゴールド(NY金先物・ドル/オンス)", 1), "usdjpy": ("JPY=X", "ドル円(円)", 3)}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs", "ita", "data", "long.json")


def fetch(sym):
    u = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.request.quote(sym)}?period1=946684800&period2={int(time.time())}&interval=1d"
    r = json.loads(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=30).read())["chart"]["result"][0]
    ts, cl = r["timestamp"], r["indicators"]["quote"][0]["close"]
    off = r["meta"].get("gmtoffset", 0); d, c = [], []
    for t, v in zip(ts, cl):
        if v is None or v <= 0: continue
        day = int(datetime.datetime.fromtimestamp(t + off, datetime.timezone.utc).strftime("%Y%m%d"))
        if d and day <= d[-1]: continue
        d.append(day); c.append(v)
    return d, c


def main():
    out = {"made": time.strftime("%Y-%m-%d"), "src": "Yahoo Finance(日足の終値)", "syms": {}}
    for k, (sym, label, nd) in SYMS.items():
        d, c = fetch(sym)
        # 明らかな異常値(1日だけ5%以上 飛んで、翌日に元へ戻る点 = データの乱れ)は、落とす
        def spike(i):
            if not 0 < i < len(c) - 1: return False
            a, b = c[i] / c[i - 1] - 1, c[i + 1] / c[i] - 1
            return abs(a) > 0.05 and abs(b) > 0.05 and a * b < 0
        keep = [i for i in range(len(c)) if not spike(i)]
        if len(keep) < len(c): print(k, "落とした点:", [d[i] for i in range(len(c)) if i not in set(keep)])
        d, c = [d[i] for i in keep], [round(c[i], nd) for i in keep]
        out["syms"][k] = {"label": label, "ticker": sym, "d": d, "c": c}
        print(k, len(d), d[0], d[-1], c[-1])
    with open(OUT, "w", encoding="utf-8") as f: json.dump(out, f, ensure_ascii=False, separators=(",", ":"))


if __name__ == "__main__":
    main()
