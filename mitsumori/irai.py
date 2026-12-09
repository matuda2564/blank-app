# -*- coding: utf-8 -*-
"""見積の依頼先の提案。
目的: 部品のリスト(京セラの見積依頼など)を入れると、過去の受注・発注の記録(販売管理の『受注検索』の一覧)から、
      部品ごとに『どの仕入先に見積を頼めばよいか』の候補を出す。
探す順番(上ほど確か):
 ①同じ型式   … 前に同じ型式を、どこから仕入れたか
 ②似た型式   … 型式の頭(品番の本体)が同じ・かたまりが大きく重なる型式を、どこから仕入れたか
 ③同じメーカー … そのメーカーの品物を、どこから仕入れたか(型式は違う)
 ④履歴なし   … 過去の記録に手がかりが無い(新しい依頼先を、人が探す)
候補の並べ方: 回数が多い順。同じなら、最後に仕入れた日が新しい順。直近180日の回数は2倍に数える(今も付き合いがある先を上に)。
本物の記録は、利用者のパソコンの中だけで読む(リポジトリには入れない。試験は作り物のデータだけ)。"""
import os, re, json, time, datetime, zipfile, tempfile, shutil, bisect
from collections import defaultdict
import nr_match as N

nf, mkey, mtokens, msim, supkey, parse_date = N.nf, N.mkey, N.mtokens, N.msim, N.supkey, N.parse_date

# 見出しの言葉(左ほど優先)。完全一致を先に探し、無ければ『含む』で探す
HIST_COLS = {
    "no": ("受注No", "受注番号", "発注No", "発注番号", "伝票No", "伝票番号"),
    "model": ("型番", "型式", "品番", "商品コード"),
    "mmodel": ("ﾒｰｶｰ型番", "メーカー型番"),
    "name": ("品名", "商品名", "品目"),
    "sup": ("仕入先名", "仕入先", "発注先名", "発注先", "仕入れ先"),
    "supcd": ("仕入先CD", "仕入先コード", "仕入先ｺｰﾄﾞ", "仕入先No"),
    "maker": ("ﾒｰｶｰ", "メーカー", "メーカー名", "ﾒｰｶｰ名"),
    "date": ("受注日", "発注日", "受注年月日", "発注年月日", "伝票日付", "仕入日", "入力日", "日付"),
    "cust": ("得意先名", "得意先", "客先"),
    "qty": ("受注数", "発注数", "数量"),
    "cost": ("仕入単価", "発注単価", "原単価", "原価"),
    "price": ("受注単価", "売単価"),
    "gross": ("粗利金額", "粗利"),
    "prog": ("進捗", "状態"),
}
SKIP_PROG = ("削除", "打切", "取消", "キャンセル")   # 取り消した注文は、仕入れていないので数えない
SUPGUESS = set()   # SUPMAP のうち、納期回答のファイル名から推し量った名前(受注検索の『仕入先名』の列が来たら、そちらで上書きする)
SUPMAP = {}   # 仕入先CD → 名前(仕入先の一覧・名前の列がある記録から覚える。画面で付けた名前も、ここに入る)
REQ_COLS = {
    "model": ("型番", "型式", "品番", "部品番号", "部品No", "商品コード"),
    "name": ("品名", "商品名", "部品名", "品目", "名称"),
    "maker": ("ﾒｰｶｰ", "メーカー", "メーカー名", "ﾒｰｶｰ名", "製造元"),
    "qty": ("数量", "受注数", "個数", "員数"),
}
RECENT_DAYS = 180
TOPN = 3


def _cell(c):
    return re.sub(r"[\s　]", "", nf(c))


def find_header(g, cols, need, scan=40):
    """見出しの行と、役割→列の番号。need の役割が全部そろった最初の行"""
    for i, r in enumerate(g[:scan]):
        cells = [_cell(c) for c in r]
        got, used = {}, set()
        for exact in (True, False):
            for role, ws in cols.items():
                if role in got: continue
                for w in ws:
                    w = _cell(w)
                    js = [j for j, c in enumerate(cells) if j not in used and c and ((c == w) if exact else (w in c and len(c) <= len(w) + 6))]
                    if js: got[role] = js[0]; used.add(js[0]); break
        if all(k in got for k in need): return i, got
    return None, None


def makerkey(s):
    """メーカー名を比べる形に((株)・空白を外す。カタカナの半角全角もそろう)"""
    return supkey(s)


_OCR = str.maketrans("OQDILZSB", "00011258")   # 画像の読み違いやすい文字(O/0・I/1・Z/2・S/5・B/8)を、同じにする


def ckey(model):
    """読み違い・書き違いに強い形: mkey のあと、紛らわしい英字を数字に寄せる"""
    return mkey(model).translate(_OCR)


def namekey(s):
    """品名を比べる形(空白・記号・全角半角の違いを無視)"""
    return re.sub(r"[\s\-‐ー－_/.,()・、。「」『』\[\]]", "", nf(s)).upper()


def dels(k):
    """1文字だけ抜いた形の一覧(1文字違いを、全部と比べずに見つけるため)"""
    return {k[:i] + k[i + 1:] for i in range(len(k))}


def head(model):
    """型式の頭(品番の本体): 'SY5120-5LZD-01' → 'SY5120'、'MSO-T10 2P' → 'MSOT10'(先頭が短い記号なら次とつなぐ)"""
    t = nf(model).upper()
    parts = [p for p in re.split(r"[\s\-‐ー－_/,()]+", t) if p]
    if not parts: return ""
    h = parts[0]
    if len(parts) > 1 and (len(h) <= 3 and not re.search(r"\d", h)): h += parts[1]
    return mkey(h)


# ---------- 過去の記録 ----------
ZIP_MAX_FILES, ZIP_MAX_BYTES = 2000, 1024 ** 3     # zip の中身の上限(件数・合計)。仕入リスト⇔請求書の zip と同じ歯止め


class Cancelled(Exception):
    pass


def _check(cancel):
    if cancel and cancel(): raise Cancelled()


