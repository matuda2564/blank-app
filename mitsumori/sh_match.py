# -*- coding: utf-8 -*-
"""仕入リスト ⇔ 仕入先の請求書(月に1回)。
目的: ①仕入れがあるのに、請求書が手元に無い仕入先を、見つける ②請求書の金額と、仕入リストの合計が、ずれている仕入先を、見つける。

・仕入リスト(販売管理から出した Excel / CSV。1行 = 1仕入)を、『支払先』ごとに合計する(税抜・消費税・税込)。
・請求書は、ファイル名から読む: 『20261031(株)日伝¥1,101,474.pdf』= 日付・仕入先・請求金額(税込)。
  請求書の多くは、紙をスキャンした画像なので、中身は機械で読まない(読み違えた金額で『違い』を出さないため)。文字入りのPDFだけ、中身に、同じ金額があるかを確かめる。
・仕入先の名前は、書き方がゆれる(半角カナ / (株) / 『・』 / 略称 / 打ち間違い)。そろえてから、含まれるか・近いかで、組にする。
・同じ仕入先の請求書が、何枚もあれば、足す。"""
import os, re, csv, io, json, time, unicodedata, difflib, zipfile

LIST_EXT = (".xlsx", ".xlsm", ".csv")
LIST_DOC_EXT = (".pdf", ".png", ".jpg", ".jpeg", ".jfif", ".webp", ".tif", ".tiff", ".bmp")   # 仕入リストを、PDF・画像で入れたとき: 読み取って(文字 or OCR)、表にしてから、同じ手順へ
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
    t = nf(v).replace(",", "").replace("円", "").replace("¥", "").replace("\\", "").replace("△", "-").replace("▲", "-").replace(" ", "").strip()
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
    try: wb.close()      # 閉じないと、Windows ではファイルをつかんだままになる
    except Exception: pass
    return out


_OCR_FIX = str.maketrans("额税费拟仓库单数记检纳确认货", "額税費払倉庫単数記検納確認貨")
_HEAD_WORDS = [w for ws in COLS.values() for w in ws]


def _head_word(tok):
    """見出しの文字か。スキャンの読み取りで、字が少し違っていても、近ければ、正しい見出しに直す"""
    t = nf(tok).translate(_OCR_FIX).strip()
    if t in _HEAD_WORDS: return t
    if len(t) < 2: return None
    best = max(_HEAD_WORDS, key=lambda w: difflib.SequenceMatcher(None, t, nf(w)).ratio())
    return best if difflib.SequenceMatcher(None, t, nf(best)).ratio() >= 0.75 else None


def _is_num_tok(t):
    return bool(re.fullmatch(r"[-\\¥￥△▲]?[\d,，.]+[%円]?", nf(t).strip()))


GRID_MODES = ("zone", "edge", "mid")   # 列の決め方: 見出しの左端から次の見出しまで / 数は右端・文字は左端が近い列 / 見出しの中心どうしの中間で区切る


