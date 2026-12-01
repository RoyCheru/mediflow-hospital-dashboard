"""Demo pharmacy data (PHM): drugs, batches, prices, prescriptions, dispenses.

Idempotent: does nothing when drugs already exist. Covers every stock state:
in stock, low, out of stock, a batch near expiry, an expired batch, a price
change, catalog prescriptions and some dispensed records.
"""

import uuid
from datetime import timedelta

from app.common.base import utcnow
from app.common.enums import Role, UserStatus
from app.common.security import hash_password
from app.common.time import hospital_today
from app.extensions import db

PHARMACIST_EMAIL = "pharmacist@mediflow.test"

# (generic, strength, form, category, reorder level, price KES cents, batches)
# batches: (batch number, quantity, days to expiry)
DRUGS = [
    (
        "Amoxicillin",
        "500 mg",
        "capsule",
        "Antibiotic",
        50,
        2500,
        [("AMX-2401", 120, 400), ("AMX-2402", 60, 45)],
    ),
    ("Paracetamol", "500 mg", "tablet", "Analgesic", 100, 500, [("PCM-2411", 400, 500)]),
    ("Ibuprofen", "400 mg", "tablet", "Analgesic", 60, 800, [("IBU-2405", 40, 300)]),
    ("Metformin", "500 mg", "tablet", "Antidiabetic", 80, 1200, [("MET-2309", 200, 20)]),
    ("Amlodipine", "5 mg", "tablet", "Antihypertensive", 40, 1500, [("AML-2312", 150, 600)]),
    ("Omeprazole", "20 mg", "capsule", "Gastrointestinal", 40, 1800, []),
    ("Salbutamol", "100 mcg", "inhaler", "Respiratory", 10, 45000, [("SAL-2402", 25, 700)]),
    (
        "Artemether/Lumefantrine",
        "20/120 mg",
        "tablet",
        "Antimalarial",
        60,
        3000,
        [("ALU-2310", 90, 365)],
    ),
]
EXPIRED_BATCH = ("Ibuprofen", "IBU-2301", 30, -20)


def _pharmacist():
    from app.auth.models import User

    user = User.query.filter_by(email=PHARMACIST_EMAIL).first()
    if user is None:
        user = User(
            email=PHARMACIST_EMAIL,
            phone="0700000007",
            password_hash=hash_password("Pharmacist12345!"),
            role=Role.PHARMACIST,
            status=UserStatus.ACTIVE,
            first_name="Faith",
            last_name="Achieng",
            email_verified_at=utcnow(),
        )
        db.session.add(user)
        db.session.flush()
    return user


def seed_pharmacy():
    from app.auth.models import User
    from app.clinical_records.models import Prescription, PrescriptionItem, Visit
    from app.pharmacy import service
    from app.pharmacy.models import BatchStatus, Drug, MovementType, StockBatch, StockMovement

    if Drug.query.first() is not None:
        return {"skipped": True}
    admin = User.query.filter_by(role=Role.ADMIN).order_by(User.created_at).first()
    pharmacist = _pharmacist()
    db.session.commit()
    today = hospital_today()

    drugs = {}
    for generic, strength, form, category, reorder, price, batches in DRUGS:
        drug = service.create_drug(
            {
                "generic_name": generic,
                "strength": strength,
                "dosage_form": form,
                "category": category,
                "reorder_level": reorder,
                "price_minor": price,
            },
            admin or pharmacist,
        )
        drugs[generic] = drug
        for number, quantity, days in batches:
            service.receive_batch(
                {
                    "drug_id": str(drug.id),
                    "batch_number": number,
                    "quantity": quantity,
                    "expiry_date": (today + timedelta(days=days)).isoformat(),
                    "unit_cost_minor": price // 2,
                    "supplier": "Kenya Medical Supplies Authority",
                    "received_date": (today - timedelta(days=30)).isoformat(),
                },
                pharmacist,
            )

    # An expired batch (received long ago): stays on hand until written off.
    name, number, quantity, days = EXPIRED_BATCH
    drug = drugs[name]
    expired = StockBatch(
        drug_id=drug.id,
        batch_number=number,
        supplier="Kenya Medical Supplies Authority",
        received_date=today - timedelta(days=400),
        expiry_date=today + timedelta(days=days),
        quantity_received=quantity,
        quantity_on_hand=quantity,
        unit_cost_minor=400,
        status=BatchStatus.ACTIVE,
        created_by_id=pharmacist.id,
    )
    db.session.add(expired)
    db.session.flush()
    db.session.add(
        StockMovement(
            batch_id=expired.id,
            drug_id=drug.id,
            movement_type=MovementType.RECEIPT,
            quantity_delta=quantity,
            reason="Stock received",
            reference_type="batch",
            reference_id=expired.id,
            actor_id=pharmacist.id,
        )
    )
    db.session.commit()

    # A price change with history.
    service.change_drug_price(
        drugs["Paracetamol"],
        {"price_minor": 600, "reason": "Supplier price increase (KEMSA list 2026)"},
        admin or pharmacist,
    )

    # Catalog prescriptions on recent completed visits, some dispensed.
    visits = Visit.query.filter(Visit.completed_at.isnot(None)).order_by(Visit.completed_at.desc())
    plans = [
        ("Amoxicillin", 15, 15),
        ("Paracetamol", 20, 10),
        ("Metformin", 60, 0),
        ("Ibuprofen", 10, 10),
    ]
    dispensed = 0
    for visit, (name, prescribed, give) in zip(visits.limit(len(plans)).all(), plans, strict=False):
        drug = drugs[name]
        price = service.current_drug_price(drug.id)
        prescription = Prescription(
            visit_id=visit.id, doctor_id=visit.doctor_id, notes="Seeded catalog prescription"
        )
        prescription.items.append(
            PrescriptionItem(
                drug_id=drug.id,
                drug_name=drug.display_name,
                drug_strength=drug.strength,
                drug_form=drug.dosage_form,
                unit_price_minor=int(price.price_minor) if price else None,
                dose="1",
                frequency="Twice daily",
                duration="7 days",
                quantity=prescribed,
            )
        )
        db.session.add(prescription)
        db.session.commit()
        if give:
            service.dispense(
                {"prescription_item_id": str(prescription.items[0].id), "quantity": give},
                pharmacist,
                f"seed-{uuid.uuid4().hex}",
            )
            dispensed += 1

    service.run_expiry_check()
    for drug in drugs.values():
        service._check_low_stock(drug.id)
    return {"drugs": len(drugs), "dispensed": dispensed}
