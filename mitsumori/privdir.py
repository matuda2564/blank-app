"""自分だけが使える、英数字だけの名前の作業フォルダを作る(Windows)。

なぜ要るか: Tesseract は、日本語の名前の場所では動かない。ユーザー名が日本語だと、自分のフォルダ
(%LOCALAPPDATA% や %TEMP%)が使えないので、C:\\Users\\Public のような共有の場所を使うしかない。
共有の場所は、同じパソコンの別の人も書き込めることがあるので、そのままだと
「別の人が、先に偽物の tesseract.exe を置いておく」「読み取り中の書類の画像を見る」ことができてしまう。

守り方:
 1) 毎回、推測できない新しい名前のフォルダを作る(先回りして置いておけない)
 2) すぐに、自分と SYSTEM と Administrators 以外は触れないように、権限を付け替える(親の権限を引き継がない)
 3) 付け替えたあとで、中が空であることを確かめる(付け替える前に、何か置かれていたら使わない)
 4) アプリを閉じるときに消す。前回の残りで、自分の持ち物は、次の起動のときに消す
"""
import os, sys, glob, shutil, tempfile, subprocess, atexit

_MINE = []


def _is_ascii(s):
    try:
        s.encode("ascii"); return True
    except UnicodeEncodeError:
        return False


def _sid():
    """今のユーザーの SID(S-1-5-...)。ユーザー名が日本語でも、SID は英数字だけ"""
    try:
        out = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, text=True, timeout=10,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        sid = out.strip().split(",")[-1].strip().strip('"')
        return sid if sid.startswith("S-1-") else None
    except Exception:
        return None


def _lock(path):
    """親の権限を引き継がず、自分・SYSTEM・Administrators だけにする。できなければ False"""
    if os.name != "nt":
        os.chmod(path, 0o700); return True
    sid = _sid()
    if not sid:
        return False
    r = subprocess.run(["icacls", path, "/inheritance:r",
                        "/grant:r", f"*{sid}:(OI)(CI)F", "/grant:r", "*S-1-5-18:(OI)(CI)F", "/grant:r", "*S-1-5-32-544:(OI)(CI)F"],
                       capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return r.returncode == 0


def _bases():
    for b in (os.environ.get("PUBLIC"), os.environ.get("ProgramData"), r"C:\Users\Public", r"C:\ProgramData"):
        if b and _is_ascii(b) and os.path.isdir(b):
            yield b


def _sweep(base, prefix):
    """前回の残り(アプリが落ちたとき)のうち、半日より古いものを消す(同時に開いている別の窓の物は消さない)。
    他人の物は権限で消せないので、そのまま"""
    import time
    for d in glob.glob(os.path.join(base, prefix + "*")):
        try:
            if time.time() - os.path.getmtime(d) > 12 * 3600:
                shutil.rmtree(d, ignore_errors=True)
        except Exception:
            pass


def make(prefix):
    """自分だけの、英数字だけの名前のフォルダを作って返す。作れなければ None"""
    for base in _bases():
        try:
            _sweep(base, prefix)
            d = tempfile.mkdtemp(prefix=prefix, dir=base)
            if not _lock(d) or os.listdir(d):
                shutil.rmtree(d, ignore_errors=True); continue
            _MINE.append(d)
            return d
        except Exception:
            continue
    return None


@atexit.register
def _cleanup():
    for d in _MINE:
        shutil.rmtree(d, ignore_errors=True)
