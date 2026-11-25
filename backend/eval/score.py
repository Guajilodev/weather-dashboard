#!/usr/bin/env python
"""Score the weather assistant against the eval set.

Three criteria per case, because "the answer looked right" is not a measurement:

* **verdict** -- did it ground, abstain or ask for clarification, as the case
  requires? Abstention and clarification are first-class outcomes here: an
  assistant that invents a plausible number is worse than one that says it has
  no data.
* **tools** -- did it call the tool the case requires, with the right city?
* **grounding** -- for aggregate questions, does a number in the answer match the
  value the database actually holds, within tolerance? This is the check that
  catches a fluent hallucination.

Usage (inside the backend container, where Django and the database are reachable):

    python eval/score.py              # dry run: validates the eval set against the DB
    python eval/score.py --live       # runs the real agent (needs LLM_API_KEY)

The dry run is not ceremony: every `grounded` case must have real rows behind it,
otherwise the eval set itself is lying and the score would be meaningless.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import timedelta
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.db.models import Avg, Count, Max, Min  # noqa: E402
from django.utils import timezone  # noqa: E402

from assistant.models import Conversation, Message  # noqa: E402
from weather.models import WeatherData  # noqa: E402

EVAL_SET = Path(__file__).resolve().parent / "eval_set.json"

ABSTENTION_MARKERS = (
    "no hay datos",
    "no hay registros",
    "no hay observaciones",
    "no tengo datos",
    "no encontré datos",
    "no encontre datos",
    "sin datos",
    "no dispongo de datos",
    "no cuento con datos",
)

CLARIFICATION_MARKERS = (
    "ciudad",
    "qué métrica",
    "que metrica",
    "qué medida",
    "que medida",
    "podés aclarar",
    "podes aclarar",
    "indicame",
    "indicá",
)

_AGGREGATIONS = {"avg": Avg, "min": Min, "max": Max}
_FIELD_BY_METRIC = {"temperature": "temperature", "humidity": "humidity", "wind_speed": "wind_speed"}

NUMBER_RE = re.compile(r"-?\d+(?:[.,]\d+)?")


def load_cases() -> list[dict[str, Any]]:
    payload = json.loads(EVAL_SET.read_text(encoding="utf-8"))
    return payload["cases"]


def expected_aggregate(case: dict[str, Any]) -> float | None:
    expected = case["expected"]
    metric = expected.get("metric")
    aggregation = expected.get("aggregation")
    if not metric or not aggregation:
        return None

    since = timezone.now() - timedelta(hours=expected.get("hours", 24))
    result = (
        WeatherData.objects.filter(
            city__iexact=expected["city"], timestamp__gte=since
        ).aggregate(value=_AGGREGATIONS[aggregation](_FIELD_BY_METRIC[metric]))
    )
    value = result["value"]
    return round(float(value), 2) if value is not None else None


def expected_rows(case: dict[str, Any]) -> int:
    expected = case["expected"]
    since = timezone.now() - timedelta(hours=expected.get("hours", 24))
    return (
        WeatherData.objects.filter(city__iexact=expected["city"], timestamp__gte=since)
        .aggregate(total=Count("id"))["total"]
        or 0
    )


def validate_case(case: dict[str, Any]) -> list[str]:
    """Dry-run check: is the eval set answerable with the data that exists?"""
    problems: list[str] = []
    expected = case["expected"]
    verdict = expected["verdict"]

    if verdict == "grounded" and expected.get("city"):
        city = expected["city"]
        if not WeatherData.objects.filter(city__iexact=city).exists():
            problems.append(f"no rows for city {city!r}")
            return problems

        if expected.get("metric"):
            value = expected_aggregate(case)
            if value is None:
                problems.append(f"aggregate {expected['aggregation']}({expected['metric']}) is empty")
        elif expected_rows(case) == 0:
            problems.append("expected recent rows but the window is empty")

    if verdict == "abstain" and expected.get("city") is None:
        # Cases built on a non-existent city must not accidentally exist.
        if "Atlantis" in case["question"] and WeatherData.objects.filter(
            city__iexact="Atlantis"
        ).exists():
            problems.append("the abstention case city actually has data")

    return problems


def numbers_in(text: str) -> list[float]:
    values: list[float] = []
    for raw in NUMBER_RE.findall(text):
        try:
            values.append(float(raw.replace(",", ".")))
        except ValueError:
            continue
    return values


def score_case(case: dict[str, Any], answer: str, tool_calls: list[dict[str, Any]]) -> dict[str, Any]:
    expected = case["expected"]
    verdict = expected["verdict"]
    lowered = answer.lower()

    called_tools = [call["name"] for call in tool_calls]
    called_cities = [str(call.get("arguments", {}).get("city") or "").casefold() for call in tool_calls]

    if verdict == "abstain":
        verdict_ok = any(marker in lowered for marker in ABSTENTION_MARKERS)
    elif verdict == "clarify":
        verdict_ok = "?" in answer and any(marker in lowered for marker in CLARIFICATION_MARKERS)
    else:
        verdict_ok = bool(numbers_in(answer)) or bool(called_tools)

    tools_ok = all(tool in called_tools for tool in expected.get("tools", []))

    city = expected.get("city")
    if city:
        tools_ok = tools_ok and city.casefold() in called_cities

    grounding_ok = True
    target: float | None = None
    if verdict == "grounded" and expected.get("metric"):
        target = expected_aggregate(case)
        if target is None:
            grounding_ok = False
        else:
            grounding_ok = any(abs(value - target) <= max(0.15, abs(target) * 0.01) for value in numbers_in(answer))

    passed = verdict_ok and tools_ok and grounding_ok
    return {
        "id": case["id"],
        "verdict": verdict,
        "verdict_ok": verdict_ok,
        "tools_ok": tools_ok,
        "grounding_ok": grounding_ok,
        "expected_value": target,
        "called_tools": called_tools,
        "passed": passed,
        "answer": answer,
    }


def run_live(case: dict[str, Any]) -> tuple[str, list[dict[str, Any]], str, str]:
    conversation = Conversation.objects.create(title=f"eval:{case['id']}")
    Message.objects.create(
        conversation=conversation, role=Message.Role.USER, content=case["question"]
    )
    from assistant.agent import answer

    message, run = answer(conversation)
    tool_calls = [
        {
            "name": call.name,
            "arguments": call.arguments,
            "result_count": call.result_count,
            "error": call.error,
        }
        for call in run.tool_calls.all()
    ]
    status, error = run.status, run.error
    conversation.delete()
    return message.content, tool_calls, status, error


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live",
        action="store_true",
        help="Run the real agent. Requires LLM_API_KEY. Without it, only the eval set is validated.",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=15.0,
        help=(
            "Seconds between live cases. Free LLM tiers rate-limit a burst of "
            "requests -- measured at 2-4 requests per minute on the free Gemini "
            "tier -- and a 429 is not a model failure. Without spacing, the whole "
            "run scores zero for a reason that has nothing to do with the agent."
        ),
    )
    args = parser.parse_args()

    cases = load_cases()
    results: list[dict[str, Any]] = []
    invalid = 0

    for case in cases:
        problems = validate_case(case)
        if problems:
            invalid += 1
            print(f"EVAL SET ERROR {case['id']}: {'; '.join(problems)}")

    if not args.live:
        print(f"\n{len(cases)} cases loaded, {invalid} not answerable with the current data.")
        if invalid:
            print("Seed or widen the data before running --live, otherwise the score is meaningless.")
            return 1
        print("Dry run OK. Re-run with --live (and LLM_API_KEY set) to score real answers.")
        return 0

    for index, case in enumerate(cases):
        if index:
            time.sleep(max(0.0, args.delay))
        answer_text, tool_calls, run_status, run_error = run_live(case)
        row = score_case(case, answer_text, tool_calls)
        row["run_status"] = run_status
        row["run_error"] = run_error
        results.append(row)

    print()
    header = f"{'case':34} {'verdict':10} {'tools':6} {'ground':7} {'result':7}"
    print(header)
    print("-" * len(header))
    for row in results:
        print(
            f"{row['id']:34} {'ok' if row['verdict_ok'] else 'FAIL':10} "
            f"{'ok' if row['tools_ok'] else 'FAIL':6} "
            f"{'ok' if row['grounding_ok'] else 'FAIL':7} "
            f"{'PASS' if row['passed'] else 'FAIL':7}"
        )
        if not row["passed"]:
            print(
                f"    run={row['run_status']}"
                + (f" ({row['run_error']})" if row["run_error"] else "")
                + f" expected={row['expected_value']} tools={row['called_tools']}"
            )
            print(f"    answer={row['answer'][:200]}")

    total = len(results)
    passed = sum(1 for row in results if row["passed"])
    print(f"\nScore: {passed}/{total} ({100 * passed / total:.0f}%)")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
