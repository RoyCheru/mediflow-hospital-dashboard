"""Pure lab engines (LAB-3, LAB-4, LAB-10/11 groundwork). No database access.

* ``validate_expression`` / ``evaluate``: a restricted expression language for
  formulas and interpretation rules. It parses with ``ast`` and walks a
  whitelist; it never uses ``eval``/``exec``/``compile`` and has no way to
  reach attributes, subscripts, imports, builtins, lambdas or the filesystem.
* ``age_parts`` / ``resolve_range`` / ``classify``: reference ranges and flags.
* ``convert``: unit conversion from data (explicit factors).
* ``compute_formula`` / ``run_test_cases`` / ``preview``: calculated fields,
  the formula test harness and the editor's live preview.
"""

import ast
import math
import time

# --- restricted expressions ----------------------------------------------------

MAX_LENGTH = 1000
MAX_DEPTH = 25
MAX_NODES = 300
MAX_EXPONENT = 200
MAX_MAGNITUDE = 1e15
MAX_STRING = 40
TIME_LIMIT_SECONDS = 0.05

FUNCTIONS = {
    "min": (min, 2, 8),
    "max": (max, 2, 8),
    "abs": (abs, 1, 1),
    "round": (None, 1, 2),
    "ln": (math.log, 1, 1),
    "log10": (math.log10, 1, 1),
    "pow": (None, 2, 2),
    "sqrt": (math.sqrt, 1, 1),
}
CONSTANTS = {"true": True, "false": False}

_BINOPS = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
    ast.Pow: None,
}
_COMPARE = {
    ast.Lt: lambda a, b: a < b,
    ast.LtE: lambda a, b: a <= b,
    ast.Gt: lambda a, b: a > b,
    ast.GtE: lambda a, b: a >= b,
    ast.Eq: lambda a, b: a == b,
    ast.NotEq: lambda a, b: a != b,
}


class ExpressionError(ValueError):
    """The expression is not allowed (raised at save time and at run time)."""


class NotCalculable(Exception):
    """A value cannot be computed for these inputs (missing input, constraint)."""


class MissingInput(NotCalculable):
    """A variable the expression reads is absent or unknown (None)."""

    def __init__(self, name):
        super().__init__(f"missing {name}")
        self.name = name


def _check_tree(tree, allowed_names):
    count = 0

    def walk(node, depth):
        nonlocal count
        count += 1
        if count > MAX_NODES:
            raise ExpressionError(f"Expression is too large (over {MAX_NODES} parts)")
        if depth > MAX_DEPTH:
            raise ExpressionError(f"Expression is nested too deeply (over {MAX_DEPTH} levels)")
        if isinstance(node, ast.Expression):
            return walk(node.body, depth + 1)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or isinstance(node.value, (int, float)):
                return None
            if isinstance(node.value, str) and len(node.value) <= MAX_STRING:
                return None
            raise ExpressionError("Only numbers, true/false and short text values are allowed")
        if isinstance(node, ast.Name):
            if node.id.startswith("_") or "__" in node.id:
                raise ExpressionError(f"Name not allowed: {node.id}")
            if node.id in CONSTANTS:
                return None
            if allowed_names is not None and node.id not in allowed_names:
                raise ExpressionError(f"Unknown name: {node.id}")
            return None
        if isinstance(node, ast.BinOp):
            if type(node.op) not in _BINOPS:
                raise ExpressionError("Only + - * / and ** are allowed")
            for side in (node.left, node.right):
                if isinstance(side, ast.Constant) and isinstance(side.value, str):
                    raise ExpressionError("Arithmetic on text is not allowed")
            walk(node.left, depth + 1)
            return walk(node.right, depth + 1)
        if isinstance(node, ast.UnaryOp):
            if not isinstance(node.op, (ast.USub, ast.UAdd, ast.Not)):
                raise ExpressionError("Operator not allowed")
            if isinstance(node.operand, ast.Constant) and isinstance(node.operand.value, str):
                raise ExpressionError("Arithmetic on text is not allowed")
            return walk(node.operand, depth + 1)
        if isinstance(node, ast.BoolOp):
            for value in node.values:
                walk(value, depth + 1)
            return None
        if isinstance(node, ast.Compare):
            for op in node.ops:
                if type(op) not in _COMPARE:
                    raise ExpressionError("Only < <= > >= == != comparisons are allowed")
            walk(node.left, depth + 1)
            for comparator in node.comparators:
                walk(comparator, depth + 1)
            return None
        if isinstance(node, ast.IfExp):
            walk(node.test, depth + 1)
            walk(node.body, depth + 1)
            return walk(node.orelse, depth + 1)
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
                raise ExpressionError(
                    "Only these functions are allowed: " + ", ".join(sorted(FUNCTIONS))
                )
            if node.keywords:
                raise ExpressionError("Named arguments are not allowed")
            _, low, high = FUNCTIONS[node.func.id]
            if not low <= len(node.args) <= high:
                raise ExpressionError(f"{node.func.id}() takes {low} to {high} arguments")
            for arg in node.args:
                if isinstance(arg, ast.Starred):
                    raise ExpressionError("Unpacking is not allowed")
                walk(arg, depth + 1)
            return None
        raise ExpressionError(f"Not allowed in an expression: {type(node).__name__}")

    walk(tree, 0)
    return tree


