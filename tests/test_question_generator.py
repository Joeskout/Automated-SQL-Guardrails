import json

import src.question_generator as qg
from src.question_generator import (
    CATEGORIES,
    SampleQuestionBank,
    build_rule_based_questions,
    load_cached_questions,
    save_cached_questions,
    schema_fingerprint,
)


def _sample_bank() -> dict[str, list[str]]:
    return {
        "Overview": [
            "Total revenue and order count",
            "Top 5 categories by sales",
        ],
        "Trends": [
            "Monthly revenue trend",
            "Delivery delay rate by month",
        ],
        "Segments & Breakdowns": [
            "Revenue by shipping mode",
            "Sales by customer segment",
        ],
        "Geography & Comparisons": [
            "Profit by country",
            "Compare regional order values",
        ],
        "Risks & Outliers": [
            "Orders with negative profit",
            "High-discount low-margin items",
        ],
    }


def _assert_valid_bank(bank: dict[str, list[str]]) -> None:
    assert list(bank.keys()) == CATEGORIES
    for category, questions in bank.items():
        assert isinstance(questions, list)
        assert 2 <= len(questions) <= 3
        assert all(isinstance(q, str) and q.strip() for q in questions), f"Invalid question in {category}"


def test_sample_question_bank_to_dict_exact_categories():
    bank = SampleQuestionBank(
        overview=_sample_bank()["Overview"],
        trends=_sample_bank()["Trends"],
        segments_and_breakdowns=_sample_bank()["Segments & Breakdowns"],
        geography_and_comparisons=_sample_bank()["Geography & Comparisons"],
        risks_and_outliers=_sample_bank()["Risks & Outliers"],
    )

    result = bank.to_dict()

    assert set(result.keys()) == {
        "Overview",
        "Trends",
        "Segments & Breakdowns",
        "Geography & Comparisons",
        "Risks & Outliers",
    }
    _assert_valid_bank(result)


def test_schema_fingerprint_deterministic_and_order_independent():
    schema_a = {
        "orders": ["id", "total", "created_at"],
        "customers": ["id", "segment"],
    }
    schema_b = {
        "customers": ["id", "segment"],
        "orders": ["id", "total", "created_at"],
    }
    schema_changed = {
        "orders": ["id", "total", "created_at", "discount"],
        "customers": ["id", "segment"],
    }

    fp_a = schema_fingerprint(schema_a)
    fp_b = schema_fingerprint(schema_b)
    fp_changed = schema_fingerprint(schema_changed)

    assert len(fp_a) == 16
    assert fp_a == fp_b
    assert fp_a != fp_changed


def test_save_and_load_cached_questions_round_trip(tmp_path, monkeypatch):
    cache_file = tmp_path / "question_cache.json"
    monkeypatch.setattr(qg, "_cache_path", lambda: cache_file)

    schema = {"supply_chain": ["order_id", "sales", "delivery_status"]}
    fp = schema_fingerprint(schema)
    bank = _sample_bank()

    assert load_cached_questions(fp) is None

    save_cached_questions(fp, bank)

    assert cache_file.exists()
    raw = json.loads(cache_file.read_text(encoding="utf-8"))
    assert fp in raw
    assert load_cached_questions(fp) == bank


def test_load_cached_questions_returns_none_on_invalid_payload(tmp_path, monkeypatch):
    cache_file = tmp_path / "question_cache.json"
    cache_file.write_text("{not valid json", encoding="utf-8")
    monkeypatch.setattr(qg, "_cache_path", lambda: cache_file)

    assert load_cached_questions("missing_fp") is None


def test_build_rule_based_questions_adapts_to_schemas():
    supply_bank = build_rule_based_questions(
        {"supply_chain": ["order_id", "sales", "shipping_mode", "delivery_status"]}
    )
    _assert_valid_bank(supply_bank)
    flattened_supply = " ".join(q.lower() for qs in supply_bank.values() for q in qs)
    assert "delivery" in flattened_supply or "shipping" in flattened_supply

    ecom_bank = build_rule_based_questions(
        {
            "customers": ["id", "segment", "country"],
            "orders": ["id", "customer_id", "status"],
            "products": ["id", "price"],
        }
    )
    _assert_valid_bank(ecom_bank)
    flattened_ecom = " ".join(q.lower() for qs in ecom_bank.values() for q in qs)
    assert "segment" in flattened_ecom or "smb" in flattened_ecom

    generic_bank = build_rule_based_questions(
        {
            "employees": [
                "emp_id",
                "hire_date",
                "department",
                "office_city",
                "annual_salary",
            ]
        }
    )
    _assert_valid_bank(generic_bank)
    flattened_generic = " ".join(q for qs in generic_bank.values() for q in qs)
    assert "employees" in flattened_generic
    assert "annual_salary" in flattened_generic
    assert "hire_date" in flattened_generic
    assert "department" in flattened_generic
    assert "office_city" in flattened_generic
