from datetime import date as DateValue
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import JSON, BigInteger, Boolean, CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint, Index, LargeBinary, String, Text, UniqueConstraint, and_, case, create_engine, event, false, func, select, text, true
from sqlalchemy.orm import DeclarativeBase, Mapped, column_property, mapped_column, relationship, sessionmaker


MANUAL_SOURCE = "manual"
# Stored on accounts and transactions imported before the Teller connector was retired.
TELLER_SOURCE = "teller"
MANUAL_ENTRY_PREFIX = "manual:"


def now():
    return datetime.now(timezone.utc)


def new_id():
    return str(uuid4())


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    issuer: Mapped[str] = mapped_column(String(500))
    subject: Mapped[str] = mapped_column(String(255))
    email: Mapped[str | None] = mapped_column(String(320), index=True)
    name: Mapped[str] = mapped_column(String(160))
    needs_welcome_email: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    primary_currency: Mapped[str] = mapped_column(String(3), default="EUR", server_default="EUR")
    show_primary_currency: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    __table_args__ = (UniqueConstraint("issuer", "subject"),)


class LocalAccount(Base):
    __tablename__ = "local_accounts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    name: Mapped[str] = mapped_column(String(160))
    admin: Mapped[bool] = mapped_column(Boolean, default=False)
    must_change: Mapped[bool] = mapped_column(Boolean, default=False)
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    link_digest: Mapped[str | None] = mapped_column(String(64), unique=True)
    link_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Profile(Base):
    __tablename__ = "profiles"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    name: Mapped[str] = mapped_column(String(160))


class Viewer(Base):
    __tablename__ = "profile_viewers"
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    can_edit: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class NotificationPreferences(Base):
    __tablename__ = "notification_preferences"
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"), primary_key=True)
    digest_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    alerts_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    last_digest_on: Mapped[DateValue | None] = mapped_column(Date)
    sent_alerts: Mapped[list] = mapped_column(JSON, default=list)


class PushDevice(Base):
    __tablename__ = "push_devices"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"), index=True)
    ciphertext: Mapped[str] = mapped_column(Text)
    last_digest_on: Mapped[DateValue | None] = mapped_column(Date)
    sent_alerts: Mapped[list] = mapped_column(JSON, default=list)


class BrowserSession(Base):
    __tablename__ = "browser_sessions"
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    admin_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AccountEmail(Base):
    __tablename__ = "account_emails"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    recipient: Mapped[str] = mapped_column(String(320))
    welcome: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class InstanceSecret(Base):
    __tablename__ = "instance_secrets"
    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    ciphertext: Mapped[str] = mapped_column(Text)


class AIProvider(Base):
    __tablename__ = "ai_providers"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(16))
    base_url: Mapped[str] = mapped_column(String(500))
    models: Mapped[list[str]] = mapped_column(JSON)
    key_ciphertext: Mapped[str | None] = mapped_column(Text)


class AITaskSetting(Base):
    __tablename__ = "ai_task_settings"
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"), primary_key=True)
    task: Mapped[str] = mapped_column(String(40), primary_key=True)
    provider_id: Mapped[str | None] = mapped_column(String(36))
    model: Mapped[str | None] = mapped_column(String(160))
    consent: Mapped[str | None] = mapped_column(String(64))
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    error: Mapped[str | None] = mapped_column(String(200))


class AICategoryAssessment(Base):
    __tablename__ = "ai_category_assessments"
    transaction_id: Mapped[str] = mapped_column(ForeignKey("transactions.id", ondelete="CASCADE"), primary_key=True)
    policy: Mapped[str] = mapped_column(String(64))
    input_hash: Mapped[str] = mapped_column(String(64))
    category_id: Mapped[str | None] = mapped_column(String(36))


class ProfileCredentialFields:
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"), index=True)
    digest: Mapped[str] = mapped_column(String(64), unique=True)
    label: Mapped[str] = mapped_column(String(80))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class McpCredential(ProfileCredentialFields, Base):
    __tablename__ = "mcp_credentials"
    can_write: Mapped[bool] = mapped_column(default=False, server_default=false())


class ApiCredential(ProfileCredentialFields, Base):
    __tablename__ = "api_credentials"


