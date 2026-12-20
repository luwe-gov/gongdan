from datetime import timedelta
from hashlib import sha256
from uuid import UUID

from django.db import connection, transaction
from django.db.models import Count, Q
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny
from rest_framework.throttling import ScopedRateThrottle, SimpleRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenRefreshView

from .models import ServiceItem, Store, Ticket, User
from .responses import response
from .selectors import ASSIGNMENT_ROLES, assignees_for, tickets_for, visible_to
from .serializers import CreateSerializer, ReplySerializer, StoreSerializer, TicketDetailSerializer, TicketSerializer, TicketEditSerializer, TransitionSerializer, staff_for
from .services import available_actions, create_ticket, get_ticket, reply, transition, update_fields


def profile(user):
    menus = [{"route": "/home", "label": "工作台"}, {"route": "/tickets", "label": "工单"}]
    menus += [{"route": "/assets", "label": "资产"}, {"route": "/notifications", "label": "通知"}]
    if user.role in ASSIGNMENT_ROLES:
        menus += [
            {"route": "/tickets/pending", "label": "邮件"}, {"route": "/tickets/batch", "label": "批量建单"},
            {"route": "/customers", "label": "门店"}, {"route": "/reports", "label": "报表"},
        ]
    if user.role == User.Role.ADMIN:
        menus += [{"route": "/imports", "label": "历史导入"}, {"route": "/settings", "label": "设置"}]
    return {"name": user.display_name, "role": user.role, "role_name": user.get_role_display(), "menus": menus}


def detail(ticket, user):
    return TicketDetailSerializer(ticket, context={"user": user}).data


