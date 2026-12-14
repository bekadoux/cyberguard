"""Deterministic stage 1 rules from docs/prescriptive-measures.md, version 1.0."""

import math

from ..schemas import (
    DisclosureMeasure,
    DisclosurePriority,
    MeasureCost,
    MeasureType,
    ScoredDisclosure,
    Triage,
)
from .explanation import explain

CATALOG: dict[str, tuple[MeasureType, str, MeasureCost, str]] = {
    'M01': (
        'containment',
        'Reset passwords and end all sessions of the affected account',
        'low',
        'minutes',
    ),
    'M02': (
        'containment',
        'Revoke shared links, remove published data, ask the recipient to delete it',
        'low',
        'minutes–hours',
    ),
    'M03': (
        'containment',
        'Disconnect the affected device from the network (do not switch it off)',
        'medium',
        'minutes',
    ),
    'M04': ('containment', 'Remotely lock or wipe the lost device', 'low', 'minutes'),
    'M05': ('containment', 'Block the sender and the link domain', 'low', 'minutes'),
    'M06': (
        'investigation',
        'Preserve evidence: logs, emails, file names, timestamps',
        'low',
        'minutes',
    ),
    'M07': (
        'investigation',
        'Determine scope: what data, how much, who received it, personal data or not; record when the suspicion arose',
        'low',
        'hours',
    ),
    'M08': ('notification', 'Notify the admin / security manager', 'low', 'minutes'),
    'M09': (
        'escalation',
        'Engage the external security provider (forensics)',
        'high',
        'hours',
    ),
}
PRIORITIES: dict[int, tuple[DisclosurePriority, ...]] = {
    1: ('P4', 'P3', 'P3', 'P2'),
    2: ('P3', 'P2', 'P2', 'P1'),
    3: ('P2', 'P1', 'P1', 'P1'),
}
RESPONSE: dict[DisclosurePriority, tuple[str, MeasureCost]] = {
    'P1': ('within 1 hour', 'high'),
    'P2': ('within 4 hours (same working day)', 'medium'),
    'P3': ('within 1 working day', 'low'),
    'P4': ('queue order', 'low'),
}
COST = {'low': 0, 'medium': 1, 'high': 2}


def stage_one(
    score: float,
    threshold: float,
    high_threshold: float,
    model_version: str,
    triage: Triage,
    signals: dict[str, bool],
) -> ScoredDisclosure:
    if not (0 <= score <= 1 and 0 < threshold < high_threshold <= 1):
        raise ValueError('invalid score/thresholds')
    label = 'likely' if score >= threshold else 'possible'
    risk = 3 if score >= high_threshold else 2 if label == 'likely' else 1
    encrypted = signals.get('files_encrypted', False)
    if encrypted or signals.get('unauthorized_access', False):
        risk = min(3, risk + 1)
    # Provisional conservative mapping, explicitly documented for domain review.
    impact = 2 if triage.potential_impact is None else math.ceil(triage.potential_impact)
    priority = PRIORITIES[risk][impact]
    target, ceiling = RESPONSE[priority]
    measures: list[DisclosureMeasure] = []

    def add(mid: str, reason: str):
        kind, title, cost, time = CATALOG[mid]
        if COST[cost] <= COST[ceiling]:
            measures.append(
                DisclosureMeasure(
                    id=mid, type=kind, title=title, cost=cost, time=time, reason=reason
                )
            )

    category = triage.suggested_category
    credentials = signals.get('credentials_entered', False)
    add('M06', 'Every scored report: preserve evidence')
    add('M07', 'Every scored report: establish scope and timeline')
    if credentials or category == 'account_compromise':
        add('M01', 'Credentials entered or suggested account compromise')
    if category == 'phishing' or signals.get('clicked_link', False):
        add('M05', 'Suggested phishing or reported link click')
    if category == 'data_exposure':
        add('M02', 'Suggested data exposure')
    if category == 'lost_device':
        add('M04', 'Suggested lost device')
    if category == 'malware' or encrypted:
        add('M03', 'Suggested malware or reported file encryption')
    if priority in ('P1', 'P2'):
        add('M08', 'Priority P1 or P2')
    if priority == 'P1' and (encrypted or impact == 3):
        add('M09', 'P1 with reported file encryption or impact 3')
    return ScoredDisclosure(
        label=label,
        model_version=model_version,
        score=score,
        credentials_entered=credentials,
        risk_level=('R1', 'R2', 'R3')[risk - 1],
        priority=priority,
        cost_ceiling=ceiling,
        response_target=target,
        measures=measures,
        explanation=explain(measures),
    )