class IntegrationUsage(Base):
    __tablename__ = "integration_usage"
    source: Mapped[str] = mapped_column(String(12), primary_key=True)
    credential_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    day: Mapped[DateValue] = mapped_column(Date, primary_key=True, index=True)
    calls: Mapped[int] = mapped_column(BigInteger)
    last_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class BankItem(Base):
    __tablename__ = "bank_items"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"), index=True)
    environment: Mapped[str] = mapped_column(String(12))
    provider_id: Mapped[str] = mapped_column(String(180))
    token_ciphertext: Mapped[str] = mapped_column(Text)
    institution: Mapped[str] = mapped_column(String(200))
    cursor: Mapped[str | None] = mapped_column(Text)
    categories_backfilled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    last_import_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_sync_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    status: Mapped[str] = mapped_column(String(32), default="queued")
    error_code: Mapped[str | None] = mapped_column(String(100))
    country: Mapped[str | None] = mapped_column(String(2))
    consent_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (UniqueConstraint("environment", "provider_id"), UniqueConstraint("profile_id", "id"))


class LinkSession(Base):
    __tablename__ = "link_sessions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"), index=True)
    token_ciphertext: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    item_id: Mapped[str | None] = mapped_column(ForeignKey("bank_items.id", ondelete="SET NULL"))
    reconnect_item_id: Mapped[str | None] = mapped_column(ForeignKey("bank_items.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(String(12), default="plaid", server_default="plaid")


class EnableBankingSettings(Base):
    __tablename__ = "enable_banking_settings"
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"), primary_key=True)
    application_id: Mapped[str] = mapped_column(String(36))
    key_ciphertext: Mapped[str] = mapped_column(Text)


class Account(Base):
    __tablename__ = "accounts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    profile_id: Mapped[str] = mapped_column(String(36))
    item_id: Mapped[str] = mapped_column(String(36))
    provider_id: Mapped[str] = mapped_column(String(180))
    name: Mapped[str] = mapped_column(String(200))
    nickname: Mapped[str | None] = mapped_column(String(120))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    mask: Mapped[str | None] = mapped_column(String(16))
    kind: Mapped[str] = mapped_column(String(40))
    provider_subtype: Mapped[str | None] = mapped_column(String(48))
    balance: Mapped[int | None] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(12))
    payoff_apr_bps: Mapped[int | None]
    payoff_minimum: Mapped[int | None] = mapped_column(BigInteger)
    provider_apr_bps: Mapped[int | None]
    provider_minimum: Mapped[int | None] = mapped_column(BigInteger)
    payoff_planned: Mapped[int | None] = mapped_column(BigInteger)
    payoff_excluded: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Where the account is held. Tax places that report local items only use it to decide what they include.
    country: Mapped[str | None] = mapped_column(String(2))
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "item_id"], ["bank_items.profile_id", "bank_items.id"], ondelete="CASCADE"),
        UniqueConstraint("item_id", "provider_id"),
        UniqueConstraint("profile_id", "id"),
    )


class AccountShare(Base):
    __tablename__ = "account_shares"
    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "account_id"], ["accounts.profile_id", "accounts.id"], ondelete="CASCADE"),
    )


class CardRewards(Base):
    __tablename__ = "card_rewards"
    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    unit: Mapped[str] = mapped_column(String(12))
    base_rate: Mapped[int] = mapped_column()
    point_value: Mapped[int | None] = mapped_column()
    balance: Mapped[int | None] = mapped_column(BigInteger)
    balance_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    category_rates: Mapped[list] = mapped_column(JSON)
    terms: Mapped[str] = mapped_column(String(400))
    recommend: Mapped[bool] = mapped_column(Boolean)
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "account_id"], ["accounts.profile_id", "accounts.id"], ondelete="CASCADE"),
    )


class BalanceSnapshot(Base):
    __tablename__ = "balance_snapshots"
    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    date: Mapped[DateValue] = mapped_column(Date, primary_key=True)
    balance: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(12))
    source: Mapped[str] = mapped_column(String(16))
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "account_id"], ["accounts.profile_id", "accounts.id"], ondelete="CASCADE"),
    )


