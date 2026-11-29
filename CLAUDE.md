# popup-scheduling (팝콘D스퀘어 빈자리 알림)

팝콘D스퀘어 예매 페이지(ustraticket)에서 매진 회차에 빈자리가 생기면 디스코드로 알림을 보내는 스크립트.
**알림만 보낸다. 예매는 사람이 직접 한다** (자동 예매·대기열/캡차 우회는 하지 않음 — 사이트 약관 위반 소지).

- 대상 페이지: https://popcondplay.ustraticket.com/product/ticket/view?productMasterCode=1056&salePatternCode=1&alive=true
- 회차 기간: 2026-11-28 ~ 2026-12-10

## 구조

| 파일 | 역할 |
|---|---|
| `watch.py` | 감시 스크립트 (Python 표준 라이브러리만 사용) |
| `com.popcon.seatwatch.plist` | macOS launchd 에이전트 설정 (`~/Library/LaunchAgents/`에 복사해 사용) |
| `.env` | `DISCORD_WEBHOOK_URL=...` (gitignore, 커밋 금지) |
| `watch.log` | 실행 로그 (gitignore) |
| `state.json` | `--once` 모드의 직전 상태 (gitignore) |

## 데이터 소스

```
GET https://popcondplay.ustraticket.com/api/public/product/ticket/turn/info
    ?productMasterCode=1056&salePatternCode=1&languageCode=ko
    &productPatternCode=0001&partnerCode=10001
```

- **로그인/쿠키 불필요** (페이지는 로그인 필요하지만 이 API는 익명 호출 가능)
- 응답 `data[]` = 회차 목록 (~243개, 약 1.7MB). 회차별 주요 필드:
  `turnSequence`(ID), `turnDateView`, `turnTimeView`, `turnDateTime`, `soldOutYn`
- **잔여 좌석 수는 없음** — `soldOutYn`(Y/N)으로 예매 가능 여부만 판단
- `resultCode != "0000"` 이면 오류

## 동작

- 20~40초 사이 무작위 간격으로 조회 (`INTERVAL_MIN`, `INTERVAL_MAX`). 20초 아래로는 줄이지 않는다 (집 IP가 차단되면 브라우저 예매도 막힘).
- `Accept-Encoding: gzip`으로 받는다 (응답 1.65MB → 약 19KB).
- `soldOutYn != "Y"`로 **새로 바뀐** 회차만 알림 (다시 매진됐다가 풀리면 재알림)
- 시작 시점에 이미 열려 있는 회차도 알림
- 근무표 필터 (`shifts.json`, gitignore — 공개 저장소라 개인 근무표는 커밋하지 않음): 회차 날짜의 근무가 `D`(데이)면 16:00 이후 회차만, `E`(이브닝)면 12:00 이전 회차만 `@everyone` 멘션 알림. 근무와 겹치는 회차는 멘션 없이 🔕 "근무와 겹침" 메시지로 따로 보냄. `off`·`N`·근무표에 없는 날은 전부 멘션 알림. 매 확인마다 파일을 다시 읽으므로 수정 후 재시작 불필요
- 빈자리 알림에만 `@everyone` 멘션 (`allowed_mentions`로 다른 메시지는 핑 안 감)
- 연속 5회 실패 시 디스코드로 경고
- 연속 3회 이상 실패했다가 다시 성공하면 🔌 복구 알림 (끊긴 시각~복구 시각, 횟수, 원인). 인터넷이 끊긴 동안엔 경고·하트비트가 전송되지 않으므로 이걸로 사후 확인

실행 모드:
```bash
python3 watch.py           # 계속 감시 (launchd가 이 모드로 실행)
python3 watch.py --once    # 1회 확인 후 state.json 저장
python3 watch.py --test    # 디스코드 테스트 메시지
python3 watch.py --test-vacancy  # 빈자리 알림 예시 메시지 (레이아웃 확인용, --mention 붙이면 @everyone 포함)
```

`.env` 설정:
- `DISCORD_WEBHOOK_URL` — 디스코드 웹훅 (필수)
- `REPORT_DAYS` — 테스트용. N>0이면 매 확인마다 오늘부터 N일치 회차 현황(❌매진/✅가능)을 전송. 평소엔 `0`
- `HEARTBEAT_HOURS` — 작동 확인 메시지 주기(시간, 기본 3). `0`이면 끔. 시작 시 🟢, 주기마다 💓(성공/실패 횟수 + 그 구간의 오류 표: 연속된 같은 오류는 `시작~끝 시각, 횟수`로 묶음. 없으면 `✅ 오류 없음`), 확인 간격이 5분 넘게 벌어지면(잠자기 등) ⏸️ 알림
- `.env` 수정 후에는 launchd 재시작 필요

빈자리 알림에는 예매 링크(`[예매하러 가기]` → `RESERVE_URL` = https://www.popcondplay.com/reserve/view/121)가 붙는다. `BOOK_URL`(ustraticket 페이지)은 API 호출의 Referer로만 쓴다. 특정 회차로 바로 가는 딥링크 형식은 미확인이라 예매 페이지까지만 연결된다.

## 운영 (launchd)

```bash
tail -f ~/popcon-watch/watch.log                                   # 로그
launchctl kickstart -k gui/$(id -u)/com.popcon.seatwatch           # 재시작 (.env 수정 후 필요)
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.popcon.seatwatch.plist  # 등록
launchctl bootout gui/$(id -u)/com.popcon.seatwatch                # 중지
```

- `RunAtLoad` + `KeepAlive`: 로그인 시 자동 시작, 죽으면 재시작
- `caffeinate -i`로 유휴 잠자기 방지. **노트북 뚜껑을 닫으면 멈춤**
- plist의 Python 경로는 `/Library/Frameworks/Python.framework/Versions/3.11/bin/python3` (python.org 설치본) 고정

## 주의 / 시행착오

- **GitHub Actions에서는 동작하지 않음**: 사이트가 GitHub 러너(해외 클라우드 IP)에 `403 Forbidden`을 반환. 그래서 Actions 워크플로는 제거하고 로컬 launchd로 전환했다. 한국 리전 클라우드는 데이터센터 IP 전체 차단 여부가 미확인.
- **SSL 오류**: python.org 파이썬은 기본 인증서가 없어 `CERTIFICATE_VERIFY_FAILED` 발생 → `/etc/ssl/cert.pem`(macOS 시스템 인증서)을 쓰도록 처리함 (없으면 기본값).
- 웹훅 URL·세션 쿠키 등 비밀값은 코드/커밋에 넣지 않는다. 웹훅은 `.env`에만.

## 종료 후 정리 (12/10 이후)

1. `launchctl bootout gui/$(id -u)/com.popcon.seatwatch`
2. `rm ~/Library/LaunchAgents/com.popcon.seatwatch.plist`
3. 디스코드 채널 설정 → 연동 → 웹후크 삭제
4. (사용했다면) cron-job.org 작업, GitHub fine-grained 토큰 삭제
