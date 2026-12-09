"""Public endpoints for the Technova Facades landing page. No sign-in.

    POST /api/v1/public/quick-spec   IS 875 wind pressure + minimum safe glass for one panel
    POST /api/v1/public/leads        request for quote (form fields + window schedule files)

Leads land in the organisation named by PUBLIC_LEADS_ORG (default: the demo company). When an
uploaded schedule parses into panels, a draft project is created so estimators see it in Projects.
"""
from __future__ import annotations

import logging
import os
import re
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import services
from ..db import DEFAULT_ORG, Lead, get_db
from ..engines import glass, schedule_parser, wind
from ..uploads import MAX_BYTES, save_upload

log = logging.getLogger("vitrostack.public")
public = APIRouter(prefix="/api/v1/public", tags=["public"])

ROLES = ("architect", "builder", "contractor", "buyer")
ACCEPTED_EXT = (".xlsx", ".xls", ".csv", ".pdf")
MAX_FILES = 5
TURNAROUND = "within 4 business hours"
DRAFT_HEIGHT_M = 30.0  # used for the draft project when the visitor gave no building height


def leads_org() -> str:
    return os.getenv("PUBLIC_LEADS_ORG", "").strip() or DEFAULT_ORG


# ---------------------------------------------------------------- rate limiting

_hits: dict[str, deque] = defaultdict(deque)


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() or (request.client.host if request.client else "unknown")


def rate_limit(limit: int, window_s: int):
    """Per-IP sliding window, in memory. Enough to stop a form being hammered from one address."""
    def dep(request: Request):
        key = f"{request.url.path}|{_client_ip(request)}"
        q, t = _hits[key], time.monotonic()
        while q and t - q[0] > window_s:
            q.popleft()
        if len(q) >= limit:
            raise HTTPException(429, "Too many requests. Please try again in a few minutes, or message us on WhatsApp.")
        q.append(t)
    return Depends(dep)


# ---------------------------------------------------------------- quick spec

class QuickSpecIn(BaseModel):
    city: str = Field(min_length=2, max_length=60)
    floor: int = Field(ge=1, le=150)
    width_mm: int = Field(ge=300, le=4500)
    height_mm: int = Field(ge=300, le=4500)
    zone: Literal["typical", "corner"] = "typical"


@public.post("/quick-spec", dependencies=[rate_limit(120, 60)])
def quick_spec(body: QuickSpecIn):
    height_m = round(body.floor * wind.FLOOR_TO_FLOOR_M, 2)
    try:
        w = wind.design_pressure(body.city, height_m, 3, body.zone)
    except wind.UnknownCityError as e:
        raise HTTPException(422, str(e))
    p = w["design_pressure_kpa"]
    toughened = glass.recommend(body.width_mm, body.height_mm, p, "toughened")
    laminated = glass.recommend(body.width_mm, body.height_mm, p, "laminated")
    return {
        "city": w["city"], "basic_wind_speed_mps": w["factors"]["Vb"], "floor": body.floor, "height_m": height_m,
        "zone": body.zone, "zone_label": w["zone_label"], "design_pressure_kpa": p,
        "min_safe_toughened": toughened, "min_safe_laminated": laminated,
        "compliant": toughened is not None,
        "note": "Screening check (terrain category 3, four-edge support). Final design needs facade engineer sign-off.",
    }


# ---------------------------------------------------------------- leads

def _reference(db: Session) -> str:
    day = datetime.now(timezone.utc).strftime("%y%m%d")
    for _ in range(10):
        ref = f"TNF-{day}-{secrets.token_hex(2).upper()}"
        if not db.scalar(select(Lead.id).where(Lead.reference == ref)):
            return ref
    raise HTTPException(503, "Could not allocate a reference, please retry")


def _clean(v: str, n: int) -> str:
    return re.sub(r"\s+", " ", (v or "")).strip()[:n]


