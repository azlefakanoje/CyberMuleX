from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class AuthUser(Base):
    """Investigator / SOC analyst login account."""

    __tablename__ = "auth_users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="investigator")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class CustomerUser(Base):
    """Synthetic bank customer."""

    __tablename__ = "users"

    user_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(160), nullable=False)
    home_city: Mapped[str] = mapped_column(String(80), nullable=False)
    home_country: Mapped[str] = mapped_column(String(8), nullable=False, default="IN")
    kyc_tier: Mapped[str] = mapped_column(String(20), nullable=False, default="FULL")
    account_age_days: Mapped[int] = mapped_column(Integer, nullable=False)
    is_compromised_seed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    accounts: Mapped[list["Account"]] = relationship(back_populates="user")


class Account(Base):
    """Synthetic bank account."""

    __tablename__ = "accounts"

    account_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id"), nullable=False, index=True)
    account_type: Mapped[str] = mapped_column(String(32), nullable=False)
    opened_date: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    home_city: Mapped[str] = mapped_column(String(80), nullable=False)
    avg_monthly_tx: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    avg_tx_amount: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    balance: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    is_mule_label: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    is_victim_label: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    mule_network_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, index=True)
    mule_probability: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    risk_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ACTIVE")

    user: Mapped["CustomerUser"] = relationship(back_populates="accounts")


class Device(Base):
    """Client device fingerprint used for logins and transactions."""

    __tablename__ = "devices"

    device_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("users.user_id"), nullable=True, index=True
    )
    device_fingerprint: Mapped[str] = mapped_column(String(128), nullable=False)
    os: Mapped[str] = mapped_column(String(64), nullable=False)
    browser: Mapped[str] = mapped_column(String(64), nullable=False)
    is_trusted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_attacker_device: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class IPAddress(Base):
    """Observed IP address metadata."""

    __tablename__ = "ips"

    ip_address: Mapped[str] = mapped_column(String(45), primary_key=True)
    city: Mapped[str] = mapped_column(String(80), nullable=False)
    country: Mapped[str] = mapped_column(String(8), nullable=False)
    asn: Mapped[str] = mapped_column(String(32), nullable=False)
    is_vpn_or_proxy: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    ip_reputation_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)


class LoginEvent(Base):
    """Account login attempt event."""

    __tablename__ = "logins"

    login_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id"), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(
        ForeignKey("accounts.account_id"), nullable=False, index=True
    )
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id"), nullable=False)
    ip_address: Mapped[str] = mapped_column(ForeignKey("ips.ip_address"), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    location_city: Mapped[str] = mapped_column(String(80), nullable=False)
    location_country: Mapped[str] = mapped_column(String(8), nullable=False, default="IN")
    login_hour: Mapped[int] = mapped_column(Integer, nullable=False)
    is_new_device: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_unknown_ip: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_unusual_location: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    auth_result: Mapped[str] = mapped_column(String(24), nullable=False, default="SUCCESS")
    mfa_used: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    failed_attempts_before: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_attack_label: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    anomaly_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    is_anomaly_flag: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    case_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, index=True)


class AccountChange(Base):
    """Sensitive account setting change (email, phone, OTP, limit)."""

    __tablename__ = "account_changes"

    change_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id"), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(
        ForeignKey("accounts.account_id"), nullable=False, index=True
    )
    login_id: Mapped[Optional[str]] = mapped_column(ForeignKey("logins.login_id"), nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    change_type: Mapped[str] = mapped_column(String(48), nullable=False)
    old_value: Mapped[str] = mapped_column(String(160), nullable=False)
    new_value: Mapped[str] = mapped_column(String(160), nullable=False)
    case_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, index=True)


class Beneficiary(Base):
    """Saved transfer beneficiary attached to an account."""

    __tablename__ = "beneficiaries"

    beneficiary_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    owner_account_id: Mapped[str] = mapped_column(
        ForeignKey("accounts.account_id"), nullable=False, index=True
    )
    target_account_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    beneficiary_name: Mapped[str] = mapped_column(String(120), nullable=False)
    bank_name: Mapped[str] = mapped_column(String(80), nullable=False)
    added_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    is_newly_added: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_mule_linked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    case_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, index=True)