def grid_from_lines(lines, mode="zone"):
    """PDF・画像から読んだ行(文字と位置)を、表(行×列)にする。
    見出しの行(支払先・仕入金額 など)を見つけ、見出しの位置を、列の位置とする。数は右端・文字は左端が、いちばん近い列に入れる。
    ページが変わって、見出しがもう一度 出たら、そのページの位置で、取り直す"""
    out, cols = [], None
    for L in lines:
        toks = L.get("toks") or []
        if not toks: continue
        heads = [(_head_word(t[0]), t) for t in toks]
        nh = sum(1 for h, _ in heads if h)
        if nh >= 3 and nh >= len(toks) * 0.4:   # 見出しの行
            cols = [(h or nf(t[0]).strip(), float(t[1]), float(t[2])) for h, t in heads]
            if not out or out[0] != [c[0] for c in cols]:
                if not out: out.append([c[0] for c in cols])
            continue
        if cols is None: continue
        sp = []   # 数どうしが、すき間なく くっついた文字(『233,920-1,403,520』)は、マイナスの手前で分ける(位置は、文字数で按分)
        for t in toks:
            parts = re.split(r"(?<=\d)(?=-\d)", t[0]) if re.fullmatch(r"-?[\d,.]+(?:-[\d,.]+)+", nf(t[0]).strip()) and not re.fullmatch(r"\d{2,4}-\d{1,2}(-\d{1,2})?", nf(t[0]).strip()) else [t[0]]
            if len(parts) == 1: sp.append(t); continue
            x, w = float(t[1]), (float(t[2]) - float(t[1])) / max(1, len(t[0]))
            for q in parts: sp.append((q, x, x + w * len(q))); x += w * len(q)
        toks = sp
        row = [""] * len(cols)
        n = len(cols); mids = [(cols[k][1] + cols[k][2]) / 2 for k in range(n)]
        for t in toks:
            txt, x0, x1 = t[0], float(t[1]), float(t[2]); xc = (x0 + x1) / 2
            if mode == "zone":
                j = max([k for k in range(n) if cols[k][1] <= xc + 0.5] or [0])
            elif mode == "mid":
                j = next((k for k in range(n - 1) if xc < (mids[k] + mids[k + 1]) / 2), n - 1)
            elif _is_num_tok(txt): j = min(range(n), key=lambda k: abs(cols[k][2] - x1))
            else:
                ov = [min(x1, c[2]) - max(x0, c[1]) for c in cols]
                j = max(range(n), key=lambda k: ov[k]) if max(ov) > 0 else min(range(n), key=lambda k: abs(cols[k][1] - x0))
            if j < len(out[0]): row[j] = (row[j] + " " + txt).strip() if not _is_num_tok(txt) or not row[j] else row[j] + txt   # 『5,』『600』と分かれた数は、つなぐ
        out.append(row)
    return out


def read_list(path, reader=None):
    """PDF・画像のときは、列の決め方を3通り試し、行ごとの検算(税抜+消費税=税込)が、いちばん多く通る読み方を採る"""
    if not path.lower().endswith(LIST_DOC_EXT): return _read_list(path, None)
    l1, _ = (reader or default_reader)(path); l1 = _as_lines(l1)
    best = None
    for m in GRID_MODES:
        rows, notes = _read_list(path, grid_from_lines(l1, m))
        ok = sum(1 for r in rows if r["gross"] and abs(r["net"] + r["tax"] - r["gross"]) <= 1)
        if best is None or (ok, len(rows)) > best[0]: best = ((ok, len(rows)), rows, notes)
        if rows and ok == len(rows): break
    return best[1], best[2]


def _read_list(path, g_doc):
    """→ (行の一覧, 知らせ)。行 = {pay, sup, net, tax, gross, date, model, name, qty, price, chk}。
    Excel・CSV は、そのまま表として読む。PDF・画像は、読み取って(文字 or OCR)、表にしてから、同じ手順で読む(=どの形で入れても、データ化 → 検算 → 照合)"""
    notes = []; from_doc = g_doc is not None
    g = g_doc if from_doc else _grid(path)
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
        return [], ["仕入リストの見出し(支払先 または 仕入先 と、仕入金額 または 税込仕入金額)が、見つかりませんでした。販売管理から出した、仕入の一覧(Excel・CSV・PDF)を入れてください" + ("(PDF・画像の文字を、読み取れなかった可能性があります。Excel か CSV で出せるなら、そちらが確実です)" if from_doc else "")]
    if "pay" not in ix: notes.append("『支払先』の列が無いので、『仕入先』でまとめました")
    if "gross" not in ix: notes.append("『税込仕入金額』の列が無いので、仕入金額+消費税 で計算しました")
    rows = []
    for r in g[hi + 1:]:
        def c(k): return r[ix[k]] if k in ix and ix[k] < len(r) else None
        pay = nf(c("pay") if "pay" in ix else c("sup")).strip()
        if not pay or re.fullmatch(r"(総|小)?合?計|頁計|ページ計", pay): continue
        net, tax = fnum(c("net")), fnum(c("tax"))
        gross = fnum(c("gross")) if "gross" in ix else net + tax
        rows.append({"pay": pay, "sup": nf(c("sup")).strip(), "net": net, "tax": tax, "gross": gross, "date": nf(c("date"))[:10], "model": nf(c("model")).strip(),
                     "name": nf(c("name")).strip(), "qty": fnum(c("qty")), "price": fnum(c("price")), "chk": nf(c("chk")).strip()})
    if from_doc:   # 検算: 1行ごとに、税抜 + 消費税 = 税込 が成り立つか(読みもれ・列のずれ・読み違いは、ここで分かる)
        if all(k in ix for k in ("net", "tax", "gross")):
            bad = [r for r in rows if abs(r["net"] + r["tax"] - r["gross"]) > 1]
            if bad: notes.append(f"⚠ PDFから {len(rows)}行 読みましたが、{len(bad)}行は、検算(税抜+消費税=税込)が合いません。読み違い・列のずれの可能性があります。この行を、目で確かめてください: " + " / ".join(f"{r['pay']} 税抜{r['net']:,.0f} 税{r['tax']:,.0f} 税込{r['gross']:,.0f}" for r in bad[:8]) + (" ほか" if len(bad) > 8 else ""))
            else: notes.append(f"✅ PDFから {len(rows)}行 読み、全部の行で、検算(税抜+消費税=税込)が合いました")
        else: notes.append(f"⚠ PDFから {len(rows)}行 読みました。『仕入金額・消費税・税込仕入金額』の3つの列がそろっていないので、行ごとの検算は、できていません(Excel か CSV で出せるなら、そちらが確実です)")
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
    """請求書を1枚 読んで、行(文字と位置)を返す(文字入りのPDF・Excel・CSVは そのまま / スキャンは2種類の読み取り)"""
    import mc_core as C
    d = C.read_doc(path, "請求書")
    return d.lines, d.lines2


