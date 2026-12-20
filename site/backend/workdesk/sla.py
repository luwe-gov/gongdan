from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from .models import Notice, SlaPackage, SlaPause, SlaRule, Ticket, User
from .selectors import tickets_for


class Calendar:
    def __init__(self, snapshot):
        self.zone = ZoneInfo(snapshot["timezone"])
        self.weekly = snapshot["weekly"]
        self.exceptions = snapshot.get("exceptions", {})

    def windows(self, start):
        start = start.astimezone(self.zone)
        day = start.date()
        idle = 0
        while idle < 400:
            intervals = self.exceptions.get(day.isoformat(), self.weekly.get(str(day.weekday()), []))
            midnight = datetime.combine(day, time(), self.zone)
            idle = 0 if intervals else idle + 1
            for begin, end in intervals:
                left, right = midnight + timedelta(minutes=begin), midnight + timedelta(minutes=end)
                if right > start:
                    yield max(left, start), right
            day += timedelta(days=1)

    def add(self, start, seconds):
        for left, right in self.windows(start):
            available = (right - left).total_seconds()
            if seconds <= available:
                return left + timedelta(seconds=seconds)
            seconds -= available
        raise ValueError("SLA calendar has no upcoming service windows")

    def between(self, start, end):
        if end <= start:
            return 0
        total = 0
        for left, right in self.windows(start):
            if left >= end:
                break
            total += (min(right, end) - left).total_seconds()
            if right >= end:
                break
        return int(total)


SLA_FIELDS = [
    "sla_rule", "sla_calendar", "sla_response_seconds", "sla_resolution_seconds",
    "response_due_at", "due_at",
]
FINISHED = {Ticket.Status.FINISHED, Ticket.Status.CANCELLED, Ticket.Status.CONFIRM}


def configure(ticket):
    group = ticket.customer_group
    packages = {
        (package.scope, package.scope_key): package
        for package in SlaPackage.objects.select_related("calendar").filter(
            Q(scope="group", scope_key=str(group.pk))
            | Q(scope="project", scope_key=group.project)
            | Q(scope="default", scope_key="")
        )
    }
    package = packages.get(("group", str(group.pk))) or packages.get(("project", group.project)) or packages.get(("default", ""))
    rule = None
    if package:
        rules = {rule.service_id: rule for rule in SlaRule.objects.filter(package=package, priority=ticket.priority).order_by("-pk")}
        service = ticket.service
        visited = set()
        while service is not None and service.pk not in visited and rule is None:
            visited.add(service.pk)
            rule = rules.get(service.pk)
            service = service.parent
        rule = rule or rules.get(None)
    ticket.sla_rule = rule
    ticket.sla_calendar = {}
    ticket.sla_response_seconds = ticket.sla_resolution_seconds = None
    ticket.response_due_at = None
    if not ticket.manual_due:
        ticket.due_at = None
    if rule:
        calendar = package.calendar
        ticket.sla_calendar = {
            "timezone": calendar.timezone, "weekly": calendar.weekly, "exceptions": calendar.exceptions,
        }
        ticket.sla_response_seconds = rule.response_minutes * 60
        ticket.sla_resolution_seconds = rule.resolution_minutes * 60
        recalculate(ticket)
    ticket.save(update_fields=SLA_FIELDS)


def pause_seconds(ticket, start, end, *, calendar=None):
    total = 0
    for pause in ticket.pauses.all():
        left, right = max(start, pause.started_at), min(end, pause.ended_at or end)
        if right > left:
            total += calendar.between(left, right) if calendar else (right - left).total_seconds()
    return int(total)


def recalculate(ticket, now=None):
    if not ticket.sla_calendar:
        return
    now = now or timezone.now()
    calendar = Calendar(ticket.sla_calendar)
    if not ticket.responded_at or not ticket.response_due_at:
        response_end = ticket.responded_at or now
        response_pause = pause_seconds(ticket, ticket.created_at, response_end, calendar=calendar)
        ticket.response_due_at = calendar.add(ticket.created_at, ticket.sla_response_seconds + response_pause)
    if not ticket.manual_due:
        paused = pause_seconds(ticket, ticket.created_at, now, calendar=calendar)
        ticket.due_at = calendar.add(ticket.created_at, ticket.sla_resolution_seconds + paused)


