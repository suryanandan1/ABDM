"""Get a patient's basic details from ABDM with the patient's approval (like ABDM "Scan & Share" / profile share).

A hospital enters an ABHA address or number. Nothing is shared until the patient approves the request in their ABHA
app (here: the patient portal's Consent requests page). No OTP/SMS is used, so the flow costs nothing to run.
Only a hospital registered with ABDM (it has an ABDM HIP ID) can ask. A request expires after 10 minutes; an approved
profile can be used for 30 minutes, once, to register the patient, whose ABHA is then marked verified.

Simulation: ABDM's ABHA registry is hip.registry (demo accounts); an ABHA address verified at any hospital on this
network also counts as an existing ABHA account, its details taken from that registration.
"""
import re
from datetime import timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app import hip
from app.models import AbhaProfileRequest, Hospital, Patient, User, utcnow

REQUEST_TTL = timedelta(minutes=10)
USE_TTL = timedelta(minutes=30)
PROFILE_FIELDS = ("full_name", "gender", "date_of_birth", "year_of_birth", "mobile", "address_line", "city", "state",
                  "pincode", "abha_number", "abha_address")


class ProfileError(Exception):
    pass


def parse_identifier(identifier: str) -> tuple[str, str]:
    value = identifier.strip().lower()
    if "@" in value:
        if not re.fullmatch(r"[a-z0-9][a-z0-9._]{2,49}@[a-z]+", value):
            raise ProfileError("ABHA address must look like name@abdm")
        return "address", value
    digits = re.sub(r"[\s\-]", "", value)
    if not re.fullmatch(r"\d{14}", digits):
        raise ProfileError("Enter an ABHA address (name@abdm) or a 14-digit ABHA number")
    return "number", digits


def lookup_account(db: Session, identifier: str) -> dict:
    """The ABHA account's profile (simulated ABDM). Raises ProfileError when no ABHA account exists."""
    kind, value = parse_identifier(identifier)
    account = None
    if kind == "address":
        account = hip.registry.get(value) and {**hip.registry[value], "abhaAddress": value}
    else:
        account = next(({**a, "abhaAddress": addr} for addr, a in hip.registry.items() if a.get("abhaNumber") == value),
                       None)
    match = Patient.abha_address == value if kind == "address" else Patient.abha_number == value
    if account:  # the same ABHA, registered and verified at a hospital: fills KYC gaps (address, pincode)
        match = Patient.abha_address == account["abhaAddress"]
    known = db.scalar(select(Patient).where(match, Patient.abha_verified.is_(True))
                      .order_by(Patient.abha_verified_at.is_(None), Patient.abha_verified_at, Patient.id))
    if account is None and known is None:
        raise ProfileError(f"No ABHA account found for {value}")
    profile = dict.fromkeys(PROFILE_FIELDS)
    if known:
        profile.update({f: getattr(known, f) for f in PROFILE_FIELDS})
        profile["date_of_birth"] = known.date_of_birth.isoformat() if known.date_of_birth else None
    if account:
        profile.update({k: v for k, v in {
            "full_name": account.get("name"), "gender": account.get("gender"), "year_of_birth": account.get("yearOfBirth"),
            "date_of_birth": account.get("dateOfBirth"), "mobile": account.get("mobile"), "city": account.get("city"),
            "state": account.get("state"), "address_line": account.get("address"), "pincode": account.get("pincode"),
            "abha_number": account.get("abhaNumber"),
            "abha_address": account["abhaAddress"]}.items() if v})
    return profile


def create(db: Session, user: User, identifier: str) -> AbhaProfileRequest:
    """Send the request to the patient's ABHA app. No details are stored until the patient approves."""
    hospital = db.get(Hospital, user.hospital_id)
    if not hospital or not hospital.abdm_hip_id:
        raise ProfileError("This hospital is not registered with ABDM: set its ABDM HIP ID on the Hospital profile first")
    profile = lookup_account(db, identifier)
    now = utcnow()
    request = AbhaProfileRequest(hospital_id=hospital.id, requested_by_id=user.id, abha_address=profile["abha_address"],
                                 method="app", status="pending", created_at=now, expires_at=now + REQUEST_TTL,
                                 message=f"Sent to {profile['abha_address']}'s ABHA app. Waiting for the patient to approve.")
    db.add(request)
    db.flush()
    return request


def refresh(request: AbhaProfileRequest) -> AbhaProfileRequest:
    now = utcnow()
    if request.status in ("pending", "approved") and now > request.expires_at:
        request.status = "expired"
        request.message = "The request expired. Send a new one." if request.profile is None else \
            "The shared details expired before the patient was registered. Send a new request."
        request.profile = None
    return request


def decide(db: Session, request: AbhaProfileRequest, approve: bool, via: str) -> AbhaProfileRequest:
    refresh(request)
    if request.status != "pending":
        raise ProfileError(f"This request is {request.status}")
    request.decided_at = utcnow()
    if not approve:
        request.status, request.message = "denied", "The patient declined to share their details."
        return request
    request.profile = lookup_account(db, request.abha_address)
    request.status, request.expires_at = "approved", request.decided_at + USE_TTL
    request.message = f"The patient approved ({via}). Their ABHA details were shared with this hospital."
    return request


def existing_patient(db: Session, request: AbhaProfileRequest) -> Patient | None:
    """This hospital's own patient with the same ABHA, if any (so staff open it instead of registering again)."""
    number = (request.profile or {}).get("abha_number")
    conditions = [Patient.abha_address == request.abha_address] + ([Patient.abha_number == number] if number else [])
    return db.scalar(select(Patient).where(Patient.hospital_id == request.hospital_id, or_(*conditions)))


def use_for_registration(db: Session, request_id: int, hospital_id: int, abha_address: str | None,
                         abha_number: str | None) -> AbhaProfileRequest:
    request = db.get(AbhaProfileRequest, request_id)
    if request is None or request.hospital_id != hospital_id:
        raise ProfileError("ABHA profile request not found")
    refresh(request)
    if request.status != "approved" or not request.profile:
        raise ProfileError(f"The patient's approval cannot be used: the request is {request.status}")
    if (abha_address or "").lower() != request.abha_address or \
            (abha_number and request.profile.get("abha_number") and abha_number != request.profile["abha_number"]):
        raise ProfileError("The ABHA address or number was changed after the patient shared it; "
                           "keep the shared ABHA details or send a new request")
    return request