def _expand(paths, exts=(".csv", ".xlsx", ".xlsm"), cancel=None, info=None):
    """zip は中の CSV・Excel を取り出す。→ (読むファイル, 片づける一時フォルダ)。
    一時フォルダは、作業フォルダ(REQ_ROOT。アプリの終了・起動で消える)の中に作る(途中で落ちても、OS の一時フォルダに残らない)。
    info(dict)を渡すと: src = 取り出したファイル → もとの zip / partial = 上限・壊れで全部は取り出せなかった zip / notes = 知らせ"""
    info = info if info is not None else {}
    info.setdefault("src", {}); info.setdefault("partial", set()); info.setdefault("notes", [])
    out, tmps = [], []
    try:
        for p in paths:
            if not p.lower().endswith(".zip"): out.append(p); continue
            td = tempfile.mkdtemp(prefix="irai_", dir=REQ_ROOT if REQ_ROOT and os.path.isdir(REQ_ROOT) else None); tmps.append(td)
            n_files = n_bytes = 0
            try:
                with zipfile.ZipFile(p) as z:
                    for zi in z.infolist():
                        _check(cancel)
                        if zi.is_dir(): continue
                        n_files += 1; n_bytes += zi.file_size
                        if n_files > ZIP_MAX_FILES or n_bytes > ZIP_MAX_BYTES:       # 中身が多すぎる・大きすぎる zip は、そこまでにする
                            info["partial"].add(p); info["notes"].append(f"{os.path.basename(p)}: 中身が多すぎるので、{ZIP_MAX_FILES}件・1GB までで止めました(残りは読んでいません)"); break
                        name = zi.filename
                        try:
                            if zi.flag_bits & 0x800 == 0: name = zi.filename.encode("cp437").decode("cp932")   # Windows の zip は、日本語名が cp932
                        except Exception: pass
                        base = os.path.basename(name.replace("\\", "/"))
                        if not base.lower().endswith(exts): continue
                        if zi.file_size > 300 * 1024 * 1024:
                            info["partial"].add(p); info["notes"].append(f"{os.path.basename(p)} の中の {base[-60:]}: 300MB を超えるので、読んでいません"); continue
                        safe = re.sub(r"[^0-9A-Za-z._一-龥ぁ-んァ-ヶｦ-ﾟー]", "_", base)[-80:]      # 名前は短くする(長すぎる名前で、止まらないように)
                        dst = os.path.join(td, f"{len(out):03d}_{safe}")
                        try:
                            with z.open(zi) as src, open(dst, "wb") as f: shutil.copyfileobj(src, f)
                        except Cancelled: raise
                        except Exception as e:
                            info["partial"].add(p); info["notes"].append(f"{os.path.basename(p)} の中の {base[-60:]}: 取り出せませんでした({type(e).__name__})")
                            try: os.remove(dst)
                            except OSError: pass
                            continue
                        out.append(dst); info["src"][dst] = p
            except Cancelled: raise
            except Exception as e:
                info["partial"].add(p); info["notes"].append(f"{os.path.basename(p)}: zip を開けませんでした({type(e).__name__}。パスワード付き・壊れた zip かもしれません)")
    except BaseException:
        for t in tmps: shutil.rmtree(t, ignore_errors=True)
        raise
    return out, tmps


HIST_MAX_ROWS = 3_000_000   # 1つのファイルから読む行の上限(これを超える一覧は、分けて入れてもらう)


def iter_grid(path):
    """表を1行ずつ読む(大きい CSV を、丸ごとメモリに載せない)。CSV は文字コードを頭の部分で決める / Excel は全部の行"""
    import csv as _csv
    if path.lower().endswith(".csv"):
        with open(path, "rb") as f: head = f.read(1 << 20)
        enc = "cp932"
        for e in ("utf-8-sig",):
            try: head[: len(head) - 4 if len(head) == 1 << 20 else len(head)].decode(e); enc = e; break
            except UnicodeDecodeError: pass
        _csv.field_size_limit(1 << 20)
        with open(path, encoding=enc, errors="strict" if enc.startswith("utf") else "replace", newline="") as f:   # UTF-8 と決めたのに途中で崩れたら、止めて知らせる(文字化けしたまま足さない)
            for r in _csv.reader(f): yield r
        return
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    try:
        for r in wb.worksheets[0].iter_rows(values_only=True): yield list(r)
    finally: wb.close()


def read_history(paths, cancel=None, per=None):
    """→ (行の一覧, 知らせ)。行 = {no, cd, model, mmodel, name, sup, maker, date, cust, qty, cost, file}。
    per(dict)を渡すと、もとのファイル(zip なら zip)ごとに 読めた行の数 / 全部は読めなかった印 を入れる"""
    xi = {}
    files, tmps = _expand(paths, cancel=cancel, info=xi)
    rows, notes, seen = [], list(xi["notes"]), set()
    per = per if per is not None else {}
    for p in paths: per[p] = {"n": 0, "partial": p in xi["partial"]}
    try:
        for p in files:
            _check(cancel)
            src = xi["src"].get(p, p); bn = os.path.basename(p)
            if p.startswith(tuple(tmps)): bn = bn[4:]       # zip から出したファイルは、頭の連番を外して見せる
            it = iter_grid(p); buf = []
            try:
                for r in it:
                    buf.append(r)
                    if len(buf) >= 40: break
            except Exception as e:
                notes.append(f"{bn}: 読めませんでした({type(e).__name__})"); per[src]["partial"] = True; continue
            hi, ix = find_header(buf, HIST_COLS, ("model",))
            if hi is not None and "sup" not in ix and "supcd" not in ix: hi = None
            if hi is None:
                try: g = buf + [r for _, r in zip(range(20000), it)]
                except Exception: g = buf
                if _learn_supmap(g): notes.append(f"{bn}: 仕入先の一覧として読みました(仕入先CD → 名前)"); per[src]["n"] += 1; continue
                notes.append(f"{bn}: 『型番』と『仕入先』の見出しが見つからないので、使いませんでした"); per[src]["partial"] = True; continue
            n0 = len(rows); nread = 0
            def body():
                yield from buf[hi + 1:]
                yield from it
            try:
                for r in body():
                    nread += 1
                    if nread > HIST_MAX_ROWS:
                        notes.append(f"{bn}: {HIST_MAX_ROWS:,}行を超えるので、そこまでにしました(期間を分けて入れてください)"); per[src]["partial"] = True; break
                    if nread % 20000 == 0: _check(cancel)
                    def c(k): return r[ix[k]] if k in ix and ix[k] < len(r) else ""
                    model, sup, cd = nf(c("model"))[:200], nf(c("sup"))[:100], nf(c("supcd"))[:40]
                    if "\ufffd" in model or "\ufffd" in sup:
                        if not per[src].get("bad"): notes.append(f"{bn}: 文字化けした行があります({nread}行目など)。ファイルは消さずに残しました"); per[src]["bad"] = True
                        per[src]["partial"] = True
                    if cd and sup and (cd not in SUPMAP or cd in SUPGUESS): SUPMAP[cd] = sup; SUPGUESS.discard(cd)   # 受注検索の『仕入先名』の列は、推し量った名前より確か
                    if not sup and cd: sup = "#" + cd           # 名前が無い記録は、仕入先CD で数える(名前は、あとで一覧から付ける)
                    if not model or not sup: continue
                    if any(w in nf(c("prog")) for w in SKIP_PROG): continue
                    cost = N.fnum(c("cost"))
                    if cost is None:                            # 仕入単価の列が無いときは、受注単価 − 粗利 ÷ 数量 で出す
                        pr, gr, q = N.fnum(c("price")), N.fnum(c("gross")), N.fnum(c("qty"))
                        if pr is not None and gr is not None and q: cost = round(pr - gr / q, 2)
                    no = nf(c("no"))[:40]
                    key = ("no", no, mkey(model), N.fnum(c("qty"))) if no else (mkey(model), supkey(sup), parse_date(c("date"))[0], nf(c("qty")), nf(c("cust")))
                    if key in seen: continue      # 同じ記録を2回入れても(期間が重なる一覧・入れ直し)、二重に数えない
                    seen.add(key)
                    rows.append({"no": no, "cd": cd, "model": model, "mmodel": nf(c("mmodel"))[:200], "name": nf(c("name"))[:200], "sup": sup, "maker": nf(c("maker"))[:100], "date": parse_date(c("date"))[0],
                                 "cust": nf(c("cust"))[:100], "qty": N.fnum(c("qty")), "cost": cost, "file": os.path.basename(p)})
            except Cancelled: raise
            except Exception as e:
                notes.append(f"{bn}: 途中で読めなくなりました({type(e).__name__}。{nread}行目まで)"); per[src]["partial"] = True
            per[src]["n"] += len(rows) - n0
            cols = "・".join(f"{k}={nf(buf[hi][v])}" for k, v in ix.items())
            notes.append(f"{bn}: {len(rows) - n0}行を読みました({cols})")
    finally:
        for t in tmps: shutil.rmtree(t, ignore_errors=True)
    learn_names({r["no"]: r["sup"] for r in rows if r["no"] and not r["sup"].startswith("#")}, rows)
    for r in rows:                                          # 仕入先CD だけの行に、分かった名前を付ける
        if r["sup"].startswith("#") and SUPMAP.get(r["sup"][1:]): r["sup"] = SUPMAP[r["sup"][1:]]
    nocd = len({r["sup"] for r in rows if r["sup"].startswith("#")})
    if nocd: notes.append(f"仕入先の名前が分からないものが {nocd}社あります(仕入先CD で出します)。販売管理の『仕入先の一覧』(仕入先CD と 仕入先名 の列)を、発注の記録の枠に一緒に入れると、名前で出ます")
    return rows, notes


