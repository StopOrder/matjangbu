#!/usr/bin/env python3
"""윈도우 설치 검증 — 고객 PC 에서 한 번 돌려 합·불을 본다.

    py -3 tools\\verify_windows.py                                  # 모델 없이 규칙 경로까지
    py -3 tools\\verify_windows.py --model %USERPROFILE%\\models\\qwen1.5b.gguf

리눅스·맥에서도 돌지만, 이 스크립트가 잡으려는 것은 윈도우에서만 나는 고장이다 —
레지스트리가 내주는 엉뚱한 MIME, cp949 로 못 적는 글자, 공백이 든 경로, CRLF.
검사는 전부 임시 폴더에서 하고 끝나면 지운다. 네트워크는 쓰지 않는다.
"""
from __future__ import annotations

import argparse
import io
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

PASS, FAIL, WARN = "통과", "실패", "주의"
_results: list[tuple[str, str, str]] = []


def check(name: str):
    """검사 하나. 함수가 반환한 (상태, 메모)를 적는다. 예외는 실패로 잡는다."""
    def deco(fn):
        try:
            state, note = fn()
        except Exception as e:                                  # noqa: BLE001 — 어떤 고장이든 결과표에 남긴다
            state, note = FAIL, f"{type(e).__name__}: {e}"
        _results.append((name, state, note))
        mark = {PASS: "  OK  ", FAIL: " 실패 ", WARN: " 주의 "}[state]
        print(f"[{mark}] {name}" + (f"\n          {note}" if note else ""))
        return fn
    return deco


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="", help="gguf 파일 경로. 주면 모델 서버까지 확인한다")
    ap.add_argument("--keep", action="store_true", help="임시 작업공간을 지우지 않는다")
    a = ap.parse_args()

    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass

    win = platform.system() == "Windows"
    print(f"맞장부 설치 검증 — {platform.system()} {platform.release()} · Python {platform.python_version()}")
    print(f"저장소: {ROOT}")
    if not win:
        print("(윈도우가 아니다 — 스크립트 자체가 도는지는 보이지만 윈도우 고유 고장은 재현되지 않는다)")
    print()

    tmp = Path(tempfile.mkdtemp(prefix="matjangbu-검증-"))       # 한글 이름을 일부러 넣는다
    ws_dir = tmp / "맞장부 작업공간"                              # 공백도 일부러 넣는다

    # ---------------- 환경
    @check("파이썬 3.10 이상")
    def _():
        v = sys.version_info
        ok = (v.major, v.minor) >= (3, 10)
        return (PASS if ok else FAIL), f"{platform.python_version()}" + ("" if ok else " — 3.10 이상이 필요하다")

    @check("표준 라이브러리만으로 임포트된다 (pip 패키지 0)")
    def _():
        import engine.pipeline, engine.report, web.server        # noqa: F401
        return PASS, ""

    @check("한글·공백이 든 경로에 작업공간을 만든다")
    def _():
        from engine.store import Workspace
        ws = Workspace(ws_dir)
        ws.init()
        missing = [p.name for p in (ws.inbox, ws.exports, ws.meta) if not p.is_dir()]
        return (PASS if not missing else FAIL), str(ws_dir) + (f" — 없는 폴더 {missing}" if missing else "")

    @check("cp949 로 못 적는 글자를 출력해도 죽지 않는다")
    def _():
        # 한국어 윈도우는 리다이렉트된 출력에 cp949 를 쓴다. 줄표(—)가 cp949 에 없다.
        buf = io.TextIOWrapper(io.BytesIO(), encoding="cp949", errors="strict")
        try:
            buf.write("모델 서버 없음 — 규칙까지만 돌린다")
            buf.flush()
            return PASS, "이 환경은 cp949 로도 적힌다"
        except UnicodeEncodeError:
            pass
        buf2 = io.TextIOWrapper(io.BytesIO(), encoding="cp949", errors="strict")
        buf2.reconfigure(encoding="utf-8", errors="replace")     # 진입점이 하는 것과 같은 조치
        buf2.write("모델 서버 없음 — 규칙까지만 돌린다")
        buf2.flush()
        return PASS, "cp949 로는 못 적지만 UTF-8 재설정으로 통과한다 (진입점이 같은 조치를 한다)"

    @check("공백이 든 모델 경로가 쪼개지지 않는다")
    def _():
        from engine.model import server_argv
        p = r"C:\Users\홍 길동\models\qwen1.5b.gguf"
        argv = server_argv(p, 4, 8107)
        return (PASS if p in argv else FAIL), ("" if p in argv else f"경로가 깨졌다: {argv}")

    # ---------------- 엔진 파이프라인 (모델 없이)
    @check("샘플 은행 CSV 를 규칙만으로 끝까지 돌린다")
    def _():
        from engine.csvin import decode
        from engine.pipeline import import_csv
        from engine.roster import Roster
        from engine.store import Workspace
        ws = Workspace(ws_dir)
        ws.save_roster(Roster.load(ROOT / "samples" / "roster.csv"))
        text = decode((ROOT / "samples" / "weeks" / "2026-W10.csv").read_bytes())
        rows = [e["row"] for e in import_csv(ws, text, "2026-W10", "", "2026-W10.csv", model=None)
                if e["event"] == "line"]
        auto = sum(1 for r in rows if r["state"] == "auto")
        ok = len(rows) > 0 and auto > 0
        return (PASS if ok else FAIL), f"줄 {len(rows)}개 · 규칙 자동 {auto}개 · 확인 필요 {len(rows) - auto}개"

    @check("CRLF 로 바뀐 CSV 도 같은 결과를 낸다 (Git for Windows autocrlf)")
    def _():
        from engine.csvin import parse_bank_csv
        raw = (ROOT / "samples" / "weeks" / "2026-W10.csv").read_bytes().decode("utf-8-sig")
        lf = parse_bank_csv(raw.replace("\r\n", "\n"))
        crlf = parse_bank_csv(raw.replace("\r\n", "\n").replace("\n", "\r\n"))
        ok = len(lf.rows) == len(crlf.rows) and [r.raw for r in lf.rows] == [r.raw for r in crlf.rows]
        return (PASS if ok else FAIL), f"LF {len(lf.rows)}줄 · CRLF {len(crlf.rows)}줄"

    @check("내보낸 CSV 가 엑셀에서 안 깨진다 (UTF-8 BOM)")
    def _():
        from engine.report import export
        from engine.store import Workspace
        ws = Workspace(ws_dir)
        name, text = export(ws, "week", week="2026-W10")
        data = (ws.exports / name).read_bytes()
        has_bom = data.startswith(b"\xef\xbb\xbf")
        kor = "이름" in data.decode("utf-8-sig")
        return (PASS if has_bom and kor else FAIL), f"{name} · BOM {'있음' if has_bom else '없음'} · 한글 {'정상' if kor else '깨짐'}"

    # ---------------- 웹 서버
    port = free_port()

    @check(f"로컬 화면 서버가 뜨고 세 페이지가 열린다 (127.0.0.1:{port})")
    def _():
        from web.server import Config, make_server
        srv = make_server(Config(site_dir=ROOT / "site", mode="local", workspace=ws_dir),
                          host="127.0.0.1", port=port)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            bad = []
            for path in ("/", "/install/", "/try/"):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=10) as r:
                    if r.status != 200 or "text/html" not in r.headers.get("Content-Type", ""):
                        bad.append(f"{path} → {r.status} {r.headers.get('Content-Type')}")
            return (PASS if not bad else FAIL), "; ".join(bad) or "/ · /install/ · /try/ 전부 200 text/html"
        finally:
            srv.shutdown()
            srv.server_close()

    port2 = free_port()

    @check("CSS·JS 가 올바른 MIME 으로 나간다 (윈도우 레지스트리 함정)")
    def _():
        from web.server import Config, make_server
        assets = sorted((ROOT / "site" / "try" / "assets").glob("*.js")) + \
            sorted((ROOT / "site" / "try" / "assets").glob("*.css")) + \
            sorted((ROOT / "site").rglob("*.css"))
        if not assets:
            return WARN, "site/try/assets 에 빌드 산출물이 없다 — cd ui && npm run build 먼저"
        srv = make_server(Config(site_dir=ROOT / "site", mode="local", workspace=ws_dir),
                          host="127.0.0.1", port=port2)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        want = {".js": "application/javascript", ".css": "text/css"}
        try:
            bad = []
            for f in assets:
                rel = f.relative_to(ROOT / "site").as_posix()
                with urllib.request.urlopen(f"http://127.0.0.1:{port2}/{rel}", timeout=10) as r:
                    got = r.headers.get("Content-Type", "").split(";")[0].strip()
                    if got != want[f.suffix]:
                        bad.append(f"{rel} → {got} (기대 {want[f.suffix]})")
            return (PASS if not bad else FAIL), "; ".join(bad) or f"{len(assets)}개 파일 전부 정상"
        finally:
            srv.shutdown()
            srv.server_close()

    # ---------------- 모델 (선택)
    @check("llama-server 가 PATH 에 있다")
    def _():
        exe = shutil.which("llama-server")
        if exe:
            return PASS, exe
        return WARN, "없다 — 규칙 2단까지만 돌고 남은 줄은 「모델 미실행」이 된다"

    if a.model:
        model_path = os.path.expanduser(a.model)

        @check("모델 파일이 있고 크기가 그럴듯하다")
        def _():
            p = Path(model_path)
            if not p.is_file():
                return FAIL, f"없다: {p}"
            mb = p.stat().st_size / 1024 / 1024
            return (PASS if mb > 200 else FAIL), f"{p.name} · {mb:.0f}MB"

        @check("모델 서버가 뜨고 응답한다")
        def _():
            from engine.model import health, server_argv
            exe = shutil.which("llama-server")
            if not exe:
                return WARN, "llama-server 가 없어 건너뛴다"
            mport = free_port()
            argv = server_argv(model_path, max(1, (os.cpu_count() or 4) // 2), mport)
            argv[0] = exe
            proc = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                url = f"http://127.0.0.1:{mport}"
                for _ in range(120):                              # 최대 2분 — 첫 로딩이 느린 PC 가 있다
                    if proc.poll() is not None:
                        return FAIL, f"모델 서버가 바로 죽었다 (종료 코드 {proc.returncode})"
                    if health(url, timeout=2):
                        return PASS, f"{url} 응답"
                    threading.Event().wait(1)
                return FAIL, "2분 안에 응답하지 않았다"
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
    else:
        print("[ 건너뜀 ] 모델 서버 — --model 로 gguf 경로를 주면 확인한다")

    if not a.keep:
        shutil.rmtree(tmp, ignore_errors=True)
    else:
        print(f"\n임시 작업공간을 남겼다: {tmp}")

    # ---------------- 정리
    fails = [r for r in _results if r[1] == FAIL]
    warns = [r for r in _results if r[1] == WARN]
    print()
    print(f"검사 {len(_results)}개 — 통과 {len(_results) - len(fails) - len(warns)} · 주의 {len(warns)} · 실패 {len(fails)}")
    if fails:
        print("\n고쳐야 하는 것:")
        for name, _, note in fails:
            print(f"  · {name} — {note}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
