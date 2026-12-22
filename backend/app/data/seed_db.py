from __future__ import annotations

import logging
from datetime import datetime
from typing import Dict

import bcrypt
import pandas as pd
from sqlalchemy.orm import Session

from app.config import DATA_DIR, settings
from app.data.generator import SyntheticDataset, generate_synthetic_data
from app.database import ACTIVE_DB_BACKEND, SessionLocal, create_tables
from app.models import (
    Account,
    AccountChange,
    AuthUser,
    Beneficiary,
    Case,
    CustomerUser,
    Device,
    IPAddress,
    LoginEvent,
    Transaction,
)

logger = logging.getLogger("cybermulex.seed")


def hash_password(plain_password: str) -> str:
    return bcrypt.hashpw(plain_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def _to_py_dt(value: object) -> datetime:
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    if isinstance(value, datetime):
        return value
    return pd.to_datetime(value).to_pydatetime()


def ensure_demo_investigator(db: Session) -> None:
    if not settings.seed_demo_investigator:
        return
    existing = (
        db.query(AuthUser)
        .filter(AuthUser.username == settings.demo_investigator_username)
        .first()
    )
    if existing is None:
        db.add(
            AuthUser(
                username=settings.demo_investigator_username,
                full_name=settings.demo_investigator_name,
                password_hash=hash_password(settings.demo_investigator_password),
                role="lead_investigator",
            )
        )
        db.commit()


def seed_database(
    db: Session,
    seed: int = settings.random_seed,
    force_reset: bool = False,
) -> Dict[str, int]:
    """Generate synthetic data and persist all base tables into the database."""
    existing_users = db.query(CustomerUser).count()
    if existing_users > 0 and not force_reset:
        ensure_demo_investigator(db)
        return _table_counts(db)

    if force_reset:
        # Clear dependent rows in reverse FK order
        for model in [
            Case,
            Transaction,
            Beneficiary,
            AccountChange,
            LoginEvent,
            Device,
            IPAddress,
            Account,
            CustomerUser,
        ]:
            db.query(model).delete()
        db.commit()

    dataset: SyntheticDataset = generate_synthetic_data(seed=seed, save_dir=DATA_DIR)

    db.bulk_insert_mappings(
        CustomerUser,
        dataset.users.to_dict(orient="records"),
    )

    account_records = []
    for row in dataset.accounts.to_dict(orient="records"):
        row["opened_date"] = _to_py_dt(row["opened_date"])
        row["mule_probability"] = 0.0
        row["risk_score"] = 0.0
        account_records.append(row)
    db.bulk_insert_mappings(Account, account_records)

    device_records = []
    for row in dataset.devices.to_dict(orient="records"):
        row["first_seen_at"] = _to_py_dt(row["first_seen_at"])
        device_records.append(row)
    db.bulk_insert_mappings(Device, device_records)

    db.bulk_insert_mappings(IPAddress, dataset.ips.to_dict(orient="records"))

    login_records = []
    for row in dataset.logins.to_dict(orient="records"):
        row["timestamp"] = _to_py_dt(row["timestamp"])
        row["anomaly_score"] = 0.0
        row["is_anomaly_flag"] = False
        login_records.append(row)
    db.bulk_insert_mappings(LoginEvent, login_records)

    change_records = []
    for row in dataset.account_changes.to_dict(orient="records"):
        row["timestamp"] = _to_py_dt(row["timestamp"])
        change_records.append(row)
    db.bulk_insert_mappings(AccountChange, change_records)

    ben_records = []
    for row in dataset.beneficiaries.to_dict(orient="records"):
        row["added_at"] = _to_py_dt(row["added_at"])
        ben_records.append(row)
    db.bulk_insert_mappings(Beneficiary, ben_records)

    tx_records = []
    for row in dataset.transactions.to_dict(orient="records"):
        row["timestamp"] = _to_py_dt(row["timestamp"])
        tx_records.append(row)
    db.bulk_insert_mappings(Transaction, tx_records)

    db.commit()
    ensure_demo_investigator(db)
    return _table_counts(db)


def _table_counts(db: Session) -> Dict[str, int]:
    return {
        "auth_users": db.query(AuthUser).count(),
        "users": db.query(CustomerUser).count(),
        "accounts": db.query(Account).count(),
        "devices": db.query(Device).count(),
        "ips": db.query(IPAddress).count(),
        "logins": db.query(LoginEvent).count(),
        "account_changes": db.query(AccountChange).count(),
        "beneficiaries": db.query(Beneficiary).count(),
        "transactions": db.query(Transaction).count(),
    }


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
    create_tables()
    with SessionLocal() as db:
        counts = seed_database(db, seed=settings.random_seed, force_reset=True)
    print(f"DB Backend: {ACTIVE_DB_BACKEND}")
    print(f"Seeded CSVs saved to: {DATA_DIR}")
    print("Table counts:")
    for name, count in counts.items():
        print(f"  - {name}: {count}")

    # Verify demo case CMX-1024 records explicitly
    with SessionLocal() as db:
        cmx_txs = db.query(Transaction).filter(Transaction.case_id == "CMX-1024").all()
        cmx_direct = [t for t in cmx_txs if t.sender_account_id == "ACC-091"]
        total_direct = sum(t.amount for t in cmx_direct)
        cmx_login = db.query(LoginEvent).filter(LoginEvent.login_id == "LGN-1024").first()
        print("\nDemo Case CMX-1024 Check:")
        print(f"  - Unusual login: {cmx_login.login_id} at {cmx_login.timestamp} from {cmx_login.ip_address} ({cmx_login.location_city}, {cmx_login.location_country})")
        print(f"  - Direct unauthorized transfers from ACC-091: {len(cmx_direct)}, total = Rs {total_direct:,.2f}")
        print(f"  - Total CMX-1024 transactions (incl. mule hops & circular): {len(cmx_txs)}")


if __name__ == "__main__":
    main()