def name_from_file(fn):
    """納期回答のファイル名から、仕入先の名前らしい部分: 『26.12.01丁商事納期回答テスト支店.pdf』→『丁商事』(『納期』『回答』より前・頭の日付を外す)"""
    b = clean_name(os.path.splitext(os.path.basename(fn))[0])
    if not re.search(r"納期|回答", b): return ""          # 『納期』『回答』の入った名前だけ(scan0042・IMG_0001 など、複合機の名前は使わない)
    b = re.split(r"納期|回答|注文|見積", b)[0]
    b = re.sub(r"^(\(\d[\d./\-]*\)|[\d.\-_/\s年月日])+", "", b).strip(" _-・")     # 頭の日付(『26.12.01』『(12/1)』)を外す。『(株)』は残す
    if b.count("(") > b.count(")"): b = b.rsplit("(", 1)[0].strip(" _-・")      # 閉じていない括弧は外す
    b = b.lstrip("=+-@")
    if len(supkey(b)) < 2: return ""                        # 『(株)』『株式会社』だけの名前は使わない
    return b if 2 <= len(b) <= 30 and not re.fullmatch(r"[\d\W_]+", b) and not re.match(r"(?i)(scan|img|image|doc|fax|re_|fw_)", b) else ""


_BLANKLIKE = set("\u034f\u115f\u1160\u3164\uffa0\u2800\u180e")


def clean_name(s):
    """名前に使えない文字を外す: 制御文字・書式文字(幅の無い文字・文字の向きを変える文字・ソフトハイフン・タグ文字)・私用/未定義の文字・字形の切り替え・見えない埋め字"""
    import unicodedata as _u
    out = []
    for ch in nf(s):
        cat = _u.category(ch)
        if cat in ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp") or ch in _BLANKLIKE: continue
        if "\ufe00" <= ch <= "\ufe0f" or "\U000e0100" <= ch <= "\U000e01ef": continue
        out.append(" " if cat == "Zs" else ch)
    return re.sub(r"\s+", " ", "".join(out)).strip()


def learn_from_answers(paths, rows, cancel=None, limit=40, seen=None):
    """『納期回答』のタブに入れた回答ファイル: 中の注番 → 受注No → 帳面の仕入先CD。ファイルの行の多くが同じ CD を指していれば、
    その CD の名前を、ファイル名から付ける(名前がまだ分からない CD だけ)。→ 付けた数"""
    cd_by_no = {r["no"]: r["cd"] for r in rows if r.get("no") and r.get("cd")}
    n = 0
    seen = seen if seen is not None else set()
    t_end = time.time() + 120                               # 1回の照合で、名前を覚えるのに使う時間は 2分まで(残りは次の照合で読む)
    for p in sorted(paths, key=lambda x: -os.path.getmtime(x) if os.path.exists(x) else 0)[:limit]:
        _check(cancel)
        nm = name_from_file(p)
        if not nm: continue
        try: sig = f"{os.path.basename(p)}|{os.path.getsize(p)}|{int(os.path.getmtime(p))}"
        except OSError: continue
        if sig in seen: continue                             # 一度読んだファイルは、読み直さない(FAX の読み取りは時間がかかる)
        if time.time() > t_end: break
        if p.lower().endswith(".pdf"):
            try:
                import fitz
                with fitz.open(p) as _d:
                    if len(_d) > 5: seen.add(sig); continue     # ページの多い PDF は、名前の手がかりにしない(回答書は1〜2ページ)
            except Exception: seen.add(sig); continue
        seen.add(sig)
        try: ans, _ = N.read_answers(p)
        except Exception: continue
        votes = defaultdict(int); tot = 0
        for a in ans:
            pre, nos = N.order_nos(a.get("ono") or "")
            for no in nos[:50]:
                cd = cd_by_no.get(no)
                if cd: votes[cd] += 1; tot += 1
        if not votes: continue
        cd, v = max(votes.items(), key=lambda kv: kv[1])
        taken = {supkey(x) for k, x in SUPMAP.items() if k != cd}
        if v >= 0.6 * tot and (v >= 2 or len(ans) == 1) and cd not in SUPMAP and supkey(nm) not in taken:     # 2行以上が同じ CD を指す(1行だけの回答書なら1行)   # 同じ名前が別の CD に付いていれば、付けない
            SUPMAP[cd] = nm; SUPGUESS.add(cd); n += 1
    return n


def learn_names(name_by_no, rows):
    """受注No が同じ行から、仕入先CD → 名前 を覚える(受注検索には CD しか無く、受注残の一覧には名前がある)"""
    n = 0
    for r in rows:
        nm = name_by_no.get(r.get("no"))
        if r.get("cd") and nm and r["cd"] not in SUPMAP: SUPMAP[r["cd"]] = nm; n += 1
    return n


def _learn_supmap(g):
    """仕入先の一覧(仕入先CD と 名前)なら、覚えて True"""
    hi, ix = find_header(g, {"cd": ("仕入先CD", "仕入先コード", "仕入先ｺｰﾄﾞ", "取引先CD", "ｺｰﾄﾞ", "コード", "CD"), "name": ("仕入先名", "仕入先略称", "取引先名", "仕入先", "名称", "略称")}, ("cd", "name"))
    if hi is None: return False
    n = 0
    for r in g[hi + 1:]:
        cd = nf(r[ix["cd"]]) if ix["cd"] < len(r) else ""; nm = nf(r[ix["name"]]) if ix["name"] < len(r) else ""
        if cd and nm: SUPMAP[cd] = nm; n += 1
    return n > 0


