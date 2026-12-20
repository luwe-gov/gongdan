from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound, PermissionDenied, ValidationError

from .models import Activity, CreateRequest, DailySequence, OpenCloseRecord, Ticket, User
from . import sla
from .selectors import ASSIGNMENT_ROLES, PROCESSING_ROLES, assignees_for, tickets_for

Status = Ticket.Status
TRANSITIONS = {
    "assign": ({Status.NEW}, Status.ASSIGNED),
    "accept": ({Status.NEW, Status.ASSIGNED}, Status.ACTIVE),
    "pause": ({Status.NEW, Status.ASSIGNED, Status.ACTIVE}, Status.PAUSED),
    "resume": ({Status.PAUSED}, Status.ACTIVE),
    "finish": ({Status.ACTIVE}, Status.FINISHED),
}
CLOSED = {Status.FINISHED, Status.CANCELLED, Status.CONFIRM}


class InvalidTransition(APIException):
    status_code = 409
    default_code = "illegal_transition"


def available_actions(ticket, user):
    if user.role not in PROCESSING_ROLES:
        return []
    actions = []
    for action, (start, _) in TRANSITIONS.items():
        if ticket.status not in start:
            continue
        if action == "assign" and user.role not in ASSIGNMENT_ROLES:
            continue
        if action == "accept" and ticket.assignee_id not in (None, user.pk):
            continue
        if action in {"pause", "resume", "finish"} and ticket.assignee_id not in (None, user.pk):
            if user.role not in ASSIGNMENT_ROLES:
                continue
        actions.append(action)
    return actions


def activity(ticket, actor, action, body="", private=False):
    return Activity.objects.create(ticket=ticket, actor=actor, action=action, body=body, private=private)


@transaction.atomic
def create_ticket(user, values, key=None, *, historical=False):
    if key:
        request, _ = CreateRequest.objects.select_for_update().get_or_create(user=user, key=key)
        if request.ticket_id and request.created_at >= timezone.now() - timedelta(hours=24):
            return get_ticket(user, request.ticket.number), False

    today = timezone.localdate()
    sequence, _ = DailySequence.objects.select_for_update().get_or_create(date=today)
    sequence.last_number += 1
    sequence.save(update_fields=["last_number"])
    values = values.copy()
    copied = values.pop("cc", [])
    requested_assignee = values.pop("assignee", None)
    store = values["store"]
    ticket = Ticket.objects.create(
        **values,
        number=f"{today:%Y%m%d}{sequence.last_number:04d}",
        customer_group=store.group,
        zone=store.zone,
        created_by=user,
    )
    if copied:
        ticket.cc.set(copied)
    activity(ticket, user, "import" if historical else "create")
    if not historical:
        if ticket.service_id and ticket.service.open_close_kind:
            OpenCloseRecord.objects.create(
                kind=ticket.service.open_close_kind, store=ticket.store,
                ticket=ticket, planned_on=ticket.scheduled_on,
            )
        ticket.wait_since = ticket.created_at
        ticket.save(update_fields=["wait_since"])
        sla.configure(ticket)
        if requested_assignee:
            transition(user, ticket.number, "assign", {"assignee": requested_assignee.pk})
            ticket.refresh_from_db()
        else:
            for recipient in sla.recipients(ticket):
                if recipient.role != User.Role.ENGINEER:
                    sla.notify(recipient, ticket, "created", "有新工单待分配")
    if key:
        request.ticket = ticket
        request.created_at = timezone.now()
        request.save(update_fields=["ticket", "created_at"])
    return ticket, True


def get_ticket(user, number):
    try:
        return tickets_for(user).get(number=number)
    except Ticket.DoesNotExist as exc:
        raise NotFound("工单不存在") from exc


def lock_ticket(user, number):
    scoped_ticket = get_ticket(user, number)
    return Ticket.objects.select_for_update().get(pk=scoped_ticket.pk)


