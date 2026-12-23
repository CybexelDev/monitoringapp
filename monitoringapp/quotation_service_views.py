"""Database-driven quotation service management APIs."""
import json
from functools import wraps
from django.db import transaction, IntegrityError
from django.http import JsonResponse, Http404
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_http_methods
from .models import QuotationServiceTemplate, QuotationSubServiceTemplate

MAIN_FIELDS = ('overview','objectives','scope','features','deliverables','execution','terms')
SUB_FIELDS = ('description','objectives','scope','features','deliverables','execution','terms')


def api(fn):
    @wraps(fn)
    def wrapped(request, *args, **kwargs):
        from .views import _accounts_user
        if not request.session.get('user_id'):
            return error('Session expired. Please login again.', 401)
        actor = _accounts_user(request)
        if actor is None:
            return error('Access denied.', 403)
        try:
            return fn(request, actor, *args, **kwargs)
        except (ValueError, TypeError, OverflowError) as exc:
            return error(str(exc) or 'Invalid request.')
        except Http404:
            return error("Record not found.", 404)
        except IntegrityError:
            return error('Duplicate value or conflicting change. Please refresh and try again.', 409)
    return wrapped


def error(message, status=400):
    return JsonResponse({'success':False,'error':message}, status=status)


def ok(**data):
    return JsonResponse({'success':True, **data})


def body(request):
    if len(request.body) > 1_000_000:
        raise ValueError('Quotation data is too large.')
    data=json.loads(request.body.decode('utf-8'))
    if not isinstance(data,dict):
        raise ValueError('Expected a JSON object.')
    return data


def txt(value, maxlen=20000, required=False):
    if value is None:
        value=''
    if not isinstance(value,str):
        raise ValueError('Expected text.')
    value=value.strip()
    if len(value)>maxlen or (required and not value):
        raise ValueError(f'Enter valid text (maximum {maxlen} characters).')
    return value


def integer(value, minimum=1, maximum=1_000_000):
    if isinstance(value,bool) or not str(value).isascii() or not str(value).isdigit():
        raise ValueError('Enter a valid whole number.')
    result=int(value)
    if not minimum<=result<=maximum:
        raise ValueError('Whole number is out of range.')
    return result


def boolean(value):
    if not isinstance(value,bool):
        raise ValueError('Expected true or false.')
    return value


def template_json(obj, include_children=True):
    fields=MAIN_FIELDS if isinstance(obj,QuotationServiceTemplate) else SUB_FIELDS
    result={'id':obj.pk,'name':obj.name,'timeline':obj.timeline,'is_active':obj.is_active,
        'sort_order':obj.sort_order, **{k:getattr(obj,k) for k in fields}}
    if isinstance(obj,QuotationServiceTemplate):
        if include_children:
            result['sub_services']=[template_json(s) for s in obj.sub_services.all()]
    else:
        result['service_id']=obj.service_id
    return result


def edit_template(obj, data, fields):
    for k in ('name','timeline',*fields):
        if k in data or obj.pk is None:
            setattr(obj,k,txt(data.get(k,''),200 if k in ('name','timeline') else 20000,k=='name'))
    if 'sort_order' in data:
        obj.sort_order=integer(data['sort_order'],0)
    if 'is_active' in data:
        obj.is_active=boolean(data['is_active'])
    obj.save()
    return obj


@never_cache
@require_http_methods(['GET','POST'])
@api
def accounts_quotation_services(request, actor):
    if request.method=='GET':
        rows=QuotationServiceTemplate.objects.prefetch_related('sub_services')
        active_only=request.GET.get('active_only') == '1'
        if active_only:
            rows=rows.filter(is_active=True)
        result=[template_json(s) for s in rows]
        if active_only:
            for service in result:
                service['sub_services']=[s for s in service['sub_services'] if s['is_active']]
        return ok(services=result)
    with transaction.atomic():
        obj=edit_template(QuotationServiceTemplate(),body(request),MAIN_FIELDS)
    return ok(service=template_json(obj),message='Service added successfully.')


@never_cache
@require_POST
@api
def accounts_quotation_service_update(request, actor, pk):
    with transaction.atomic():
        obj=get_object_or_404(QuotationServiceTemplate.objects.select_for_update(),pk=pk)
        edit_template(obj,body(request),MAIN_FIELDS)
    return ok(service=template_json(obj),message='Service updated successfully.')


