from datetime import date
from typing import Annotated

from fastapi import Depends, HTTPException, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import integration_reads as reads
from .credentials import API_PREFIX, credential_for_token
from .db import ApiCredential
from .integration_usage import record_usage
from .vehicles import list_vehicles


def mount_integration_api(app, Database):
    path = "/api/v1"
    bearer = HTTPBearer(scheme_name="Daymark API key", auto_error=False)

    def api_profile(db: Database, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
        key = credential_for_token(db, ApiCredential, credentials.credentials if credentials else None, API_PREFIX)
        if key is None:
            raise HTTPException(401, "A valid Daymark API key is required", headers={"WWW-Authenticate": "Bearer"})
        profile_id = key.profile_id
        record_usage(db, "api", key.id)
        return profile_id

    ApiProfile = Annotated[str, Depends(api_profile)]

    @app.get(path, tags=["Read-only API"])
    def endpoints(profile_id: ApiProfile):
        return {"accounts": path + "/accounts", "transactions": path + "/transactions",
                "spending": path + "/spending", "syncStatus": path + "/sync-status", "vehicles": path + "/vehicles"}

    @app.get(path + "/vehicles", tags=["Read-only API"])
    def vehicles(db: Database, profile_id: ApiProfile):
        return list_vehicles(db, profile_id)

    @app.get(path + "/accounts", tags=["Read-only API"])
    def accounts(db: Database, profile_id: ApiProfile):
        return reads.accounts(db, profile_id)

    @app.get(path + "/transactions", tags=["Read-only API"])
    def transactions(db: Database, profile_id: ApiProfile, start: date | None = None, end: date | None = None,
                     limit: Annotated[int, Query(ge=1, le=100)] = 50,
                     offset: Annotated[int, Query(ge=0, le=10000)] = 0):
        if start and end and end < start:
            raise HTTPException(422, "End date must be on or after the start date")
        return reads.transactions(db, profile_id, start, end, limit, offset)

    @app.get(path + "/spending", tags=["Read-only API"])
    def spending(db: Database, profile_id: ApiProfile, start: date, end: date):
        try:
            reads.validate_spending_range(start, end)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        return reads.spending(db, profile_id, start, end)

    @app.get(path + "/sync-status", tags=["Read-only API"])
    def sync_status(db: Database, profile_id: ApiProfile):
        return reads.sync_status(db, profile_id)
