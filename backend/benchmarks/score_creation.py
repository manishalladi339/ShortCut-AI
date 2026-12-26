"""Offline benchmark scorer: provide captured model JSON keyed by fixture ID."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from services.creation_benchmark import score_benchmark


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("responses",type=Path)
    args=parser.parse_args()
    cases=json.loads((ROOT/"benchmarks"/"creation_intent_cases.json").read_text(encoding="utf-8"))
    responses=json.loads(args.responses.read_text(encoding="utf-8"))
    if not isinstance(responses,dict):
        parser.error("Responses must be an object keyed by scenario ID")
    result=score_benchmark(cases,responses)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result["failed"]==0 and result["not_run"]==0 else 1


if __name__=="__main__":
    sys.exit(main())
