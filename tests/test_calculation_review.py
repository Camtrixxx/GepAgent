"""Explicit correction links are local relationships, never evidence approval."""
from copy import deepcopy

import pytest

from gep_core.calculation_review import apply_calculation_corrections


A, B, C, D = (digit * 32 for digit in "abcd")


def calculation(identifier, value=10, supersedes=None, reason="修正人均单位换算"):
    result = {"kind": "auxiliary", "calculation_id": identifier,
              "result": {"value": value, "unit": "元/人"},
              "inputs": [{"value": value, "unit": "元/人", "basis": "用户提供"}],
              "notice": "辅助计算，单位尚未审核。"}
    if supersedes is not None:
        result.update(supersedes_calculation_id=supersedes, correction_reason=reason,
                      review_status="unresolved_correction")
    return result


def test_explicit_correction_preserves_original_values_and_has_no_mutation():
    original = [calculation(A, 10000), calculation(B, 1, A)]
    before = deepcopy(original)
    reviewed = apply_calculation_corrections(original)
    assert original == before
    assert reviewed[0]["review_status"] == "superseded"
    assert reviewed[0]["superseded_by"] == B
    assert reviewed[0]["result"]["value"] == 10000
    assert reviewed[1]["result"]["value"] == 1
    assert reviewed[1]["review_status"] == "corrected"
    assert reviewed[1]["supersedes_calculation_id"] == A
    assert "未审核" in reviewed[1]["notice"]
    reviewed[0]["inputs"][0]["value"] = 123
    assert original == before


def test_chained_corrections_retain_both_reasons_and_are_idempotent():
    original = [calculation(A), calculation(B, 1, A, "修正单位"), calculation(C, 2, B, "修正人口")]
    reviewed = apply_calculation_corrections(original)
    assert [c["review_status"] for c in reviewed] == ["superseded", "superseded", "corrected"]
    assert reviewed[0]["correction_reason"] == "修正单位"
    assert reviewed[1]["correction_reason"] == "修正人口"
    assert reviewed[1]["applied_correction_reason"] == "修正单位"
    assert reviewed[1]["superseded_by"] == C
    assert apply_calculation_corrections(reviewed) == reviewed


@pytest.mark.parametrize("case", ["unknown", "forward", "self", "duplicate_target", "duplicate_current",
                                 "missing_reason", "blank_reason", "reason_without_target", "invalid_id", "invalid_reason"])
def test_invalid_declaration_never_supersedes_another_calculation(case):
    records = [calculation(A), calculation(B, 1, A)]
    current = records[1]
    if case == "unknown":
        current["supersedes_calculation_id"] = D
    elif case == "forward":
        records.reverse()
    elif case == "self":
        current["supersedes_calculation_id"] = B
    elif case == "duplicate_target":
        records.insert(0, calculation(A))
    elif case == "duplicate_current":
        records.append(calculation(B))
    elif case == "missing_reason":
        current.pop("correction_reason")
    elif case == "blank_reason":
        current["correction_reason"] = "  "
    elif case == "reason_without_target":
        current.pop("supersedes_calculation_id")
    elif case == "invalid_id":
        current["calculation_id"] = "not-a-server-calculation-id"
    elif case == "invalid_reason":
        current["correction_reason"] = "修正\x00原因"
    index = records.index(current)
    reviewed = apply_calculation_corrections(records)
    assert not any(c.get("review_status") == "superseded" for c in reviewed)
    assert reviewed[index]["review_status"] == "unresolved_correction"
    assert "未替换原记录" in reviewed[index]["notice"]
    assert apply_calculation_corrections(reviewed) == reviewed


@pytest.mark.parametrize("failed_part", ["new", "old"])
@pytest.mark.parametrize("failure", [{"error": "E_CALCULATE"}, {"state": "failed"}, {"result": None},
                                     {"result": {"value": None}}, {"result": {"value": True}},
                                     {"result": {"value": float("nan")}}, {"result": {"value": float("inf")}}])
def test_failed_results_cannot_form_a_correction(failed_part, failure):
    records = [calculation(A), calculation(B, 1, A)]
    records[1 if failed_part == "new" else 0].update(failure)
    reviewed = apply_calculation_corrections(records)
    assert reviewed[0].get("review_status") != "superseded"
    assert reviewed[1]["review_status"] == "unresolved_correction"


def test_regular_price_scenarios_do_not_implicitly_replace_one_another():
    records = [calculation(A, 111), calculation(B, 120)]
    assert apply_calculation_corrections(records) == records
    # A prior analysis is deliberately not passed into this one.
    later = apply_calculation_corrections([calculation(C, 125, A)])
    assert later[0]["review_status"] == "unresolved_correction"
    assert records[0].get("review_status") is None


def test_correction_must_follow_latest_link_not_replace_same_old_result_twice():
    reviewed = apply_calculation_corrections([calculation(A), calculation(B, 1, A), calculation(C, 2, A)])
    assert reviewed[0]["superseded_by"] == B
    assert reviewed[1]["review_status"] == "corrected"
    assert reviewed[2]["review_status"] == "unresolved_correction"


def test_later_duplicate_retracts_prior_link_without_losing_numbers():
    first = apply_calculation_corrections([calculation(A), calculation(B, 1, A)])
    reviewed = apply_calculation_corrections([*first, calculation(A, 20)])
    assert reviewed[0].get("review_status") is None
    assert reviewed[0].get("superseded_by") is None
    assert reviewed[1]["review_status"] == "unresolved_correction"
    assert [c["result"]["value"] for c in reviewed] == [10, 1, 20]


@pytest.mark.parametrize("missing_reason", [None, ""])
def test_correcting_unresolved_number_cannot_later_validate_its_original_bad_link(missing_reason):
    middle = calculation(B, 1, A, missing_reason)
    if missing_reason is None:
        middle.pop("correction_reason")
    reviewed = apply_calculation_corrections([calculation(A), middle, calculation(C, 2, B)])
    assert reviewed[0].get("review_status") is None
    assert reviewed[1]["review_status"] == "superseded"
    assert reviewed[1]["superseded_by"] == C
    assert "未替换原记录" in reviewed[1]["correction_notice"]
    assert apply_calculation_corrections(reviewed) == reviewed
    assert apply_calculation_corrections(reviewed)[0].get("review_status") is None
