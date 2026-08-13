from __future__ import annotations

from calculemus.lean.diagnostics import Severity, parse_diagnostics


def test_parses_a_simple_error():
    out = "Main.lean:12:34: error: unknown identifier 'foo'"
    (diag,) = parse_diagnostics(out)
    assert diag.severity is Severity.ERROR
    assert (diag.file, diag.line, diag.column) == ("Main.lean", 12, 34)
    assert diag.message == "unknown identifier 'foo'"


def test_parses_windows_paths_despite_the_drive_letter_colon():
    out = r"C:\Users\me\ws\scratch\Cand_ab12.lean:3:0: error: unexpected token"
    (diag,) = parse_diagnostics(out)
    assert diag.file == r"C:\Users\me\ws\scratch\Cand_ab12.lean"
    assert (diag.line, diag.column) == (3, 0)


def test_continuation_lines_join_the_previous_diagnostic():
    out = (
        "Main.lean:5:2: error: type mismatch\n"
        "  h : a = b\n"
        "has type\n"
        "  Prop\n"
        "Main.lean:9:0: warning: unused variable `x`"
    )
    error, warning = parse_diagnostics(out)
    assert "has type" in error.message
    assert "Prop" in error.message
    assert warning.severity is Severity.WARNING
    assert warning.line == 9


def test_detects_the_sorry_warning():
    out = "Main.lean:4:0: warning: declaration uses 'sorry'"
    (diag,) = parse_diagnostics(out)
    assert diag.is_sorry_warning
    assert not diag.is_error


def test_curly_quoted_sorry_warning_is_also_detected():
    out = "Main.lean:4:0: warning: declaration uses \u2018sorry\u2019"
    (diag,) = parse_diagnostics(out)
    assert diag.is_sorry_warning


def test_positionless_lake_errors_are_captured():
    (diag,) = parse_diagnostics("error: no such file or directory")
    assert diag.severity is Severity.ERROR
    assert diag.file == ""
    assert "no such file" in diag.message


def test_information_severity_is_parsed():
    out = "Main.lean:6:0: information: 'foo' depends on axioms: [propext]"
    (diag,) = parse_diagnostics(out)
    assert diag.severity is Severity.INFO


def test_empty_output_yields_nothing():
    assert parse_diagnostics("") == []
