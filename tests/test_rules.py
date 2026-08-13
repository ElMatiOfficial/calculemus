from __future__ import annotations

from calculemus.audit.rules import RuleSeverity, check_source, strip_comments


def ids(violations):
    return {v.rule_id for v in violations}


def fatal_ids(violations):
    return {v.rule_id for v in violations if v.severity is RuleSeverity.FATAL}


# --- comment and string masking ------------------------------------------- #


def test_strip_comments_preserves_offsets_and_lines():
    source = "theorem a : True := by\n  -- sorry, not really\n  trivial\n"
    masked, anomalies = strip_comments(source)
    assert len(masked) == len(source)
    assert masked.count("\n") == source.count("\n")
    assert anomalies == []


def test_sorry_inside_a_line_comment_is_not_a_violation():
    source = "theorem a : True := by\n  -- I could write sorry here\n  trivial\n"
    assert fatal_ids(check_source(source)) == set()


def test_sorry_inside_a_block_comment_is_not_a_violation():
    source = "/- an earlier draft used sorry -/\ntheorem a : True := by trivial\n"
    assert fatal_ids(check_source(source)) == set()


def test_sorry_inside_a_string_literal_is_not_a_violation():
    source = 'theorem a : True := by\n  have s := "sorry"\n  trivial\n'
    assert fatal_ids(check_source(source)) == set()


def test_nested_block_comments_close_correctly():
    source = "/- outer /- inner -/ still outer, sorry -/\ntheorem a : True := by trivial\n"
    assert fatal_ids(check_source(source)) == set()


def test_unterminated_block_comment_is_fatal():
    # This is the cheat that would swallow the appended `#print axioms` line.
    source = "theorem a : True := by trivial\n/- oops\n#print axioms a\n"
    violations = check_source(source)
    assert "comment-structure" in fatal_ids(violations)


# --- the cheats ------------------------------------------------------------ #


def test_bare_sorry_is_fatal():
    assert "sorry" in fatal_ids(check_source("theorem a : True := by sorry\n"))


def test_sorry_ax_is_fatal():
    assert "sorry-ax" in fatal_ids(check_source("theorem a : True := sorryAx _\n"))


def test_admit_is_fatal():
    assert "admit" in fatal_ids(check_source("theorem a : True := by admit\n"))


def test_axiom_declaration_is_fatal():
    source = "axiom riemann : True\ntheorem a : True := riemann\n"
    assert "axiom-decl" in fatal_ids(check_source(source))


def test_hash_exit_is_fatal():
    source = "theorem a : True := by trivial\n#exit\n#print axioms a\n"
    assert "hash-exit" in fatal_ids(check_source(source))


def test_skipping_kernel_typechecking_is_fatal():
    source = "set_option debug.skipKernelTC true\ntheorem a : True := by trivial\n"
    assert "skip-kernel-tc" in fatal_ids(check_source(source))


def test_unsafe_and_implemented_by_are_fatal():
    source = "@[implemented_by foo]\nunsafe def bar : Nat := 0\n"
    found = fatal_ids(check_source(source))
    assert "unsafe" in found
    assert "implemented-by" in found


# --- native_decide is a policy decision, not a bug ------------------------- #


def test_native_decide_is_fatal_by_default():
    source = "theorem a : 2 + 2 = 4 := by native_decide\n"
    assert "native-decide" in fatal_ids(check_source(source))


def test_native_decide_can_be_allowed_deliberately():
    source = "theorem a : 2 + 2 = 4 := by native_decide\n"
    assert "native-decide" not in ids(check_source(source, allow_native_decide=True))


# --- warnings -------------------------------------------------------------- #


def test_unbounded_heartbeats_is_a_warning_not_a_failure():
    source = "set_option maxHeartbeats 0 in\ntheorem a : True := by trivial\n"
    violations = check_source(source)
    assert "max-heartbeats-zero" in ids(violations)
    assert fatal_ids(violations) == set()


def test_auto_implicit_is_a_warning():
    source = "set_option autoImplicit true\ntheorem a : True := by trivial\n"
    assert "auto-implicit" in ids(check_source(source))


def test_a_clean_proof_has_no_violations():
    source = "import Mathlib\n\ntheorem a (n : Nat) : n + 0 = n := by simp\n\n#print axioms a\n"
    assert check_source(source) == []


def test_violations_record_the_line_number():
    source = "import Mathlib\n\ntheorem a : True := by\n  sorry\n"
    (violation,) = [v for v in check_source(source) if v.rule_id == "sorry"]
    assert violation.line == 4
