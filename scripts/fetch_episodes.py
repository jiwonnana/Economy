#!/usr/bin/env python3
"""오늘의 경제 공부 — RSS 수집 스크립트.

세 채널의 공개 RSS를 읽어 정적 사이트가 바로 쓸 수 있는 data/episodes.json 을 만든다.
표준 라이브러리만 사용한다(pip 설치 없이 GitHub Actions 에서 그대로 실행).

  python3 scripts/fetch_episodes.py [--data-dir DIR] [--quiet]

동작 원칙
- 3개 채널 중 하나라도 새로 받아오면 파일을 갱신한다.
- 일부 채널이 실패하면 기존 data/episodes.json 의 해당 채널 값을 그대로 이어 쓰고
  stale 표시를 남긴다(사이트가 비지 않도록).
- 3개 모두 실패하면 파일을 건드리지 않고 종료 코드 1 로 끝난다.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

KST = timezone(timedelta(hours=9))
NS = {
    "a": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
    "itunes": "http://www.itunes.com/DTDs/Podcast-1.0.dtd",
}
WEEKDAYS_KO = ["월", "화", "수", "목", "금", "토", "일"]
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36"
)

CHANNELS = {
    "hand": {
        "name": "손에 잡히는 경제",
        "rss": "https://minicast.imbc.com/PodCast/pod.aspx?code=1000671100000100000",
        "home": "https://www.imbc.com/broad/radio/fm/economy/podcast/index.html",
    },
    "3protv": {
        "name": "삼프로TV",
        "rss": "https://www.youtube.com/feeds/videos.xml?channel_id=UChlv4GSd7OQl3js-jkLOnFA",
        "home": "https://www.youtube.com/channel/UChlv4GSd7OQl3js-jkLOnFA",
    },
    "syuka": {
        "name": "슈카월드",
        "rss": "https://www.youtube.com/feeds/videos.xml?channel_id=UCsJ6RuBiTVWRX156FVbeaGg",
        "home": "https://www.youtube.com/channel/UCsJ6RuBiTVWRX156FVbeaGg",
    },
    "hankyung": {
        "name": "한경 코리아마켓",
        "rss": "https://www.youtube.com/feeds/videos.xml?channel_id=UCGCGxsbmG_9nincyI7xypow",
        "home": "https://www.youtube.com/channel/UCGCGxsbmG_9nincyI7xypow",
    },
}

# 채널별로 "이런 제목의 영상"을 우선 고르는 규칙 (없으면 /shorts/ 제외 최신)
TITLE_FILTERS = {
    "hankyung": ("30분", "한국경제신문"),
}


# ---------------------------------------------------------------- helpers


def fetch_url(url: str, attempts: int = 3, timeout: int = 25) -> bytes:
    last_error: Exception | None = None
    for i in range(attempts):
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": UA,
                    "Accept": "*/*",
                    "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
                },
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as exc:  # noqa: BLE001 - 재시도 후 마지막 오류만 올린다
            last_error = exc
            if i < attempts - 1:
                time.sleep(2 * (i + 1))
    raise RuntimeError(f"{url} 요청 실패: {last_error}")


def fmt_time_label(dt: datetime, now_kst: datetime) -> str:
    d = dt.astimezone(KST)
    diff = (now_kst.date() - d.date()).days
    hm = d.strftime("%H:%M")
    if diff == 0:
        return f"오늘 {hm}"
    if diff == 1:
        return f"어제 {hm}"
    return f"{d.month}/{d.day}({WEEKDAYS_KO[d.weekday()]}) {hm}"


def base_item(dt: datetime | None, now_kst: datetime) -> dict:
    if dt is None:
        return {
            "date": "",
            "time": "",
            "published_iso": "",
            "time_label": "",
        }
    d = dt.astimezone(KST)
    return {
        "date": d.strftime("%Y-%m-%d"),
        "time": d.strftime("%H:%M"),
        "published_iso": d.isoformat(),
        "time_label": fmt_time_label(d, now_kst),
    }


# ---------------------------------------------------------------- parsers


def parse_hand(now_kst: datetime, limit: int = 8) -> list[dict]:
    root = ET.fromstring(fetch_url(CHANNELS["hand"]["rss"]))
    channel = root.find("channel")
    if channel is None:
        raise RuntimeError("손경제 RSS: channel 없음")

    items = []
    for it in channel.findall("item")[:limit]:
        title = (it.findtext("title") or "").strip()
        pub_raw = (it.findtext("pubDate") or "").strip()
        enc = it.find("enclosure")
        audio_url = enc.attrib.get("url", "") if enc is not None else ""

        dt = None
        if pub_raw:
            try:
                dt = parsedate_to_datetime(pub_raw)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=KST)
            except Exception:  # noqa: BLE001
                dt = None

        duration = (it.findtext("itunes:duration", "", NS) or "").strip()
        item = {
            "title": title,
            "url": audio_url or CHANNELS["hand"]["home"],
            "audio_url": audio_url,
            "page_url": CHANNELS["hand"]["home"],
            "channel": "hand",
            "channel_name": CHANNELS["hand"]["name"],
            "duration": duration,
        }
        item.update(base_item(dt, now_kst))
        items.append(item)

    if not items:
        raise RuntimeError("손경제 RSS: item 없음")
    return items


def parse_youtube(key: str, now_kst: datetime, limit: int = 8) -> list[dict]:
    root = ET.fromstring(fetch_url(CHANNELS[key]["rss"]))
    entries = root.findall("a:entry", NS)

    items = []
    for e in entries[: limit * 2]:
        title = (e.findtext("a:title", "", NS) or "").strip()
        pub_raw = (e.findtext("a:published", "", NS) or "").strip()
        link_el = e.find("a:link", NS)
        link = link_el.attrib.get("href", "") if link_el is not None else ""
        video_id = (e.findtext("yt:videoId", "", NS) or "").strip()
        if not link and video_id:
            link = f"https://www.youtube.com/watch?v={video_id}"

        dt = None
        if pub_raw:
            try:
                dt = datetime.fromisoformat(pub_raw.replace("Z", "+00:00"))
            except Exception:  # noqa: BLE001
                dt = None

        item = {
            "title": title,
            "url": link or CHANNELS[key]["home"],
            "page_url": CHANNELS[key]["home"],
            "video_id": video_id,
            "thumb": (
                f"https://i.ytimg.com/vi/{video_id}/mqdefault.jpg" if video_id else ""
            ),
            "is_short": "/shorts/" in link,
            "channel": key,
            "channel_name": CHANNELS[key]["name"],
        }
        item.update(base_item(dt, now_kst))
        items.append(item)

    if not items:
        raise RuntimeError(f"{CHANNELS[key]['name']} RSS: entry 없음")
    return items


def pick_youtube(items: list[dict], key: str, now_kst: datetime) -> dict:
    """제목 규칙 → 최신 본편(/shorts/ 제외) → 최신 항목 순으로 고른다."""
    keywords = TITLE_FILTERS.get(key)
    if keywords:
        matched = [x for x in items if any(k in (x.get("title") or "") for k in keywords)]
        if matched:
            full_matched = [x for x in matched if not x.get("is_short")]
            return (full_matched or matched)[0]
    full = [x for x in items if not x.get("is_short")]
    if full:
        return full[0]
    if items:
        return items[0]
    return {
        "title": f"{CHANNELS[key]['name']} 최신 영상 (채널에서 확인)",
        "url": CHANNELS[key]["home"],
        "page_url": CHANNELS[key]["home"],
        "video_id": "",
        "thumb": "",
        "is_short": False,
        "channel": key,
        "channel_name": CHANNELS[key]["name"],
        **base_item(None, now_kst),
    }


def pick_hand_pair(items: list[dict], now_kst: datetime) -> tuple[dict, dict]:
    """오늘(최신) 방송 1편 + 직전 날짜 방송 1편."""
    today = items[0]
    prev = None
    for item in items[1:]:
        if item.get("date") and item.get("date") != today.get("date"):
            prev = item
            break
    if prev is None:
        prev = items[1] if len(items) > 1 else {
            "title": "손에 잡히는 경제 전일자 방송 (팟캐스트에서 확인)",
            "url": CHANNELS["hand"]["home"],
            "audio_url": "",
            "page_url": CHANNELS["hand"]["home"],
            "duration": "",
            "channel": "hand",
            "channel_name": CHANNELS["hand"]["name"],
            **base_item(None, now_kst),
        }
    return today, prev


# ---------------------------------------------------------------- payload


def load_previous(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def build_payload(now_kst: datetime, previous: dict) -> tuple[dict, dict]:
    """반환: (payload, 상태요약). 채널별 성공/실패를 기록한다."""
    status: dict[str, str] = {}
    errors: dict[str, str] = {}

    hand_items: list[dict] = []
    yt_items: dict[str, list[dict]] = {"3protv": [], "syuka": [], "hankyung": []}

    try:
        hand_items = parse_hand(now_kst)
        status["hand"] = "ok"
    except Exception as exc:  # noqa: BLE001
        status["hand"] = "failed"
        errors["hand"] = str(exc)

    for key in ("3protv", "syuka", "hankyung"):
        try:
            yt_items[key] = parse_youtube(key, now_kst)
            status[key] = "ok"
        except Exception as exc:  # noqa: BLE001
            status[key] = "failed"
            errors[key] = str(exc)

    # 실패한 채널은 직전 파일 값을 이어 쓴다.
    prev_slots = {
        s.get("id"): s for s in previous.get("slots", []) if isinstance(s, dict)
    }
    prev_recent = previous.get("recent", {}) if isinstance(previous, dict) else {}

    def fallback_episode(slot_id: str, channel: str) -> dict:
        slot = prev_slots.get(slot_id) or {}
        ep = slot.get("episode") or {}
        if ep.get("title"):
            ep = dict(ep)
            ep["channel"] = channel
            ep["channel_name"] = CHANNELS[channel]["name"]
            ep["stale"] = True
            return ep
        return {
            "title": f"{CHANNELS[channel]['name']} (RSS 일시 오류 — 채널에서 확인)",
            "url": CHANNELS[channel]["home"],
            "audio_url": "",
            "page_url": CHANNELS[channel]["home"],
            "duration": "",
            "video_id": "",
            "thumb": "",
            "channel": channel,
            "channel_name": CHANNELS[channel]["name"],
            "stale": True,
            **base_item(None, now_kst),
        }

    if hand_items:
        hand_today, hand_prev = pick_hand_pair(hand_items, now_kst)
    else:
        hand_today = fallback_episode("hand_today", "hand")
        hand_prev = fallback_episode("hand_prev", "hand")

    yt_slots = {}
    for key in ("3protv", "syuka", "hankyung"):
        if yt_items[key]:
            yt_slots[key] = pick_youtube(yt_items[key], key, now_kst)
        else:
            yt_slots[key] = fallback_episode(key, key)

    slots = [
        {
            "id": "hand_today",
            "channel": "손에 잡히는 경제",
            "badge": "오늘 방송",
            "tag": "MBC 라디오",
            "accent": "navy",
            "home_url": CHANNELS["hand"]["home"],
            "media": "audio",
            "episode": hand_today,
        },
        {
            "id": "hand_prev",
            "channel": "손에 잡히는 경제",
            "badge": "전일자 방송",
            "tag": "MBC 라디오",
            "accent": "teal",
            "home_url": CHANNELS["hand"]["home"],
            "media": "audio",
            "episode": hand_prev,
        },
        {
            "id": "3protv",
            "channel": "삼프로TV",
            "badge": "오늘 1편",
            "tag": "유튜브",
            "accent": "coral",
            "home_url": CHANNELS["3protv"]["home"],
            "media": "video",
            "episode": yt_slots["3protv"],
        },
        {
            "id": "syuka",
            "channel": "슈카월드",
            "badge": "오늘 1편",
            "tag": "유튜브",
            "accent": "amber",
            "home_url": CHANNELS["syuka"]["home"],
            "media": "video",
            "episode": yt_slots["syuka"],
        },
        {
            "id": "hankyung",
            "channel": "한경 코리아마켓",
            "badge": "30분 읽기",
            "tag": "유튜브",
            "accent": "plum",
            "home_url": CHANNELS["hankyung"]["home"],
            "media": "video",
            "episode": yt_slots["hankyung"],
        },
    ]

    def recent_for(channel: str) -> list[dict]:
        if channel == "hand" and hand_items:
            return hand_items[:6]
        if channel in yt_items and yt_items[channel]:
            return yt_items[channel][:6]
        old = prev_recent.get(channel) or []
        out = []
        for it in old[:6]:
            if isinstance(it, dict):
                it = dict(it)
                it["stale"] = True
                out.append(it)
        return out

    payload = {
        "generated_at": now_kst.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "generated_at_kst": now_kst.strftime("%Y-%m-%d %H:%M KST"),
        "today_kst": now_kst.strftime("%Y-%m-%d"),
        "slots": slots,
        "recent": {
            "hand": recent_for("hand"),
            "3protv": recent_for("3protv"),
            "syuka": recent_for("syuka"),
            "hankyung": recent_for("hankyung"),
        },
        "channels": CHANNELS,
        "status": status,
        "errors": errors,
    }
    return payload, status


def main() -> int:
    parser = argparse.ArgumentParser(description="경제 채널 RSS → data/episodes.json")
    parser.add_argument(
        "--data-dir",
        default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data"),
        help="episodes.json 을 둘 디렉터리 (기본: 저장소의 data/)",
    )
    parser.add_argument("--quiet", action="store_true", help="요약 출력 생략")
    args = parser.parse_args()

    out_dir = os.path.abspath(args.data_dir)
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "episodes.json")

    now_kst = datetime.now(KST)
    previous = load_previous(out_path)
    payload, status = build_payload(now_kst, previous)

    ok_count = sum(1 for v in status.values() if v == "ok")
    if ok_count == 0:
        print("[fetch] 모든 채널 수집 실패 — 파일을 갱신하지 않습니다.", file=sys.stderr)
        for key, msg in payload.get("errors", {}).items():
            print(f"  - {key}: {msg}", file=sys.stderr)
        return 1

    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    old_text = ""
    if os.path.exists(out_path):
        try:
            with open(out_path, "r", encoding="utf-8") as fh:
                old_text = fh.read()
        except Exception:  # noqa: BLE001
            old_text = ""
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(text)

    if not args.quiet:
        state = "변경됨" if text != old_text else "변경 없음"
        print(f"[fetch] {now_kst.strftime('%Y-%m-%d %H:%M KST')} · {state}")
        for slot in payload["slots"]:
            ep = slot["episode"]
            flag = "" if status.get(ep.get("channel")) == "ok" else " (stale)"
            print(f"  · {slot['id']:<10} {ep.get('time_label',''):<12} {ep['title'][:60]}{flag}")
        for key, msg in payload.get("errors", {}).items():
            print(f"  ! {key} 실패: {msg}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
