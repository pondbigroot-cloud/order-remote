"""배민 자동화 1단계 점검. 화면을 읽어 저장만 하며, 아무 금액도 바꾸지 않는다.

  python check.py phone "내 가게 이름"   공폰의 가게 목록을 내리며 읽기
  python check.py site                   사장님 사이트 화면 저장
"""
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
SITE = "https://self.baemin.com"
PAGES = 8  # 목록을 몇 화면까지 내려볼지
REMOTE_XML = "/sdcard/baemin_check.xml"


class Stop(Exception):
    """사용자에게 그대로 보여줄 오류."""


def find_adb():
    for p in (HERE / "platform-tools/adb.exe", HERE / "platform-tools/adb"):
        if p.exists():
            return str(p)
    found = shutil.which("adb")
    if not found:
        raise Stop("adb가 없습니다. platform-tools 폴더를 check.py 옆에 두세요.")
    return found


def run(adb, *args):
    try:
        return subprocess.run([adb, *args], capture_output=True, timeout=40)
    except subprocess.TimeoutExpired:
        raise Stop("공폰이 응답하지 않습니다. 케이블을 다시 연결하고 실행하세요.")


def check_device(adb):
    out = run(adb, "devices").stdout.decode("utf-8", "replace")
    rows = [l.split() for l in out.splitlines()[1:] if l.strip() and l[0] != "*"]
    if not rows:
        raise Stop("공폰이 안 보입니다. USB 디버깅과 케이블을 확인하세요.")
    if len(rows) > 1:
        raise Stop("폰이 여러 대 연결되어 있습니다. 공폰만 남겨주세요.")
    if rows[0][1] != "device":
        raise Stop("공폰 화면에서 'USB 디버깅 허용'을 눌러주세요. 상태: " + rows[0][1])


def dump(adb):
    """현재 화면의 구조(XML). 배너가 움직이면 실패할 수 있어 재시도한다."""
    for _ in range(4):
        run(adb, "shell", "rm", "-f", REMOTE_XML)  # 이전 화면을 잘못 읽지 않게
        run(adb, "shell", "uiautomator", "dump", REMOTE_XML)
        data = run(adb, "exec-out", "cat", REMOTE_XML).stdout
        if b"<hierarchy" in data:
            return data
        time.sleep(1.5)
    return None


def texts(data):
    out = []
    for n in ET.fromstring(data).iter("node"):
        for key in ("text", "content-desc"):
            if n.get(key, "").strip():
                out.append(n.get(key).strip())
    return out


def squash(s):
    return re.sub(r"\s+", "", s).lower()


def phone(store, out):
    adb = find_adb()
    check_device(adb)
    sizes = re.findall(r"(\d+)x(\d+)", run(adb, "shell", "wm", "size").stdout.decode())
    if not sizes:
        raise Stop("공폰 화면 크기를 읽지 못했습니다.")
    w, h = map(int, sizes[-1])
    input("공폰에서 순위를 볼 가게 목록을 맨 위로 열어두고 Enter를 누르세요. ")

    read = shots = 0
    found = None
    previous = None
    for i in range(1, PAGES + 1):
        data = dump(adb)
        words = texts(data) if data else []
        if words and words == previous:
            print("목록 끝에 도달했습니다.")
            break
        previous = words or previous
        if data:
            (out / f"phone_{i:02}.xml").write_bytes(data)
        png = run(adb, "exec-out", "screencap", "-p").stdout
        if png.startswith(b"\x89PNG"):
            (out / f"phone_{i:02}.png").write_bytes(png)
            shots += 1
        if words:
            read += 1
        if found is None and any(squash(store) in squash(t) for t in words):
            found = i
        print(f"  {i}번째 화면: 글자 {len(words)}개")
        if i < PAGES:
            # 천천히 밀어서 가게가 눌리지 않게 하고, 화면이 겹치도록 조금만 이동
            run(adb, "shell", "input", "swipe", str(w // 2), str(h * 3 // 4),
                str(w // 2), str(h * 2 // 5), "900")
            time.sleep(1.5)

    print()
    print(f"글자를 읽은 화면: {read}개 / 저장된 스크린샷: {shots}개")
    if found:
        print(f"[성공] '{store}'을(를) {found}번째 화면에서 찾았습니다.")
    elif read:
        print(f"[확인 필요] 글자는 읽히지만 '{store}'은(는) 못 찾았습니다.")
    else:
        print("[실패] 화면 글자를 읽지 못했습니다. 스크린샷 글자 인식이 필요합니다.")


def site(out):
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        raise Stop("먼저 실행하세요: python -m pip install playwright")
    with sync_playwright() as p:
        try:
            ctx = p.chromium.launch_persistent_context(
                str(HERE / "profile"), channel="msedge", headless=False, no_viewport=True)
        except Error as e:
            raise Stop("Edge를 열지 못했습니다. 이 프로그램이 연 창을 모두 닫고 "
                       "다시 실행하세요.\n" + str(e)[:300])
        try:
            ctx.pages[0].goto(SITE)
        except Error:
            print("자동 접속이 안 됐습니다. 열린 창에서 직접 이동해주세요.")
        print("열린 창에서 직접 로그인하고, 우가클 금액 변경 화면까지 이동하세요.")
        input("금액 입력칸이 보이면 (저장은 누르지 말고) Enter를 누르세요. ")
        saved = save_pages(ctx, out)
        ctx.close()
    if not saved:
        raise Stop("저장된 화면이 없습니다. 창을 닫지 말고 다시 해보세요.")
    print(f"[성공] 화면 파일 {saved}개를 저장했습니다.")


def save_pages(ctx, out):
    saved = 0
    for i, page in enumerate(ctx.pages, 1):
        try:
            page.screenshot(path=str(out / f"site_{i}.png"), full_page=True)
        except Exception as e:
            print("스크린샷 실패:", str(e)[:100])
        for j, frame in enumerate(page.frames):
            try:
                (out / f"site_{i}_{j}.html").write_text(frame.content(), encoding="utf-8")
                saved += 1
            except Exception as e:
                print("화면 저장 실패:", str(e)[:100])
    return saved


def main():
    args = sys.argv[1:]
    if not (args == ["site"] or (len(args) == 2 and args[0] == "phone" and args[1].strip())):
        raise Stop(__doc__)
    out = HERE / "result" / datetime.now().strftime("%Y%m%d_%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    site(out) if args[0] == "site" else phone(args[1], out)
    print("저장 위치:", out)


if __name__ == "__main__":
    try:
        main()
    except Stop as e:
        sys.exit(str(e))
