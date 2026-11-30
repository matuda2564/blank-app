# -*- coding: utf-8 -*-
"""本物の書類での『正解』との照らし合わせ(手元で回す。本物の書類と正解ファイルは、取引先の情報なので、リポジトリには置かない)。
使い方:
  python ks_golden_check.py <書類のフォルダ> <正解.json>            … 正解と比べる(違えば、終了コード1)
  python ks_golden_check.py <書類のフォルダ> <正解.json> --write    … いまの結果を、正解として書き出す
<書類のフォルダ> の中は、アプリと同じ: 発注リスト/ 自社請求書/ 京セラ請求書/ に、書類を入れる。"""
import os, sys, json, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
os.environ.setdefault("MC_WORK", tempfile.mkdtemp())
import mc_core as C


def snapshot(folder):
    out = C.run_vendor(folder, mode="ks", workers=1)
    snap = {"warnings": sorted(out["warnings"]), "pairs": []}
    for p in out["pairs"]:
        rs = p["results"]
        snap["pairs"].append({
            "roles": p["rl"], "left": p["q"].name if p["q"] else None, "right": p["o"].name if p["o"] else None,
            "left_rows": len(p["q"].rows) if p["q"] else 0, "right_rows": len(p["o"].rows) if p["o"] else 0,
            "left_total": sum(r.get("amount") or 0 for r in (p["q"].rows if p["q"] else [])), "right_total": sum(r.get("amount") or 0 for r in (p["o"].rows if p["o"] else [])),
            "count": {st: sum(1 for r in rs if r["status"] == st) for st in ("OK", "OK_IMG", "DIFF", "REVIEW")},
            "not_ok": sorted([r["status"], r["model"], r["msg"]] for r in rs if r["status"] != "OK")})
    snap["pairs"].sort(key=lambda x: (x["roles"], x["left"] or "", x["right"] or ""))
    return snap


if __name__ == "__main__":
    folder, gpath = sys.argv[1], sys.argv[2]
    now = snapshot(folder)
    if "--write" in sys.argv:
        json.dump(now, open(gpath, "w", encoding="utf-8"), ensure_ascii=False, indent=1); print("正解を書き出しました:", gpath); sys.exit(0)
    gold = json.load(open(gpath, encoding="utf-8"))
    if now == gold: print("GOLDEN OK(正解と同じ)"); sys.exit(0)
    print("GOLDEN NG(正解と違う)")
    if now["warnings"] != gold["warnings"]: print(" 警告:", now["warnings"], "←正解:", gold["warnings"])
    for a, b in zip(now["pairs"], gold["pairs"]):
        for k in a:
            if a[k] != b.get(k): print(" ", a["roles"], k, ":", str(a[k])[:300], "←正解:", str(b.get(k))[:300])
    if len(now["pairs"]) != len(gold["pairs"]): print(" 組の数:", len(now["pairs"]), "←正解:", len(gold["pairs"]))
    sys.exit(1)
