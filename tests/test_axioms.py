from __future__ import annotations

from calculemus.audit.axioms import parse_axiom_report


def test_parses_the_standard_three():
    text = "'add_zero_eq' depends on axioms: [propext, Classical.choice, Quot.sound]"
    report = parse_axiom_report(text)
    assert report.found
    assert report.declaration == "add_zero_eq"
    assert report.axioms == ("propext", "Classical.choice", "Quot.sound")
    assert report.unexpected() == ()
    assert not report.uses_sorry


def test_parses_the_no_axioms_form():
    report = parse_axiom_report("'triv' does not depend on any axioms")
    assert report.found
    assert report.axioms == ()
    assert report.unexpected() == ()


def test_detects_sorry_ax():
    report = parse_axiom_report("'foo' depends on axioms: [propext, sorryAx]")
    assert report.uses_sorry
    assert "sorryAx" in report.unexpected()


def test_detects_compiler_trusting_axioms():
    report = parse_axiom_report("'foo' depends on axioms: [Lean.ofReduceBool]")
    assert report.trusts_compiler
    assert report.unexpected() == ("Lean.ofReduceBool",)


def test_missing_report_is_reported_as_missing():
    report = parse_axiom_report("nothing to see here")
    assert not report.found
    assert report.describe().startswith("no axiom report")


def test_report_for_a_different_declaration_does_not_count():
    # A model that appends `#print axioms trivial_lemma` must not get credit
    # for the theorem it was actually asked to prove.
    text = "'some_other_lemma' depends on axioms: [propext]"
    assert not parse_axiom_report(text, declaration="add_zero_eq").found


def test_the_right_declaration_is_selected_among_several():
    text = (
        "'helper' depends on axioms: [propext]\n"
        "'target' depends on axioms: [propext, Classical.choice]"
    )
    report = parse_axiom_report(text, declaration="target")
    assert report.axioms == ("propext", "Classical.choice")


def test_the_last_matching_report_wins():
    text = "'target' depends on axioms: [untrusted]\n'target' does not depend on any axioms"
    report = parse_axiom_report(text, declaration="target")
    assert report.found
    assert report.axioms == ()


def test_mixed_report_forms_keep_compiler_output_order():
    text = "'earlier' depends on axioms: [untrusted]\n'later' does not depend on any axioms"
    report = parse_axiom_report(text)
    assert report.declaration == "later"
    assert report.axioms == ()


def test_declaration_name_may_end_in_an_apostrophe():
    report = parse_axiom_report("'Namespace.map_id'' does not depend on any axioms")
    assert report.found
    assert report.declaration == "Namespace.map_id'"
    assert report.axioms == ()