def validate_expression(expression, allowed_names=None):
    """Parse and check an expression; return its AST. Raises ExpressionError.

    Called when a formula or rule is saved, so nothing outside the whitelist
    is ever stored. ``allowed_names`` limits variables (None = any plain name).
    """
    if not isinstance(expression, str) or not expression.strip():
        raise ExpressionError("Expression is empty")
    if len(expression) > MAX_LENGTH:
        raise ExpressionError(f"Expression is longer than {MAX_LENGTH} characters")
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
        raise ExpressionError(f"Invalid expression: {exc.__class__.__name__}") from exc
    return _check_tree(tree, set(allowed_names) if allowed_names is not None else None)


def _number(value):
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        result = float(value)
        if math.isnan(result) or math.isinf(result) or abs(result) > MAX_MAGNITUDE:
            raise ExpressionError("Result out of range")
        return result
    raise ExpressionError("Arithmetic needs numbers")


def evaluate(expression, variables, allowed_names=None):
    """Evaluate a validated expression with ``variables``. Missing variables
    raise NotCalculable; anything unsafe raises ExpressionError."""
    tree = (
        expression
        if isinstance(expression, ast.AST)
        else validate_expression(expression, allowed_names)
    )
    deadline = time.monotonic() + TIME_LIMIT_SECONDS

    def run(node):
        if time.monotonic() > deadline:
            raise ExpressionError("Expression took too long")
        if isinstance(node, ast.Expression):
            return run(node.body)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            if node.id in CONSTANTS:
                return CONSTANTS[node.id]
            if node.id not in variables or variables[node.id] is None:
                raise MissingInput(node.id)
            return variables[node.id]
        if isinstance(node, ast.BinOp):
            left, right = _number(run(node.left)), _number(run(node.right))
            try:
                if isinstance(node.op, ast.Pow):
                    return _power(left, right)
                return _number(_BINOPS[type(node.op)](left, right))
            except ZeroDivisionError as exc:
                raise NotCalculable("division by zero") from exc
        if isinstance(node, ast.UnaryOp):
            value = run(node.operand)
            if isinstance(node.op, ast.Not):
                return not value
            value = _number(value)
            return -value if isinstance(node.op, ast.USub) else value
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                result = True
                for item in node.values:
                    result = run(item)
                    if not result:
                        return result
                return result
            result = False
            for item in node.values:
                result = run(item)
                if result:
                    return result
            return result
        if isinstance(node, ast.Compare):
            left = run(node.left)
            for op, comparator in zip(node.ops, node.comparators, strict=True):
                right = run(comparator)
                try:
                    if not _COMPARE[type(op)](left, right):
                        return False
                except TypeError as exc:
                    raise ExpressionError("Cannot compare these values") from exc
                left = right
            return True
        if isinstance(node, ast.IfExp):
            return run(node.body) if run(node.test) else run(node.orelse)
        if isinstance(node, ast.Call):
            name = node.func.id
            args = [run(arg) for arg in node.args]
            if name == "round":
                digits = int(_number(args[1])) if len(args) > 1 else 0
                if not 0 <= digits <= 6:
                    raise ExpressionError("round() digits must be 0 to 6")
                return _number(round(_number(args[0]), digits))
            if name == "pow":
                return _power(_number(args[0]), _number(args[1]))
            numbers = [_number(arg) for arg in args]
            try:
                return _number(FUNCTIONS[name][0](*numbers))
            except ValueError as exc:  # ln(0), sqrt(-1)
                raise NotCalculable(f"{name}() is undefined for this value") from exc
        raise ExpressionError(f"Not allowed: {type(node).__name__}")  # pragma: no cover

    return run(tree)


def _power(base, exponent):
    if abs(exponent) > MAX_EXPONENT:
        raise ExpressionError(f"Exponent larger than {MAX_EXPONENT} is not allowed")
    try:
        result = math.pow(base, exponent)
    except (OverflowError, ValueError) as exc:
        raise NotCalculable("power is undefined for this value") from exc
    return _number(result)


