"""Pure lab engines: restricted expressions, ranges, flags, units, formulas.

eGFR vectors: computed directly from the published CKD-EPI 2021 creatinine
equation and coefficients (Inker LA et al., "New Creatinine- and Cystatin
C-Based Equations to Estimate GFR without Race", N Engl J Med 2021;385:1737-49;
equation as given by the National Kidney Foundation,
https://www.kidney.org/professionals/ckd-epi-creatinine-equation-2021):
eGFR = 142 x min(Scr/k,1)^a x max(Scr/k,1)^-1.200 x 0.9938^age x 1.012 [female],
k = 0.7 (F) / 0.9 (M), a = -0.241 (F) / -0.302 (M), Scr in mg/dL
(= umol/L / 88.4). The worked example 50-year-old male, Scr 1.0 mg/dL gives
91.7 (reported as 92). The NKF implementation document's own examples could
not be extracted here; a lab manager should confirm against the NKF
calculator before approval (see docs/changes/lab-seed-review.md).
"""

from datetime import date

import pytest

from app.lab import engine
from app.lab.engine import ExpressionError, NotCalculable

EGFR = (
    "142 * pow(min((creat / 88.4) / (0.7 if female else 0.9), 1), "
    "(-0.241 if female else -0.302)) * pow(max((creat / 88.4) / (0.7 if female else 0.9), 1), "
    "-1.2) * pow(0.9938, age) * (1.012 if female else 1)"
)
EGFR_FORMULA = {
    "expression": EGFR,
    "inputs": ["creat"],
    "applicability": "age >= 18",
    "applicability_message": "eGFR is not reported under 18 years",
    "output_decimals": 0,
}


# --- expression safety -------------------------------------------------------------


@pytest.mark.parametrize(
    "expression",
    [
        "__import__('os').system('id')",
        "().__class__.__bases__[0].__subclasses__()",
        "open('/etc/passwd')",
        "eval('1+1')",
        "exec('x=1')",
        "getattr(x, 'y')",
        "x.real",
        "x[0]",
        "[1, 2]",
        "{'a': 1}",
        "lambda: 1",
        "(lambda: 1)()",
        "f'{x}'",
        "x if (y := 1) else 2",
        "pow(2, 3, 5)",
        "max(*[1, 2])",
        "round(x, ndigits=2)",
        "'a' * 10",
        "'" + "a" * 50 + "'",
        "__builtins__",
        "_x + 1",
        "1 << 2",
        "x % 2",
        "y // 2",
        "not_a_function(1)",
    ],
)
def test_unsafe_expressions_are_rejected_at_save_time(expression):
    with pytest.raises(ExpressionError):
        engine.validate_expression(expression, {"x", "y", "_x"})


def test_unknown_names_are_rejected():
    with pytest.raises(ExpressionError, match="Unknown name"):
        engine.validate_expression("creat + urea", {"creat"})


def test_limits_on_length_depth_and_exponent():
    with pytest.raises(ExpressionError, match="longer"):
        engine.validate_expression("1+" * 600 + "1")
    with pytest.raises(ExpressionError, match="nested"):
        engine.validate_expression("abs(" * 30 + "1" + ")" * 30)
    with pytest.raises(ExpressionError, match="nested"):
        engine.validate_expression("-" * 40 + "1")
    with pytest.raises(ExpressionError, match="large|nested"):
        engine.validate_expression("+".join(["x"] * 400), {"x"})
    with pytest.raises(ExpressionError, match="Exponent"):
        engine.evaluate("10 ** 1000", {})
    with pytest.raises(ExpressionError, match="Exponent"):
        engine.evaluate("pow(10, 10 ** 2 * 3)", {})
    with pytest.raises(ExpressionError, match="out of range"):
        engine.evaluate("pow(10, 200)", {})  # beyond the magnitude limit
    with pytest.raises(ExpressionError, match="out of range"):
        engine.evaluate("x * x", {"x": 1e10})


def test_time_limit(monkeypatch):
    clock = iter([0.0] + [1.0] * 1000)
    monkeypatch.setattr(engine.time, "monotonic", lambda: next(clock))
    with pytest.raises(ExpressionError, match="too long"):
        engine.evaluate("1 + 2 + 3", {})


