from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from tasks import services
from tasks.models import Task, TaskHistory

User = get_user_model()

DEMO_PASSWORD = "Demo@12345"

DEMO_USERS = [
    ("alice@demo.local", "Alice Sharma", True),
    ("bob@demo.local", "Bob Verma", False),
    ("carol@demo.local", "Carol Nair", False),
    ("dave@demo.local", "Dave Mehta", False),
]


class Command(BaseCommand):
    help = "Seed demo users and relative-date tasks for local development (DEBUG only)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Delete existing @demo.local users, their tasks, and matching TaskHistory rows first.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Refusing to run seed_demo when settings.DEBUG is False.")

        if options["reset"]:
            self._reset_demo_data()

        users = {}
        created_users = 0
        for email, full_name, is_staff in DEMO_USERS:
            user, created = User.objects.get_or_create(
                email=email,
                defaults={
                    "full_name": full_name,
                    "is_staff": is_staff,
                    "is_active": True,
                },
            )
            if created:
                user.set_password(DEMO_PASSWORD)
                user.save(update_fields=["password"])
                created_users += 1
            users[email.split("@")[0]] = user

        today = timezone.localdate()
        now = timezone.now()
        alice = users["alice"]
        bob = users["bob"]
        carol = users["carol"]
        dave = users["dave"]

        specs = [
            # Pending due yesterday, today, today+3, today+4, today+10
            ("PO-101", "Vendor Quote Review", -5, -1, Task.Priority.HIGH, alice, alice, "", "", alice, Task.Status.PENDING, Task.CompletionRequest.NONE, None, "Awaiting final quote"),
            ("PO-102", "Dispatch Packing List", -3, 0, Task.Priority.NORMAL, bob, alice, "", "", alice, Task.Status.PENDING, Task.CompletionRequest.NONE, None, "Check carton count"),
            ("PO-103", "Customs Clearance Filing", -1, 3, Task.Priority.HIGH, carol, alice, "", "", alice, Task.Status.PENDING, Task.CompletionRequest.NONE, None, "Docs uploaded"),
            ("PO-104", "Warehouse Rack Audit", 0, 4, Task.Priority.LOW, dave, bob, "", "", bob, Task.Status.PENDING, Task.CompletionRequest.NONE, None, ""),
            ("PO-105", "Monthly Safety Inspection", 1, 10, Task.Priority.NORMAL, alice, alice, "", "", alice, Task.Status.PENDING, Task.CompletionRequest.NONE, None, "Scheduled"),
            # Completed on time, completed late, completed early
            ("PO-106", "Invoice Reconciliation", -10, -2, Task.Priority.NORMAL, alice, bob, "", "", bob, Task.Status.COMPLETED, Task.CompletionRequest.NONE, -2, "Matched all rows"),
            ("PO-107", "Supplier Onboarding", -12, -5, Task.Priority.HIGH, bob, alice, "", "", alice, Task.Status.COMPLETED, Task.CompletionRequest.NONE, -3, "Delayed by KYC"),
            ("PO-108", "Sample Lab Testing", -8, -1, Task.Priority.LOW, carol, dave, "", "", dave, Task.Status.COMPLETED, Task.CompletionRequest.NONE, -4, "Cleared early"),
            # Manual assignee and manual assigner
            ("PO-109", "Courier Pickup Coordination", 0, 2, Task.Priority.NORMAL, None, alice, "Ramesh Logistics", "", alice, Task.Status.PENDING, Task.CompletionRequest.NONE, None, "Call driver"),
            ("PO-110", "Client Walk-in Followup", -2, 5, Task.Priority.HIGH, bob, None, "", "Client Director", bob, Task.Status.PENDING, Task.CompletionRequest.NONE, None, "Send revised deck"),
            # Alice <-> Bob both directions
            ("PO-111", "Prepare Q4 Budget Sheet", -1, 6, Task.Priority.HIGH, bob, alice, "", "", alice, Task.Status.PENDING, Task.CompletionRequest.NONE, None, "Include freight"),
            ("PO-112", "Approve Travel Claims", -2, 1, Task.Priority.NORMAL, alice, bob, "", "", bob, Task.Status.PENDING, Task.CompletionRequest.NONE, None, "3 claims pending"),
            # Task awaiting approval
            ("PO-113", "Freight Rate Negotiation", -6, 2, Task.Priority.HIGH, bob, alice, "", "", alice, Task.Status.PENDING, Task.CompletionRequest.AWAITING, None, "Submitted final tariff"),
            # Date ranges overlapping, inside, and outside a typical month window
            ("PO-114", "Annual Contract Renewal", -40, 40, Task.Priority.HIGH, alice, alice, "", "", alice, Task.Status.PENDING, Task.CompletionRequest.NONE, None, "Spans multiple months"),
            ("PO-115", "Archive Old Ledgers", -50, -35, Task.Priority.LOW, dave, dave, "", "", dave, Task.Status.COMPLETED, Task.CompletionRequest.NONE, -36, "Archived"),
            ("PO-116", "Next Quarter Forecast", 35, 50, Task.Priority.NORMAL, carol, alice, "", "", alice, Task.Status.PENDING, Task.CompletionRequest.NONE, None, "Starts next month"),
            ("PO-117", "Mid-Month Stock Count", 5, 12, Task.Priority.NORMAL, bob, bob, "", "", bob, Task.Status.PENDING, Task.CompletionRequest.NONE, None, ""),
            # Identical or case-different task names (duplicate detection demo)
            ("PO-118", "Vendor Quote Review", 1, 7, Task.Priority.NORMAL, carol, bob, "", "", bob, Task.Status.PENDING, Task.CompletionRequest.NONE, None, "Second batch"),
            ("PO-119", "vendor quote review", 2, 9, Task.Priority.LOW, dave, alice, "", "", alice, Task.Status.PENDING, Task.CompletionRequest.NONE, None, "Third batch"),
            ("PO-120", "Dispatch Packing List", -4, -1, Task.Priority.HIGH, alice, carol, "", "", carol, Task.Status.COMPLETED, Task.CompletionRequest.NONE, -1, "Sent"),
        ]

        # Additional tasks to reach >= 45 total and exercise pagination (> 30 on Dashboard)
        extra_assignees = [alice, bob, carol, dave, None]
        extra_assigners = [alice, bob, carol, dave]
        priorities = [
            Task.Priority.URGENT,
            Task.Priority.HIGH,
            Task.Priority.NORMAL,
            Task.Priority.LOW,
        ]
        for idx in range(1, 29):
            po = f"PO-{200 + idx}"
            title = f"Operations Checklist Item {idx:02d}"
            start_offset = (idx % 14) - 7
            duration = (idx % 8) + 2
            end_offset = start_offset + duration
            prio = priorities[idx % len(priorities)]
            assigner = extra_assigners[idx % len(extra_assigners)]
            assignee = extra_assignees[idx % len(extra_assignees)]
            assignee_name = f"External Partner {idx}" if assignee is None else ""
            is_done = idx % 4 == 0
            status = Task.Status.COMPLETED if is_done else Task.Status.PENDING
            completed_offset = (end_offset + (1 if idx % 8 == 0 else 0)) if is_done else None
            specs.append(
                (
                    po,
                    title,
                    start_offset,
                    end_offset,
                    prio,
                    assignee,
                    assigner,
                    assignee_name,
                    "",
                    assigner,
                    status,
                    Task.CompletionRequest.NONE,
                    completed_offset,
                    f"Routine item {idx}",
                )
            )

        created_tasks = 0
        for item in specs:
            (
                po_ref,
                task_name,
                start_off,
                end_off,
                priority,
                assignee_user,
                assigner_user,
                assignee_name,
                assigner_name,
                created_by,
                status,
                comp_req,
                completed_off,
                followup,
            ) = item
            task = Task.objects.create(
                po_ref=po_ref,
                task_name=task_name,
                start_date=today + timedelta(days=start_off),
                end_date=today + timedelta(days=end_off),
                details=f"Demo details for {po_ref}",
                followup=followup,
                priority=priority,
                assignee_user=assignee_user,
                assignee_name=assignee_name,
                assigner_user=assigner_user,
                assigner_name=assigner_name,
                created_by=created_by,
                status=status,
                completion_request=comp_req,
                completion_note="Ready for sign-off" if comp_req == Task.CompletionRequest.AWAITING else "",
                requested_at=now if comp_req == Task.CompletionRequest.AWAITING else None,
                completed_on=(today + timedelta(days=completed_off)) if completed_off is not None else None,
            )
            TaskHistory.objects.create(
                task_id=task.pk,
                task_label=f"{task.po_ref} - {task.task_name}"[:220],
                event=TaskHistory.Event.CREATED,
                actor=created_by,
                detail=services.snapshot(task),
            )
            created_tasks += 1

        self.stdout.write(self.style.SUCCESS("Demo data seeded successfully."))
        self.stdout.write(f"  Users created : {created_users} (total demo users: {len(DEMO_USERS)})")
        self.stdout.write(f"  Tasks created : {created_tasks}")
        self.stdout.write(f"  History rows  : {created_tasks}")
        self.stdout.write(f"  Demo password : {DEMO_PASSWORD}")
        for email, full_name, is_staff in DEMO_USERS:
            role = "Admin" if is_staff else "User"
            self.stdout.write(f"    - {email} ({full_name}, {role})")

    def _reset_demo_data(self):
        demo_users = list(User.objects.filter(email__endswith="@demo.local"))
        if not demo_users:
            return
        demo_tasks = Task.objects.filter(
            Q(created_by__in=demo_users)
            | Q(assignee_user__in=demo_users)
            | Q(assigner_user__in=demo_users)
        )
        task_ids = list(demo_tasks.values_list("id", flat=True))
        if task_ids:
            TaskHistory.objects.filter(task_id__in=task_ids).delete()
        TaskHistory.objects.filter(actor__in=demo_users).delete()
        demo_tasks.delete()
        User.objects.filter(pk__in=[u.pk for u in demo_users]).delete()
