# -*- coding: utf-8 -*-
"""納期回答の突き合わせ(毎日)。
目的: 販売管理の『受注の一覧』(CSV)で、『発注回答』が空白の注文に、仕入先から届いた納期回答(Excel・CSV。何回も届く)を当てはめる。
 ・新しく回答が来た注文 / 回答が変わった注文 / まだ回答が無い注文 / お客さんの希望日に間に合わない注文 を、分けて出す
 ・前回からの違いを出す(前回の結果を覚えておく)。一覧から消えた注文は、売上済み(正常)
結び方: ①仕入先のファイルの『客先注番』=『営業担当の番号-受注No』(範囲『551-1000159~172』・列挙『…,172』もある)で候補をしぼり、②型式と個数で決める。
        番号が無い・合わないときは、型式と個数だけで結ぶ(ひとつに決まるときだけ。『要確認』をつける)。
型式は、仕入先ごとに書き方が違う(順番の入れ替え・抜け・ハイフン)。記号で区切った『かたまり』が、どれだけ重なるかで比べる。"""
import os, re, csv, io, json, time, datetime, unicodedata


def nf(s):
    return unicodedata.normalize("NFKC", str(s if s is not None else "")).strip()


def _csv(path):
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp932"):
        try: return list(csv.reader(io.StringIO(raw.decode(enc))))
        except UnicodeDecodeError: pass
    return list(csv.reader(io.StringIO(raw.decode("cp932", "replace"))))


def grid(path):
    if path.lower().endswith(".csv"): return _csv(path)
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    try:
        ws = wb.worksheets[0]
        out, empty = [], 0
        for r in ws.iter_rows(values_only=True):
            if r is None or all(c is None or c == "" for c in r):
                empty += 1
                if empty > 200: break
                continue
            empty = 0; out.append(list(r))
            if len(out) > 100000: break
        return out
    finally: wb.close()      # 閉じないと、Windows ではファイルをつかんだままになり、消す・入れ替えるができない


# ---------- 日付 ----------
_TEN = {"ｶﾐ": ("上旬", 10), "カミ": ("上旬", 10), "上": ("上旬", 10), "ﾅｶ": ("中旬", 20), "ナカ": ("中旬", 20), "中": ("中旬", 20), "ﾏﾂ": ("末", 31), "マツ": ("末", 31), "末": ("末", 31), "下": ("下旬", 31)}


def _last_day(y, m):
    return (datetime.date(y + (m == 12), m % 12 + 1, 1) - datetime.timedelta(days=1)).day


def parse_date(v, base_year=None):
    """→ (並べ替え用の日付 'YYYY-MM-DD' または '', 画面に出す文字)。
    '2026/12/4' / 日付型 / '261210'(年月日6桁)/ '2612ﾏﾂ'(26年12月末)・'2702ﾅｶ'(27年2月中旬)・'2702ｶﾐ'(上旬)。
    上旬=10日・中旬=20日・末=月末 として並べる(いちばん遅い日で見る。間に合うかの判定を、甘くしないため)"""
    if v is None or v == "": return "", ""
    if isinstance(v, (datetime.datetime, datetime.date)):
        d = v.date() if isinstance(v, datetime.datetime) else v
        return d.isoformat(), f"{d.year}/{d.month}/{d.day}"
    raw = str(v).strip(); t = nf(raw)
    if not t: return "", ""
    m = re.match(r"^(\d{4})[/.\-年](\d{1,2})[/.\-月](\d{1,2})", t)
    if m:
        try: d = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3))); return d.isoformat(), f"{d.year}/{d.month}/{d.day}"
        except ValueError: return "", raw
    m = re.match(r"^(\d{2})(\d{2})(\d{2})$", t)
    if m:
        try: d = datetime.date(2000 + int(m.group(1)), int(m.group(2)), int(m.group(3))); return d.isoformat(), f"{d.year}/{d.month}/{d.day}"
        except ValueError: return "", raw
    m = re.match(r"^(\d{2})(\d{2})\s*(.+)$", t)
    if m and 1 <= int(m.group(2)) <= 12:
        y, mo = 2000 + int(m.group(1)), int(m.group(2))
        for k, (lab, day) in _TEN.items():
            if raw.endswith(k) or nf(k) in m.group(3):
                day = min(day, _last_day(y, mo)); return datetime.date(y, mo, day).isoformat(), f"{y}年{mo}月{lab}"
    m = re.match(r"^(\d{1,2})[/月](\d{1,2})", t)
    if m and base_year:
        try: d = datetime.date(base_year, int(m.group(1)), int(m.group(2))); return d.isoformat(), f"{d.year}/{d.month}/{d.day}"
        except ValueError: pass
    return "", raw   # 『未定』など: 日付ではない


# ---------- 型式 ----------
def mkey(s):
    """型式を、比べるための形に(全角半角・大文字小文字・空白・ハイフンを無視)"""
    return re.sub(r"[\s\-‐ー－_/.,()]", "", nf(s)).upper()


def mtokens(s):
    """型式を、かたまりに分ける。'MSO-T10 2P 2.2KW AC200V' → {MSO, T10, 2P, 2.2KW, AC200V}。単位(KW・V・A・MA)は外した形も持つ"""
    t = nf(s).upper()
    toks = set()
    for w in re.split(r"[\s\-‐ー－_/,()]+", t):
        if not w: continue
        toks.add(w)
        m = re.match(r"^(?:AC|DC)?(\d+(?:\.\d+)?)(KW|W|V|MA|A|P|M|MM)?$", w)
        if m: toks.add(m.group(1))
    return toks


def msim(a, b):
    """2つの型式が、どれだけ同じか(0〜1)。1=同じ。片方がもう片方を、ほぼ含んでいれば高い(仕入先のほうが、短く書くことがあるため)"""
    ka, kb = mkey(a), mkey(b)
    if not ka or not kb: return 0.0
    if ka == kb: return 1.0
    ta, tb = mtokens(a), mtokens(b)
    if not ta or not tb: return 0.0
    inter = len(ta & tb); small = min(len(ta), len(tb))
    s = inter / small * 0.9 if small else 0.0          # 短いほうが、どれだけ相手に含まれるか
    head_a, head_b = re.split(r"[\s]+", nf(a).upper())[0], re.split(r"[\s]+", nf(b).upper())[0]
    if mkey(head_a) != mkey(head_b) and not (mkey(head_a).startswith(mkey(head_b)) or mkey(head_b).startswith(mkey(head_a))): s *= 0.5   # 先頭(品番の本体)が違えば、別物の疑い
    if ka in kb or kb in ka: s = max(s, 0.85)
    return round(min(s, 0.99), 3)


def fnum(v):
    try: return float(nf(v).replace(",", ""))
    except ValueError: return None


# ---------- 受注の一覧(販売管理のCSV) ----------
ORD_COLS = {"no": ("受注No",), "tan": ("営業担当CD",), "tname": ("営業担当",), "cust": ("得意先",), "model": ("型番",), "name": ("品名",), "qty": ("受注数",), "sup": ("仕入先名",),
            "ans": ("発注回答",), "want": ("受注納期",), "due": ("発注納期",), "cno": ("客先注番",), "dest": ("納品書宛先",), "maker": ("ﾒｰｶｰ", "メーカー"), "nmodel": ("納品書型番",),
            "asst": ("ｱｼｽﾀﾝﾄ", "アシスタント"), "memo": ("注文書備考",), "bukken": ("物件名",)}


def _header(g, cols, need):
    for i, r in enumerate(g[:30]):
        cells = [nf(c) for c in r]; got = {}
        for role, ws in cols.items():
            for w in ws:
                js = [j for j, c in enumerate(cells) if c == nf(w)]
                if js: got[role] = js[0]; break
        if all(k in got for k in need): return i, got
    return None, None


def read_orders(path):
    g = grid(path)
    hi, ix = _header(g, ORD_COLS, ("no", "model", "ans"))
    if hi is None: return [], ["受注の一覧として読めませんでした(『受注No』『型番』『発注回答』の見出しが、見つかりません)。販売管理から出した、受注残の一覧(CSV)を入れてください"]
    out = []
    for r in g[hi + 1:]:
        def c(k): return r[ix[k]] if k in ix and ix[k] < len(r) else ""
        no = nf(c("no"))
        if not no: continue
        a_d, a_s = parse_date(c("ans")); w_d, w_s = parse_date(c("want")); d_d, d_s = parse_date(c("due"))
        out.append({"no": no, "tan": nf(c("tan")), "cust": nf(c("cust")), "model": nf(c("model")), "name": nf(c("name")), "nmodel": nf(c("nmodel")), "qty": fnum(c("qty")), "sup": nf(c("sup")),
                    "ans": a_d, "ans_s": a_s, "want": w_d, "want_s": w_s, "due": d_d, "due_s": d_s, "cno": nf(c("cno")), "dest": nf(c("dest")), "maker": nf(c("maker")),
                    "asst": nf(c("asst")), "memo": nf(c("bukken")) or nf(c("memo"))})   # memo = 物件名(無ければ、注文書の備考)。作業の注文は、型番が『作業費』で、中身はここに書いてある
    return out, []


# ---------- 仕入先の回答(Excel・CSV。会社ごとに形が違う) ----------
def _find(cells, words, avoid=()):
    for w in words:
        for j, c in enumerate(cells):
            if w in c and not any(a in c for a in avoid): return j
    return None


DOC_EXT = (".pdf", ".png", ".jpg", ".jpeg", ".jfif", ".webp", ".tif", ".tiff", ".bmp")   # PDF・FAXの画像・写真: 読み取って(文字 or OCR)、表にしてから、Excel・CSV と同じ手順へ
_HW = ("注番", "注文番号", "注文No", "発注番号", "発注No", "貴社注文", "型番", "型式", "商品名", "品名", "品番", "数量", "受注数", "納期", "回答", "出荷予定", "出荷日", "状況", "手配日", "受注日", "取引先", "伝票", "単価", "金額", "備考")


