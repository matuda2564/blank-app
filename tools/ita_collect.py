# -*- coding: utf-8 -*-
"""板ラダーの『検証用のデータ』を、毎回 少しずつ足して ためる。

使い方: python tools/ita_collect.py <ためる場所>
  (GitHub の ita_collect が 10分ごとに動かす。ためる場所 = ita-data の枝を取り出したフォルダ)

なぜ要るか:
  取引所(Hyperliquid)は、5分足を いつでも 約17日分しか返さない(1分足は約3日半)。
  板(注文の厚さ)は、その瞬間のものしか返さない。過去の板は、どこにも残っていない。
  → 自分で取って ためておかないと、検証に使える長さが いつまでも17日のまま。

ためる物(全部 Hyperliquid の公開データ。鍵も個人の情報も使わない):
  c/<銘柄>/<足>/<年-月>.csv     ローソク足(5分・1時間)。確定した足だけ。t は足の始まり(UTCのミリ秒)
  c/<銘柄>/1m/<年-月-日>.csv     1分足は量が多いので1日ごとのファイル(毎回 書き直すのが その日の分だけで済む)
  book/<銘柄>/<年-月-日>.jsonl   板の写真(細かい板 20段×両側 と、粗い板 20段×両側)を、取るたびに1行
  index.json                     銘柄ごとに、どこからどこまで たまっているか(板ラダーの画面が読む)
"""
import json, math, os, sys, time, urllib.request, urllib.error, datetime

URL = "https://api.hyperliquid.xyz/info"
# 板ラダー(docs/ita/ladder.html の SYMS)と同じ銘柄・同じ呼び名
SYMS = [("GOLD", "xyz:GOLD"), ("JPY", "xyz:JPY"), ("EUR", "xyz:EUR"), ("BTC", "BTC"), ("ETH", "ETH"),
        ("SILVER", "xyz:SILVER"), ("CL", "xyz:CL"), ("JP225", "xyz:JP225"), ("XYZ100", "xyz:XYZ100"), ("SP500", "xyz:SP500")]
TFS = {"1m": 60_000, "5m": 300_000, "1h": 3_600_000}
MAXBARS = 5000            # 取引所が1回で返す本数の上限
BOOK_SIG = (5, 3)         # 板の細かさ(有効数字の桁)。5=いちばん細かい / 3=粗い(遠くの厚い所まで見える)
HEAD = "t,o,h,l,c,v,n\n"
DEADLINE = 150           # 新しい銘柄に取りかかるのは、ここまで(秒)。過ぎたら残りは次の回に回す
HARD = 180               # 1つ1つの問い合わせも、ここを過ぎたら待たずに諦める(ワークフローは10分。やり直し3周でも置く時間を残すため)
T0 = time.time()


def post(body, tries=4):
    data = json.dumps(body).encode()
    left = lambda: HARD - (time.time() - T0)
    for k in range(tries):
        if left() <= 1: raise TimeoutError("時間切れ")
        try:
            req = urllib.request.Request(URL, data=data, headers={"Content-Type": "application/json", "User-Agent": "ita-collect"})
            return json.loads(urllib.request.urlopen(req, timeout=min(30, left())).read())
        except urllib.error.HTTPError as e:
            w = 10 * (k + 1)
            if e.code == 429 and k < tries - 1 and left() > w + 5: time.sleep(w); continue   # 取りすぎ → 待って取り直す
            raise
        except (urllib.error.URLError, TimeoutError):
            w = 3 * (k + 1)
            if k < tries - 1 and left() > w + 5: time.sleep(w); continue
            raise


def num(x):
    v = float(x)
    if not math.isfinite(v): raise ValueError("数でない値")
    return v


def fmt(v):
    s = repr(float(v))
    return s[:-2] if s.endswith(".0") else s


def file_of(t, tf):
    """足のファイル名(1分足は日ごと・ほかは月ごと)"""
    return datetime.datetime.fromtimestamp(t / 1000, datetime.timezone.utc).strftime("%Y-%m-%d" if tf == "1m" else "%Y-%m")


DROPPED = []


def read_csv(p):
    rows = {}
    if not os.path.exists(p): return rows
    with open(p, encoding="utf-8") as f:
        next(f, None)
        for line in f:
            a = line.rstrip("\n").split(",")
            if len(a) == 7 and a[0].isdigit(): rows[int(a[0])] = line if line.endswith("\n") else line + "\n"
            elif line.strip(): DROPPED.append(p)   # 読めない行(手で壊した など)。次の書き直しで消えるので、数をログに出す
    return rows


def last_t(d):
    """そのフォルダで いちばん新しい足の時刻(無ければ None)"""
    if not os.path.isdir(d): return None
    fs = sorted(x for x in os.listdir(d) if x.endswith(".csv"))
    for fn in reversed(fs):
        r = read_csv(os.path.join(d, fn))
        if r: return max(r)
    return None


