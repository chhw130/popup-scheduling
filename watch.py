#!/usr/bin/env python3
"""팝콘D스퀘어 빈자리 알림 (매진 -> 예매가능 전환 시 디스코드 알림)

사용법:
  export DISCORD_WEBHOOK_URL='https://discord.com/api/webhooks/...'
  python3 watch.py            # 계속 감시
  python3 watch.py --test     # 디스코드 알림 테스트 1회
  python3 watch.py --test-vacancy  # 빈자리 알림 예시 메시지 전송 (--mention 붙이면 @everyone 포함)
  python3 watch.py --once     # 1회 확인 (GitHub Actions용, state.json에 상태 저장)
"""
import gzip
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
# 디스코드 알림에 넣는 예매 링크
RESERVE_URL = "https://www.popcondplay.com/reserve/view/121"
# API 호출 시 Referer로 쓰는 예매 페이지
BOOK_URL = (
    "https://popcondplay.ustraticket.com/product/ticket/view"
    "?productMasterCode=1056&salePatternCode=1&alive=true"
)
# 확인 간격(초): 매번 MIN~MAX 사이 무작위. 20초 아래로 줄이지 말 것 (집 IP 차단 위험)
INTERVAL_MIN, INTERVAL_MAX = 20, 40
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
            "Accept-Encoding": "gzip",  # 1.65MB -> 약 19KB
            "X-Requested-With": "XMLHttpRequest",
            "Referer": BOOK_URL,
        },
    )
    with urllib.request.urlopen(req, timeout=30, context=CTX) as r:
        raw = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
        body = json.loads(raw)
    if body.get("resultCode") != "0000":
        raise RuntimeError(f"API 오류: {body.get('resultCode')} {body.get('resultMessage')}")
    return body["data"]


def notify(text, mention_everyone=False):
    """디스코드 전송. mention_everyone=True면 @everyone 멘션(빈자리 알림 전용)"""
    if mention_everyone:
        text = "@everyone " + text
    if not WEBHOOK:
        log("(웹훅 미설정) " + text)
        return
    payload = {
        "content": text,
        # 명시한 경우에만 @everyone 핑이 가도록 제한
        "allowed_mentions": {"parse": ["everyone"] if mention_everyone else []},
    }
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        WEBHOOK, data=data,
        headers={"Content-Type": "application/json", "User-Agent": "seat-watch/1.0"},
    )
    urllib.request.urlopen(req, timeout=15, context=CTX).read()


STATE_FILE = os.environ.get("STATE_FILE", "state.json")
# 테스트용: N>0이면 매 확인마다 오늘부터 N일치 회차 현황을 디스코드로 보냄 (.env에서 설정)
REPORT_DAYS = int(os.environ.get("REPORT_DAYS", "0") or 0)
# 작동 확인(하트비트) 메시지 주기(시간). 0이면 끔
# 연속 N회 이상 실패했다가 성공하면 복구 알림 (짧은 일시 오류는 무시)
RECOVERY_MIN_FAILS = 3
HEARTBEAT_HOURS = float(os.environ.get("HEARTBEAT_HOURS", "3") or 0)


def build_report(turns, days):
    today = datetime.now().date()
    by_date = {}
    for t in sorted(turns, key=lambda t: t["turnDateTime"]):
        d = datetime.strptime(t["turnDate"], "%Y%m%d").date()
        if 0 <= (d - today).days < days:
            mark = "❌" if t.get("soldOutYn") == "Y" else "✅"
            by_date.setdefault(t["turnDateView"], []).append(f"{t['turnTimeView']}{mark}")
    if not by_date:
        return f"📋 [{datetime.now():%H:%M}] 오늘부터 {days}일 내 회차 없음"
    lines = [f"📋 **[{datetime.now():%H:%M}] {days}일치 현황** (❌매진 ✅가능)"]
    for date, items in by_date.items():
        lines.append(f"**{date}** " + " ".join(items))
    msg = "\n".join(lines)
    return msg if len(msg) <= 1900 else msg[:1890] + "\n…(생략)"


def build_vacancy_msg(turns):
    lines = [f"• {t['turnDateView']} {t['turnTimeView']}"
             for t in sorted(turns, key=lambda t: t["turnDateTime"])]
    return (
        "🎟️ **빈자리 발생!**\n"
        + "\n".join(lines)
        + f"\n\n👉 **[예매하러 가기]({RESERVE_URL})**"
        + "\n(로그인 후 해당 날짜·회차 선택)"
    )