_ZH = str.maketrans("况纳货单订号码规额认", "況納貨単訂号碼規額認")   # OCR が、中国語の字体で読むことがある(状况 → 状況)


def _is_head(tok):
    t = re.sub(r"[\s　]", "", nf(tok)).translate(_ZH)
    return len(t) <= 12 and any(w in t for w in _HW)


def grid_from_lines(lines, mode="edge"):
    """PDF・画像から読んだ行(文字と位置)を、表(行×列)にする。見出しの行(注番・型式・納期 など)を見つけ、その位置を列の位置とする。
    ページが変わって見出しがもう一度 出たら、そのページの位置で取り直す。列の決め方は3通り(zone=見出しの左端から次の見出しまで / edge=重なりが大きい列 / mid=見出しの中心どうしの中間)"""
    out, cols = [], None
    for L in lines:
        toks = [t for t in (L.get("toks") or []) if nf(t[0]).strip()]
        if not toks: continue
        nh = sum(1 for t in toks if _is_head(t[0]))
        if nh >= 3 and nh >= len(toks) * 0.5:
            cols = [(re.sub(r"[\s　]", "", nf(t[0])).translate(_ZH), float(t[1]), float(t[2])) for t in toks]
            if not out: out.append([c[0] for c in cols])
            continue
        if cols is None: continue
        n = len(cols); row = [""] * n; mids = [(c[1] + c[2]) / 2 for c in cols]
        for t in toks:
            txt, x0, x1 = nf(t[0]).strip().translate(_ZH), float(t[1]), float(t[2]); xc = (x0 + x1) / 2
            if mode == "zone": j = max([k for k in range(n) if cols[k][1] <= xc + 0.5] or [0])
            elif mode == "mid": j = next((k for k in range(n - 1) if xc < (mids[k] + mids[k + 1]) / 2), n - 1)
            else:
                ov = [min(x1, c[2]) - max(x0, c[1]) for c in cols]
                j = max(range(n), key=lambda k: ov[k]) if max(ov) > 0 else min(range(n), key=lambda k: abs(mids[k] - xc))
            if j < len(out[0]): row[j] = (row[j] + " " + txt).strip()
        out.append(row)
    return out


def doc_reader(path):
    """PDF・画像を1つ読んで、行(文字と位置)を返す(文字入りのPDFは そのまま / スキャン・写真は OCR)"""
    import mc_core as C
    d = C.read_doc(path, "納期回答")
    return d.lines, getattr(d, "lines2", None), list(getattr(d, "notes", []) or [])


def read_answers(path, reader=None):
    """→ (行の一覧, 知らせ)。PDF・画像は、列の決め方を3通り × 読み取り2種類 試し、『注番が読めて、回答(日付)も読めた行』がいちばん多い読み方を採る"""
    if not path.lower().endswith(DOC_EXT): return _read_answers(path, None)
    l1, l2, dn = (reader or doc_reader)(path); best = None
    for li, ls in enumerate([l1, l2]):
        ls = [({"text": l} if isinstance(l, str) else l) for l in (ls or [])]
        if not ls: continue
        for m in ("zone", "edge", "mid"):
            g = grid_from_lines(ls, m)
            if not g: continue
            rows, notes = _read_answers(path, g, doc=True)
            sc = (sum(1 for r in rows if order_nos(r["ono"])[1] and (r["ans"] or r["st"] or r["ans_s"])), sum(1 for r in rows if r["ans"]), sum(1 for r in rows if r["qty"] is not None), len(rows))
            if best is None or sc > best[0]: best = (sc, rows, notes)
    notes = []
    if best is None or not best[1] or best[0][0] == 0 or best[0][1] < len(best[1]):   # 表として読めない・表では日付が読めない行がある(FAXの注文書の返信・1件だけの回答書など)→ 書類として読んでみる: 注番を目印に、そばの日付を拾う
        try: rows, notes = read_doc_answers(path)
        except Exception as e: rows, notes = [], [f"書類として読むのに失敗({type(e).__name__})"]
        if rows and (best is None or not best[1] or best[0][0] == 0 or sum(1 for r in rows if r["ans"]) > best[0][1]): return rows, notes   # 日付まで読めた行が多いほうを採る
    if best is None or not best[1]:
        return [], (notes if notes else []) + ["PDF・画像から、表として読めませんでした(見出し『注番・型式・納期(回答)』の行が、見つかりません)。" + ("".join(dn[:1]) if dn else "")]
    n_all, n_ok = len(best[1]), best[0][0]
    best[2].append(f"PDF・画像から読みました({n_all}行。うち、注番と回答の両方が読めたのは {n_ok}行)。読み間違いがあり得るので、結んだ行を目で確かめてください")
    for r in best[1]: r["ocr"] = True
    return best[1], best[2]


_ONO = re.compile(r"(?<![\dA-Za-z])(\d{2,3})\s*[-‐ー−–—]\s*(\d{7})(?!\d)")
_ANSW = ("回答", "着予定", "出荷予定", "納入予定", "入荷予定", "発送予定", "出荷日", "予定", "納入", "出荷")
_NOTANS = ("希望", "注文日", "ご注文日", "発行", "作成", "FROM", "From", "TEL", "FAX", "宛先", "送信")


def _page_segs(path):
    """PDF・画像の各ページを、文字のかたまり(文字, x0, y0, x1, y1)の一覧にする。文字入りPDFは そのまま / それ以外は OCR。
    FAXは横倒しで届くことが多いので、縦長のかたまりが多いときは 90度・270度 も読んで、注番と言葉がいちばん多く読めた向きを採る"""
    import io
    pages, notes = [], []
    def ocr(im):
        from rapidocr_onnxruntime import RapidOCR
        import numpy as np, mc_core as C
        if getattr(C._TL, "rapid", None) is None: C._TL.rapid = RapidOCR()
        res, _ = C._TL.rapid(np.array(im.convert("RGB")))
        out = []
        for box, text, conf in (res or []):
            xs = [q[0] for q in box]; ys = [q[1] for q in box]
            out.append((nf(text).translate(_ZH), min(xs), min(ys), max(xs), max(ys)))
        return out
    def score(sg):
        t = " ".join(x[0] for x in sg)
        return (len(_ONO.findall(t)), sum(t.count(w) for w in ("納期", "注文", "回答", "予定", "数量", "御中")), sum(1 for x in sg if (x[3] - x[1]) >= (x[4] - x[2])))
    def upright(im):
        sg = ocr(im); tall = sum(1 for x in sg if len(x[0]) >= 3 and (x[4] - x[2]) > (x[3] - x[1]) * 1.3)
        if sg and tall <= len(sg) * 0.3: return sg, 0
        best = (score(sg), sg, 0)
        for ang in (90, 270):
            s2 = ocr(im.rotate(ang, expand=True)); sc = score(s2)
            if sc > best[0]: best = (sc, s2, ang)
        return best[1], best[2]
    from PIL import Image
    if path.lower().endswith(".pdf"):
        import fitz
        d = fitz.open(path)
        try:
            import mc_core as _C
            for pg in d:
                if pg.number >= _C.MAX_PAGES:                 # ページが多い書類は、先頭だけ読む(読み取りに時間がかかりすぎないように)
                    notes.append(f"ページが多いので、先頭{_C.MAX_PAGES}ページだけ読みました(残り{len(d) - _C.MAX_PAGES}ページは読んでいません)"); break
                ws = pg.get_text("words")
                if len(ws) >= 8:
                    lines = {}
                    for w in ws: lines.setdefault((w[5], w[6]), []).append(w)
                    sg = []
                    for L in lines.values():
                        L.sort(key=lambda w: w[0]); cur = [L[0]]
                        for w in L[1:]:
                            if w[0] - cur[-1][2] > 12: sg.append(cur); cur = [w]
                            else: cur.append(w)
                        sg.append(cur)
                    pages.append([(nf(" ".join(w[4] for w in c)), c[0][0], min(w[1] for w in c), c[-1][2], max(w[3] for w in c)) for c in sg])
                else:
                    pm = pg.get_pixmap(dpi=200); im = Image.open(io.BytesIO(pm.tobytes("png"))).convert("RGB")
                    sg, ang = upright(im); pages.append(sg)
                    if ang: notes.append(f"{pg.number + 1}ページ: 横倒しだったので、{ang}度 回して読みました")
        finally: d.close()
    else:
        im = Image.open(path).convert("RGB"); sg, ang = upright(im); pages.append(sg)
        if ang: notes.append(f"横倒しだったので、{ang}度 回して読みました")
    return pages, notes


def _doc_dates(text, year):
    """文の中の日付を全部 → [(ISO, 表記, 文字の位置)]。年が無い『12月03日』『12/8』は、書類の年で補う"""
    out = []
    text = re.sub(r"(?:令和|平成|R)\s*\d{1,2}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日", lambda m: "＊" * len(m.group(0)), text)   # 和暦の日付は、こちらの注文書の備考(見積の日付)に出る。回答の日付としては拾わない
    for m in re.finditer(r"(20\d\d)\s*[/年.]\s*(\d{1,2})\s*[/月.]\s*(\d{1,2})|(?<![\d/])(\d{2})/(\d{1,2})/(\d{1,2})(?![\d/])|(?<![\d/.])(\d{1,2})\s*月\s*(\d{1,2})\s*日|(?<![\d/.:])(\d{1,2})/(\d{1,2})(?![\d/.:])", text):
        g = m.groups()
        try:
            if g[0]: y, mo, dd = int(g[0]), int(g[1]), int(g[2])
            elif g[3]: y, mo, dd = 2000 + int(g[3]), int(g[4]), int(g[5])
            elif g[6]: y, mo, dd = year, int(g[6]), int(g[7])
            else: y, mo, dd = year, int(g[8]), int(g[9])
            x = datetime.date(y, mo, dd)
        except Exception: continue
        out.append((x.isoformat(), f"{x.year}/{x.month}/{x.day}", m.start(), bool(g[0] or g[3]), m.end()))
    return out


