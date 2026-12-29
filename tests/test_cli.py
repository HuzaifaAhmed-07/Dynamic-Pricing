import pytest

from pricing import cli

DOCUMENTED = "scrape clean features train optimize all".split()


def test_help_lists_every_command(capsys):
    with pytest.raises(SystemExit) as stop:
        cli.main(["--help"])
    assert stop.value.code == 0
    lines = capsys.readouterr().out.splitlines()
    # Commands are indented by exactly four spaces; long names put their help on the next line.
    listed = [x.split()[0] for x in lines if x.startswith("    ") and not x.startswith("     ")]
    assert listed == DOCUMENTED


def test_unknown_command_is_rejected():
    with pytest.raises(SystemExit) as stop:
        cli.main(["nonsense"])
    assert stop.value.code == 2


def test_all_runs_steps_in_order(monkeypatch):
    calls = []
    fakes = {n: cli.Command("x", lambda n=n: calls.append(n)) for n in cli.COMMANDS}
    monkeypatch.setattr(cli, "COMMANDS", fakes)
    assert cli.main(["all"]) == 0
    assert calls == DOCUMENTED[:-1]
