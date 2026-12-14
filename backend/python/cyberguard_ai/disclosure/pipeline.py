"""Opt-in advisory module. Existing triage remains available on disclosure failure."""
import asyncio
import logging

import httpx

from ..config import Settings
from ..schemas import IncidentContext, SkippedDisclosure, Triage
from .classifier import Classifier
from .prescriptive import stage_one
from .screening import screen

log = logging.getLogger(__name__)


async def assess(ctx: IncidentContext, triage: Triage, cfg: Settings, http: httpx.AsyncClient):
    if not cfg.disclosure_enabled:
        return None
    try:
        screening = await screen(ctx, cfg, http)
        reason = screening.reason(cfg.disclosure_gate_threshold)
        if reason:
            return SkippedDisclosure(label='not_scored', reason=reason)
        model = await asyncio.to_thread(Classifier.load, cfg.disclosure_model_path)
        score = await asyncio.to_thread(model.score, ctx.description)
        if score is None:
            return SkippedDisclosure(label='not_scored', reason='insufficient_information')
        signals = {k: triage.indicator_probabilities.get(k, 0) >= cfg.disclosure_signal_threshold
                   for k in ('clicked_link', 'credentials_entered')}
        signals.update({k: screening.scores[k] >= cfg.disclosure_signal_threshold
                        for k in ('files_encrypted', 'unauthorized_access')})
        return stage_one(score, model.threshold, model.high_threshold, model.version, triage, signals)
    except (OSError, ValueError, TypeError, KeyError, OverflowError, httpx.HTTPError):
        log.warning('Disclosure assessment unavailable')
        return SkippedDisclosure(label='not_scored', reason='model_unavailable')