# --- ages, ranges and flags ------------------------------------------------------

DAYS_PER_UNIT = {"days": 1.0, "months": 30.4375, "years": 365.25}


def to_days(value, unit):
    """Normalize an age bound to days (for ordering and overlap checks)."""
    if value is None:
        return None
    return int(round(value * DAYS_PER_UNIT[unit]))


def age_parts(birth_date, on_date):
    """Completed days, months and years between two dates (calendar exact)."""
    if on_date < birth_date:
        raise ValueError("The date is before the birth date")
    days = (on_date - birth_date).days
    months = (on_date.year - birth_date.year) * 12 + (on_date.month - birth_date.month)
    if on_date.day < birth_date.day:
        months -= 1
    return {"days": days, "months": months, "years": months // 12}


def _in_band(age, band):
    """age: output of age_parts; band uses its own unit, [low, high)."""
    value = age[band.get("age_unit") or "years"]
    low = band.get("age_low_value") or 0
    high = band.get("age_high_value")
    return value >= low and (high is None or value < high)


def resolve_range(ranges, sex, age, condition=None, on_date=None, approved_only=True):
    """Return {"status": "found", "range": r} or {"status": "no_range", ...}.

    Never falls back silently: a sex-specific range is preferred over "any",
    a condition-specific range is used only when the condition applies, and
    more than one candidate is reported as ambiguous.
    """
    candidates = []
    for item in ranges:
        if approved_only and item.get("status") != "approved":
            continue
        if not item.get("is_active", True):
            continue
        if item.get("valid_from") and on_date and str(item["valid_from"]) > str(on_date):
            continue
        if item.get("sex", "any") not in ("any", sex):
            continue
        if item.get("condition") and item["condition"] != condition:
            continue
        if not _in_band(age, item):
            continue
        candidates.append(item)
    if not candidates:
        return {"status": "no_range", "reason": "No approved range for this sex, age and condition"}

    def specificity(item):
        return (1 if item.get("condition") else 0, 1 if item.get("sex") != "any" else 0)

    best = max(specificity(item) for item in candidates)
    chosen = [item for item in candidates if specificity(item) == best]
    if len(chosen) > 1:
        return {"status": "ambiguous", "reason": "More than one range applies", "ranges": chosen}
    return {"status": "found", "range": chosen[0]}


def classify(value, range_=None, result_type="numeric", value_set=None):
    """Flag a result. Boundaries (documented and tested):

    * critical_low when value <= critical_low; critical_high when value >= critical_high
    * otherwise low when value < low; high when value > high
    * otherwise normal (low and high themselves are normal)
    * no range (or a range with no limits): "unclassified"
    * coded / semi-quantitative: "normal" or "abnormal" from the value set
      (or the range's normal_text); unknown values are "unclassified".
    """
    if value is None:
        return "unclassified"
    if result_type in ("coded", "semi_quantitative", "titre", "text"):
        for option in value_set or []:
            if str(option.get("value")).lower() == str(value).lower():
                return "normal" if option.get("normal") else "abnormal"
        if range_ and range_.get("normal_text"):
            return "normal" if str(value).lower() == range_["normal_text"].lower() else "abnormal"
        return "unclassified"
    if range_ is None:
        return "unclassified"
    value = float(value)
    if range_.get("critical_low") is not None and value <= range_["critical_low"]:
        return "critical_low"
    if range_.get("critical_high") is not None and value >= range_["critical_high"]:
        return "critical_high"
    if range_.get("low") is not None and value < range_["low"]:
        return "low"
    if range_.get("high") is not None and value > range_["high"]:
        return "high"
    if range_.get("low") is None and range_.get("high") is None:
        return "unclassified"
    return "normal"


def plausible(value, parameter):
    low, high = parameter.get("plausibility_low"), parameter.get("plausibility_high")
    if value is None or not isinstance(value, (int, float)):
        return True
    return (low is None or value >= low) and (high is None or value <= high)


# --- units -------------------------------------------------------------------------


def convert(value, from_unit, to_unit, conversions, analyte=""):
    """Convert with explicit factors from data. Tries the analyte-specific
    factor, then a generic one, then the inverse of either. Raises KeyError
    when no conversion is configured (never guesses)."""
    if from_unit == to_unit:
        return float(value)
    for name in (analyte or "", ""):
        for item in conversions:
            if (item.get("analyte") or "") != name:
                continue
            if item["from_unit"] == from_unit and item["to_unit"] == to_unit:
                return float(value) * item["factor"] + (item.get("offset") or 0.0)
            if item["from_unit"] == to_unit and item["to_unit"] == from_unit:
                return (float(value) - (item.get("offset") or 0.0)) / item["factor"]
    raise KeyError(f"No conversion from {from_unit} to {to_unit} for {analyte or 'any analyte'}")


# --- formulas -------------------------------------------------------------------


# What a technician is told is missing when a formula reads an unknown context value.
CONTEXT_LABELS = {
    "female": "patient sex",
    "male": "patient sex",
    "age": "patient age",
    "pregnant": "pregnancy status",
}


def context_variables(age_years, sex, condition=None, pregnancy_known=True):
    """Patient variables for formulas and rules.

    Unknown values are None, never False: a formula that reads one is
    "awaiting inputs" instead of silently using a default (for example an
    unknown sex must not be computed as male). ``sex`` other than "male" or
    "female" is unknown. ``pregnancy_known=False`` (no pregnancy status is
    recorded for the patient) leaves ``pregnant`` unknown unless the patient
    is male.
    """
    known_sex = sex in ("male", "female")
    if sex == "male":
        pregnant = False
    elif known_sex and pregnancy_known:
        pregnant = condition == "pregnant"
    else:
        pregnant = None
    return {
        "age": age_years,
        "female": sex == "female" if known_sex else None,
        "male": sex == "male" if known_sex else None,
        "pregnant": pregnant,
    }


# UAT round 2: pregnancy status is asked for, and used, only for female patients
# whose age in completed years is within this band (inclusive). One constant for
# the order form, range selection and formulas.
PREGNANCY_AGE_BAND = (12, 55)
PREGNANCY_STATUSES = ("yes", "no", "unknown")
PREGNANCY_NOT_APPLICABLE = "not_applicable"


def pregnancy_applicable(sex, age_years):
    """sex: "female", "male" or anything else; age_years: completed years or None."""
    low, high = PREGNANCY_AGE_BAND
    return sex == "female" and age_years is not None and low <= age_years <= high


def formula_reads_pregnant(formula):
    for source in ((formula or {}).get("applicability"), (formula or {}).get("expression")):
        if not source:
            continue
        try:
            tree = validate_expression(source)
        except ExpressionError:
            continue
        if any(isinstance(node, ast.Name) and node.id == "pregnant" for node in ast.walk(tree)):
            return True
    return False


def has_pregnancy_range(parameter, approved_only=True):
    return any(
        item.get("condition") == "pregnant"
        and item.get("is_active", True)
        and (not approved_only or item.get("status") == "approved")
        for item in parameter.get("ranges") or []
    )


def parameter_pregnancy_sensitive(parameter):
    """A pregnancy-specific range, or a formula that reads ``pregnant``."""
    return has_pregnancy_range(parameter) or formula_reads_pregnant(parameter.get("formula"))


def pregnancy_sensitive(snapshot):
    """Whether an approved test snapshot needs a pregnancy status."""
    return any(
        parameter_pregnancy_sensitive(parameter)
        for parameter in (snapshot or {}).get("parameters", [])
        if parameter.get("is_active", True)
    )


def _missing_inputs(formula, variables):
    """Every variable the formula reads that is absent or unknown, labelled for
    the technician (context values by name, parameters by code), in order."""
    names = []
    for source in (formula.get("applicability"), formula.get("expression")):
        if not source:
            continue
        tree = validate_expression(source, None)
        calls = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
        found = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Name)
            and id(node) not in calls
            and node.id not in CONSTANTS
            and variables.get(node.id) is None
        ]
        for node in sorted(found, key=lambda item: (item.lineno, item.col_offset)):
            names.append(CONTEXT_LABELS.get(node.id, node.id))
    return list(dict.fromkeys(names))