@never_cache
@require_POST
@api
def accounts_quotation_service_delete(request, actor, pk):
    with transaction.atomic():
        obj=get_object_or_404(QuotationServiceTemplate.objects.select_for_update(),pk=pk)
        obj.delete()  # existing quotation snapshots survive SET_NULL
    return ok(message='Service deleted successfully.')


@never_cache
@require_POST
@api
def accounts_quotation_subservice_add(request, actor, pk):
    with transaction.atomic():
        parent=get_object_or_404(QuotationServiceTemplate.objects.select_for_update(),pk=pk)
        obj=edit_template(QuotationSubServiceTemplate(service=parent),body(request),SUB_FIELDS)
    return ok(sub_service=template_json(obj),message='Sub-service added successfully.')


@never_cache
@require_POST
@api
def accounts_quotation_subservice_update(request, actor, pk):
    with transaction.atomic():
        obj=get_object_or_404(QuotationSubServiceTemplate.objects.select_for_update(),pk=pk)
        edit_template(obj,body(request),SUB_FIELDS)
    return ok(sub_service=template_json(obj),message='Sub-service updated successfully.')


@never_cache
@require_POST
@api
def accounts_quotation_subservice_delete(request, actor, pk):
    with transaction.atomic():
        get_object_or_404(QuotationSubServiceTemplate.objects.select_for_update(),pk=pk).delete()
    return ok(message='Sub-service deleted successfully.')


# ============================================================
# QUOTATION PRICING AND PAYMENT VALIDATION
# ============================================================

import re
from decimal import Decimal, ROUND_HALF_UP

from .models import QuotationServiceItem

CENT = Decimal('0.01')
ZERO = Decimal('0.00')
LIMIT = Decimal('1000000000000')
BILLING = {'one_time', 'monthly', 'yearly'}


def _money(raw, label, allow_blank=True):
    value = str(raw if raw is not None else '').strip()
    if not value and allow_blank:
        return ZERO
    if not re.fullmatch(r'[0-9]{1,12}(?:\.[0-9]{1,2})?', value):
        raise ValueError(f'Enter a valid {label}.')
    amount = Decimal(value).quantize(CENT)
    if amount >= LIMIT:
        raise ValueError(f'{label} exceeds the supported limit.')
    return amount


def _rate(raw, label):
    value = _money(raw, label)
    if value > 100:
        raise ValueError(f'{label} must be between 0 and 100%.')
    return value


def _percentage(amount, rate):
    return (amount * rate / 100).quantize(CENT, rounding=ROUND_HALF_UP)


def _text(raw, limit, label, required=False):
    if not isinstance(raw, str):
        raise ValueError(f'Invalid {label}.')
    value = raw.strip()
    if len(value) > limit or (required and not value):
        raise ValueError(f'Invalid {label}.')
    return value


