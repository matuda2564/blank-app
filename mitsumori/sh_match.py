# -*- coding: utf-8 -*-
"""仕入リスト ⇔ 仕入先の請求書(月に1回)。
目的: ①仕入れがあるのに、請求書が手元に無い仕入先を、見つける ②請求書の金額と、仕入リストの合計が、ずれている仕入先を、見つける。

・仕入リスト(販売管理から出した Excel / CSV。1行 = 1仕入)を、『支払先』ごとに合計する(税抜・消費税・税込)。
・請求書は、ファイル名から読む: 『20261031(株)日伝¥1,101,474.pdf』= 日付・仕入先・請求金額(税込)。
  請求書の多くは、紙をスキャンした画像なので、中身は機械で読まない(読み違えた金額で『違い』を出さないため)。文字入りのPDFだけ、中身に、同じ金額があるかを確かめる。
・仕入先の名前は、書き方がゆれる(半角カナ / (株) / 『・』 / 略称 / 打ち間違い)。そろえてから、含まれるか・近いかで、組にする。
・同じ仕入先の請求書が、何枚もあれば、足す。"""
import os, re, csv, io, unicodedata, difflib, zipfile

LIST_EXT = (".xlsx", ".xlsm", ".csv")
COLS = {   # 役割 → 見出しの候補(前にあるものほど、優先)
    "pay": ("支払先",), "sup": ("仕入先",), "net": ("仕入金額",), "tax": ("消費税",), "gross": ("税込仕入金額",),
    "date": ("計上日", "検収日"), "model": ("型番",), "name": ("品名",), "qty": ("仕入数",), "price": ("仕入単価",), "chk": ("納品書確認",), "no": ("仕入№", "仕入No", "仕入NO"),
}


def nf(s):
    return unicodedata.normalize("NFKC", str(s or ""))


def key(s):
    """仕入先の名前を、比べるための形にそろえる"""
    t = nf(s).lower()
    t = re.sub(r"株式会社|有限会社|合同会社|\(株\)|\(有\)|\(同\)", "", t)
    t = re.sub(r"[\s・･\-‐ー－―_.,、。()\[\]「」/]", "", t)
    t = re.sub(r"^株|株$", "", t)
    return "".join(chr(ord(c) + 0x60) if "ぁ" <= c <= "ゖ" else c for c in t)   # ひらがな → カタカナ


def fnum(v):
    if v is None or v == "": return 0.0
    if isinstance(v, (int, float)): return float(v)
    t = nf(v).replace(",", "").replace("円", "").replace("¥", "").strip()
    try: return float(t)
    except ValueError: return 0.0


def _grid(path):
    """仕入リストを、行の一覧にする。Excel は、空の行が100万行つづく形でも、止まらないように、空行が続いたら終える"""
    if path.lower().endswith(".csv"):
        raw = open(path, "rb").read()
        for enc in ("utf-8-sig", "cp932"):
            try: txt = raw.decode(enc); break
            except UnicodeDecodeError: txt = None
        if txt is None: txt = raw.decode("cp932", "replace")
        return [r for r in csv.reader(io.StringIO(txt))]
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    ws = wb.worksheets[0]; out = []; empty = 0
    for r in ws.iter_rows(values_only=True):
        if r is None or all(c is None or c == "" for c in r):
            empty += 1
            if empty > 200: break
            continue
        empty = 0; out.append(list(r))
        if len(out) > 200000: break
    return out


def read_list(path):
    """→ (行の一覧, 知らせ)。行 = {pay, sup, net, tax, gross, date, model, name, qty, price, chk}"""
    g = _grid(path); notes = []
    hi = ix = None
    for i, r in enumerate(g[:30]):
        cells = [nf(c).strip() for c in r]
        got = {}
        for role, ws in COLS.items():
            for w in ws:
                js = [j for j, c in enumerate(cells) if c == w]
                if js: got[role] = js[0]; break
        if ("pay" in got or "sup" in got) and ("gross" in got or "net" in got): hi, ix = i, got; break
    if hi is None:
        return [], ["仕入リストの見出し(支払先 または 仕入先 と、仕入金額 または 税込仕入金額)が、見つかりませんでした。販売管理から出した、仕入の一覧(Excel・CSV)を入れてください"]
    if "pay" not in ix: notes.append("『支払先』の列が無いので、『仕入先』でまとめました")
    if "gross" not in ix: notes.append("『税込仕入金額』の列が無いので、仕入金額+消費税 で計算しました")
    rows = []
    for r in g[hi + 1:]:
        def c(k): return r[ix[k]] if k in ix and ix[k] < len(r) else None
        pay = nf(c("pay") if "pay" in ix else c("sup")).strip()
        if not pay: continue
        net, tax = fnum(c("net")), fnum(c("tax"))
        gross = fnum(c("gross")) if "gross" in ix else net + tax
        rows.append({"pay": pay, "sup": nf(c("sup")).strip(), "net": net, "tax": tax, "gross": gross, "date": nf(c("date"))[:10], "model": nf(c("model")).strip(),
                     "name": nf(c("name")).strip(), "qty": fnum(c("qty")), "price": fnum(c("price")), "chk": nf(c("chk")).strip()})
    return rows, notes


