from itertools import product

import pytest

from triage.models import (
    Action,
    Candidate,
    CanonicalItem,
    PolicyDecision,
    RunMode,
    Source,
    TicketState,
    TriageResult,
)
from triage.policy import RoutingPlan, decide, route
from triage.rules import RuleAction, RuleEvaluation, RuleMatch
from triage.settings import Thresholds

NO_RULES = RuleEvaluation("test")


def test_servicenow_source_does_not_loop_into_incident_creation(alert: CanonicalItem) -> None:
    incident = alert.model_copy(update={"source": Source.SERVICENOW, "priority_hint": 1})
    decision = decide(incident, NO_RULES, None, (), Thresholds())
    assert decision.policy_action is Action.REVIEW
    assert decision.reason == "servicenow_is_read_only"


@pytest.mark.parametrize(
    ("rule", "action", "review"),
    [
        (RuleAction.FORCE_P1, Action.CREATE, True),
        (RuleAction.FORCE_REVIEW, Action.REVIEW, True),
        (RuleAction.SUPPRESS, Action.SUPPRESS, False),
    ],
)
def test_deterministic_policy_without_model(
    alert: CanonicalItem, rule: RuleAction, action: Action, review: bool
) -> None:
    result = decide(
        alert, RuleEvaluation("test", (RuleMatch("test_rule", rule),)), None, (), Thresholds()
    )
    assert result.policy_action is action
    assert result.requires_review is review
    assert result.forced_priority == (1 if action is Action.CREATE else None)


def test_p1_hint_overrides_noise_rule(alert: CanonicalItem) -> None:
    rule = RuleEvaluation("test", (RuleMatch("test_rule", RuleAction.SUPPRESS),))
    result = decide(alert.model_copy(update={"priority_hint": 1}), rule, None, (), Thresholds())
    assert result.policy_action is Action.CREATE
    assert result.requires_review


def test_missing_model_goes_to_review(alert: CanonicalItem) -> None:
    assert decide(alert, NO_RULES, None, (), Thresholds()).reason == "model_unavailable"


@pytest.mark.parametrize(
    ("changes", "confidence", "action", "reason"),
    [
        ({}, {}, Action.CREATE, "actionable"),
        ({"is_noise": True}, {}, Action.REVIEW, "uncertain_or_conflicting_result"),
        ({"is_actionable": False}, {}, Action.REVIEW, "uncertain_or_conflicting_result"),
        ({"needs_human_review": True}, {}, Action.REVIEW, "uncertain_or_conflicting_result"),
        ({"is_p1_candidate": True}, {}, Action.CREATE, "model_p1"),
        ({"is_p1_candidate": True}, {"is_p1_candidate": 0.60}, Action.REVIEW, "possible_p1"),
        ({"priority": 1}, {}, Action.REVIEW, "possible_p1"),
        ({"category": "   "}, {}, Action.REVIEW, "incident_fields_uncertain"),
        ({"urgency": None}, {}, Action.REVIEW, "incident_fields_uncertain"),
        ({}, {"assignment_group": 0.84}, Action.REVIEW, "incident_fields_uncertain"),
        ({}, {"is_actionable": 0.84}, Action.REVIEW, "incident_fields_uncertain"),
        ({"is_noise": True, "is_actionable": False}, {}, Action.SUPPRESS, "confident_noise"),
        (
            {"is_noise": True, "is_actionable": False},
            {"overall": 0.94},
            Action.REVIEW,
            "suppression_uncertain",
        ),
        (
            {"is_noise": True, "is_actionable": False},
            {"is_p1_candidate": 0.94},
            Action.REVIEW,
            "suppression_uncertain",
        ),
    ],
)
def test_model_policy(
    alert: CanonicalItem,
    valid_result: TriageResult,
    changes: dict[str, object],
    confidence: dict[str, float],
    action: Action,
    reason: str,
) -> None:
    result = valid_result.model_copy(
        update=changes | {"confidence": valid_result.confidence.model_copy(update=confidence)}
    )
    decision = decide(alert, NO_RULES, result, (), Thresholds())
    assert decision.policy_action is action
    assert decision.reason == reason
    assert decision.requires_review == (action is Action.REVIEW or reason == "model_p1")


