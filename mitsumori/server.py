# -*- coding: utf-8 -*-
"""見積・発注 照合ツールの本体(パソコンの中だけで動く小さなサーバー+操作画面)
・127.0.0.1(自分のパソコンだけ)で待ち受ける。外のネットには何も送らない。
・書類は作業フォルダに置き、リセットで全部消す。過去の書類を覚えない。
"""
import os, sys, json, re, shutil, threading, time, base64, io, urllib.parse, tempfile, secrets, traceback, faulthandler
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

HERE = os.path.dirname(os.path.abspath(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mc_core as C

VERSION = "v1"
try:   # ビルド番号(どの版を使っているか、画面で分かるように)
    with open(os.path.join(HERE, "BUILD.txt"), encoding="utf-8") as _f: VERSION = "build " + _f.read().strip()
except Exception:
    pass
TOKEN = secrets.token_urlsafe(18)   # 起動ごとに変わる合言葉。これを持たない要求は断る(他のサイトからの勝手な操作を防ぐ)
PORT = {"n": 0}
LAST_SEEN = [time.time()]   # 画面(ブラウザ)が、最後に、問い合わせてきた時刻。画面が開いているかを知るため
WORK_BASE = os.environ.get("MC_WORK") or os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "見積照合_作業フォルダ")
WORK = WORK_BASE   # start() で、このアプリ専用の場所(run_<番号>)に切り替わる
MAX_UPLOAD = 300 * 1024 * 1024   # 1ファイルの上限(300MB)
NSLOT = 4
ROLES = ("見積", "発注")
MAILC = {}                # Outlook から読んだメール(メモリの中だけ)
MODES = C.ROLES_BY_MODE   # qo=見積⇔発注 / qq=見積⇔見積(客先と仕入先)


def _mode(q):
    m = (q or {}).get("mode", "qo")
    if m not in MODES: raise ValueError("使い方の指定が違います")
    return m
LOCK = threading.Lock()
JOB = {"status": "idle", "done": 0, "total": 0, "msg": "", "result": None, "t0": 0, "sec": 0, "gen": 0, "ev": None}
HEALTH = {"state": "checking"}
def default_name(mode, i):
    if mode == "nr": return "納期の確認" if i == 1 else f"別の担当{i}"
    if mode == "ir": return "依頼先の提案" if i == 1 else f"別の依頼{i}"
    return (f"{i}つめの月" if i > 1 else "今月分") if mode == "sh" else f"{'ABCD'[i-1]}社"


NAMES = {m: {i: default_name(m, i) for i in range(1, NSLOT + 1)} for m in MODES}


KEEP_ROLES = ("仕入リスト", "請求書", "受注一覧", "納期回答", "京セラ督促")   # 『仕入リスト ⇔ 請求書』の書類だけは、アプリを閉じても残す(後から届いた請求書を、足していくため)


IR_ROLES = ("発注の記録",)   # 見積の依頼先: 発注の記録は、帳面(keep_ir/_store)に足して消す。見積依頼は、作業フォルダ(アプリを閉じると消える)に置く


def slot_dir(i, role=None, mode=None):
    if role in IR_ROLES or (mode == "ir" and role is None):
        p = os.path.join(WORK_BASE, "keep_ir", f"slot{i}")
        return os.path.join(p, role) if role else p
    keep = mode in ("sh", "nr") or role in KEEP_ROLES
    kd = "keep_nr" if (mode == "nr" or role in KEEP_ROLES[2:]) else "keep_sh"
    p = os.path.join(WORK_BASE, kd, f"slot{i}") if keep else os.path.join(WORK, f"slot{i}")
    return os.path.join(p, role) if role else p


SKIPF = os.path.join(os.path.dirname(WORK_BASE), "mitsumori_sh_skip.json")


KQ_LOCK = threading.Lock()
KQF = os.path.join(os.path.dirname(WORK_BASE), "mitsumori_kq_rates.json")
# 仕入先ごとの率は、取引先の情報なので、コードには入れない(利用者が、画面で登録する。このパソコンの中だけに保存する)
# op=div: 京セラへの回答 = 提示額 ÷ 率・仕入 = 提示額(利益を上乗せする会社) / op=mul: 京セラへの回答 = 提示額・仕入 = 提示額 × 率(利益分を引いた額が仕入れになる会社)


def kq_rates():
    try:
        with open(KQF, encoding="utf-8") as f: return json.load(f)
    except Exception: return []


def sh_skip():
    try:
        with open(SKIPF, encoding="utf-8") as f: return [str(x) for x in json.load(f)][:500]
    except Exception: return []


def _need(ok):
    """入力の検査(assert は、最適化で消えることがあるので使わない)"""
    if not ok:
        raise ValueError("指定が正しくありません")


def safe_name(n):
    n = os.path.basename(n.replace("\\", "/"))
    n = re.sub(r'[<>:"|?*\x00-\x1f]', "_", n).strip(" .")
    return n or "file"


def state(mode="qo"):
    slots = []
    for i in range(1, NSLOT + 1):
        d = {"id": i, "name": NAMES[mode][i]}
        for r in MODES[mode]:
            p = slot_dir(i, r)
            d[r] = sorted(os.listdir(p)) if os.path.isdir(p) else []
        slots.append(d)
    j = {k: JOB[k] for k in ("status", "done", "total", "msg", "sec")}; j["mode"] = JOB.get("mode")
    if mode == "ir":
        try:
            import irai; j["irstore"] = irai.store_info(os.path.join(WORK_BASE, "keep_ir"))
        except Exception: j["irstore"] = {"rows": 0}
    if JOB["status"] == "running": j["sec"] = round(time.time() - JOB["t0"])
    return {"version": VERSION, "slots": slots, "job": j}


def unsupported_msg(ext):
    hint = {".xls": "古い形式のExcelです。Excelで開いて、「名前を付けて保存」から「.xlsx」で保存し直してください",
            ".doc": "Wordの書類は、読めません。PDFにして、入れてください", ".docx": "Wordの書類は、読めません。PDFにして、入れてください",
            ".heic": "iPhoneのHEIC画像は、読めません。JPEGで保存し直してください", 
            ".zip": "zipは、解凍してから、中のファイルを入れてください"}.get(ext)
    return f"この形式は、読めません({ext or '拡張子なし'})。" + (hint + "。" if hint else "") + "対応: PDF・Excel(.xlsx)・CSV・画像(png / jpg / tif / bmp / webp)"


def desktop_dir():
    for c in (os.path.join(os.environ.get("OneDrive") or "", "Desktop"), os.path.join(os.path.expanduser("~"), "Desktop"), os.path.join(os.path.expanduser("~"), "OneDrive", "Desktop")):
        if c and os.path.isdir(c): return c
    return os.path.expanduser("~")


def save_html_to_desktop(body):
    d = desktop_dir()
    p = os.path.join(d, "照合結果_" + time.strftime("%Y%m%d_%H%M%S") + ".html")
    with open(p, "wb") as f: f.write(body)
    return p


def save_xlsx_to_desktop(body):
    """結果を、Excel(.xlsx)にして、デスクトップへ。body = {"name":..., "sheets":[{"title":..., "rows":[[...],...]}]}。1行目は見出し(太字・固定・絞り込みつき)"""
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    j = json.loads(body.decode("utf-8"))
    wb = openpyxl.Workbook(); wb.remove(wb.active)
    for k, sh in enumerate((j.get("sheets") or [])[:12]):
        ws = wb.create_sheet(re.sub(r"[\\/*?:\[\]]", "_", str(sh.get("title") or f"シート{k+1}"))[:31])
        rows = (sh.get("rows") or [])[:60000]; width = {}
        for r in rows:
            out = []
            for c, v in enumerate(list(r)[:60]):
                if isinstance(v, str) and len(v) > 2000: v = v[:2000]
                if isinstance(v, str): v = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", " ", v)   # Excel に書けない制御文字(書類から来ることがある)
                if isinstance(v, str) and v and v[:1] in "=+-@" and not re.fullmatch(r"[-+]?[\d,.]+%?", v): v = "'" + v   # 式として動かさない
                out.append(v); width[c] = max(width.get(c, 6), min(60, sum(2 if ord(ch) > 255 else 1 for ch in str(v if v is not None else ""))))
            ws.append(out)
        if rows:
            for c in ws[1]: c.font = Font(bold=True); c.fill = PatternFill("solid", fgColor="E6ECF5"); c.alignment = Alignment(vertical="center", wrap_text=True)
            ws.freeze_panes = "A2"; ws.auto_filter.ref = ws.dimensions
            for c, w in width.items(): ws.column_dimensions[get_column_letter(c + 1)].width = w + 2
    if not wb.worksheets: wb.create_sheet("結果")
    nm = re.sub(r"[\\/:*?\"<>|\s]+", "_", str(j.get("name") or "照合結果"))[:40] or "照合結果"
    p = os.path.join(desktop_dir(), f"{nm}_" + time.strftime("%Y%m%d_%H%M%S") + ".xlsx")
    wb.save(p)
    return p


DONEF = os.path.join(os.path.dirname(WORK_BASE), "mitsumori_done.json")   # 『確認した』の印。書類の中身は入れない(どの行を確認したかの、目印だけ)


def done_load():
    try:
        with open(DONEF, encoding="utf-8") as f: d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception: return {}


def done_set(keys, on):
    d = done_load(); now = time.strftime("%Y-%m-%d")
    for k in keys[:5000]:
        k = str(k)[:300]
        if on: d[k] = now
        else: d.pop(k, None)
    if len(d) > 20000:   # 古いものから捨てる
        for k, _ in sorted(d.items(), key=lambda x: x[1])[:len(d) - 20000]: d.pop(k, None)
    with open(DONEF, "w", encoding="utf-8") as f: json.dump(d, f, ensure_ascii=False)
    return d


def save_csv_to_desktop(body, name):
    """読み取り結果(書類から読んだ行)を、CSVにして、デスクトップへ。Excelで開けて、あとで、書類の代わりに読み込める(UTF-8 BOMつき)"""
    nm = re.sub(r"[\\/:*?\"<>|\s]+", "_", os.path.splitext(name or "書類")[0])[:40] or "書類"
    p = os.path.join(desktop_dir(), f"読み取り結果_{nm}_" + time.strftime("%Y%m%d_%H%M%S") + ".csv")
    txt = body.decode("utf-8", "replace")
    with open(p, "w", encoding="utf-8-sig", newline="") as f: f.write(txt)
    return p


def _pid_alive(pid):
    try:
        if os.name == "nt":
            import ctypes
            h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
            if not h: return False
            ctypes.windll.kernel32.CloseHandle(h); return True
        os.kill(pid, 0); return True
    except PermissionError:
        return True
    except Exception:
        return False


def clean_old_runs():
    """前に動いていた(もう閉じた)アプリの作業フォルダを消す。動いている別のアプリの分は、消さない"""
    try:
        for n in os.listdir(WORK_BASE):
            if n.startswith("run_"):
                try: pid = int(n[4:])
                except ValueError: continue
                if pid != os.getpid() and not _pid_alive(pid):
                    shutil.rmtree(os.path.join(WORK_BASE, n), ignore_errors=True)
    except Exception:
        pass


def serialize(vendors):
    """結果を画面用にまとめる。根拠の画像は、要確認・違い・画像一致の行だけ付ける(軽くするため)。
    書類全体の画像(確認ビュー用)は、ページごとに1回だけ入れて、行からは番号で参照する"""
    out, pages, pid, words = [], {}, {}, {}

    def page_id(doc, pno):
        k = (doc.path, pno)
        if k not in pid:
            pid[k] = f"p{len(pid)}"
            try:
                pages[pid[k]] = "data:image/jpeg;base64," + C.page_jpeg_b64(doc, pno)
                words[pid[k]] = {"ocr": doc.src == "ocr", "w": C.page_words(doc, pno)}   # 範囲を指定してコピーするための、単語と位置
            except Exception: pages[pid[k]] = None
        return pid[k] if pages.get(pid[k]) else None

    for v in vendors:
        if v.get("nr") is not None:   # 納期回答: 注文ごとの表を、そのまま渡す
            out.append({"vendor": v["vendor"], "slot": v.get("slot"), "warnings": v["warnings"], "pairs": [], "seconds": round(v.get("seconds", 0), 1), "count": v["nr"]["count"], "nr": v["nr"]}); continue
        if v.get("ir") is not None:   # 見積の依頼先: 部品ごとの候補の表を、そのまま渡す
            out.append({"vendor": v["vendor"], "slot": v.get("slot"), "warnings": v["warnings"], "pairs": [], "seconds": round(v.get("seconds", 0), 1), "count": v["ir"]["count"], "ir": v["ir"]}); continue
        if v.get("sh") is not None:   # 仕入リスト ⇔ 請求書: 仕入先ごとの表を、そのまま渡す
            out.append({"vendor": v["vendor"], "slot": v.get("slot"), "warnings": v["warnings"], "pairs": [], "seconds": round(v.get("seconds", 0), 1), "count": v["sh"]["count"], "sh": v["sh"]}); continue
        sv = {"vendor": v["vendor"], "slot": v.get("slot"), "warnings": v["warnings"], "pairs": [], "seconds": round(v.get("seconds", 0), 1),
              "count": {"OK": 0, "OK_IMG": 0, "DIFF": 0, "REVIEW": 0, "NOORDER": 0, "NOPAIR": 0}}
        for p in v["pairs"]:
            q, o = p["q"], p["o"]
            sp = {"q": q.name if q else None, "o": o.name if o else None, "why": p["why"], "compared": p["compared"], "skipped": p["skipped"], "skipnote": p.get("skipnote"), "rl": p.get("rl"), "qread": C.doc_info(q, p.get("mode", "qo")), "oread": C.doc_info(o, p.get("mode", "qo")), "rows": []}
            sp["qpage0"] = page_id(q, 0) if q and q.pages else None   # 一覧に出す、書類の見た目(1ページ目)
            sp["opage0"] = page_id(o, 0) if o and o.pages else None
            if q and o and p.get("mode", "qo") == "qo":
                st_, dt_ = C.quote_check(q, o); sp["refcheck"] = {"st": st_, "detail": dt_}
            if not (q and o):
                sv["count"]["NOPAIR"] += 1
            for r in p["results"]:
                sv["count"][r["status"]] += 1
                row = {"status": r["status"], "model": r["model"], "msg": r["msg"], "checks": [list(c) for c in r["checks"]] if r.get("checks") else None}
                for side, d, rr in (("q", q, r["qrow"]), ("o", o, r["orow"])):   # 全部の行に、書類上の位置(印をつけるため)
                    if d and rr and not r.get("doc"):
                        bx = C.row_box(d, rr)
                        row["m" + side + "box"] = bx; row["m" + side + "pno"] = rr.get("page", 0) if bx else None
                _qr, _or = r["qrow"], r["orow"]   # 別の端末へ入力するときの、コピー用の中身。型式・品名は、ひもづいた見積の側(きれいに読めていることが多い)を優先し、個数は、発注書の側(実際に頼む数)を優先する
                _m = (_qr or {}).get("model_raw") or (_or or {}).get("model_raw") or ""
                _n = (_qr or {}).get("name") or (_or or {}).get("name") or ""
                _qt = (_or or {}).get("qty") if (_or or {}).get("qty") is not None else (_qr or {}).get("qty")
                row["cp"] = {"model": _m, "name": _n, "qty": _qt, "ocr": bool((q and q.src == "ocr") or (o and o.src == "ocr"))}
                if r["status"] != "OK":
                    row["qimg"] = C.crop_b64(q, r["qrow"]) if q and r["qrow"] else None
                    row["oimg"] = C.crop_b64(o, r["orow"]) if o and r["orow"] else None
                    row["qraw"] = r["qrow"]["raw"] if r["qrow"] else None
                    row["oraw"] = r["orow"]["raw"] if r["orow"] else None
                    for side, d, rr in (("q", q, r["qrow"]), ("o", o, r["orow"])):
                        box = C.row_box(d, rr) if d and rr else None
                        row[side + "box"] = box
                        row[side + "page"] = page_id(d, rr.get("page", 0)) if box else None
                    if r.get("doc"):   # 書類全体の問題: 両方の書類の1ページ目を、枠なしで見せる
                        for sd, dd in (("q", q), ("o", o)):
                            if dd and dd.pages and not row.get(sd + "page"): row[sd + "page"] = page_id(dd, 0)
                    for sd, dd, rr in (("q", q, r["qrow"]), ("o", o, r["orow"])):
                        if dd and not rr and not r.get("doc") and dd.pages and not row.get(sd + "page"):
                            row[sd + "page"] = page_id(dd, 0); row[sd + "nomatch"] = True   # 対応する行が見つからなかった側は、書類を、そのまま見せる
                    row["docflag"] = r.get("doc")
                sp["rows"].append(row)
            sv["pairs"].append(sp)
        out.append(sv)
    return {"vendors": out, "pages": pages, "words": words}


def run_job(mode="qo", with_qty=False, gen=0, ev=None):
    cancel = ev.is_set if ev else None
    cur = lambda: JOB["gen"] == gen    # 中止されたあと、古い仕事が、画面の状態を上書きしない
    try:
        vendors = []
        RL = MODES[mode]
        slots = [i for i in range(1, NSLOT + 1) if any(os.path.isdir(slot_dir(i, r)) and os.listdir(slot_dir(i, r)) for r in RL)]
        total = sum(len(os.listdir(slot_dir(i, r))) for i in slots for r in RL if os.path.isdir(slot_dir(i, r)))
        if cur(): JOB.update(total=total, done=0)
        base = {"n": 0}
        for i in slots:
            def prog(done, tot, base=base):
                if cur(): JOB["done"] = base["n"] + done
            n_in = sum(len(os.listdir(slot_dir(i, r))) for r in RL if os.path.isdir(slot_dir(i, r)))
            vendors.append(C.run_vendor(slot_dir(i, mode=mode), workers=C.auto_workers(), progress=prog, name=NAMES[mode][i], mode=mode, with_qty=with_qty, cancel=cancel))
            vendors[-1]["slot"] = i
            base["n"] += n_in
            if cur(): JOB["done"] = base["n"]
        if mode == "qo":
            try: C.cross_hints(vendors)
            except Exception as e: C.log(f"cross_hints失敗: {e!r}")
        res = serialize(vendors)
        if mode == "ir" and with_qty:                       # 見積の依頼先: 照合が終わったら、入れた見積依頼のファイルを消す(このタブでは with_qty を『消す』の指定に使う)
            for i in slots: shutil.rmtree(slot_dir(i, "見積依頼"), ignore_errors=True)
        if cur(): JOB["result"] = res; JOB["status"] = "done"
    except C.Cancelled:
        C.log("照合を中止した")
    except BaseException as e:  # 失敗は隠さず画面に出す(ログにも残す)
        C.log("照合が失敗: " + traceback.format_exc())
        if cur(): JOB["status"] = "error"; JOB["msg"] = f"{type(e).__name__}: {e}"
    if cur(): JOB["sec"] = round(time.time() - JOB["t0"])


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _guard(self, page):
        """守りの検査。①宛先(Host)が自分のパソコン向けか(DNSリバインディング対策) ②他のサイトから来た要求(Origin)でないか ③合言葉があるか"""
        host = (self.headers.get("Host") or "").lower()
        if host not in (f"127.0.0.1:{PORT['n']}", f"localhost:{PORT['n']}"):
            self._send(403, {"error": "宛先が違います"}); return False
        org = self.headers.get("Origin")
        if org and org not in (f"http://127.0.0.1:{PORT['n']}", f"http://localhost:{PORT['n']}"):
            self._send(403, {"error": "他のサイトからの操作は受け付けません"}); return False
        u = urllib.parse.urlparse(self.path)
        tok = self.headers.get("X-MC-Token") or dict(urllib.parse.parse_qsl(u.query)).get("t")
        if not tok or not secrets.compare_digest(tok, TOKEN):
            self._send(403, {"error": "合言葉がありません。アプリから開き直してください"}); return False
        LAST_SEEN[0] = time.time()
        return True

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)): body = json.dumps(body, ensure_ascii=False)
        if isinstance(body, str): body = body.encode("utf-8")
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        if not self._guard(True): return
        u = urllib.parse.urlparse(self.path)
        if u.path in ("/", "/index.html"):
            p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")
            if not os.path.exists(p): p = os.path.join(HERE, "index.html")
            return self._send(200, open(p, "rb").read(), "text/html; charset=utf-8")
        if u.path == "/api/state":
            try: return self._send(200, state(_mode(dict(urllib.parse.parse_qsl(u.query)))))
            except ValueError as e: return self._send(400, {"error": str(e)})
        if u.path == "/api/health": return self._send(200, HEALTH)
        if u.path == "/api/shskip": return self._send(200, {"skip": sh_skip()})
        if u.path == "/api/done": return self._send(200, {"keys": list(done_load().keys())})
        if u.path == "/api/kqrates": return self._send(200, {"rates": kq_rates()})
        if u.path == "/api/ircds":   # 見積の依頼先: 仕入先CD の一覧(名前を付ける画面)
            import irai
            try: return self._send(200, irai.cd_list(os.path.join(WORK_BASE, "keep_ir")))
            except irai.StoreError as e: return self._send(200, {"cds": [], "total": 0, "named": 0, "error": str(e)})
        if u.path == "/api/result": return self._send(200, {"status": JOB["status"], "result": JOB["result"], "msg": JOB["msg"], "sec": JOB["sec"], "mode": JOB.get("mode")})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if not self._guard(False): return
        u = urllib.parse.urlparse(self.path); q = dict(urllib.parse.parse_qsl(u.query))
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_UPLOAD:
            return self._send(413, {"error": f"ファイルが大きすぎます({n // 2**20}MB)。{MAX_UPLOAD // 2**20}MBまでです"})
        body = self.rfile.read(n) if n else b""
        try:
            if u.path == "/api/upload":
                mode = _mode(q); i, role = int(q["slot"]), q["role"]
                _need(1 <= i <= NSLOT and role in MODES[mode])
                if JOB["status"] == "running": return self._send(409, {"error": "照合中です。終わってからにしてください(止まっているときは「中止」を押してください)"})
                name = safe_name(q.get("name", "file")); ext = os.path.splitext(name)[1].lower()
                if ext == ".zip" and mode == "sh" and role == "請求書":   # 請求書は、zip のまま入れられる(中の PDF・画像を、出して入れる)
                    import sh_match, tempfile
                    d = slot_dir(i, role); os.makedirs(d, exist_ok=True)
                    fd, tmp = tempfile.mkstemp(suffix=".zip", dir=WORK)
                    try:
                        with os.fdopen(fd, "wb") as f: f.write(body)
                        n_in = sh_match.expand_zip(tmp, d)
                    except Exception as e:
                        return self._send(400, {"error": f"zip を開けませんでした(パスワード付きの zip は、解凍してから入れてください): {type(e).__name__}"})
                    finally:
                        try: os.remove(tmp)
                        except OSError: pass
                    if not n_in: return self._send(400, {"error": "zip の中に、請求書(PDF・画像)が、見つかりませんでした"})
                    if JOB["status"] in ("done", "error"): JOB.update(status="idle", result=None)
                    return self._send(200, {"ok": True, "n": n_in})
                if ext not in C.EXTS and not (role == "京セラ督促" and ext in (".tsv", ".txt")) and not (mode == "ir" and (ext == ".zip" or (role == "見積依頼" and ext in (".txt", ".tsv")))): return self._send(400, {"error": unsupported_msg(ext)})
                if not body: return self._send(400, {"error": "中身が空のファイルです(フォルダを入れていませんか。ファイルを入れてください)"})
                d = slot_dir(i, role); os.makedirs(d, exist_ok=True)
                p = os.path.join(d, name); k = 1; mt0 = q.get("mt")
                while os.path.exists(p):
                    b, e = os.path.splitext(name); p = os.path.join(d, f"{b}({k}){e}"); k += 1
                try:
                    open(p, "wb").write(body)
                except OSError as e:
                    try: os.remove(p)
                    except OSError: pass
                    return self._send(507, {"error": f"保存できませんでした(パソコンの空き容量が、足りないかもしれません): {e.strerror or e}"})
                try:   # もとのファイルの更新日時を、引き継ぐ(まとめて入れても、古い・新しいの順を保つため)
                    t = int(mt0 or 0) / 1000.0
                    if 946684800 < t < time.time() + 86400: os.utime(p, (t, t))
                except Exception: pass
                if JOB["status"] in ("done", "error"): JOB.update(status="idle", result=None)   # 書類が変わったら、前の結果は消す
                return self._send(200, {"ok": True})
            if u.path == "/api/irname":   # 見積の依頼先: 仕入先CD に、人が名前を付ける
                import irai
                if JOB["status"] == "running": return self._send(409, {"error": "照合中です。終わってからにしてください"})
                j = json.loads(body.decode("utf-8") or "{}"); pairs = j.get("pairs") or []
                _need(isinstance(pairs, list) and len(pairs) <= 1000 and all(isinstance(x, list) and len(x) == 2 for x in pairs))
                try: return self._send(200, {"ok": irai.set_names(os.path.join(WORK_BASE, "keep_ir"), pairs)})
                except irai.StoreError as e: return self._send(409, {"error": str(e)})
            if u.path == "/api/irpick":   # 見積の依頼先: 人が選んだ依頼先を、型式ごとに覚える
                import irai
                j = json.loads(body.decode("utf-8") or "{}"); i = int(j.get("slot") or 1); _need(1 <= i <= NSLOT)
                sups = j.get("sups") or []; _need(isinstance(sups, list))
                return self._send(200, {"ok": irai.save_pick(slot_dir(i, mode="ir"), str(j.get("model") or "")[:200], str(j.get("name") or "")[:200], sups)})
            if u.path == "/api/irclear":   # 見積の依頼先: 発注の記録の帳面と、覚えた依頼先を、全部消す
                import irai
                if JOB["status"] == "running": return self._send(409, {"error": "照合中です"})
                irai.clear_store(os.path.join(WORK_BASE, "keep_ir"))
                for i in range(1, NSLOT + 1): shutil.rmtree(slot_dir(i, "発注の記録"), ignore_errors=True)
                if JOB.get("mode") == "ir": JOB.update(status="idle", result=None)
                return self._send(200, {"ok": True})
            if u.path == "/api/irtext":   # 見積の依頼先: メールなどの文章を貼り付けて、見積依頼として入れる
                i = int(q.get("slot", "1")); _need(1 <= i <= NSLOT)
                if JOB["status"] == "running": return self._send(409, {"error": "照合中です。終わってからにしてください"})
                if os.path.isdir(slot_dir(i, "見積依頼")) and len(os.listdir(slot_dir(i, "見積依頼"))) >= 500: return self._send(400, {"error": "見積依頼のファイルが多すぎます(500まで)。照合してから、リセットしてください"})
                txt = body.decode("utf-8", "replace").strip()
                if not txt: return self._send(400, {"error": "文章が空です"})
                d = slot_dir(i, "見積依頼"); os.makedirs(d, exist_ok=True)
                p = os.path.join(d, time.strftime("貼り付け_%m%d_%H%M%S.txt")); k = 1
                while os.path.exists(p): p = os.path.join(d, time.strftime("貼り付け_%m%d_%H%M%S") + f"({k}).txt"); k += 1
                with open(p, "w", encoding="utf-8") as f: f.write(txt[:2_000_000])
                if JOB["status"] in ("done", "error"): JOB.update(status="idle", result=None)
                return self._send(200, {"ok": True, "name": os.path.basename(p)})
            if u.path == "/api/remove":
                if JOB["status"] == "running": return self._send(409, {"error": "照合中です。終わってからにしてください"})
                mode = _mode(q); i, role = int(q["slot"]), q["role"]
                _need(1 <= i <= NSLOT and role in MODES[mode])
                p = os.path.join(slot_dir(i, role), safe_name(q["name"]))
                if os.path.exists(p): os.remove(p)
                JOB.update(status="idle", result=None) if JOB["status"] != "running" else None
                return self._send(200, {"ok": True})
            if u.path == "/api/name":
                mode = _mode(q); i = int(q["slot"]); _need(1 <= i <= NSLOT)
                NAMES[mode][i] = (q.get("name") or NAMES[mode][i])[:20]; return self._send(200, {"ok": True})
            if u.path == "/api/run":
                if JOB["status"] == "running": return self._send(409, {"error": "照合中です"})
                mode = _mode(q); wq = q.get("qty") == "1"
                JOB["gen"] += 1; ev = threading.Event()
                JOB.update(status="running", done=0, total=0, msg="", result=None, t0=time.time(), sec=0, mode=mode, ev=ev)
                threading.Thread(target=run_job, args=(mode, wq, JOB["gen"], ev), daemon=True).start()
                return self._send(200, {"ok": True})
            if u.path == "/api/move":   # 見積⇔発注の枠に入れた「見積同士」の書類を、見積⇔見積の枠へ移す(見積の枠→客先見積 / 発注の枠→仕入先見積)
                if JOB["status"] == "running": return self._send(409, {"error": "照合中です。終わってからにしてください"})
                i = int(q["slot"]); _need(1 <= i <= NSLOT)
                for a, b in (("見積", "客先見積"), ("発注", "仕入先見積")):
                    src, dst = slot_dir(i, a), slot_dir(i, b)
                    if not os.path.isdir(src): continue
                    os.makedirs(dst, exist_ok=True)
                    for fn in os.listdir(src):
                        t = os.path.join(dst, fn); k = 1
                        while os.path.exists(t):
                            bs, ex = os.path.splitext(fn); t = os.path.join(dst, f"{bs}({k}){ex}"); k += 1
                        shutil.move(os.path.join(src, fn), t)
                JOB.update(status="idle", done=0, total=0, msg="", result=None, sec=0)
                return self._send(200, {"ok": True})
            if u.path == "/api/cancel":   # 中止: 読み取りが止まったときも、これで、元に戻れる
                if JOB["status"] == "running":
                    JOB["gen"] += 1
                    if JOB.get("ev"): JOB["ev"].set()
                    JOB.update(status="idle", done=0, total=0, msg="", result=None, sec=0)
                    C.log("利用者が中止を押した")
                return self._send(200, {"ok": True})
            if u.path == "/api/shskip":   # 請求書が要らない仕入先(通販・現金払いなど)。次の月も、覚えておく
                s = set(sh_skip()); p = (q.get("pay") or "")[:80]
                if p: (s.add if q.get("on") == "1" else s.discard)(p)
                with open(SKIPF, "w", encoding="utf-8") as f: json.dump(sorted(s), f, ensure_ascii=False)
                return self._send(200, {"skip": sorted(s)})
            if u.path == "/api/savexlsx":   # 結果を、Excelでデスクトップへ
                return self._send(200, {"ok": True, "path": save_xlsx_to_desktop(body)})
            if u.path == "/api/done":   # 『確認した』の印を、覚える・外す
                j = json.loads(body.decode("utf-8") or "{}")
                done_set(j.get("keys") or [], q.get("on") == "1")
                nos = [k.split("|")[1] for k in (j.get("keys") or []) if k.startswith("nr|") and k.count("|") >= 1]
                if nos:   # 納期回答: 赤枠を消す・結ばれていた型式の書き方を覚える
                    import nr_match
                    for i in range(1, NSLOT + 1):
                        try: nr_match.ack(slot_dir(i, mode="nr"), nos, q.get("on") == "1")
                        except Exception: pass
                return self._send(200, {"ok": True})
            if u.path == "/api/nrlink":   # 納期回答: 仕入先の書き方を、うちの注文に手で結ぶ(覚える)
                import nr_match
                j = json.loads(body.decode("utf-8") or "{}"); ok = False
                for i in range(1, NSLOT + 1):
                    try: ok = nr_match.link(slot_dir(i, mode="nr"), str(j.get("model") or "")[:200], str(j.get("no") or "")[:40]) or ok
                    except Exception: pass
                return self._send(200, {"ok": ok})
            if u.path == "/api/kqread":   # 見積を作る: 下請けの見積(PDF・写真・Excel)を、このパソコンの中で読んで、明細と金額を返す(書類は読んだら消す)
                import kq_read, tempfile
                name = safe_name(q.get("name", "file")); ext = os.path.splitext(name)[1].lower()
                if ext not in C.EXTS: return self._send(400, {"error": unsupported_msg(ext)})
                if not body: return self._send(400, {"error": "中身が空のファイルです"})
                os.makedirs(WORK, exist_ok=True)
                fd, tmp = tempfile.mkstemp(suffix=ext, dir=WORK)
                try:
                    with os.fdopen(fd, "wb") as f: f.write(body)
                    with KQ_LOCK: d = C.read_doc(tmp, "見積", fine=True)   # 写真の読み取りは重いので、1つずつ(後から入れた分は、前の分が終わるまで待つ)
                    res = kq_read.extract(d, [r["name"] for r in kq_rates()])
                    res["notes"] = [str(x).replace(tmp, name).replace(os.path.basename(tmp), name) for x in res["notes"]]   # 一時ファイルの場所を、画面に出さない
                finally:
                    try: os.remove(tmp)
                    except OSError: pass
                if not res["rows"]: return self._send(200, dict(res, ok=False, error="明細(品名・数量・金額の表)を見つけられませんでした。下の「読み取った明細を見る・直す」に手で入れてください"))
                return self._send(200, dict(res, ok=True))
            if u.path == "/api/kqrates":   # 京セラの見積の計算: 仕入先ごとの率を、覚える
                j = json.loads(body.decode("utf-8") or "{}"); rows = []
                for r in (j.get("rates") or [])[:200]:
                    try:
                        nm = str(r.get("name") or "").strip()[:60]; op = "div" if r.get("op") == "div" else "mul"; rt = float(r.get("rate"))
                        if nm and 0.3 <= rt <= 1.0: rows.append({"name": nm, "op": op, "rate": rt})
                    except Exception: pass
                with open(KQF, "w", encoding="utf-8") as f: json.dump(rows, f, ensure_ascii=False)
                return self._send(200, {"ok": True, "rates": rows})
            if u.path == "/api/nrforget":   # 納期回答: 1つの会社の分だけ、まっさらに戻す(ほかの会社・ほかのタブには、触らない)
                import nr_match
                if JOB["status"] == "running": return self._send(409, {"error": "照合中です"})
                j = json.loads(body.decode("utf-8") or "{}"); n = -1
                for i in range(1, NSLOT + 1):
                    try: n = max(n, nr_match.forget(slot_dir(i, mode="nr"), str(j.get("name") or "")[:200], MODES["nr"]))
                    except Exception: pass
                if n >= 0 and JOB["status"] in ("done", "error"): JOB.update(status="idle", result=None)
                return self._send(200, {"ok": n >= 0, "n": n})
            if u.path in ("/api/nrmail", "/api/nrmailset"):   # 納期回答: このパソコンの Outlook から、仕入先の回答らしいメールを探す(外へは送らない。本文は保存しない)
                import nr_match, nr_mail
                j = json.loads(body.decode("utf-8") or "{}"); vdir = None; orders = []
                for i in range(1, NSLOT + 1):
                    od = os.path.join(slot_dir(i, mode="nr"), MODES["nr"][0])
                    if not os.path.isdir(od): continue
                    for f in sorted(os.listdir(od)):
                        try: orders += nr_match.read_orders(os.path.join(od, f))[0]
                        except Exception: pass
                    if orders and vdir is None: vdir = slot_dir(i, mode="nr")
                noorders = vdir is None
                if noorders: vdir = slot_dir(1, mode="nr"); os.makedirs(vdir, exist_ok=True)      # 受注一覧がまだ無くても、Outlook が読めるかどうかは試せる
                if u.path == "/api/nrmailset":
                    if j.get("id"): nr_mail.set_done(vdir, str(j["id"])[:400], bool(j.get("on", True)))
                    for k in (j.get("key"), j.get("skey")):
                        if k: nr_mail.set_link(vdir, str(k)[:300], str(j.get("no") or "")[:40])
                    if j.get("auto") is not None and j.get("no"): nr_mail.count(vdir, bool(j["auto"]))
                    if j.get("addr"): nr_mail.set_sender(vdir, str(j["addr"])[:200], str(j.get("sup") or "")[:100], bool(j.get("whole")))
                days = max(1, min(60, int(j.get("days") or 14)))
                if j.get("refresh") or MAILC.get("days") != days or time.time() - MAILC.get("at", 0) > 900:
                    mails, err = nr_mail.fetch(days)
                    if err: return self._send(200, {"ok": False, "error": err})
                    MAILC.update(at=time.time(), days=days, mails=mails)      # メモリの中だけ(15分)。ディスクには置かない
                res = nr_mail.suggest(MAILC["mails"], orders, nr_mail.mem_load(vdir))
                return self._send(200, dict(res, ok=True, n=len(MAILC["mails"]), days=days, noorders=noorders, stats=nr_mail.mem_load(vdir).get("stats") or {}))
            if u.path == "/api/nrmanual":   # 納期回答: 電話・手書きで聞いた回答の日付を、人が入れる(空なら消す)
                import nr_match
                j = json.loads(body.decode("utf-8") or "{}"); res = None
                for i in range(1, NSLOT + 1):
                    try: res = nr_match.manual(slot_dir(i, mode="nr"), str(j.get("no") or "")[:40], str(j.get("date") or "")[:40], fin=(None if j.get("fin") is None else bool(j["fin"])), src=str(j.get("src") or "")[:80]) or res
                    except Exception: pass
                return self._send(200, {"ok": res is not None, "ans": (res or ("", ""))[0], "ans_s": (res or ("", ""))[1]})
            if u.path == "/api/nrkskip":   # 納期回答: 京セラの番号を『私の担当ではない』と覚える(取り消しもできる)
                import nr_match
                j = json.loads(body.decode("utf-8") or "{}"); ok = False
                for i in range(1, NSLOT + 1):
                    try: ok = nr_match.kskip(slot_dir(i, mode="nr"), str(j.get("kno") or "")[:20], bool(j.get("on", True))) or ok
                    except Exception: pass
                return self._send(200, {"ok": ok})
            if u.path in ("/api/nrpin", "/api/nrsup"):   # 納期回答: 『要確認』に、人が答える(この行はこの注文 / このファイルはこの会社)。覚えて、次から使う
                import nr_match
                j = json.loads(body.decode("utf-8") or "{}"); ok = False
                for i in range(1, NSLOT + 1):
                    try:
                        if u.path == "/api/nrpin": ok = nr_match.pin(slot_dir(i, mode="nr"), str(j.get("pk") or "")[:400], str(j.get("no") or "")[:40]) or ok
                        else: ok = nr_match.setsup(slot_dir(i, mode="nr"), str(j.get("file") or "")[:200], str(j.get("sup") or "")[:100]) or ok
                    except Exception: pass
                return self._send(200, {"ok": ok})
            if u.path == "/api/savehtml":   # 結果をデスクトップに保存する(専用の窓では、ダウンロードが動かないことがあるため)
                return self._send(200, {"ok": True, "path": save_html_to_desktop(body)})
            if u.path == "/api/savecsv":   # 読み取り結果を、CSVでデスクトップへ
                return self._send(200, {"ok": True, "path": save_csv_to_desktop(body, q.get("name", ""))})
            if u.path == "/api/reset":   # リセット: その使い方の、書類も結果も、消す(もう一方の使い方の書類は、消さない)
                if JOB["status"] == "running": return self._send(409, {"error": "照合中です"})
                mode = _mode(q)
                slots = [int(q["slot"])] if "slot" in q else list(range(1, NSLOT + 1))
                for i in slots:
                    _need(1 <= i <= NSLOT)
                    for r in MODES[mode]: shutil.rmtree(slot_dir(i, r), ignore_errors=True)
                    if mode == "nr":
                        try: os.remove(os.path.join(slot_dir(i, mode="nr"), "_mail.json"))
                        except Exception: pass
                        try: os.remove(os.path.join(slot_dir(i, mode="nr"), "_manual.json"))
                        except Exception: pass
                        try: os.remove(os.path.join(slot_dir(i, mode="nr"), "_kyo.json"))
                        except Exception: pass
                        try: os.remove(os.path.join(slot_dir(i, mode="nr"), "_last_nr.json"))
                        except OSError: pass
                    if mode == "sh":   # 覚えていた読み取り結果・前回の結果も、消す
                        shutil.rmtree(os.path.join(slot_dir(i, mode="sh"), "_cache"), ignore_errors=True)
                        try: os.remove(os.path.join(slot_dir(i, mode="sh"), "_last.json"))
                        except OSError: pass
                JOB.update(status="idle", done=0, total=0, msg="", result=None, sec=0)
                if "slot" not in q:
                    for i in NAMES[mode]: NAMES[mode][i] = default_name(mode, i)
                return self._send(200, {"ok": True})
        except Exception as e:
            return self._send(400, {"error": f"{type(e).__name__}: {e}"})
        self._send(404, {"error": "not found"})