def _as_lines(x):
    return [({"text": l} if isinstance(l, str) else l) for l in (x or [])]


def _stem_name(fn):
    """金額の無いファイル名から、会社名だけを取り出す(先頭の日付・末尾のかっこ書きは外す)"""
    b = nf(os.path.splitext(fn)[0])
    b = re.sub(r"^\d{6,8}[_\-\s]*", "", b); b = re.sub(r"[((][^))]*[))]\s*$", "", b)
    return b.strip(" _-")


def _sha(path):
    import hashlib
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()


def list_month(rows):
    """仕入リストの月(計上日のいちばん多い年月)。例 '2026-10'。分からなければ ''"""
    c = {}
    for r in rows:
        m = re.match(r"(\d{4})[-/.](\d{1,2})[-/.]\d{1,2}", nf(r.get("date", "")))   # 年月日がそろった日付だけ(途中で切れた日付から、月を決めない)
        if m: k = f"{m.group(1)}-{int(m.group(2)):02d}"; c[k] = c.get(k, 0) + 1
    return max(c, key=c.get) if c else ""


def inv_month_ok(fn, month):
    """請求書のファイル名の日付が、仕入リストの月のものか。日付が無い・月が分からないときは、使う(True)。
    『20260930MK電装￥26,125(10月).pdf』のように、名前に『10月』と書いてあれば、その月の分として使う"""
    if not month: return True
    m = re.match(r"(\d{4})(\d{2})\d{2}", nf(fn))
    if not m: return True
    if f"{m.group(1)}-{m.group(2)}" == month: return True
    return bool(re.search(r"(?<!\d)0?%d月" % int(month[5:]), nf(fn)))


