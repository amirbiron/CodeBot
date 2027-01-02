"""הערכה של תנאי ``if`` ב-GitHub Actions, כדי שטסט יבדוק מה תנאי עושה ולא רק איך הוא כתוב.

טסט שמשווה את הטקסט של ``if`` נועל ניסוח, אבל לא תופס תנאי שכתוב בלי שגיאה ומתנהג אחרת ממה שהתכוונו. כך נוצרו
שני חורים בשומר של אינדקס התיעוד ב-``documentation.yml``: בלי פונקציית מצב GitHub מוסיף ``success()`` בעצמו, ולכן
השומר דולג כשהפריסה נכשלה (28.11.2026); ו-``!cancelled()`` לבדו מבטל את התוספת, ואז השומר היה רץ גם ב-PR, שבו
הפריסה מדולגת.

**התת-שפה.** מחרוזות (``'...'``), ``true``/``false``/``null``, שמות עם נקודות (``needs.deploy-docs.result``),
``!``, ``==``, ``!=``, ``&&``, ``||``, סוגריים, ו-``success()``, ``failure()``, ``cancelled()``, ``always()``. כל
דבר אחר נכשל ב-``ValueError``, כדי שתנאי מחוץ לתת-השפה ייכשל בשמו ולא יוערך לא נכון בשקט. שם שאינו בהקשר שהטסט
נתן נכשל ב-``KeyError``: ב-GitHub הוא ``null``, ושגיאת הקלדה בשם של ג'וב הייתה הופכת תנאי לשקר תמיד בלי שאיש
ירגיש. ``&&`` ו-``||`` מקצרים ומחזירים את האופרנד שעצר אותם, ולכן שם שבצד שלא הוערך לא צריך להיות בהקשר.

**ההתנהגות של GitHub, לפי המקורות** (נקראו ב-29.11.2026):

- ``docs.github.com/en/actions/reference/workflows-and-actions/expressions``, "Status check functions": "A default
  status check of ``success()`` is applied unless you include one of these functions". על ``failure()``: "If you
  have a chain of dependent jobs, ``failure()`` returns ``true`` if any ancestor job fails". על ``cancelled()``:
  "Returns ``true`` if the workflow was canceled". ב-"Operators": "GitHub ignores case when comparing strings". ב-
  "Literals": ``false``, ``0``, ``-0``, ``""``, ``''`` ו-``null`` הם falsy בתנאי. העמוד לא אומר מה הקדימות בין
  האופרטורים ולא מה ``&&`` ו-``||`` מחזירים.
- הקדימות והקיצור — מהמפרש של GitHub ל-expressions ב-``actions/languageservices`` (קומיט ``4043eda1``):
  ``expressions/src/parser.ts`` (``!``, אחריו ``<``/``>``, אחריו ``==``/``!=``, אחריו ``&&``, ובסוף ``||``) ו-
  ``expressions/src/evaluator.ts`` (``visitLogical`` עוצר באופרנד הראשון שמכריע ומחזיר אותו).
- ``.../workflow-syntax``, ``jobs.<job_id>.needs``: "If a job fails or is skipped, all jobs that need it are skipped
  unless the jobs use a conditional expression that causes the job to continue". לכן ``success()`` של ג'וב הוא שכל
  ה-``needs`` שלו הצליחו.
- ``.../contexts``: ``needs.<job_id>.result`` הוא ``success``, ``failure``, ``cancelled`` או ``skipped``; ו-"When a
  ``continue-on-error`` step fails, the ``outcome`` is ``failure``, but the final ``conclusion`` is ``success``".
- ``continue-on-error`` של צעד יכול להיות ביטוי: הטבלה "Context availability" שב-``.../contexts`` (נקראה ב-2.1.2027)
  מונה אותו, עם ``github``, ``needs`` ו-``steps``.
- בצעד: ב-``actions/runner`` (קומיט ``4812b901``), ``src/Runner.Worker/Expressions/SuccessFunction.cs`` ו-
  ``FailureFunction.cs`` משווים את ``JobContext.Status`` של הג'וב הנוכחי, ו-``src/Runner.Worker/StepsRunner.cs``
  מאתחל אותו ל-``Succeeded`` ומעדכן אותו רק כשצעד נכשל. כלומר בצעד, ``failure()`` לא רואה כשל של ג'וב קודם.

ה-``if`` של ג'וב מוערך בשרת של GitHub, שהקוד שלו סגור, ולכן החלק הזה של המודל נשען על התיעוד בלבד. ההתנהגות בזמן
ביטול באמצע ריצה מתועדת רק ל-``always()`` ול-``cancelled()``; כאן ``success()`` של ג'וב הוא שקר בריצה שבוטלה, וזה
כל מה שהמודל מניח עליה.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator, Mapping

STATUS_FUNCTIONS = frozenset({"success", "failure", "cancelled", "always"})

_TOKEN = re.compile(
    r"""\s*(?:
        (?P<string>'(?:[^']|'')*')
      | (?P<op>&&|\|\||==|!=|!|\(|\))
      | (?P<name>[A-Za-z_][A-Za-z0-9_-]*(?:\.[A-Za-z_][A-Za-z0-9_-]*)*)
    )""",
    re.VERBOSE,
)
_WRAPPED = re.compile(r"\s*\$\{\{(?P<body>.*)\}\}\s*", re.DOTALL)
_LITERALS = {"true": True, "false": False, "null": None}


def _tokens(text: str) -> list[tuple[str, str]]:
    tokens, position = [], 0
    while text[position:].strip():
        match = _TOKEN.match(text, position)
        if match is None:
            raise ValueError(f"מחוץ לתת-השפה של המודל: {text[position:]!r}")
        tokens.append((match.lastgroup, match.group(match.lastgroup)))
        position = match.end()
    return tokens


class _Parser:
    """הקדימות של ``expressions/src/parser.ts`` (ראו בראש המודול), בלי ``<``/``>`` שה-workflows לא משתמשים בהם."""

    def __init__(self, tokens: list[tuple[str, str]]):
        self.tokens, self.index = tokens, 0

    def _peek(self) -> tuple[str | None, str | None]:
        return self.tokens[self.index] if self.index < len(self.tokens) else (None, None)

    def _take(self) -> tuple[str | None, str | None]:
        token = self._peek()
        self.index += 1
        return token

    def _expect(self, op: str) -> None:
        if self._take() != ("op", op):
            raise ValueError(f"חסר {op!r}")

    def parse(self) -> tuple:
        node = self._or()
        if self.index != len(self.tokens):
            raise ValueError(f"שארית אחרי סוף הביטוי: {self.tokens[self.index:]!r}")
        return node

    def _or(self) -> tuple:
        node = self._and()
        while self._peek() == ("op", "||"):
            self._take()
            node = ("or", node, self._and())
        return node

    def _and(self) -> tuple:
        node = self._equality()
        while self._peek() == ("op", "&&"):
            self._take()
            node = ("and", node, self._equality())
        return node

    def _equality(self) -> tuple:
        node = self._unary()
        while self._peek() in (("op", "=="), ("op", "!=")):
            _, op = self._take()
            node = ("eq" if op == "==" else "ne", node, self._unary())
        return node

    def _unary(self) -> tuple:
        if self._peek() == ("op", "!"):
            self._take()
            return ("not", self._unary())
        return self._primary()

    def _primary(self) -> tuple:
        kind, text = self._take()
        if kind == "string":
            return ("literal", text[1:-1].replace("''", "'"))
        if (kind, text) == ("op", "("):
            node = self._or()
            self._expect(")")
            return node
        if kind == "name":
            if text in _LITERALS:
                return ("literal", _LITERALS[text])
            if self._peek() == ("op", "("):
                if text not in STATUS_FUNCTIONS:
                    raise ValueError(f"פונקציה מחוץ לתת-השפה של המודל: {text}()")
                self._take()
                self._expect(")")
                return ("call", text)
            return ("name", text)
        raise ValueError(f"לא צפוי כאן: {text!r}")


def _calls(node: tuple) -> Iterator[str]:
    if node[0] == "call":
        yield node[1]
    for child in node[1:]:
        if isinstance(child, tuple):
            yield from _calls(child)


def _truthy(value: Any) -> bool:
    """falsy בתנאי: ``false``, ``0``, ``''`` ו-``null`` (expressions, "Literals")."""
    return value is not None and value is not False and value != "" and value != 0


def _equal(left: Any, right: Any) -> bool:
    if isinstance(left, str) and isinstance(right, str):
        return left.casefold() == right.casefold()
    return left == right


def _value(node: tuple, contexts: Mapping[str, Any], status: Callable[[str], bool]) -> Any:
    kind = node[0]
    if kind == "literal":
        return node[1]
    if kind == "name":
        value: Any = contexts
        for part in node[1].split("."):
            if not isinstance(value, Mapping) or part not in value:
                raise KeyError(f"{node[1]} אינו בהקשר שהטסט נתן")
            value = value[part]
        return value
    if kind == "call":
        return status(node[1])
    if kind == "not":
        return not _truthy(_value(node[1], contexts, status))
    if kind in ("eq", "ne"):
        same = _equal(_value(node[1], contexts, status), _value(node[2], contexts, status))
        return same if kind == "eq" else not same
    left = _value(node[1], contexts, status)
    if kind == "and":
        return _value(node[2], contexts, status) if _truthy(left) else left
    return left if _truthy(left) else _value(node[2], contexts, status)


def _tree(expression: str) -> tuple:
    wrapped = _WRAPPED.fullmatch(expression)
    body = wrapped.group("body") if wrapped else expression
    if "${{" in body:
        raise ValueError(f"אינו ביטוי אחד: {expression!r}")
    return _Parser(_tokens(body)).parse()


def value_of(expression: str, contexts: Mapping[str, Any]) -> Any:
    """הערך של ביטוי ``${{ ... }}`` — למשל פלט של ג'וב — בלי ההמרה לאמת או שקר שב-``if``."""
    if _WRAPPED.fullmatch(expression) is None:
        raise ValueError(f"ערך שאינו ביטוי ${{{{ }}}}: {expression!r}")

    def outside_if(name: str) -> bool:
        raise ValueError(f"{name}() מחוץ ל-if")

    return _value(_tree(expression), contexts, outside_if)