def read_doc_answers(path):
    """表の形でない回答(FAXで返ってきた注文書・1件だけの納期回答書・受注確認書)を読む。
    ①注番(551-1234567 の形)を探す ②『回答・予定・出荷』などの言葉と一緒に書かれた日付を探す(希望納期・注文日・FAXの送信日時は除く)
    ③注番ごとに、いちばん近い行の日付を結ぶ。近くに無く、書類に回答の日付が1つだけなら、それを全部の注番に使う。
    手書きの日付は、読めないことが多い → 注番だけ拾って『回答の日付は読めませんでした』と出す(黙って捨てない)"""
    pages, notes = _page_segs(path); rows = []
    for sg in pages:
        if not sg: continue
        hs = sorted(x[4] - x[2] for x in sg); mh = hs[len(hs) // 2] or 10
        sg = sorted(sg, key=lambda x: ((x[2] + x[4]) / 2, x[1])); lines = []
        for x in sg:
            yc = (x[2] + x[4]) / 2
            if lines and abs(yc - lines[-1]["y"]) <= mh * 0.6: lines[-1]["segs"].append(x)
            else: lines.append({"y": yc, "segs": [x]})
        for L in lines: L["segs"].sort(key=lambda x: x[1]); L["text"] = " ".join(x[0] for x in L["segs"])
        alltext = " ".join(L["text"] for L in lines)
        ym = re.search(r"(20\d\d)\s*[年/]\s*(\d{1,2})\s*[月/]\s*(\d{1,2})", alltext); year = int(ym.group(1)) if ym else datetime.date.today().year
        try: docdate = datetime.date(int(ym.group(1)), int(ym.group(2)), int(ym.group(3))) if ym else None
        except Exception: docdate = None
        hope = [(x[1], x[3]) for x in sg if "希望" in x[0] and "回答" not in x[0]]      # 『希望納期』の見出しの位置(その真下の日付は、こちらが書いた希望であって、回答ではない)
        both = any("希望" in x[0] and "回答" in x[0] for x in sg)                        # 『希望納期・回答納期』が、ひとかたまりで読めている
        top, bot = min(x[2] for x in sg), max(x[4] for x in sg); H = max(1.0, bot - top)
        cands = []                                     # 回答の日付の候補: (行番号, x, ISO, 表記, 強さ)
        for i, L in enumerate(lines):
            if (L["y"] - top) / H < 0.03 or (L["y"] - top) / H > 0.97: continue       # 上下の端 = FAXの送信日時
            for x in L["segs"]:
                t = x[0]
                if re.search(r"\d{1,2}:\d{2}", t) and not any(w in t for w in _ANSW): continue
                ds = _doc_dates(t, year); loc = []
                for k, (iso, disp, pos, full, end) in enumerate(ds):
                    nxt = ds[k + 1][2] if k + 1 < len(ds) else len(t)
                    after, before = t[end: min(end + 8, nxt)], t[max(0, pos - 10): pos]
                    loc.append(any(w in after for w in ("予定", "着", "納入", "出荷", "入荷")) or any(w in before for w in ("回答", "予定日", "出荷日", "納入日")))
                for k, (iso, disp, pos, full, end) in enumerate(ds):
                    near = t[max(0, pos - 12): pos + 22]
                    if any(w in near for w in _NOTANS) and not loc[k]: continue
                    if len(ds) >= 2:                                   # ひとかたまりに日付が2つ以上(希望と回答が並んでいる)→ 『予定』などが付いたものだけ。付いたものが無ければ、見出しが『希望・回答』の順なら、最後の1つ
                        if not (loc[k] or (not any(loc) and both and k == len(ds) - 1)): continue
                        strong = True
                    else:
                        if not loc[k] and any(h0 - 25 <= (x[1] + x[3]) / 2 <= h1 + 25 for h0, h1 in hope): continue      # 『希望納期』の真下
                        strong = loc[k] or any(w in t for w in _ANSW) or any(w in L["text"] for w in ("回答", "着予定", "出荷予定", "納入予定"))
                    if not full and docdate:                           # 年の無い日付: 書類の日付より2か月以上 前になるなら、翌年
                        d0 = datetime.date.fromisoformat(iso)
                        if (docdate - d0).days > 60:
                            try: d0 = d0.replace(year=d0.year + 1); iso, disp = d0.isoformat(), f"{d0.year}/{d0.month}/{d0.day}"
                            except Exception: pass
                    cands.append((i, (x[1] + x[3]) / 2, iso, disp, strong))
        strong = [c for c in cands if c[4]]
        nums = []
        for i, L in enumerate(lines):
            for m in _ONO.finditer(L["text"]): nums.append((i, m.group(1), m.group(2)))
        uniq_strong = sorted({c[2] for c in strong})
        for (i, pre, num) in nums:
            near = sorted((c for c in strong if abs(c[0] - i) <= 3), key=lambda c: (abs(c[0] - i), c[0] < i))
            ans = disp = how = ""
            if near: ans, disp, how = near[0][2], near[0][3], "注番のそば"
            elif len(uniq_strong) == 1: ans, disp, how = strong[0][2], strong[0][3], "書類に、回答の日付が1つだけ"
            model = ""
            for L in lines[max(0, i - 2): i + 3]:
                for x in L["segs"]:
                    for tok in re.split(r"\s+", x[0]):
                        if _ONO.search(tok) or len(tok) < 5 or not re.search(r"\d", tok) or not re.search(r"[A-Za-z]", tok): continue
                        if re.search(r"[/:@¥￥,]|\d{2,4}-\d{2,4}-\d{3,4}", tok) or not re.fullmatch(r"[A-Za-z0-9\-_.()/]+", tok): continue
                        if len(tok) > len(model): model = tok
            rows.append({"od": "", "ono": f"{pre}-{num}", "model": model, "qty": None, "ans": ans, "ans_s": disp or ("" if ans else "日付は読めず(目で確認)"), "st": "" if ans else "回答の日付は読めませんでした(手書きかもしれません)",
                         "to": "", "file": os.path.basename(path), "ocr": True, "nomodel": not model, "docmode": True, "dochow": how})
    seen, out = set(), []
    for r in rows:                                     # 同じ注番・同じ型式の重なりは、1つに
        k = (r["ono"], mkey(r["model"]), r["ans"])
        if k not in seen: seen.add(k); out.append(r)
    if out:
        n_ok = sum(1 for r in out if r["ans"])
        notes.append("sig=書類:" + os.path.splitext(os.path.basename(path))[1])
        notes.append(f"表の形ではないので、書類として読みました: 注番 {len(out)}件(うち、回答の日付が読めたのは {n_ok}件)。必ず、目で確かめてください")
    return out, notes


def _doc_date(v):
    """PDF・画像から読んだ日付: 文字の間の空白を取り、『/』を『7』と読み違えた形(20307279 = 2030/2/9)も直して読む"""
    t = re.sub(r"\s+", "", nf(v)); d = parse_date(t)
    if d[0] or not t: return d
    for m in (re.fullmatch(r"(20\d\d)[7/1|lI](\d{1,2})[7/1|lI](\d{1,2})", t),):
        if m:
            try:
                x = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3))); return x.isoformat(), f"{x.year}/{x.month}/{x.day}"
            except Exception: pass
    return d


def _read_answers(path, g_doc, doc=False):
    """見出しを、言葉で探す: 注番 / 型式 / 数量 / 回答(納期)/ 状況 / 相手(取引先名)"""
    g = g_doc if g_doc is not None else grid(path); notes = []
    hi = ix = None
    for i, r in enumerate(g[:30]):
        cells = [nf(c) for c in r]
        m = _find(cells, ("型番", "型式", "商品名", "品名", "品番"))
        o = _find(cells, ("客先注番", "貴社注番", "貴社注文", "注文番号", "注番", "発注番号", "発注No", "発注NO", "注文No", "注文NO"))
        a = _find(cells, ("受注回答", "回答納期", "納期回答", "出荷予定", "回答", "出荷日"))
        if a is None: a = _find(cells, ("納期",))
        if m is not None and a is not None and (o is not None or _find(cells, ("数量", "受注数", "数")) is not None):
            hi = i; ix = {"model": m, "ono": o, "ans": a, "qty": _find(cells, ("受注数", "数量", "数")), "st": _find(cells, ("状況", "状態", "ステータス")),
                          "to": _find(cells, ("取引先名", "得意先", "お客様")), "want": _find(cells, ("納期",), avoid=("回答",)),
                          "od": _find(cells, ("手配日", "受注日", "発注日", "注文日", "受付日", "回答日", "作成日"))}
            if ix["want"] == a: ix["want"] = None
            notes.append("sig=" + "|".join(c for c in cells if c)[:300])
            notes.append(f"読んだ列: 注番={cells[o] if o is not None else '(無し)'} / 型式={cells[m]} / 回答={cells[a]}" + (f" / 状況={cells[ix['st']]}" if ix["st"] is not None else ""))
            break
    if hi is None: return [], ["納期回答として読めませんでした(型式・回答(納期)の見出しが、見つかりません)"]
    out = []
    for r in g[hi + 1:]:
        def c(k): return r[ix[k]] if ix.get(k) is not None and ix[k] < len(r) else ""
        model = nf(c("model"))
        if not model: continue
        ono_ = re.sub(r"\.0$", "", nf(c("ono")))
        if re.fullmatch(r"\d{2,4}", ono_):                 # 注番の列には頭の番号(559)だけ。本体(1000001)は、別の列にある
            body = next((re.sub(r"\.0$", "", nf(v)) for v in r if re.fullmatch(r"\d{7}(\.0)?", nf(v))), "")
            if body: ono_ = f"{ono_}-{body}"
        a_d, a_s = (_doc_date if doc else parse_date)(c("ans")); st = nf(c("st"))
        out.append({"od": parse_date(c("od"))[0] if ix.get("od") is not None else "", "ono": re.sub(r"\s+", "", ono_) if doc else ono_, "model": model, "qty": fnum(c("qty")), "ans": a_d, "ans_s": a_s, "st": st, "to": nf(c("to")), "file": os.path.basename(path)})
    return out, notes