def prepare_quotation_pricing(metadata):
    """Returns None for legacy quotations; validates Phase 5 data otherwise."""
    cfg = metadata.get('pricing_config')
    if cfg is None:
        return None
    if (metadata.get('service_editor_version') != 1 or not isinstance(cfg, dict)
            or cfg.get('version') != 1):
        raise ValueError('Invalid quotation pricing configuration.')
    selection = metadata.get('service_selection')
    if not isinstance(selection, list) or not 1 <= len(selection) <= 500:
        raise ValueError('Choose at least one service (maximum 500).')
    items, names, keys, template_ids = [], set(), set(), set()
    subtotal = ZERO
    for entry in selection:
        if not isinstance(entry, dict) or not isinstance(entry.get('service'), dict):
            raise ValueError('Invalid service selection.')
        service = entry['service']
        name = _text(service.get('name', ''), 200, 'service name', True)
        key = _text(entry.get('key', ''), 100, 'service key', True)
        if name.casefold() in names or key in keys:
            raise ValueError('Duplicate quotation service.')
        names.add(name.casefold()); keys.add(key)
        billing = entry.get('billing_type', 'one_time')
        if not isinstance(billing, str) or billing not in BILLING:
            raise ValueError('Invalid billing type.')
        quantity = str(entry.get('quantity', '')).strip()
        if not re.fullmatch(r'[0-9]{1,7}', quantity) or not 1 <= int(quantity) <= 1000000:
            raise ValueError(f'Invalid quantity for {name}.')
        quantity = int(quantity)
        raw_price = str(entry.get('unit_price') or '').strip().replace(',', '').replace('\u20b9', '')
        price = _money(raw_price, f'price for {name}') if raw_price else None
        if price is not None:
            subtotal += price * quantity
        custom = entry.get('is_custom', False)
        if not isinstance(custom, bool):
            raise ValueError('Invalid custom service flag.')
        tid = entry.get('template_id')
        if tid is not None:
            raw_id = str(tid)
            if not re.fullmatch(r'[0-9]{1,18}', raw_id) or int(raw_id) < 1 or custom:
                raise ValueError('Invalid service template ID.')
            tid = int(raw_id)
            if tid in template_ids:
                raise ValueError('Duplicate service template.')
            template_ids.add(tid)
        if not custom and tid is None:
            raise ValueError('Service template reference missing.')
        children = entry.get('available_sub_services', [])
        selected = entry.get('selected_sub_ids', [])
        if not isinstance(children, list) or not isinstance(selected, list) or len(children) > 500 or len(selected) > 500:
            raise ValueError('Invalid sub-service selection.')
        if not all(isinstance(c, dict) and isinstance(c.get('id'), (int, str)) for c in children):
            raise ValueError('Invalid sub-service content.')
        if not all(isinstance(s, (int, str)) for s in selected):
            raise ValueError('Invalid sub-service reference.')
        chosen_ids = set(map(str, selected))
        if not chosen_ids.issubset({str(c['id']) for c in children}):
            raise ValueError('Unknown selected sub-service.')
        items.append(dict(service_template_id=tid, service_name=name, is_custom=custom,
                          content_data={'key': key, 'service': service, 'selected_sub_services': [c for c in children if str(c['id']) in chosen_ids]},
                          timeline=_text(service.get('timeline', ''), 200, 'timeline'),
                          billing_type=billing, quantity=quantity, unit_price=price, sort_order=len(items)))
    if subtotal >= LIMIT:
        raise ValueError('Subtotal exceeds the supported limit.')
    discount_type = cfg.get('discount_type')
    advance_type = cfg.get('advance_type')
    if discount_type not in ('percent', 'fixed') or advance_type not in ('percent', 'fixed'):
        raise ValueError('Invalid discount or advance type.')
    discount = (_percentage(subtotal, _rate(cfg.get('discount_value'), 'discount'))
                if discount_type == 'percent' else _money(cfg.get('discount_value'), 'discount'))
    if discount > subtotal:
        raise ValueError('Discount cannot exceed subtotal.')
    taxable = subtotal - discount
    tax = _percentage(taxable, _rate(cfg.get('gst_rate'), 'GST rate'))
    total = taxable + tax
    if total >= LIMIT:
        raise ValueError('Total exceeds the supported limit.')
    advance = (_percentage(total, _rate(cfg.get('advance_value'), 'advance'))
               if advance_type == 'percent' else _money(cfg.get('advance_value'), 'advance'))
    if advance > total:
        raise ValueError('Advance cannot exceed total.')
    balance = total - advance
    _text(cfg.get('terms', ''), 1500, 'payment terms')
    milestones = cfg.get('milestones', [])
    if not isinstance(milestones, list) or len(milestones) > 10:
        raise ValueError('Invalid payment milestones.')
    milestone_total = ZERO
    for milestone in milestones:
        if not isinstance(milestone, dict):
            raise ValueError('Invalid milestone.')
        _text(milestone.get('name', ''), 100, 'milestone name', True)
        amount = _money(milestone.get('amount'), 'milestone amount', False)
        if amount <= ZERO:
            raise ValueError('Milestone amount must be greater than zero.')
        milestone_total += amount
    if milestones and milestone_total != balance:
        raise ValueError('Milestone amounts must equal the remaining balance.')
    if _money(metadata.get('total_amount'), 'quotation total', False) != total:
        raise ValueError('Pricing total mismatch. Recheck the quotation.')
    amounts = dict(subtotal=subtotal, discount=discount, tax_amount=tax,
                   total_amount=total, advance_amount=advance, balance_amount=balance)
    metadata.update({key: str(value.quantize(CENT)) for key, value in amounts.items()})
    return {'amounts': amounts, 'items': items}


