from django.db.models import Count, Q

from .models import Store, Ticket, User, Zone


def visible_to(queryset, user):
    is_store_query = queryset.model is Store
    if is_store_query:
        queryset = queryset.filter(import_rolled_back=False)
    if user.role == User.Role.STORE:
        key = "pk" if is_store_query else "store_id"
        return queryset.filter(**{key: user.store_id})
    if user.role == User.Role.ADMIN:
        return queryset

    key = "group__skill_groups" if is_store_query else "customer_group__skill_groups"
    queryset = queryset.filter(**{f"{key}__in": user.skill_groups.all()}).distinct()
    return queryset if user.zone == Zone.ANY else queryset.filter(zone=user.zone)


def tickets_for(user):
    return visible_to(
        Ticket.objects.filter(import_rolled_back=False).select_related("store__group", "customer_group", "assignee", "service"),
        user,
    )


def assignees_for(ticket):
    return (
        User.objects.filter(is_active=True, role__in=PROCESSING_ROLES)
        .filter(skill_groups__in=ticket.customer_group.skill_groups.all(), zone__in=[ticket.zone, Zone.ANY])
        .distinct()
        .annotate(open_count=Count(
            "assigned_tickets", distinct=True,
            filter=Q(assigned_tickets__status__in=[Ticket.Status.ASSIGNED, Ticket.Status.ACTIVE, Ticket.Status.PAUSED]),
        ))
        .order_by("open_count", "first_name", "username")
    )


ASSIGNMENT_ROLES = {User.Role.DESK, User.Role.COORDINATOR, User.Role.SECOND_LINE, User.Role.ADMIN}
PROCESSING_ROLES = ASSIGNMENT_ROLES | {User.Role.ENGINEER}
