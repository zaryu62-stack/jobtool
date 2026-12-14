# -*- coding: utf-8 -*-
"""
4단계: 점검 결과(checked_table.csv)를 노션 데이터베이스에 쌓기

준비 (처음 한 번): 환경변수 2개
  NOTION_TOKEN   : 노션 연결(Integration)의 비밀 키
  NOTION_PAGE_ID : 표를 만들 노션 페이지 주소(링크 그대로 넣어도 됨)

실행 순서: step2 → step3 → 이 파일
  python step4_notion.py

동작
  - 처음 실행: 그 페이지 안에 '대전 공공기관 채용공고' 표를 새로 만들고,
               만든 표의 ID를 notion_config.json 에 저장
  - 다음부터: 한 번이라도 넣었던 공고번호는 notion_seen.json 에 기록해 두고
              다시 넣지 않음 → 노션에서 직접 지운 공고도 되살아나지 않음
  - 접수마감이 지난 공고는 노션 휴지통으로 이동
    (단, '내 상태'가 KEEP_STATUSES 에 있는 공고는 지원 기록으로 남김)
  - '추가일' 열: 공고가 노션에 들어간 날짜. 예전 줄은 노션 생성 시각으로 채움
  - 표 제목에 '마지막 업데이트' 시각과 오늘 추가·정리한 건수를 표시
"""
import csv
import json
import os
import re
import time
import urllib.error
from datetime import datetime, timedelta
import urllib.request

API = "https://api.notion.com/v1"
NOTION_VERSION = "2025-09-03"
CONFIG_FILE = "notion_config.json"
SEEN_FILE = "notion_seen.json"  # 지금까지 노션에 넣은 적 있는 공고번호 기록 (지우지 마세요)
TABLE_TITLE = "대전 공공기관 채용공고"
CHECK_NAMES = ["직무관련", "영업비중", "졸업필수", "고졸제한", "연3천이상", "9to6"]
KEEP_STATUSES = {"지원예정", "지원완료"}  # 마감이 지나도 지우지 않을 '내 상태' 값


# ── 노션 API 호출 도우미 ─────────────────────────────────────────
def notion(method, path, body=None):
    token = os.environ.get("NOTION_TOKEN")
    if not token:
        raise SystemExit("환경변수 NOTION_TOKEN 이 없습니다. 안내문의 setx 단계를 먼저 해 주세요.")
    req = urllib.request.Request(
        API + path,
        method=method,
        data=json.dumps(body).encode("utf-8") if body is not None else None,
        headers={
            "Authorization": f"Bearer {token}",
            "Notion-Version": NOTION_VERSION,
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", "replace")
        raise SystemExit(f"노션 오류 {e.code}: {msg[:300]}")


def page_id_from(text):
    """페이지 링크에서 32자리 ID만 뽑아낸다."""
    # 링크 모양: https://www.notion.so/작업공간/페이지제목-<32자리ID>?pvs=4
    last = text.strip().split("?")[0].rstrip("/").split("/")[-1].lower()
    for candidate in (last.split("-")[-1], last.replace("-", "")):  # 끝 32자리 또는 하이픈 형식 ID
        if re.fullmatch(r"[0-9a-f]{32}", candidate):
            return candidate
    raise SystemExit("NOTION_PAGE_ID 에서 페이지 ID를 찾지 못했습니다. 페이지 링크를 다시 복사해 주세요.")


# ── 표(데이터베이스) 준비 ────────────────────────────────────────
def select(options):
    return {"select": {"options": [{"name": o} for o in options]}}


def create_database():
    page = os.environ.get("NOTION_PAGE_ID")
    if not page:
        raise SystemExit("환경변수 NOTION_PAGE_ID 가 없습니다.")
    verdicts = select(["해당", "해당(졸업예정 허용)", "미해당", "확인 필요"])
    properties = {
        "공고제목": {"title": {}},
        "기관명": {"rich_text": {}},
        "공고번호": {"number": {}},
        "구분": select(["정규직", "무기계약직", "인턴·계약직 등(참고)"]),
        "접수마감": {"date": {}},
        "근무지역": {"rich_text": {}},
        "원문링크": {"url": {}},
        "공고문PDF": {"url": {}},
        **{name: verdicts for name in CHECK_NAMES},
        "판정근거": {"rich_text": {}},
        "내 상태": select(["새 공고", "관심", "지원예정", "지원완료", "제외"]),
        "추가일": {"date": {}},
    }
    result = notion("POST", "/databases", {
        "parent": {"type": "page_id", "page_id": page_id_from(page)},
        "title": [{"type": "text", "text": {"content": TABLE_TITLE}}],
        "initial_data_source": {"properties": properties},
    })
    ds_id = result["data_sources"][0]["id"]
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump({"database_id": result["id"], "data_source_id": ds_id, "has_added_date": True}, f, indent=1)
    print("노션에 새 표를 만들었습니다.")
    return ds_id


def get_data_source_id():
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, encoding="utf-8") as f:
            return json.load(f)["data_source_id"]
    return create_database()


def ensure_added_date_column(ds_id):
    """예전에 만든 표에는 '추가일' 열이 없으므로 한 번만 추가한다."""
    with open(CONFIG_FILE, encoding="utf-8") as f:
        config = json.load(f)
    if config.get("has_added_date"):
        return
    notion("PATCH", f"/data_sources/{ds_id}", {"properties": {"추가일": {"date": {}}}})
    config["has_added_date"] = True
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=1)
    print("노션 표에 '추가일' 열을 추가했습니다.")


def kst_date(iso_utc):
    """노션의 생성 시각(UTC) → 한국 날짜 'YYYY-MM-DD'"""
    t = datetime.fromisoformat(iso_utc.replace("Z", "+00:00")) + timedelta(hours=9)
    return t.strftime("%Y-%m-%d")