def compute_formula(formula, values, context, settings=None):
    """{"status": "ok", "value": x}, {"status": "not_calculable", "reason": ...}
    or {"status": "awaiting_inputs", "reason": ..., "missing": [...]} when an
    input or a patient value (sex, age, pregnancy) is absent or unknown.

    ``settings`` supplies per-lab values (for example INR's isi and
    mean_normal_pt). Missing required settings are reported by name.
    """
    settings = settings or {}
    missing = [
        name for name in formula.get("required_settings") or [] if settings.get(name) is None
    ]
    if missing:
        return {
            "status": "not_calculable",
            "reason": "Not configured: " + ", ".join(missing),
        }
    variables = {**context, **settings, **values}
    allowed = set(formula.get("inputs") or []) | set(context) | set(settings) | set(values)
    try:
        if formula.get("applicability"):
            if not evaluate(formula["applicability"], variables, allowed | set(variables)):
                return {
                    "status": "not_calculable",
                    "reason": formula.get("applicability_message") or "Not applicable",
                }
        result = evaluate(formula["expression"], variables, allowed | set(variables))
    except MissingInput as exc:
        missing = _missing_inputs(formula, variables) or [CONTEXT_LABELS.get(exc.name, exc.name)]
        return {
            "status": "awaiting_inputs",
            "reason": "Awaiting inputs: " + ", ".join(missing),
            "missing": missing,
        }
    except NotCalculable as exc:
        return {"status": "not_calculable", "reason": str(exc)}
    if isinstance(result, bool):
        return {"status": "not_calculable", "reason": "Formula did not produce a number"}
    decimals = formula.get("output_decimals", 1)
    return {"status": "ok", "value": round(float(result), decimals)}


