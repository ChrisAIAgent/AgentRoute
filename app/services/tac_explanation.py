"""Build TAC explanation facts and render text only from the engine's values."""

from decimal import Decimal


def explain_facts(result, visits):
    base, selected = result["baseline"], result["selected"]
    facts = {}
    if base["candidate_id"] == selected["candidate_id"]:
        rejected = {v["candidate_id"] for v in result["diagnostics"]["verdicts"] if v["code"] == "ADDS_RED_STOP"}
        faster = [row for row in result["rows"] if row["candidate_id"] in rejected
                  and row["duration_min"] < base["duration_min"] and row["new_red"]]
        if faster:
            challenger = min(faster, key=lambda r: (r["duration_min"], r["distance_km"], r["candidate_id"]))
            risk = max(challenger["new_red"], key=lambda r: (r["drop"], -r["visit_id"]))
            facts["rejected_red"] = {**risk, "name": visits[risk["visit_id"]]["name"],
                                     "position": challenger["order"].index(risk["visit_id"])+1,
                                     "faster_min": base["duration_min"]-challenger["duration_min"]}
    else:
        rescued = [vid for vid, late in base["avoidable"].items()
                   if late > 0 and not selected["avoidable"].get(vid) and selected["slack"].get(vid, -1) >= 0]
        if rescued:
            vid = max(rescued, key=lambda v: (base["avoidable"][v], -v))
            facts["rescued"] = {"name": visits[vid]["name"], "visit_id": vid,
                                "position": selected["order"].index(vid)+1, "slack": selected["slack"][vid]}
        else:
            restored = [
                {"name": visits[vid]["name"], "before": before, "after": selected["slack"][vid]}
                for vid, before in base["slack"].items()
                if 0 <= before < 15 and selected["slack"].get(vid, -1) >= 15
            ]
            if restored:
                facts["restored_slack"] = restored[:2]
    return facts


def citation_values(analysis):
    base = analysis["baseline"]
    selected = next(row for row in analysis["candidates"] if row["candidate_id"] == analysis["best_candidate_id"])
    # Distance is a sum of OSRM metre cells at decimetre precision. Convert
    # once here so prose uses the same signed difference as the card.
    distance = Decimal(str(selected["distance_km"]))-Decimal(str(base["distance_km"]))
    return {
        "candidate_id": selected["candidate_id"],
        "kept": selected["candidate_id"] == base["candidate_id"],
        "avoidable_before": base["risk"]["avoidable_late_min"],
        "avoidable_after": selected["risk"]["avoidable_late_min"],
        "red_before": base["risk"]["red_count"], "red_after": selected["risk"]["red_count"],
        "new_red": selected["risk"]["new_red_count"] if "new_red_count" in selected["risk"]
        else len(selected["risk"]["new_red"]),
        "minutes_delta": selected["duration_min"]-base["duration_min"],
        "km_delta": str(distance.quantize(Decimal("0.0001"))),
        "unavoidable_min": selected["risk"]["unavoidable_late_min"] if "unavoidable_late_min" in selected["risk"]
        else sum(row["minutes"] for row in selected["risk"]["unavoidable"]),
        **analysis["explanation_facts"],
    }


def model_facts(values):
    facts = {key: value for key, value in values.items() if key not in ("rescued", "rejected_red", "restored_slack")}
    for key in ("rescued", "rejected_red"):
        if key in values:
            facts[key] = {k: v for k, v in values[key].items() if k not in ("name", "visit_id")}
    if values.get("restored_slack"):
        facts["restored_slack"] = [{k: v for k, v in row.items() if k != "name"}
                                  for row in values["restored_slack"]]
    return facts


def render(values, emphasis):
    def label(row):
        # Names come from the route, never from the provider. Keep sentence
        # boundaries stable even if an imported name contains punctuation.
        text = " ".join(row["name"].split()).translate(str.maketrans("。！？", "···"))
        return f"「{text}」"

    rejected = values.get("rejected_red")
    rescued = values.get("rescued")
    restored = values.get("restored_slack", [])
    if values["kept"] and rejected:
        head = (f"保留原路线，快线会把{label(rejected)}排到第 {rejected['position']} 站，"
                f"关窗余量从 {rejected['before']} 降到 {rejected['after']} 分钟，减少 {rejected['drop']} 分钟")
        tail = f"相当于放弃 {rejected['faster_min']} 分钟的工时收益，避免这个新增红线站"
    elif values["kept"]:
        head = "保留原路线"
        tail = "已评估的候选没有更优的风险和收益组合"
    else:
        if rescued:
            head = (f"{label(rescued)}排在第 {rescued['position']} 站，关窗余量 {rescued['slack']} 分钟，"
                    f"全线可避免迟到从 {values['avoidable_before']} 变为 {values['avoidable_after']} 分钟")
        elif values["avoidable_after"] != values["avoidable_before"]:
            head = (f"可避免迟到从 {values['avoidable_before']} 变为 {values['avoidable_after']} 分钟，"
                    f"新增红线 {values['new_red']} 站")
        elif restored:
            changes = "、".join(f"{label(row)}从 {row['before']} 到 {row['after']} 分钟" for row in restored)
            head = f"关窗余量{changes}，新增红线 {values['new_red']} 站"
        elif values["red_after"] < values["red_before"]:
            head = f"红线站从 {values['red_before']} 降到 {values['red_after']} 站，新增红线 {values['new_red']} 站"
        else:
            head = f"推荐站序新增红线 {values['new_red']} 站，可避免迟到 {values['avoidable_after']} 分钟"
        if values["unavoidable_min"]:
            head += f"，不可避免迟到 {values['unavoidable_min']} 分钟单列"
        mins, km = values["minutes_delta"], Decimal(values["km_delta"])
        time = f"工时{'增加' if mins > 0 else '减少'} {abs(mins)} 分钟" if mins else "工时持平"
        distance = f"里程{'增加' if km > 0 else '减少'} {abs(km).normalize():f} 公里" if km else "里程持平"
        tail = f"{time}，{distance}"
    if not values["kept"] and emphasis == "cost_first":
        return f"{tail}。{head}。"
    return f"{head}。{tail}。"