def fill_missing_added_dates(pages):
    """'추가일'이 비어 있는 예전 줄을 노션 생성 시각으로 채운다."""
    filled = 0
    for page in pages:
        if (page["properties"].get("추가일") or {}).get("date"):
            continue
        if not page.get("created_time"):
            continue
        notion("PATCH", f"/pages/{page['id']}",
               {"properties": {"추가일": {"date": {"start": kst_date(page["created_time"])}}}})
        filled += 1
        time.sleep(0.4)
    if filled:
        print(f"예전 공고 {filled}건의 추가일을 채웠습니다.")


def query_all(ds_id, filter_=None):
    """노션 표의 줄을 100건씩 나눠서 전부 받아온다. filter_ 로 조건을 걸 수 있다."""
    pages, cursor = [], None
    while True:
        body = {"page_size": 100}
        if filter_:
            body["filter"] = filter_
        if cursor:
            body["start_cursor"] = cursor
        data = notion("POST", f"/data_sources/{ds_id}/query", body)
        pages.extend(data.get("results", []))
        if not data.get("has_more"):
            return pages
        cursor = data.get("next_cursor")


def number_of(page):
    n = page["properties"].get("공고번호", {}).get("number")
    return int(n) if n is not None else None


def load_seen():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, encoding="utf-8") as f:
            return set(json.load(f))
    return set()


def save_seen(seen):
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(seen), f)


def remove_expired(ds_id):
    """접수마감이 오늘보다 앞인 줄을 휴지통으로 보낸다 (지원 기록은 남김)."""
    today = time.strftime("%Y-%m-%d")
    expired = query_all(ds_id, {"property": "접수마감", "date": {"before": today}})
    removed = kept = 0
    for page in expired:
        status = ((page["properties"].get("내 상태") or {}).get("select") or {}).get("name")
        if status in KEEP_STATUSES:
            kept += 1
            continue
        notion("PATCH", f"/pages/{page['id']}", {"in_trash": True})
        removed += 1
        time.sleep(0.4)
    print(f"마감 지난 공고 {removed}건을 휴지통으로 옮겼습니다. (지원 기록이라 남긴 것 {kept}건)")
    return removed


def update_title(added, removed):
    """표 제목을 '대전 공공기관 채용공고 · 마지막 업데이트 12/11 10:36 (새 공고 3 · 마감 정리 1)'로 바꾼다."""
    with open(CONFIG_FILE, encoding="utf-8") as f:
        db_id = json.load(f)["database_id"]
    stamp = time.strftime("%m/%d %H:%M")
    title = f"{TABLE_TITLE} · 마지막 업데이트 {stamp} (새 공고 {added} · 마감 정리 {removed})"
    notion("PATCH", f"/databases/{db_id}", {"title": [{"type": "text", "text": {"content": title}}]})
    print(f"표 제목 갱신: {title}")


# ── CSV 한 줄 → 노션 한 줄 ──────────────────────────────────────
def text(value):
    return {"rich_text": [{"type": "text", "text": {"content": str(value)[:1900]}}]}


def to_properties(row):
    end = row.get("접수마감", "")
    evidence = "\n".join(f"[{n}] {row.get(n + '_근거')}" for n in CHECK_NAMES if row.get(n + "_근거"))
    props = {
        "공고제목": {"title": [{"type": "text", "text": {"content": row["공고제목"][:1900]}}]},
        "기관명": text(row.get("기관명", "")),
        "공고번호": {"number": int(row["공고번호"])},
        "구분": {"select": {"name": row.get("구분표시") or "인턴·계약직 등(참고)"}},
        "근무지역": text(row.get("근무지역", "")),
        "판정근거": text(evidence),
        "내 상태": {"select": {"name": "새 공고"}},
        "추가일": {"date": {"start": time.strftime("%Y-%m-%d")}},
    }
    if len(end) == 8:
        props["접수마감"] = {"date": {"start": f"{end[:4]}-{end[4:6]}-{end[6:]}"}}
    for key in ["원문링크", "공고문PDF"]:
        url = (row.get(key) or "").strip()
        if url.startswith("http"):
            props[key] = {"url": url}
    for n in CHECK_NAMES:
        if row.get(n):
            props[n] = {"select": {"name": row[n]}}
    return props


def main():
    if not os.path.exists("checked_table.csv"):
        raise SystemExit("checked_table.csv 가 없습니다. step3_check.py 를 먼저 실행해 주세요.")
    with open("checked_table.csv", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))

    ds_id = get_data_source_id()
    ensure_added_date_column(ds_id)

    current = query_all(ds_id)
    fill_missing_added_dates(current)

    # 한 번이라도 넣었던 번호 = 기록 파일 + 지금 노션에 있는 번호
    seen = load_seen() | {n for n in map(number_of, current) if n is not None}
    new_rows = [r for r in rows if int(r["공고번호"]) not in seen]
    print(f"점검 결과 {len(rows)}건 중 처음 보는 공고 {len(new_rows)}건을 추가합니다.")

    for r in new_rows:
        notion("POST", "/pages", {
            "parent": {"type": "data_source_id", "data_source_id": ds_id},
            "properties": to_properties(r),
        })
        seen.add(int(r["공고번호"]))
        save_seen(seen)  # 한 건 넣을 때마다 저장 → 중간에 멈춰도 기록이 남음
        print(f"  추가: {r['기관명']} - {r['공고제목'][:30]}")
        time.sleep(0.4)  # 노션은 초당 약 3회까지 허용 → 천천히 보냄
    save_seen(seen)

    removed = remove_expired(ds_id)
    update_title(len(new_rows), removed)
    print("완료!")


if __name__ == "__main__":
    main()