def candles(root, sid, coin, tf, now, bad):
    ms = TFS[tf]; d = os.path.join(root, "c", sid, tf); os.makedirs(d, exist_ok=True)
    lt = last_t(d)
    start = now - MAXBARS * ms if lt is None else max(now - MAXBARS * ms, lt - 3 * ms)
    a = post({"type": "candleSnapshot", "req": {"coin": coin, "interval": tf, "startTime": int(start), "endTime": int(now)}})
    by_m = {}
    for x in a if isinstance(a, list) else []:
        try:
            t, T = int(x["t"]), int(x["T"])
            o, h, l, c, v, n = num(x["o"]), num(x["h"]), num(x["l"]), num(x["c"]), num(x["v"]), int(x.get("n", 0))
        except (KeyError, ValueError, TypeError):
            bad.append(f"{sid} {tf} 読めない足"); continue
        if T >= now: continue                                   # まだ確定していない足は入れない
        # 時刻の確かめ: 足の終わりが始まり+幅−1 で、2020年より後・いまより前(未来の時刻が1本でも入ると、次からの取得が止まるため)
        if not (T == t + ms - 1 and 1_577_836_800_000 <= t < now and t % ms == 0):
            bad.append(f"{sid} {tf} 時刻のおかしい足"); continue
        if not (0 < l <= min(o, c) and h >= max(o, c) and v >= 0):
            bad.append(f"{sid} {tf} {t} 形のおかしい足"); continue
        by_m.setdefault(file_of(t, tf), {})[t] = f"{t},{fmt(o)},{fmt(h)},{fmt(l)},{fmt(c)},{fmt(v)},{n}\n"
    added = 0
    for m, new in by_m.items():
        p = os.path.join(d, m + ".csv"); rows = read_csv(p); before = len(rows)
        rows.update(new)                                         # 同じ時刻なら新しい方(確定した値)で置き換える
        added += len(rows) - before
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(HEAD); f.writelines(rows[k] for k in sorted(rows))
        os.replace(tmp, p)
    return added


def levels(side):
    out = []
    for lv in side[:20]:
        px, sz = num(lv["px"]), num(lv["sz"])
        if px <= 0 or sz < 0: raise ValueError("板の値がおかしい")
        out.append([px, float(f"{sz:.5g}")])
    return out


def book(root, sid, coin, now):
    snap = {"t": int(now)}
    for sig in BOOK_SIG:
        b = post({"type": "l2Book", "coin": coin, "nSigFigs": sig})
        bids, asks = levels(b["levels"][0]), levels(b["levels"][1])
        if not bids or not asks: raise ValueError("板が空")
        snap["s" + str(sig)] = {"b": bids, "a": asks}
        if sig == BOOK_SIG[0]: snap["mid"] = float(f"{(bids[0][0] + asks[0][0]) / 2:.8g}"); snap["bt"] = int(b.get("time", now))
    day = datetime.datetime.fromtimestamp(now / 1000, datetime.timezone.utc).strftime("%Y-%m-%d")
    d = os.path.join(root, "book", sid); os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, day + ".jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(snap, separators=(",", ":")) + "\n")


def index(root):
    out = {"src": "Hyperliquid の公開データ", "syms": {}}   # 毎回かわる時刻は入れない(変化が無い回に置き直さないため)
    for sid, coin in SYMS:
        e = {"coin": coin}
        for tf in TFS:
            d = os.path.join(root, "c", sid, tf)
            fs = sorted(x for x in os.listdir(d) if x.endswith(".csv")) if os.path.isdir(d) else []
            n = 0; first = last = None
            for fn in fs:
                r = read_csv(os.path.join(d, fn))
                if not r: continue
                n += len(r); first = min(r) if first is None else first; last = max(r)
            e[tf] = {"rows": n, "first": first, "last": last, "files": fs}
        d = os.path.join(root, "book", sid)
        days = sorted(x[:-6] for x in os.listdir(d) if x.endswith(".jsonl")) if os.path.isdir(d) else []
        snaps = 0
        for dy in days:
            with open(os.path.join(d, dy + ".jsonl"), encoding="utf-8") as f: snaps += sum(1 for _ in f)
        e["book"] = {"days": days, "snaps": snaps}
        out["syms"][sid] = e
    with open(os.path.join(root, "index.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    return out


def main():
    if len(sys.argv) != 2: sys.exit("使い方: python tools/ita_collect.py <ためる場所>")
    root = sys.argv[1]; os.makedirs(root, exist_ok=True)
    now = int(time.time() * 1000); bad = []; fails = []; added = {}
    for sid, coin in SYMS:
        if time.time() - T0 > DEADLINE: fails.append(f"{sid} 以降: 時間切れ(次の回に回す)"); break
        try: book(root, sid, coin, now)
        except Exception as e: fails.append(f"{sid} 板: {type(e).__name__}")
        for tf in TFS:
            try: added[f"{sid} {tf}"] = candles(root, sid, coin, tf, now, bad)
            except Exception as e: fails.append(f"{sid} {tf}: {type(e).__name__}")
            time.sleep(0.5)                                      # 取引所に負担をかけない間隔
    ix = index(root)
    print("足した本数:", {k: v for k, v in added.items() if v})
    for sid, e in ix["syms"].items():
        print(sid, "5分足", e["5m"]["rows"], "本 / 板", e["book"]["snaps"], "枚")
    if bad: print("落とした足:", len(bad), bad[:5])
    if DROPPED: print("読めない行を捨てた:", len(DROPPED), sorted(set(DROPPED))[:5])
    if fails: print("取れなかった:", fails)
    if len(fails) >= len(SYMS) * (len(TFS) + 1): sys.exit("1つも取れなかった")   # 全部だめなら失敗にする(一部なら次の回で取り直す)


if __name__ == "__main__":
    main()
