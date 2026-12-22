from datetime import date, time, timedelta

import click

from app.common.enums import Role, Sex, UserStatus
from app.common.security import hash_password
from app.extensions import db


def register_cli(app):
    @app.cli.command("seed")
    def seed():
        """Create a realistic demo dataset for every role."""
        from app.auth.models import User
        from app.common.base import utcnow
        from app.common.enums import AppointmentSource, AppointmentStatus
        from app.notifications.service import ensure_default_templates
        from app.patients.service import create_patient_profile
        from app.scheduling.models import (
            Appointment,
            AvailabilityRule,
            Department,
            DoctorProfile,
            Service,
            ServicePrice,
        )

        ensure_default_templates()
        # UAT finding: lab tests are billed under the Laboratory department.
        # Added on existing databases too (nothing else is renamed or moved).
        if Department.query.filter_by(code="LAB").first() is None and (
            Department.query.filter_by(name="Laboratory").first() is None
        ):
            db.session.add(
                Department(name="Laboratory", code="LAB", description="Laboratory department")
            )
            db.session.commit()
        if User.query.filter_by(email="admin@mediflow.test").first():
            click.echo("Seed data already present")
            return

        departments = {}
        for name, code in (
            ("General Medicine", "GEN"),
            ("Pediatrics", "PED"),
            ("Cardiology", "CAR"),
            ("Orthopaedics", "ORT"),
        ):
            department = Department(name=name, code=code, description=f"{name} department")
            db.session.add(department)
            departments[code] = department
        departments["LAB"] = Department.query.filter_by(code="LAB").first()
        db.session.flush()

        services = {}
        for code, department, name, price in (
            ("CONS-GEN", "GEN", "General consultation", 250000),
            ("CONS-PED", "PED", "Pediatric consultation", 300000),
            ("CONS-CAR", "CAR", "Cardiology consultation", 500000),
            ("LAB-CBC", "GEN", "Complete blood count", 120000),
            ("XRAY-CHEST", "GEN", "Chest X-ray", 350000),
        ):
            service = Service(
                department_id=departments[department].id,
                name=name,
                code=code,
            )
            db.session.add(service)
            db.session.flush()
            db.session.add(
                ServicePrice(
                    service_id=service.id,
                    amount_minor=price,
                    effective_from=utcnow() - timedelta(days=30),
                )
            )
            services[code] = service

        def make_user(email, phone, password, role, first, last):
            user = User(
                email=email,
                phone=phone,
                password_hash=hash_password(password),
                role=role,
                status=UserStatus.ACTIVE,
                first_name=first,
                last_name=last,
                email_verified_at=utcnow(),
            )
            db.session.add(user)
            db.session.flush()
            return user

        make_user("admin@mediflow.test", "0700000001", "Admin12345!", Role.ADMIN, "Amina", "Admin")
        doctor_user = make_user(
            "doctor@mediflow.test",
            "0700000002",
            "Doctor12345!",
            Role.DOCTOR,
            "Otieno",
            "Odhiambo",
        )
        make_user(
            "reception@mediflow.test",
            "0700000003",
            "Reception12345!",
            Role.RECEPTIONIST,
            "Grace",
            "Wanjiku",
        )
        make_user(
            "cashier@mediflow.test",
            "0700000004",
            "Cashier12345!",
            Role.CASHIER,
            "Peter",
            "Kariuki",
        )
        make_user(
            "pharmacist@mediflow.test",
            "0700000007",
            "Pharmacist12345!",
            Role.PHARMACIST,
            "Faith",
            "Achieng",
        )
        for email, phone, password, role, first, last in (
            (
                "labmanager@mediflow.test",
                "0700000021",
                "LabManager12345!",
                Role.LAB_MANAGER,
                "Lydia",
                "Mutua",
            ),
            (
                "senior.lab@mediflow.test",
                "0700000022",
                "SeniorLab12345!",
                Role.SENIOR_LAB_TECHNOLOGIST,
                "Brian",
                "Kiprop",
            ),
            (
                "labtech@mediflow.test",
                "0700000023",
                "LabTech12345!",
                Role.LAB_TECHNICIAN,
                "Mercy",
                "Atieno",
            ),
        ):
            make_user(email, phone, password, role, first, last)
        patient_user = make_user(
            "patient@mediflow.test",
            "0700000005",
            "Patient12345!",
            Role.PATIENT,
            "Amina",
            "Hassan",
        )

        doctor = DoctorProfile(
            user_id=doctor_user.id,
            department_id=departments["GEN"].id,
            specialty="General Practice",
            license_number="KMPDC-DEMO-001",
            consultation_fee_minor=250000,
        )
        db.session.add(doctor)
        db.session.flush()

        for weekday in range(5):
            db.session.add(
                AvailabilityRule(
                    doctor_id=doctor.id,
                    weekday=weekday,
                    start_time=time(9, 0),
                    end_time=time(17, 0),
                    slot_minutes=30,
                    timezone="Africa/Nairobi",
                )
            )

        patient = create_patient_profile(
            patient_user,
            {
                "first_name": "Amina",
                "last_name": "Hassan",
                "date_of_birth": date(1994, 4, 12),
                "sex": Sex.FEMALE,
                "phone": "0700000005",
                "email": "patient@mediflow.test",
                "address": "Nairobi",
                "sha_number": "SHA-DEMO-ACTIVE",
                "allergies": "Penicillin",
                "whatsapp_consent": True,
                "email_consent": True,
            },
        )

        tomorrow = utcnow().replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(days=1)
        appointment = Appointment(
            patient_id=patient.id,
            doctor_id=doctor.id,
            service_id=services["CONS-GEN"].id,
            department_id=departments["GEN"].id,
            scheduled_start=tomorrow,
            scheduled_end=tomorrow + timedelta(minutes=30),
            status=AppointmentStatus.SCHEDULED,
            source=AppointmentSource.ONLINE,
            booked_by_id=patient_user.id,
        )
        db.session.add(appointment)
        db.session.commit()

        from app.demo_seed import seed_demo_activity

        seed_demo_activity(
            admin=User.query.filter_by(email="admin@mediflow.test").first(),
            doctor_user=doctor_user,
            doctor=doctor,
            departments=departments,
            services=services,
            main_patient=patient,
        )
        from app.lab.seed import seed_lab_catalog
        from app.pharmacy.seed import seed_pharmacy

        seed_pharmacy()
        seed_lab_catalog()

        click.echo("Demo users created:")
        click.echo("  admin@mediflow.test / Admin12345!")
        click.echo("  doctor@mediflow.test / Doctor12345!")
        click.echo("  reception@mediflow.test / Reception12345!")
        click.echo("  cashier@mediflow.test / Cashier12345!")
        click.echo("  pharmacist@mediflow.test / Pharmacist12345!")
        click.echo("  labmanager@mediflow.test / LabManager12345!")
        click.echo("  senior.lab@mediflow.test / SeniorLab12345!")
        click.echo("  labtech@mediflow.test / LabTech12345!")
        click.echo("  patient@mediflow.test / Patient12345!")

    @app.cli.command("seed-pharmacy")
    def seed_pharmacy_command():
        """Add the demo pharmacy (pharmacist, drugs, stock) to an existing database."""
        from app.pharmacy.seed import seed_pharmacy

        click.echo(seed_pharmacy())

    @app.cli.command("create-admin")
    @click.option("--email", required=True)
    @click.option("--password", required=True)
    @click.option("--first-name", default="System")
    @click.option("--last-name", default="Administrator")
    def create_admin(email, password, first_name, last_name):
        from app.auth.models import User
        from app.common.security import validate_password_policy

        validate_password_policy(password)
        if User.query.filter_by(email=email.lower()).first():
            raise click.ClickException("A user with that email already exists")
        user = User(
            email=email.lower(),
            password_hash=hash_password(password),
            role=Role.ADMIN,
            status=UserStatus.ACTIVE,
            first_name=first_name,
            last_name=last_name,
        )
        db.session.add(user)
        db.session.commit()
        click.echo(f"Admin created: {email}")

    @app.cli.command("dispatch-notifications")
    def dispatch_notifications():
        from app.notifications.service import dispatch_due

        count = dispatch_due()
        click.echo(f"Dispatched {count} notifications")

    @app.cli.command("mark-no-shows")
    @click.option(
        "--now",
        "now_value",
        default=None,
        help="ISO timestamp to run as (a controllable clock for tests); default now.",
    )
    def mark_no_shows_command(now_value):
        """Run the automatic no-show job once (APT-12)."""
        from datetime import datetime

        from app.scheduling.no_show import mark_due_no_shows

        now = datetime.fromisoformat(now_value) if now_value else None
        marked = mark_due_no_shows(now=now)
        click.echo(f"Marked {len(marked)} appointment(s) as no-show")
        for item in marked:
            click.echo(str(item))

    @app.cli.command("pharmacy-expiry-check")
    def pharmacy_expiry_check_command():
        """Mark expired batches and raise expiry alerts once (PHM-6)."""
        from app.pharmacy.service import run_expiry_check

        click.echo(run_expiry_check())

    @app.cli.command("pharmacy-reconcile")
    def pharmacy_reconcile_command():
        """Compare cached stock with the ledger and alert on mismatches (PHM-8)."""
        from app.pharmacy.service import run_reconciliation

        click.echo(run_reconciliation())

    @app.cli.command("seed-lab-catalog")
    @click.option("--file", "path", default=None, help="Seed file (default: the bundled JSON).")
    def seed_lab_catalog_command(path):
        """Load the routine lab test library as drafts; never overwrites lab edits."""
        from app.lab.seed import seed_lab_catalog

        report = seed_lab_catalog(path)
        for key, items in report.items():
            click.echo(f"{key}: {len(items)}")
            for item in items if key == "skipped" else []:
                click.echo(f"  {item}")

    @app.cli.command("lab-import-loinc")
    @click.argument("path", type=click.Path(exists=True, dir_okay=False))
    @click.option("--version", default=None, help="LOINC release, e.g. 2.80 (else inferred).")
    def lab_import_loinc_command(path, version):
        """Import the official LOINC table (Loinc.csv) you downloaded from loinc.org."""
        from app.lab.loinc import import_loinc

        info = import_loinc(path, version)
        click.echo(
            f"LOINC {info['version']}: {info['rows']} rows read, {info['table_count']} in table, "
            f"{info['excluded_copyright_rows']} with external copyright notices (excluded from "
            "the picker and mapping)"
        )

    @app.cli.command("lab-map-loinc")
    @click.option("--report", "report_path", default=None, help="Write the full report as JSON.")
    def lab_map_loinc_command(report_path):
        """Resolve seeded LOINC hints: one match = mapped, none = pending, many = ambiguous."""
        import json

        from app.lab.loinc import map_loinc

        report = map_loinc()
        for key in ("mapped", "ambiguous", "pending"):
            click.echo(f"{key}: {len(report[key])}")
        for item in report["ambiguous"]:
            names = ", ".join(c["loinc"] for c in item["candidates"])
            click.echo(f"  ambiguous {item['item']}: {names}")
        if report.get("note"):
            click.echo(report["note"])
        if report_path:
            with open(report_path, "w", encoding="utf-8") as handle:
                json.dump(report, handle, indent=2)

    @app.cli.command("process-outbox")
    def process_outbox():
        from app.common.base import utcnow
        from app.common.enums import OutboxStatus
        from app.common.models import OutboxEvent
        from app.notifications.service import queue_event_notifications

        events = OutboxEvent.query.filter(
            OutboxEvent.status == OutboxStatus.PENDING,
            OutboxEvent.available_at <= utcnow(),
        ).all()
        for event in events:
            try:
                queue_event_notifications(event)
                event.status = OutboxStatus.PROCESSED
                event.processed_at = utcnow()
            except Exception as exc:
                event.status = OutboxStatus.FAILED
                event.last_error = str(exc)[:500]
        db.session.commit()
        click.echo(f"Processed {len(events)} outbox events")

    @app.cli.command("invoice-violations")
    def invoice_violations_command():
        """List invoices that break BIL-16/17 (read-only; changes nothing)."""
        from app.billing.lifecycle import invoice_rule_violations

        rows = invoice_rule_violations()
        if not rows:
            click.echo("No invoices violate the finalization and payment rules.")
            return
        for row in rows:
            click.echo(
                f"{row['rule']:34} {row['invoice_number'] or row['invoice_id']:20} "
                f"{row['status']:15} paid={row['amount_paid_minor']:>9}  {row['detail']}"
            )
        click.echo(f"{len(rows)} violation(s).")

    @app.cli.command("report-stuck-critical-amendments")
    def report_stuck_critical_amendments_command():
        """Read-only: list submitted amendments with an open critical alert (D-01)."""
        from app.lab.repair import report_stuck_critical_amendments

        report = report_stuck_critical_amendments()
        if not report["items"]:
            click.echo("No stuck critical amendments found.")
            return
        for row in report["items"]:
            alerts = ", ".join(
                f"{alert['alert_id']} (level {alert['current_level']}, {alert['delivery_state']})"
                for alert in row["alerts"]
            )
            click.echo(
                f"amendment={row['amendment_id']} order={row['order_reference']} "
                f"item={row['item_id']} submitted_at={row['submitted_at']} "
                f"open_alerts={alerts}"
            )
        click.echo(f"{report['count']} stuck critical amendment(s).")

    @app.cli.command("backfill-amended-alert-chains")
    @click.option(
        "--dry-run",
        is_flag=True,
        help="Report candidate amended alerts without starting level 1.",
    )
    def backfill_amended_alert_chains_command(dry_run):
        """Start missing level-1 chain for open amended alerts (D-02)."""
        from app.lab.repair import backfill_amended_alert_chains

        report = backfill_amended_alert_chains(dry_run=dry_run)
        click.echo(
            "dry_run={dry_run} candidates={candidates} started={started} "
            "skipped_with_history={skipped_with_history}".format(
                dry_run="true" if report["dry_run"] else "false",
                **{k: report[k] for k in ("candidates", "started", "skipped_with_history")},
            )
        )
        for alert_id in report["alert_ids"]:
            click.echo(f"alert={alert_id}")

    @app.cli.command("build-export")
    @click.argument("export_id")
    def build_export_command(export_id):
        from app.analytics.models import ReportExport
        from app.analytics.service import build_export

        export = ReportExport.query.get(export_id)
        if export is None:
            raise click.ClickException("Export not found")
        build_export(export)
        click.echo(f"Export {export.id} is {export.status.value}")

    @app.cli.command("backfill-lab-events")
    @click.option("--dry-run", is_flag=True, help="Report candidates without writing events.")
    def backfill_lab_events_command(dry_run):
        """Build lab order-item stage events from audit history and timestamps."""
        from app.lab.stage_backfill import backfill_lab_events

        report = backfill_lab_events(dry_run=dry_run)
        click.echo(
            "dry_run={dry_run} items={items} events_created={events_created} "
            "events_would_create={events_would_create} "
            "events_existing={events_existing} items_incomplete={items_incomplete}".format(
                dry_run="true" if report["dry_run"] else "false",
                **{
                    key: report[key]
                    for key in (
                        "items",
                        "events_created",
                        "events_would_create",
                        "events_existing",
                        "items_incomplete",
                    )
                },
            )
        )

    @app.cli.command("backfill-observations")
    @click.option("--dry-run", is_flag=True, help="Report what would be created, change nothing.")
    def backfill_observations_command(dry_run):
        """Build trend observations from released results and recorded vitals."""
        from app.trends.service import backfill_observations

        report = backfill_observations(dry_run=dry_run)
        click.echo(
            "Lab observations: {lab_observations}; vital observations: "
            "{vital_observations}; dry run: {dry_run}".format(**report)
        )
