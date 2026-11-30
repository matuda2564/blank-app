# -*- coding: utf-8 -*-
"""京セラ『検収明細表』の、決まった型の試験。
 1) 型どおりの書類は、型で読む(通し番号が全部そろう・合計が合う)
 2) 個単(H=100個あたりの単価)でも、合格数×単価÷100 = 検収金額 として読む
 3) 通し番号(No.)が欠けていたら、知らせる(ページ抜け・読み取り漏れ)
 4) 見出しが変わったら、『書式が変わった』と知らせて、汎用の読み方に戻す(黙って読まない)
使い方: python ks_template_test.py"""
import os, sys, tempfile, shutil
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fitz, mc_core as C, ks_rows, gen_ks, gen_ks3

tmp = tempfile.mkdtemp(); os.environ["MC_WORK"] = os.path.join(tmp, "w")
try:
    # 1) 型どおり
    p = os.path.join(tmp, "k.pdf"); gen_ks3.make_kyo3(p)
    d = C.read_doc(p, "京セラ請求書"); rows = ks_rows.extract(d)
    assert len(rows) == len(gen_ks.KYO) and all("kno" in r for r in rows), "型で読めていない"
    assert any(n.startswith("OK:") for n in d.ks_notes), d.ks_notes
    assert ks_rows.read_check(d, rows)[0] == "ok"
    assert [r["kno"] for r in rows] == list(range(1, len(rows) + 1))
    assert rows[0]["name"].startswith("膜厚測定機") and rows[0]["qty"] == 1 and rows[0]["price"] == 199500 and rows[0]["amount"] == 199500, rows[0]
    # 2) 個単 H(100個あたり): 2件目の下段の、単価を100倍・個単を H にしても、同じ金額として読める
    import copy
    L2 = copy.deepcopy([L for L in d.lines if L.get("toks") and "y0" in L])
    lo = [L for L in L2 if L["toks"] and L["toks"][0][0] == "2" and len(L["toks"]) >= 9][0]
    tk = list(lo["toks"]); ia = max(i for i, t in enumerate(tk) if t[0] == "A"); tk[ia] = ("H",) + tuple(tk[ia][1:])
    tk[ia - 3:ia] = [("10,150,000.00000", tk[ia - 3][1], tk[ia - 1][2])]; lo["toks"] = tk   # 見本は、単価が『101,』『500.』『00000』の3つに分かれている
    rH, nH = ks_rows.kyocera_template(d, L2)
    assert rH and rH[1]["price"] == 10150000 and rH[1]["amount"] == 101500 and not rH[1]["problems"], (rH and rH[1], nH)
    # 3) 通し番号が欠ける(1ページ目の、3件目の下段を、白で消す)
    doc = fitz.open(p); pg = doc[0]
    y = 130 + 28 * 2 + 10
    pg.add_redact_annot(fitz.Rect(0, y - 8, 842, y + 3)); pg.apply_redactions(); p3 = os.path.join(tmp, "k3.pdf"); doc.save(p3); doc.close()
    d3 = C.read_doc(p3, "京セラ請求書"); r3 = ks_rows.extract(d3)
    assert any("型" in n and "合わない行" in n for n in d3.ks_notes), d3.ks_notes   # 下段が無い行 → 型に合わない、と知らせる
    # 4) 見出しが変わった(『合格数』を消す)
    doc = fitz.open(p); pg = doc[0]
    for r in pg.search_for("合格数"): pg.add_redact_annot(r)
    pg.apply_redactions(); p4 = os.path.join(tmp, "k4.pdf"); doc.save(p4); doc.close()
    d4 = C.read_doc(p4, "京セラ請求書"); r4 = ks_rows.extract(d4)
    assert any("見出し" in n and "合格数" in n for n in d4.ks_notes), d4.ks_notes
    assert r4 and not any("kno" in r for r in r4), "書式が変わったのに、型で読んだ"
    # 通し番号の欠け(型は合うが、1件 まるごと無い): 行を直接 渡して確かめる
    lines = [L for L in d.lines if L.get("toks") and "y0" in L]
    cut = [L for L in lines if not (130 + 28 * 4 - 9 < L["y0"] < 130 + 28 * 4 + 14)]
    r5, n5 = ks_rows.kyocera_template(d, cut)
    assert r5 and len(r5) == len(rows) - 1 and any("通し番号" in n and "5" in n for n in n5), (len(r5 or []), n5)
    # 通し: 警告が、画面に出る
    for r in ("自社請求書", "京セラ請求書"): os.makedirs(os.path.join(tmp, "A", r))
    gen_ks.make_ours(os.path.join(tmp, "A", "自社請求書", "請求書.pdf")); shutil.copy(p4, os.path.join(tmp, "A", "京セラ請求書", "検収明細.pdf"))
    out = C.run_vendor(os.path.join(tmp, "A"), mode="ks", workers=1)
    assert any("書式が変わった" in w for w in out["warnings"]), out["warnings"]
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print("ks_template_test OK")
