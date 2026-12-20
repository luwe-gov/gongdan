import os

from django.core.management.base import BaseCommand
from django.db import transaction

from ...models import Asset, CustomerGroup, DeviceModel, RepairVendor, SkillGroup, Store, Ticket, User
from ... import sla
from ...services import create_ticket, transition


class Command(BaseCommand):
    help = "Create accounts and sample tickets for the local DinD environment."

    @transaction.atomic
    def handle(self, *args, **options):
        password = os.getenv("DEMO_PASSWORD")
        if not password:
            return

        team_a, _ = SkillGroup.objects.get_or_create(name="华东服务台 A 区")
        team_b, _ = SkillGroup.objects.get_or_create(name="华东服务台 B 区")
        group_a, _ = CustomerGroup.objects.get_or_create(name="上海门店组")
        group_b, _ = CustomerGroup.objects.get_or_create(name="杭州门店组")
        group_a.skill_groups.add(team_a)
        group_b.skill_groups.add(team_b)
        store_a, _ = Store.objects.get_or_create(number="SH-001", defaults={"name": "上海人民广场店", "group": group_a, "zone": "A"})
        store_b, _ = Store.objects.get_or_create(number="HZ-001", defaults={"name": "杭州湖滨店", "group": group_b, "zone": "B"})

        desk = self.account("desk", "林思远", User.Role.DESK, "A", password, team_a)
        engineer = self.account("engineer", "陈明", User.Role.ENGINEER, "A", password, team_a)
        other = self.account("desk-b", "周妍", User.Role.DESK, "B", password, team_b)
        self.account("store-sh", "上海人民广场店", User.Role.STORE, "A", password, store=store_a)
        self.account("admin", "系统管理员", User.Role.ADMIN, "ANY", password)
        self.account("warehouse", "王岚", User.Role.WAREHOUSE, "A", password, team_a)
        CustomerGroup.objects.filter(pk=group_a.pk, project="OTHER").update(project="A")
        CustomerGroup.objects.filter(pk=group_b.pk, project="OTHER").update(project="B")
        Store.objects.filter(pk=store_a.pk, contact_email__isnull=True).update(contact_email="sh-001@sample.test", aliases=["S0001"])
        Store.objects.filter(pk=store_b.pk, contact_email__isnull=True).update(contact_email="hz-001@sample.test", aliases=["S0002"])
        model, _ = DeviceModel.objects.get_or_create(brand="样例设备", name="POS-X1", defaults={"category": "收银终端"})
        RepairVendor.objects.get_or_create(name="样例维修商", defaults={"contact": "repair@sample.test"})
        for serial, status in [("DEMO-OLD-001", Asset.Status.IN_STORE), ("DEMO-NEW-001", Asset.Status.IN_STOCK), ("DEMO-NEW-002", Asset.Status.SPARE)]:
            Asset.objects.get_or_create(
                sn=serial,
                defaults={
                    "name": f"收银终端 {serial}", "code": f"ASSET-SH-001-{serial}",
                    "status": status, "model": model, "customer_group": group_a, "zone": "A",
                    "store": store_a if status == Asset.Status.IN_STORE else None,
                    "warehouse": "" if status == Asset.Status.IN_STORE else "上海 A 区仓库",
                },
            )
        for ticket in Ticket.objects.filter(due_at__isnull=True, source="web").exclude(status__in=["finished", "cancelled", "confirm"]):
            sla.configure(ticket)

        if Ticket.objects.exists():
            return

        samples = [
            ("收银终端无法连接门店网络", "network", "P2", "一号收银台提示网络连接超时，重启后仍无法连接。", "active"),
            ("收银小票打印机出纸异常", "hardware", "P3", "小票打印不完整，需要检查纸仓和滚轮。", "new"),
            ("门店后台库存页面加载失败", "software", "P3", "打开库存详情后页面一直显示正在加载。", "assigned"),
            ("交接班账号权限调整", "business", "P4", "新员工需要开通交接班页面的查看权限。", "finished"),
            ("手持扫描设备无法登录", "hardware", "P3", "设备重启后仍然停留在登录页。", "paused"),
        ]
        for title, category, priority, description, status in samples:
            ticket, _ = create_ticket(desk, {
                "store": store_a, "title": title, "category": category, "priority": priority, "description": description,
            }, None)
            if status != "new":
                transition(desk, ticket.number, "assign", {"assignee": engineer.pk})
            if status in {"active", "paused", "finished"}:
                transition(engineer, ticket.number, "accept", {})
            if status == "paused":
                transition(engineer, ticket.number, "pause", {"reason": "等待门店提供设备照片"})
            if status == "finished":
                transition(engineer, ticket.number, "finish", {"solution": "已更新权限并由门店验证。"})
        create_ticket(other, {"store": store_b, "title": "门店标签打印机状态异常", "category": "hardware"}, None)

    def account(self, username, name, role, zone, password, skill_group=None, store=None):
        user, created = User.objects.get_or_create(username=username, defaults={
            "first_name": name, "email": f"{username}@gongdan.test", "role": role, "zone": zone,
            "external_id": store.number if store else username, "store": store,
        })
        if created:
            user.set_password(password)
            user.save(update_fields=["password"])
        if skill_group:
            user.skill_groups.add(skill_group)
        return user