def persist_quotation_pricing(quotation, pricing):
    """Must run inside the existing transaction.atomic() block."""
    if pricing is None:
        return
    for field in ('subtotal', 'discount', 'tax_amount', 'total_amount'):
        setattr(quotation, field, pricing['amounts'][field])
    quotation.save(update_fields=['subtotal', 'discount', 'tax_amount', 'total_amount', 'updated_at'])
    ids = {item['service_template_id'] for item in pricing['items'] if item['service_template_id'] is not None}
    # Saved template snapshots remain usable even when a catalog template is deleted.
    existing = set(QuotationServiceTemplate.objects.select_for_update().filter(pk__in=ids).values_list('pk', flat=True))
    quotation.service_items.all().delete()
    new_items = []
    for entry in pricing['items']:
        item = dict(entry)
        if item['service_template_id'] not in existing:
            item['service_template_id'] = None
        new_items.append(QuotationServiceItem(quotation=quotation, **item))
    QuotationServiceItem.objects.bulk_create(new_items)

# ============================================================
# Phase 6: quotation revisions (all writes under quotation lock)
# ============================================================
from copy import deepcopy
from django.utils import timezone
from datetime import date
from .models import AccountsQuotation, QuotationRevision, AccountsQuotationTemplate

_REV_TEXT = ('quotation_number', 'customer_name', 'company_name', 'customer_email',
             'customer_phone', 'customer_address', 'project_title', 'project_description', 'status')
_REV_MONEY = ('subtotal', 'discount', 'tax_amount', 'total_amount')
_REV_ITEM = ('service_template_id', 'service_name', 'is_custom', 'content_data',
             'timeline', 'billing_type', 'quantity', 'unit_price', 'sort_order')


def quotation_snapshot(quotation):
    data = {field: getattr(quotation, field) for field in _REV_TEXT}
    data.update({field: str(getattr(quotation, field)) for field in _REV_MONEY})
    data.update(quotation_date=quotation.quotation_date.isoformat(),
                valid_until=quotation.valid_until.isoformat() if quotation.valid_until else None,
                template_id=quotation.template_id, document_data=deepcopy(quotation.document_data or {}))
    data['service_items'] = []
    for row in quotation.service_items.values(*_REV_ITEM):
        row['unit_price'] = str(row['unit_price']) if row['unit_price'] is not None else None
        data['service_items'].append(row)
    return data


def _revision_summary(previous, current):
    labels = []
    for label, keys in (
        ('Quotation number', ('quotation_number',)),
        ('Customer details', ('customer_name','company_name','customer_email','customer_phone','customer_address')),
        ('Dates', ('quotation_date','valid_until')),
        ('Pricing', _REV_MONEY), ('Status', ('status',)),
        ('Service details', ('service_items',)),
        ('Document / payment terms', ('document_data','project_title','project_description','template_id')),
    ):
        if any(previous.get(k) != current.get(k) for k in keys):
            labels.append(label)
    return 'Updated: ' + ', '.join(labels) if labels else 'Quotation saved.'


def record_quotation_revision(quotation, actor, action='updated', summary=''):
    """Call inside transaction.atomic(); existing quotations must be row-locked."""
    snapshot = quotation_snapshot(quotation)
    previous = quotation.revisions.first()
    if action == 'updated' and previous and previous.snapshot == snapshot:
        return previous
    if not summary:
        summary = (_revision_summary(previous.snapshot, snapshot) if previous else 'Original quotation created.')
    return QuotationRevision.objects.create(
        quotation=quotation, version=(previous.version + 1 if previous else 1),
        action=action, snapshot=snapshot, change_summary=summary,
        edited_by=actor, actor_name=(str(getattr(actor, 'name', '') or getattr(actor, 'username', '') or '')[:255]),
    )


def ensure_quotation_revision(quotation):
    """Capture the original saved state before the first edit; no invented editor/date."""
    if not quotation.revisions.exists():
        record_quotation_revision(quotation, None, 'created', 'Baseline captured from an existing quotation.')


@never_cache
@require_http_methods(['GET'])
@api
def accounts_quotation_history(request, actor, pk):
    quotation = get_object_or_404(AccountsQuotation, pk=pk)
    rows = quotation.revisions.values('id','version','action','change_summary','actor_name','created_at')
    items = [dict(r, created_at=timezone.localtime(r['created_at']).isoformat()) for r in rows]
    return ok(quotation_number=quotation.quotation_number, revisions=items,
              current_version=items[0]['version'] if items else 0)