def order_nos(s):
    """『551-1000159~172』『551-1000159,172』『551-1000655』→ ('551', ['1000159', … '1000172'])。読めなければ (None, [])"""
    t = nf(s).replace("〜", "~").replace("～", "~")
    m = re.match(r"^(\d{2,4})-(\d{5,9})(.*)$", t)
    if not m: return None, []
    pre, a, rest = m.group(1), m.group(2), m.group(3)
    nos = [a]
    for sep, b in re.findall(r"([~,、])\s*(\d+)", rest):
        full = a[:len(a) - len(b)] + b if len(b) < len(a) else b
        if sep == "~":
            lo, hi = int(nos[-1]), int(full)
            if 0 < hi - lo <= 500: nos += [str(n) for n in range(lo + 1, hi + 1)]
        else: nos.append(full)
    return pre, nos


def supkey(s):
    """仕入先の名前を、比べるための形に((株)・株式会社・空白・記号を外す)"""
    return re.sub(r"株式会社|有限会社|\(株\)|\(有\)|㈱|㈲|[\s\-‐ー－_/.,()・]", "", nf(s)).upper()


ALIAS = {}   # 覚えたファイル名の言葉 → 仕入先(『三菱納期』→ 甲商事、のように、利用者が付けた名前を覚える)。照合のたびに、帳面から読み込む


def fstem(f):
    """ファイル名から、日付・連番・『納期』『回答』などの決まり文句を取った、名前の芯(『三菱納期(2).csv』→『三菱』)"""
    b = nf(os.path.splitext(os.path.basename(f))[0])
    b = re.sub(r"\(\d+\)|\d+|納期回答|納期|回答|一覧|未設定|予定|入荷|出荷|リスト|ファイル|コピー|copy", "", b, flags=re.I)
    return supkey(b)


def file_sups(orders, answers):
    """回答のファイルごとに、どの仕入先のものかを決める。①注番で当たった注文の仕入先(多数決) ②ファイル名に仕入先の名前 の順"""
    byno = {}
    for o in orders: byno.setdefault(o["no"], []).append(o)
    vote, names = {}, {}
    for o in orders:
        if o["sup"]: names[supkey(o["sup"])] = o["sup"]
    for a in answers:
        pre, nos = order_nos(a["ono"])
        for o in (o for n in nos for o in byno.get(n, [])):
            if o["sup"] and msim(a["model"], o["model"]) >= 0.6:
                v = vote.setdefault(a["file"], {}); v[supkey(o["sup"])] = v.get(supkey(o["sup"]), 0) + 1
    out = {}
    for f in {a["file"] for a in answers}:
        v = vote.get(f) or {}
        if v:
            k, n = max(v.items(), key=lambda x: x[1])
            if n >= 0.6 * sum(v.values()): out[f] = {"key": k, "name": names.get(k, k), "by": "注番", "n": n, "of": sum(v.values())}; continue
        fk = supkey(os.path.splitext(f)[0])
        c = [k for k in names if len(k) >= 2 and (k in fk or (len(fk) >= 2 and fk in k))]
        if len(c) == 1: out[f] = {"key": c[0], "name": names[c[0]], "by": "ファイル名", "n": 0, "of": 0}; continue
        # 注番も、ファイル名の手がかりも無い → 型式の多数決: 行ごとに、型式(と個数)が合う注文を探し、それが1社だけの行を、その会社の1票とする(2社以上に合う行は、票にしない)
        v, rows_ = {}, [a for a in answers if a["file"] == f]
        for a in rows_:
            ks = {supkey(o["sup"]) for o in orders if o["sup"] and msim(a["model"], o["model"]) >= 0.85 and (a["qty"] is None or o["qty"] is None or a["qty"] == o["qty"])}
            if len(ks) == 1: k = next(iter(ks)); v[k] = v.get(k, 0) + 1
        if v:
            k, n = max(v.items(), key=lambda x: x[1]); tot = sum(v.values())
            if n >= 0.6 * tot and (n >= 2 or len(rows_) == 1): out[f] = {"key": k, "name": names.get(k, k), "by": "型式", "n": n, "of": len(rows_)}; continue
        ak = ALIAS.get(fstem(f))                      # 中身では決まらないときだけ: 前に、同じ名前のファイルを、どの仕入先のものと決めたか(覚えている)。中身の手がかりのほうを、先に見る
        if ak and len(fstem(f)) >= 2: out[f] = {"key": ak, "name": names.get(ak, ak), "by": "覚えた名前", "n": 0, "of": 0}
    return out


ROWC = {}    # 今回の照合で見た、回答の行の目印 → 当てはまりうる注文(人が決めるときに、そのときの状況として一緒に覚える)
PINS = {}    # 人が決めた結び方(回答の行の目印 → 受注No)。『要確認』に人が答えたものを覚えて、次からは、同じ行を迷わずそこへ結ぶ。照合のたびに、帳面から読み込む


def pinkey(a, supk=""):
    """回答の行の目印: 仕入先 | 注番(書かれたまま)| 型式 | 個数。同じ行が、次のファイルにまた載っていても、同じ目印になる"""
    return f'{supk or ""}|{re.sub(r"[\s]", "", nf(a.get("ono") or ""))}|{mkey(a.get("model") or "")}|{"" if a.get("qty") is None else a["qty"]}'


def match(orders, answers, mp=None):
    """回答の1行ずつを、受注の1行に結ぶ。同じ受注に、何行も当たったら、いちばん新しい(あとのファイル・あとの行)を採る"""
    byno = {}
    for o in orders: byno.setdefault(o["no"], []).append(o)
    tans = {o["tan"] for o in orders if o["tan"]}
    mp = mp or {}
    def sim(a, o):
        if mkey(o["model"]) in mp.get(mkey(a["model"]), ()): return 1.0      # 前に結んだ(覚えている)書き方
        return max(msim(a["model"], o["model"]), msim(a["model"], o.get("nmodel", "")))
    fs = file_sups(orders, answers); stat = {}
    hit = {}          # id(order) → 回答
    gone, other, loose, miss, odd = [], 0, [], [], []
    npk = {}
    for a in answers:
        k = (a["file"], pinkey(a, (fs.get(a["file"]) or {}).get("key"))); npk[k] = npk.get(k, 0) + 1
    ROWC.clear()
    for a in answers:
        pre, nos = order_nos(a["ono"]); st_ = stat.setdefault(a["file"], {"hit": 0, "other": 0, "gone": 0, "miss": 0}); fsup = (fs.get(a["file"]) or {}).get("key")
        a["pk"] = pinkey(a, fsup)
        if pre and tans and pre not in tans and not any(n in byno for n in nos): a["cat"] = "other"; other += 1; st_["other"] += 1; continue          # ほかの営業担当・ほかの拠点の分
        a["cands"] = sorted(o["no"] for o in orders if msim(a["model"], o["model"]) >= 0.85 and (a["qty"] is None or o["qty"] is None or a["qty"] == o["qty"]))   # この行が当てはまりうる注文(型式と個数が同じ)。人が決めたときの『状況』として覚える
        ROWC[a["pk"]] = a["cands"]; pn = PINS.get(a["pk"])
        if isinstance(pn, dict) and byno.get(pn.get("no")):
            # 前に、人が『この行は、この注文』と決めた。使ってよいのは、状況が、決めたときと同じときだけ:
            #   ①当てはまりうる注文の顔ぶれが同じ(同じ型式の注文が、新しく増えていない・減っていない)②このファイルに、同じ行が1つだけ
            if pn.get("cands") == a["cands"] and npk.get((a["file"], a["pk"]), 0) == 1:
                o = byno[pn["no"]][0]
                hit[id(o)] = dict(a, how="人が決めた", score=1.0, qty_ok=(a["qty"] is None or o["qty"] is None or a["qty"] == o["qty"]), sure=True, supdiff=False, numodd=False, pinned=True)
                st_["hit"] += 1; a["cat"] = "hit"; a["no"] = o["no"]; continue
            a["reask"] = True                              # 状況が変わった → 覚えた答えは使わず、もう一度 人に聞く
        cand = [o for n in nos for o in byno.get(n, [])]
        how = "注番"
        if not cand and pre and nos:
            a["cat"] = "gone"; gone.append(a); st_["gone"] += 1; continue                                       # 番号は自分の分だが、一覧に無い = 売上済み(正常)
        if not cand:                                                        # 番号が無い → 型式と個数だけで探す
            cand = [o for o in orders if supkey(o["sup"]) == fsup] if fsup else orders; how = "型式と個数"   # どの仕入先のファイルか分かっていれば、その仕入先の注文だけから探す
        scored = sorted(((sim(a, o), o) for o in cand), key=lambda x: -x[0])
        best = [x for x in scored if x[0] >= (0.6 if how == "注番" else 0.85)]
        if how == "注番" and a.get("nomodel") and len(cand) == 1:                 # 書類から注番だけ読めた(型式は読めず)→ 注番で結ぶ(目で確認の印つき)
            o = cand[0]
            hit[id(o)] = dict(a, model=a["model"] or "(型式は読めず)", how="注番(型式は読めず)", score=0.0, qty_ok=True, sure=False, supdiff=False, numodd=False)
            st_["hit"] += 1; a["cat"] = "hit"; a["no"] = o["no"]; continue
        if how == "注番" and not best and len(cand) >= 1: odd.append((a, cand)); continue     # 注番は一覧にあるのに、型式が合わない → あとで見る(仕入先が、何品目かを1つの注番にまとめて書くことがある)
        if not best: miss.append(a); st_["miss"] += 1; continue
        top = [x for x in best if x[0] >= best[0][0] - 0.001]
        if len(top) > 1:
            q = [x for x in top if a["qty"] is not None and x[1]["qty"] == a["qty"]]
            if len(q) >= 1: top = q
        if len(top) > 1 and how != "注番": miss.append(a); st_["miss"] += 1; continue       # 番号なしで、ひとつに決まらないものは、結ばない
        sc, o = top[0]
        rec = dict(a, how=how, score=sc, qty_ok=(a["qty"] is None or o["qty"] is None or a["qty"] == o["qty"]),
                   sure=(sc >= 1.0 and mkey(o["model"]) in mp.get(mkey(a["model"]), ())) or (how == "注番" and sc >= 0.85) or (how == "注番" and sc >= 0.6 and len(nos) == 1 and len(byno.get(nos[0], [])) == 1))
        rec["numodd"] = how == "注番" and sc < 0.6          # 注番は一覧にあるが、型式がまるで違う(仕入先が、注番を書き間違えた疑い)
        rec["supdiff"] = bool(fsup and o["sup"] and supkey(o["sup"]) != fsup)      # このファイルの仕入先と、注文の仕入先が違う
        rec["dupsup"] = how != "注番" and any(supkey(x["sup"]) != supkey(o["sup"]) and (a["qty"] is None or x["qty"] is None or a["qty"] == x["qty"]) and sim(a, x) >= 0.85 for x in orders)   # 注番が無く、同じ型式を、ほかの仕入先にも注文している → 要確認
        if how != "注番" and fsup and sc >= 0.85 and len(top) == 1 and rec["qty_ok"] and not rec["dupsup"]: rec["sure"] = True      # 注番は無いが、会社が分かっていて、型式も個数も、ひとつに決まる
        if rec["supdiff"] or rec["dupsup"] or (how != "注番" and not fsup and not (sc >= 1.0 and mkey(o["model"]) in mp.get(mkey(a["model"]), ()))): rec["sure"] = False
        hit[id(o)] = rec; st_["hit"] += 1; a["cat"] = "hit"; a["no"] = o["no"]
        if how != "注番": loose.append(rec)
    # 注番は一覧にあるのに、型式が合わなかった回答: 同じ仕入先の、まだ回答の無い注文から、型式(と個数)が同じものを探す。いくつもあれば、書かれていた注番にいちばん近い番号のもの
    def _n(x):
        try: return int(x)
        except Exception: return 0
    for a, cand in odd:
        st_ = stat[a["file"]]; base = cand[0]; supk = (fs.get(a["file"]) or {}).get("key") or supkey(base["sup"])
        c = [o for o in orders if id(o) not in hit and supkey(o["sup"]) == supk and sim(a, o) >= 0.6 and (a["qty"] is None or o["qty"] is None or o["qty"] == a["qty"])]
        kk = lambda o: (-sim(a, o), abs(_n(o["no"]) - _n(base["no"])))      # 型式がいちばん近いもの。同じなら、書かれていた注番に、いちばん近い番号のもの
        c.sort(key=kk)
        if c and (len(c) == 1 or kk(c[0]) < kk(c[1])):
            o = c[0]
            hit[id(o)] = dict(a, how="型式と個数(注番は、まとめて1つだけ書かれていた)", score=sim(a, o), qty_ok=True, sure=False, supdiff=False, numodd=False, numrep=True)
        elif len(cand) == 1 and id(base) not in hit:        # 探しても無い → 書かれていた注番の注文に、赤い印つきで結ぶ(その注文に、ちゃんと合う回答が来ていれば、上書きしない)
            o = base
            hit[id(o)] = dict(a, how="注番", score=sim(a, o), qty_ok=(a["qty"] is None or o["qty"] is None or a["qty"] == o["qty"]), sure=False, supdiff=False, numodd=True)
        else:
            miss.append(a); st_["miss"] += 1; continue
        st_["hit"] += 1; a["cat"] = "hit"; a["no"] = o["no"]
    # 注番が一覧に無い回答(売上済みのはず)を、もう一度 見る: 仕入先が注番を書き間違えただけなら、まだ回答の無い注文の中に、型式も個数も同じものが、ちょうど1つ あるはず
    for a in list(gone):
        fsup = (fs.get(a["file"]) or {}).get("key")
        if not (a["ans"] or a["st"]) or a["qty"] is None: continue
        c = [o for o in orders if id(o) not in hit and (not fsup or supkey(o["sup"]) == fsup) and o["qty"] == a["qty"] and sim(a, o) >= 0.85]
        if len(c) != 1: continue
        o = c[0]
        hit[id(o)] = dict(a, how="型式と個数(注番が一覧に無い)", score=sim(a, o), qty_ok=True, sure=False, supdiff=False, numodd=False, numgone=True)
        gone.remove(a); stat[a["file"]]["gone"] -= 1; stat[a["file"]]["hit"] += 1; a["cat"] = "hit"; a["no"] = o["no"]
    return hit, {"gone": gone, "other": other, "miss": miss, "fs": fs, "stat": stat}


