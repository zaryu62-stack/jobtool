# -*- coding: utf-8 -*-
"""
2단계: API에서 공고를 직접 받아와 '대전 + 신입'으로 걸러 표(CSV)로 저장

준비: 환경변수 DATA_GO_KR_KEY 에 인증키 저장 (안내문 참고)
실행: python step2_fetch_filter.py
결과: raw_list.json (받은 원본), filtered_table.csv (걸러진 표)
"""
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import date

from step1_to_table import save_csv, to_rows  # 1단계에서 만든 표 변환 기능 재사용

API_URL = "https://apis.data.go.kr/1051000/recruitment/list"

# ── 내 필터 기준 (여기만 바꾸면 기준이 바뀜) ─────────────────────
REGION = "R3012"                     # 대전  → API에 맡김
NEWCOMER_CODES = {"R2010", "R2030"}  # 신입, 신입+경력 → 코드에서 거름
EDU_CODES = {"R7050", "R7010"}       # 대졸(4년), 학력무관 → 코드에서 거름
EXCLUDE_TITLE_WORDS = ["상시"]        # 제목에 이 단어가 있으면 제외 (의사·약사 등 상시 채용)
ROWS_PER_PAGE = 100
MAX_PAGES = 10                       # 실수로 무한 호출하지 않도록 안전장치


def fetch_all():
    key = os.environ.get("DATA_GO_KR_KEY")
    if not key:
        raise SystemExit("환경변수 DATA_GO_KR_KEY 가 없습니다. 안내문의 setx 단계를 먼저 해 주세요.")

    items, page = [], 1
    while page <= MAX_PAGES:
        params = {
            "serviceKey": key,
            "resultType": "json",
            "numOfRows": ROWS_PER_PAGE,
            "pageNo": page,
            "ongoingYn": "Y",      # 진행 중(마감 전)만
            "workRgnLst": REGION,  # 대전만
        }
        url = API_URL + "?" + urllib.parse.urlencode(params)
        with urllib.request.urlopen(url, timeout=30) as resp:
            text = resp.read().decode("utf-8")

        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            # 인증키 오류 등은 JSON이 아닌 글자로 온다. (주소는 키가 들어 있어 출력하지 않음)
            raise SystemExit("API가 예상과 다른 응답을 보냈습니다:\n" + text[:300])

        if data.get("resultCode") != 200:
            raise SystemExit(f"API 오류: {data.get('resultMsg')}")

        batch = data.get("result") or []
        items.extend(batch)
        total = data.get("totalCount", 0)
        print(f"{page}페이지: {len(batch)}건 받음 (전체 {total}건)")
        if len(items) >= total or not batch:
            break
        page += 1

    with open("raw_list.json", "w", encoding="utf-8") as f:
        json.dump({"resultCode": 200, "result": items}, f, ensure_ascii=False, indent=1)
    return items


def is_newcomer(p):
    return p.get("recrutSe") in NEWCOMER_CODES


def edu_ok(p):
    # 학력조건은 "R7010,R7050"처럼 여러 개가 쉼표로 올 수 있어서, 하나라도 맞으면 통과
    codes = {c.strip() for c in str(p.get("acbgCondLst") or "").split(",") if c.strip()}
    return bool(codes & EDU_CODES)


def not_excluded(p):
    title = str(p.get("recrutPbancTtl") or "")
    return not any(w in title for w in EXCLUDE_TITLE_WORDS)


def passes(p):
    """내 필터 기준을 모두 통과하는지 (3단계에서도 이 함수를 그대로 씀)"""
    return is_newcomer(p) and edu_ok(p) and not_excluded(p) and not_closed(p)


def not_closed(p):
    end = str(p.get("pbancEndYmd") or "")
    if not end:
        return True  # 마감일이 비어 있으면 일단 남기고 표에서 확인
    return end >= date.today().strftime("%Y%m%d")


def hire_label(p):
    codes = str(p.get("hireTypeLst") or "")
    if "R1010" in codes:
        return "정규직"
    if "R1030" in codes:
        return "무기계약직"
    return "인턴·계약직 등(참고)"


def main(source_file=None):
    if source_file:  # 테스트용: 저장된 파일로 실행
        with open(source_file, encoding="utf-8") as f:
            res = json.load(f).get("result")
        items = [res] if isinstance(res, dict) else (res or [])
    else:
        items = fetch_all()

    kept = [p for p in items if passes(p)]
    # 정규직을 위로, 그 안에서는 마감이 빠른 순
    kept.sort(key=lambda p: (hire_label(p) != "정규직", str(p.get("pbancEndYmd") or "99999999")))

    rows = to_rows(kept)
    for row, p in zip(rows, kept):
        row["구분표시"] = hire_label(p)

    print(f"받은 공고 {len(items)}건 → 대전·신입·학력·상시제외·마감전 {len(kept)}건")
    save_csv(rows, "filtered_table.csv")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
