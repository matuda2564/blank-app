# -*- coding: utf-8 -*-
"""仕入リストの PDF を作る(試験用)。販売管理から『PDFで出した一覧』と同じ形: 見出し1行 + 明細(文字は左寄せ・数は右寄せ)。ページをまたぐと、見出しがもう一度 出る"""
import fitz

HEAD = ["計上日", "仕入先", "支払先", "型番", "品名", "仕入数", "仕入単価", "仕入金額", "消費税", "税込仕入金額", "納品書確認"]
X = [20, 70, 170, 270, 370, 480, 525, 585, 645, 695, 765]   # 列の左端
W = [48, 98, 98, 98, 108, 43, 58, 58, 48, 68, 60]             # 列の幅(重ならない)
NUM = {5, 6, 7, 8, 9}


def make(path, rows, per_page=38, scan=False, fs=6.5):
    """rows: HEAD と同じ並びの値。scan=True なら、ページを画像にして(スキャンと同じ)、文字を持たないPDFにする"""
    d = fitz.open()
    def tw(s): return fitz.get_text_length(s, fontname="japan", fontsize=fs)
    def put(pg, y, vals):
        for j, v in enumerate(vals):
            s = f"{v:,.0f}" if isinstance(v, (int, float)) else str(v)
            while not isinstance(v, (int, float)) and tw(s) > W[j] - 3 and len(s) > 1: s = s[:-1]   # 長い名前は、枠で切れる(数は切らない)
            x = X[j] + W[j] - 2 - tw(s) if (j in NUM and isinstance(v, (int, float))) else X[j]
            pg.insert_text((x, y), s, fontname="japan", fontsize=fs)
    for i in range(0, max(1, len(rows)), per_page):
        pg = d.new_page(width=842, height=595)
        pg.insert_text((20, 30), "仕入リスト", fontname="japan", fontsize=11)
        put(pg, 50, HEAD)
        for k, r in enumerate(rows[i:i + per_page]): put(pg, 64 + 13 * k, r)
    if scan:
        o = fitz.open()
        for pg in d:
            pm = pg.get_pixmap(dpi=200); np_ = o.new_page(width=pg.rect.width, height=pg.rect.height); np_.insert_image(np_.rect, pixmap=pm)
        o.save(path); o.close()
    else:
        d.save(path)
    d.close()
