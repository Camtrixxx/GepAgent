"""Resolve explicit arithmetic corrections within one analysis, without deleting evidence.

This is a relationship check, not dimensional analysis or business approval.
The caller must supply only the calculations of one analysis in execution order.
No database or previous conversation is consulted.
"""
from collections import Counter
from copy import deepcopy
import math
import re


REVIEW_FIELDS = (
    "review_status", "superseded_by", "supersedes_calculation_id",
    "correction_reason", "applied_correction_reason", "correction_notice",
)
_MANAGED_STATES = {"superseded", "corrected", "unresolved_correction"}


def _successful(calculation):
    result = calculation.get("result")
    value = result.get("value") if isinstance(result, dict) else None
    return (not calculation.get("error")
            and calculation.get("state") not in {"error", "failed", "interrupted", "running"}
            and type(value) in (int, float) and math.isfinite(value))


def _identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{32}", value) is not None


def apply_calculation_corrections(calculations):
    """Return independent records with validated, same-analysis correction links.

    Only an explicit successful later calculation may supersede an earlier,
    uniquely identified successful result. Ordinary scenarios remain independent.
    Previously generated review metadata is reconstructed, making this safe to
    apply again when another activity arrives or when saving an interrupted turn.
    """
    reviewed = deepcopy(calculations)
    counts = Counter(c.get("calculation_id") for c in reviewed
                     if isinstance(c.get("calculation_id"), str))
    # Strip derived decisions, preserving each declaration's original reason.
    # In A -> B -> C, B has both its reason for changing A and C's reason for
    # changing B; applied_correction_reason preserves the former.
    for calculation in reviewed:
        managed = calculation.get("review_status") in _MANAGED_STATES
        if managed and calculation.get("superseded_by") and not calculation.get("supersedes_calculation_id"):
            calculation.pop("correction_reason", None)
        if managed and "applied_correction_reason" in calculation:
            calculation["correction_reason"] = calculation["applied_correction_reason"]
        note = calculation.pop("correction_notice", "")
        if note and isinstance(calculation.get("notice"), str) and calculation["notice"].endswith(note):
            calculation["notice"] = calculation["notice"][:-len(note)].rstrip()
        if managed:
            calculation.pop("review_status", None)
        calculation.pop("superseded_by", None)
        calculation.pop("applied_correction_reason", None)

    earlier = {}
    for calculation in reviewed:
        current_id = calculation.get("calculation_id")
        requested = "supersedes_calculation_id" in calculation or "correction_reason" in calculation
        target_id = calculation.get("supersedes_calculation_id")
        reason = calculation.get("correction_reason")
        problem = ""
        if requested:
            if not _identifier(current_id) or counts[current_id] != 1:
                problem = "本次计算编号缺失、格式不符或不唯一"
            elif not _identifier(target_id):
                problem = "需要明确且有效的原计算编号"
            elif not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 500 or re.search(r"[\x00-\x1f\x7f]", reason):
                problem = "需要非空且有效的更正原因"
            elif target_id == current_id:
                problem = "计算不能替代自身"
            elif counts[target_id] != 1:
                problem = "原计算编号在本条分析内不存在或不唯一"
            elif target_id not in earlier:
                problem = "只能更正本条分析内此前已完成的计算，不能指向后续或其他分析"
            elif not _successful(calculation) or not _successful(earlier[target_id]):
                problem = "本次或原计算没有成功的数值结果"
            elif earlier[target_id].get("review_status") == "superseded":
                problem = "原计算已被更正，请引用其后续计算编号"
            if problem:
                note = f"更正关联未确认：{problem}；未替换原记录。更正仅限本条分析，不自动修改其他分析或正式成果。"
                calculation.update(review_status="unresolved_correction", correction_notice=note)
                calculation["notice"] = (str(calculation.get("notice") or "").rstrip() + " " + note).strip()
            else:
                reason = reason.strip()
                calculation.update(review_status="corrected", correction_reason=reason,
                                   applied_correction_reason=reason)
                previous = earlier[target_id]
                # An arithmetically successful result may itself have an
                # unresolved relationship. Correcting its number must not turn
                # its former missing/invalid reason into a valid declaration
                # when this list is normalized again.
                if ("supersedes_calculation_id" in previous or "correction_reason" in previous) and "applied_correction_reason" not in previous:
                    previous["applied_correction_reason"] = deepcopy(previous.get("correction_reason"))
                previous.update(review_status="superseded", superseded_by=current_id,
                                correction_reason=reason)
        if _identifier(current_id) and counts[current_id] == 1:
            earlier[current_id] = calculation
    return reviewed