def setup_log():
    """落ちたとき、原因を調べられるように、ログを残す。書類の中身は、書かない。場所: 作業フォルダの1つ上の mitsumori_check_log.txt"""
    try:
        C.LOGFILE = os.path.join(os.path.dirname(WORK_BASE), "mitsumori_check_log.txt")
        if os.path.exists(C.LOGFILE) and os.path.getsize(C.LOGFILE) > 2_000_000:
            os.replace(C.LOGFILE, C.LOGFILE + ".old")
        C.log(f"=== 起動 {VERSION} / 空きメモリ {C.avail_mb()}MB / コア {os.cpu_count()} / 同時に読む数 {C.auto_workers()} ===")
        fh = open(C.LOGFILE, "a", encoding="utf-8")
        faulthandler.enable(file=fh, all_threads=True)   # アプリが強制的に落ちたときも、その場所を残す
        sys.excepthook = lambda a, b, c: C.log("想定外の例外: " + "".join(traceback.format_exception(a, b, c)))
        threading.excepthook = lambda args: C.log("スレッドの例外: " + "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))
    except Exception:
        pass


def start(port=0):
    global WORK
    os.makedirs(WORK_BASE, exist_ok=True)
    WORK = os.path.join(WORK_BASE, f"run_{os.getpid()}")   # このアプリ専用。2つ開いても、互いの書類を消さない
    setup_log()
    clean_old_runs()
    shutil.rmtree(WORK, ignore_errors=True); os.makedirs(WORK, exist_ok=True)   # 起動時にも、前回の書類は消す(覚えない)
    import irai; irai.REQ_ROOT = WORK                                           # 見積の依頼先: 見積依頼は、この作業フォルダに置く(終了で消える)
    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    PORT["n"] = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    def _health():
        try:
            HEALTH.clear(); HEALTH.update(state="checking"); r = C.health(); HEALTH.clear(); HEALTH.update(state="done", **r)
            C.log(f"自己診断: {HEALTH}")
        except Exception as e:
            HEALTH.clear(); HEALTH.update(state="done", ok=False, rapid=False, tess=False, msg=f"{type(e).__name__}: {e}")
    threading.Thread(target=_health, daemon=True).start()
    return srv, srv.server_address[1]


def url(port):
    return f"http://127.0.0.1:{port}/?t={TOKEN}"


if __name__ == "__main__":
    srv, port = start(int(sys.argv[1]) if len(sys.argv) > 1 else 8780)
    print(f"{url(port)}  作業フォルダ: {WORK}", flush=True)
    try:
        while True: time.sleep(3600)
    except KeyboardInterrupt:
        pass