def test_arithmetic_logic_and_functions():
    values = {"a": 4.0, "b": 2.0, "flag": "high"}
    assert engine.evaluate("a / b + 1", values) == 3.0
    assert engine.evaluate("max(a, b, 7) - min(a, b)", values) == 5.0
    assert engine.evaluate("round(sqrt(a) * 1.234, 2)", values) == 2.47
    assert engine.evaluate("a > 3 and b < 3", values) is True
    assert engine.evaluate("1 if flag == 'high' else 0", values) == 1
    assert engine.evaluate("not (a < b)", values) is True
    assert engine.evaluate("abs(-a) + log10(100) + ln(1)", values) == 6.0
    with pytest.raises(NotCalculable, match="missing c"):
        engine.evaluate("a + c", values)
    with pytest.raises(NotCalculable):
        engine.evaluate("a / 0", values)
    with pytest.raises(NotCalculable):
        engine.evaluate("ln(0)", values)


# --- ages and ranges ------------------------------------------------------------------


def _range(**overrides):
    values = {
        "sex": "any",
        "age_unit": "years",
        "age_low_value": 18,
        "age_high_value": None,
        "low": 3.5,
        "high": 5.0,
        "critical_low": 2.5,
        "critical_high": 6.5,
        "status": "approved",
        "condition": None,
        "is_active": True,
    }
    values.update(overrides)
    return values


def test_age_parts_are_calendar_exact():
    assert engine.age_parts(date(2008, 3, 15), date(2026, 3, 14))["years"] == 17
    assert engine.age_parts(date(2008, 3, 15), date(2026, 3, 15))["years"] == 18
    assert engine.age_parts(date(2026, 1, 31), date(2026, 2, 28))["months"] == 0
    assert engine.age_parts(date(2026, 1, 31), date(2026, 3, 1))["months"] == 1
    assert engine.age_parts(date(2026, 1, 1), date(2026, 1, 29))["days"] == 28
    with pytest.raises(ValueError):
        engine.age_parts(date(2026, 1, 2), date(2026, 1, 1))


def test_age_band_edges_in_days_months_and_years():
    neonate = _range(age_unit="days", age_low_value=0, age_high_value=28, low=1)
    infant = _range(age_unit="months", age_low_value=1, age_high_value=12, low=2)
    adult = _range(age_low_value=18, low=3)
    ranges = [neonate, infant, adult]
    birth = date(2025, 1, 1)

    def found(on):
        result = engine.resolve_range(ranges, "male", engine.age_parts(birth, on))
        return result["range"]["low"] if result["status"] == "found" else result["status"]

    assert found(date(2025, 1, 28)) == 1  # 27 days
    assert found(date(2025, 1, 29)) == "no_range"  # day 28 is the exclusive edge; < 1 month
    assert found(date(2025, 2, 1)) == 2  # 1 month
    assert found(date(2025, 12, 31)) == 2  # 11 months
    assert found(date(2026, 1, 1)) == "no_range"  # 12 months: no band for 1 to 18 years
    assert found(date(2043, 1, 1)) == 3  # 18th birthday
    assert found(date(2042, 12, 31)) == "no_range"


def test_sex_and_condition_and_no_silent_fallback():
    any_sex = _range(low=1)
    female = _range(sex="female", low=2)
    pregnant = _range(sex="female", condition="pregnant", low=3)
    adult = engine.age_parts(date(1990, 1, 1), date(2026, 1, 1))
    ranges = [any_sex, female, pregnant]
    assert engine.resolve_range(ranges, "male", adult)["range"]["low"] == 1
    assert engine.resolve_range(ranges, "female", adult)["range"]["low"] == 2
    assert engine.resolve_range(ranges, "female", adult, "pregnant")["range"]["low"] == 3
    # Drafts are ignored when only approved ranges count.
    draft_only = [_range(status="draft")]
    assert engine.resolve_range(draft_only, "male", adult)["status"] == "no_range"
    assert engine.resolve_range(draft_only, "male", adult, approved_only=False)["status"] == "found"
    # Two equally specific ranges: reported, never picked silently.
    clash = [_range(low=1), _range(low=2)]
    assert engine.resolve_range(clash, "male", adult)["status"] == "ambiguous"


@pytest.mark.parametrize(
    ("value", "flag"),
    [
        (2.4, "critical_low"),
        (2.5, "critical_low"),
        (2.6, "low"),
        (3.49, "low"),
        (3.5, "normal"),
        (5.0, "normal"),
        (5.01, "high"),
        (6.49, "high"),
        (6.5, "critical_high"),
        (7.0, "critical_high"),
    ],
)
def test_classifier_boundaries(value, flag):
    assert engine.classify(value, _range()) == flag