class Vehicle(Base):
    __tablename__ = "vehicles"
    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    country: Mapped[str] = mapped_column(String(2))
    year: Mapped[int]
    make: Mapped[str] = mapped_column(String(60))
    model: Mapped[str] = mapped_column(String(80))
    trim: Mapped[str] = mapped_column(String(80))
    odometer: Mapped[int | None]
    odometer_unit: Mapped[str] = mapped_column(String(2))
    condition: Mapped[str] = mapped_column(String(12))
    fuel: Mapped[str | None] = mapped_column(String(12))
    loan_id: Mapped[str | None] = mapped_column(ForeignKey("accounts.id", ondelete="SET NULL"))
    sold_on: Mapped[DateValue | None] = mapped_column(Date)
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "account_id"], ["accounts.profile_id", "accounts.id"], ondelete="CASCADE"),
    )


class InvestmentSnapshot(Base):
    __tablename__ = "investment_snapshots"
    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    holdings_date: Mapped[DateValue | None] = mapped_column(Date)
    holdings: Mapped[list | None] = mapped_column(JSON)
    trades_through: Mapped[DateValue | None] = mapped_column(Date)
    report_issue: Mapped[str | None] = mapped_column(String(32))
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "account_id"], ["accounts.profile_id", "accounts.id"], ondelete="CASCADE"),
    )


class PhysicalAssetRecord(Base):
    __tablename__ = "physical_asset_records"
    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    holding_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    data: Mapped[dict] = mapped_column(JSON)
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "account_id"], ["accounts.profile_id", "accounts.id"], ondelete="CASCADE"),
    )


class PhysicalAssetValuation(Base):
    __tablename__ = "physical_asset_valuations"
    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    holding_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    date: Mapped[DateValue] = mapped_column(Date, primary_key=True)
    data: Mapped[dict] = mapped_column(JSON)
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "account_id"], ["accounts.profile_id", "accounts.id"], ondelete="CASCADE"),
    )


class InvestmentTrade(Base):
    __tablename__ = "investment_trades"
    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    provider_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    date: Mapped[DateValue] = mapped_column(Date)
    details: Mapped[dict] = mapped_column(JSON)
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "account_id"], ["accounts.profile_id", "accounts.id"], ondelete="CASCADE"),
        Index("ix_investment_trades_account_date", "profile_id", "account_id", "date", "provider_id"),
    )


class Category(Base):
    __tablename__ = "categories"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"), index=True)
    parent_id: Mapped[str | None] = mapped_column(String(36))
    name: Mapped[str] = mapped_column(String(48))
    automatic_key: Mapped[str | None] = mapped_column(String(48))
    kind: Mapped[str] = mapped_column(String(16))
    group: Mapped[bool] = mapped_column(Boolean, default=False)
    tone: Mapped[str] = mapped_column(String(16), default="stone")
    icon: Mapped[str | None] = mapped_column(String(40))
    # The kind of income an income category holds on the Taxes page. Empty means Daymark picks one from the name.
    tax_type: Mapped[str | None] = mapped_column(String(12))
    position: Mapped[int] = mapped_column(default=0)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        UniqueConstraint("profile_id", "id"),
        ForeignKeyConstraint(["profile_id", "parent_id"], ["categories.profile_id", "categories.id"]),
    )


class Rule(Base):
    __tablename__ = "categorization_rules"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    profile_id: Mapped[str] = mapped_column(String(36), index=True)
    category_id: Mapped[str] = mapped_column(String(36))
    phrase: Mapped[str] = mapped_column(String(200))
    normalized: Mapped[str] = mapped_column(String(200))
    match: Mapped[str] = mapped_column(String(16))
    priority: Mapped[int] = mapped_column(default=10)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    from_correction: Mapped[bool] = mapped_column(Boolean, default=False)
    filters: Mapped[dict | None] = mapped_column(JSON)
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "category_id"], ["categories.profile_id", "categories.id"], ondelete="CASCADE"),
        UniqueConstraint("profile_id", "match", "normalized"),
    )


