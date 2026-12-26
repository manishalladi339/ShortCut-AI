"""Score captured creation-model responses; never calls a provider."""
from __future__ import annotations
import json
from collections import Counter
from fastapi import HTTPException
from models.ai_plan import CreateAIEditPlanRequest
from services.creation_intent import apply_brief


def score_case(case: dict, response: str | dict | None) -> dict:
    result = {"id":case["id"],"locale":case["locale"]}
    if response is None:
        return {**result,"status":"not_run","mismatches":[]}
    content = response if isinstance(response,str) else json.dumps(response,ensure_ascii=False)
    try:
        body = CreateAIEditPlanRequest(locale=case["locale"],objective=case["brief"])
        parsed = apply_brief(body,content).model_dump()
    except HTTPException as exc:
        detail=exc.detail
        code=detail.get("error",{}).get("code") if isinstance(detail,dict) else "invalid_response"
        expected=case.get("expected_error") or []
        return {**result,"status":"passed" if code in expected else "failed",
                "mismatches":[] if code in expected else [{"field":"error","actual":code,"expected":expected}]}
    mismatches=[]
    if case.get("expected_error"):
        mismatches.append({"field":"error","actual":None,"expected":case["expected_error"]})
    for path,expected in case.get("expected",{}).items():
        actual=parsed
        for key in path.split("."):
            actual=actual.get(key) if isinstance(actual,dict) else None
        if actual!=expected:
            mismatches.append({"field":path,"actual":actual,"expected":expected})
    return {**result,"status":"failed" if mismatches else "passed","mismatches":mismatches}


def score_benchmark(cases, responses):
    rows=[score_case(case,responses.get(case["id"])) for case in cases]
    counts=Counter(r["status"] for r in rows)
    evaluated=counts["passed"]+counts["failed"]
    per_locale={}
    for row in rows:
        values=per_locale.setdefault(row["locale"],{"passed":0,"failed":0,"not_run":0})
        values[row["status"]]+=1
    return {"total":len(rows),"evaluated":evaluated,"passed":counts["passed"],
            "failed":counts["failed"],"not_run":counts["not_run"],
            "pass_rate":round(counts["passed"]/evaluated,4) if evaluated else None,
            "per_locale":per_locale,"results":rows}
