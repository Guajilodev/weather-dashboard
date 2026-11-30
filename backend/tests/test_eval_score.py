from eval.score import numbers_in, score_case


def test_numbers_in_ignores_iso_dates():
    assert numbers_in("El 2026-11-29 la temperatura fue 21.5 °C.") == [21.5]


def test_score_case_rejects_grounded_answer_without_successful_tool():
    case = {
        "id": "avg-madrid",
        "question": "¿Promedio en Madrid?",
        "expected": {
            "verdict": "grounded",
            "tools": ["calcular_estadistica"],
            "city": "Madrid",
            "metric": "temperature",
            "aggregation": "avg",
        },
    }

    result = score_case(case, "El promedio fue 20.0 °C.", [], expected_value=20.0)

    assert result["verdict_ok"] is False
    assert result["tools_ok"] is False
    assert result["passed"] is False


def test_score_case_passes_grounded_answer_with_matching_tool():
    case = {
        "id": "avg-madrid",
        "question": "¿Promedio en Madrid?",
        "expected": {
            "verdict": "grounded",
            "tools": ["calcular_estadistica"],
            "city": "Madrid",
            "metric": "temperature",
            "aggregation": "avg",
        },
    }
    tool_calls = [
        {
            "name": "calcular_estadistica",
            "arguments": {"city": "Madrid"},
            "result_count": 3,
            "error": "",
        }
    ]

    result = score_case(case, "El promedio fue 20.0 °C en Madrid.", tool_calls, expected_value=20.0)

    assert result["passed"] is True