def run(vdir, name=None, progress=None, cancel=None, roles=("仕入リスト", "請求書"), reader=default_reader, all_months=False, keep=False):
    """流れ: ①仕入リストをデータ化 → ②請求書を1枚ずつデータ化(文字 or OCR)し、合計の検算をする → ③仕入先ごとに、合計と、行を、照合する"""
    out = {"vendor": name or os.path.basename(vdir), "pairs": [], "warnings": [], "seconds": 0}
    ld, idr = os.path.join(vdir, roles[0]), os.path.join(vdir, roles[1])
    lists = [os.path.join(ld, f) for f in sorted(os.listdir(ld))] if os.path.isdir(ld) else []
    invs = [os.path.join(idr, f) for f in sorted(os.listdir(idr))] if os.path.isdir(idr) else []
    rows = []
    for p in lists:
        if not p.lower().endswith(LIST_EXT + LIST_DOC_EXT):
            out["warnings"].append(f"「{os.path.basename(p)}」は、仕入リストとして読めません(Excel・CSV・PDF を入れてください)"); continue
        try:
            r, notes = read_list(p, reader if reader is not None else default_reader)
        except Exception as e:
            out["warnings"].append(f"「{os.path.basename(p)}」を読めませんでした: {type(e).__name__}"); continue
        rows += r
        for n in notes: out["warnings"].append(f"「{os.path.basename(p)}」: {n}")
    if not lists: out["warnings"].append("仕入リストが、入っていません")
    if not invs: out["warnings"].append("請求書が、1枚も入っていません(全部の仕入先が『請求書なし』になります)")
    sup = {}
    for r in rows:
        s = sup.setdefault(r["pay"], {"pay": r["pay"], "n": 0, "net": 0.0, "tax": 0.0, "gross": 0.0, "rows": [], "inv": [], "unchecked": 0})
        s["n"] += 1; s["net"] += r["net"]; s["tax"] += r["tax"]; s["gross"] += r["gross"]
        if "未" in r["chk"]: s["unchecked"] += 1
        s["rows"].append({"d": r["date"][5:] if len(r["date"]) >= 10 else r["date"], "m": r["model"][:30], "n": r["name"][:30], "q": r["qty"], "p": r["price"], "net": r["net"], "g": r["gross"], "c": r["chk"]})
    pays = {p: key(p) for p in sup}
    # フォルダごと入れたとき: ほかの月の日付の請求書は、使わない(何を外したかは、必ず見せる)
    month = list_month(rows); other_month = []
    if not all_months and rows:
        other_month = [os.path.basename(p) for p in invs if not inv_month_ok(os.path.basename(p), month)]
        invs = [p for p in invs if inv_month_ok(os.path.basename(p), month)]
    # ② 請求書を、1枚ずつ、データ化する。keep=True のときは、読み取りの結果を覚えておき、同じファイルは読み直さない(後から届いた請求書だけ読む)
    read = {}; cdir = os.path.join(vdir, "_cache"); sha = {}
    if keep and reader is default_reader:
        os.makedirs(cdir, exist_ok=True)
        for p in invs:
            try:
                sha[p] = _sha(p); cp = os.path.join(cdir, sha[p] + ".json")
                if os.path.exists(cp):
                    with open(cp, encoding="utf-8") as f: j = json.load(f)
                    read[p] = (j["l1"], j["l2"])
            except Exception: pass
    todo = [p for p in invs if p not in read]
    n_cached = len(invs) - len(todo)
    if reader is default_reader and todo:   # 並列に読む(スキャンの読み取りが遅いので)
        try:
            import mc_core as C
            for d in C.read_many([(p, "請求書") for p in todo], C.auto_workers(), (lambda a, b: progress(len(lists) + n_cached + a, len(lists) + len(invs))) if progress else None, cancel):
                read[d.path] = (d.lines, d.lines2)
                if keep and d.path in sha:
                    try:
                        with open(os.path.join(cdir, sha[d.path] + ".json"), "w", encoding="utf-8") as f: json.dump({"l1": d.lines, "l2": d.lines2}, f, ensure_ascii=False)
                    except Exception: pass
        except Exception as e:
            if type(e).__name__ == "Cancelled": raise
            out["warnings"].append(f"請求書の読み取りで、問題がありました({type(e).__name__})。読めた分だけで、比べています")
    orphan, unread, LN = [], [], {}
    for k, p in enumerate(invs):
        if cancel and cancel(): break
        fn = os.path.basename(p)
        got = parse_invoice_name(fn)
        dat = None
        if reader:
            try:
                l1, l2 = read[p] if p in read else reader(p)
                l1, l2 = _as_lines(l1), _as_lines(l2); LN[fn] = (l1, l2)
                dat = datify(l1, got[2] if got else None)
                if got and not dat["in_doc"] and any(got[2] in line_nums(l.get("text", "")) for l in l2): dat["in_doc"] = True
            except Exception as e:
                out["warnings"].append(f"「{fn}」の中身を、読めませんでした({type(e).__name__})")
            if progress and p not in read: progress(len(lists) + k + 1, len(lists) + len(invs))
        if got: date, nm, amt = got; from_doc = False
        elif dat and dat["amt"]: date, nm, amt, from_doc = "", _stem_name(fn), int(dat["amt"]), True   # ファイル名に金額が無い: 書類の中の『税抜+消費税=税込』から、合計を読む
        else:
            unread.append(fn); continue
        if dat is None: intext = pdf_has_amount(p, amt)
        else: intext = True if dat["in_doc"] else (False if (LN.get(fn) and LN[fn][0]) else None)
        tgt, sure = match_name(key(nm), pays)
        item = {"file": fn, "date": date, "name": nm, "amt": amt, "intext": intext, "near": sure == "near", "amt_from_doc": from_doc,
                "dat": ({"check": dat["check"], "net": dat["net"], "target": dat["target"], "rows": dat["rows"], "n": len(dat["rows"])} if dat else None)}
        if tgt: sup[tgt]["inv"].append(item)
        else: orphan.append(item)
    # ③ 照合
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
            if reader and all(i["file"] in LN for i in s["inv"]):
                try:
                    verified = all(i["dat"] and i["dat"]["check"] == "ok" for i in s["inv"])
                    if verified:   # 検算が通った請求書: データ化した行どうしを、そのまま突き合わせる
                        dt = detail(s["rows"], [], (), inv_total, inv_rows=[x for i in s["inv"] for x in i["dat"]["rows"]])
                    else:          # 検算が通らなかった請求書: 読めた文字の中に、仕入リストの金額があるかで、突き合わせる(手がかり)
                        dt = detail(s["rows"], [l.get("text", "") for i in s["inv"] for l in LN[i["file"]][0]], [l.get("text", "") for i in s["inv"] for l in LN[i["file"]][1]], inv_total)
                    dt["verified"] = verified
                    tol = max(5, len(s["rows"]) // 5)
                    near = lambda v: abs(v - d) <= tol or abs(round(v * 1.1) - d) <= tol
                    has = bool(dt["only_list"] or dt["only_inv"])
                    if not dt["read"]: dt["verdict"] = "unread"
                    elif r["status"] == "OK": dt["verdict"] = "rows_differ" if has else "all"
                    elif has and near(dt["d_net"]): dt["verdict"] = "full"
                    elif dt["only_inv"] and near(dt["s_inv"]): dt["verdict"] = "inv"
                    elif dt["only_list"] and near(-dt["s_list"]): dt["verdict"] = "list"
                    elif has: dt["verdict"] = "part"
                    else: dt["verdict"] = "none"
                    r["detail"] = dt
                    if dt["verdict"] in ("full", "inv", "list"): r["hints"] = [h for h in r["hints"] if not h.startswith("税抜が同じなら")]   # 行で説明がついたら、当て推量の手がかりは出さない
                except Exception as e:
                    out["warnings"].append(f"「{s['pay']}」の請求書の行を、比べられませんでした({type(e).__name__})。合計だけ、比べています")
            if any(i["near"] for i in s["inv"]): r["hints"].append("請求書のファイル名と、仕入先の名前が、少し違います(同じ会社か、目で確かめてください)")
            if any(i["intext"] is False for i in s["inv"]): r["hints"].append("ファイル名の金額が、請求書の中に見つかりません(ファイル名の打ち間違いか、読み取りもれかもしれません)")
            if any(i.get("amt_from_doc") for i in s["inv"]): r["hints"].append("ファイル名に金額が無いので、請求書の中から、合計を読みました(合っているか、目で確かめてください)")
        res.append(r)
    order = {"DIFF": 0, "NOINV": 1, "OK": 2}
    res.sort(key=lambda r: (order[r["status"]], -abs(r["gross"])))
    tl = sum(r["gross"] for r in res)
    allinv = [i for r in res for i in r["inv"]] + orphan
    # 前回との違い(keep=True のとき): 新しく入った請求書・前回から変わった仕入先
    changes, new_inv, last_at = [], [], ""
    if keep:
        lp = os.path.join(vdir, "_last.json")
        try:
            with open(lp, encoding="utf-8") as f: last = json.load(f)
        except Exception: last = None
        files_now = sorted(i["file"] for r in res for i in r["inv"]) + sorted(i["file"] for i in orphan)
        if last and last.get("month") == month:
            last_at = last.get("at", "")
            new_inv = [f for f in files_now if f not in set(last.get("files", []))]
            for r in res:
                b = last.get("st", {}).get(r["pay"])
                if b and b != r["status"]: changes.append({"pay": r["pay"], "from": b, "to": r["status"]})
            for i in [i for r in res for i in r["inv"]] + orphan: i["new"] = i["file"] in new_inv
        try:
            with open(lp, "w", encoding="utf-8") as f: json.dump({"month": month, "at": time.strftime("%Y-%m-%d %H:%M"), "files": files_now, "st": {r["pay"]: r["status"] for r in res}}, f, ensure_ascii=False)
        except Exception: pass
    out["sh"] = {"rows": res, "orphan": orphan, "unread": unread, "n_list": len(rows), "n_inv": len(invs), "list_total": tl, "list_net": sum(r["net"] for r in res),
                 "month": month, "other_month": other_month, "n_cached": n_cached, "changes": changes, "new_inv": new_inv, "last_at": last_at, "keep": keep,
                 "n_checked": sum(1 for i in allinv if i.get("dat") and i["dat"]["check"] == "ok"), "n_read": sum(1 for i in allinv if i.get("dat")),
                 "count": {k: sum(1 for r in res if r["status"] == k) for k in ("OK", "DIFF", "NOINV")}}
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


def detail(rows, lines, lines2=(), inv_total=None, inv_rows=None):
    """仕入リストの行(税抜の金額)と、請求書の行を、金額で突き合わせる。書式に頼らない(どの会社の請求書でも同じやり方)。
    返すもの: only_list=仕入リストにあるが請求書に見当たらない行 / only_inv=請求書にあるが仕入リストに無い行 / explained=その差し引きで、合計の差の説明がつくか"""
    if inv_rows is not None:   # データ化が済んだ行(検算が通ったもの)を、そのまま使う
        L = [{"t": x["t"], "n": [x["a"]], "a": x["a"], "used": False} for x in inv_rows]
    else:
        L = [{"t": t, "n": line_nums(t)} for t in lines if not re.search(r"TEL|FAX|ＴＥＬ|ＦＡＸ|〒|登録番号|登绿番号", t)]
    for x in ([] if inv_rows is not None else L):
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
    # 分け方の違い: 請求書の1行が、仕入リストの2〜3行の合計になっている(またはその逆)
    from itertools import combinations
    grouped = 0
    def _group(singles, sval, parts, pval, mark_s, mark_p):
        n = 0
        for x in singles:
            pool = [p for p in parts if not p.get(mark_p)]
            if x.get(mark_s) or sval(x) is None or len(pool) > 40: continue
            for k in (2, 3):
                hit = next((c for c in combinations(pool, k) if abs(sum(pval(p) for p in c) - sval(x)) < 0.5), None)
                if hit:
                    x[mark_s] = True
                    for p in hit: p[mark_p] = True
                    n += 1; break
        return n
    Lu = [x for x in L if not x["used"] and x["a"] is not None]
    Ru = [r for r in rs if not r["_hit"] and r["net"]]
    grouped += _group(Lu, lambda x: x["a"], Ru, lambda r: r["net"], "used", "_hit")
    grouped += _group([r for r in Ru if not r["_hit"]], lambda r: r["net"], [x for x in Lu if not x["used"]], lambda x: x["a"], "_hit", "used")
    Lu = [x for x in Lu if not x["used"]]; Ru = [r for r in Ru if not r["_hit"]]
    if inv_rows is not None and Lu and Ru and abs(sum(x["a"] for x in Lu) - sum(r["net"] for r in Ru)) < 0.5:   # 残り全部の合計が同じ = まとめ方が違うだけ
        for x in Lu: x["used"] = True
        for r in Ru: r["_hit"] = True
        grouped += 1
    only_list = [r for r in rs if not r["_hit"] and r["net"]]
    skip = set()
    if inv_total: skip = {inv_total, round(inv_total / 1.1), inv_total - round(inv_total / 1.1)}
    only_inv = [{"t": x["t"][:90], "a": x["a"]} for x in L if not x["used"] and x["a"] is not None and (inv_rows is not None or (x["a"] not in skip and not any(w in nf(x["t"]) for w in _TOTAL_WORDS)))]
    d_net = sum(i["a"] for i in only_inv) - sum(r["net"] for r in only_list)
    n_detail = sum(1 for x in L if x["a"] is not None)
    return {"only_list": [{k: r[k] for k in ("d", "m", "n", "q", "p", "net", "g", "c")} for r in only_list], "only_inv": only_inv, "n_weak": len(weak), "n_grouped": grouped, "d_net": d_net, "s_inv": sum(i["a"] for i in only_inv), "s_list": sum(r["net"] for r in only_list),
            "n_inv_lines": n_detail, "n_matched": sum(1 for x in L if x["used"]), "read": bool(L)}


# ---------- 土台: 請求書を『データ化』する(どの書式でも)。合計の検算が通ったものだけ、『読めた』とする ----------
_SKIP_LINE = re.compile(r"TEL|FAX|ＴＥＬ|ＦＡＸ|〒|登録番号|登绿番号")


def _tok_nums(L):
    """1行の中の数と、その右端の位置。位置が無い行(CSV・Excel)は、順番を位置の代わりにする"""
    toks = L.get("toks") or []
    if not toks:
        return [(v, 1000.0 * (k + 1)) for k, v in enumerate(line_nums(L.get("text", "")))]
    s, pos = "", []
    for i, tk in enumerate(toks):
        t = nf(tk[0])
        if s: s += " "; pos.append(None)
        for ch in t: s += ch; pos.append(i)
    s2 = _ID_RE.sub(lambda m: "#" * len(m.group(0)), s)
    out = []
    for m in _NUM_RE.finditer(s2):
        v = line_nums(m.group(0))
        idx = [p for p in pos[m.start():m.end()] if p is not None]
        if v and idx: out.append((v[0], float(toks[idx[-1]][2])))
    return out


def _is_total_line(text):
    t = nf(text)
    return any(w in t for w in _TOTAL_WORDS)


def datify(lines, amt=None):
    """請求書の行(文字と位置)から、明細の行を取り出す。
    やり方: 金額は、右端がそろった『列』に並ぶ。列ごとに、小計・合計の行を外し、続いた行の合計が、請求書の税抜(または税込)の合計と、ぴったり合う並びを探す。
    合う並びが見つかったときだけ check="ok"(=読みもれ・読み違いが無いと、検算で確かめられた)。見つからなければ check="ng"(行は、手がかりとしてだけ使う)。
    lines: [{"text":..., "toks":[(文字,x0,x1)...], "page":n}] / amt: 請求書の合計(税込。ファイル名から。無ければ、書類の中から探す)"""
    P = []
    for li, L in enumerate(lines):
        if _SKIP_LINE.search(L.get("text", "")): continue
        for v, xr in _tok_nums(L): P.append((li, v, xr))
    S = {p[1] for p in P}
    found_amt = None
    if amt is None:   # 合計を、書類の中から探す: 税抜 + 消費税 = 税込 が成り立つ、いちばん大きい三つ組
        tri = [(g, n) for g in S for n in S if 100 <= n < g and (g - n) in S and abs((g - n) - n * 0.1) <= max(2, n * 0.002)]
        if tri: amt = found_amt = max(tri)[0]
    nets = set()
    if amt:
        for n in S:
            if n >= 100 and any(abs(n + t - amt) <= 1 for t in (round(n * 0.1), int(n * 0.1), round(n * 0.08), int(n * 0.08))): nets.add(n)
        for t in S:   # 税抜の合計が書いていない請求書(消費税と、税込だけ)
            n = amt - t
            if t >= 1 and n >= 100 and abs(n * 0.1 - t) <= max(2, n * 0.002): nets.add(n)
            if t >= 1 and n in S and 0.02 * n <= t <= 0.1 * n + 2: nets.add(n)   # 税抜・消費税・税込が、3つとも書いてある(経過措置などで、10%ちょうどでない税額も)
    res = {"amt": amt, "amt_from_doc": found_amt is not None, "net": (max(nets) if nets else None), "rows": [], "check": "ng", "target": None, "in_doc": bool(amt and amt in S)}
    if not P or not amt: return res
    targets = sorted(nets, reverse=True) + [amt]
    hard = {amt} | {amt - n for n in nets}
    W = max(p[2] for p in P) or 1.0
    xs = sorted({p[2] for p in P}); best = None; single = None
    for tol in (0.012, 0.02, 0.035):
        clusters, cur = [], [xs[0]]
        for x in xs[1:]:
            if x - cur[-1] <= tol * W: cur.append(x)
            else: clusters.append(cur); cur = [x]
        clusters.append(cur)
        for c in clusters:
            col = [p for p in P if c[0] <= p[2] <= c[-1] and p[1] == int(p[1])]
            seq, run, cnt = [], 0.0, 0   # 小計・合計の行を外す(合計の言葉がある / 請求書の合計と同じ数 / それまでの行の合計と同じ数=小計)
            for p in col:
                txt = lines[p[0]].get("text", "")
                if p[1] in hard or _is_total_line(txt): run, cnt = 0.0, 0; continue
                if p[1] in nets and (cnt >= 1 or len(line_nums(txt)) < 2): run, cnt = 0.0, 0; continue   # 税抜の合計と同じ数: 明細が1行だけの請求書では、それが明細の行(数量などが同じ行にある)
                if cnt >= 1 and abs(p[1] - run) < 0.5 and (cnt >= 2 or "計" in nf(txt) or "计" in txt): run, cnt = 0.0, 0; continue
                seq.append(p); run += p[1]; cnt += 1
            n = len(seq)
            for i in range(n):
                s = 0.0
                for j in range(i, n):
                    s += seq[j][1]
                    for t in targets:
                        if abs(s - t) < 0.5:
                            k = j - i + 1
                            if k == 1:   # 1行だけの明細: 合計の行を、明細と取り違えない(数量×単価=金額 が成り立つ行か、数量などが同じ行にあって『計』の字が無い行に限る)
                                tx = lines[seq[i][0]].get("text", ""); nn = line_nums(tx)
                                if any(h in nn for h in hard) or sum(1 for v in nn if v in nets) > 1: continue   # 税込・消費税も載っている行は、合計をまとめた行
                                if line_amount(nn) != seq[i][1] and (len(nn) < 2 or "計" in nf(tx) or "计" in tx): continue
                                cand = (t in nets, 1, t, seq[i:j + 1])
                                if single is None or cand[:1] > single[:1]: single = cand
                                continue
                            if any(q[1] in nets for q in seq[i:j + 1]): continue   # 税抜の合計そのものが混ざった並びは、明細ではない(たまたま足して合っただけ)
                            cand = (t in nets, k, t, seq[i:j + 1])
                            if best is None or cand[:2] > best[:2]: best = cand
        if best: break
    best = best or single   # 明細が1行だけ、という読み方は、何行かの並びが見つからなかったときだけ
    if best:
        res["check"], res["target"] = "ok", best[2]
        res["rows"] = [{"t": lines[li].get("text", "")[:120], "a": v, "page": lines[li].get("page", 0)} for li, v, _ in best[3]]
        return res
    for L in lines:   # 検算が通らなかったとき: 行ごとの手がかり(数量×単価=金額 など)で拾えるだけ拾う。『読めた』とは言わない
        t = L.get("text", "")
        if _SKIP_LINE.search(t) or _is_total_line(t): continue
        n = line_nums(t)
        if amt in n: continue
        a = line_amount(n)
        if a is None: a = line_amount_unit(t, n)
        if a is not None: res["rows"].append({"t": t[:120], "a": a, "page": L.get("page", 0)})
    s = sum(r["a"] for r in res["rows"])
    for t in targets:
        if res["rows"] and abs(s - t) < 0.5: res["check"], res["target"] = "ok", t
    return res
