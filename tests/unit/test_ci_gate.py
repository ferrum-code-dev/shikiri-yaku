from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Final, cast

import pytest
import yaml

from shikiri_yaku.adapters.commands import ProcessCommandRunner

ROOT: Final = Path(__file__).resolve().parents[2]
SCRIPT: Final = ROOT / ".github" / "scripts" / "ci-gate.sh"
CI: Final = ROOT / ".github" / "workflows" / "ci.yml"
TOLERATED: Final = "macos-15"


def _job(name: str, conclusion: str, *, runner: bool = True) -> dict[str, object]:
    return {
        "name": name,
        "conclusion": conclusion,
        "runner_id": 7 if runner else 0,
        "runner_name": "GitHub Actions 7" if runner else "",
        "steps": [{"name": "Set up job"}] if runner else [],
    }


@pytest.mark.parametrize(
    ("jobs", "passes"),
    [
        ([_job("ubuntu-24.04", "success"), _job(TOLERATED, "skipped", runner=False)], True),
        (
            [
                _job("ubuntu-24.04", "success"),
                _job(TOLERATED, "cancelled", runner=False),
                _job("gate", ""),
            ],
            True,
        ),
        ([_job(TOLERATED, "cancelled")], False),
        ([_job(TOLERATED, "failure")], False),
        ([_job("ubuntu-24.04", "cancelled", runner=False)], False),
        ([], False),
    ],
)
def test_the_gate_forgives_only_a_macos_job_that_never_got_a_runner(
    jobs: list[dict[str, object]], *, passes: bool
) -> None:
    result = asyncio.run(
        ProcessCommandRunner().run(
            ["bash", str(SCRIPT)],
            timeout_s=30,
            env={"GATE_JOB": "gate", "RUNNERLESS_TOLERATED": TOLERATED},
            stdin="".join(json.dumps(job) for job in jobs),
        )
    )

    assert (result.returncode == 0) is passes


def test_the_gate_waits_for_every_other_job() -> None:
    document = cast("dict[str, object]", yaml.safe_load(CI.read_text(encoding="utf-8")))
    jobs = cast("dict[str, dict[str, object]]", document["jobs"])

    assert set(cast("list[str]", jobs["gate"]["needs"])) == set(jobs) - {"gate"}
    assert jobs["check-macos"]["name"] == TOLERATED