KEEP_DAYS = 14   # 仕入先の回答ファイルを、残す日数(中身は帳面に写してあるので、古いものは消す。いちばん新しい1つは、消さない)


def _learn(mp, amodel, omodel):
    ka, ko = mkey(amodel), mkey(omodel)
    if ka and ko and ka != ko and ko not in mp.setdefault(ka, []): mp[ka].append(ko)


ORD = {}   # ファイル名 → (並べる時刻, 決め方, 決めきれなかったか)。照合のたびに作り直す


def _order_files(ad, orders, answers):
    """回答ファイルの、古い・新しいの順を決める。同じ仕入先のファイル同士で:
    ①全部のファイル名に日付があれば、それ ②そうでなければ、日時(Excelの保存日時 → 更新日時)③日時が同じ(1分以内)なら、中身(いちばん新しい手配日 → いちばん大きい注番)。
    中身を先にしないのは、新しいファイルから行が消えると(出荷済みなど)、中身の手がかりが逆を向くことがあるため(試験で確かめた)。
    日時と中身が食い違うときは、日時を採って『確かめてください』と知らせる。中身も日時も同じなら『決めきれない』と知らせる"""
    fs = file_sups(orders, answers); out = {}; clue = {}
    for a in answers:
        c = clue.setdefault(a["file"], ["", 0])
        if a.get("od") and a["od"] > c[0]: c[0] = a["od"]
        nos = order_nos(a["ono"])[1]
        if nos:
            try: c[1] = max(c[1], int(nos[-1]))
            except Exception: pass
    for f in {a["file"] for a in answers}:
        t, how = fdate(os.path.join(ad, f)); out[f] = (t, how, False)
    groups = {}
    for f, s_ in fs.items(): groups.setdefault(s_["key"], []).append(f)
    for fl in groups.values():
        if len(fl) < 2 or all(out[f][1] == "ファイル名の日付" for f in fl): continue
        cl = lambda f: tuple(clue.get(f, ["", 0]))
        srt = sorted(fl, key=lambda f: out[f][0]); cls = [[srt[0]]]      # まず、日時の順。日時が同じ(1分以内)ものを、ひとかたまりにする
        for f in srt[1:]:
            if out[f][0] - out[cls[-1][-1]][0] < 60: cls[-1].append(f)
            else: cls.append([f])
        final = []
        for c in cls:
            if len(c) > 1:                                               # かたまりの中は、中身(手配日 → 注番)で決める。中身も同じなら、決めきれない
                t0 = min(out[f][0] for f in c)
                for k, f in enumerate(sorted(c, key=cl)):
                    tie = any(g != f and cl(g) == cl(f) for g in c)
                    out[f] = (t0 + k * 0.001, out[f][1] if tie else "中身(手配日・注番の新しさ)", "tie" if tie else False)
                c = sorted(c, key=lambda f: out[f][0])
            final += c
        for a, b in zip(final, final[1:]):                               # 日時は b が新しいのに、中身は a のほうが新しそう → 日時を採るが、知らせる
            if not out[b][2] and cl(a) > cl(b) and cl(b) != ("", 0) and out[b][0] - out[a][0] >= 60: out[b] = (out[b][0], out[b][1], "odd")
    return out


def fdate(path):
    """回答ファイルの『いつのものか』→ (時刻, 決め方)。①ファイル名の日付(20261203・2026-12-03・261203)②Excel の中の保存日時 ③ファイルの更新日時 の順。
    アプリに入れた順番では決めない(3回分をまとめて入れても、古い・新しいを取り違えないため)"""
    try: mt = os.path.getmtime(path)
    except Exception: mt = 0
    b = nf(os.path.splitext(os.path.basename(path))[0])
    for m in list(re.finditer(r"(?<!\d)(20\d\d)[-_./年]?(\d{1,2})[-_./月]?(\d{1,2})(?!\d)", b)) + list(re.finditer(r"(?<!\d)(\d\d)(\d\d)(\d\d)(?!\d)", b)):
        try:
            y = int(m.group(1)); y = y + 2000 if y < 100 else y
            d = datetime.datetime(y, int(m.group(2)), int(m.group(3)))
            if 2015 <= y <= 2099: return d.timestamp() + (mt % 86400) / 100000.0, "ファイル名の日付"
        except Exception: pass
    if path.lower().endswith((".xlsx", ".xlsm")):
        try:
            import zipfile
            with zipfile.ZipFile(path) as z: core = z.read("docProps/core.xml").decode("utf-8", "replace")
            m = re.search(r"<dcterms:modified[^>]*>([^<]+)<", core)
            if m:
                d = datetime.datetime.fromisoformat(m.group(1).strip().replace("Z", "+00:00"))
                if d.year >= 2015: return d.timestamp(), "Excelの保存日時"
        except Exception: pass
    return mt, "ファイルの更新日時"


KEEP_GEN = 3     # 仕入先ごとに、残す回答ファイルの数(新しい順。4つ目からは、古いものが消える)


def _prune(ad, today, fs_of=None):
    """仕入先ごとの棚: その仕入先のファイルは、新しい順に KEEP_GEN 個だけ残す。どの仕入先か分からないファイルは、KEEP_DAYS 日で片づける(いちばん新しい1つは残す)"""
    try:
        fs = sorted((os.path.join(ad, f) for f in os.listdir(ad)), key=lambda p: ORD.get(os.path.basename(p), fdate(p))[0])
    except Exception: return []
    out, fs_of, shelf, rest = [], fs_of or {}, {}, []
    for p in fs:
        k = (fs_of.get(os.path.basename(p)) or {}).get("key") or (("名前:" + fstem(p)) if len(fstem(p)) >= 2 else "")   # 会社が決まらないファイルは、ファイル名の芯で棚を分ける
        if k: shelf.setdefault(k, []).append(p)
        else: rest.append(p)
    kill = [p for L in shelf.values() for p in L[:-KEEP_GEN]] + [p for p in rest if p != fs[-1] and time.time() - os.path.getmtime(p) > KEEP_DAYS * 86400]
    for p in kill:
        try: os.remove(p); out.append(os.path.basename(p))
        except Exception: pass
    return out


