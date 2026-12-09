#!/usr/bin/env python
"""A/B check: graph evidence coverage with and without multi-hop planning.

Runs every question in the dataset twice against a live RAGCore server --
once with ``enable_multihop=false`` and once with ``true`` -- and reports how
many of the expected graph entities the retrieved context actually covers,
plus the number of sub-queries the planner produced.

Why graph entities and not chunks: the demo corpus is a single short policy
document that fits in one chunk, so chunk recall is 100% in both arms and
would hide any retrieval difference. Entity/relation coverage shows whether
the second retrieval pass brought in the other rules the answer needs.

Usage:
    python scripts/eval_multihop_coverage.py
    python scripts/eval_multihop_coverage.py --endpoint http://127.0.0.1:9621 \
        --dataset scripts/multihop_eval_dataset.json --output coverage.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_DATASET = Path(__file__).with_name("multihop_eval_dataset.json")
DEFAULT_ENDPOINT = "http://127.0.0.1:9621"
DEFAULT_MODE = "mix"


def _post_json(url: str, payload: dict, api_key: str | None, timeout: float) -> dict:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    if api_key:
        request.add_header("X-API-Key", api_key)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _evidence_names(payload: dict) -> set[str]:
    data = (payload or {}).get("data") or {}
    names: set[str] = set()
    for entity in data.get("entities") or []:
        name = str(entity.get("entity_name", "")).strip()
        if name:
            names.add(name)
    for relation in data.get("relationships") or []:
        for key in ("src_id", "tgt_id"):
            name = str(relation.get(key, "")).strip()
            if name:
                names.add(name)
    return names


def _coverage(expected: list[str], evidence: set[str]) -> tuple[float, list[str]]:
    missing = [item for item in expected if item not in evidence]
    if not expected:
        return 1.0, []
    return (len(expected) - len(missing)) / len(expected), missing


def run_arm(
    endpoint: str,
    dataset: list[dict],
    mode: str,
    enable_multihop: bool,
    api_key: str | None,
    timeout: float,
    top_k: int | None = None,
    chunk_top_k: int | None = None,
) -> dict:
    url = endpoint.rstrip("/") + "/query/data"
    rows = []
    total_expected = 0
    total_matched = 0

    for case in dataset:
        payload = {
            "query": case["question"],
            "mode": mode,
            "enable_multihop": enable_multihop,
        }
        if top_k is not None:
            payload["top_k"] = top_k
        if chunk_top_k is not None:
            payload["chunk_top_k"] = chunk_top_k
        started = time.perf_counter()
        try:
            response = _post_json(url, payload, api_key, timeout)
            error = None
        except urllib.error.HTTPError as exc:
            response = {}
            error = f"HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')[:200]}"
        except Exception as exc:  # noqa: BLE001 - report, do not abort the run
            response = {}
            error = str(exc)
        elapsed = time.perf_counter() - started

        evidence = _evidence_names(response)
        expected = case.get("expected_entities", [])
        score, missing = _coverage(expected, evidence)
        total_expected += len(expected)
        total_matched += len(expected) - len(missing)

        processing = (response.get("metadata") or {}).get("processing_info") or {}
        multihop = processing.get("multihop") or {}
        rows.append(
            {
                "id": case.get("id"),
                "question": case["question"],
                "coverage": round(score, 3),
                "missing": missing,
                "entities_returned": len(
                    (response.get("data") or {}).get("entities") or []
                ),
                "relations_returned": len(
                    (response.get("data") or {}).get("relationships") or []
                ),
                "sub_queries": [
                    item.get("query") for item in multihop.get("sub_queries") or []
                ],
                "standalone_query": multihop.get("standalone_query"),
                "latency_s": round(elapsed, 2),
                "error": error,
            }
        )

    aggregate = round(total_matched / total_expected, 3) if total_expected else 0.0
    return {"enable_multihop": enable_multihop, "coverage": aggregate, "rows": rows}


def _print_table(baseline: dict, multihop: dict) -> None:
    header = (
        f"{'id':<4} {'base':>6} {'multi':>6}  {'sub':>3}  "
        f"{'base entities':>13} {'multi entities':>14}  question"
    )
    print(header)
    print("-" * len(header))
    for base_row, multi_row in zip(baseline["rows"], multihop["rows"]):
        print(
            f"{base_row['id']:<4} {base_row['coverage']:>6.3f} "
            f"{multi_row['coverage']:>6.3f}  {len(multi_row['sub_queries']):>3}  "
            f"{base_row['entities_returned']:>13} "
            f"{multi_row['entities_returned']:>14}  {base_row['question']}"
        )
        if multi_row["missing"]:
            print(f"     missing with multihop: {', '.join(multi_row['missing'])}")
        for row in (base_row, multi_row):
            if row["error"]:
                print(f"     {row['id']} error: {row['error']}")
    print("-" * len(header))
    delta = multihop["coverage"] - baseline["coverage"]
    print(
        f"aggregate graph-evidence coverage: baseline={baseline['coverage']:.3f} "
        f"multihop={multihop['coverage']:.3f} (delta={delta:+.3f})"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--endpoint", "-e", default=os.getenv("RAGCORE_API_URL", DEFAULT_ENDPOINT)
    )
    parser.add_argument("--dataset", "-d", default=str(DEFAULT_DATASET))
    parser.add_argument("--mode", default=DEFAULT_MODE)
    parser.add_argument(
        "--top-k",
        type=int,
        default=None,
        help="entities/relations per search. Lower it to stress retrieval; the "
        "default (server 40) already covers the whole demo graph.",
    )
    parser.add_argument("--chunk-top-k", type=int, default=None)
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument("--output", "-o", default=None, help="Write JSON results here")
    args = parser.parse_args()

    dataset = json.loads(Path(args.dataset).read_text(encoding="utf-8"))
    api_key = os.getenv("RAGCORE_API_KEY")

    baseline = run_arm(
        args.endpoint,
        dataset,
        args.mode,
        False,
        api_key,
        args.timeout,
        args.top_k,
        args.chunk_top_k,
    )
    multihop = run_arm(
        args.endpoint,
        dataset,
        args.mode,
        True,
        api_key,
        args.timeout,
        args.top_k,
        args.chunk_top_k,
    )

    _print_table(baseline, multihop)

    if args.output:
        Path(args.output).write_text(
            json.dumps(
                {"baseline": baseline, "multihop": multihop},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"\nRaw results written to {args.output}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
