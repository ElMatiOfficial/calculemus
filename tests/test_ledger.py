from __future__ import annotations

import json

import pytest

from calculemus.audit.certificate import Auditor, Verdict
from calculemus.errors import LedgerError
from calculemus.lean.runner import LeanRunner
from calculemus.ledger import Ledger

from .conftest import fake_process

AXIOMS_OK = (
    "x.lean:6:0: information: "
    "'add_zero_eq' depends on axioms: [propext, Classical.choice, Quot.sound]"
)


def make_certificate(config, problem, proof="by simp", stdout=AXIOMS_OK, exit_code=0):
    runner = LeanRunner(config, subprocess_runner=fake_process(stdout=stdout, exit_code=exit_code))
    result = runner.compile(problem.assemble(proof), stem=problem.id)
    return Auditor(config).audit(result, problem=problem, proof=proof)


def test_append_and_read_round_trip(config, problem):
    ledger = Ledger(config.ledger_path)
    certificate = make_certificate(config, problem)
    ledger.append(certificate)

    (stored,) = list(ledger.records())
    assert stored.problem_id == "add_zero"
    assert stored.verdict is Verdict.CERTIFIED
    assert stored.source == certificate.source


def test_the_ledger_is_append_only(config, problem):
    ledger = Ledger(config.ledger_path)
    ledger.append(make_certificate(config, problem))
    ledger.append(make_certificate(config, problem, proof="by ring"))
    assert len(list(ledger.records())) == 2


def test_reading_a_missing_ledger_yields_nothing(config):
    assert list(Ledger(config.ledger_path).records()) == []


def test_stats_counts_each_verdict(config, problem):
    ledger = Ledger(config.ledger_path)
    ledger.append(make_certificate(config, problem))
    ledger.append(make_certificate(config, problem, proof="by sorry"))
    ledger.append(make_certificate(config, problem, stdout="x.lean:1:0: error: boom", exit_code=1))
    stats = ledger.stats()
    assert (stats.total, stats.certified, stats.rejected, stats.failed) == (3, 1, 1, 1)
    assert stats.distinct_problems == 1


def test_latest_certified_keeps_only_certified_records(config, problem):
    ledger = Ledger(config.ledger_path)
    ledger.append(make_certificate(config, problem, proof="by sorry"))
    ledger.append(make_certificate(config, problem))
    assert set(ledger.latest_certified()) == {"add_zero"}


def test_integrity_passes_on_an_untouched_ledger(config, problem):
    ledger = Ledger(config.ledger_path)
    ledger.append(make_certificate(config, problem))
    assert ledger.check_integrity() == []


def test_integrity_catches_a_hand_edited_source(config, problem):
    """The obvious forgery: change the recorded proof, keep the verdict."""
    ledger = Ledger(config.ledger_path)
    ledger.append(make_certificate(config, problem))

    record = json.loads(ledger.path.read_text(encoding="utf-8").strip())
    record["source"] = record["source"].replace("by simp", "by sorry")
    ledger.path.write_text(json.dumps(record) + "\n", encoding="utf-8")

    problems = ledger.check_integrity()
    assert any("source hash mismatch" in p for p in problems)


def test_integrity_catches_a_swapped_statement(config, problem):
    ledger = Ledger(config.ledger_path)
    ledger.append(make_certificate(config, problem))

    record = json.loads(ledger.path.read_text(encoding="utf-8").strip())
    record["statement"] = "theorem riemann_hypothesis : True"
    ledger.path.write_text(json.dumps(record) + "\n", encoding="utf-8")

    problems = ledger.check_integrity()
    assert any("statement hash mismatch" in p for p in problems)


def test_a_corrupt_line_is_reported_with_its_number(config):
    ledger = Ledger(config.ledger_path)
    ledger.path.parent.mkdir(parents=True, exist_ok=True)
    ledger.path.write_text("{not json}\n", encoding="utf-8")
    with pytest.raises(LedgerError, match=":1:"):
        list(ledger.records())


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"verdict": "certified", "violations": ["not an object"]},
        {"verdict": "certified", "toolchain": []},
        {"verdict": "certified", "axioms": "sorryAx"},
        {"verdict": "certified", "reasons": [42]},
        {"verdict": "certified", "allowed_axioms": "propext"},
        {"verdict": "certified", "allow_native_decide": "yes"},
        {"schema_version": "two", "verdict": "certified"},
        {"schema_version": 2, "verdict": "certified"},
    ],
)
def test_structurally_invalid_records_are_reported_as_corrupt(config, payload):
    ledger = Ledger(config.ledger_path)
    ledger.path.parent.mkdir(parents=True, exist_ok=True)
    ledger.path.write_text(json.dumps(payload) + "\n", encoding="utf-8")

    with pytest.raises(LedgerError, match="corrupt record"):
        list(ledger.records())


def test_integrity_rejects_an_impossible_certified_record(config, problem):
    ledger = Ledger(config.ledger_path)
    certificate = make_certificate(config, problem)
    payload = certificate.to_dict()
    payload.update(
        {
            "compiled": False,
            "axioms": ["sorryAx"],
            "reasons": ["not actually accepted"],
        }
    )
    ledger.path.parent.mkdir(parents=True, exist_ok=True)
    ledger.path.write_text(json.dumps(payload) + "\n", encoding="utf-8")

    problems = ledger.check_integrity()
    assert any("successful compile" in item for item in problems)
    assert any("sorryAx" in item for item in problems)
    assert any("rejection reasons" in item for item in problems)


def test_integrity_checks_axioms_against_the_recorded_policy(config, problem):
    ledger = Ledger(config.ledger_path)
    payload = make_certificate(config, problem).to_dict()
    payload["axioms"] = ["myConvenientAxiom"]
    ledger.path.parent.mkdir(parents=True, exist_ok=True)
    ledger.path.write_text(json.dumps(payload) + "\n", encoding="utf-8")

    problems = ledger.check_integrity()
    assert any("outside its recorded axiom policy" in item for item in problems)


def test_integrity_flags_legacy_certificates_without_an_axiom_policy(config, problem):
    ledger = Ledger(config.ledger_path)
    payload = make_certificate(config, problem).to_dict()
    payload["schema_version"] = 1
    payload.pop("allowed_axioms")
    payload.pop("allow_native_decide")
    ledger.path.parent.mkdir(parents=True, exist_ok=True)
    ledger.path.write_text(json.dumps(payload) + "\n", encoding="utf-8")

    problems = ledger.check_integrity()
    assert any("does not state its axiom policy" in item for item in problems)
