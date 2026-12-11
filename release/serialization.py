"""JSON serialization helpers for Phase 10 release gate decisions."""

import json
from pathlib import Path
from typing import Optional, Union

from release.config import default_release_path
from release.models import ReleaseDecision


def release_decision_to_json(decision: ReleaseDecision, *, indent: int = 2) -> str:
    """Serialize a :class:`ReleaseDecision` to strict JSON (``allow_nan=False``)."""
    if not isinstance(decision, ReleaseDecision):
        raise TypeError(f"decision must be a ReleaseDecision, got {type(decision).__name__}")
    return json.dumps(decision.to_dict(), indent=indent, allow_nan=False) + "\n"


def save_release_json(
    decision: ReleaseDecision,
    path: Optional[Union[str, Path]] = None,
    *,
    releases_dir: Optional[Union[str, Path]] = None,
    overwrite: bool = False,
) -> Path:
    """Persist a :class:`ReleaseDecision` under ``data/releases/`` (or ``path``)."""
    if not isinstance(overwrite, bool):
        raise TypeError(f"overwrite must be a bool, got {type(overwrite).__name__}")
    if not isinstance(decision, ReleaseDecision):
        raise TypeError(f"decision must be a ReleaseDecision, got {type(decision).__name__}")

    if path is not None:
        if not isinstance(path, (str, Path)):
            raise TypeError(f"path must be a str or Path, got {type(path).__name__}")
        target = Path(path)
    else:
        target = default_release_path("release_decision", releases_dir=releases_dir)

    if target.exists() and not overwrite:
        raise FileExistsError(
            f"Release decision file already exists: {target}. Pass overwrite=True to replace it."
        )

    serialized = release_decision_to_json(decision)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(serialized, encoding="utf-8")
    return target
