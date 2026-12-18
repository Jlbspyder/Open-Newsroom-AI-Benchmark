"""Original deterministic structured-claim demo. Does not grade arbitrary prose."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def score(dataset, report, config):
    if dataset.get("kind") != "demo" or report.get("kind") != "mock":
        raise ValueError("Demo scorer accepts demo data and mock reports only")
    categories = {c["id"]: c for c in config["categories"]}
    facts = {f["id"]: f for f in dataset["facts"]}
    if len(facts) != len(dataset["facts"]):
        raise ValueError("Duplicate fact IDs")
    rows, seen = [], set()
    for claim in report["claims"]:
        if claim["id"] in seen or claim["category"] not in categories:
            raise ValueError("Duplicate claim ID or unknown category")
        seen.add(claim["id"])
        if claim["text"] not in report["summary"]:
            raise ValueError("Claim text must occur in saved summary")
        fact = facts.get(claim.get("fact_id"))
        status = "uncertain"
        reason = "No eligible exact check; source review required, not automatically unsupported"
        if fact and fact["category"] != claim["category"]:
            raise ValueError("Claim/reference category mismatch")
        if (fact and fact.get("input_supported") and
                fact["verification_status"] == "source_checked" and
                claim["category"] in {"decision", "number"}):
            equal = type(claim.get("value")) is type(fact["expected"]) and claim.get("value") == fact["expected"]
            status = "correct" if equal else "contradicted"
            reason = "Exact structured comparison; subject established by hand-authored reference mapping"
        rows.append({**claim, "status": status, "reason": reason,
                     "evidence": {"source_url": dataset["sources"][fact["source_index"]],
                                  "locator": fact["locator"]} if fact else None})
    metrics = []
    for key, category in categories.items():
        selected = [r for r in rows if r["category"] == key]
        correct = sum(r["status"] == "correct" for r in selected)
        contradicted = sum(r["status"] == "contradicted" for r in selected)
        uncertain = sum(r["status"] == "uncertain" for r in selected)
        denominator = correct + contradicted
        numerator = contradicted if key == "unsupported" else correct
        metrics.append({**category, "numerator": numerator, "denominator": denominator,
                        "uncertain": uncertain, "excluded": 0, "contradicted": contradicted,
                        "rate": numerator / denominator if denominator else None})
    return {"kind": "mock", "label": "MOCK DEMONSTRATION - not AI model benchmark results",
            "schema_version": "0.1", "category_version": config["version"], "dataset_id": dataset["id"],
            "report_id": report["id"], "model": None, "summary": report["summary"],
            "input_hashes": {"dataset": digest(dataset), "report": digest(report), "categories": digest(config)},
            "limitations": ["Hand-authored summary and claim mapping; no model generation or judging",
                            "Official-record fields, not transcript-to-report evaluation",
                            "Source-checked by agent; no human verification or newsroom validation",
                            "Only decision and numerical exact checks implemented; other categories remain N/A"],
            "metrics": metrics, "claims": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=ROOT / "data/fixtures/council-demo.json")
    parser.add_argument("--report", type=Path, default=ROOT / "data/fixtures/mock-report.json")
    parser.add_argument("--categories", type=Path, default=ROOT / "data/categories.json")
    parser.add_argument("--output", type=Path, default=ROOT / "results/mock/demo.json")
    args = parser.parse_args()
    destination = args.output.resolve()
    if not destination.is_relative_to((ROOT / "results/mock").resolve()) or destination.suffix != ".json":
        parser.error("Demo exports must be JSON under results/mock; real publication paths are forbidden")
    result = score(load(args.dataset), load(args.report), load(args.categories))
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    with destination.with_suffix(".csv").open("w", newline="", encoding="utf-8") as handle:
        fields = ["numerator", "denominator", "uncertain", "excluded", "rate"]
        writer = csv.DictWriter(handle, fieldnames=["kind", "category", *fields])
        writer.writeheader()
        for metric in result["metrics"]:
            writer.writerow({"kind": "mock", "category": metric["id"], **{k: metric[k] for k in fields}})
    print(f"Mock results only: {destination}")


if __name__ == "__main__":
    main()
