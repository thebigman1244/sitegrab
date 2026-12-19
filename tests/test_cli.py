import io

import pytest

from sitegrab import cli


def terminal(monkeypatch, answers):
    stream = io.StringIO(answers)
    monkeypatch.setattr(stream, "isatty", lambda: True)
    monkeypatch.setattr(cli.sys, "stdin", stream)


def test_simple(monkeypatch):
    terminal(monkeypatch, "bad input\nftp://example.org\nhttps://host:bad\n example.org/docs?a=1&b=2 \n")
    configs = []
    monkeypatch.setattr(cli, "run_grab", lambda args: configs.append(cli._config(args)) or 0)
    assert cli.main([]) == 0
    cfg, = configs
    assert cfg.start_url == "https://example.org/docs?a=1&b=2"
    assert cfg.mode == "page"
    assert cfg.out_dir.name.startswith("example.org-")


@pytest.mark.parametrize("answer", ["", "\n"])
def test_cancel(monkeypatch, answer):
    terminal(monkeypatch, answer)
    assert cli.main([]) == 0


def test_noninteractive_help(monkeypatch, capsys):
    monkeypatch.setattr(cli.sys, "stdin", io.StringIO("example.com\n"))
    assert cli.main([]) == 0
    assert "usage:" in capsys.readouterr().out


@pytest.mark.parametrize("prefix", [[], ["grab"]])
def test_custom(monkeypatch, prefix):
    terminal(monkeypatch, "")
    monkeypatch.setattr(cli, "run_grab", lambda args: args.depth if args.mode == "site" else 0)
    assert cli.main([*prefix, "example.com", "--mode", "site", "--depth", "3"]) == 3
