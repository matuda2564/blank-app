# -*- coding: utf-8 -*-
"""2026-11-30 本物の書類(京セラの検収明細表・自社の請求書・売上明細CSV)で分かった不具合の、再発防止の試験。
(本物の書類は、取引先の情報なので、ここには置かない。同じ並びの見本を、作って試す)
 1) 背景の帯が画像になっている『文字入りPDF』を、スキャンと取り違えない(OCRに回さず、文字を読む)
 2) 自社の請求書: メーカー名が上の段・注文番号が空の行・1つのPDFに請求書が2通、を、落とさず読む。合計の検算が合う
 3) 売上明細CSV(見出し: 客先注番・販売数・販売単価・売上金額)を読む
 4) 照合: 番号の書き間違い・番号が空の行を、金額で相手を探して知らせる。数量×単価の書き方が違っても、金額が同じなら一致"""
import os, sys, tempfile, shutil, io
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fitz, mc_core as C, ks_rows, gen_ks3
from PIL import Image

KYO = [("10070000011", "ｾﾝｻ取付作業", 1, 165000), ("10070000029", "ﾘｰｸ治具取付作業", 1, 185000), ("10070000037", "放射温度計修理", 1, 27000),
       ("10070000045", "治具作成", 1, 165500), ("10070000053", "設計作業", 1, 364000), ("10070000061", "SMC ﾊﾟｯﾄﾞ", 5, 1030)]
# 自社: 2行目は番号の書き間違い(…011 が2回)、3行目は末尾ちがい、4行目は番号が空、5行目は 104×3,500
OWN1 = [("10/21", "10070000011", "#", "ｾﾝｻ取付作業", 1, 165000, "2038001"), ("10/21", "10070000011", "#", "ﾘｰｸ治具取付作業", 1, 185000, "2038002"),
        ("10/22", "10070000038", "#", "放射温度計修理作業", 1, 27000, "2038003"), ("10/23", "", "", "治具作成", 1, 165500, "2038004"),
        ("10/30", "10070000053", "", "設計作業", 104, 3500, "2038005")]
OWN2 = [("10/21", "10070000061", "SMC ﾊﾟｯﾄﾞ", "ZP2-T02ZJS-A3", 5, 1030, "2038250")]


def band_png(w=571, h=300):
    b = io.BytesIO(); Image.new("RGB", (w, h), (245, 245, 245)).save(b, "PNG"); return b.getvalue()


def make_own(path):
    d = fitz.open()
    for items in (OWN1, OWN2):
        pg = d.new_page(width=595, height=842); T = lambda xy, s, fs=8, f="japan": pg.insert_text(xy, s, fontname=f, fontsize=fs)
        def R(xr, s, y): T((xr - fitz.get_text_length(s, "helv", 8), y), s, f="helv")
        T((200, 40), "＊＊ 請 求 書 ＊＊", 12)
        for x, h in ((30, "日付"), (70, "ご注文番号"), (160, "メーカー / 品名"), (360, "数 量"), (410, "単 価"), (470, "金 額"), (530, "No.")): T((x, 120), h)
        y = 140
        for dt, on, mk, nm, q, p, no in items:
            if mk: T((160, y), mk)
            y += 11
            T((30, y), dt, f="helv")
            if on: T((70, y), on, f="helv")
            T((160, y), nm); R(385, f"{q:,}", y); R(440, f"{p:,}", y); R(500, f"{q*p:,}", y); T((525, y), no, f="helv")
            y += 13
        T((300, y + 10), "御買上合計"); R(500, f"{sum(q*p for _, _, _, _, q, p, _ in items):,}", y + 10)
    d.save(path)


