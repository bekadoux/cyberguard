"""Stage 1 rationales from the risk column of docs/prescriptive-measures.md."""

from ..schemas import DisclosureMeasure

RATIONALES = {
    'M01': 'Limits further use of potentially compromised credentials.',
    'M02': 'Limits further sharing of data with unintended recipients.',
    'M03': 'Isolating the device limits malware spread and further data transfer.',
    'M04': 'Reduces the chance of someone reading data on the lost device.',
    'M05': 'Helps protect other employees from the same message or link.',
    'M06': 'Preserves evidence needed to establish scope and root cause.',
    'M07': 'Clarifying scope and timing supports timely notification decisions.',
    'M08': 'Brings the security manager or admin into the response promptly.',
    'M09': 'Provides extra expertise if the internal team cannot respond in time.',
}


def explain(measures: list[DisclosureMeasure]) -> str:
    """Use only the selected IDs, in order, never report or model-generated text."""
    return '\n'.join(f'{m.id}: {RATIONALES[m.id]}' for m in measures)