@never_cache
@require_http_methods(['GET'])
@api
def accounts_quotation_revision_view(request, actor, pk, revision_id):
    from .views import _clean_quotation_pages
    revision = get_object_or_404(QuotationRevision, quotation_id=pk, pk=revision_id)
    snap = revision.snapshot
    pages = snap.get('document_data', {}).get('pages', [])
    if not isinstance(pages, list) or not pages or not all(isinstance(p, str) for p in pages):
        raise ValueError('Saved revision pages are unavailable.')
    return ok(quotation={'quotation_number': snap['quotation_number'], 'pages': _clean_quotation_pages(pages),
                         'metadata': snap.get('document_data', {}).get('metadata', {})}, version=revision.version)


@never_cache
@require_POST
@api
def accounts_quotation_revision_restore(request, actor, pk, revision_id):
    from .views import _clean_quotation_pages
    data = body(request)
    with transaction.atomic():
        quotation = get_object_or_404(AccountsQuotation.objects.select_for_update(), pk=pk)
        revision = get_object_or_404(QuotationRevision, quotation=quotation, pk=revision_id)
        latest = quotation.revisions.first()
        if not latest or data.get('expected_version') != latest.version:
            return error('Quotation changed. Reopen history and try again.', 409)
        if latest.pk == revision.pk:
            raise ValueError('This is already the latest revision.')
        snap = deepcopy(revision.snapshot)
        number = snap['quotation_number']
        if AccountsQuotation.objects.filter(quotation_number__iexact=number).exclude(pk=pk).exists():
            raise ValueError('The previous quotation number is now used by another quotation.')
        doc = snap['document_data']
        pages = doc.get('pages', [])
        if not isinstance(pages, list) or not 1 <= len(pages) <= 50 or not all(isinstance(p,str) and len(p)<=200000 for p in pages):
            raise ValueError('Saved revision pages are invalid.')
        doc['pages'] = _clean_quotation_pages(pages)
        # Preserve any live state not captured by an older revision hook.
        record_quotation_revision(quotation, actor, 'updated', 'State before restore.')
        for field in _REV_TEXT:
            setattr(quotation, field, snap[field])
        for field in _REV_MONEY:
            setattr(quotation, field, Decimal(snap[field]))
        quotation.quotation_date = date.fromisoformat(snap['quotation_date'])
        quotation.valid_until = date.fromisoformat(snap['valid_until']) if snap['valid_until'] else None
        tid = snap.get('template_id')
        quotation.template_id = tid if tid and AccountsQuotationTemplate.objects.filter(pk=tid).exists() else None
        quotation.document_data = doc
        # A restored quotation is a draft; it must be reviewed before being sent again.
        quotation.status = 'draft'
        quotation.save()
        items = snap.get('service_items', [])
        ids = {r['service_template_id'] for r in items if r.get('service_template_id') is not None}
        existing = set(QuotationServiceTemplate.objects.select_for_update().filter(pk__in=ids).values_list('pk', flat=True))
        quotation.service_items.all().delete()
        records = []
        for row in items:
            if row['service_template_id'] not in existing:
                row['service_template_id'] = None
            row['unit_price'] = Decimal(row['unit_price']) if row['unit_price'] is not None else None
            records.append(QuotationServiceItem(quotation=quotation, **row))
        QuotationServiceItem.objects.bulk_create(records)
        restored = record_quotation_revision(quotation, actor, 'restored', f'Restored version {revision.version} as a draft.')
    return ok(message='Quotation restored successfully as a draft.', version=restored.version)


def record_quotation_creation(quotation, actor):
    metadata = (quotation.document_data or {}).get('metadata', {})
    source = metadata.get('duplicate_source_id')
    if isinstance(source, int) and not isinstance(source, bool) and 0 < source < 2**63 and source != quotation.pk:
        original = AccountsQuotation.objects.filter(pk=source).values_list('quotation_number', flat=True).first()
        if original:
            return record_quotation_revision(quotation, actor, 'duplicated', f'Duplicated from {original}.')
    return record_quotation_revision(quotation, actor, 'created')
