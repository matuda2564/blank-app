# -*- coding: utf-8 -*-
"""自動の答え合わせ用に、PAXG(金に連動する暗号資産)の1分足を、Binance の公開データ置き場から1日ずつ取ってためる。

使い方: python tools/ita_paxg_fetch.py <ためる場所>
  → <ためる場所>/paxg1m/<年-月-日>.csv(t,o,h,l,c,v。t は足の始まり・UTCのミリ秒)

なぜ PAXG か: 板ラダーの本番の合図(1分足の押し目終了)は、この PAXGUSDT の1分足 1年分で測って決めた(2025-11〜2026-10)。
同じデータ源の『測ったあとの期間』で回すのが、いちばん素直な答え合わせになる。
出どころ: https://data.binance.vision(Binance の公開データ。鍵は要らない)。1日分は翌日に出る。
指紋(.CHECKSUM)を確かめてから置く。
"""
import csv, datetime, hashlib, io, os, sys, time, urllib.error, urllib.request, zipfile

BASE = "https://data.binance.vision/data/spot/daily/klines/PAXGUSDT/1m/PAXGUSDT-1m-{d}.zip"
FIRST = datetime.date(2026, 10, 25)   # 答え合わせは 2026-11-01 から。その前の1週間は、山谷を作るための助走
MAX_DAYS = 40                          # 1回で取る日数の上限(初回でも数分で終わるように)


def get(url, tries=3):
    for k in range(tries):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "ita-forward"}), timeout=60).read()
        except urllib.error.HTTPError as e:
            if e.code == 404: return None          # まだ出ていない日
            if k == tries - 1: raise
        except (urllib.error.URLError, TimeoutError):
            if k == tries - 1: raise
        time.sleep(3 * (k + 1))


def fmt(v):
    s = repr(float(v))
    return s[:-2] if s.endswith(".0") else s


def day(root, d):
    out = os.path.join(root, "paxg1m", d.isoformat() + ".csv")
    if os.path.exists(out): return "ある"
    url = BASE.format(d=d.isoformat())
    z = get(url)
    if z is None: return "まだ"
    ck = get(url + ".CHECKSUM")
    if not ck or ck.split()[0].decode() != hashlib.sha256(z).hexdigest():
        raise ValueError(f"{d} 指紋が合わない")
    rows = []
    with zipfile.ZipFile(io.BytesIO(z)) as zf:
        names = zf.namelist()
        if len(names) != 1 or not names[0].endswith(".csv"): raise ValueError(f"{d} 中身の形が違う")
        for a in csv.reader(io.TextIOWrapper(zf.open(names[0]), encoding="ascii")):
            t = int(a[0]); t = t // 1000 if t > 10**14 else t          # 2025年からは マイクロ秒
            o, h, l, c, v = (float(x) for x in a[1:6])
            if not (0 < l <= min(o, c) and h >= max(o, c) and t % 60000 == 0): raise ValueError(f"{d} 形のおかしい足")
            rows.append(",".join([str(t)] + [fmt(x) for x in (o, h, l, c, v)]) + "\n")
    day0 = int(datetime.datetime(d.year, d.month, d.day, tzinfo=datetime.timezone.utc).timestamp() * 1000)
    if not rows or not all(day0 <= int(r.split(",")[0]) < day0 + 86400000 for r in rows): raise ValueError(f"{d} 日付の違う足")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out + ".tmp", "w", encoding="utf-8", newline="") as f:
        f.write("t,o,h,l,c,v\n"); f.writelines(sorted(set(rows), key=lambda r: int(r.split(",")[0])))
    os.replace(out + ".tmp", out)
    return f"取った({len(rows)}本)"


def main():
    if len(sys.argv) != 2: sys.exit("使い方: python tools/ita_paxg_fetch.py <ためる場所>")
    root = sys.argv[1]; today = datetime.datetime.now(datetime.timezone.utc).date()
    d, got = FIRST, 0
    while d < today and got < MAX_DAYS:
        r = day(root, d)
        if r.startswith("取った"): got += 1; print(d, r)
        elif r == "まだ":
            if d >= today - datetime.timedelta(days=3): print(d, "まだ出ていない"); break
            print(d, "★置き場に無い日(飛ばして先へ進む。答え合わせの記録にこの日は入らない)")
        d += datetime.timedelta(days=1)
    print("取った日数:", got)


if __name__ == "__main__":
    main()