def _draft_project(db: Session, lead: Lead, rows: list[dict], spec: dict) -> str | None:
    panels = [r for r in rows if r.get("width_mm") and r.get("height_mm")]
    if not panels:
        return None
    try:
        wind.basic_wind_speed(lead.city)
    except wind.UnknownCityError:
        return None  # the estimator can still create the project by hand from the lead
    data = {
        "name": f"RFQ {lead.reference} · {lead.company}"[:200], "client": lead.company, "city": lead.city,
        "building_height_m": spec.get("height_m") or DRAFT_HEIGHT_M, "zone": spec.get("zone") or "typical",
        "glass_spec": spec.get("glass_spec") or "12mm_toughened", "panels": panels,
    }
    try:
        return services.create_project(db, data, lead.organization_id).id
    except ValueError as e:
        log.warning("Draft project for %s not created: %s", lead.reference, e)
        db.rollback()
        return None


@public.post("/leads", status_code=201, dependencies=[rate_limit(5, 600)])
async def create_lead(
    full_name: str = Form(..., max_length=120),
    company: str = Form(..., max_length=160),
    role: str = Form(...),
    phone: str = Form(..., max_length=20),
    city: str = Form(..., max_length=100),
    notes: str = Form("", max_length=4000),
    source: str = Form("landing", max_length=60),
    spec_height_m: float | None = Form(None, gt=0, le=500),
    spec_zone: str | None = Form(None),
    spec_glass: str | None = Form(None, max_length=60),
    website: str = Form(""),  # honeypot: real visitors never see or fill this field
    files: list[UploadFile] = File(default=[]),
    db: Session = Depends(get_db),
):
    full_name, company, city = _clean(full_name, 120), _clean(company, 160), _clean(city, 100)
    digits = re.sub(r"\D", "", phone)
    if digits.startswith("91") and len(digits) == 12:
        digits = digits[2:]
    errors = {}
    if len(full_name) < 2:
        errors["full_name"] = "Enter your full name"
    if len(company) < 2:
        errors["company"] = "Enter your company or firm"
    if role not in ROLES:
        errors["role"] = f"Role must be one of {', '.join(ROLES)}"
    if not re.fullmatch(r"[6-9]\d{9}", digits):
        errors["phone"] = "Enter a 10-digit Indian mobile number"
    if len(city) < 2:
        errors["city"] = "Enter the project city"
    if len(files) > MAX_FILES:
        errors["files"] = f"Up to {MAX_FILES} files per request"
    if errors:
        raise HTTPException(422, {"message": "Please check the highlighted fields", "fields": errors})

    ref = _reference(db)
    if website.strip():  # bot: answer like a success, store nothing
        log.info("Honeypot lead dropped")
        return {"reference": ref, "turnaround": TURNAROUND, "project_draft": False}

    saved: list[dict] = []
    rows: list[dict] = []
    for f in files:
        name = f.filename or "schedule"
        if not name.lower().endswith(ACCEPTED_EXT):
            raise HTTPException(422, f"{name}: only .xlsx, .xls, .csv or .pdf")
        content = await f.read(MAX_BYTES + 1)
        if len(content) > MAX_BYTES:
            raise HTTPException(413, f"{name}: larger than {MAX_BYTES // (1024 * 1024)} MB")
        entry = {"file_id": save_upload(name, content), "filename": name, "size": len(content)}
        try:
            parsed = schedule_parser.parse_file(name, content)
            entry.update(rows=len(parsed["rows"]), needs_review=parsed["needs_review_count"])
            rows += parsed["rows"]
        except Exception as e:  # PDFs and unrecognised sheets are kept for the estimator to read
            entry["error"] = str(e)[:200]
        saved.append(entry)

    spec = {}
    if spec_height_m:
        spec["height_m"] = round(spec_height_m, 2)
    if spec_zone in ("typical", "corner"):
        spec["zone"] = spec_zone
    if spec_glass:
        try:
            spec["glass_spec"] = glass.parse_glass_spec(spec_glass).key
        except ValueError:
            pass

    lead = Lead(reference=ref, organization_id=leads_org(), full_name=full_name, company=company, role=role,
                phone=f"+91{digits}", city=city, notes=(notes or "").strip()[:4000], source=_clean(source, 60),
                spec=spec or None, files=saved or None)
    db.add(lead)
    db.commit()
    lead.project_id = _draft_project(db, lead, rows, spec)
    db.commit()
    log.info("Lead %s from %s (%s), %d file(s), draft project %s", ref, company, city, len(saved), lead.project_id)
    return {"reference": ref, "turnaround": TURNAROUND, "project_draft": lead.project_id is not None}
