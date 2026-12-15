"""Lightweight local research client; never converts historical predictions into risk."""
import logging
import math

import httpx

from ..config import Settings, local_research_url, valid_research_token
from ..schemas import ExperimentalDisclosure

log = logging.getLogger(__name__)


def valid_prediction(value: object) -> bool:
    if not isinstance(value, dict):
        return False
    if (value.get('research_only') is not True or value.get('production_eligible') is not False
            or type(value.get('verified_intake_pairs')) is not int or value['verified_intake_pairs'] != 0
            or value.get('model') != 'answerdotai/ModernBERT-large'
            or value.get('revision') != '45bb4654a4d5aaff24dd11d4781fa46d39bf8c13'):
        return False
    fmt, rank, seed = value.get('format'), value.get('rank'), value.get('seed')
    if type(rank) is not int or type(seed) is not int:
        return False
    if not ((fmt == 'cyberguard-research-deep-plus-v1' and rank == 0 and seed in range(42,47))
            or (fmt == 'cyberguard-research-qv-v1' and rank in (0,16) and seed in range(42,45))):
        return False
    score, threshold = value.get('yes_score'), value.get('historical_validation_threshold')
    if type(score) not in (int,float) or type(threshold) not in (int,float):
        return False
    if not (0 <= score <= 1 and 0 < threshold < 1 and math.isfinite(score) and math.isfinite(threshold)):
        return False
    return value.get('experimental_label') == ('Yes' if score >= threshold else 'Potentially')


async def shadow_predict(text: str, cfg: Settings, http: httpx.AsyncClient) -> bool:
    try:
        response = await http.post(cfg.disclosure_research_url + '/predict', json={'text': text},
                                   headers={'Authorization': 'Bearer ' + cfg.disclosure_research_token} if cfg.disclosure_research_token else None,
                                   timeout=min(cfg.request_timeout, 20.0), follow_redirects=False)
        response.raise_for_status()
        if not valid_prediction(response.json()):
            raise ValueError('Invalid historical prediction')
    except (httpx.HTTPError, ValueError, TypeError, OverflowError):
        log.warning('Disclosure research shadow unavailable')
        return False
    # Do not log descriptions, identifiers, labels or scores of incidents.
    log.info('Disclosure research shadow prediction completed')
    return True


async def active_predict(text: str, cfg: Settings, http: httpx.AsyncClient) -> ExperimentalDisclosure | None:
    """Use exactly the configured model; no silent legacy fallback or fabricated risk."""
    try:
        if (cfg.mode != 'models' or cfg.require_tls or not cfg.disclosure_research_url
                or not local_research_url(cfg.disclosure_research_url)
                or not valid_research_token(cfg.disclosure_research_token)):
            raise ValueError('Research mode not configured')
        response = await http.post(
            cfg.disclosure_research_url + '/predict', json={'text': text},
            headers={'Authorization': 'Bearer ' + cfg.disclosure_research_token},
            # CPU inference may take longer; retain the configured request bound.
            timeout=cfg.request_timeout, follow_redirects=False,
        )
        response.raise_for_status()
        value = response.json()
        if not valid_prediction(value):
            raise ValueError('Invalid historical prediction')
        expected = {'deep-plus': ('cyberguard-research-deep-plus-v1', 0),
                    'lora': ('cyberguard-research-qv-v1', 16)}[cfg.disclosure_research_variant]
        if (value['format'], value['rank']) != expected or value['seed'] != cfg.disclosure_research_seed:
            raise ValueError('Unexpected research model')
        keys = ('research_only', 'production_eligible', 'verified_intake_pairs', 'model',
                'revision', 'format', 'seed', 'rank', 'weights_sha256', 'yes_score',
                'historical_validation_threshold', 'experimental_label')
        return ExperimentalDisclosure(**{k: value[k] for k in keys})
    except (httpx.HTTPError, ValueError, TypeError, KeyError, OverflowError):
        log.warning('Active disclosure research unavailable')
        return None