FN_RE = re.compile(r"^(?P<date>\d{8})?(?P<name>.*?)[¥￥\\](?P<amt>[\d,，]+)")


def parse_invoice_name(fn):
    """『20261031(株)日伝¥1,101,474.pdf』→ (日付, 仕入先, 金額)。金額が読めなければ None"""
    base = nf(os.path.splitext(os.path.basename(fn))[0])
    m = FN_RE.match(base)
    if not m: return None
    amt = re.sub(r"\D", "", m.group("amt"))
    if not amt: return None
    return (m.group("date") or ""), m.group("name").strip(), int(amt)


def pdf_has_amount(path, amt):
    """文字入りのPDFなら、中身に、その金額があるか。→ True / False / None(画像なので、分からない)"""
    if not path.lower().endswith(".pdf"): return None
    try:
        import fitz
        doc = fitz.open(path); txt = "".join(p.get_text() for p in doc)
    except Exception:
        return None
    t = re.sub(r"[,\s，]", "", nf(txt))
    if len(t) < 30: return None
    return str(amt) in t


def match_name(inv_key, pays):
    """請求書の名前 → 仕入リストの支払先。(支払先, 確かさ 'sure'|'near') または (None, None)"""
    if not inv_key: return None, None
    best, bs = None, 0.0
    for p, k in pays.items():
        if not k: continue
        if k == inv_key: return p, "sure"
        sc = 0.95 if (len(min(k, inv_key, key=len)) >= 2 and (k in inv_key or inv_key in k)) else difflib.SequenceMatcher(None, k, inv_key).ratio()
        if sc > bs: best, bs = p, sc
    if bs >= 0.95: return best, "sure"
    if bs >= 0.8: return best, "near"
    return None, None