class Transaction(Base):
    __tablename__ = "transactions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    profile_id: Mapped[str] = mapped_column(String(36))
    account_id: Mapped[str] = mapped_column(String(36))
    item_id: Mapped[str] = mapped_column(String(36))
    provider_id: Mapped[str] = mapped_column(String(180))
    date: Mapped[DateValue] = mapped_column(Date)
    merchant: Mapped[str] = mapped_column(String(250))
    description: Mapped[str] = mapped_column(Text)
    amount: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(12))
    pending: Mapped[bool] = mapped_column(Boolean)
    transfer: Mapped[bool] = mapped_column(Boolean, default=False)
    category_id: Mapped[str | None] = mapped_column(String(36))
    category_source: Mapped[str] = mapped_column(String(16), default="unassigned")
    category_reason: Mapped[str | None] = mapped_column(Text)
    plaid_primary: Mapped[str | None] = mapped_column(String(80))
    plaid_detail: Mapped[str | None] = mapped_column(String(120))
    merchant_category_code: Mapped[str | None] = mapped_column(String(4))
    bank_transaction_code: Mapped[str | None] = mapped_column(String(9))
    note: Mapped[str | None] = mapped_column(Text)
    merchant_override: Mapped[str | None] = mapped_column(String(120))
    review_status: Mapped[str | None] = mapped_column(String(16))
    tags: Mapped[list | None] = mapped_column(JSON)
    splits: Mapped[list["TransactionSplit"]] = relationship(lazy="selectin", cascade="all, delete-orphan", order_by="TransactionSplit.position")
    monarch_details: Mapped[dict | None] = mapped_column(JSON)
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "account_id"], ["accounts.profile_id", "accounts.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["profile_id", "item_id"], ["bank_items.profile_id", "bank_items.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["profile_id", "category_id"], ["categories.profile_id", "categories.id"]),
        UniqueConstraint("item_id", "provider_id"),
        UniqueConstraint("profile_id", "id", name="uq_transactions_profile_id_id"),
        Index("ix_transactions_profile_date", "profile_id", "date", "id"),
    )


class RefundExpectation(Base):
    __tablename__ = "refund_expectations"
    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    expense_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    expected: Mapped[int] = mapped_column(BigInteger)
    merchant_hint: Mapped[str] = mapped_column(String(120), default="", server_default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "expense_id"], ["transactions.profile_id", "transactions.id"], ondelete="CASCADE"),
        CheckConstraint("expected > 0", name="ck_refund_expectations_positive"),
    )


class RefundMatch(Base):
    __tablename__ = "refund_matches"
    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    expense_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    credit_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    state: Mapped[str] = mapped_column(String(12))
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "expense_id"], ["refund_expectations.profile_id", "refund_expectations.expense_id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["profile_id", "credit_id"], ["transactions.profile_id", "transactions.id"], ondelete="CASCADE"),
        CheckConstraint("state IN ('automatic', 'confirmed', 'dismissed')", name="ck_refund_matches_state"),
        Index("uq_refund_matches_linked_credit", "profile_id", "credit_id", unique=True,
              postgresql_where=text("state <> 'dismissed'"), sqlite_where=text("state <> 'dismissed'")),
    )


def linked_refund_category():
    credit = Transaction.__table__
    purchase = credit.alias("refund_purchase")
    match = RefundMatch.__table__
    categories = Category.__table__
    purchase_category = categories.alias("refund_purchase_category")
    credit_category = categories.alias("refund_credit_category")
    # An empty string means the linked purchase is uncategorized. NULL means there is no active link.
    category_id = (
        select(func.coalesce(purchase.c.category_id, ""))
        .select_from(match)
        .join(purchase, and_(purchase.c.id == match.c.expense_id, purchase.c.profile_id == match.c.profile_id))
        .outerjoin(purchase_category, and_(purchase_category.c.id == purchase.c.category_id,
                                           purchase_category.c.profile_id == purchase.c.profile_id))
        .outerjoin(credit_category, and_(credit_category.c.id == credit.c.category_id,
                                         credit_category.c.profile_id == credit.c.profile_id))
        .where(match.c.profile_id == credit.c.profile_id, match.c.credit_id == credit.c.id,
               match.c.state != "dismissed", purchase.c.amount < 0, purchase.c.pending.is_(False),
               purchase.c.transfer.is_(False), purchase.c.currency == credit.c.currency,
               func.coalesce(purchase_category.c.kind != "transfer", true()),
               func.coalesce(credit_category.c.kind != "transfer", true()),
               (match.c.state == "confirmed") | and_(purchase.c.account_id == credit.c.account_id,
                                                      purchase.c.date <= credit.c.date))
        .correlate(credit).scalar_subquery()
    )
    eligible_credit = and_(credit.c.amount > 0, credit.c.pending.is_(False), credit.c.transfer.is_(False))
    return case((eligible_credit, category_id))