def describe(ticket, now):
    if ticket.import_rolled_back or ticket.sla_imported:
        return {"state": "historical", "remaining_seconds": None}
    if ticket.status == Ticket.Status.PAUSED:
        return {"state": "paused", "remaining_seconds": None}
    if ticket.status in FINISHED:
        return {"state": "overdue" if ticket.sla_breached else "closed", "remaining_seconds": None}
    if not ticket.due_at:
        return {"state": "unmatched", "remaining_seconds": None}
    if ticket.due_at < now:
        return {"state": "overdue", "remaining_seconds": -int((now - ticket.due_at).total_seconds())}
    remaining = Calendar(ticket.sla_calendar).between(now, ticket.due_at) if ticket.sla_calendar else int((ticket.due_at - now).total_seconds())
    warning = ticket.sla_resolution_seconds and remaining <= ticket.sla_resolution_seconds * settings.SLA_WARNING_FRACTION
    return {"state": "warning" if warning else "running", "remaining_seconds": remaining}


def notify(recipient, ticket, kind, title):
    if recipient and recipient.is_active:
        key = f"{ticket.pk if ticket else 'general'}:{kind}"
        Notice.objects.get_or_create(recipient=recipient, key=key, defaults={"ticket": ticket, "title": title})


def recipients(ticket, *, escalate=False):
    related = User.objects.filter(
        Q(pk=ticket.assignee_id)
        | Q(role__in=[User.Role.DESK, User.Role.COORDINATOR, User.Role.SECOND_LINE], skill_groups__customer_groups=ticket.customer_group)
        | (Q(role=User.Role.ADMIN) if escalate else Q(pk__isnull=True)),
        is_active=True,
    ).distinct()
    return [user for user in related if tickets_for(user).filter(pk=ticket.pk).exists()]


def scan(now=None):
    now = now or timezone.now()
    open_tickets = (
        Ticket.objects.exclude(status__in=FINISHED).exclude(source="import")
        .filter(import_rolled_back=False).select_related("customer_group", "assignee").prefetch_related("pauses")
    )
    for ticket in open_tickets.iterator(chunk_size=200):
        state = describe(ticket, now)["state"]
        if state in {"warning", "overdue"}:
            notify(ticket.assignee, ticket, state, "工单即将超时" if state == "warning" else "工单已超时")
            if state == "overdue":
                elapsed = now - ticket.due_at
                for user in recipients(ticket, escalate=elapsed >= timedelta(hours=2)):
                    if user.role != User.Role.ADMIN or elapsed >= timedelta(hours=2):
                        notify(user, ticket, "escalate", "工单超时升级")
        elif state == "unmatched":
            for user in User.objects.filter(role=User.Role.ADMIN, is_active=True):
                notify(user, ticket, "unmatched", "工单缺少服务时限规则")

        if ticket.status == Ticket.Status.PAUSED:
            active_pause = next((pause for pause in ticket.pauses.all() if not pause.ended_at), None)
            if active_pause:
                single = now - active_pause.started_at >= timedelta(hours=settings.PAUSE_SINGLE_HOURS)
                cumulative = pause_seconds(ticket, ticket.created_at, now) >= settings.PAUSE_TOTAL_HOURS * 3600
                if single or cumulative:
                    for user in recipients(ticket):
                        if single:
                            notify(user, ticket, f"pause:{active_pause.id}", "单次暂停超过提醒阈值")
                        if cumulative:
                            notify(user, ticket, "pause_total", "累计暂停超过提醒阈值")
        if ticket.wait_since and now - ticket.wait_since >= timedelta(hours=settings.TICKET_WAIT_HOURS):
            for user in recipients(ticket):
                notify(user, ticket, f"waiting:{ticket.status}:{int(ticket.wait_since.timestamp())}", "工单等待处理")

    from .models import MailSnapshot
    for snapshot in MailSnapshot.objects.filter(status="pending", created_at__lte=now - timedelta(minutes=30)):
        for user in User.objects.filter(role__in=[User.Role.ADMIN, User.Role.COORDINATOR], is_active=True):
            notify(user, None, f"mail:{snapshot.pk}", "待人工建单邮件未处理")


def change_status(ticket, action, actor, now):
    if action == "pause":
        SlaPause.objects.create(ticket=ticket, actor=actor, started_at=now)
    elif action == "resume":
        ticket.pauses.filter(ended_at__isnull=True).update(ended_at=now)
        if ticket.source != "import":
            recalculate(ticket, now)
    elif action == "finish" and ticket.due_at:
        ticket.sla_breached = now > ticket.due_at
