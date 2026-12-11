"""Fields for pretix-reportgenerator (``pretix_custom_reports``).

Only imported if the report generator is installed (see ``apps.py``). All values
are annotated as ``Subquery`` so the report query never gets extra rows.

Per position the bag number and its number range are available. An order can
have several numbered positions, so per order there is the lowest bag number,
their range and how many numbers the order holds.
"""
from django.db.models import Count, Min, OuterRef, Subquery
from django.db.models.functions import Coalesce
from django.dispatch import receiver
from django.utils.translation import gettext_lazy as _

from pretix_custom_reports.contracts import (
    Base,
    DataType,
    FieldContext,
    Operator,
    ReportField,
    plugin_field_key,
)
from pretix_custom_reports.registry.signals import register_report_fields

from .models import BagNumber

APP_LABEL = "pretix_bagnumbers"
GROUP = _("Bag numbers")
PREFIX = "pbn_"

NUMBER_OPERATORS = (
    Operator.EXACT,
    Operator.BETWEEN,
    Operator.GTE,
    Operator.LTE,
    Operator.IS_EMPTY,
    Operator.IS_NOT_EMPTY,
)
RANGE_OPERATORS = (
    Operator.EXACT,
    Operator.IN,
    Operator.IS_EMPTY,
    Operator.IS_NOT_EMPTY,
)


def _range_choices(ctx: FieldContext):
    return [
        (name, name)
        for name in ctx.event.bagnumber_ranges.order_by("start").values_list("name", flat=True)
    ]


# --- per position ----------------------------------------------------------


def _position_qs(ctx: FieldContext):
    return BagNumber.objects.filter(event=ctx.event, position_id=OuterRef("pk"))


def _position_number(ctx: FieldContext):
    return {PREFIX + "number": Subquery(_position_qs(ctx).values("number")[:1])}


def _position_range(ctx: FieldContext):
    return {PREFIX + "range": Subquery(_position_qs(ctx).values("number_range__name")[:1])}


# --- per order -------------------------------------------------------------


def _order_qs(ctx: FieldContext):
    return BagNumber.objects.filter(
        event=ctx.event,
        position__order_id=OuterRef("pk"),
        position__canceled=False,
    ).order_by().values("position__order_id")


def _order_min_number(ctx: FieldContext):
    return {PREFIX + "number": Subquery(_order_qs(ctx).annotate(v=Min("number")).values("v")[:1])}


def _order_min_range(ctx: FieldContext):
    qs = BagNumber.objects.filter(
        event=ctx.event,
        position__order_id=OuterRef("pk"),
        position__canceled=False,
    ).order_by("number")
    return {PREFIX + "range": Subquery(qs.values("number_range__name")[:1])}


def _order_count(ctx: FieldContext):
    return {
        PREFIX + "count": Coalesce(
            Subquery(_order_qs(ctx).annotate(c=Count("id")).values("c")[:1]), 0
        )
    }


def build_fields(base):
    if base is Base.ORDERPOSITION:
        return [
            ReportField(
                key=plugin_field_key(APP_LABEL, "number"),
                label=_("Bag number"),
                group=GROUP,
                datatype=DataType.INTEGER,
                bases=(base,),
                orm_path=PREFIX + "number",
                annotation=_position_number,
                filter_operators=NUMBER_OPERATORS,
                sortable=True,
                provider=APP_LABEL,
            ),
            ReportField(
                key=plugin_field_key(APP_LABEL, "range"),
                label=_("Number range"),
                group=GROUP,
                datatype=DataType.CHOICE,
                bases=(base,),
                orm_path=PREFIX + "range",
                annotation=_position_range,
                choices=_range_choices,
                filter_operators=RANGE_OPERATORS,
                sortable=True,
                provider=APP_LABEL,
            ),
        ]
    return [
        ReportField(
            key=plugin_field_key(APP_LABEL, "number"),
            label=_("Bag number (lowest in order)"),
            group=GROUP,
            datatype=DataType.INTEGER,
            bases=(base,),
            orm_path=PREFIX + "number",
            annotation=_order_min_number,
            filter_operators=NUMBER_OPERATORS,
            sortable=True,
            provider=APP_LABEL,
        ),
        ReportField(
            key=plugin_field_key(APP_LABEL, "range"),
            label=_("Number range (of the lowest bag number)"),
            group=GROUP,
            datatype=DataType.CHOICE,
            bases=(base,),
            orm_path=PREFIX + "range",
            annotation=_order_min_range,
            choices=_range_choices,
            filter_operators=RANGE_OPERATORS,
            sortable=True,
            provider=APP_LABEL,
        ),
        ReportField(
            key=plugin_field_key(APP_LABEL, "count"),
            label=_("Number of bag numbers"),
            group=GROUP,
            datatype=DataType.INTEGER,
            bases=(base,),
            orm_path=PREFIX + "count",
            annotation=_order_count,
            filter_operators=(Operator.EXACT, Operator.BETWEEN, Operator.GTE, Operator.LTE),
            sortable=True,
            provider=APP_LABEL,
        ),
    ]


@receiver(register_report_fields, dispatch_uid="pretix_bagnumbers_report_fields")
def report_fields(sender, base, **kwargs):
    b = Base.coerce(base)
    if b not in (Base.ORDER, Base.ORDERPOSITION):
        return []
    return build_fields(b)