SHIFTS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shifts.json")


def load_shifts():
    """근무표(shifts.json). 없거나 깨졌으면 필터 없이 전부 알림"""
    try:
        with open(SHIFTS_FILE, encoding="utf-8") as f:
            d = json.load(f)
        return d.get("rules", {}), d.get("shifts", {})
    except FileNotFoundError:
        return {}, {}
    except Exception as e:
        log(f"shifts.json 읽기 실패, 필터 없이 알림: {e}")
        return {}, {}


def shift_allows(t, rules, shifts):
    """그날 근무 규칙상 이 회차를 알릴지. (허용 여부, 근무코드)"""
    date = f"{t['turnDate'][:4]}-{t['turnDate'][4:6]}-{t['turnDate'][6:8]}"
    code = shifts.get(date)
    rule = rules.get(code) if code else None
    if not rule:
        return True, code
    tm = t["turnTimeView"]  # "HH:MM" 형식이라 문자열 비교 가능
    if "from" in rule and tm < rule["from"]:
        return False, code
    if "before" in rule and tm >= rule["before"]:
        return False, code
    return True, code


def build_conflict_msg(items):
    lines = [f"• {t['turnDateView']} {t['turnTimeView']} ({code} 근무)"
             for t, code in sorted(items, key=lambda x: x[0]["turnDateTime"])]
    return (
        "🔕 **빈자리 발생 (근무와 겹침)**\n"
        + "\n".join(lines)
        + f"\n[예매 페이지]({RESERVE_URL})"
    )


def check(prev_open):
    """한 번 조회해서 새로 열린 회차를 알리고, 현재 예매가능 turnSequence 집합을 반환"""
    turns = fetch_turns()
    now_open = {t["turnSequence"]: t for t in turns if t.get("soldOutYn") != "Y"}
    if prev_open is None:
        log(f"감시 시작: 회차 {len(turns)}개, 현재 예매가능 {len(now_open)}개")
        prev_open = set()  # 처음 볼 때 이미 열려 있으면 바로 알림
    newly = [t for k, t in now_open.items() if k not in prev_open]
    if newly:
        rules, shifts = load_shifts()  # 매번 읽어서 근무표 수정 시 재시작 불필요
        kept, conflict = [], []
        for t in newly:
            ok, code = shift_allows(t, rules, shifts)
            if ok:
                kept.append(t)
            else:
                conflict.append((t, code))
        if kept:  # 갈 수 있는 회차: @everyone 멘션
            msg = build_vacancy_msg(kept)
            log(msg.replace("\n", " | "))
            notify(msg, mention_everyone=True)
        if conflict:  # 근무와 겹치는 회차: 멘션 없이 참고용으로만
            msg = build_conflict_msg(conflict)
            log(msg.replace("\n", " | "))
            notify(msg)
    else:
        log(f"변화 없음 (예매가능 {len(now_open)}개)")
    if REPORT_DAYS > 0:
        notify(build_report(turns, REPORT_DAYS))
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


def safe_notify(text):
    try:
        notify(text)
    except Exception as e:
        log(f"디스코드 전송 실패: {e}")


def short_error(e):
    """자주 나는 오류를 짧은 한국어 설명으로"""
    m = str(e)
    if "Errno 8" in m or "nodename nor servname" in m or "Name or service not known" in m:
        return "DNS 실패 (인터넷 끊김)"
    if "timed out" in m:
        return "응답 시간 초과"
    if "HTTP Error" in m:
        return m.replace("HTTP Error", "HTTP")[:40]
    return m[:40]


def build_error_table(runs):
    """연속된 같은 오류를 한 줄로 묶어 디스코드 코드블록 표로"""
    if not runs:
        return "✅ 오류 없음"
    rows = []
    for r in runs:
        when = r["start"].strftime("%H:%M:%S")
        if r["end"] != r["start"]:
            when += "~" + r["end"].strftime("%H:%M:%S")
        rows.append((when, r["count"], r["msg"]))
    w0 = max(len(x[0]) for x in rows)
    # 한글은 고정폭 글꼴에서 2칸이라 헤더 패딩을 따로 맞춤
    lines = [f"{'시각':<{w0 - 2}}   횟수  오류", "-" * (w0 + 26)]
    lines += [f"{a:<{w0}}  {b:>3}회  {c}" for a, b, c in rows]
    table = "\n".join(lines)
    if len(table) > 1500:
        table = table[:1500] + "\n…(생략)"
    return f"⚠️ 오류 {len(runs)}건\n```\n{table}\n```"


