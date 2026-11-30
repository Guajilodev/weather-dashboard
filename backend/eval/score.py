#!/usr/bin/env python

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
    "qué ciudad",
    "que ciudad",
    "cuál ciudad",
    "cual ciudad",
    "qué métrica",
    "que metrica",
    "qué medida",
    "que medida",
    "puedes aclarar",
    "podés aclarar",
    "indica",
    "especifica",
)

ISO_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
NUMBER_RE = re.compile(r"-?\d+(?:[.,]\d+)?")


def _setup_django() -> None:
    if str(BASE_DIR) not in sys.path:
        sys.path.insert(0, str(BASE_DIR))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()


def load_cases() -> list[dict[str, Any]]:
    payload = json.loads(EVAL_SET.read_text(encoding="utf-8"))
    return payload["cases"]


def expected_aggregate(case: dict[str, Any]) -> float | None:
    from django.db.models import Avg, Max, Min
    from django.utils import timezone
    from weather.models import WeatherData

    expected = case["expected"]
    metric = expected.get("metric")
    aggregation = expected.get("aggregation")
    if not metric or not aggregation:
        return None

    aggregators = {"avg": Avg, "min": Min, "max": Max}
    since = timezone.now() - timedelta(hours=expected.get("hours", 24))
    result = WeatherData.objects.filter(
        city__iexact=expected["city"], timestamp__gte=since
    ).aggregate(value=aggregators[aggregation](metric))
    value = result["value"]
    return round(float(value), 2) if value is not None else None


def expected_rows(case: dict[str, Any]) -> int:
    from django.utils import timezone
    from weather.models import WeatherData

    expected = case["expected"]
    since = timezone.now() - timedelta(hours=expected.get("hours", 24))
    return WeatherData.objects.filter(
        city__iexact=expected["city"], timestamp__gte=since
    ).count()


def validate_case(case: dict[str, Any]) -> list[str]:
    from weather.models import WeatherData

    problems: list[str] = []
    expected = case["expected"]
    verdict = expected["verdict"]

    if verdict == "grounded" and expected.get("city"):
        city = expected["city"]
        if not WeatherData.objects.filter(city__iexact=city).exists():
            problems.append(f"no rows for city {city!r}")
            return problems

        if expected.get("metric"):
            if expected_aggregate(case) is None:
                problems.append(
                    f"aggregate {expected['aggregation']}({expected['metric']}) is empty"
                )
        elif expected_rows(case) == 0:
            problems.append("expected recent rows but the window is empty")

    absent_city = expected.get("absent_city")
    if verdict == "abstain" and absent_city:
        if WeatherData.objects.filter(city__iexact=absent_city).exists():
            problems.append(f"abstention city {absent_city!r} actually has data")

    return problems


def numbers_in(text: str) -> list[float]:
    cleaned = ISO_DATE_RE.sub(" ", text)
    values: list[float] = []
    for raw in NUMBER_RE.findall(cleaned):
        try:
            values.append(float(raw.replace(",", ".")))
        except ValueError:
            continue
    return values


def score_case(
    case: dict[str, Any],
    answer: str,
    tool_calls: list[dict[str, Any]],
    *,
    expected_value: float | None = None,
) -> dict[str, Any]:
    expected = case["expected"]
    verdict = expected["verdict"]
    lowered = answer.lower()

    called_tools = [call["name"] for call in tool_calls]
    successful_calls = [
        call
        for call in tool_calls
        if not call.get("error") and call.get("result_count", 0) > 0
    ]

    if verdict == "abstain":
        verdict_ok = any(marker in lowered for marker in ABSTENTION_MARKERS)
    elif verdict == "clarify":
        verdict_ok = "?" in answer and any(marker in lowered for marker in CLARIFICATION_MARKERS)
    else:
        verdict_ok = bool(numbers_in(answer)) and bool(successful_calls)

    required_tools = expected.get("tools", [])
    city = expected.get("city")
    tools_ok = True
    for required in required_tools:
        matching = [call for call in successful_calls if call["name"] == required]
        if city:
            matching = [
                call
                for call in matching
                if str(call.get("arguments", {}).get("city") or "").casefold() == city.casefold()
            ]
        if not matching:
            tools_ok = False
            break

    grounding_ok = True
    target = expected_value
    if verdict == "grounded" and expected.get("metric"):
        if target is None:
            target = expected_aggregate(case)
        if target is None:
            grounding_ok = False
        else:
            tolerance = max(0.15, abs(target) * 0.01)
            grounding_ok = any(
                abs(value - target) <= tolerance for value in numbers_in(answer)
            )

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
    from assistant.agent import answer
    from assistant.models import Conversation, Message

    conversation = Conversation.objects.create(title=f"eval:{case['id']}")
    try:
        Message.objects.create(
            conversation=conversation, role=Message.Role.USER, content=case["question"]
        )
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
        return message.content, tool_calls, run.status, run.error
    finally:
        conversation.delete()


def main() -> int:
    _setup_django()

    parser = argparse.ArgumentParser(description="Score the weather assistant against the eval set.")
    parser.add_argument(
        "--live",
        action="store_true",
        help="Run the real agent (requires LLM_API_KEY). Without it, validates the eval set only.",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=15.0,
        help="Seconds to sleep between live cases to avoid provider rate limits.",
    )
    args = parser.parse_args()

    cases = load_cases()
    if not cases:
        print("Eval set is empty.")
        return 1

    invalid = 0
    for case in cases:
        problems = validate_case(case)
        if problems:
            invalid += 1
            print(f"EVAL SET ERROR {case['id']}: {'; '.join(problems)}")

    if invalid:
        print(f"\n{len(cases)} cases loaded, {invalid} not answerable with the current data.")
        return 1

    if not args.live:
        print(f"\n{len(cases)} cases loaded, 0 errors. Dry run OK.")
        return 0

    results: list[dict[str, Any]] = []
    for index, case in enumerate(cases):
        if index:
            time.sleep(max(0.0, args.delay))
        target = expected_aggregate(case) if case["expected"].get("metric") else None
        answer_text, tool_calls, run_status, run_error = run_live(case)
        row = score_case(case, answer_text, tool_calls, expected_value=target)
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
