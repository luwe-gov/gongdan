from django.db import migrations


def seed_reference_data(apps, schema_editor):
    Calendar = apps.get_model("workdesk", "SlaCalendar")
    Package = apps.get_model("workdesk", "SlaPackage")
    Rule = apps.get_model("workdesk", "SlaRule")
    Service = apps.get_model("workdesk", "ServiceItem")
    catalog = Service.objects.create(code="store-it", name="门店 IT 服务", default_priority="P3")
    for code, name, priority, visit, kind in [
        ("hardware", "设备故障", "P3", False, ""),
        ("network", "网络连接", "P2", False, ""),
        ("software", "软件故障", "P3", False, ""),
        ("ma-replacement", "现场更换设备", "P2", True, ""),
        ("open-store", "开店安装", "P3", True, "open"),
        ("close-store", "闭店撤机", "P3", True, "close"),
    ]:
        Service.objects.create(
            code=code, name=name, parent=catalog, default_priority=priority,
            requires_visit=visit, open_close_kind=kind,
        )

    targets = [(15, 120), (30, 240), (60, 480), (120, 960), (240, 1440)]
    for name, scope, key, start, end in [
        ("项目 A", "project", "A", 420, 1350),
        ("项目 B", "project", "B", 420, 1440),
        ("其他项目", "default", "", 540, 1080),
    ]:
        calendar = Calendar.objects.create(name=name, weekly={str(day): [[start, end]] for day in range(7)})
        package = Package.objects.create(scope=scope, scope_key=key, calendar=calendar)
        for index, (response, resolution) in enumerate(targets, start=1):
            Rule.objects.create(
                package=package, priority=f"P{index}", response_minutes=response, resolution_minutes=resolution,
            )


class Migration(migrations.Migration):
    dependencies = [("workdesk", "0002_phase_one")]
    operations = [migrations.RunPython(seed_reference_data, migrations.RunPython.noop)]