def _shelves(ad, answers, fs_of, old, nos_now):
    """仕入先ごとの棚を作る。棚ごとに: 届いたファイル(新しい順に3つ)・いちばん新しいファイルと、その前のファイルの違い(消えた行)"""
    old = old or {}; out = {}; byfile = {}
    for a in answers:
        if a.get("cat") != "other": byfile.setdefault(a["file"], []).append(a)
    groups = {}
    for f, s_ in fs_of.items(): groups.setdefault(s_["key"], {"name": s_["name"], "files": [], "stems": set()})["files"].append(f)
    for f in {a["file"] for a in answers} - set(fs_of):       # 会社が決まらないファイル: ファイル名の芯(『三菱納期(2)』→『三菱』)ごとに棚を作る。同じ名前で届くファイルどうしを、前回・今回として比べられる
        if len(fstem(f)) >= 2: groups.setdefault("名前:" + fstem(f), {"name": f"(会社は未定)ファイル名「{fstem(f)}」", "files": [], "stems": set(), "noname": True})["files"].append(f)
    for g in groups.values(): g["stems"] = sorted({fstem(f) for f in g["files"] if len(fstem(f)) >= 2})
    for k, g in groups.items():
        def mt(f): return ORD.get(f, fdate(os.path.join(ad, f)))[0]
        fl = sorted(g["files"], key=mt, reverse=True); new = fl[0]
        sig = f"{new}|{int(mt(new))}"
        rows = {f'{a["ono"]}|{mkey(a["model"])}': {"cur": a["ans"] or a["ans_s"] or a["st"] or "", "no": a.get("no", ""), "model": a["model"], "ono": a["ono"]} for a in byfile.get(new, [])}
        o = old.get(k) or {}
        if o.get("sig") == sig: prev_rows, dropped = o.get("prev_rows") or {}, None      # 同じファイルのまま(新しいのは届いていない)
        else: prev_rows = o.get("rows") or {}
        dropped = [dict(v, key=kk) for kk, v in prev_rows.items() if kk not in rows and v.get("no") in nos_now]   # 前のファイルには在ったのに、今回のファイルから消えた(注文は、まだ残っている)
        gens = [{"file": f, "at": time.strftime("%Y-%m-%d", time.localtime(mt(f))), "by": ORD.get(f, fdate(os.path.join(ad, f)))[1], "tie": ORD.get(f, (0, "", False))[2] or "", "n": len(byfile.get(f, []))} for f in fl[:KEEP_GEN]]
        out[k] = {"name": g["name"], "sig": sig, "rows": rows, "prev_rows": prev_rows, "gens": gens, "dropped": dropped, "stems": g["stems"], "noname": bool(g.get("noname"))}
    for k, o in old.items():                      # 今回ファイルが入っていない仕入先の棚も、消さない
        if k not in out: out[k] = dict(o, absent=True)
    return out


def ack(vdir, nos, on=True):
    """『確認した』を押した注文: 赤枠を消す(外したら戻す)。そのとき結ばれていた型式の書き方も、覚える"""
    lp = os.path.join(vdir, "_last_nr.json")
    try:
        with open(lp, encoding="utf-8") as f: last = json.load(f)
    except Exception: return 0
    book, mp, info, n = last.get("book") or {}, last.setdefault("map", {}), last.get("info") or {}, 0
    for no in nos:
        b = book.get(no)
        if not b: continue
        if not on and not b.get("chg"): continue
        b["ack"] = bool(on); n += 1
        pk = (b.get("a") or {}).get("pk")
        if pk and on: last.setdefault("pins", {})[pk] = {"no": no, "cands": (last.get("rowc") or {}).get(pk)}        # 『確認した』= この行は、この注文で合っている → 次からは、要確認を出さずに結ぶ
        if on and (b.get("a") or {}).get("model") and (info.get(no) or {}).get("model"): _learn(mp, b["a"]["model"], info[no]["model"])
    if n:
        with open(lp, "w", encoding="utf-8") as f: json.dump(last, f, ensure_ascii=False)
    return n


def _manual_mem(vdir):
    try:
        with open(os.path.join(vdir, "_manual.json"), encoding="utf-8") as f: m = json.load(f)
        return m if isinstance(m, dict) else {}
    except Exception: return {}


def manual(vdir, no, date, fin=None, src=""):
    """電話・手書きのFAX・メールで聞いた回答の日付を、人が入れる(date が空なら、消す)。→ (ISO, 表記) / None
    fin=True/False なら、日付は触らず『作業完了の連絡あり』の印だけを付ける・外す。src = どこから(『メール 12/4 ○○』など。本文は入れない)"""
    no = nf(no)
    if not no or not os.path.isdir(vdir): return None
    m = _manual_mem(vdir); e = dict(m.get(no) or {}); d, ds = "", ""
    if fin is None:
        d, ds = parse_date(date) if nf(date) else ("", "")
        if nf(date) and not d: return None
        for k in ("ans", "ans_s", "at", "src"): e.pop(k, None)
        if d: e.update(ans=d, ans_s=ds, at=datetime.date.today().isoformat(), src=nf(src)[:80])
    elif fin: e["fin"] = datetime.date.today().isoformat(); e["fin_src"] = nf(src)[:80]
    else: e.pop("fin", None); e.pop("fin_src", None)
    if e: m[no] = e
    else: m.pop(no, None)
    with open(os.path.join(vdir, "_manual.json"), "w", encoding="utf-8") as f: json.dump(m, f, ensure_ascii=False)
    return (d, ds)


def _kyo_mem(vdir):
    try:
        with open(os.path.join(vdir, "_kyo.json"), encoding="utf-8") as f: m = json.load(f)
    except Exception: m = {}
    m.setdefault("skip", {}); m.setdefault("seen", {})
    return m


def kskip(vdir, kno, on=True):
    """京セラの番号 kno を『私の担当ではない』と覚える(on=False で取り消す)。次に同じ番号が督促に出ても、担当外として下げる"""
    kno = re.sub(r"\D", "", str(kno or ""))
    if not _KNO.fullmatch(kno) or not os.path.isdir(vdir): return False
    m = _kyo_mem(vdir)
    if on: m["skip"][kno] = datetime.date.today().isoformat()
    else: m["skip"].pop(kno, None)
    with open(os.path.join(vdir, "_kyo.json"), "w", encoding="utf-8") as f: json.dump(m, f, ensure_ascii=False)
    return True


def pin(vdir, pk, no):
    """『要確認』への答え: この回答の行(目印 pk)は、受注No no の注文。no が空なら、覚えたものを消す"""
    lp = os.path.join(vdir, "_last_nr.json")
    try:
        with open(lp, encoding="utf-8") as f: last = json.load(f)
    except Exception: return False
    no = nf(no); pins = last.setdefault("pins", {})
    if not pk: return False
    if not no: pins.pop(pk, None)
    elif no in (last.get("info") or {}):
        pins[pk] = {"no": no, "cands": (last.get("rowc") or {}).get(pk)}
        bk = last.get("book") or {}
        for n in [n for n, b in bk.items() if n != no and (b.get("a") or {}).get("pk") == pk]: bk.pop(n)   # 付け替え前の注文に残っている、同じ回答は消す
    else: return False
    with open(lp, "w", encoding="utf-8") as f: json.dump(last, f, ensure_ascii=False)
    return True


def forget(vdir, name, roles=("受注一覧", "納期回答")):
    """『仕入先ごと』の1つの棚だけを、まっさらに戻す: その会社(または、その名前)の回答ファイル・覚えた回答・人が決めた結び方・覚えた名前を消す。
    ほかの会社の分・受注の一覧・型式の対応表には、触らない。→ 消したファイルの数(棚が無ければ -1)"""
    lp = os.path.join(vdir, "_last_nr.json")
    try:
        with open(lp, encoding="utf-8") as f: last = json.load(f)
    except Exception: return -1
    sups = last.get("sups") or {}
    k = next((kk for kk, v in sups.items() if v.get("name") == name or kk == name), None)
    if k is None: return -1
    sh = sups.pop(k); info = last.get("info") or {}; book = last.get("book") or {}
    files = {g.get("file") for g in (sh.get("gens") or [])}; stems = set(sh.get("stems") or [])
    if k.startswith("名前:"): stems.add(k[3:])
    else: stems |= {st for st, v in (last.get("alias") or {}).items() if v == k}
    ad = os.path.join(vdir, roles[1]); n = 0
    try:
        for f in os.listdir(ad):
            if f in files or (fstem(f) in stems and len(fstem(f)) >= 2):
                try: os.remove(os.path.join(ad, f)); n += 1
                except Exception: pass
    except Exception: pass
    for no in [no for no, b in book.items() if (not k.startswith("名前:") and supkey((info.get(no) or {}).get("sup") or "") == k) or (b.get("a") or {}).get("file") in files]: book.pop(no)
    last["pins"] = {pk: v for pk, v in (last.get("pins") or {}).items() if not (not k.startswith("名前:") and pk.startswith(k + "|"))}
    last["alias"] = {st: v for st, v in (last.get("alias") or {}).items() if v != k and st not in stems}
    last["prof"] = {sg: v for sg, v in (last.get("prof") or {}).items() if v != k}
    with open(lp, "w", encoding="utf-8") as f: json.dump(last, f, ensure_ascii=False)
    return n