Transaction.refund_category_id = column_property(linked_refund_category())


class TransactionSplit(Base):
    __tablename__ = "transaction_splits"
    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    transaction_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[str] = mapped_column(String(36))
    amount: Mapped[int] = mapped_column(BigInteger)
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "transaction_id"], ["transactions.profile_id", "transactions.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["profile_id", "category_id"], ["categories.profile_id", "categories.id"]),
    )


class ReceiptObject(Base):
    __tablename__ = "receipt_objects"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class PhysicalAssetFile(Base):
    __tablename__ = "physical_asset_files"
    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    holding_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(150))
    content_type: Mapped[str] = mapped_column(String(24))
    object_key: Mapped[str] = mapped_column(ForeignKey("receipt_objects.key"), unique=True)
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "account_id", "holding_id"],
                             ["physical_asset_records.profile_id", "physical_asset_records.account_id",
                              "physical_asset_records.holding_id"], ondelete="CASCADE"),
    )


class TransactionPhoto(Base):
    __tablename__ = "transaction_photos"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    profile_id: Mapped[str] = mapped_column(String(36))
    transaction_id: Mapped[str] = mapped_column(String(36))
    image: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    object_key: Mapped[str | None] = mapped_column(ForeignKey("receipt_objects.key", name="fk_transaction_photos_object"))
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "transaction_id"], ["transactions.profile_id", "transactions.id"],
                             name="fk_transaction_photos_transaction", ondelete="CASCADE"),
        Index("ix_transaction_photos_transaction", "profile_id", "transaction_id"),
        UniqueConstraint("object_key", name="uq_transaction_photos_object"),
        CheckConstraint("(image IS NULL) <> (object_key IS NULL)", name="ck_transaction_photos_one_source"),
    )


class BudgetLimit(Base):
    __tablename__ = "budget_limits"
    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    category_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    month: Mapped[DateValue] = mapped_column(Date, primary_key=True)
    currency: Mapped[str] = mapped_column(String(12), primary_key=True)
    amount: Mapped[int] = mapped_column(BigInteger)
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "category_id"], ["categories.profile_id", "categories.id"],
                             name="fk_budget_limits_category", ondelete="CASCADE"),
    )



class RecurringSeries(Base):
    __tablename__ = "recurring_series"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"), index=True)
    detection_key: Mapped[str | None] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(120))
    currency: Mapped[str] = mapped_column(String(12))
    amount: Mapped[int] = mapped_column(BigInteger)
    cadence: Mapped[str] = mapped_column(String(16))
    anchor: Mapped[DateValue] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16))
    __table_args__ = (UniqueConstraint("profile_id", "detection_key"),)


class PlanningSetting(Base):
    __tablename__ = "planning_settings"
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"), primary_key=True)
    currency: Mapped[str] = mapped_column(String(12), primary_key=True)
    category_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    configuration: Mapped[dict] = mapped_column(JSON)


class Goal(Base):
    __tablename__ = "savings_goals"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    currency: Mapped[str] = mapped_column(String(12))
    target: Mapped[int] = mapped_column(BigInteger)
    deadline: Mapped[DateValue | None] = mapped_column(Date)
    allocations: Mapped[dict] = mapped_column(JSON)
    linked_accounts: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]")


class SavingsContribution(Base):
    __tablename__ = "savings_contributions"
    goal_id: Mapped[str] = mapped_column(ForeignKey("savings_goals.id", ondelete="CASCADE"), primary_key=True)
    month: Mapped[DateValue] = mapped_column(Date, primary_key=True)
    currency: Mapped[str] = mapped_column(String(12), primary_key=True)
    planned: Mapped[int | None] = mapped_column(BigInteger)
    contributed: Mapped[int] = mapped_column(BigInteger)
    repeats: Mapped[bool] = mapped_column(Boolean)


class DebtPerson(Base):
    __tablename__ = "debt_people"
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"), primary_key=True)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(100))
    normalized: Mapped[str] = mapped_column(String(200))
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    __table_args__ = (UniqueConstraint("profile_id", "normalized"), UniqueConstraint("profile_id", "user_id"))


