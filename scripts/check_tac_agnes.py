"""Verify the explanation path against five frozen cases without writing to Plan."""

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

from app.services import model_provider
from app.services.tac_explanation import explain_facts


RUNS = Path(__file__).resolve().parents[1] / "Agent Test Runs"
SOURCE = RUNS / "20261128-single-route-regression/regression-topology.json"
OUTPUT = SOURCE.with_name("agnes-explanation-check.json")


def card(row, base=False):
    return {
        "candidate_id": "current" if base else row["candidate_id"],
        "duration_min": row["duration_min"], "distance_km": row["distance_km"],
        "risk": {key:row[key] for key in ("avoidable_late_min", "new_red", "red_count", "unavoidable")},
    }


def cases(report):
    routes = report["routes"]
    for name in ("17", "37", "47", "MTL-Anjum-2", "MTL-Achraf-2"):
        route = routes[name]
        facts = {}
        if name in ("17", "37"):
            base = next(row for row in route["rows"] if "v172" in row["sources"])
        elif name == "47":
            base = report["tao_fallback"]["selected"]
        else:
            base = route["baseline"]
        selected = route["selected"]
        before = card(base, True)
        after = card(selected)
        if name == "MTL-Anjum-2":
            facts["rescued"] = {"visit_id":12, "name":"S12", "position":selected["order"].index(12)+1,
                                "slack":selected["slack"]["12"]}
        if name == "MTL-Achraf-2":
            guard = report["achraf_fast_guard"]
            facts = explain_facts(guard, {12:{"name":"S12"}})
        yield name, {"explanation_facts": facts, "baseline":before,
                     "best_candidate_id":after["candidate_id"],
                     "candidates":[before] if after["candidate_id"] == "current" else [before, after]}


EXPECTED_TOKENS = {
    "17": ["74", "0", "0", "2", "0.9198"],
    "37": ["2", "0", "0", "11", "1", "1.2705"],
    "47": ["29", "0", "0", "15", "11.341"],
    "MTL-Anjum-2": ["12", "11", "37", "65", "0", "3", "3", "2.2312"],
    "MTL-Achraf-2": ["12", "16", "72", "10", "62", "16"],
}


def check(case):
    name, analysis = case
    began = time.perf_counter()
    decision, _ = model_provider.decide("验证冻结回算说明", analysis, None)
    reply = decision["reply"]
    output = decision["explanation"]
    numbers = re.findall(r"\d+(?:\.\d+)?", reply)
    status = (
        output["source"] == "provider"
        and decision["action"] == "analyze"
        and decision["candidate_id"] == analysis["best_candidate_id"]
        and reply.count("。") == 2
        and sorted(numbers) == sorted(EXPECTED_TOKENS[name])
    )
    return {"case":name, "ok":status, "reply":reply, "numbers":numbers, "expected":EXPECTED_TOKENS[name],
            "latency_ms":round((time.perf_counter()-began)*1000), **output}


def main():
    config = model_provider.configuration()
    if not config["configured"] or urlsplit(config["base_url"]).hostname != "apihub.agnes-ai.com":
        raise SystemExit("A configured Agnes provider is required.")
    report = json.loads(SOURCE.read_text(encoding="utf-8"))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(check, cases(report)))
    payload = {"model":config["model_name"], "results":results}
    OUTPUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2)+"\n", encoding="utf8")
    for result in results:
        print(result["case"], result["source"], result["ok"], result["reply"], result["error"])
    if not all(result["ok"] for result in results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
