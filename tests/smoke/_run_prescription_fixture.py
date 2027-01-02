"""Synthetic #947 acceptance document. No athlete or profile required."""

ID = "94700000-0000-4000-8000-000000000001"
MAX = 9007199254740991


def document(estimate=None):
    steps = []
    for i, (name, kind, repeat, value) in enumerate(
        [
            ("Warmup", "warmup", None, 600),
            ("Rep A", "work", 1, 1000),
            ("Recovery A", "recovery", 1, 120),
            ("Rep B", "work", 2, 1000),
            ("Recovery B", "recovery", 2, 120),
            ("Rep C", "work", 3, 1000),
            ("Cooldown", "cooldown", None, 300),
        ],
        1,
    ):
        work = kind == "work"
        steps.append(
            {
                "id": f"94700000-0000-4000-8000-00000000010{i}",
                "name": name,
                "segment_kind": kind,
                "repeat_index": repeat,
                "stop": {
                    "kind": "distance" if work else "time",
                    "value": value,
                    "unit": "m" if work else "s",
                },
                "target": {
                    "type": "pace",
                    "fast": 285 if work else 360,
                    "slow": 315 if work else 420,
                    "unit": "seconds_per_km",
                },
                "estimated_duration": (
                    {"seconds": estimate, "source": "provided"}
                    if work and estimate is not None
                    else None
                ),
            }
        )
    return {"schema_version": 1, "id": ID, "title": "Synthetic run", "sport": "run", "steps": steps}
