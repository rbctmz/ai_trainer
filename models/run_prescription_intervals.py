"""Pure Intervals workout text for the flat run v1 grammar."""

import re

from models.run_prescription import RunPrescriptionDocument

# Intervals can interpret directives even inside the text prompt of a step.
_STEP_DIRECTIVE = re.compile(r"\b(?:press lap|ramp|freeride)\b", re.IGNORECASE)


class RunLabelNotSerializable(ValueError):
    """The cue cannot be kept verbatim without risking workout syntax."""


def _cue(label: str) -> str:
    # Only words separated by single spaces. No provider quoting or normalization.
    if not all(word.isalpha() for word in label.split(" ")):
        raise RunLabelNotSerializable("run_label_not_serializable")
    return label


def _pace(seconds: int) -> str:
    minutes, remainder = divmod(seconds, 60)
    return f"{minutes}:{remainder:02d}"


def serialize_intervals(document: RunPrescriptionDocument) -> dict[str, str]:
    lines = [_cue(document.title)]
    for step in document.steps:
        if _STEP_DIRECTIVE.search(step.name):
            raise RunLabelNotSerializable("run_label_not_serializable")
        suffix = {"time": "s", "distance": "mtr"}[step.stop.kind]
        pace = f"{_pace(step.target.fast)}-{_pace(step.target.slow)}/km Pace"
        lines.append(f"- {_cue(step.name)} {step.stop.value}{suffix} {pace}")
    return {
        "format": "intervals_workout_text_v1",
        "type": "Run",
        "description": "\n".join(lines),
        "fingerprint": document.fingerprint(),
    }