def run_loop():
    """로컬용: 계속 감시 + HEARTBEAT_HOURS마다 생존 신호(오류 내역 표 포함)"""
    prev = None
    fail = 0
    ok_count = err_count = 0
    err_runs = []      # 이번 하트비트 구간의 오류 묶음: {start, end, count, msg}
    in_error = False   # 직전 확인이 실패였는지 (연속 오류 묶기용)
    outage_start = None  # 연속 실패가 시작된 시각 (복구 알림용)
    outage_err = ""
    started = last_hb = time.time()  # 벽시계 기준이라 잠자기 후 깨어나면 바로 하트비트 판단
    last_check = None
    safe_notify(f"🟢 빈자리 감시 시작 ({datetime.now():%m-%d %H:%M}) — "
                f"{HEARTBEAT_HOURS:g}시간마다 작동 확인 메시지를 보냅니다.")
    while True:
        now_ts = time.time()
        # 확인 간격이 비정상적으로 벌어졌으면 (잠자기 등) 알림
        if last_check and now_ts - last_check > 300:
            gap = int((now_ts - last_check) / 60)
            safe_notify(f"⏸️ 약 {gap}분간 감시가 멈춰 있었습니다 (잠자기 등). 지금 재개합니다.")
        last_check = now_ts
        try:
            prev = check(prev)
            # 연속 실패 뒤 복구되면 알림 (끊긴 동안엔 디스코드로도 못 보내므로)
            if fail >= RECOVERY_MIN_FAILS and outage_start:
                now = datetime.now()
                mins = int((now - outage_start).total_seconds() // 60)
                safe_notify(f"🔌 **연결 복구** — 약 {mins}분간 확인 실패 "
                            f"({outage_start:%H:%M}~{now:%H:%M}, {fail}회, {outage_err})\n"
                            f"그 사이 빈자리 확인을 못 했습니다. 지금부터 정상 감시합니다.")
                log(f"복구 알림 전송 ({mins}분, {fail}회)")
            fail = 0
            outage_start = None
            ok_count += 1
            in_error = False
        except Exception as e:  # 네트워크 오류 등
            fail += 1
            err_count += 1
            log(f"오류 {fail}회: {e}")
            msg, t = short_error(e), datetime.now()
            if fail == 1:
                outage_start, outage_err = t, msg
            if in_error and err_runs and err_runs[-1]["msg"] == msg:
                err_runs[-1]["end"] = t
                err_runs[-1]["count"] += 1
            else:
                err_runs.append({"start": t, "end": t, "count": 1, "msg": msg})
            in_error = True
            if fail == 5:
                safe_notify(f"⚠️ 빈자리 감시가 연속 5회 실패했습니다: {e}")

        if HEARTBEAT_HOURS > 0 and time.time() - last_hb >= HEARTBEAT_HOURS * 3600:
            open_n = len(prev) if prev is not None else "?"
            up_h = (time.time() - started) / 3600
            msg = (f"💓 **작동 중** ({datetime.now():%m-%d %H:%M}, 가동 {up_h:.1f}시간)\n"
                   f"최근 {HEARTBEAT_HOURS:g}시간: 확인 성공 {ok_count}회 / 실패 {err_count}회\n"
                   f"현재 예매가능 회차: {open_n}개\n"
                   + build_error_table(err_runs))
            safe_notify(msg)
            log("하트비트 전송")
            last_hb = time.time()
            ok_count = err_count = 0
            err_runs = []
            in_error = False

        time.sleep(random.uniform(INTERVAL_MIN, INTERVAL_MAX))


def main():
    if "--test-vacancy" in sys.argv:
        sample = [
            {"turnDateView": "2026.11.30", "turnTimeView": "14:00", "turnDateTime": "2026-11-30 14:00:00"},
            {"turnDateView": "2026.12.02", "turnTimeView": "18:30", "turnDateTime": "2026-12-02 18:30:00"},
        ]
        notify("🧪 **[테스트] 실제 빈자리 아님**\n" + build_vacancy_msg(sample),
               mention_everyone="--mention" in sys.argv)
        log("빈자리 테스트 알림 전송 완료")
        return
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