class Reimbursement(Base):
    __tablename__ = "reimbursements"
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"), primary_key=True)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    person_id: Mapped[str] = mapped_column(String(36))
    currency: Mapped[str] = mapped_column(String(12))
    expected: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "person_id"], ["debt_people.profile_id", "debt_people.id"],
                             name="fk_reimbursements_person", ondelete="CASCADE"),
        CheckConstraint("expected > 0", name="ck_reimbursements_expected"),
    )


class ReimbursementTransaction(Base):
    __tablename__ = "reimbursement_transactions"
    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    transaction_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    reimbursement_id: Mapped[str] = mapped_column(String(36))
    role: Mapped[str] = mapped_column(String(8))
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "transaction_id"], ["transactions.profile_id", "transactions.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["profile_id", "reimbursement_id"], ["reimbursements.profile_id", "reimbursements.id"], ondelete="CASCADE"),
        CheckConstraint("role IN ('purchase', 'payment')", name="ck_reimbursement_transactions_role"),
        Index("ix_reimbursement_transactions_group", "profile_id", "reimbursement_id"),
    )


class ReimbursementShare(Base):
    __tablename__ = "reimbursement_shares"
    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    reimbursement_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "reimbursement_id"], ["reimbursements.profile_id", "reimbursements.id"],
                             ondelete="CASCADE"),
    )


class ReimbursementDismissal(Base):
    """An incoming payment the owner said is not the repayment for this reimbursement."""
    __tablename__ = "reimbursement_dismissals"
    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    reimbursement_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    transaction_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "reimbursement_id"], ["reimbursements.profile_id", "reimbursements.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["profile_id", "transaction_id"], ["transactions.profile_id", "transactions.id"], ondelete="CASCADE"),
    )


class PersonalDebt(Base):
    __tablename__ = "personal_debts"
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"), primary_key=True)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    counterparty: Mapped[str] = mapped_column(String(100))
    direction: Mapped[str] = mapped_column(String(8))
    currency: Mapped[str] = mapped_column(String(3))
    principal: Mapped[int] = mapped_column(BigInteger)
    opened_on: Mapped[DateValue] = mapped_column(Date)
    due_on: Mapped[DateValue | None] = mapped_column(Date)
    note: Mapped[str] = mapped_column(Text)
    person_id: Mapped[str | None] = mapped_column(String(36))
    interest_bps: Mapped[int] = mapped_column(default=0, server_default="0")
    grace_through: Mapped[DateValue | None] = mapped_column(Date)
    payoff_minimum: Mapped[int | None] = mapped_column(BigInteger)
    payoff_planned: Mapped[int | None] = mapped_column(BigInteger)
    payoff_excluded: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    repayments: Mapped[list["DebtRepayment"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", passive_deletes=True,
        order_by=lambda: (DebtRepayment.paid_on.desc(), DebtRepayment.id),
    )
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "person_id"], ["debt_people.profile_id", "debt_people.id"],
                             name="fk_personal_debts_person"),
        CheckConstraint("direction IN ('lent', 'borrowed')", name="ck_personal_debts_direction"),
        CheckConstraint("principal > 0", name="ck_personal_debts_principal"),
    )


class DebtRepayment(Base):
    __tablename__ = "debt_repayments"
    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    debt_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    paid_on: Mapped[DateValue] = mapped_column(Date)
    amount: Mapped[int] = mapped_column(BigInteger)
    note: Mapped[str] = mapped_column(Text)
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "debt_id"], ["personal_debts.profile_id", "personal_debts.id"], ondelete="CASCADE"),
        CheckConstraint("amount > 0", name="ck_debt_repayments_amount"),
    )


class DebtShare(Base):
    __tablename__ = "debt_shares"
    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    debt_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "debt_id"], ["personal_debts.profile_id", "personal_debts.id"], ondelete="CASCADE"),
    )


class DebtDocument(Base):
    __tablename__ = "debt_documents"
    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    debt_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    object_key: Mapped[str] = mapped_column(ForeignKey("receipt_objects.key"), unique=True)
    name: Mapped[str] = mapped_column(String(150))
    content_type: Mapped[str] = mapped_column(String(24))
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "debt_id"], ["personal_debts.profile_id", "personal_debts.id"], ondelete="CASCADE"),
    )


