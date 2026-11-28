#!/usr/bin/env python3
"""팝콘D스퀘어 빈자리 알림 (매진 -> 예매가능 전환 시 디스코드 알림)

사용법:
  export DISCORD_WEBHOOK_URL='https://discord.com/api/webhooks/...'
  python3 watch.py            # 계속 감시
  python3 watch.py --test     # 디스코드 알림 테스트 1회
  python3 watch.py --once     # 1회 확인 (GitHub Actions용, state.json에 상태 저장)
"""
import json
import os
import random
import ssl
import sys
import time
import urllib.request
from datetime import datetime

API = (
    "https://popcondplay.ustraticket.com/api/public/product/ticket/turn/info"
    "?productMasterCode=1056&salePatternCode=1&languageCode=ko"
    "&productPatternCode=0001&partnerCode=10001"
)
BOOK_URL = (
    "https://popcondplay.ustraticket.com/product/ticket/view"
    "?productMasterCode=1056&salePatternCode=1&alive=true"
)
INTERVAL = 60  # 초. 너무 줄이지 마세요 (응답이 1.7MB라 서버 부담 + 차단 위험)
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36"
)
_CA = "/etc/ssl/cert.pem"  # macOS 시스템 인증서 (python.org 파이썬 SSL 오류 방지)
CTX = ssl.create_default_context(cafile=_CA if os.path.exists(_CA) else None)


def _load_dotenv():
    """같은 폴더의 .env 파일(KEY=VALUE)을 환경변수로 읽기 (이미 있으면 유지)"""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip("'\""))


_load_dotenv()
WEBHOOK = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()


def log(msg):
    print(f"[{datetime.now():%m-%d %H:%M:%S}] {msg}", flush=True)


def fetch_turns():
    req = urllib.request.Request(
        API,
        headers={
            "User-Agent": UA,
            "Accept": "*/*",
            "X-Requested-With": "XMLHttpRequest",
            "Referer": BOOK_URL,
        },
    )
    with urllib.request.urlopen(req, timeout=30, context=CTX) as r:
        body = json.load(r)
    if body.get("resultCode") != "0000":
        raise RuntimeError(f"API 오류: {body.get('resultCode')} {body.get('resultMessage')}")
    return body["data"]


def notify(text):
    if not WEBHOOK:
        log("(웹훅 미설정) " + text)
        return
    data = json.dumps({"content": text}).encode()
    req = urllib.request.Request(
        WEBHOOK, data=data,
        headers={"Content-Type": "application/json", "User-Agent": "seat-watch/1.0"},
    )
    urllib.request.urlopen(req, timeout=15, context=CTX).read()


STATE_FILE = os.environ.get("STATE_FILE", "state.json")


def check(prev_open):
    """한 번 조회해서 새로 열린 회차를 알리고, 현재 예매가능 turnSequence 집합을 반환"""
    turns = fetch_turns()
    now_open = {t["turnSequence"]: t for t in turns if t.get("soldOutYn") != "Y"}
    if prev_open is None:
        log(f"감시 시작: 회차 {len(turns)}개, 현재 예매가능 {len(now_open)}개")
        prev_open = set()  # 처음 볼 때 이미 열려 있으면 바로 알림
    newly = [t for k, t in now_open.items() if k not in prev_open]
    if newly:
        lines = [f"• {t['turnDateView']} {t['turnTimeView']}"
                 for t in sorted(newly, key=lambda t: t["turnDateTime"])]
        msg = "🎟️ **빈자리 발생!**\n" + "\n".join(lines) + f"\n{BOOK_URL}"
        log(msg.replace("\n", " | "))
        notify(msg)
    else:
        log(f"변화 없음 (예매가능 {len(now_open)}개)")
    return set(now_open)


def run_once():
    """GitHub Actions용: 이전 상태를 파일에서 읽고 1회 확인 후 저장"""
    prev = None
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE) as f:
            prev = set(json.load(f))
    now = check(prev)
    with open(STATE_FILE, "w") as f:
        json.dump(sorted(now), f)


def run_loop():
    """로컬용: 계속 감시"""
    prev = None
    fail = 0
    while True:
        try:
            prev = check(prev)
            fail = 0
        except Exception as e:  # 네트워크 오류 등
            fail += 1
            log(f"오류 {fail}회: {e}")
            if fail == 5:
                try:
                    notify(f"⚠️ 빈자리 감시가 연속 5회 실패했습니다: {e}")
                except Exception:
                    pass
        time.sleep(INTERVAL + random.uniform(0, 10))


def main():
    if "--test" in sys.argv:
        notify("✅ 빈자리 알림 테스트 메시지입니다.")
        log("테스트 알림 전송 완료")
        return
    if not WEBHOOK:
        log("⚠️ DISCORD_WEBHOOK_URL 이 없어 터미널에만 출력합니다.")
    if "--once" in sys.argv:
        run_once()
    else:
        run_loop()


if __name__ == "__main__":
    main()