def test_all():
    tmp = tempfile.mkdtemp()
    try:
        for r in ("発注リスト", "自社請求書", "京セラ請求書"): os.makedirs(os.path.join(tmp, "A", r))
        kp = os.path.join(tmp, "A", "京セラ請求書", "検収明細.pdf"); gen_ks3.make_kyo3(kp, KYO)
        d = fitz.open(kp); pg = d[0]   # 背景の帯(画像)を、紙の半分より広く敷く
        pg.insert_image(fitz.Rect(13, 60, 829, 330), stream=band_png(), overlay=False); pg.insert_image(fitz.Rect(13, 330, 829, 580), stream=band_png(), overlay=False)
        kp2 = kp.replace(".pdf", "_帯つき.pdf"); d.save(kp2); d.close(); os.remove(kp)
        d = fitz.open(kp2); assert not C.is_scanned_page(d[0]), "文字入りのページを、スキャンと取り違えた"; d.close()
        op = os.path.join(tmp, "A", "自社請求書", "請求書.pdf"); make_own(op)
        with open(os.path.join(tmp, "A", "発注リスト", "売上明細.csv"), "w", encoding="cp932", newline="") as f:
            f.write('"受注No","売上No","納品書品名","納品書型番","販売数","単位","販売単価","売上金額","消費税","税込売上金額","客先注番","受注区分"\r\n')
            for dt, on, mk, nm, q, p, no in OWN1 + OWN2:
                f.write(f'"1","{no}","{mk if mk != "#" else "# "}","{nm}","{q}","式","{p}.00","{q*p}","{q*p//10}","{q*p*11//10}","{on}","ｵｰﾀﾞｰ/ｵｰﾀﾞｰ"\r\n')
        kd = C.read_doc(kp2, "京セラ請求書"); assert kd.src != "ocr", kd.kind
        kr = ks_rows.extract(kd); assert len(kr) == len(KYO) and ks_rows.read_check(kd, kr)[0] == "ok", (len(kr), ks_rows.read_check(kd, kr))
        od = C.read_doc(op, "自社請求書"); orows = ks_rows.extract(od)
        assert len(orows) == 6, len(orows)
        assert sum(1 for r in orows if not r["model_raw"]) == 1 and ks_rows.read_check(od, orows)[0] == "ok", ks_rows.read_check(od, orows)
        assert orows[5]["name"].startswith("SMC") and "ZP2-T02ZJS-A3" in orows[5]["name"] and orows[0]["name"] == "ｾﾝｻ取付作業", [r["name"] for r in orows]
        cd = C.read_doc(os.path.join(tmp, "A", "発注リスト", "売上明細.csv"), "発注リスト"); crow = ks_rows.extract(cd)
        assert len(crow) == 6 and sum(r["amount"] for r in crow) == sum(q * p for _, _, _, _, q, p, _ in OWN1 + OWN2), [(r["model_raw"], r["amount"]) for r in crow]
        out = C.run_vendor(os.path.join(tmp, "A"), mode="ks")
        assert not [w for w in out["warnings"] if "≠" in w], out["warnings"]
        for rl in (["自社請求書", "京セラ請求書"], ["発注リスト", "京セラ請求書"]):
            rs = [r for p in out["pairs"] if p["rl"] == rl for r in p["results"]]
            df = [r for r in rs if r["status"] == "DIFF"]; ok = [r for r in rs if r["status"] == "OK"]
            assert len(df) == 3 and len(ok) == 3, (rl, [(r["status"], r["model"], r["msg"]) for r in rs])
            msgs = " ".join(r["msg"] for r in df)
            assert "10070000011 ⇔ 京セラ請求書 10070000029" in msgs and "10070000038 ⇔ 京セラ請求書 10070000037" in msgs and "注文番号が書かれていない" in msgs and "10070000045" in msgs, msgs
            assert any("書き方だけが違う" in r["msg"] and "104×3,500" in r["msg"] for r in ok), [r["msg"] for r in ok]
        rs = [r for p in out["pairs"] if p["rl"] == ["発注リスト", "自社請求書"] for r in p["results"]]
        assert sum(1 for r in rs if r["status"] == "OK") == 5 and sum(1 for r in rs if r["status"] == "REVIEW") == 1 and not [r for r in rs if r["status"] == "DIFF"], [(r["status"], r["msg"]) for r in rs]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("ks_real_1130 OK")


if __name__ == "__main__":
    test_all()
