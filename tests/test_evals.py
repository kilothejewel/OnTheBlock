"""The eval harness (#106): replay is fast and offline, and a broken planner fails it."""

import time

import pytest

from evals import run as evals_run


def test_replay_passes_the_committed_baseline_quickly_and_offline(outbound_http):
    started = time.perf_counter()
    assert evals_run.main([]) == 0
    assert time.perf_counter() - started < 120
    assert outbound_http.requests == []  # no network: Google and the LLMs come from fixtures


def test_a_deliberately_broken_validator_fails_the_run(monkeypatch):
    from app.services import planner as planner_module
    from app.services.validate import Validated, run_checks

    async def no_repair(plan, brief, *, live=None, llm=None, max_swaps=None):
        return Validated(plan=plan, issues=run_checks(plan, brief))  # checks, but never fixes

    monkeypatch.setattr(planner_module, "validate", no_repair)
    assert evals_run.main([]) == 1


@pytest.fixture(autouse=True)
def keep_report(tmp_path, monkeypatch):
    monkeypatch.setattr(evals_run, "REPORT", tmp_path / "report.md")
