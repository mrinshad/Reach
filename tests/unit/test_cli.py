"""Unit tests for the unified Reach CLI (`reach/cli.py`)."""

from unittest.mock import patch

from reach import cli


def test_cli_crawl_dry_run(capsys):
    rc = cli.main(["crawl", "infopark", "--dry-run"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "source='infopark'" in out

    rc2 = cli.main(["crawl", "linkedin_posts", "--query", "Python", "--dry-run"])
    assert rc2 == 0
    assert "source='linkedin_posts'" in capsys.readouterr().out


def test_cli_apply_dry_run(capsys):
    rc = cli.main(["apply", "--platform", "easy_apply", "--ids", "job1", "job2", "--dry-run"])
    assert rc == 0
    assert "2 job(s)" in capsys.readouterr().out


def test_cli_pipeline_dry_run(capsys):
    rc = cli.main(["pipeline", "--chunk-size", "5", "--dry-run"])
    assert rc == 0
    assert "[DRY RUN] Pipeline quota=" in capsys.readouterr().out


def test_cli_login_dispatch():
    with patch("reach.track.health.run_interactive_login") as mock_login:
        rc = cli.main(["login", "gmail"])
    assert rc == 0
    mock_login.assert_called_once_with("gmail")


def test_cli_answer_questions_dry_run(capsys):
    rc = cli.main(["answer-questions", "--limit", "3", "--feed-first", "--dry-run"])
    assert rc == 0
    assert "Summary:" in capsys.readouterr().out


def test_cli_maintenance_db_check(capsys):
    rc = cli.main(["maintenance", "db-check"])
    assert rc == 0
    assert "Stage mismatches: 0" in capsys.readouterr().out
