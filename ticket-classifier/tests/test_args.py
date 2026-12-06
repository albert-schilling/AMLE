from pathlib import Path

import pytest

from ticket_classifier.cli.args import KbIndexArgs, ResumeArgs, RunArgs, parse_args


def test_run_with_tickets_file():
    assert parse_args(["run", "t.json"]) == RunArgs(tickets=Path("t.json"))


def test_run_without_tickets_file():
    assert parse_args(["run"]) == RunArgs(tickets=None)


@pytest.mark.parametrize(
    ("flag", "approved"), [("--approve", True), ("--decline", False)]
)
def test_resume_builds_the_answer(flag, approved):
    assert parse_args(["resume", "T-1", flag, "--note", "ok"]) == ResumeArgs(
        ticket_id="T-1",
        answer={"approved": approved, "note": "ok", "refund_approved": False},
    )


def test_resume_can_approve_the_refunds():
    args = parse_args(["resume", "T-1", "--decline", "--approve-refund"])

    assert isinstance(args, ResumeArgs)
    assert args.answer == {"approved": False, "note": "", "refund_approved": True}


def test_resume_takes_a_refund_the_reviewer_enters():
    args = parse_args(["resume", "T-1", "--decline", "--refund", "ORD-1", "20.5"])

    assert isinstance(args, ResumeArgs)
    assert args.answer["refund"] == {"order_id": "ORD-1", "amount": 20.5}


@pytest.mark.parametrize("amount", ["0", "-5", "twenty"])
def test_resume_rejects_a_refund_without_a_positive_amount(amount, capsys):
    with pytest.raises(SystemExit) as exit:
        parse_args(["resume", "T-1", "--decline", "--refund", "ORD-1", amount])

    assert exit.value.code == 2


def test_kb_index():
    assert parse_args(["kb-index"]) == KbIndexArgs()


def test_kb_eval_skips_overlaps_not_smaller_than_the_size():
    args = parse_args(["kb-eval", "--sizes", "10", "20", "--overlaps", "0", "10"])

    assert args.chunk_settings == [(10, 0), (20, 0), (20, 10)]


def test_kb_eval_takes_thresholds():
    args = parse_args(["kb-eval", "--thresholds", "0.6", "-0.1"])

    assert args.thresholds == [0.6, -0.1]


@pytest.mark.parametrize(
    "argv",
    [
        [],  # no subcommand
        ["resume", "T-1"],  # no decision
        ["resume", "T-1", "--approve", "--decline"],
        ["run", "--approve"],
        ["kb-index", "extra"],
        ["kb-eval", "--sizes", "0"],
        ["kb-eval", "--overlaps", "-1"],
        ["kb-eval", "--thresholds", "1.5"],
        ["kb-eval", "--sizes", "10", "--overlaps", "10"],  # nothing left to compare
    ],
)
def test_invalid_arguments_exit_with_code_2(argv):
    with pytest.raises(SystemExit) as raised:
        parse_args(argv)

    assert raised.value.code == 2