class Transaction(Base):
    """Financial transfer between accounts."""

    __tablename__ = "transactions"

    tx_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    sender_account_id: Mapped[str] = mapped_column(
        ForeignKey("accounts.account_id"), nullable=False, index=True
    )
    receiver_account_id: Mapped[str] = mapped_column(
        ForeignKey("accounts.account_id"), nullable=False, index=True
    )
    beneficiary_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("beneficiaries.beneficiary_id"), nullable=True
    )
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="INR")
    timestamp: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    channel: Mapped[str] = mapped_column(String(24), nullable=False)
    device_id: Mapped[Optional[str]] = mapped_column(ForeignKey("devices.device_id"), nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(ForeignKey("ips.ip_address"), nullable=True)
    is_unauthorized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_mule_hop: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_circular: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    hop_number: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    case_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, index=True)


class Case(Base):
    """Investigation case combining cyber, financial and network evidence."""

    __tablename__ = "cases"

    case_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    scenario: Mapped[str] = mapped_column(String(120), nullable=False)
    victim_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.user_id"), nullable=False, index=True
    )
    primary_account_id: Mapped[str] = mapped_column(
        ForeignKey("accounts.account_id"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="OPEN", index=True)
    severity: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    cyber_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    financial_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    network_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    risk_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, index=True)
    recommended_action: Mapped[str] = mapped_column(String(48), nullable=False)
    current_action: Mapped[str] = mapped_column(String(48), nullable=False)
    total_amount: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    mule_network_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    opened_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    is_demo_case: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    shap_reasons_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    anomaly_details_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    attack_chain_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    events: Mapped[list["CaseEvent"]] = relationship(
        back_populates="case", cascade="all, delete-orphan", order_by="CaseEvent.seq_order"
    )
    responses: Mapped[list["ResponseAction"]] = relationship(
        back_populates="case", cascade="all, delete-orphan", order_by="ResponseAction.created_at.desc()"
    )


class CaseEvent(Base):
    """Forensic timeline event belonging to an investigation case."""

    __tablename__ = "case_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[str] = mapped_column(
        ForeignKey("cases.case_id", ondelete="CASCADE"), nullable=False, index=True
    )
    seq_order: Mapped[int] = mapped_column(Integer, nullable=False)
    stage: Mapped[str] = mapped_column(String(48), nullable=False)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(24), nullable=False, default="INFO")
    metadata_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    case: Mapped["Case"] = relationship(back_populates="events")


class ResponseAction(Base):
    """Simulated response action recorded for an investigation case."""

    __tablename__ = "response_actions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[str] = mapped_column(
        ForeignKey("cases.case_id", ondelete="CASCADE"), nullable=False, index=True
    )
    action: Mapped[str] = mapped_column(String(48), nullable=False)
    previous_action: Mapped[str] = mapped_column(String(48), nullable=False)
    actor_username: Mapped[str] = mapped_column(String(64), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    case: Mapped["Case"] = relationship(back_populates="responses")


class CaseNote(Base):
    """Investigator note on a case (Phase 5 workflow). Body is free text written by an analyst."""

    __tablename__ = "case_notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[str] = mapped_column(
        ForeignKey("cases.case_id", ondelete="CASCADE"), nullable=False, index=True
    )
    author_id: Mapped[int] = mapped_column(ForeignKey("auth_users.id"), nullable=False, index=True)
    author_username: Mapped[str] = mapped_column(String(64), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)  # naive UTC

    author: Mapped["AuthUser"] = relationship()


class CaseActivity(Base):
    """Audit trail of investigation activity on a case (status changes, notes added)."""

    __tablename__ = "case_activities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[str] = mapped_column(
        ForeignKey("cases.case_id", ondelete="CASCADE"), nullable=False, index=True
    )
    activity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[int] = mapped_column(ForeignKey("auth_users.id"), nullable=False, index=True)
    actor_username: Mapped[str] = mapped_column(String(64), nullable=False)
    from_status: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    to_status: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    note_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("case_notes.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)  # naive UTC

    actor: Mapped["AuthUser"] = relationship()


class ModelRun(Base):
    """Persisted ML model training and evaluation metrics."""

    __tablename__ = "model_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    run_type: Mapped[str] = mapped_column(String(32), nullable=False)
    precision: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    recall: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    f1: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    roc_auc: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    pr_auc: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    confusion_matrix_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    feature_importances_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    metrics_extra_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    trained_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    is_selected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