def setsup(vdir, fname, sup):
    """『どの会社のファイルか分かりません』への答え: このファイルの名前を、その仕入先のものとして覚える"""
    lp = os.path.join(vdir, "_last_nr.json")
    try:
        with open(lp, encoding="utf-8") as f: last = json.load(f)
    except Exception: return False
    k, st = supkey(sup), fstem(fname)
    if len(st) < 2 or k not in {supkey((v or {}).get("sup") or "") for v in (last.get("info") or {}).values()}: return False
    last.setdefault("alias", {})[st] = k
    with open(lp, "w", encoding="utf-8") as f: json.dump(last, f, ensure_ascii=False)
    return True


def link(vdir, amodel, no):
    """『どの注文か決められなかった行』を、手で注文に結ぶ: 仕入先の書き方 ⇔ うちの型番 を、覚える(次の照合から効く)"""
    lp = os.path.join(vdir, "_last_nr.json")
    try:
        with open(lp, encoding="utf-8") as f: last = json.load(f)
    except Exception: return False
    om = ((last.get("info") or {}).get(nf(no)) or {}).get("model")
    if not om or not mkey(amodel): return False
    _learn(last.setdefault("map", {}), amodel, om)
    with open(lp, "w", encoding="utf-8") as f: json.dump(last, f, ensure_ascii=False)
    return True


_KNO = re.compile(r"(?<!\d)(\d{11})(?!\d)")


def _kyo_table(path):
    """京セラの Web-EDI から出した表(TSV・CSV・Excel)→ [{kno, want, want_s, name}]。見出しが分かればそれを使い、分からなければ、行ごとに 11けたの番号・日付・いちばん長い言葉を拾う"""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".tsv", ".txt"):
        raw = open(path, "rb").read(); txt = None
        for enc in ("utf-8-sig", "cp932", "utf-16"):
            try: txt = raw.decode(enc); break
            except Exception: continue
        if txt is None: txt = raw.decode("cp932", "replace")
        g = [ln.split("\t") if "\t" in ln else re.split(r",|\s{2,}", ln) for ln in txt.replace("\r", "").split("\n") if ln.strip()]
    else: g = grid(path)
    out = []; hc = {}
    for r in g:
        cells = [nf(c) for c in r]
        if not hc and any("番号" in c for c in cells) and not any(_KNO.fullmatch(c) for c in cells):      # 見出しの行
            for k, c in enumerate(cells):
                if "希望納期" in c or "納期" in c: hc["want"] = k                                      # 『希望納期(自)』『(至)』と並ぶときは、あとの方
                if ("品名" in c or "件名" in c) and "コード" not in c and "name" not in hc: hc["name"] = k
            continue
        kno = next((m.group(1) for c in cells for m in [_KNO.search(c)] if m), None)
        if not kno or kno.startswith("0"): continue
        ds = [parse_date(c) for c in cells]; ds = [d for d in ds if d[0]]
        want = parse_date(cells[hc["want"]]) if hc.get("want") is not None and hc["want"] < len(cells) and parse_date(cells[hc["want"]])[0] else (max(ds) if ds else ("", ""))
        nm = cells[hc["name"]] if hc.get("name") is not None and hc["name"] < len(cells) and cells[hc["name"]] else max((c for c in cells if not re.fullmatch(r"[\d\s./:,\-A-Za-z]*", c)), key=len, default="")
        out.append({"kno": kno, "want": want[0], "want_s": want[1], "name": nm})
    return out