def holds(condition: str | None, contexts: Mapping[str, Any], status: Callable[[str], bool]) -> bool:
    """האם ``if`` מתקיים. ``None`` הוא ג'וב או צעד בלי ``if``, וזה ``success()``."""
    if condition is None:
        condition = "success()"
    if not isinstance(condition, str):
        raise ValueError(f"if שאינו מחרוזת: {condition!r}")
    tree = _tree(condition)
    if not any(name in STATUS_FUNCTIONS for name in _calls(tree)):
        tree = ("and", ("call", "success"), tree)
    return _truthy(_value(tree, contexts, status))


# ---------------------------------------------------------------------------
# ג'וב
# ---------------------------------------------------------------------------


def needs_of(job: Mapping[str, Any]) -> list[str]:
    needs = job.get("needs", [])
    return [needs] if isinstance(needs, str) else list(needs)


def ancestors(jobs: Mapping[str, Any], job_id: str) -> set[str]:
    found: set[str] = set()
    for need in needs_of(jobs[job_id]):
        found |= {need} | ancestors(jobs, need)
    return found


@dataclass(frozen=True)
class Run:
    """מה שקרה בריצה עד הג'וב שמוערך: התוצאה של כל ג'וב שקדם לו, הפלטים שלהם, ההקשר ``github``, ואם הריצה בוטלה."""

    results: Mapping[str, str]
    outputs: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    github: Mapping[str, Any] = field(default_factory=dict)
    cancelled: bool = False


