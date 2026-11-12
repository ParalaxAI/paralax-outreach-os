from __future__ import annotations

from contextlib import contextmanager

import pytest
from sqlalchemy import select

from paralax import cli
from paralax.core import config
from paralax.db import session as db_session
from paralax.db.models import User
from paralax.web.auth import verify_password


@pytest.fixture
def patch_env(monkeypatch, factory):
    def apply(email: str, password: str) -> None:
        settings = config.Settings(admin_email=email, admin_password=password)
        monkeypatch.setattr(config, "get_settings", lambda: settings)

        @contextmanager
        def scope(f=None):  # type: ignore[no-untyped-def]
            s = factory()
            try:
                yield s
                s.commit()
            finally:
                s.close()

        monkeypatch.setattr(db_session, "session_scope", scope)

    return apply


def test_version(capsys) -> None:
    assert cli.main(["version"]) == 0
    assert capsys.readouterr().out.strip().startswith("0.1.0+")


@pytest.mark.parametrize(("email", "password"), [("", "secret-123"), ("a@b.test", "")])
def test_seed_admin_refuses_when_unset(patch_env, capsys, email, password) -> None:
    patch_env(email, password)
    assert cli.main(["seed-admin"]) == 2


def test_seed_admin_creates_then_updates_without_printing_password(patch_env, factory, capsys) -> None:
    patch_env("Boss@Paralax.test", "first-password-1")
    assert cli.main(["seed-admin"]) == 0
    out = capsys.readouterr()
    assert "created" in out.out and "first-password-1" not in out.out + out.err
    patch_env("boss@paralax.test", "second-password-2")
    assert cli.main(["seed-admin"]) == 0
    out = capsys.readouterr()
    assert "updated" in out.out and "second-password-2" not in out.out + out.err
    with factory() as s:
        user = s.scalars(select(User)).one()
        assert user.role == "admin" and user.email == "boss@paralax.test"
        assert verify_password(user.password_hash, "second-password-2")


def test_parser_web_defaults() -> None:
    args = cli.build_parser().parse_args(["web"])
    assert (args.host, args.port) == ("127.0.0.1", 8000)


def _answers(*values):  # type: ignore[no-untyped-def]
    it = iter(values)
    return lambda prompt="": next(it)


def test_set_password_at_a_hidden_prompt(patch_env, factory, capsys) -> None:
    patch_env("boss@paralax.test", "first-password-1")
    assert cli.main(["seed-admin"]) == 0
    capsys.readouterr()
    args = cli.build_parser().parse_args(["set-password", "Boss@Paralax.test"])
    assert cli._cmd_set_password(args, read_secret=_answers("brand-new-pass", "brand-new-pass")) == 0
    out = capsys.readouterr()
    assert "password set for boss@paralax.test" in out.out and "brand-new-pass" not in out.out + out.err
    with factory() as s:
        assert verify_password(s.scalars(select(User)).one().password_hash, "brand-new-pass")


@pytest.mark.parametrize(
    ("answers", "why"),
    [(("short", "short"), "too short"), (("long-enough-1", "different-2"), "differ")],
)
def test_set_password_refuses_bad_entries(patch_env, factory, capsys, answers, why) -> None:
    patch_env("boss@paralax.test", "first-password-1")
    assert cli.main(["seed-admin"]) == 0
    args = cli.build_parser().parse_args(["set-password", "boss@paralax.test"])
    assert cli._cmd_set_password(args, read_secret=_answers(*answers)) == 2
    assert why in capsys.readouterr().err
    with factory() as s:
        assert verify_password(s.scalars(select(User)).one().password_hash, "first-password-1")


def test_set_password_unknown_user(patch_env, capsys) -> None:
    patch_env("boss@paralax.test", "first-password-1")
    args = cli.build_parser().parse_args(["set-password", "nobody@paralax.test"])
    assert cli._cmd_set_password(args, read_secret=_answers("x" * 10, "x" * 10)) == 2