def run_test_cases(formula, cases):
    """The formula harness: every case must match (value within tolerance, or
    "not calculable" when expected is None)."""
    results = []
    for case in cases:
        inputs = dict(case.get("inputs") or {})
        context = context_variables(
            inputs.pop("age", None), inputs.pop("sex", None), inputs.pop("condition", None)
        )
        settings = inputs.pop("settings", None) or {}
        outcome = compute_formula(formula, inputs, context, settings)
        expected = case.get("expected")
        if expected is None:
            passed = outcome["status"] in ("not_calculable", "awaiting_inputs")
        else:
            passed = outcome["status"] == "ok" and abs(outcome["value"] - expected) <= case.get(
                "tolerance", 0.05
            )
        results.append({"case": case, "outcome": outcome, "passed": passed})
    return results


def preview(snapshot, age_years, sex, values, condition=None, settings=None, on_date=None):
    """What the result screen would show for a test snapshot and sample values.

    Uses the snapshot's own ranges (draft or approved, ``approved_only`` per
    snapshot ``preview_drafts``) so the editor can preview drafts.
    """
    age = {"days": int(age_years * 365.25), "months": int(age_years * 12), "years": int(age_years)}
    context = context_variables(age_years, sex, condition)
    approved_only = not snapshot.get("preview_drafts", False)
    computed = dict(values)
    rows = []
    parameters = sorted(snapshot.get("parameters", []), key=lambda item: item["display_order"])
    # Calculated fields may depend on each other; resolve in display order twice.
    for _ in range(2):
        for parameter in parameters:
            formula = parameter.get("formula")
            if parameter["result_type"] == "calculated" and formula:
                outcome = compute_formula(
                    formula, {k: v for k, v in computed.items() if v is not None}, context, settings
                )
                computed[parameter["code"]] = outcome.get("value")
    flags = {}
    for parameter in parameters:
        if not parameter.get("is_active", True):
            continue
        value = computed.get(parameter["code"])
        resolved = resolve_range(
            parameter.get("ranges", []), sex, age, condition, on_date, approved_only=approved_only
        )
        range_ = resolved.get("range")
        flag = classify(value, range_, parameter["result_type"], parameter.get("value_set"))
        flags[parameter["code"]] = flag
        row = {
            "code": parameter["code"],
            "name": parameter["name"],
            "unit": parameter.get("unit"),
            "value": value,
            "flag": flag,
            "range_status": resolved["status"],
            "range": range_,
            "plausible": plausible(value, parameter),
            "visibility": parameter.get("visibility", "printed"),
        }
        if parameter["result_type"] == "calculated" and parameter.get("formula"):
            outcome = compute_formula(
                parameter["formula"],
                {k: v for k, v in computed.items() if v is not None},
                context,
                settings,
            )
            row["calculation"] = outcome
        rows.append(row)
    interpretations = []
    variables = {
        **context,
        **{k: v for k, v in computed.items() if v is not None},
        **{f"flag_{code}": flag for code, flag in flags.items()},
    }
    for rule in sorted(snapshot.get("rules", []), key=lambda item: item["rule_order"]):
        if not rule.get("is_active", True):
            continue
        try:
            if evaluate(rule["condition"], variables, set(variables) | _rule_names(snapshot)):
                interpretations.append({"text": rule["text"], "severity": rule["severity"]})
        except NotCalculable:
            continue
    return {"parameters": rows, "interpretations": interpretations}


def _rule_names(snapshot):
    codes = {parameter["code"] for parameter in snapshot.get("parameters", [])}
    return codes | {f"flag_{code}" for code in codes} | {"age", "female", "male", "pregnant"}


def rule_names_for(parameter_codes):
    """Variables an interpretation rule may use for these parameters."""
    codes = set(parameter_codes)
    return codes | {f"flag_{code}" for code in codes} | {"age", "female", "male", "pregnant"}