@pytest.mark.parametrize(
    ("states", "changes", "confidence", "action", "reason"),
    [
        ((TicketState.OPEN,), {}, {}, Action.WORK_NOTE, "verified_open_duplicate"),
        ((TicketState.CLOSED,), {}, {}, Action.CREATE, "closed_duplicate_new_incident"),
        ((TicketState.UNKNOWN,), {}, {}, Action.REVIEW, "duplicate_unverified"),
        ((), {}, {}, Action.REVIEW, "duplicate_unverified"),
        ((TicketState.OPEN, TicketState.OPEN), {}, {}, Action.REVIEW, "duplicate_unverified"),
        (
            (TicketState.OPEN,),
            {"duplicate_of": "INC999"},
            {},
            Action.REVIEW,
            "duplicate_unverified",
        ),
        ((TicketState.OPEN,), {"work_note": None}, {}, Action.REVIEW, "work_note_uncertain"),
        ((TicketState.OPEN,), {}, {"work_note": 0.70}, Action.REVIEW, "work_note_uncertain"),
        ((TicketState.OPEN,), {}, {"duplicate_of": 0.70}, Action.REVIEW, "duplicate_uncertain"),
        (
            (TicketState.OPEN,),
            {"is_actionable": False, "is_noise": True},
            {},
            Action.REVIEW,
            "duplicate_uncertain",
        ),
    ],
)
def test_duplicate_must_be_verified_and_safe(
    alert: CanonicalItem,
    valid_result: TriageResult,
    states: tuple[TicketState, ...],
    changes: dict[str, object],
    confidence: dict[str, float],
    action: Action,
    reason: str,
) -> None:
    result = valid_result.model_copy(
        update={
            "duplicate_of": "INC123",
            "work_note": "Another example job failure",
            "confidence": valid_result.confidence.model_copy(update=confidence),
        }
        | changes
    )
    candidates = [
        Candidate(ticket="INC123", state=state, score=12.0, subject="Load failed", body_text="")
        for state in states
    ]
    decision = decide(alert, NO_RULES, result, candidates, Thresholds())
    assert decision.policy_action is action
    assert decision.reason == reason
    assert decision.related_ticket == (
        "INC123" if action in (Action.CREATE, Action.WORK_NOTE) else None
    )


@pytest.mark.parametrize(
    ("recorded", "current", "approved"), list(product(RunMode, RunMode, [False, True]))
)
def test_p1_routing_with_approval_and_mode_changes(
    recorded: RunMode, current: RunMode, approved: bool
) -> None:
    p1 = PolicyDecision(policy_action=Action.CREATE, requires_review=True, reason="p1")
    plan = route(p1, recorded, current, approved=approved)
    if RunMode.SHADOW in (recorded, current):
        assert plan == RoutingPlan()
    else:
        assert plan.send_review_email is not approved
        if (recorded is RunMode.LIVE and current is RunMode.LIVE) or approved:
            assert plan.servicenow_action is Action.CREATE
        else:
            assert plan.servicenow_action is None


@pytest.mark.parametrize(
    ("action", "mode", "email", "write"),
    [
        (Action.SUPPRESS, RunMode.ASSISTED, False, None),
        (Action.SUPPRESS, RunMode.LIVE, False, None),
        (Action.REVIEW, RunMode.LIVE, True, None),
        (Action.CREATE, RunMode.ASSISTED, True, None),
        (Action.WORK_NOTE, RunMode.LIVE, False, Action.WORK_NOTE),
    ],
)
def test_regular_routing(action: Action, mode: RunMode, email: bool, write: Action | None) -> None:
    decision = PolicyDecision(policy_action=action, requires_review=False, reason="test")
    assert route(decision, mode, mode) == RoutingPlan(email, write)