class History:
    def __init__(self, rows, today=None):
        self.rows = rows
        self.today = today or datetime.date.today().isoformat()
        self.by_key, self.by_head, self.by_maker = defaultdict(list), defaultdict(list), defaultdict(list)
        for r in rows:
            r["_k"], r["_h"] = mkey(r["model"]), head(r["model"])
            self.by_key[r["_k"]].append(r)
            mk = mkey(r.get("mmodel") or "")
            if mk and mk != r["_k"]: self.by_key[mk].append(r)   # メーカーの型番でも引けるように
            if r["_h"]: self.by_head[r["_h"]].append(r)
            if r["maker"]: self.by_maker[makerkey(r["maker"])].append(r)
        ds = sorted(r["date"] for r in rows if r["date"])
        self.span = (ds[0], ds[-1]) if ds else ("", "")
        self._mrank = {}
        self.by_ckey, self.by_name, self._del = defaultdict(set), defaultdict(list), None
        for kk, rs in self.by_key.items():
            self.by_ckey[ckey(rs[0]["model"])].add(kk)
        for r in rows:
            nk = namekey(r.get("name") or "")
            if len(nk) >= 3: self.by_name[nk].append(r)
        self.keys = sorted(self.by_key)                     # 型式の『頭が同じ』を、二分探索で速く引く
        self.by_tok = defaultdict(set)                      # 型式のかたまり → 型式(似た型式を、全部と比べずに探す)
        for kk, rs in self.by_key.items():
            for t in mtokens(rs[0]["model"]):
                if len(t) >= 3 and not t.isdigit(): self.by_tok[t].add(kk)

    def _recent(self, d):
        if not d: return False
        try: return (datetime.date.fromisoformat(self.today) - datetime.date.fromisoformat(d)).days <= RECENT_DAYS
        except ValueError: return False

    def rank(self, rs):
        """仕入先ごとにまとめて並べる"""
        g = {}
        for r in rs:
            k = supkey(r["sup"])
            a = g.setdefault(k, {"sup": r["sup"], "n": 0, "recent": 0, "last": "", "models": [], "costs": []})
            a["n"] += 1; a["recent"] += self._recent(r["date"])
            if r["date"] > a["last"]: a["last"], a["sup"] = r["date"], r["sup"]
            if len(a["models"]) < 3 and r["model"] not in a["models"]: a["models"].append(r["model"])
            if r["cost"] is not None: a["costs"].append((r["date"], r["cost"]))
        out = []
        for a in g.values():
            a["score"] = a["n"] + a["recent"]
            a["last_cost"] = max(a["costs"])[1] if a["costs"] else None
            a["models"] = a["models"][:3]; del a["costs"]
            out.append(a)
        out.sort(key=lambda a: (-a["score"], -a["n"], a["last"] and -int(a["last"].replace("-", "")) or 0, a["sup"]))
        return out

    def suggest(self, model, maker="", name="", ocr=False):
        """→ {level, label, cands[], maker_guess, note}"""
        k, h = mkey(model), head(model)
        same = list(self.by_key.get(k, [])) if k else []
        if k and not same:   # 書き方の違い(順番・抜け)だけの同じ型式
            tk = mtokens(model)
            for r in self.by_head.get(h, []):
                if mtokens(r["model"]) == tk: same.append(r)      # かたまりが全部同じで、順番だけ違う
        mg = maker or _major([r["maker"] for r in same if r["maker"]])
        if same: return self._out(1, "同じ型式", self.rank(same), mg, len(same))
        sim = [r for r in self.by_head.get(h, [])] if h and len(h) >= 3 else []
        if k and len(k) >= 4:
            near = set()
            i = bisect.bisect_left(self.keys, k)            # k で始まる型式(k の後ろに、記号や枝番が付いたもの)
            while i < len(self.keys) and self.keys[i].startswith(k) and len(near) < 2000: near.add(self.keys[i]); i += 1
            for j in range(4, len(k)):                      # k の頭の部分と同じ型式(記録のほうが、短く書かれている)
                if k[:j] in self.by_key: near.add(k[:j])
            for kk in near:
                rs = self.by_key[kk]
                if rs and rs[0]["_h"] != h: sim += rs
        if not sim and model:                               # かたまりを共有する型式だけと比べる(全部と比べると、遅い)
            cand = set()
            for t in set(mtokens(model)):
                if len(t) >= 3 and not t.isdigit() and len(self.by_tok.get(t, ())) <= 3000: cand |= self.by_tok.get(t, set())
            for kk in cand:
                rs = self.by_key[kk]
                if msim(model, rs[0]["model"]) >= 0.6: sim += rs
        mg = maker or _major([r["maker"] for r in sim if r["maker"]])
        if sim:
            if maker: sim = [r for r in sim if not r["maker"] or makerkey(r["maker"]) == makerkey(maker)] or sim
            return self._out(2, "似た型式", self.rank(sim), mg, len(sim), via=sorted({r["model"] for r in sim})[:3])
        nk, why = self.near(model) if ocr else ([], "")    # 画像から読んだ型式だけ(本物の記録で測ると、文字で打たれた型式では、1文字違いは別の品物だった。全体の当たりが 82.8%→82.1% に下がった)
        if nk:                                              # 1文字違い・読み違い: 同じ型式かもしれない(人が確かめる)
            rs = [r for kk in nk for r in self.by_key[kk]]
            if maker: rs = [r for r in rs if not r["maker"] or makerkey(r["maker"]) == makerkey(maker)] or rs
            return self._out(2, "似た型式", self.rank(rs), maker or _major([r["maker"] for r in rs if r["maker"]]), len(rs), note="⚠ " + why + "。型式が合っているか確かめてください", via=sorted({r["model"] for r in rs})[:3])
        nmk = namekey(name)
        if len(nmk) >= 3 and self.by_name.get(nmk) and (not k or len(k) < 4):     # 型番の無い品目(作業費・汎用品など): 同じ品名を仕入れた先
            rs = self.by_name[nmk]
            return self._out(2, "同じ品名", self.rank(rs), maker or _major([r["maker"] for r in rs if r["maker"]]), len(rs), note="型番が無いので、品名で探しました")
        mk = makerkey(maker) if maker else ""
        if mk and self.by_maker.get(mk):
            if mk not in self._mrank: self._mrank[mk] = self.rank(self.by_maker[mk])   # メーカーごとの並べ方は、何度も使うので覚えておく
            return self._out(3, "同じメーカー", self._mrank[mk], maker, len(self.by_maker[mk]))
        if mk:   # メーカー名の書き方違い(『三菱電機』と『三菱』)
            hits = [r for kk, rs in self.by_maker.items() if kk and (kk in mk or mk in kk) and min(len(kk), len(mk)) >= 2 for r in rs]
            if hits: return self._out(3, "同じメーカー", self.rank(hits), maker, len(hits))
        return {"level": 4, "label": "初めての品目", "cands": [], "maker_guess": maker, "n": 0,
                "note": "過去に発注した記録がありません。依頼先を選ぶと、次からはその先を出します(毎週の受注検索を入れると、自動でも覚えます)"}

    def _out(self, lv, lab, ranked, mg, n, note="", via=None):
        return {"level": lv, "label": lab, "cands": ranked[:TOPN], "more": max(0, len(ranked) - TOPN), "maker_guess": mg, "n": n, "note": note, "via": via or []}

    def near(self, model):
        """型式が、読み違い(O/0・I/1 など)か、1文字だけ違う型式。→ (型式の一覧, 説明)"""
        k = mkey(model)
        if len(k) < 6 or len(k) > 40: return [], ""        # 長すぎる型式は比べない(1文字抜いた形を作ると、メモリを使いすぎる)
        ck = ckey(model)
        hit = [kk for kk in self.by_ckey.get(ck, ()) if kk != k]
        if hit: return hit, "読み違いやすい文字(O と 0・I と 1 など)だけが違う型式"
        if len(self.by_key) > 150000: return [], ""        # 型式が多すぎるときは、1文字違いを探さない(メモリを使いすぎるため。読み違いの形だけで探す)
        if self._del is None:                               # 初めて要るときに作る(1文字抜いた形 → 型式)
            self._del = defaultdict(set)
            for kk in self.by_key:
                if 6 <= len(kk) <= 40:
                    self._del[kk].add(kk)
                    for d in dels(kk): self._del[d].add(kk)
        cand = set(self._del.get(k, ()))
        for d in dels(k): cand |= self._del.get(d, set())
        cand.discard(k)
        hit = [kk for kk in cand if abs(len(kk) - len(k)) <= 1 and _lev1(kk, k)]
        return hit[:20], "1文字だけ違う型式(打ち間違い・読み違いかもしれません)"