def expand_zip(path, outdir):
    """zip の中の、請求書(PDF・画像)を、同じフォルダに出す。出した数を返す"""
    n = 0; total = 0
    with zipfile.ZipFile(path) as z:
        for i in z.infolist():
            if i.is_dir(): continue
            try: name = i.filename.encode("cp437").decode("cp932")
            except Exception: name = i.filename
            base = os.path.basename(name.replace("\\", "/"))
            base = re.sub(r'[<>:"|?*\x00-\x1f]', "_", base).strip(" .")
            if not base or os.path.splitext(base)[1].lower() not in (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp", ".jfif"): continue
            total += i.file_size
            if n >= 2000 or total > 1024 * 1024 * 1024: break   # 入れすぎの歯止め
            p = os.path.join(outdir, base); k = 1
            while os.path.exists(p):
                b, e = os.path.splitext(base); p = os.path.join(outdir, f"{b}({k}){e}"); k += 1
            with z.open(i) as src, open(p, "wb") as dst: dst.write(src.read())
            n += 1
    return n


def default_reader(path):
    """請求書を1枚 読んで、行の文字を返す(文字入りのPDFは そのまま・スキャンは2種類の読み取り)"""
    import mc_core as C
    d = C.read_doc(path, "請求書")
    return [l["text"] for l in d.lines], [l["text"] for l in d.lines2]


def run(vdir, name=None, progress=None, cancel=None, roles=("仕入リスト", "請求書"), reader=default_reader):
    out = {"vendor": name or os.path.basename(vdir), "pairs": [], "warnings": [], "seconds": 0}
    ld, idr = os.path.join(vdir, roles[0]), os.path.join(vdir, roles[1])
    lists = [os.path.join(ld, f) for f in sorted(os.listdir(ld))] if os.path.isdir(ld) else []
    invs = [os.path.join(idr, f) for f in sorted(os.listdir(idr))] if os.path.isdir(idr) else []
    rows = []
    for p in lists:
        if not p.lower().endswith(LIST_EXT):
            out["warnings"].append(f"「{os.path.basename(p)}」は、仕入リストとして読めません(Excel か CSV を入れてください)"); continue
        try:
            r, notes = read_list(p)
        except Exception as e:
            out["warnings"].append(f"「{os.path.basename(p)}」を読めませんでした: {type(e).__name__}"); continue
        rows += r
        for n in notes: out["warnings"].append(f"「{os.path.basename(p)}」: {n}")
    if not lists: out["warnings"].append("仕入リストが、入っていません")
    if not invs: out["warnings"].append("請求書が、1枚も入っていません(全部の仕入先が『請求書なし』になります)")
    # 支払先ごとに合計
    sup = {}
    for r in rows:
        s = sup.setdefault(r["pay"], {"pay": r["pay"], "n": 0, "net": 0.0, "tax": 0.0, "gross": 0.0, "rows": [], "inv": [], "unchecked": 0})
        s["n"] += 1; s["net"] += r["net"]; s["tax"] += r["tax"]; s["gross"] += r["gross"]
        if "未" in r["chk"]: s["unchecked"] += 1
        s["rows"].append({"d": r["date"][5:] if len(r["date"]) >= 10 else r["date"], "m": r["model"][:30], "n": r["name"][:30], "q": r["qty"], "p": r["price"], "net": r["net"], "g": r["gross"], "c": r["chk"]})
    pays = {p: key(p) for p in sup}
    # 請求書
    orphan, unread = [], []
    for k, p in enumerate(invs):
        if cancel and cancel(): break
        if progress: progress(len(lists) + k + 1, len(lists) + len(invs))
        fn = os.path.basename(p)
        got = parse_invoice_name(fn)
        if not got:
            unread.append(fn); continue
        date, nm, amt = got
        chk = pdf_has_amount(p, amt)
        tgt, sure = match_name(key(nm), pays)
        item = {"file": fn, "date": date, "name": nm, "amt": amt, "intext": chk, "near": sure == "near"}
        if tgt: sup[tgt]["inv"].append(item)
        else: orphan.append(item)
    res = []
    for s in sup.values():
        s["net"], s["tax"], s["gross"] = round(s["net"]), round(s["tax"]), round(s["gross"])
        inv_total = sum(i["amt"] for i in s["inv"])
        r = {"pay": s["pay"], "n": s["n"], "net": s["net"], "tax": s["tax"], "gross": s["gross"], "inv": s["inv"], "inv_total": inv_total, "rows": s["rows"], "unchecked": s["unchecked"], "hints": []}
        if not s["inv"]:
            r["status"] = "NOINV"; r["diff"] = None
        else:
            d = inv_total - s["gross"]; r["diff"] = d
            if abs(d) <= 1:
                r["status"] = "OK"
                if d: r["hints"].append("1円の差(消費税の端数)")
            else:
                r["status"] = "DIFF"; r["hints"] = hints(s, inv_total)
                if reader and not (cancel and cancel()):   # 金額が違う仕入先だけ、請求書の中身(明細)まで読んで、何がずれているかを出す
                    try:
                        L1, L2 = [], []
                        for i in s["inv"]:
                            l1, l2 = reader(os.path.join(idr, i["file"])); L1 += l1; L2 += l2
                        dt = detail(s["rows"], L1, L2, inv_total)
                        near = lambda v: abs(v - d) <= max(5, len(s["rows"]) // 5) or abs(round(v * 1.1) - d) <= max(5, len(s["rows"]) // 5)
                        if not dt["read"]: dt["verdict"] = "unread"
                        elif (dt["only_list"] or dt["only_inv"]) and near(dt["d_net"]): dt["verdict"] = "full"
                        elif dt["only_inv"] and near(dt["s_inv"]): dt["verdict"] = "inv"
                        elif dt["only_list"] and near(-dt["s_list"]): dt["verdict"] = "list"
                        elif dt["only_list"] or dt["only_inv"]: dt["verdict"] = "part"
                        else: dt["verdict"] = "none"
                        r["detail"] = dt
                        if dt["verdict"] in ("full", "inv", "list"): r["hints"] = [h for h in r["hints"] if not h.startswith("税抜が同じなら")]   # 行で説明がついたら、当て推量の手がかりは出さない
                    except Exception as e:
                        out["warnings"].append(f"「{s['pay']}」の請求書の中身を、読めませんでした({type(e).__name__})。合計だけ、比べています")
            if any(i["near"] for i in s["inv"]): r["hints"].append("請求書のファイル名と、仕入先の名前が、少し違います(同じ会社か、目で確かめてください)")
            if any(i["intext"] is False for i in s["inv"]): r["hints"].append("ファイル名の金額が、請求書の中に見つかりません(ファイル名の打ち間違いかもしれません)")
        res.append(r)
    order = {"DIFF": 0, "NOINV": 1, "OK": 2}
    res.sort(key=lambda r: (order[r["status"]], -abs(r["gross"])))
    tl = sum(r["gross"] for r in res)
    out["sh"] = {"rows": res, "orphan": orphan, "unread": unread, "n_list": len(rows), "n_inv": len(invs), "list_total": tl, "list_net": sum(r["net"] for r in res),
                 "count": {k: sum(1 for r in res if r["status"] == k) for k in ("OK", "DIFF", "NOINV")}}
    for it in orphan: pass
    return out


def hints(s, inv_total):
    """金額が合わない理由の、手がかり(断定しない)"""
    h = []; d = inv_total - s["gross"]
    if abs(inv_total - s["net"]) <= 1: h.append("請求書の金額が、仕入リストの『税抜』と同じです(請求書が税抜か、ファイル名が税抜の金額かもしれません)")
    if d < 0:   # 仕入リストのほうが多い → 請求書が無い仕入がある / 値引き
        one = [r for r in s["rows"] if abs(r["g"] - (-d)) <= 1]
        if one: h.append("差と同じ金額の仕入があります(この分の請求書が、まだ無い可能性): " + " / ".join(f"{r['d']} {r['m'] or r['n']} 税込{r['g']:,.0f}円" + ("(納品書 未確認)" if "未" in r["c"] else "") for r in one[:3]))
        rate = -d / s["gross"] if s["gross"] else 0
        for pct in (1, 2, 3, 5, 10):
            if abs(rate - pct / 100) < 0.0006: h.append(f"差が、ちょうど {pct}% です(請求書に、値引き {pct}% が入っている可能性)")
    else:       # 請求書のほうが多い → 仕入リストに入っていない明細がある / 取消の入れすぎ
        neg = [r for r in s["rows"] if r["g"] < 0 and abs(-r["g"] - d) <= 1]
        if neg: h.append("差と同じ金額の、マイナス(取消)の仕入があります(取消を、入れすぎている可能性): " + " / ".join(f"{r['d']} {r['m'] or r['n']} 税込{r['g']:,.0f}円" for r in neg[:3]))
        h.append("請求書のほうが多い: 仕入リストに入っていない明細(入荷の処理もれ)が、ある可能性")
    if abs((inv_total - s["net"]) - s["tax"]) > 1 and abs(d) > 1 and s["net"]:
        t = inv_total - s["net"]
        if 0 < t < s["tax"] and not any("値引き" in x or "請求書が、まだ無い" in x for x in h): h.append(f"税抜が同じなら、消費税の計算が違う可能性(仕入リストの消費税 {s['tax']:,.0f}円 / 請求書から逆算 {t:,.0f}円)")
    return h


# ---------- 請求書の中身(明細)まで読んで、「何がずれているか」を出す ----------
_ID_RE = re.compile(r"\d{2,4}[-‐－]\d{4,}(?:[-‐－]\d+)*|\d{4}[/.]\s?\d{1,2}[/.]\s?\d{1,2}|0\d{9,10}|[TＴ]\d{13}|\d{8,}")   # 注文番号・日付・電話・登録番号・伝票番号は、金額ではない
_NUM_RE = re.compile(r"(?<![\d.,])-?\d{1,3}(?:[,，.]\s?\d{3})+(?:\.\s?\d{1,2})?(?![\d])|(?<![\d.,])-?\d+(?:\.\s?\d{1,2})?(?![\d])")
_TOTAL_WORDS = ("合計", "総計", "小計", "区分計", "消費税", "消费税", "税額", "税额", "対象", "对象", "請求額", "求额", "残高", "入金", "繰越", "越金", "税抜", "税拔", "税込")


def line_nums(text):
    """1行の文字から、数を拾う(『5, 600』『2, 800. 00』のような、読み取りで空いたすき間も、つなぐ)"""
    t = _ID_RE.sub(" ", nf(text))
    out = []
    for m in _NUM_RE.finditer(t):
        s = m.group(0).replace(" ", "").replace("，", ",")
        dec = ""
        m2 = re.search(r"\.(\d{1,2})$", s)
        if m2 and not re.search(r"[.,]\d{3}$", s): dec = m2.group(1); s = s[:m2.start()]
        try: v = float(s.replace(",", "").replace(".", "") + ("." + dec if dec else ""))
        except ValueError: continue
        out.append(v)
    return out


def line_amount(nums):
    """明細の行らしければ、その行の金額を返す(数量×単価=金額 が成り立つ / 同じ金額が2回 出る=1式)。そうでなければ None"""
    ints = [n for n in nums if n == int(n)]
    for a in sorted(set(ints), key=lambda x: -abs(x)):
        if abs(a) < 10: continue
        for i, q in enumerate(nums):
            for j, p in enumerate(nums):
                if i != j and q and p and abs(q * p - a) < 0.51 and not (q == 1 and p == a and nums.count(a) < 2) and not (p == 1 and q == a and nums.count(a) < 2): return a
    for a in sorted(set(ints), key=lambda x: -abs(x)):
        if abs(a) >= 10 and nums.count(a) >= 2: return a
    return None


def line_amount_unit(text, nums):
    """『1 式 99000 10%』のように、数量と単位のあとに金額が1つだけある行"""
    if not re.search(r"\d\s*(式|個|本|台|枚|箱|セット|SET|set|ヶ|ケ|缶|巻|袋|組|m|M|kg|KG)(?![A-Za-z])", nf(text)): return None
    big = [n for n in nums if n == int(n) and abs(n) >= 100]
    return big[0] if len(set(big)) == 1 else None


def detail(rows, lines, lines2=(), inv_total=None):
    """仕入リストの行(税抜の金額)と、請求書の行を、金額で突き合わせる。書式に頼らない(どの会社の請求書でも同じやり方)。
    返すもの: only_list=仕入リストにあるが請求書に見当たらない行 / only_inv=請求書にあるが仕入リストに無い行 / explained=その差し引きで、合計の差の説明がつくか"""
    L = [{"t": t, "n": line_nums(t)} for t in lines if not re.search(r"TEL|FAX|ＴＥＬ|ＦＡＸ|〒|登録番号|登绿番号", t)]
    for x in L:
        x["used"] = False
        x["a"] = None if (inv_total and inv_total in x["n"]) else line_amount(x["n"])   # 請求額そのものが載っている行は、合計の行
        if x["a"] is None and not (inv_total and inv_total in x["n"]): x["a"] = line_amount_unit(x["t"], x["n"])
    n2 = [set(line_nums(t)) for t in lines2]
    rs = [dict(r, _hit=False) for r in rows]
    # 仕入リストの中で、プラスとマイナスが打ち消し合う行(取消と、その元)は、先に外す
    for r in rs:
        if r["net"] < 0 and not r["_hit"]:
            for o in rs:
                if not o["_hit"] and o is not r and o["net"] == -r["net"] and not any(x["a"] == o["net"] or o["net"] in x["n"] for x in L):
                    r["_hit"] = o["_hit"] = True; break
    for fld, want_amount in (("net", True), ("net", False), ("g", True), ("g", False)):   # 税抜で、行の金額として合うもの → 行のどこかに、その数があるもの → 税込でも同じ順に
        for r in rs:
            if r["_hit"] or not r["net"]: continue
            for x in L:
                if x["used"]: continue
                if (x["a"] == r[fld]) if want_amount else (r[fld] in x["n"]):
                    x["used"] = r["_hit"] = True; break
    weak = []
    for r in rs:   # 1つ目の読み取りで見つからなくても、2つ目の読み取りに、その金額があれば、「無い」とは言わない
        if not r["_hit"] and r["net"] and any(r["net"] in s or r["g"] in s for s in n2): r["_hit"] = True; weak.append(r)
    only_list = [r for r in rs if not r["_hit"] and r["net"]]
    skip = set()
    if inv_total: skip = {inv_total, round(inv_total / 1.1), inv_total - round(inv_total / 1.1)}
    only_inv = [{"t": x["t"][:90], "a": x["a"]} for x in L if not x["used"] and x["a"] is not None and x["a"] not in skip and not any(w in nf(x["t"]) for w in _TOTAL_WORDS)]
    d_net = sum(i["a"] for i in only_inv) - sum(r["net"] for r in only_list)
    n_detail = sum(1 for x in L if x["a"] is not None)
    return {"only_list": [{k: r[k] for k in ("d", "m", "n", "q", "p", "net", "g", "c")} for r in only_list], "only_inv": only_inv, "n_weak": len(weak), "d_net": d_net, "s_inv": sum(i["a"] for i in only_inv), "s_list": sum(r["net"] for r in only_list),
            "n_inv_lines": n_detail, "n_matched": sum(1 for x in L if x["used"]), "read": bool(L)}