@transaction.atomic
def transition(user, number, action, values):
    ticket = lock_ticket(user, number)
    if user.role not in PROCESSING_ROLES or (action == "assign" and user.role not in ASSIGNMENT_ROLES):
        raise PermissionDenied("无权执行此操作")
    actions = available_actions(ticket, user)
    if action not in actions:
        raise InvalidTransition({"message": "工单状态已更新或当前账号无法执行此操作", "available_actions": actions})
    now = timezone.now()
    body = values.get("reason", "")
    fields = ["status", "wait_since"]
    if action == "assign":
        assignee = assignees_for(ticket).filter(pk=values.get("assignee")).first()
        if assignee is None:
            raise ValidationError({"assignee": "请选择本工单范围内的处理人"})
        ticket.assignee = assignee
        ticket.assigned_at = now
        ticket.wait_since = now
        fields.extend(["assignee", "assigned_at"])
        body = assignee.display_name
        sla.notify(assignee, ticket, "assigned", "工单已指派给你")
    elif action in {"accept", "resume"} and (action == "accept" or ticket.assignee_id is None):
        ticket.assignee = user
        fields.append("assignee")
    if action in {"accept", "resume", "finish"}:
        ticket.wait_since = None
    if action == "accept" and ticket.accepted_at is None:
        ticket.accepted_at = now
        fields.append("accepted_at")
    if action == "finish":
        solution = values.get("solution") or ticket.solution
        if not solution:
            raise ValidationError({"solution": "请输入解决方案"})
        from .assets import finish_replacement
        if ticket.service_id and ticket.service.requires_visit and not ticket.arrived_at:
            raise ValidationError("现场工单须先登记到达时间")
        if ticket.replacement_needed:
            finish_replacement(ticket, user)
        ticket.solution = solution
        ticket.finished_at = now
        OpenCloseRecord.objects.filter(ticket=ticket, actual_on__isnull=True).update(actual_on=timezone.localdate(now))
        fields.extend(["solution", "finished_at"])
        body = solution
    sla.change_status(ticket, action, user, now)
    if action == "resume":
        fields.extend(["due_at", "response_due_at"])
    if action == "finish":
        fields.append("sla_breached")
    ticket.status = TRANSITIONS[action][1]
    ticket.save(update_fields=fields)
    activity(ticket, user, action, body)
    return ticket


@transaction.atomic
def reply(user, number, values):
    ticket = lock_ticket(user, number)
    if user.role == User.Role.WAREHOUSE:
        raise PermissionDenied()
    if ticket.status in CLOSED:
        raise InvalidTransition({"message": "工单已关闭", "available_actions": []})
    if user.role == User.Role.STORE and (values["private"] or values["solution"]):
        raise PermissionDenied("无权提交私密回复或解决方案")
    if values["private"] and values["solution"]:
        raise ValidationError({"solution": "解决方案须为公开回复"})
    fields = []
    if values["solution"]:
        ticket.solution = values["body"]
        fields.append("solution")
    if ticket.responded_at is None and user.role in ASSIGNMENT_ROLES and not values["private"]:
        ticket.responded_at = timezone.now()
        sla.recalculate(ticket, ticket.responded_at)
        fields.extend(["responded_at", "response_due_at"])
    if fields:
        ticket.save(update_fields=fields)
    activity(ticket, user, "solution" if values["solution"] else "reply", values["body"], values["private"])
    return ticket


@transaction.atomic
def update_fields(user, number, values):
    ticket = lock_ticket(user, number)
    if user.role not in PROCESSING_ROLES or ticket.status in CLOSED:
        raise PermissionDenied("当前工单不可编辑")
    privileged = user.role in ASSIGNMENT_ROLES
    if not privileged and user.pk != ticket.assignee_id:
        raise PermissionDenied("仅处理人可以登记作业时间")
    if not privileged and values.keys() - {"departed_at", "arrived_at"}:
        raise PermissionDenied("仅服务台可以修改工单字段")
    reason = values.pop("due_reason", "")
    if "due_at" in values:
        if not reason:
            raise ValidationError("修改要求完成时间需要填写原因")
        ticket.manual_due = bool(values["due_at"])
    copied = values.pop("cc", None)
    recompute = bool({"priority", "service", "due_at"} & values.keys())
    previous_due = ticket.due_at
    for key, value in values.items():
        setattr(ticket, key, value)
    if ticket.departed_at and ticket.arrived_at and ticket.departed_at > ticket.arrived_at:
        raise ValidationError("到达时间不能早于出发时间")
    if copied is not None:
        ticket.cc.set(copied)
    ticket.save(update_fields=[*values.keys(), "manual_due"])
    if recompute and ticket.source != "import":
        sla.configure(ticket)
    if "scheduled_on" in values:
        OpenCloseRecord.objects.filter(ticket=ticket).update(planned_on=ticket.scheduled_on)
    names = ", ".join([*values.keys(), *([] if copied is None else ["cc"])])
    body = names if previous_due == ticket.due_at else f"{names}: {previous_due} → {ticket.due_at} {reason}"
    activity(ticket, user, "edit", body)
    return ticket


@transaction.atomic
def urge(user, number):
    ticket = lock_ticket(user, number)
    if ticket.status in CLOSED:
        raise InvalidTransition("已关闭的工单不可催办")
    log = activity(ticket, user, "urge")
    count = ticket.activities.filter(action="urge").count()
    sla.notify(ticket.assignee, ticket, f"urge:{log.pk}", "工单收到催办")
    if count >= 3:
        for recipient in sla.recipients(ticket, escalate=True):
            sla.notify(recipient, ticket, "urge_escalation", "工单多次催办")
    return ticket