def _lev1(a, b):
    """編集距離が1以下か(1文字の置き換え・抜け・足し)"""
    if a == b: return True
    if abs(len(a) - len(b)) > 1: return False
    if len(a) == len(b): return sum(x != y for x, y in zip(a, b)) == 1
    if len(a) > len(b): a, b = b, a
    return any(b[:i] + b[i + 1:] == a for i in range(len(b)))


def _major(xs):
    if not xs: return ""
    c = defaultdict(int)
    for x in xs: c[x] += 1
    return max(c.items(), key=lambda t: t[1])[0]


# ---------- 見積の依頼(部品のリスト) ----------
TEXT_EXT = (".txt", ".tsv")
_QTY_RE = re.compile(r"(?:[x×*＊]\s*(\d{1,9}(?:\.\d{1,4})?)|(?<!\d)(\d{1,9}(?:\.\d{1,4})?)\s*(?:個|台|本|枚|式|ｾｯﾄ|セット|組|ケ|ヶ|箇|pcs|PCS|EA|ea|m|M|巻|袋|箱|缶|丁|足|対|ペア))(?![A-Za-z0-9])")
_SKIP_LINE = ("TEL", "FAX", "〒", "見積番号", "見積No", "発行日", "合計", "小計", "消費税", "以下余白", "様", "御中", "株式会社", "有限会社", "http", "@")


def _text_lines(path):
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp932", "utf-16"):
        try: return raw.decode(enc).replace("\r", "").split("\n")
        except Exception: continue
    return raw.decode("cp932", "replace").replace("\r", "").split("\n")


def lines_to_items(lines, ocr=False, src="行"):
    """見出しの無い書類・貼り付けた文章: 1行ずつ、型番らしい文字列を拾う(英字と数字が混ざった4文字以上。電話・郵便番号・寸法は拾わない)。
    型番 = その行でいちばん長いもの / 品名 = 型番を除いた残り / 数量 = 『2個』『x 3』の形"""
    import mc_core as C
    out = []
    for ln in lines:
        t = nf(ln if isinstance(ln, str) else ln.get("text", ""))[:2000]      # 1行は 2000字まで(とても長い行で、遅くならないように)
        if not t.strip(): continue
        if any(w.upper() in t.upper() for w in _SKIP_LINE) and not re.search(r"(型式|型番|品番)", t): continue
        toks = C.model_tokens(t)
        if not toks: continue
        model = max(toks, key=lambda x: len(re.sub(r"[^A-Za-z0-9]", "", x)))
        rest = t.replace(model, " ")
        q = _QTY_RE.search(rest); qty = None
        if q:
            qty = N.fnum(q.group(1) or q.group(2)); rest = rest[:q.start()] + " " + rest[q.end():]
        name = re.sub(r"\s+", " ", re.sub(r"^[\s\d.、,:)）\-・]+", "", rest)).strip(" 　,、:-")
        out.append({"model": model, "name": name[:60], "maker": "", "qty": qty, "ocr": ocr, "how": src})
    return out


def _kyocera(path):
    """京セラの見積依頼(Web-EDI の一覧の TSV・画面のスクショ)→ 番号ごとに品名を読み、品名の中から型番を拾う"""
    try: ks, _ = N.read_tokusoku(path)
    except Exception: return []
    out = []
    for k in ks:
        its = lines_to_items([k.get("name") or ""], ocr=path.lower().endswith(N.DOC_EXT), src="京セラ")
        it = its[0] if its else {"model": "", "name": k.get("name") or "", "maker": "", "qty": None, "ocr": False, "how": "京セラ"}
        it.update(kno=k["kno"], want=k.get("want_s") or "")
        if it["model"] or it["name"]: out.append(it)
    return out


def read_request(path, info=None):
    """→ (行の一覧, 知らせ)。行 = {model, name, maker, qty, ocr, how, kno?}。
    読み方を順に試し、いちばん多く品目が取れたものを使う:
     ①見出し(型番・型式・品番 …)のある表(Excel・CSV・TSV・PDF・画像)
     ②京セラの見積依頼(11けたの番号の並ぶ一覧・スクショ)
     ③見出しの無い書類・貼り付けた文章(1行ずつ、型番らしい文字列を拾う)"""
    ext = os.path.splitext(path)[1].lower()
    grids, lines = [], []
    if ext in N.DOC_EXT:
        l1, l2, dn = N.doc_reader(path)
        for ls in (l1, l2):
            ls = [({"text": l} if isinstance(l, str) else l) for l in (ls or [])]
            if ls and not lines: lines = ls
            for m in ("zone", "edge", "mid"):
                g = N.grid_from_lines(ls, m) if ls else None
                if g: grids.append((g, True))
    elif ext in TEXT_EXT:
        tl = _text_lines(path); lines = tl
        grids.append(([ln.split("\t") if "\t" in ln else re.split(r",|\s{2,}", ln) for ln in tl if ln.strip()], False))
    else:
        g = N.grid(path); grids.append((g, False))
        lines = ["  ".join(str(c) for c in r if c not in (None, "")) for r in g]
    tries = []
    for g, ocr in grids:
        hi, ix = find_header(g, REQ_COLS, ("model",))
        if hi is None: continue
        rows = []; seen_rows = 0
        for r in g[hi + 1:]:
            def c(k): return r[ix[k]] if k in ix and ix[k] < len(r) else ""
            if any(str(x).strip() for x in r if x is not None): seen_rows += 1
            model, nm = nf(c("model"))[:200], nf(c("name"))[:200]
            if (not model and not nm) or model in ("合計", "小計") or nm in ("合計", "小計", "以下余白"): continue      # 型番が空でも、品名があれば読む(品名で探す)
            rows.append({"model": model, "name": nm, "maker": nf(c("maker")), "qty": N.fnum(c("qty")), "ocr": ocr, "how": "表"})
        tries.append((rows, "表の見出し(" + "・".join(f"{k}={nf(g[hi][v])}" for k, v in ix.items()) + ")", seen_rows))
    ky = _kyocera(path)
    if ky: tries.append((ky, "京セラの見積依頼(11けたの番号ごと)", None))
    if ext in N.DOC_EXT and hasattr(N, "read_doc_answers"):  # 表の形でない FAX・PDF(注文書・回答書): 注番(551-1234567 の形)を目印に、その行の型式を読む(納期回答のタブと同じ読み方)
        try:
            da, _ = N.read_doc_answers(path)
            da = [{"model": nf(a.get("model"))[:200], "name": "", "maker": "", "qty": a.get("qty"), "ocr": True, "how": "書類", "ono": a.get("ono", "")} for a in da if a.get("model")]
            if da: tries.append((da, "表の形ではない書類として、注番の行から型式を読みました(必ず目で確かめてください)", None))
        except Exception: pass
    li = lines_to_items(lines, ocr=ext in N.DOC_EXT)
    if li: tries.append((li, "見出しが無いので、1行ずつ型番らしい文字列を拾いました(拾い漏れ・拾いすぎがあり得ます。目で確かめてください)", sum(1 for x in lines if re.search(r"\d", nf(x if isinstance(x, str) else x.get("text", ""))))))
    if not tries: return [], ["部品のリストとして読めませんでした(見出し『型番・型式・品番』も、型番らしい文字列も、見つかりません)"]
    has = [t for t in tries if t[0]]
    good = [t for t in has if not t[1].startswith("見出しが無い")] or has or tries      # 1行ずつ拾う読み方は、ほかの読み方で何も読めないときだけ(注文番号などを型番と取り違えやすい)
    rows, how, seen_rows = max(good, key=lambda t: (sum(1 for r in t[0] if r["model"] or r["name"]), t[1].startswith("表")))
    notes = [f"{len(rows)}行を読みました。読み方: {how}"]
    if info is not None: info.update(how=how, seen=seen_rows, table=how.startswith("表"))
    if seen_rows and how.startswith("表") and seen_rows > len(rows):
        notes.append(f"⚠ 表には {seen_rows}行ありますが、品目として読んだのは {len(rows)}行です(型番も品名も空の行・合計の行を除きました)。足りないときは、元の書類を見てください")
    if any(r["ocr"] for r in rows): notes.append("PDF・画像から読みました。型式の読み間違いがあり得るので、候補が出ない行は型式を目で確かめてください")
    return rows, notes