def read_tokusoku(path):
    """京セラから来たもの(見積依頼の一覧 = Web-EDI の画面のスクショ・写真・TSV / 督促 = 『見積回答遅延一覧』のFAX・PDF)を読む:
    京セラの番号(11けた)と、その行の希望納期・品名を拾う。→ ([{kno, want, want_s, name, file, kind}], 知らせ)。kind = irai(見積依頼)/ tokusoku(督促)"""
    base = os.path.basename(path); out = []; seen = set(); notes = []
    if os.path.splitext(path)[1].lower() not in DOC_EXT:
        for it in _kyo_table(path):
            if it["kno"] not in seen: seen.add(it["kno"]); out.append(dict(it, file=base, kind="irai"))
        if not out: notes.append("京セラの番号(11けた)が、見つかりませんでした")
        return out, notes
    pages, notes = _page_segs(path)
    for sg in pages:
        if not sg: continue
        alltext = "".join(x[0] for x in sg); kind = "tokusoku" if any(w in alltext for w in ("遅延", "督促", "未回答")) else "irai"
        hs = sorted(x[4] - x[2] for x in sg); mh = hs[len(hs) // 2] or 10
        sg = sorted(sg, key=lambda x: ((x[2] + x[4]) / 2, x[1])); lines = []
        for x in sg:
            yc = (x[2] + x[4]) / 2
            if lines and abs(yc - lines[-1]["y"]) <= mh * 0.6: lines[-1]["segs"].append(x)
            else: lines.append({"y": yc, "segs": [x]})
        for L in lines:
            L["segs"].sort(key=lambda x: x[1]); text = " ".join(x[0] for x in L["segs"])
            for m in _KNO.finditer(text):
                kno = m.group(1)
                if kno in seen or kno.startswith("0"): continue
                seen.add(kno)
                ds = [d for x in L["segs"] for d in _doc_dates(x[0], datetime.date.today().year) if d[3]]
                d = max(ds, key=lambda d: d[0]) if ds else None       # 見積依頼の画面は『依頼日 … 希望納期』と並ぶ → あとの日付が、希望納期
                nm = max((x[0] for x in L["segs"] if not _KNO.search(x[0]) and not re.fullmatch(r"[\d\s./:,\-A-Za-z]+", x[0])), key=len, default="")
                out.append({"kno": kno, "want": d[0] if d else "", "want_s": d[1] if d else "", "name": nm, "file": base, "kind": kind})
    if not out: notes.append("京セラの番号(11けた)が、見つかりませんでした")
    return out, notes


def run(vdir, name=None, progress=None, cancel=None, roles=("受注一覧", "納期回答", "京セラ督促"), keep=True):
    out = {"vendor": name or os.path.basename(vdir), "pairs": [], "warnings": [], "seconds": 0}
    od, ad = os.path.join(vdir, roles[0]), os.path.join(vdir, roles[1])
    ofs = [os.path.join(od, f) for f in sorted(os.listdir(od))] if os.path.isdir(od) else []
    afs = sorted([os.path.join(ad, f) for f in os.listdir(ad)], key=lambda p: fdate(p)[0]) if os.path.isdir(ad) else []   # 古い順(あとのファイルが、新しい回答)
    dup = []
    if keep:                                              # 同じ中身のファイルを2回入れても、1つとして扱う(棚の3つを、同じもので埋めない)
        import hashlib
        seen = {}
        for p in list(afs):
            try:
                with open(p, "rb") as f: h = hashlib.sha1(f.read()).hexdigest()
            except Exception: continue
            if h in seen:
                try: os.remove(p); afs.remove(p); dup.append(os.path.basename(p))
                except Exception: pass
            else: seen[h] = p
    orders, answers, files = [], [], []
    for k, p in enumerate(ofs):
        try: r, notes = read_orders(p)
        except Exception as e: r, notes = [], [f"読めませんでした({type(e).__name__})"]
        orders += r
        for n in notes: out["warnings"].append(f"「{os.path.basename(p)}」: {n}")
    if not ofs: out["warnings"].append("受注の一覧(販売管理のCSV)が、入っていません")
    for k, p in enumerate(afs):
        if cancel and cancel(): break
        if progress: progress(len(ofs) + k + 1, len(ofs) + len(afs))
        try: r, notes = read_answers(p)
        except Exception as e: r, notes = [], [f"読めませんでした({type(e).__name__})"]
        answers += r; files.append({"file": os.path.basename(p), "n": len(r), "notes": [n for n in notes if not n.startswith("sig=")], "sig": next((n[4:] for n in notes if n.startswith("sig=")), "")})
        if not r:
            for n in notes: out["warnings"].append(f"「{os.path.basename(p)}」: {n}")
    today = datetime.date.today().isoformat()
    # 前回の結果(受注Noごとの、仕入先の回答)
    lp = os.path.join(vdir, "_last_nr.json"); last = None
    if keep:
        try:
            with open(lp, encoding="utf-8") as f: last = json.load(f)
        except Exception: last = None
    book = dict((last or {}).get("book") or {})
    if last is not None and "book" not in last:          # 前の版の帳面(回答だけ)を、引き継ぐ
        book = {n: {"cur": v, "ack": True} for n, v in (last.get("ans") or {}).items()}
    mp = {k: list(v) for k, v in ((last or {}).get("map") or {}).items()}
    ORD.clear(); ORD.update(_order_files(ad, orders, answers)); answers.sort(key=lambda a: ORD.get(a["file"], (0,))[0])   # 古い順(あとの行が、新しい回答)
    ALIAS.clear(); ALIAS.update((last or {}).get("alias") or {})
    PINS.clear(); PINS.update((last or {}).get("pins") or {})
    hit, ex = match(orders, answers, mp)
    rows = []; man = _manual_mem(vdir)
    for o in orders:
        a = hit.get(id(o))
        r = {k: o[k] for k in ("no", "tan", "cust", "model", "name", "qty", "sup", "ans", "ans_s", "want", "want_s", "due", "due_s", "cno", "dest", "asst", "memo")}
        r["a"] = None; r["flags"] = []; r["fin"] = (man.get(o["no"]) or {}).get("fin", "")
        if r["fin"]: r["flags"].append("FIN")             # 仕入先から『終わりました』の連絡があった(人が押した印)
        sup_ans = ""; sup_s = ""
        b = book.get(o["no"])
        if not a and b and b.get("a"):                    # 今回のファイルには無いが、前に届いた回答を、帳面が覚えている
            a = dict(b["a"], kept=True)
        mn = man.get(o["no"])
        if mn and mn.get("ans") and not (a and a.get("ans")):               # 人が入れた回答(電話・手書きのFAX)。ファイルから日付が読めた回答があれば、そちらを使う
            a = {"model": (a or {}).get("model", ""), "qty": (a or {}).get("qty"), "ans": mn["ans"], "ans_s": mn["ans_s"], "st": "", "file": (mn.get("src") or "手で入れた回答") + "(" + mn.get("at", "") + ")", "how": "手入力", "score": 1, "qty_ok": True, "sure": True,
                 "ono": (a or {}).get("ono", ""), "pk": (a or {}).get("pk"), "manual": True}
        if a:
            r["a"] = {k: a.get(k) for k in ("model", "qty", "ans", "ans_s", "st", "file", "how", "score", "qty_ok", "sure", "ono", "kept", "supdiff", "ocr", "numodd", "numgone", "numrep", "dupsup", "pinned", "pk", "reask", "dochow", "manual")}
            sup_ans, sup_s = a["ans"], (a["ans_s"] or a["st"])
        if a and sup_ans:
            if not o["ans"]: r["status"] = "NEW"            # 販売管理は空白 → 仕入先から回答あり(入れる)
            elif o["ans"] != sup_ans: r["status"] = "CHANGED"  # 販売管理の回答と、仕入先の最新が違う
            else: r["status"] = "SAME"
        elif o["ans"]: r["status"] = "HAVE"                  # 販売管理に回答あり(仕入先のファイルには、今回 載っていない)
        else: r["status"] = "NOANS"                          # 回答なし(仕入先のファイルにも無い、または『未定』)
        eff = sup_ans or o["ans"]
        if eff and o["want"] and eff > o["want"]: r["flags"].append("LATE")           # お客さんの希望日に、間に合わない
        if not eff and o["want"] and o["want"] < today: r["flags"].append("OVERDUE")   # 回答が無いまま、希望日を過ぎている
        if a and not a["sure"]: r["flags"].append("CHECK")                              # 結び方に自信が無い(型式の書き方が違う・番号なし)
        if a and not a["qty_ok"]: r["flags"].append("QTY")
        if a and a.get("supdiff"): r["flags"].append("SUPDIFF")
        if a and a.get("numodd"): r["flags"].append("NUMODD")
        if a and a.get("numgone"): r["flags"].append("NUMGONE")
        if a and a.get("numrep"): r["flags"].append("NUMREP")
        if a and a.get("dupsup"): r["flags"].append("DUPSUP")
        if a and a.get("pinned"): r["flags"].append("PINNED")
        if a and a.get("reask") and not a.get("kept"): r["flags"].append("REASK")
        if a and a.get("ocr") and not a.get("kept"): r["flags"].append("OCR")
        key = o["no"]; cur = sup_ans or sup_s or ""
        if last is not None and b is None and key not in (last.get("nos") or []): r["flags"].append("NEWORDER")      # 前回は無かった注文
        if a and not a.get("manual"):                     # 人が入れた回答は、帳面(前回との違い)には入れない。消したら、すぐ『回答なし』に戻る
            nb = dict(b or {})
            if (b or {}).get("cur", "") != cur:            # 仕入先の回答が、変わった・新しく来た → 『確認した』を押すまで、赤枠のまま
                if b is not None: nb["hist"] = ((b.get("hist") or []) + [{"v": b.get("cur", ""), "to": b.get("chg", "")}])[-3:]   # 前の回答を、3回分まで覚える
                nb.update(prev=(b or {}).get("cur", ""), chg=today, ack=(last is None or (not cur and not (b or {}).get("cur"))))
            nb["cur"] = cur
            nb["a"] = {k: r["a"][k] for k in ("model", "qty", "ans", "ans_s", "st", "file", "how", "score", "qty_ok", "sure", "ono", "pk")}
            book[key] = nb
            if not nb.get("ack", True): r["flags"].append("UPDATED")
            r["a"]["prev"] = nb.get("prev", ""); r["a"]["chg"] = nb.get("chg", ""); r["a"]["hist"] = nb.get("hist") or []
            if a.get("how") == "注番" and a.get("sure") and a.get("score", 0) < 1 and len(order_nos(a.get("ono") or "")[1]) == 1:
                _learn(mp, a["model"], o["model"])        # 注番がぴったり1件で結べた書き方は、覚える
        rows.append(r)
    order_ = {"NEW": 0, "CHANGED": 1, "NOANS": 2, "SAME": 3, "HAVE": 4}
    rows.sort(key=lambda r: (order_[r["status"]], r["want"] or "9999", r["sup"], r["no"]))
    done_since = []
    if last is not None:
        nos_now = {o["no"] for o in orders}
        done_since = [{"no": n, **(last.get("info", {}).get(n) or {})} for n in (last.get("nos") or []) if n not in nos_now]
    prof = dict((last or {}).get("prof") or {})          # ファイルの形(見出しの並び)ごとに、どの仕入先のものだったかを覚える
    for f in files:
        f["sup"] = ex["fs"].get(f["file"]); f["stat"] = ex["stat"].get(f["file"], {"hit": 0, "other": 0, "gone": 0, "miss": 0})
        f["sum_ok"] = sum(f["stat"].values()) == f["n"]
        known = prof.get(f.get("sig") or "")
        f["first"] = bool(f["n"]) and known is None
        f["sup_changed"] = bool(known and f["sup"] and known != f["sup"]["key"])
        if f.get("sig") and f["sup"]: prof[f["sig"]] = f["sup"]["key"]
        f["name_was"] = ""
        if f["sup"] and f["sup"]["by"] in ("注番", "型式") and len(fstem(f["file"])) >= 2:
            old = ALIAS.get(fstem(f["file"]))
            if old and old != f["sup"]["key"]:               # いつもは別の会社のファイルに付いている名前 → 中身を採るが、知らせる。覚えは書き換えない(同じ名前の、いつもの会社のファイルまで、引きずられないように)
                f["name_was"] = next((o["sup"] for o in orders if supkey(o["sup"]) == old), old)
            else: ALIAS[fstem(f["file"])] = f["sup"]["key"]  # 中身から会社が決まったファイルの名前を、覚える
    nos_keep = {o["no"] for o in orders}
    shelves = _shelves(ad, answers, ex["fs"], (last or {}).get("sups"), nos_keep)
    removed = _prune(ad, today, ex["fs"]) if (keep and orders and answers) else []
    if keep and orders:
        try:
            with open(lp, "w", encoding="utf-8") as f:
                json.dump({"at": time.strftime("%Y-%m-%d %H:%M"), "nos": [o["no"] for o in orders],
                           "book": {n: v for n, v in book.items() if n in nos_keep}, "map": mp, "prof": prof, "sups": shelves, "alias": dict(ALIAS), "pins": {k: v for k, v in PINS.items() if isinstance(v, dict) and v.get("no") in nos_keep}, "rowc": dict(ROWC),
                           "info": {o["no"]: {"model": o["model"], "cust": o["cust"], "sup": o["sup"]} for o in orders}}, f, ensure_ascii=False)
        except Exception: pass
    # 京セラの督促: 京セラの番号で、受注(客先注番)を引く → 担当分かどうかと、いまの段階
    kyo, kfiles = [], []
    kd = os.path.join(vdir, roles[2]) if len(roles) > 2 else ""
    if kd and os.path.isdir(kd):
        bycno = {}; km = _kyo_mem(vdir); td = datetime.date.today().isoformat(); n0 = len(km["seen"])
        for r in rows:
            for k in _KNO.findall(re.sub(r"[^\d]", " ", r["cno"] or "")): bycno.setdefault(k, []).append(r)
        seenk = set()
        for f in sorted(os.listdir(kd), key=lambda f: fdate(os.path.join(kd, f))[0], reverse=True):
            try: items, kn = read_tokusoku(os.path.join(kd, f))
            except Exception as e: items, kn = [], [f"読めませんでした({type(e).__name__})"]
            kfiles.append({"file": f, "n": len(items), "notes": kn})
            for it in items:
                if it["kno"] in seenk: continue
                seenk.add(it["kno"]); mine = bycno.get(it["kno"], [])
                first = km["seen"].setdefault(it["kno"], td)
                kyo.append(dict(it, mine=bool(mine), skip=(not mine and it["kno"] in km["skip"]), first=first, orders=[{"no": r["no"], "tan": r["tan"], "asst": r["asst"], "memo": r["memo"], "sup": r["sup"], "model": r["model"], "qty": r["qty"], "status": r["status"], "want_s": r["want_s"],
                                                                "ans_s": ((r["a"] or {}).get("ans_s") or (r["a"] or {}).get("st") or r["ans_s"] or "")} for r in mine]))
        if keep and len(km["seen"]) != n0:
            try:
                with open(os.path.join(vdir, "_kyo.json"), "w", encoding="utf-8") as f: json.dump(km, f, ensure_ascii=False)
            except Exception: pass
    cnt = {k: sum(1 for r in rows if r["status"] == k) for k in order_}
    cnt["LATE"] = sum(1 for r in rows if "LATE" in r["flags"]); cnt["OVERDUE"] = sum(1 for r in rows if "OVERDUE" in r["flags"]); cnt["UPDATED"] = sum(1 for r in rows if "UPDATED" in r["flags"])
    out["nr"] = {"rows": rows, "count": cnt, "files": files, "n_orders": len(orders), "n_answers": len(answers), "other": ex["other"],
                 "gone": [{k: a[k] for k in ("ono", "model", "qty", "ans_s", "st", "file")} for a in ex["gone"]],
                 "miss": [{k: a.get(k) for k in ("ono", "model", "qty", "ans_s", "st", "file", "pk")} for a in ex["miss"]],
                 "sup_names": sorted({o["sup"] for o in orders if o["sup"]}), "kyo": kyo, "kfiles": kfiles,
                 "last_at": (last or {}).get("at", ""), "done_since": done_since, "today": today, "removed": removed, "dup": dup,
                 "sups": [{"name": v["name"], "stems": v.get("stems") or [], "noname": bool(v.get("noname")), "gens": v.get("gens") or [], "dropped": v.get("dropped") or [], "absent": bool(v.get("absent")),
                           "noans": sum(1 for r in rows if r["status"] == "NOANS" and supkey(r["sup"]) == k), "orders": sum(1 for r in rows if supkey(r["sup"]) == k)} for k, v in shelves.items()], "n_map": sum(len(v) for v in mp.values())}
    return out
