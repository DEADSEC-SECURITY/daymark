from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, select, tuple_

from .db import Account, AccountShare, Profile, Transaction, User
from .security import require_profile


class AccountGrant(BaseModel):
    account_id: UUID
    email: str = Field(min_length=3, max_length=320)


def mount_account_sharing(app, Database, ReadUser, WriteUser):
    prefix = "/api/profiles/{profile_id}"
    outgoing = prefix + "/account-shares"
    incoming = prefix + "/shared-accounts"

    @app.get(outgoing)
    def account_shares(profile_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        return [{"id": account.id, "account": account.nickname or account.name, "userId": recipient.id, "name": recipient.name}
                for account, recipient in db.execute(select(Account, User)
                    .join(AccountShare, and_(AccountShare.profile_id == Account.profile_id, AccountShare.account_id == Account.id))
                    .join(User, User.id == AccountShare.user_id).where(AccountShare.profile_id == profile_id)
                    .order_by(Account.name, User.name, User.id))]

    @app.post(outgoing, status_code=204)
    def grant_account(profile_id: str, body: AccountGrant, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        key = str(body.account_id)
        account = db.get(Account, key)
        if not account or account.profile_id != profile_id:
            raise HTTPException(404, "Account not found")
        targets = list(db.scalars(select(User).where(User.issuer == user.issuer,
            User.email == body.email.strip().lower(), User.id != user.id).limit(2)))
        if len(targets) != 1:
            raise HTTPException(404, "No matching verified Daymark user")
        target = targets[0]
        if db.get(AccountShare, (profile_id, key, target.id)) is None:
            db.add(AccountShare(profile_id=profile_id, account_id=key, user_id=target.id))
        db.commit()

    @app.delete(outgoing + "/{account_id}/{recipient_id}", status_code=204)
    def revoke_account(profile_id: str, account_id: UUID, recipient_id: UUID, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        grant = db.get(AccountShare, (profile_id, str(account_id), str(recipient_id)))
        if grant:
            db.delete(grant)
        db.commit()

    def granted_accounts(user_id):
        return (select(Account, Profile.name).join(AccountShare, and_(
                    AccountShare.profile_id == Account.profile_id, AccountShare.account_id == Account.id))
                .join(Profile, Profile.id == Account.profile_id).where(AccountShare.user_id == user_id))

    @app.get(incoming)
    def list_shared_accounts(profile_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        return [{"id": row.id, "name": row.nickname or row.name, "owner": owner,
                 "balance": row.balance, "currency": row.currency}
                for row, owner in db.execute(granted_accounts(user.id).order_by(Profile.name, Account.name, Account.id))]

    @app.get(incoming + "/{account_id}/transactions")
    def shared_history(profile_id: str, account_id: UUID, db: Database, user: ReadUser, after: UUID | None = None):
        require_profile(db, user, profile_id, owner=True)
        granted = granted_accounts(user.id).where(Account.id == str(account_id)).subquery()
        if db.scalar(select(granted.c.id)) is None:
            raise HTTPException(404, "Shared account not found")
        # Retain the grant check in the history query so revocation also applies to pagination.
        query = select(Transaction.id, Transaction.date, Transaction.amount, Transaction.currency, Transaction.pending,
                       func.coalesce(Transaction.merchant_override, Transaction.merchant).label("merchant")).join(
            granted, and_(granted.c.id == Transaction.account_id, granted.c.profile_id == Transaction.profile_id))
        if after:
            anchor = db.execute(select(Transaction.date, Transaction.id).join(
                granted, and_(granted.c.id == Transaction.account_id, granted.c.profile_id == Transaction.profile_id))
                .where(Transaction.id == str(after))).one_or_none()
            if anchor is None:
                raise HTTPException(409, "The transaction list changed. Reopen the account.")
            query = query.where(tuple_(Transaction.date, Transaction.id) < tuple_(anchor.date, anchor.id))
        rows = db.execute(query.order_by(Transaction.date.desc(), Transaction.id.desc()).limit(51)).mappings().all()
        return {"rows": rows[:50], "nextAfter": rows[49]["id"] if len(rows) > 50 else None}
