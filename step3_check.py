# -*- coding: utf-8 -*-
"""
3단계: 걸러진 공고를 '키워드 규칙'으로 점검해 판정 + 근거 문장을 붙이기

순서: step2_fetch_filter.py 를 먼저 실행 → raw_list.json 생성 → 이 파일 실행
실행: python step3_check.py
결과: checked_table.csv

판정값
  해당      : 규칙에 맞는 문구를 찾음 (근거 열에 그 문장)
              졸업필수는 '해당(졸업예정 허용)'으로 따로 표시하기도 함
  미해당    : 반대 근거를 찾음
  확인 필요 : 본문에서 근거를 못 찾음 → 공고문 PDF를 직접 확인
"""
import json
import os
import re
import time
import urllib.parse
import urllib.request

from step1_to_table import save_csv, to_rows
from step2_fetch_filter import hire_label, passes

DETAIL_URL = "https://apis.data.go.kr/1051000/recruitment/detail"
CACHE_DIR = "details"  # 한 번 받은 상세는 저장해 두고 다시 부르지 않음 (호출 수 절약)

# 점검에 쓸 본문 항목 (결격사유는 모든 공고에 같은 법조문이라 제외)
TEXT_FIELDS = ["recrutPbancTtl", "aplyQlfcCn", "prefCn", "prefCondCn", "scrnprcdrMthdExpln"]

# ── 규칙 (여기 단어를 고치면 판정 기준이 바뀜) ─────────────────────
SALES_WORDS = ["영업", "판매", "세일즈", "고객 유치", "고객유치", "실적 관리", "텔레마케팅"]
SALES_NCS = "R600010"  # NCS 영업판매

GRAD_REQUIRED = ["졸업자", "졸업예정자", "졸업(예정)자", "학위 소지", "학위소지", "학사 이상", "학사학위"]
GRAD_FREE = ["학력 제한 없음", "학력제한 없음", "학력 무관", "학력무관"]

HIGHSCHOOL_ONLY = ["고졸 제한", "고졸제한", "고졸 전형", "고졸전형", "고졸자 채용", "고졸 채용",
                   "고등학교 졸업(예정)자", "대학 재학", "대학 졸업자 제외", "대졸자 제외"]

SALARY_WORDS = ["연봉", "기본급", "보수", "급여", "임금"]
NINE_TO_SIX = [r"0?9\s*:\s*00\s*[~\-]\s*18\s*:\s*00", r"0?9\s*시\s*[~\-]\s*18\s*시"]
SHIFT_WORDS = ["교대", "야간", "당직", "주말근무", "탄력근무"]

JOB_NCS = {"R600001", "R600002", "R600019", "R600020"}  # 사업관리, 경영·회계·사무, 전기·전자, 정보통신
JOB_WORDS = ["기획", "사업관리", "과제관리", "PMO", "행정", "사무직", "정보화", "전산", "네트워크", "통신", "IT"]


