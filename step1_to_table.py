# -*- coding: utf-8 -*-
"""
1단계: API 응답(JSON) 파일을 읽어서 표(CSV)로 바꾸기

실행 방법 (명령 프롬프트에서):
    python step1_to_table.py sample_detail.json

결과: 같은 폴더에 result_table.csv 가 생김 (엑셀로 열 수 있음)
"""
import csv
import json
import sys

# API 항목 이름(영문) → 표에 보여줄 열 이름(한글)
# 순서대로 표의 열이 만들어짐. 필요 없으면 줄을 지우고, 필요하면 추가하면 됨.
COLUMNS = {
    "recrutPblntSn": "공고번호",
    "instNm": "기관명",
    "recrutPbancTtl": "공고제목",
    "hireTypeNmLst": "고용형태",
    "workRgnNmLst": "근무지역",
    "recrutSeNm": "채용구분",
    "ncsCdNmLst": "직무분야(NCS)",
    "acbgCondNmLst": "학력조건",
    "recrutNope": "채용인원",
    "pbancBgngYmd": "접수시작",
    "pbancEndYmd": "접수마감",
    "srcUrl": "원문링크",
    "aplyQlfcCn": "응시자격(본문)",
    "prefCn": "우대사항(본문)",
}


def load_postings(path):
    """JSON 파일을 읽어서 공고 목록(리스트)으로 돌려준다."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)

    if data.get("resultCode") != 200:
        raise SystemExit(f"API 오류 응답입니다: {data.get('resultMsg')}")

    result = data.get("result")
    # 상세조회는 공고 1건(dict), 목록조회는 여러 건(list)으로 온다.
    # 둘 다 같은 코드로 처리하려고 항상 리스트로 맞춘다.
    if isinstance(result, dict):
        return [result]
    return result or []


def first_notice_pdf(posting):
    """첨부파일 중 공고문(유형 A)의 링크를 찾는다. 급여·근무시간은 주로 여기에 있다."""
    for f in posting.get("files") or []:
        if f.get("atchFileType") == "A":
            return f.get("url", "")
    return ""


def to_rows(postings):
    rows = []
    for p in postings:
        row = {}
        for key, label in COLUMNS.items():
            value = p.get(key)
            row[label] = "" if value is None else value
        row["공고문PDF"] = first_notice_pdf(p)
        rows.append(row)
    return rows


def save_csv(rows, path):
    if not rows:
        print("공고가 0건이라 표를 만들지 않았습니다.")
        return
    # utf-8-sig: 엑셀에서 한글이 깨지지 않게 하는 인코딩
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)}건을 {path} 에 저장했습니다.")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("사용법: python step1_to_table.py 응답파일.json")
    postings = load_postings(sys.argv[1])
    save_csv(to_rows(postings), "result_table.csv")