def job_runs(jobs: Mapping[str, Any], job_id: str, run: Run) -> bool:
    """האם הג'וב רץ, לפי ה-``if`` שלו. צריך את התוצאה של כל ג'וב שקודם לו, גם בעקיפין, כי ``failure()`` רואה את כולם."""
    needs, before = needs_of(jobs[job_id]), ancestors(jobs, job_id)
    missing = before - set(run.results)
    if missing:
        raise KeyError(f"חסרה התוצאה של {sorted(missing)} כדי להעריך את {job_id}")

    def status(name: str) -> bool:
        if name == "success":
            return not run.cancelled and all(run.results[need] == "success" for need in needs)
        if name == "failure":
            return any(run.results[job] == "failure" for job in before)
        if name == "cancelled":
            return run.cancelled
        return True

    contexts = {
        "needs": {need: {"result": run.results[need], "outputs": dict(run.outputs.get(need, {}))} for need in needs},
        "github": dict(run.github),
    }
    return holds(jobs[job_id].get("if"), contexts, status)


# ---------------------------------------------------------------------------
# הצעדים של ג'וב שרץ
# ---------------------------------------------------------------------------


def step_key(step: Mapping[str, Any]) -> str:
    """ה-``id`` של הצעד, ובלעדיו השם שלו."""
    return step.get("id") or step["name"]


@dataclass
class StepsRun:
    """הצעדים שרצו, לפי הסדר, ומה שהג'וב השאיר: הסטטוס שלו וההקשר ``steps``."""

    ran: list[Mapping[str, Any]]
    job_status: str
    steps: dict[str, dict[str, str]]


def run_steps(
    job: Mapping[str, Any], contexts: Mapping[str, Any], outcomes: Mapping[str, str] | None = None
) -> StepsRun:
    """מריץ את הצעדים של ג'וב לפי ה-``if`` שלהם.

    צעד שרץ מסתיים ב-``outcomes[step_key(step)]``, ובלעדיו ב-``success``.
    """
    outcomes = dict(outcomes or {})
    keys = [step_key(step) for step in job["steps"]]
    assert len(keys) == len(set(keys)), f"שני צעדים באותו id או שם: {keys}"
    unknown = set(outcomes) - set(keys)
    assert not unknown, f"אין צעד כזה: {sorted(unknown)}"

    state = StepsRun(ran=[], job_status="success", steps={})

    def status(name: str) -> bool:
        if name == "always":
            return True
        return state.job_status == name

    for step in job["steps"]:
        runs = holds(step.get("if"), {**contexts, "steps": state.steps}, status)
        outcome = outcomes.get(step_key(step), "success") if runs else "skipped"
        if runs:
            state.ran.append(step)
        tolerated = step.get("continue-on-error")
        if isinstance(tolerated, str):
            tolerated = _truthy(value_of(tolerated, {**contexts, "steps": state.steps}))
        failed_job = outcome == "failure" and not tolerated
        if failed_job:
            state.job_status = "failure"
        if "id" in step:
            conclusion = "success" if outcome == "failure" and not failed_job else outcome
            state.steps[step["id"]] = {"outcome": outcome, "conclusion": conclusion}
    return state