def test_classifier_qualitative_and_missing():
    value_set = [{"value": "Negative", "normal": True}, {"value": "Positive", "normal": False}]
    assert engine.classify("negative", None, "coded", value_set) == "normal"
    assert engine.classify("Positive", None, "coded", value_set) == "abnormal"
    assert engine.classify("Weird", None, "coded", value_set) == "unclassified"
    levels = [{"value": "Negative", "normal": True}, {"value": "+", "normal": False}]
    assert engine.classify("+", None, "semi_quantitative", levels) == "abnormal"
    assert engine.classify(4.0, None) == "unclassified"
    assert (
        engine.classify(4.0, _range(low=None, high=None, critical_low=None, critical_high=None))
        == "unclassified"
    )
    assert engine.classify(None, _range()) == "unclassified"


# --- units ------------------------------------------------------------------------------

CONVERSIONS = [
    {"analyte": "creatinine", "from_unit": "umol/L", "to_unit": "mg/dL", "factor": 1 / 88.4},
    {"analyte": "glucose", "from_unit": "mmol/L", "to_unit": "mg/dL", "factor": 18.016},
    {"analyte": "cholesterol", "from_unit": "mmol/L", "to_unit": "mg/dL", "factor": 38.67},
    {
        "analyte": "hba1c",
        "from_unit": "%",
        "to_unit": "mmol/mol",
        "factor": 10.929,
        "offset": -23.5,
    },
]


def test_unit_conversions_both_ways():
    assert engine.convert(88.4, "umol/L", "mg/dL", CONVERSIONS, "creatinine") == pytest.approx(1.0)
    assert engine.convert(1.0, "mg/dL", "umol/L", CONVERSIONS, "creatinine") == pytest.approx(88.4)
    assert engine.convert(5.5, "mmol/L", "mg/dL", CONVERSIONS, "glucose") == pytest.approx(
        99.09, 0.01
    )
    assert engine.convert(99.088, "mg/dL", "mmol/L", CONVERSIONS, "glucose") == pytest.approx(
        5.5, 0.01
    )
    assert engine.convert(5.0, "mmol/L", "mg/dL", CONVERSIONS, "cholesterol") == pytest.approx(
        193.35
    )
    assert engine.convert(6.5, "%", "mmol/mol", CONVERSIONS, "hba1c") == pytest.approx(
        47.5, abs=0.1
    )
    assert engine.convert(47.5, "mmol/mol", "%", CONVERSIONS, "hba1c") == pytest.approx(
        6.5, abs=0.01
    )
    with pytest.raises(KeyError):
        engine.convert(1, "mmol/L", "mg/dL", CONVERSIONS, "urea")


# --- formulas -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("creat_umol", "age", "sex", "expected"),
    [
        (88.4, 50, "male", 92),  # 91.69: the hand-worked example
        (61.88, 60, "female", 99),  # 98.95: Scr = kappa, only age and sex terms
        (44.2, 40, "female", 122),  # 121.52: below kappa, alpha applies
        (176.8, 70, "male", 35),  # 35.24
        (106.08, 30, "female", 62),  # 62.45
        (70.72, 18, "male", 132),  # 131.56: exactly 18 is reported
    ],
)
def test_egfr_ckd_epi_2021(creat_umol, age, sex, expected):
    context = engine.context_variables(age, sex)
    outcome = engine.compute_formula(EGFR_FORMULA, {"creat": creat_umol}, context)
    assert outcome == {"status": "ok", "value": expected}


def test_egfr_is_not_reported_under_18():
    outcome = engine.compute_formula(
        EGFR_FORMULA, {"creat": 60}, engine.context_variables(17, "female")
    )
    assert outcome == {"status": "not_calculable", "reason": "eGFR is not reported under 18 years"}


EGFR_1DP = {**EGFR_FORMULA, "output_decimals": 1}


@pytest.mark.parametrize(
    ("creat_umol", "age", "sex", "expected"),
    [(88.4, 30, "female", 77.7), (88.4, 40, "male", 97.6)],
)
def test_egfr_known_sex_unchanged(creat_umol, age, sex, expected):
    outcome = engine.compute_formula(
        EGFR_1DP, {"creat": creat_umol}, engine.context_variables(age, sex)
    )
    assert outcome == {"status": "ok", "value": expected}


@pytest.mark.parametrize("sex", ["unknown", "other", None, ""])
def test_unknown_sex_is_never_treated_as_male(sex):
    """UAT B-6: an unknown sex awaits input; it is not computed as male."""
    context = engine.context_variables(40, sex)
    assert context["female"] is None and context["male"] is None
    outcome = engine.compute_formula(EGFR_1DP, {"creat": 88.4}, context)
    assert outcome == {
        "status": "awaiting_inputs",
        "reason": "Awaiting inputs: patient sex",
        "missing": ["patient sex"],
    }