def pick_key(model, name=""):
    k = mkey(model)
    return ("m:" + k) if k else ("n:" + namekey(name))


def load_picks(vdir):
    try:
        with open(os.path.join(vdir, "_picks.json"), encoding="utf-8") as f: d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception: return {}


def save_pick(vdir, model, name, sups):
    """人が選んだ依頼先を、型式ごとに覚える(次の照合から、最初からその先に入る)。空なら忘れる。そのパソコンの中だけ"""
    with _LOCK: return _save_pick(vdir, model, name, sups)


def _save_pick(vdir, model, name, sups):
    d = load_picks(vdir); k = pick_key(model, name)
    if k in ("m:", "n:"): return False
    sups = [str(x)[:100] for x in (sups or []) if str(x).strip()][:10]
    if sups: d[k] = {"sups": sups, "model": str(model)[:200], "t": datetime.date.today().isoformat()}
    else: d.pop(k, None)
    if len(d) > 20000: d = dict(sorted(d.items(), key=lambda kv: kv[1].get("t", ""))[-20000:])
    os.makedirs(vdir, exist_ok=True)
    tmp = os.path.join(vdir, "_picks.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f: json.dump(d, f, ensure_ascii=False)
    os.replace(tmp, os.path.join(vdir, "_picks.json"))
    return True


# ---------- 発注の記録の帳面(1つにまとめて、圧縮して持つ) ----------
# 入れた『受注検索』のファイルは、帳面に足したら消す。帳面には、依頼先を決めるのに要る列だけを残す:
# 受注No・仕入先CD/名前・型式・メーカー型番・品名・メーカー・日付・数量・仕入単価(得意先・受注金額・担当者などは持たない)。暗号化はしない(そのパソコンの利用者のフォルダの中だけ)。
# 同じ注文は二重に足さないので、毎週入れても、帳面は『注文の数』より大きくならない(アプリが重くなっていかない)。
STORE_COLS = ("no", "cd", "sup", "model", "mmodel", "name", "maker", "date", "qty", "cost")
REQ_ROOT = None   # 見積依頼を置く場所(アプリが、終了で消える作業フォルダを指定する)。無ければ、枠のフォルダ


class StoreError(Exception):
    pass


def store_dir(base):
    return os.path.join(base, "_store")


def _rkey(r):
    return ("no", r["no"], mkey(r["model"]), r["qty"]) if r.get("no") else ("x", mkey(r["model"]), supkey(r["sup"]), r.get("date", ""), r["qty"])


def store_meta(base, strict=True):
    """帳面の控え(名前・足した記録の履歴)。帳面の行には名前が無いので、控えを読めないまま書くと名前が全部消える:
    strict のときは、控えが無い(帳面はある)・読めない を StoreError にして、書き込ませない"""
    p = os.path.join(store_dir(base), "meta.json")
    if not os.path.exists(p):
        if strict and os.path.exists(os.path.join(store_dir(base), "hist.csv.gz")):
            raise StoreError("発注の記録の名前の控え(meta.json)が見つかりません。『🗑 記録と覚えた依頼先を全部消す』を押して、受注検索を入れ直してください")
        return {}
    try:
        with open(p, encoding="utf-8") as f: d = json.load(f)
        if not isinstance(d, dict): raise ValueError("形が違う")
        return d
    except Exception as e:
        if strict: raise StoreError(f"発注の記録の名前の控えを、いま読めませんでした({type(e).__name__})。少し待って、もう一度「照合する」を押してください")
        return {}


def load_store(base, cancel=None):
    """→ 行の一覧(帳面が無ければ空)"""
    import gzip, csv, zlib
    p = os.path.join(store_dir(base), "hist.csv.gz")
    meta = store_meta(base)
    ms = {str(k): str(v) for k, v in (meta.get("supmap") or {}).items()}
    for k, v in ms.items():                                 # このアプリの中で今わかった名前(SUPMAP)のほうが新しいので、無いものだけ足す
        if k not in SUPMAP: SUPMAP[k] = v
    SUPGUESS.update(str(x) for x in (meta.get("supguess") or []) if SUPMAP.get(str(x)) == ms.get(str(x)))
    rows = []
    if not os.path.exists(p): return rows
    try:
      with gzip.open(p, "rt", encoding="utf-8", newline="") as f:
        rd = csv.reader(f); hdr = next(rd, None)
        if tuple(hdr or ()) != STORE_COLS: bad = True
        else: bad = False
        if not bad:
            for r in rd:
                if len(rows) % 50000 == 0: _check(cancel)
                if len(r) != len(STORE_COLS): continue
                d = dict(zip(STORE_COLS, r)); d["qty"] = N.fnum(d["qty"]); d["cost"] = N.fnum(d["cost"]); d["file"] = "記録"
                if d["sup"].startswith("#") and SUPMAP.get(d["sup"][1:]): d["sup"] = SUPMAP[d["sup"][1:]]
                rows.append(d)
    except Cancelled: raise
    except (gzip.BadGzipFile, EOFError, zlib.error, UnicodeError, csv.Error):     # 帳面が壊れた・途中で切れた
        rows, bad = [], True
    except OSError as e:                                    # 一時的に開けない(ウイルス対策・同期ソフトなど): 壊れたとはみなさない。脇へ退けない
        raise StoreError(f"発注の記録の帳面を、いま開けませんでした({type(e).__name__})。少し待って、もう一度「照合する」を押してください")
    if bad:      # 帳面の形が違う(版が変わった・壊れた): 黙って上書きしない。脇へ退けて、知らせる
        os.replace(p, p + time.strftime(".bak_%Y%m%d_%H%M%S")); raise StoreError("発注の記録の帳面の形が違う(または壊れている)ので、脇へ退けました(…/_store の .bak)。受注検索を入れ直してください")
    return rows



def _write_store(base, rows, meta):
    import gzip, csv
    d = store_dir(base); os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, "hist.csv.gz.tmp")
    with gzip.open(tmp, "wt", encoding="utf-8", newline="") as f:
        w = csv.writer(f); w.writerow(STORE_COLS)
        for r in rows:          # 名前は帳面の行に焼き付けない: 仕入先CD に名前がある行は『#CD』で書き、読むときに SUPMAP(meta)から付け直す(人が名前を直す・消すと、そのとおりに出る)
            v = ["" if r.get(c) is None else r.get(c) for c in STORE_COLS]
            if r.get("cd") and r["cd"] in SUPMAP: v[STORE_COLS.index("sup")] = "#" + r["cd"]
            w.writerow(v)
    os.replace(tmp, os.path.join(d, "hist.csv.gz"))
    meta["supmap"] = dict(SUPMAP); meta["supguess"] = sorted(SUPGUESS & set(SUPMAP))
    tmp = os.path.join(d, "meta.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f: json.dump(meta, f, ensure_ascii=False)
    os.replace(tmp, os.path.join(d, "meta.json"))


_LOCK = __import__("threading").Lock()   # 帳面・覚えた依頼先の読み書きを、1つずつにする


def merge_store(base, paths, today=None, cancel=None, per=None):
    """入れた記録を帳面に足す。→ (足した結果, 知らせ)。足した結果 = 増えた行・新しい仕入先・新しい型式・全体の行数"""
    new, notes = read_history(paths, cancel, per)
    with _LOCK: return _merge(base, new, notes, today)


def _merge(base, new, notes, today):
    old = load_store(base)
    seen = {_rkey(r) for r in old}
    osup = {supkey(r["sup"]) for r in old}; omod = {mkey(r["model"]) for r in old}
    add = []
    for r in new:
        k = _rkey(r)
        if k in seen: continue
        seen.add(k); add.append(r)
    rows = old + add
    for r in rows:                                          # 新しく名前が分かった仕入先CD
        if r["sup"].startswith("#") and SUPMAP.get(r["sup"][1:]): r["sup"] = SUPMAP[r["sup"][1:]]
    nsup = sorted({r["sup"] for r in add if supkey(r["sup"]) not in osup})
    nmod = {mkey(r["model"]) for r in add} - omod
    ds = sorted(r["date"] for r in rows if r.get("date"))
    st = {"added": len(add), "dup": len(new) - len(add), "new_sups": nsup[:50], "n_new_sups": len(nsup), "n_new_models": len(nmod),
          "rows": len(rows), "on": today or datetime.date.today().isoformat()}
    meta = store_meta(base)
    meta.update(rows=len(rows), span=[ds[0], ds[-1]] if ds else ["", ""], sups=len({supkey(r["sup"]) for r in rows}), updated=st["on"])
    meta["log"] = (meta.get("log") or [])[-19:] + [{k: st[k] for k in ("on", "added", "dup", "n_new_sups", "n_new_models")}]
    if new or not old or dict(SUPMAP) != (meta.get("supmap") or {}): _write_store(base, rows, meta)    # 仕入先の一覧だけを入れたときも、名前を書き残す
    return st, notes


def cd_list(base, top=300, today=None):
    """名前を付ける画面に出す: 仕入先CD ごとに、直近1年の回数・全部の回数・最後の日・よく買うメーカーと型式の例・いまの名前。直近1年の多い順"""
    with _LOCK: rows = load_store(base)
    today = today or datetime.date.today().isoformat()
    y1 = (datetime.date.fromisoformat(today) - datetime.timedelta(days=365)).isoformat()
    g = {}
    for r in rows:
        cd = r.get("cd") or ""
        if not cd: continue
        a = g.setdefault(cd, {"cd": cd, "n": 0, "n1": 0, "last": "", "mk": defaultdict(int), "models": []})
        a["n"] += 1; a["n1"] += (r.get("date") or "") >= y1
        if (r.get("date") or "") > a["last"]: a["last"] = r["date"]
        if r.get("maker"): a["mk"][r["maker"]] += 1
        if len(a["models"]) < 3 and r["model"] not in a["models"]: a["models"].append(r["model"])
    out = sorted(g.values(), key=lambda a: (-a["n1"], -a["n"]))[:top]
    tot1 = sum(a["n1"] for a in g.values()) or 1
    for a in out:
        a["makers"] = [k for k, _ in sorted(a.pop("mk").items(), key=lambda kv: -kv[1])[:3]]
        a["name"] = SUPMAP.get(a["cd"], ""); a["guess"] = a["cd"] in SUPGUESS; a["share"] = round(a["n1"] / tot1 * 100, 1)
    return {"cds": out, "total": len(g), "named": sum(1 for cd in g if SUPMAP.get(cd))}


def set_names(base, pairs):
    """人が付けた名前(仕入先CD → 名前)を覚える。空の名前は、その CD の名前を消す"""
    with _LOCK:
        load_store(base)                                    # いまの名前(meta の supmap)を読み込む
        for cd, nm in pairs:
            cd, nm = str(cd)[:40].strip(), clean_name(str(nm or ""))[:60].strip()
            if not cd: continue
            if nm: SUPMAP[cd] = nm
            else: SUPMAP.pop(cd, None)
            SUPGUESS.discard(cd)                            # 人が付けた名前は、推し量りではない
        meta = store_meta(base); meta["supmap"] = dict(SUPMAP); meta["supguess"] = sorted(SUPGUESS & set(SUPMAP))
        os.makedirs(store_dir(base), exist_ok=True); tmp = os.path.join(store_dir(base), "meta.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f: json.dump(meta, f, ensure_ascii=False)
        os.replace(tmp, os.path.join(store_dir(base), "meta.json"))
    return True


def store_info(base):
    """画面に出す: 帳面の行数・期間・仕入先の数・最後に足した日・大きさ"""
    p = os.path.join(store_dir(base), "hist.csv.gz")
    if not os.path.exists(p): return {"rows": 0}
    try: m = store_meta(base)
    except StoreError as e: return {"rows": 0, "error": str(e)}
    kb = (os.path.getsize(p) + sum(os.path.getsize(os.path.join(base, d, "_picks.json")) for d in os.listdir(base) if os.path.exists(os.path.join(base, d, "_picks.json")))) // 1024
    return {"rows": m.get("rows", 0), "span": m.get("span", ["", ""]), "sups": m.get("sups", 0), "updated": m.get("updated", ""), "kb": kb, "log": (m.get("log") or [])[-5:]}


def clear_store(base):
    """帳面と、覚えた依頼先を、全部消す"""
    shutil.rmtree(store_dir(base), ignore_errors=True); SUPGUESS.clear()
    for d in os.listdir(base) if os.path.isdir(base) else []:
        p = os.path.join(base, d, "_picks.json")
        if os.path.exists(p): os.remove(p)
    SUPMAP.clear()


def run(hist_paths, req_paths, today=None, name_lists=(), picks=None):
    rows, hn = read_history(hist_paths)
    return run_rows(rows, hn, req_paths, today, name_lists, picks)


def run_rows(rows, hn, req_paths, today=None, name_lists=(), picks=None, cancel=None):
    if name_lists and any(r["sup"].startswith("#") for r in rows):
        nb = {}
        for p in name_lists:
            try: os_, _ = N.read_orders(p)
            except Exception: continue
            for o in os_:
                if o.get("no") and o.get("sup"): nb[o["no"]] = o["sup"]
        k = learn_names(nb, rows)
        for r in rows:
            if r["sup"].startswith("#") and SUPMAP.get(r["sup"][1:]): r["sup"] = SUPMAP[r["sup"][1:]]
        if k: hn.append(f"『納期回答』のタブの受注一覧から、仕入先の名前を {k}社ぶん 付けました")
    _check(cancel)
    H = History(rows, today)
    _check(cancel)
    sc = defaultdict(int)
    for r in rows: sc[r["sup"]] += 1
    out = {"hist": {"rows": len(rows), "sups": len(sc), "span": H.span, "notes": hn}, "files": [],
           "sup_names": [k for k, _ in sorted(sc.items(), key=lambda kv: -kv[1])][:1000]}      # 依頼先を手で足すときの選択肢(多い順)
    rxi = {}
    rfiles, rtmps = _expand(req_paths, exts=(".csv", ".xlsx", ".xlsm", ".txt", ".tsv") + N.DOC_EXT, cancel=cancel, info=rxi)
    out["zip_notes"] = rxi.get("notes", [])
    reqs = []
    try:
        for p in rfiles:
            _check(cancel)
            inf = {}
            try: reqs.append((p, read_request(p, inf), inf))
            except Exception as e: reqs.append((p, ([], [f"読めませんでした({type(e).__name__})。壊れたファイル・パスワード付きのファイルかもしれません"]), inf))
    finally:
        for t in rtmps: shutil.rmtree(t, ignore_errors=True)
    zips = [p for p in req_paths if p.lower().endswith(".zip")]
    out["zips"] = [os.path.basename(z) for z in zips]
    mnames = sorted({r["maker"] for r in rows if r["maker"] and len(makerkey(r["maker"])) >= 2}, key=lambda m: -len(m))
    for p, (items, rn), inf in reqs:
        res = []
        for n_it, it in enumerate(items):
            if n_it % 500 == 0: _check(cancel)
            if not it["maker"] and it.get("name"):          # メーカーの列が無いとき: 品名の中に、記録にあるメーカー名があれば使う
                nk = makerkey(it["name"])
                it["maker"] = next((m for m in mnames if makerkey(m) in nk), "")
            s = H.suggest(it["model"], it["maker"], it["name"], it.get("ocr", False))
            pk = (picks or {}).get(pick_key(it["model"], it["name"]))
            if pk and pk.get("sups"): s["picked"] = pk["sups"]; s["picked_t"] = pk.get("t", "")      # 前に人が選んだ依頼先
            res.append(dict(it, **s))
        cnt = defaultdict(int)
        for r in res: cnt[r["label"]] += 1
        fn = os.path.basename(p)
        if p.startswith(tuple(rtmps)): fn = fn[4:]          # zip から出したファイルは、頭の連番を外して見せる
        out["files"].append({"file": fn, "notes": rn, "items": res, "count": dict(cnt), "how": inf.get("how", ""), "seen": inf.get("seen"), "ok": bool(res)})
    return out


def run_dir(vdir, name=None, roles=("発注の記録", "見積依頼"), today=None, cancel=None):
    """アプリの枠から: roles[0] = 新しく入れた発注の記録(帳面に足して、消す) / roles[1] = 見積の依頼(部品のリスト)。
    帳面は、4つの枠で1つ(keep_ir/_store)。見積依頼は、REQ_ROOT(作業フォルダ)の枠から読む"""
    vdir = os.path.abspath(vdir); base = os.path.dirname(vdir)
    def files(d):
        return [os.path.join(d, f) for f in sorted(os.listdir(d)) if not f.startswith((".", "_"))] if os.path.isdir(d) else []
    hp = files(os.path.join(vdir, roles[0]))
    rp = files(os.path.join(REQ_ROOT, os.path.basename(vdir), roles[1]) if REQ_ROOT else os.path.join(vdir, roles[1]))
    warn, hn, merged = [], [], None
    if hp:
        per = {}
        try: merged, hn = merge_store(base, hp, today, cancel, per)
        except StoreError as e: return {"vendor": name or os.path.basename(vdir), "warnings": [str(e)], "pairs": [], "ir": {"hist": {"rows": 0, "sups": 0, "span": ("", ""), "notes": []}, "files": [], "sup_names": [], "count": {}, "store": store_info(base)}}
        kept = []
        for p in hp:                                        # 全部を帳面に足せたファイルだけ消す(本物のデータを、ファイルのまま残さない)。一部しか読めなかったものは残して知らせる
            st = per.get(p) or {}
            if st.get("n") and not st.get("partial"):
                try: os.remove(p)
                except OSError: pass
            else: kept.append(os.path.basename(p))
        if kept: warn.append("発注の記録のうち、全部は読めなかったファイルを、消さずに残しました: " + "・".join(kept[:10]) + "(下の『発注の記録の読み取り』に理由。直して入れ直すか、枠から外してください)")
    try:
        with _LOCK: rows = load_store(base, cancel)
    except StoreError as e: rows = []; warn.append(str(e))
    if not rows: warn.append("発注の記録がまだありません。販売管理の『受注検索』の一覧(CSV・Excel・zip)を、『発注の記録』の枠に入れてください")
    if not rp: warn.append("見積依頼(部品のリスト)が入っていません。『見積依頼』の枠に入れるか、文章を貼り付けてください")
    nr_lists, nr_answers = [], []
    for sd in sorted(os.listdir(os.path.join(os.path.dirname(base), "keep_nr"))) if os.path.isdir(os.path.join(os.path.dirname(base), "keep_nr")) else []:
        d = os.path.join(os.path.dirname(base), "keep_nr", sd, "受注一覧")
        if os.path.isdir(d): nr_lists += [os.path.join(d, f) for f in os.listdir(d) if f.lower().endswith((".csv", ".xlsx", ".xlsm"))]
        d = os.path.join(os.path.dirname(base), "keep_nr", sd, "納期回答")
        if os.path.isdir(d): nr_answers += [os.path.join(d, f) for f in os.listdir(d) if not f.startswith((".", "_"))]
    if nr_answers and any(r["sup"].startswith("#") for r in rows):     # 名前の分からない仕入先CD があれば、納期回答のファイル名からも名前を覚える
      try:
        seen = set(store_meta(base).get("ans_seen") or [])
        n_seen = len(seen)
        k = learn_from_answers(nr_answers, rows, cancel, seen=seen)
        if k or len(seen) != n_seen:
            for r in rows:
                if r["sup"].startswith("#") and SUPMAP.get(r["sup"][1:]): r["sup"] = SUPMAP[r["sup"][1:]]
            if k: hn.append(f"『納期回答』のタブの回答ファイルの名前から、仕入先の名前を {k}社ぶん 付けました")
            with _LOCK:
                meta = store_meta(base)
                meta["supmap"] = dict(SUPMAP); meta["supguess"] = sorted(SUPGUESS & set(SUPMAP)); meta["ans_seen"] = sorted(seen)[-2000:]
                os.makedirs(store_dir(base), exist_ok=True); tmp = os.path.join(store_dir(base), "meta.json.tmp")
                with open(tmp, "w", encoding="utf-8") as f: json.dump(meta, f, ensure_ascii=False)
                os.replace(tmp, os.path.join(store_dir(base), "meta.json"))
      except StoreError as e: warn.append(str(e))
    o = run_rows(rows, hn, rp, today, nr_lists, load_picks(vdir), cancel) if rows or rp else {"hist": {"rows": 0, "sups": 0, "span": ("", ""), "notes": hn}, "files": [], "sup_names": []}
    o["merged"] = merged; o["store"] = store_info(base)
    cnt = defaultdict(int)
    for f in o["files"]:
        for k, v in f["count"].items(): cnt[k] += v
    o["count"] = dict(cnt)
    return {"vendor": name or os.path.basename(vdir), "warnings": warn, "pairs": [], "ir": o}