class Health(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        return response({"database": "ok"})


class LoginAccountThrottle(SimpleRateThrottle):
    scope = "login_account"

    def get_cache_key(self, request, view):
        identifier = request.data.get("identifier")
        if not isinstance(identifier, str) or not identifier.strip():
            return None
        digest = sha256(identifier.strip().casefold().encode()).hexdigest()
        return self.cache_format % {"scope": self.scope, "ident": digest}


class Login(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle, LoginAccountThrottle]
    throttle_scope = "login"

    def post(self, request):
        identifier = request.data.get("identifier")
        password = request.data.get("password")
        if not isinstance(identifier, str) or not isinstance(password, str) or not identifier.strip() or not password:
            raise ValidationError("请输入账号和密码")
        identifier = identifier.strip()
        candidates = list(User.objects.filter(
            Q(email__iexact=identifier) | Q(phone=identifier) | Q(external_id__iexact=identifier),
            is_active=True,
        )[:2])
        if len(candidates) != 1:
            User().set_password(password)
            raise AuthenticationFailed("账号或密码错误")
        user = candidates[0]
        if not user.check_password(password):
            raise AuthenticationFailed("账号或密码错误")
        token = RefreshToken.for_user(user)
        if request.data.get("remember") is True:
            token.set_exp(lifetime=timedelta(days=30))
        return response({"access": str(token.access_token), "refresh": str(token), "user": profile(user)})


class Refresh(TokenRefreshView):
    def post(self, request, *args, **kwargs):
        result = super().post(request, *args, **kwargs)
        return response(result.data, status=result.status_code)


class Me(APIView):
    def get(self, request):
        return response(profile(request.user))


class Options(APIView):
    def get(self, request):
        stores = visible_to(Store.objects.select_related("group").order_by("number"), request.user)
        return response({
            "stores": StoreSerializer(stores, many=True).data,
            "categories": dict(Ticket.Category.choices),
            "statuses": dict(Ticket.Status.choices),
            "services": list(ServiceItem.objects.order_by("name").values("id", "code", "name", "parent_id", "default_priority", "requires_visit")),
            "people": [{"id": user.id, "name": user.display_name} for user in staff_for(request.user)],
            "groups": list(stores.values("group_id", "group__name", "zone").distinct().order_by("group_id", "zone")),
            "can_bulk": request.user.role in ASSIGNMENT_ROLES,
        })


class TicketPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "size"
    max_page_size = 100


def view_filters(user):
    status = Ticket.Status
    mine = Q(assignee=user)
    return {
        "all": Q(),
        "mine": mine,
        "unassigned": Q(status=status.NEW, assignee__isnull=True),
        "assigned_to_me": mine & Q(status=status.ASSIGNED),
        "active": Q(status=status.ACTIVE),
        "paused": Q(status=status.PAUSED),
        "finished": Q(status=status.FINISHED),
        "copied": Q(cc=user),
    }


class Tickets(APIView):
    def get(self, request):
        query = tickets_for(request.user)
        filters = view_filters(request.user)
        counts = query.aggregate(**{name: Count("id", filter=condition, distinct=True) for name, condition in filters.items()})
        query = query.filter(filters.get(request.query_params.get("view", "all"), Q()))
        if search := request.query_params.get("q", "").strip():
            query = query.filter(Q(number__icontains=search) | Q(title__icontains=search) | Q(store__number__icontains=search) | Q(legacy_no__icontains=search) | Q(external_reference__icontains=search))
        if status := request.query_params.get("status"):
            query = query.filter(status=status)
        for param, field in (
            ("store", "store_id"), ("assignee", "assignee_id"), ("service", "service_id"),
            ("priority", "priority"), ("zone", "zone"), ("source", "source"), ("category", "category"),
        ):
            if selected := request.query_params.get(param):
                if field.endswith("_id") and not selected.isdecimal():
                    raise ValidationError("筛选值无效")
                query = query.filter(**{field: selected})
        paginator = TicketPagination()
        rows = paginator.paginate_queryset(query, request)
        return response({
            "results": TicketSerializer(rows, many=True).data,
            "total": paginator.page.paginator.count,
            "views": counts,
        })

    @transaction.atomic
    def post(self, request):
        if request.user.role == User.Role.WAREHOUSE:
            raise PermissionDenied()
        serializer = CreateSerializer(data=request.data, context={"user": request.user})
        serializer.is_valid(raise_exception=True)
        key = request.headers.get("Idempotency-Key")
        try:
            key = UUID(key) if key else None
        except ValueError as exc:
            raise ValidationError("Idempotency-Key 必须为 UUID") from exc
        values = serializer.validated_data.copy()
        after = values.pop("after", "submit")
        ticket, created = create_ticket(request.user, values, key)
        if created and after in {"pause", "finish"}:
            if after == "finish":
                ticket = transition(request.user, ticket.number, "accept", {})
            ticket = transition(request.user, ticket.number, after, {"solution": ticket.solution})
        return response(detail(ticket, request.user), status=201 if created else 200)


class Dashboard(APIView):
    def get(self, request):
        query = tickets_for(request.user)
        today = timezone.localdate()
        days = [today - timedelta(days=offset) for offset in range(6, -1, -1)]
        dates = query.values_list("created_at", "finished_at").filter(
            Q(created_at__date__gte=days[0]) | Q(finished_at__date__gte=days[0])
        )
        trend = {day: {"date": day, "created": 0, "finished": 0} for day in days}
        for created, finished in dates:
            created_day = timezone.localdate(created)
            if created_day in trend:
                trend[created_day]["created"] += 1
            if finished and (finished_day := timezone.localdate(finished)) in trend:
                trend[finished_day]["finished"] += 1
        return response(list(trend.values()))


class TicketDetail(APIView):
    def get(self, request, number):
        return response(detail(get_ticket(request.user, number), request.user))


    def patch(self, request, number):
        ticket = get_ticket(request.user, number)
        serializer = TicketEditSerializer(ticket, data=request.data, partial=True, context={"user": request.user})
        serializer.is_valid(raise_exception=True)
        return response(detail(update_fields(request.user, number, serializer.validated_data), request.user))


class AvailableActions(APIView):
    def get(self, request, number):
        ticket = get_ticket(request.user, number)
        actions = available_actions(ticket, request.user)
        assignees = assignees_for(ticket) if "assign" in actions else []
        return response({
            "actions": actions,
            "assignees": [{"id": person.id, "name": person.display_name, "role": person.get_role_display()} for person in assignees],
        })


class TicketAction(APIView):
    def post(self, request, number, action):
        serializer = TransitionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ticket = transition(request.user, number, action, serializer.validated_data)
        return response(detail(ticket, request.user))


class Messages(APIView):
    def post(self, request, number):
        serializer = ReplySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ticket = reply(request.user, number, serializer.validated_data)
        return response(detail(ticket, request.user), status=201)