def test_unknown_age_and_missing_inputs_are_named():
    outcome = engine.compute_formula(
        EGFR_FORMULA, {"creat": 88.4}, engine.context_variables(None, "female")
    )
    # Applicability (age >= 18) cannot be decided either: still "awaiting".
    assert outcome["status"] == "awaiting_inputs" and outcome["missing"] == ["patient age"]
    both = engine.compute_formula(EGFR_FORMULA, {}, engine.context_variables(None, None))
    assert both["status"] == "awaiting_inputs"
    assert both["missing"] == ["patient age", "creat", "patient sex"]


def test_pregnancy_unknown_unless_recorded_or_male():
    formula = {"expression": "1 if pregnant else 2", "inputs": [], "output_decimals": 0}
    unknown = engine.context_variables(30, "female", pregnancy_known=False)
    assert unknown["pregnant"] is None
    outcome = engine.compute_formula(formula, {}, unknown)
    assert outcome["status"] == "awaiting_inputs" and outcome["missing"] == ["pregnancy status"]
    assert engine.context_variables(30, "male", pregnancy_known=False)["pregnant"] is False
    assert engine.context_variables(30, "female", "pregnant")["pregnant"] is True
    assert engine.context_variables(30, "female")["pregnant"] is False
    assert engine.context_variables(30, "unknown")["pregnant"] is None


def test_a_formula_not_reading_sex_is_unaffected_by_unknown_sex():
    formula = {"expression": "tc - hdl", "inputs": ["tc", "hdl"], "output_decimals": 1}
    outcome = engine.compute_formula(
        formula, {"tc": 5.2, "hdl": 1.3}, engine.context_variables(40, "unknown")
    )
    assert outcome == {"status": "ok", "value": 3.9}


FRIEDEWALD = {
    "expression": "tc - hdl - tg / 2.2",
    "inputs": ["tc", "hdl", "tg"],
    "applicability": "tg < 4.5",
    "applicability_message": "Not calculable: triglycerides 4.5 mmol/L or above",
    "output_decimals": 2,
}


def test_friedewald_ldl_valid_and_invalid_triglycerides():
    context = engine.context_variables(45, "male")
    ok = engine.compute_formula(FRIEDEWALD, {"tc": 5.2, "hdl": 1.3, "tg": 1.5}, context)
    assert ok == {"status": "ok", "value": 3.22}
    edge = engine.compute_formula(FRIEDEWALD, {"tc": 6.0, "hdl": 1.0, "tg": 4.5}, context)
    assert edge["status"] == "not_calculable" and "4.5" in edge["reason"]


INR = {
    "expression": "pow(pt / mean_normal_pt, isi)",
    "inputs": ["pt"],
    "required_settings": ["mean_normal_pt", "isi"],
    "output_decimals": 2,
}


def test_inr_needs_its_calibration():
    context = engine.context_variables(40, "male")
    missing = engine.compute_formula(INR, {"pt": 24.0}, context, {})
    assert missing == {"status": "not_calculable", "reason": "Not configured: mean_normal_pt, isi"}
    ok = engine.compute_formula(INR, {"pt": 24.0}, context, {"mean_normal_pt": 12.0, "isi": 1.0})
    assert ok == {"status": "ok", "value": 2.0}
    lot = engine.compute_formula(INR, {"pt": 18.0}, context, {"mean_normal_pt": 12.0, "isi": 1.2})
    assert lot["value"] == pytest.approx(1.63, abs=0.01)


@pytest.mark.parametrize(
    ("expression", "values", "expected"),
    [
        ("tbil - dbil", {"tbil": 20.0, "dbil": 5.0}, 15.0),
        ("tp - alb", {"tp": 72.0, "alb": 42.0}, 30.0),
        ("alb / (tp - alb)", {"tp": 72.0, "alb": 42.0}, 1.4),
        ("tc - hdl", {"tc": 5.2, "hdl": 1.3}, 3.9),
    ],
)
def test_simple_derived_values(expression, values, expected):
    formula = {"expression": expression, "inputs": list(values), "output_decimals": 1}
    outcome = engine.compute_formula(formula, values, engine.context_variables(30, "female"))
    assert outcome == {"status": "ok", "value": expected}


def test_ratio_with_zero_denominator_is_not_calculable():
    formula = {"expression": "alb / (tp - alb)", "inputs": ["alb", "tp"], "output_decimals": 1}
    outcome = engine.compute_formula(formula, {"tp": 40.0, "alb": 40.0}, {})
    assert outcome["status"] == "not_calculable"