# ── 상세 본문 가져오기 ────────────────────────────────────────────
def get_detail(p):
    """공고 상세(본문, 첨부파일 포함)를 가져온다. 저장본이 있으면 그걸 쓴다."""
    sn = p.get("recrutPblntSn")
    path = os.path.join(CACHE_DIR, f"{sn}.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    key = os.environ.get("DATA_GO_KR_KEY")
    if not key or sn is None:
        return p  # 키가 없으면 목록에 있는 정보만으로 점검

    url = DETAIL_URL + "?" + urllib.parse.urlencode({"serviceKey": key, "resultType": "json", "sn": sn})
    try:
        with urllib.request.urlopen(url, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as e:  # 한 건이 실패해도 전체는 계속
        print(f"  상세 조회 실패({sn}): {type(e).__name__} → 목록 정보로 점검")
        return p
    detail = data.get("result") if data.get("resultCode") == 200 else None
    if not isinstance(detail, dict):
        return p

    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(detail, f, ensure_ascii=False)
    time.sleep(0.2)  # 서버에 부담 주지 않도록 잠깐 쉼
    return detail


# ── 문장 찾기 도우미 ──────────────────────────────────────────────
def sentences(p):
    """본문을 줄/문장 단위로 쪼갠 목록"""
    text = "\n".join(str(p.get(k) or "") for k in TEXT_FIELDS)
    for s in p.get("steps") or []:  # 세부 모집분야 이름도 포함
        text += "\n" + str(s.get("recrutPbancTtl") or "")
    parts = re.split(r"[\n。]|(?<=[다요])\.\s", text)
    return [x.strip(" -·O○※*\t") for x in parts if x.strip()]


def find(sents, words=None, patterns=None, exclude=None):
    """단어(또는 정규식)가 들어 있는 첫 문장을 돌려준다. 없으면 ''
    exclude: 이 단어가 같이 있는 문장은 건너뜀 (예: '졸업자 지원 불가' 같은 부정문)"""
    for s in sents:
        if exclude and any(x in s for x in exclude):
            continue
        if words and any(w in s for w in words):
            return s[:100]
        if patterns and any(re.search(pt, s) for pt in patterns):
            return s[:100]
    return ""


# ── 항목별 판정 ───────────────────────────────────────────────────
def check_sales(p, sents):
    if SALES_NCS in str(p.get("ncsCdLst") or ""):
        return "해당", "NCS 분류에 '영업판매' 포함"
    hit = find(sents, SALES_WORDS)
    return ("해당", hit) if hit else ("미해당", "")


def check_grad(p, sents):
    hit = find(sents, GRAD_REQUIRED, exclude=["불가", "제외", "고졸"])
    if hit:
        # '졸업예정자'도 받는 공고면 졸업예정 신분으로 지원 가능할 수 있어 따로 표시
        return ("해당(졸업예정 허용)" if "예정" in hit else "해당"), hit
    free = find(sents, GRAD_FREE)
    if free or "R7010" in str(p.get("acbgCondLst") or ""):
        return "미해당", free or "학력조건 코드: 학력무관"
    return "확인 필요", ""


def check_highschool(p, sents):
    hit = find(sents, HIGHSCHOOL_ONLY)
    return ("해당", hit) if hit else ("미해당", "")


def check_salary(p, sents):
    s = find(sents, SALARY_WORDS)
    if not s:
        return "확인 필요", ""
    amounts = [int(a.replace(",", "")) for a in re.findall(r"(\d[\d,]*)\s*만\s*원", s)]
    if "연" in s and amounts:  # 연봉으로 보이는 금액만 판정, 월급 등은 사람이 확인
        return ("해당", s) if max(amounts) >= 3000 else ("미해당", s)
    return "확인 필요", s


def check_hours(p, sents):
    hit = find(sents, patterns=NINE_TO_SIX)
    if hit:
        return "해당", hit
    other = find(sents, SHIFT_WORDS)
    if other:
        return "미해당", other
    return "확인 필요", ""


def check_job(p, sents):
    codes = {c.strip() for c in str(p.get("ncsCdLst") or "").split(",")}
    if codes & JOB_NCS:
        return "해당", f"NCS: {p.get('ncsCdNmLst')}"
    hit = find(sents, JOB_WORDS)
    return ("해당", hit) if hit else ("미해당", "")


CHECKS = [
    ("직무관련", check_job),
    ("영업비중", check_sales),
    ("졸업필수", check_grad),
    ("고졸제한", check_highschool),
    ("연3천이상", check_salary),
    ("9to6", check_hours),
]


def main():
    with open("raw_list.json", encoding="utf-8") as f:
        items = json.load(f).get("result") or []

    kept = [p for p in items if passes(p)]
    print(f"점검 대상 {len(kept)}건 (상세 본문을 가져오는 중...)")

    details = [get_detail(p) for p in kept]
    details.sort(key=lambda p: (hire_label(p) != "정규직", str(p.get("pbancEndYmd") or "99999999")))

    rows = to_rows(details)
    for row, p in zip(rows, details):
        row["구분표시"] = hire_label(p)
        sents = sentences(p)
        for name, fn in CHECKS:
            verdict, evidence = fn(p, sents)
            row[name] = verdict
            row[name + "_근거"] = evidence

    save_csv(rows, "checked_table.csv")


if __name__ == "__main__":
    main()