class Warranty(Base):
    __tablename__ = "warranties"
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"), primary_key=True)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text)
    model_number: Mapped[str] = mapped_column(String(80), default="", server_default="")
    serial_number: Mapped[str] = mapped_column(String(80))
    retailer: Mapped[str] = mapped_column(String(120))
    purchased_on: Mapped[DateValue] = mapped_column(Date)
    price: Mapped[int | None] = mapped_column(BigInteger)
    currency: Mapped[str | None] = mapped_column(String(3))
    term_length: Mapped[int | None]
    term_unit: Mapped[str | None] = mapped_column(String(5))
    expires_on: Mapped[DateValue | None] = mapped_column(Date)
    return_by: Mapped[DateValue | None] = mapped_column(Date)
    # Where a claim on this warranty stands. "none" means no claim has been made.
    claim_status: Mapped[str] = mapped_column(String(24), default="none", server_default="none")
    claim_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # A removed transaction leaves the warranty in place, only unlinked.
    transaction_id: Mapped[str | None] = mapped_column(
        ForeignKey("transactions.id", name="fk_warranties_transaction", ondelete="SET NULL"), index=True)
    files: Mapped[list["WarrantyFile"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", passive_deletes=True,
        order_by=lambda: (WarrantyFile.name, WarrantyFile.id),
    )
    __table_args__ = (
        CheckConstraint("(term_length IS NULL) = (term_unit IS NULL)", name="ck_warranties_term"),
        CheckConstraint("term_unit IN ('day', 'month', 'year')", name="ck_warranties_term_unit"),
        CheckConstraint("(price IS NULL) = (currency IS NULL)", name="ck_warranties_price"),
        CheckConstraint(
            "claim_status IN ('none', 'filed', 'awaiting_return', 'awaiting_refund', 'awaiting_replacement', "
            "'rejected', 'refunded', 'replaced')", name="ck_warranties_claim_status"),
    )


class WarrantyFile(Base):
    __tablename__ = "warranty_files"
    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    warranty_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    object_key: Mapped[str] = mapped_column(ForeignKey("receipt_objects.key"), unique=True)
    name: Mapped[str] = mapped_column(String(150))
    content_type: Mapped[str] = mapped_column(String(24))
    kind: Mapped[str] = mapped_column(String(8))
    __table_args__ = (
        ForeignKeyConstraint(["profile_id", "warranty_id"], ["warranties.profile_id", "warranties.id"], ondelete="CASCADE"),
        CheckConstraint("kind IN ('photo', 'document')", name="ck_warranty_files_kind"),
    )


class MarketResearchCache(Base):
    __tablename__ = "market_research_cache"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    payload: Mapped[dict | None] = mapped_column(JSON)
    refreshed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SavedReport(Base):
    __tablename__ = "saved_reports"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    configuration: Mapped[dict] = mapped_column(JSON)


class TaxPlace(Base):
    """A country the profile owner reports to, with its own currency, tax year, and reach."""
    __tablename__ = "tax_places"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"))
    country: Mapped[str] = mapped_column(String(2))
    currency: Mapped[str] = mapped_column(String(3))
    # "worldwide" reports everything. "source" reports only accounts held in this country.
    scope: Mapped[str] = mapped_column(String(12))
    # First day of the tax year as MM-DD.
    year_start: Mapped[str] = mapped_column(String(5), default="01-01", server_default="01-01")
    # The owner's answers to the questions the country's tax estimate asks, such as filing status.
    estimate_answers: Mapped[dict | None] = mapped_column(JSON)
    __table_args__ = (
        UniqueConstraint("profile_id", "country"),
        CheckConstraint("scope IN ('worldwide', 'source')", name="ck_tax_places_scope"),
    )


class TaxRule(Base):
    """An owner's choice to always count or never count one account, category, or transaction in a tax place."""
    __tablename__ = "tax_rules"
    place_id: Mapped[str] = mapped_column(ForeignKey("tax_places.id", ondelete="CASCADE"), primary_key=True)
    subject: Mapped[str] = mapped_column(String(12), primary_key=True)
    subject_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    included: Mapped[bool] = mapped_column(Boolean)
    __table_args__ = (
        CheckConstraint("subject IN ('account', 'category', 'transaction')", name="ck_tax_rules_subject"),
    )


def session_factory(url):
    engine = create_engine(url, pool_pre_ping=True)
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
    return sessionmaker(engine, expire_on_commit=False)