def test_formula_harness():
    cases = [
        {"inputs": {"creat": 88.4, "age": 50, "sex": "male"}, "expected": 92, "tolerance": 0.5},
        {"inputs": {"creat": 60, "age": 16, "sex": "male"}, "expected": None},
        {"inputs": {"creat": 88.4, "age": 50, "sex": "male"}, "expected": 80, "tolerance": 0.5},
    ]
    results = engine.run_test_cases(EGFR_FORMULA, cases)
    assert [item["passed"] for item in results] == [True, True, False]


def test_preview_computes_flags_and_interpretation():
    snapshot = {
        "preview_drafts": True,
        "parameters": [
            {
                "code": "creat",
                "name": "Creatinine",
                "unit": "umol/L",
                "display_order": 1,
                "result_type": "numeric",
                "ranges": [
                    _range(low=62, high=106, critical_low=None, critical_high=None, status="draft")
                ],
            },
            {
                "code": "egfr",
                "name": "eGFR",
                "unit": "mL/min/1.73m2",
                "display_order": 2,
                "result_type": "calculated",
                "formula": EGFR_FORMULA,
                "ranges": [
                    _range(low=90, high=None, critical_low=None, critical_high=None, status="draft")
                ],
            },
        ],
        "rules": [
            {
                "rule_order": 1,
                "condition": "egfr < 60",
                "text": "Reduced eGFR",
                "severity": "abnormal",
            }
        ],
    }
    result = engine.preview(snapshot, 70, "male", {"creat": 176.8})
    rows = {row["code"]: row for row in result["parameters"]}
    assert rows["creat"]["flag"] == "high"
    assert rows["egfr"]["value"] == 35 and rows["egfr"]["flag"] == "low"
    assert result["interpretations"] == [{"text": "Reduced eGFR", "severity": "abnormal"}]


# --- pregnancy (UAT round 2) ------------------------------------------------------------


def test_pregnancy_applies_to_females_in_the_age_band_only():
    assert engine.PREGNANCY_AGE_BAND == (12, 55)
    assert engine.pregnancy_applicable("female", 12) and engine.pregnancy_applicable("female", 55)
    assert not engine.pregnancy_applicable("female", 11)
    assert not engine.pregnancy_applicable("female", 56)
    assert not engine.pregnancy_applicable("female", None)
    assert not engine.pregnancy_applicable("male", 30)
    assert not engine.pregnancy_applicable("unknown", 30)


def test_pregnancy_sensitive_tests():
    plain = {"code": "a", "ranges": [{"sex": "female", "status": "approved"}]}
    ranged = {
        "code": "b",
        "ranges": [{"sex": "female", "condition": "pregnant", "status": "approved"}],
    }
    draft_range = {
        "code": "c",
        "ranges": [{"sex": "female", "condition": "pregnant", "status": "draft"}],
    }
    formula = {"code": "d", "formula": {"expression": "a * (2 if pregnant else 1)"}}
    applicability = {"code": "e", "formula": {"expression": "a", "applicability": "not pregnant"}}
    assert not engine.parameter_pregnancy_sensitive(plain)
    assert engine.parameter_pregnancy_sensitive(ranged)
    assert not engine.parameter_pregnancy_sensitive(draft_range)
    assert engine.parameter_pregnancy_sensitive(formula)
    assert engine.parameter_pregnancy_sensitive(applicability)
    assert engine.pregnancy_sensitive({"parameters": [plain, formula]})
    assert not engine.pregnancy_sensitive({"parameters": [plain]})
    assert not engine.pregnancy_sensitive({"parameters": [{**ranged, "is_active": False}]})
    assert not engine.pregnancy_sensitive(None)


def test_pregnant_formula_variable_follows_the_status():
    formula = {"expression": "a * (2 if pregnant else 1)", "inputs": ["a"]}
    yes = engine.context_variables(30, "female", condition="pregnant")
    no = engine.context_variables(30, "female", condition=None)
    unknown = engine.context_variables(30, "female", pregnancy_known=False)
    male = engine.context_variables(30, "male", pregnancy_known=False)
    assert engine.compute_formula(formula, {"a": 3}, yes)["value"] == 6
    assert engine.compute_formula(formula, {"a": 3}, no)["value"] == 3
    assert engine.compute_formula(formula, {"a": 3}, male)["value"] == 3
    waiting = engine.compute_formula(formula, {"a": 3}, unknown)
    assert waiting["status"] == "awaiting_inputs" and waiting["missing"] == ["pregnancy status"]
