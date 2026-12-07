# 오늘의 경제 공부

손에 잡히는 경제 · 삼프로TV · 슈카월드 · 한경 코리아마켓, 하루 다섯 편으로 끝내는 경제 루틴.
정적 페이지 한 장 + 하루 네 번 도는 수집 스크립트로 돌아갑니다.

- 사이트: <https://jiwonnana.github.io/Economy/>
- 데이터: `data/episodes.json` (자동 생성, 직접 고치지 마세요)

## 구성

| 경로 | 역할 |
| --- | --- |
| `index.html` | 화면 전체. `data/episodes.json`을 읽어 카드·최근 목록을 그림 |
| `scripts/fetch_episodes.py` | 세 채널 RSS 파싱 → `data/episodes.json` (표준 라이브러리만 사용) |
| `data/episodes.json` | 현재 에피소드 스냅샷 (Actions가 커밋) |
| `.github/workflows/update-feeds.yml` | 매일 KST 08:40 / 12:30 / 18:30 / 21:30 + 수동 실행 |

## 로컬에서 돌리기

```bash
python3 scripts/fetch_episodes.py          # data/episodes.json 갱신
python3 -m http.server 8000                # http://localhost:8000
```

## 수집 규칙

- **손에 잡히는 경제** — MBC 팟캐스트 RSS. `hand_today` = 최신 방송, `hand_prev` = 직전 날짜 방송.
  각 항목의 mp3 주소를 `<audio>`로 바로 재생.
- **삼프로TV / 슈카월드** — YouTube 채널 RSS. `/shorts/`가 아닌 최신 영상 우선, 없으면 최신 항목.
- **한경 코리아마켓** — YouTube 채널 RSS. 제목에 `30분` 또는 `한국경제신문`이 들어간 최신 영상 우선
  (「한국경제신문 30분 만에 읽기」), 없으면 `/shorts/` 제외 최신 영상.
- 채널 하나가 실패하면 직전 `data/episodes.json` 값을 이어 쓰고 `stale` 표시를 남깁니다.
  세 채널 모두 실패하면 파일을 건드리지 않고 종료 코드 1로 끝납니다.

## 체크 기록

브라우저 `localStorage`에 `eco_done_{YYYY-MM-DD}_{slotId}` 키로 저장합니다.
서버로 보내지 않으므로 기기·브라우저를 바꾸면 기록은 따라가지 않습니다.
