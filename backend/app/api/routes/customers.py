"""Customer management, profile, memory explorer, and data deletion endpoints."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import get_current_actor, get_database, get_hindsight_client, require_admin
from app.core.security import AuthenticatedActor
from app.database.connection import DatabaseManager
from app.memory.memory import HindsightMemoryClient
from app.schemas.customer import (
    ArchiveCustomerRequest,
    CreateCustomerRequest,
    CustomerListResponse,
    CustomerMemoryPanelResponse,
    CustomerProfileResponse,
    UpdateCustomerRequest,
    UpdatePreferencesRequest,
)
from app.services.customer_service import CustomerService

router = APIRouter(prefix="/api/customers", tags=["Customers"])


@router.get("", response_model=CustomerListResponse)
def list_customers(
    q: Optional[str] = Query(default=None, max_length=120),
    status_filter: str = Query(default="active", alias="status"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor: AuthenticatedActor = Depends(require_admin),
    db: DatabaseManager = Depends(get_database),
    memory_client: HindsightMemoryClient = Depends(get_hindsight_client),
) -> CustomerListResponse:
    return CustomerService(db, memory_client=memory_client).list_customers(
        actor,
        search=q,
        status=status_filter,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=CustomerProfileResponse, status_code=status.HTTP_201_CREATED)
def create_customer(
    payload: CreateCustomerRequest,
    actor: AuthenticatedActor = Depends(require_admin),
    db: DatabaseManager = Depends(get_database),
    memory_client: HindsightMemoryClient = Depends(get_hindsight_client),
) -> CustomerProfileResponse:
    return CustomerService(db, memory_client=memory_client).create_customer(actor, payload)


@router.get("/me", response_model=CustomerProfileResponse)
def get_my_profile(
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
    memory_client: HindsightMemoryClient = Depends(get_hindsight_client),
) -> CustomerProfileResponse:
    return CustomerService(db, memory_client=memory_client).get_my_profile(actor)


@router.get("/me/memory", response_model=CustomerMemoryPanelResponse)
async def get_my_memory_panel(
    reflect: bool = Query(default=False),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
    memory_client: HindsightMemoryClient = Depends(get_hindsight_client),
) -> CustomerMemoryPanelResponse:
    return await CustomerService(db, memory_client=memory_client).aget_memory_panel(
        actor,
        include_reflection=reflect,
    )


@router.patch("/me/preferences", response_model=CustomerProfileResponse)
def update_my_preferences(
    payload: UpdatePreferencesRequest,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
    memory_client: HindsightMemoryClient = Depends(get_hindsight_client),
) -> CustomerProfileResponse:
    return CustomerService(db, memory_client=memory_client).update_preferences(actor, payload)


@router.delete("/me/data")
def delete_my_history(
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
    memory_client: HindsightMemoryClient = Depends(get_hindsight_client),
) -> dict:
    return CustomerService(db, memory_client=memory_client).delete_my_history(actor)


@router.get("/{customer_id}", response_model=CustomerProfileResponse)
def get_customer_by_id(
    customer_id: str,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
    memory_client: HindsightMemoryClient = Depends(get_hindsight_client),
) -> CustomerProfileResponse:
    return CustomerService(db, memory_client=memory_client).get_profile_by_id(actor, customer_id)


@router.patch("/{customer_id}", response_model=CustomerProfileResponse)
def update_customer_by_id(
    customer_id: str,
    payload: UpdateCustomerRequest,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
    memory_client: HindsightMemoryClient = Depends(get_hindsight_client),
) -> CustomerProfileResponse:
    return CustomerService(db, memory_client=memory_client).update_customer_by_id(actor, customer_id, payload)


@router.post("/{customer_id}/archive", response_model=CustomerProfileResponse)
def archive_customer(
    customer_id: str,
    payload: ArchiveCustomerRequest,
    actor: AuthenticatedActor = Depends(require_admin),
    db: DatabaseManager = Depends(get_database),
    memory_client: HindsightMemoryClient = Depends(get_hindsight_client),
) -> CustomerProfileResponse:
    return CustomerService(db, memory_client=memory_client).set_customer_archived(
        actor,
        customer_id,
        payload.archived,
    )


@router.get("/{customer_id}/memory", response_model=CustomerMemoryPanelResponse)
async def get_customer_memory(
    customer_id: str,
    reflect: bool = Query(default=False),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
    memory_client: HindsightMemoryClient = Depends(get_hindsight_client),
) -> CustomerMemoryPanelResponse:
    return await CustomerService(db, memory_client=memory_client).aget_memory_panel_for_customer(
        actor,
        customer_id,
        include_reflection=reflect,
    )
