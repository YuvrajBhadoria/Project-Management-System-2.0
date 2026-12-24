"""Unit tests for report worker fencing and duplicate claims.

The data layer is mocked. Real transactional fencing is an integration test.
"""

from unittest.mock import Mock
from uuid import uuid4

import pytest

from src.jobs import tasks


@pytest.fixture
def report_context(monkeypatch):
    report_id, project_id = str(uuid4()), uuid4()
    attempt = 2
    generated = {"total_tasks": 3, "completed_tasks": 1}
    report = {
        "id": report_id, "project_id": project_id,
        "status": "processing", "attempts": attempt,
        "result": None, "requested_by": uuid4(),
    }
    complete_row = dict(report, status="completed", result=generated)
    claim = Mock(return_value=report)
    generate = Mock(return_value=generated)
    complete = Mock(return_value=complete_row)
    fail = Mock(return_value=dict(report, status="failed"))
    lookup = Mock(return_value=complete_row)
    monkeypatch.setattr(tasks.reportData, "claimReport", claim)
    monkeypatch.setattr(tasks.reportData, "getProjectReport", generate)
    monkeypatch.setattr(tasks.reportData, "completeReport", complete)
    monkeypatch.setattr(tasks.reportData, "failReport", fail)
    monkeypatch.setattr(tasks.reportData, "getReportById", lookup)
    return report_id, project_id, attempt, generated, claim, generate, complete, fail, lookup


def test_claimed_report_uses_its_fencing_attempt(report_context):
    report_id, project_id, attempt, generated, claim, generate, complete, fail, _ = report_context

    tasks.generate_project_report.run(report_id)

    claim.assert_called_once()
    generate.assert_called_once()
    assert str(generate.call_args.args[0]) == str(project_id)
    complete.assert_called_once()
    # Accept either positional or keyword names used by the worker.
    args = complete.call_args.args
    kwargs = complete.call_args.kwargs
    observed_id = args[0] if args else kwargs["report_id"]
    observed_attempt = args[1] if len(args) > 1 else kwargs["attempt"]
    observed_result = args[2] if len(args) > 2 else kwargs["result"]
    assert str(observed_id) == str(report_id)
    assert observed_attempt == attempt
    assert observed_result == generated
    fail.assert_not_called()


def test_duplicate_claim_does_not_repeat_report_generation(report_context):
    report_id, _, _, _, claim, generate, complete, fail, _ = report_context
    claim.return_value = None
    # A duplicate may return the saved result or deliberately skip.
    tasks.generate_project_report.run(report_id)
    claim.assert_called_once()
    generate.assert_not_called()
    complete.assert_not_called()
    fail.assert_not_called()
