# -*- coding: utf-8 -*-
"""見積の依頼先の提案(irai.py)の試験。データは全部 作り物(会社名・型式は架空)"""
import os, sys, csv, tempfile, zipfile, shutil
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import irai as I

HIST = [
    ["受注No", "受注日", "得意先", "型番", "品名", "受注数", "ﾒｰｶｰ", "仕入先名", "仕入単価"],
    ["1001", "2026/11/20", "テスト工業", "AB1200-5LZ-01", "電磁弁", "2", "アルファ電機", "(株)北商事", "5000"],
    ["1002", "2026/10/02", "テスト工業", "AB1200-5LZ-01", "電磁弁", "1", "アルファ電機", "(株)北商事", "5100"],
    ["1003", "2025/01/15", "テスト工業", "AB1200-5LZ-01", "電磁弁", "1", "アルファ電機", "南産業株式会社", "4800"],
    ["1004", "2026/09/01", "サンプル製作所", "AB1200-6MZ-02", "電磁弁", "3", "アルファ電機", "南産業株式会社", ""],
    ["1005", "2026/08/11", "サンプル製作所", "XK-T10 2P 2.2KW", "電磁接触器", "1", "ベータ電工", "東テック", "12000"],
    ["1006", "2026/07/07", "サンプル製作所", "QQ-900", "センサ", "5", "アルファ電機", "西電材", "800"],
    ["1007", "2026/07/08", "サンプル製作所", "", "空行", "5", "", "", ""],
]
REQ = [
    ["No", "メーカー", "型式", "品名", "数量"],
    ["1", "アルファ電機", "AB1200-5LZ-01", "電磁弁", "2"],      # 同じ型式 → 北商事が先(回数・直近)
    ["2", "", "AB1200-7NZ-03", "電磁弁", "1"],                   # 似た型式(頭 AB1200)
    ["3", "ベータ電工", "XK-T10 2.2KW 2P", "電磁接触器", "1"],  # 書き方違いの同じ型式
    ["4", "アルファ電機", "ZZ-1", "部品", "1"],                  # 同じメーカー
    ["5", "ガンマ", "NEW-0001", "新品", "1"],                    # 履歴なし
]


def wcsv(path, rows, enc="cp932"):
    with open(path, "w", newline="", encoding=enc) as f: csv.writer(f).writerows(rows)


def main():
    td = tempfile.mkdtemp()
    try:
        h = os.path.join(td, "受注検索.csv"); wcsv(h, HIST)
        z = os.path.join(td, "受注検索.zip")
        with zipfile.ZipFile(z, "w") as zf: zf.write(h, "受注検索_2026.csv")
        q = os.path.join(td, "見積依頼.csv"); wcsv(q, REQ, "utf-8-sig")
        for src in (h, z):
            out = I.run([src], [q], today="2026-12-09")
            assert out["hist"]["rows"] == 6, out["hist"]
            it = out["files"][0]["items"]
            assert [x["label"] for x in it] == ["同じ型式", "似た型式", "同じ型式", "同じメーカー", "履歴なし"], [x["label"] for x in it]
            assert it[0]["cands"][0]["sup"] == "(株)北商事" and it[0]["cands"][0]["n"] == 2, it[0]["cands"]
            assert it[0]["cands"][1]["sup"] == "南産業株式会社", it[0]["cands"]
            assert it[0]["cands"][0]["last_cost"] == 5000, it[0]["cands"][0]
            assert {c["sup"] for c in it[1]["cands"]} == {"(株)北商事", "南産業株式会社"}, it[1]["cands"]
            assert it[1]["maker_guess"] == "アルファ電機", it[1]
            assert it[2]["cands"][0]["sup"] == "東テック", it[2]
            assert {c["sup"] for c in it[3]["cands"]} >= {"西電材"}, it[3]
            assert it[4]["cands"] == [], it[4]
        out = I.run([h, z], [q], today="2026-12-09")      # 同じ記録を2回入れても、二重に数えない
        assert out["hist"]["rows"] == 6, out["hist"]
        print("irai_test OK")
    finally: shutil.rmtree(td, ignore_errors=True)


if __name__ == "__main__": main()
