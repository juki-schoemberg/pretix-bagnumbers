"""Report fields for pretix-reportgenerator; skipped if it is not installed."""
import pytest

pytest.importorskip("pretix_custom_reports")

from pretix.base.models import Order, OrderPosition  # noqa: E402

from pretix_bagnumbers.models import (  # noqa: E402
    ItemNumberConfig,
    NumberRange,
)
from pretix_bagnumbers.reports import build_fields, report_fields  # noqa: E402
from pretix_bagnumbers.signals import on_order_placed  # noqa: E402

from .conftest import make_order  # noqa: E402


@pytest.fixture
def ranges(event):
    return (
        NumberRange.objects.create(event=event, name="Kinder", start=100, end=199),
        NumberRange.objects.create(event=event, name="Betreuer", start=200),
    )


@pytest.fixture
def items(event, ranges):
    from pretix.base.models import Item
    kid = Item.objects.create(event=event, name="Kind", default_price=0)
    ItemNumberConfig.objects.create(item=kid, number_range=ranges[0])
    staff = Item.objects.create(event=event, name="Betreuer", default_price=0)
    ItemNumberConfig.objects.create(item=staff, number_range=ranges[1])
    plain = Item.objects.create(event=event, name="Ohne Nummer", default_price=0)
    return kid, staff, plain


def test_field_keys(event):
    from pretix_custom_reports.contracts import Base
    order_keys = {f.key for f in report_fields(sender=event, base="order")}
    assert order_keys == {
        "plugin.pretix_bagnumbers.number",
        "plugin.pretix_bagnumbers.range",
        "plugin.pretix_bagnumbers.count",
    }
    pos_keys = {f.key for f in report_fields(sender=event, base="orderposition")}
    assert pos_keys == {"plugin.pretix_bagnumbers.number", "plugin.pretix_bagnumbers.range"}
    assert all(f.provider == "pretix_bagnumbers" for f in build_fields(Base.ORDER))


def test_range_choices(event, ranges):
    from pretix_custom_reports.contracts import Base, FieldContext
    field = next(f for f in build_fields(Base.ORDERPOSITION) if f.key.endswith(".range"))
    ctx = FieldContext(event=event, base=Base.ORDERPOSITION)
    assert field.choices(ctx) == [("Kinder", "Kinder"), ("Betreuer", "Betreuer")]


def _annotate(qs, base, event):
    from pretix_custom_reports.contracts import FieldContext
    ctx = FieldContext(event=event, base=base)
    for f in build_fields(base):
        qs = qs.annotate(**f.annotation(ctx))
    return qs


def test_position_annotations(event, items):
    from pretix_custom_reports.contracts import Base
    kid, staff, plain = items
    order = make_order(event, kid, "A1")
    OrderPosition.objects.create(order=order, item=staff, price=0)
    OrderPosition.objects.create(order=order, item=plain, price=0)
    on_order_placed(sender=event, order=order)

    rows = {
        p.item_id: p
        for p in _annotate(OrderPosition.objects.filter(order=order), Base.ORDERPOSITION, event)
    }
    assert (rows[kid.pk].pbn_number, rows[kid.pk].pbn_range) == (100, "Kinder")
    assert (rows[staff.pk].pbn_number, rows[staff.pk].pbn_range) == (200, "Betreuer")
    assert (rows[plain.pk].pbn_number, rows[plain.pk].pbn_range) == (None, None)


def test_order_annotations(event, items):
    from pretix_custom_reports.contracts import Base
    kid, staff, plain = items
    first = make_order(event, staff, "B1")
    OrderPosition.objects.create(order=first, item=kid, price=0)
    on_order_placed(sender=event, order=first)
    second = make_order(event, plain, "B2")
    on_order_placed(sender=event, order=second)

    rows = {o.code: o for o in _annotate(Order.objects.filter(event=event), Base.ORDER, event)}
    assert (rows["B1"].pbn_number, rows["B1"].pbn_range, rows["B1"].pbn_count) == (100, "Kinder", 2)
    assert (rows["B2"].pbn_number, rows["B2"].pbn_range, rows["B2"].pbn_count) == (None, None, 0)


def test_registered_in_field_registry(event):
    """The fields reach the report generator's registry when the plugin is active."""
    from pretix_custom_reports.contracts import Base
    from pretix_custom_reports.registry.library import field_registry
    keys = set(field_registry().keys(event, Base.ORDERPOSITION))
    assert "plugin.pretix_bagnumbers.number" in keys


def test_compiled_report_filters_and_sorts(event, items):
    """End to end through the report generator's compiler: filter on the range,
    sort by bag number."""
    from pretix_custom_reports.contracts import validate_portable_document
    from pretix_custom_reports.query.compiler import compile_report
    from pretix_custom_reports.registry.library import field_registry
    kid, staff, plain = items
    for code, item in (("C1", kid), ("C2", staff), ("C3", kid)):
        order = make_order(event, item, code)
        on_order_placed(sender=event, order=order)
    Order.objects.filter(event=event).update(status=Order.STATUS_PAID)

    doc = validate_portable_document({
        "schema_version": 1,
        "name": "Taschennummern",
        "meta": {},
        "definition": {
            "schema_version": 1,
            "base": "orderposition",
            "columns": [
                {"field": "order.code"},
                {"field": "plugin.pretix_bagnumbers.number"},
                {"field": "plugin.pretix_bagnumbers.range"},
            ],
            "filters": {"op": "and", "children": [
                {"field": "plugin.pretix_bagnumbers.range", "operator": "exact", "value": "Kinder"},
            ]},
            "sorting": [{"field": "plugin.pretix_bagnumbers.number", "direction": "desc"}],
            "options": {
                "include_canceled_positions": False,
                "include_testmode_orders": False,
                "row_limit": None,
            },
        },
    })
    compiled = compile_report(doc.definition, event, field_registry())
    assert [tuple(row) for row in compiled.iter_rows()] == [
        ("C3", 101, "Kinder"),
        ("C1", 100, "Kinder"),
    ]
