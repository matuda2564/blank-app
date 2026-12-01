#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""経済指標(今週ぶん・取れれば来週ぶんも)を取って、docs/ita/data/events.json に書く。

「指値の集まりレーダー」(docs/ita/radar.html)が、この events.json を読む。
ブラウザからは元のサイトへ直接取りに行けない(許可=CORS が無い)ので、ここで取って同じ場所に置く。

使い方:
  python3 tools/ita_events_fetch.py                 # 取りに行って書く
  python3 tools/ita_events_fetch.py --from-file X   # 手元に保存した元データ(JSON)から作る(通信しない)
  python3 tools/ita_events_fetch.py --out PATH      # 書き先を変える

決まりごと:
  - 標準の道具だけを使う(追加のインストールは要らない)。
  - 取れなかったとき・中身が空のときは、いまある events.json を上書きしない(終了コード1)。
    古いデータのままになるが、画面の側が「古いです」と表示する。
  - 元のサイトは回数の制限がきつい(続けて取ると 429 になる)。1時間に1回より多くは回さないこと。

書き出す形(radar.html の内蔵データと同じ並び):
  {"made": "2026-12-01T22:30:00Z",        … 作った時刻(世界標準時)
   "made_jst": "2026-12-02 07:30",        … 同じ時刻の日本時間(人が読む用)
   "src": "https://nfs.faireconomy.media/ff_calendar_thisweek.json",
   "ev": [[時刻(ミリ秒), 通貨, 名前, 重要度(H/M), 予想, 前回], ...]}
  時刻はミリ秒(世界共通の数え方)なので、画面の側で日本時間に直して表示できる。
"""
import argparse
import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.request

SRC_THIS = 'https://nfs.faireconomy.media/ff_calendar_thisweek.json'
SRC_NEXT = 'https://nfs.faireconomy.media/ff_calendar_nextweek.json'  # 無いこともある(その場合は今週ぶんだけ)
HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DEFAULT = os.path.join(HERE, '..', 'docs', 'ita', 'data', 'events.json')
IMPACT = {'high': 'H', 'medium': 'M'}  # 画面が使うのは「重要(H)」と「中(M)」だけ
JST = dt.timezone(dt.timedelta(hours=9))


def fetch(url, timeout=20):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (calendar-fetch)', 'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read().decode('utf-8', 'replace')
    return json.loads(body)  # 混雑時は HTML が返るので、ここで失敗する


def to_rows(raw):
    """元データ(配列)を、画面が使う並びに直す。読めない行は捨てる。"""
    rows = []
    if not isinstance(raw, list):
        return rows
    for x in raw:
        if not isinstance(x, dict):
            continue
        im = IMPACT.get(str(x.get('impact', '')).strip().lower())
        title = str(x.get('title', '')).strip()
        cur = str(x.get('country', '')).strip()
        if not im or not title or not cur:
            continue
        try:
            d = dt.datetime.fromisoformat(str(x.get('date', '')))  # 例 2026-11-30T10:00:00-05:00
        except ValueError:
            continue
        if d.tzinfo is None:  # 時差の印が無い時刻は、いつのことか決められないので使わない
            continue
        rows.append([int(d.timestamp() * 1000), cur, title, im, str(x.get('forecast') or ''), str(x.get('previous') or '')])
    return rows


def main():
    ap = argparse.ArgumentParser(description='経済指標を取って events.json に書く')
    ap.add_argument('--out', default=OUT_DEFAULT)
    ap.add_argument('--from-file', help='通信せず、保存してある元データ(JSON)から作る')
    ap.add_argument('--no-next', action='store_true', help='来週ぶんを取りに行かない')
    a = ap.parse_args()

    srcs, rows = [], []
    if a.from_file:
        with open(a.from_file, encoding='utf-8') as f:
            rows += to_rows(json.load(f))
        srcs.append(SRC_THIS + ' (保存してあったものから)')
    else:
        try:
            rows += to_rows(fetch(SRC_THIS))
            srcs.append(SRC_THIS)
        except (urllib.error.URLError, ValueError, OSError) as e:
            print('取れませんでした(今週ぶん): %s' % e, file=sys.stderr)
            print('いまある events.json は、そのまま残します。', file=sys.stderr)
            return 1
        if not a.no_next:
            try:
                nx = to_rows(fetch(SRC_NEXT))
                if nx:
                    rows += nx
                    srcs.append(SRC_NEXT)
            except (urllib.error.URLError, ValueError, OSError) as e:
                print('来週ぶんは取れませんでした(今週ぶんだけで作ります): %s' % e, file=sys.stderr)

    seen, uniq = set(), []
    for r in sorted(rows, key=lambda r: (r[0], r[1], r[2])):
        k = (r[0], r[1], r[2])
        if k not in seen:
            seen.add(k)
            uniq.append(r)
    if not uniq:
        print('指標が1件も読めませんでした。いまある events.json は、そのまま残します。', file=sys.stderr)
        return 1

    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    out = {
        'made': now.strftime('%Y-%m-%dT%H:%M:%SZ'),
        'made_jst': now.astimezone(JST).strftime('%Y-%m-%d %H:%M'),
        'src': ' + '.join(srcs),
        'note': 'ev = [時刻(ミリ秒), 通貨, 名前, 重要度(H=重要 / M=中), 予想, 前回]。重要度が低いもの・休日は入れていない',
        'ev': uniq,
    }
    path = os.path.abspath(a.out)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
        f.write('\n')
    os.replace(tmp, path)
    last = dt.datetime.fromtimestamp(uniq[-1][0] / 1000, JST).strftime('%Y-%m-%d %H:%M')
    print('書きました: %s (%d件・最後の指標は日本時間 %s)' % (path, len(uniq), last))
    return 0


if __name__ == '__main__':
    sys.exit(main())
