"""Manage investigator accounts from the command line (bootstrap the first administrator, emergencies).

Run from backend/ against the configured DATABASE_URL:

    .venv/bin/python -m scripts.manage_users list
    .venv/bin/python -m scripts.manage_users create --username jdoe --full-name "J. Doe" --role admin
    .venv/bin/python -m scripts.manage_users set-password --username jdoe
    .venv/bin/python -m scripts.manage_users unlock --username jdoe
    .venv/bin/python -m scripts.manage_users reset-mfa --username jdoe
    .venv/bin/python -m scripts.manage_users deactivate --username jdoe
    .venv/bin/python -m scripts.manage_users revoke-sessions --username jdoe

Passwords are read with a hidden prompt (or from stdin with --password-stdin, for automation); they are
never accepted as command-line arguments, which would leak into shell history and process lists.
New and reset passwords are temporary: the user must change them at the next sign-in.
"""
from __future__ import annotations

import argparse
import getpass
import sys

import re

from sqlalchemy import func, select

from app import auth_service as svc
from app.data.seed_db import hash_password
from app.database import SessionLocal, create_tables, engine
from app.migrations import apply_migrations
from app.models import AuthUser
from app.permissions import ROLES
from app.schemas import _USERNAME_PATTERN


def _read_password(args: argparse.Namespace, username: str) -> str:
    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\n")
    else:
        password = getpass.getpass("Temporary password: ")
        if getpass.getpass("Repeat password: ") != password:
            raise SystemExit("Passwords do not match.")
    problem = svc.password_policy_error(password, username)
    if problem:
        raise SystemExit(problem)
    return password


def _find(db, username: str) -> AuthUser:
    user = db.scalar(select(AuthUser).where(func.lower(AuthUser.username) == username.lower()))
    if user is None:
        raise SystemExit(f"No such user: {username}")
    return user


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Manage CyberMule X accounts.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    create = sub.add_parser("create")
    create.add_argument("--username", required=True)
    create.add_argument("--full-name", required=True)
    create.add_argument("--role", required=True, choices=ROLES)
    create.add_argument("--password-stdin", action="store_true")
    for name in ("set-password", "unlock", "reset-mfa", "deactivate", "activate", "revoke-sessions"):
        p = sub.add_parser(name)
        p.add_argument("--username", required=True)
        if name == "set-password":
            p.add_argument("--password-stdin", action="store_true")
    args = parser.parse_args(argv)

    create_tables()
    apply_migrations(engine)
    with SessionLocal() as db:
        if args.command == "list":
            for u in db.scalars(select(AuthUser).order_by(AuthUser.username)):
                flags = [f for f, on in (("inactive", not u.is_active), ("locked", svc.is_locked(u)),
                                         ("mfa", u.mfa_enabled), ("must-change-password", u.must_change_password)) if on]
                print(f"{u.id:>4}  {u.username:<24} {u.role:<18} {' '.join(flags)}")
            return 0
        if args.command == "create":
            username = args.username.strip().lower()
            full_name = args.full_name.strip()
            # Same rules as the admin API (app/schemas.py AdminUserCreate); PostgreSQL enforces column widths.
            if not re.fullmatch(_USERNAME_PATTERN, username):
                raise SystemExit("Username must be 3-64 characters: lowercase letters, digits, . _ - (starting with a letter or digit).")
            if not 1 <= len(full_name) <= 120:
                raise SystemExit("Full name must be 1-120 characters.")
            if db.scalar(select(AuthUser).where(func.lower(AuthUser.username) == username)) is not None:
                raise SystemExit("Username already exists.")
            user = AuthUser(username=username, full_name=full_name, role=args.role,
                            password_hash=hash_password(_read_password(args, username)),
                            is_active=True, must_change_password=True, token_version=0, failed_login_count=0, mfa_enabled=False)
            db.add(user)
            db.flush()
            svc.record_event(db, svc.USER_CREATED, "success", user=user, detail=f"role={args.role} (cli)")
            db.commit()
            print(f"Created {username} ({args.role}); the password must be changed at first sign-in.")
            return 0
        user = _find(db, args.username)
        if args.command == "set-password":
            user.password_hash = hash_password(_read_password(args, user.username))
            user.must_change_password = True
            user.password_changed_at = svc.utcnow()
            svc.unlock(user)
            svc.revoke_all_sessions(db, user, "password_reset")
            svc.record_event(db, svc.PASSWORD_RESET, "success", user=user, detail="cli")
        elif args.command == "unlock":
            svc.unlock(user)
            svc.record_event(db, svc.ACCOUNT_UNLOCKED, "success", user=user, detail="cli")
        elif args.command == "reset-mfa":
            svc.clear_mfa(db, user)
            svc.revoke_all_sessions(db, user, "mfa_reset")
            svc.record_event(db, svc.MFA_RESET, "success", user=user, detail="cli")
        elif args.command in ("deactivate", "activate"):
            user.is_active = args.command == "activate"
            if not user.is_active:
                svc.revoke_all_sessions(db, user, "deactivated")
            svc.record_event(db, svc.USER_UPDATED, "success", user=user, detail=f"{args.command}d (cli)")
        elif args.command == "revoke-sessions":
            svc.revoke_all_sessions(db, user, "admin_revoked")
            svc.record_event(db, svc.ALL_SESSIONS_REVOKED, "success", user=user, detail="cli")
        db.commit()
        print(f"{args.command}: done for {user.username}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
