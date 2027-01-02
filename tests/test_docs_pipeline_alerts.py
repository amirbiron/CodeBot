"""כשל בצינור התיעוד של ``main`` מגיע לטלגרם — ``documentation.yml``, לפי מה שהתנאים עושים ולא לפי הטקסט שלהם.

28.11.2026: הג'וב שפורס את האתר נכשל אחרי מיזוג ל-``main``. האינדקס של החיפוש בתיעוד נשאר על קומיט ישן כמה שעות,
ולא הגיעה שום התראה. ל-``check-docs-index``, השומר של האינדקס, היה ``if`` בלי פונקציית מצב, ולכן GitHub הוסיף
``success()`` בעצמו והשומר דולג כשהפריסה נכשלה; ובג'וב של הפריסה אין צעד שמתריע. אותו חור היה בכשל של הבנייה:
היא מדלגת על הפריסה ועל השומר, ו-``notify-failure`` פתח רק אישו.

הטסטים מריצים את הצינור דרך ``_workflow_conditions``: כל ``if`` של ג'וב ושל צעד מוערך, וכל צעד שרץ מסתיים בהצלחה
או בכשל שהטסט בחר. ``deploy-docs`` הוא קופסה שחורה שמצליחה או נכשלת.
``test_every_single_failure_on_main_sends_one_alert`` מכשיל כל צעד שרץ בצינור של ``main``, אחד בכל פעם, ולכן צעד
חדש נכנס לבדיקה בלי שמישהו יוסיף אותו.

**מה לא נבדק כאן, ולמה.** ההתראה נשלחת דרך פעולה שבריפו (``.github/actions/telegram-message``), ולכן ג'וב
מתריע שה-checkout שלו נכשל לא יכול להתריע — ה-checkout של השומר ושל ``notify-failure`` לא מוכשל במטריצה. זה כשל
של התשתית של GitHub, והריצה מסומנת באדום גם בלי ההתראה. וכשל בשליחה עצמה (סוד חסר, Bot API שלא עונה) נשאר
אזהרה בריצה: הצעדים רצים עם ``continue-on-error``, ואין דרך להתריע על כך שההתראה לא נשלחה.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# ‏``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _workflow_conditions import Run, job_runs, needs_of, run_steps, step_key, value_of  # noqa: E402

WORKFLOW = ROOT / ".github" / "workflows" / "documentation.yml"
TELEGRAM = "./.github/actions/telegram-message"
CHECKOUT = "📥 Checkout code"
GUARD = "check-docs-index"
DEPLOY_ALERT = "📨 Alert Telegram that the docs deployment failed"
BUILD_ALERT = "📨 Alert Telegram that the docs build failed"
SIZE_ALERT = "📨 Alert Telegram that the export size check failed"

#: הסדר שבו הג'ובים של הצינור רצים. ``linkcheck-nightly`` רץ רק ב-``schedule`` ואינו חלק מהפרסום של האתר.
PIPELINE = ("build-docs", "deploy-docs", GUARD, "notify-failure")

#: צעד שכשל בו אינו כשל של הצינור: ``continue-on-error``, וה-``run`` מסתיים ב-``|| true``. הוא מדווח, ולא חוסם.
SILENT_BY_DESIGN = {("build-docs", "🔍 Check documentation style")}

MAIN_PUSH = {"event_name": "push", "ref": "refs/heads/main", "repository": "amirbiron/CodeBot"}
PULL_REQUEST = {
    "event_name": "pull_request",
    "ref": "refs/pull/1/merge",
    "repository": "amirbiron/CodeBot",
    "event": {"pull_request": {"draft": False, "head": {"repo": {"full_name": "amirbiron/CodeBot"}}}},
}


def _jobs() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]


@dataclass
class Pipeline:
    results: dict[str, str] = field(default_factory=dict)
    ran: dict[str, list[str]] = field(default_factory=dict)
    alerts: list[tuple[str, str]] = field(default_factory=list)


def _run_pipeline(github: dict, failing: tuple[str, str | None] | None = None, jobs: dict | None = None) -> Pipeline:
    """``failing`` הוא ``(job, step_key)`` של צעד שנכשל, או ``("deploy-docs", None)`` לפריסה שנכשלה."""
    jobs = jobs or _jobs()
    pipeline, outputs = Pipeline(), {}
    for job_id in PIPELINE:
        job = jobs[job_id]
        if not job_runs(jobs, job_id, Run(results=dict(pipeline.results), outputs=outputs, github=github)):
            pipeline.results[job_id], outputs[job_id] = "skipped", {}
            continue
        if job_id == "deploy-docs":
            pipeline.results[job_id] = "failure" if failing == ("deploy-docs", None) else "success"
            outputs[job_id] = {}
            continue
        needs = {need: {"result": pipeline.results[need], "outputs": outputs[need]} for need in needs_of(job)}
        contexts = {"github": github, "needs": needs}
        failed = {failing[1]: "failure"} if failing is not None and failing[0] == job_id else {}
        steps = run_steps(job, contexts, failed)
        pipeline.results[job_id] = steps.job_status
        pipeline.ran[job_id] = [step_key(step) for step in steps.ran]
        pipeline.alerts += [(job_id, step["name"]) for step in steps.ran if step.get("uses") == TELEGRAM]
        outputs[job_id] = {
            name: value_of(expression, {**contexts, "steps": steps.steps})
            for name, expression in (job.get("outputs") or {}).items()
        }
    return pipeline


# ---------------------------------------------------------------------------
# הצינור כולו
# ---------------------------------------------------------------------------


def test_every_single_failure_on_main_sends_one_alert():
    """כל צעד שרץ ב-push ל-``main`` נכשל, אחד בכל פעם, וגם הפריסה. כל כשל שולח התראה אחת בדיוק: לא אפס, ולא שתיים."""
    happy = _run_pipeline(MAIN_PUSH)
    expected_results = dict.fromkeys(("build-docs", "deploy-docs", GUARD), "success")
    assert happy.results == expected_results | {"notify-failure": "skipped"}
    assert happy.alerts == []

    cases = [(job, key) for job in ("build-docs", GUARD) for key in happy.ran[job] if (job, key) != (GUARD, CHECKOUT)]
    cases.append(("deploy-docs", None))
    assert ("build-docs", "sphinx_main") in cases and (GUARD, "check") in cases

    wrong = {}
    for case in cases:
        alerts = _run_pipeline(MAIN_PUSH, failing=case).alerts
        expected = 0 if case in SILENT_BY_DESIGN else 1
        if len(alerts) != expected:
            wrong[case] = alerts
    assert not wrong, f"כשלים שלא שלחו התראה אחת בדיוק: {wrong}"


@pytest.mark.parametrize(
    "failing, alert",
    [
        (("build-docs", "sphinx_main"), ("notify-failure", BUILD_ALERT)),
        (("build-docs", "export_sections"), ("build-docs", "📨 Alert Telegram about a failed sections export")),
        (("build-docs", "export_size"), ("build-docs", SIZE_ALERT)),
        (("deploy-docs", None), (GUARD, DEPLOY_ALERT)),
        ((GUARD, "check"), (GUARD, "📨 Alert Telegram that the docs index did not catch up")),
    ],
    ids=["build failed", "export failed", "export size check failed", "deploy failed", "index did not catch up"],
)
def test_each_kind_of_failure_is_reported_by_its_own_alert(failing, alert):
    assert _run_pipeline(MAIN_PUSH, failing=failing).alerts == [alert]


def test_an_export_that_is_too_large_stops_a_pull_request_but_not_the_site():
    """ב-PR הבנייה נכשלת, לפני המיזוג. ב-``main`` האתר עצמו תקין ונפרס, והשומר לא רץ: הוא היה מחכה לאינדקס שלא יכול
    להתעדכן, ושולח שוב את אותו קובץ."""
    failing = ("build-docs", "export_size")
    pull_request = _run_pipeline(PULL_REQUEST, failing=failing)
    assert pull_request.results["build-docs"] == "failure"
    assert "💾 Upload documentation artifacts" in pull_request.ran["build-docs"], "האתר שנבנה עולה גם כשה-PR נכשל כאן"

    main = _run_pipeline(MAIN_PUSH, failing=failing)
    assert main.results == {"build-docs": "success", "deploy-docs": "success", GUARD: "skipped", "notify-failure": "skipped"}


@pytest.mark.parametrize("message, shown", [("הקובץ גדול מדי ב-7 בתים", "הקובץ גדול מדי ב-7 בתים"), ("", "הבדיקה נעצרה")])
def test_the_size_alert_says_too_large_only_when_the_check_said_so(message, shown):
    """הצעד יכול להיכשל גם בלי תשובה (שגיאה בסקריפט). הפתיח של ההתראה לא טוען שהקובץ גדול, והפירוט בא מהסקריפט."""
    alert = next(step for step in _jobs()["build-docs"]["steps"] if step.get("name") == SIZE_ALERT)
    headline, detail, _link = alert["with"]["text"].strip().splitlines()

    assert "גדול" not in headline
    contexts = {"steps": {"export_size": {"outcome": "failure", "outputs": {"message": message}}}}
    assert str(value_of(detail, contexts)).startswith(shown)


@pytest.mark.parametrize(
    "failing", [None, ("build-docs", "sphinx_pr"), ("build-docs", "export_sections"), ("build-docs", "export_size")]
)
def test_a_pull_request_never_alerts_and_never_waits_for_the_index(failing):
    """ב-PR האתר לא נפרס: הכשל מוצג ב-PR עצמו, והשומר לא רץ — אין קומיט שנפרס לחכות לו."""
    pipeline = _run_pipeline(PULL_REQUEST, failing=failing)

    assert pipeline.results["deploy-docs"] == "skipped"
    assert pipeline.results[GUARD] == "skipped"
    assert pipeline.alerts == []


# ---------------------------------------------------------------------------
# השומר של האינדקס: מתי הג'וב רץ
# ---------------------------------------------------------------------------

# (build-docs, sections_export, deploy-docs, הריצה בוטלה, השומר רץ)
GUARD_SCENARIOS = {
    "deployed with an export": ("success", "success", "success", False, True),
    "deployed without an export": ("success", "failure", "success", False, False),
    "deploy failed": ("success", "success", "failure", False, True),
    "deploy failed after a failed export": ("success", "failure", "failure", False, True),
    "deploy skipped on purpose (pull request, another branch)": ("success", "success", "skipped", False, False),
    "build failed": ("failure", "skipped", "skipped", False, False),
    "run cancelled after the deploy failed": ("success", "success", "failure", True, False),
    "run cancelled during the deploy": ("success", "success", "cancelled", True, False),
}


def _guard_runs(jobs: dict, build: str, export: str, deploy: str, cancelled: bool) -> bool:
    run = Run(
        results={"build-docs": build, "deploy-docs": deploy},
        outputs={"build-docs": {"sections_export": export}, "deploy-docs": {}},
        cancelled=cancelled,
    )
    return job_runs(jobs, GUARD, run)


@pytest.mark.parametrize("scenario", GUARD_SCENARIOS)
def test_when_the_guard_runs(scenario):
    build, export, deploy, cancelled, runs = GUARD_SCENARIOS[scenario]
    assert _guard_runs(_jobs(), build, export, deploy, cancelled) is runs


#: ה-``if`` של השומר עד 29.11.2026: בלי פונקציית מצב, ולכן עם ``success()`` שמדלג עליו כשהפריסה נכשלה.
OLD_GUARD_IF = "${{ needs.build-docs.outputs.sections_export == 'success' }}"
#: ‏``!cancelled()`` לבדו: מבטל את ה-``success()``, ולכן השומר רץ גם כשהפריסה מדולגת — בכל PR.
NOT_CANCELLED_ONLY_IF = "${{ !cancelled() && needs.build-docs.outputs.sections_export == 'success' }}"


@pytest.mark.parametrize(
    "condition, breaks",
    [
        (OLD_GUARD_IF, "deploy failed"),
        (NOT_CANCELLED_ONLY_IF, "deploy skipped on purpose (pull request, another branch)"),
    ],
    ids=["the old condition", "!cancelled() alone"],
)
def test_the_scenarios_reject_the_conditions_that_were_wrong(condition, breaks):
    """ריצת בקרה: שני התנאים השגויים נכשלים בתרחיש שהם שוברים, ולכן התרחישים מסוגלים לתפוס אותם."""
    jobs = _jobs()
    jobs[GUARD] = {**jobs[GUARD], "if": condition}
    build, export, deploy, cancelled, runs = GUARD_SCENARIOS[breaks]

    assert _guard_runs(jobs, build, export, deploy, cancelled) is not runs


# ---------------------------------------------------------------------------
# השומר: מה רץ בתוכו
# ---------------------------------------------------------------------------


def _guard_steps(deploy: str, outcomes: dict | None = None) -> list[str]:
    needs = {"build-docs": {"result": "success", "outputs": {"sections_export": "success"}},
             "deploy-docs": {"result": deploy, "outputs": {}}}
    return [step_key(step) for step in run_steps(_jobs()[GUARD], {"needs": needs}, outcomes).ran]


def test_a_failed_deployment_alerts_at_once_and_does_not_wait_for_the_index():
    assert _guard_steps("failure") == [CHECKOUT, DEPLOY_ALERT]


def test_a_successful_deployment_runs_the_check_and_not_the_deployment_alert():
    assert _guard_steps("success") == [CHECKOUT, "🐍 Setup Python ${{ env.PYTHON_VERSION }}", "check"]


def test_the_deployment_alert_names_the_commit_and_the_run_to_re_run():
    (step,) = [step for step in _jobs()[GUARD]["steps"] if step["name"] == DEPLOY_ALERT]

    assert step["uses"] == TELEGRAM and step.get("continue-on-error") is True
    assert "${{ github.sha }}" in step["with"]["text"]
    assert "/actions/runs/${{ github.run_id }}" in step["with"]["text"]


# ---------------------------------------------------------------------------
# notify-failure: כשל בבנייה
# ---------------------------------------------------------------------------


def _notify_runs(build: str, ref: str) -> bool:
    return job_runs(_jobs(), "notify-failure", Run(results={"build-docs": build}, github={"ref": ref}))


def test_a_failed_build_is_reported_only_on_main():
    assert _notify_runs("failure", "refs/heads/main") is True
    assert _notify_runs("failure", "refs/pull/1/merge") is False
    assert _notify_runs("success", "refs/heads/main") is False


def test_the_build_alert_goes_out_even_when_the_issue_cannot_be_opened():
    """ההתראה לפני האישו, ועם ``continue-on-error``: כשל בשליחה לא מדלג על האישו, וכשל באישו כבר לא מדלג עליה."""
    job = _jobs()["notify-failure"]
    keys = [step_key(step) for step in job["steps"]]
    issue = "📢 Create issue for documentation failure"

    assert keys.index(BUILD_ALERT) < keys.index(issue)
    assert [step_key(step) for step in run_steps(job, {"github": MAIN_PUSH}, {BUILD_ALERT: "failure"}).ran] == keys
