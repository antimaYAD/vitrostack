"""Leads (requests for quote) from the public landing page, for the company's own staff."""
from __future__ import annotations

from typing import Literal

from fastapi import Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import Lead, get_db
from .deps import editor, org_id, protected_router

router = protected_router()

LeadStatus = Literal["new", "contacted", "quoted", "won", "lost"]


def serialize_lead(x: Lead) -> dict:
    return {
        "id": x.id, "reference": x.reference, "full_name": x.full_name, "company": x.company, "role": x.role,
        "phone": x.phone, "city": x.city, "notes": x.notes, "source": x.source, "spec": x.spec,
        "files": x.files or [], "project_id": x.project_id, "status": x.status,
        "created_at": x.created_at.isoformat(), "updated_at": x.updated_at.isoformat(),
    }


@router.get("/leads")
def list_leads(status: LeadStatus | None = None, db: Session = Depends(get_db), org: str = Depends(org_id)):
    stmt = select(Lead).where(Lead.organization_id == org)
    if status:
        stmt = stmt.where(Lead.status == status)
    return [serialize_lead(x) for x in db.scalars(stmt.order_by(Lead.id.desc()).limit(200)).all()]


class LeadPatch(BaseModel):
    status: LeadStatus


@router.patch("/leads/{lead_id}", dependencies=[editor])
def update_lead(lead_id: int, body: LeadPatch, db: Session = Depends(get_db), org: str = Depends(org_id)):
    x = db.get(Lead, lead_id)
    if not x or x.organization_id != org:
        raise HTTPException(404, "Lead not found")
    x.status = body.status
    db.commit()
    return serialize_lead(x)
