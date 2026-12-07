from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError, PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import F, Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from inventory.auth import admin_required, operator_required
from inventory.models import Condition, EquipmentType, EquipmentUnit, StockBalance
from .forms import MovementForm, MalfunctionForm, RepairForm, IssueForm, IssueItemFormSet, ReturnForm, BulkReturnForm, InventoryForm
from .models import StockMovement, Malfunction, Repair, Issue, IssueItem, InventoryCheck, InventoryCheckItem
from .services import move_stock, register_malfunction, create_issue, return_item, return_by_condition, start_inventory, complete_inventory, complete_repair, log


@operator_required
def movement_form(request, equipment_pk):
    equipment = get_object_or_404(EquipmentType, pk=equipment_pk, active=True)
    form = MovementForm(request.POST or None, equipment=equipment)
    if equipment.mode == EquipmentType.UNIT:
        form.fields['kind'].choices = [x for x in form.fields['kind'].choices if x[0] not in ('receipt', 'adjustment')]
    if request.method == 'POST' and form.is_valid():
        try:
            if equipment.mode == EquipmentType.UNIT and form.cleaned_data['kind'] in ('receipt', 'adjustment'): raise ValidationError('Для поштучного учёта используйте карточку экземпляра.')
            move_stock(equipment=equipment, user=request.user, **form.cleaned_data)
            messages.success(request, 'Операция сохранена.')
            return redirect('equipment_detail', pk=equipment.pk)
        except ValidationError as exc: form.add_error(None, exc)
    return render(request, 'form.html', {'title': f'Операция: {equipment.name}', 'form': form, 'back_url': 'equipment_list'})


@login_required
def malfunction_list(request):
    return render(request, 'malfunctions.html', {'page': Paginator(Malfunction.objects.select_related('equipment', 'unit', 'author').order_by('-id'), 25).get_page(request.GET.get('page'))})


@operator_required
def malfunction_form(request):
    form = MalfunctionForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        try:
            obj = register_malfunction(user=request.user, **form.cleaned_data)
            messages.success(request, 'Неисправность зарегистрирована.')
            return redirect('malfunction_detail', pk=obj.pk)
        except ValidationError as exc: form.add_error(None, exc)
    return render(request, 'form.html', {'title': 'Регистрация неисправности', 'form': form, 'back_url': 'malfunction_list'})


@login_required
def malfunction_detail(request, pk):
    obj = get_object_or_404(Malfunction.objects.select_related('equipment', 'unit', 'location', 'author'), pk=pk)
    return render(request, 'malfunction_detail.html', {'obj': obj, 'repairs': obj.repairs.select_related('responsible')})


@operator_required
@require_POST
def malfunction_status(request, pk):
    obj = get_object_or_404(Malfunction, pk=pk)
    status = request.POST.get('status')
    if status not in dict(Malfunction.STATUSES): raise ValidationError('Неверный статус.')
    if status in ('resolved', 'irreparable') and not (request.user.is_superuser or request.user.groups.filter(name='Администратор').exists()): raise PermissionDenied
    if status in ('resolved', 'irreparable') and not request.POST.get('resolution', '').strip(): raise ValidationError('Укажите решение.')
    with transaction.atomic():
        obj = Malfunction.objects.select_for_update().get(pk=pk)
        if obj.status in ('resolved', 'irreparable'): raise ValidationError('Неисправность уже закрыта.')
        if status in ('resolved', 'irreparable') and obj.repairs.filter(completed_at__isnull=True).exists(): raise ValidationError('Сначала завершите открытый ремонт.')
        if status == 'repair' and obj.status != 'repair':
            source = obj.unit.condition if obj.unit_id else Condition.BROKEN
            move_stock(equipment=obj.equipment, unit=obj.unit, kind='condition', quantity=obj.quantity, user=request.user, reason='Передано на ремонт', source_location=obj.location, destination_location=obj.location, source_condition=source, destination_condition=Condition.REPAIR)
        if status == 'irreparable':
            source = obj.unit.condition if obj.unit_id else (Condition.REPAIR if obj.status == 'repair' else Condition.BROKEN)
            move_stock(equipment=obj.equipment, unit=obj.unit, kind='writeoff', quantity=obj.quantity, user=request.user, reason=request.POST['resolution'], source_location=obj.location, source_condition=source, destination_location=obj.location if obj.unit_id else None, destination_condition=Condition.WRITTEN_OFF if obj.unit_id else '')
        if status == 'resolved':
            source = obj.unit.condition if obj.unit_id else (Condition.REPAIR if obj.status == 'repair' else Condition.BROKEN)
            move_stock(equipment=obj.equipment, unit=obj.unit, kind='condition', quantity=obj.quantity, user=request.user, reason=request.POST['resolution'], source_location=obj.location, destination_location=obj.location, source_condition=source, destination_condition=Condition.GOOD)
        obj.status = status
        obj.resolution = request.POST.get('resolution', '')
        if status in ('resolved', 'irreparable'): obj.closed_at = timezone.localdate()
        obj.save(update_fields=['status', 'resolution', 'closed_at'])
        log(request.user, 'malfunction_status', obj, dict(Malfunction.STATUSES)[status])
    return redirect('malfunction_detail', pk=pk)


@operator_required
def repair_form(request, malfunction_pk):
    obj = get_object_or_404(Malfunction, pk=malfunction_pk)
    form = RepairForm(request.POST or None, initial={'responsible': request.user, 'started_at': timezone.localdate()})
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            if obj.status in ('resolved', 'irreparable'): raise ValidationError('Неисправность закрыта.')
            if obj.repairs.filter(completed_at__isnull=True).exists(): raise ValidationError('Ремонт уже идёт.')
            if obj.status != 'repair':
                source = obj.unit.condition if obj.unit_id else Condition.BROKEN
                move_stock(equipment=obj.equipment, unit=obj.unit, kind='condition', quantity=obj.quantity, user=request.user, reason='Начало ремонта', source_location=obj.location, destination_location=obj.location, source_condition=source, destination_condition=Condition.REPAIR)
            obj.status = 'repair'; obj.save(update_fields=['status'])
            repair = form.save(commit=False); repair.malfunction = obj; repair.save()
            log(request.user, 'repair_start', repair, repair.work)
        return redirect('malfunction_detail', pk=obj.pk)
    return render(request, 'form.html', {'title': 'Начать ремонт', 'form': form, 'back_url': 'malfunction_list'})


@admin_required
@require_POST
def repair_complete(request, pk):
    repair = get_object_or_404(Repair, pk=pk)
    result = request.POST.get('result', '').strip()
    if not result: raise ValidationError('Укажите результат ремонта.')
    complete_repair(repair=repair, result=result, user=request.user)
    return redirect('malfunction_detail', pk=repair.malfunction_id)


@login_required
def issue_list(request):
    for obj in Issue.objects.filter(due_at__lt=timezone.localdate(), status__in=['issued', 'partial']):
        obj.status = 'overdue'; obj.save(update_fields=['status'])
        log(request.user, 'issue_overdue', obj, 'Срок возврата истёк')
    qs = Issue.objects.select_related('responsible', 'author').order_by('-issued_at')
    return render(request, 'issues.html', {'page': Paginator(qs, 25).get_page(request.GET.get('page')), 'today': timezone.localdate()})


@operator_required
def issue_form(request):
    form = IssueForm(request.POST or None, initial={'responsible': request.user})
    items = IssueItemFormSet(request.POST or None, prefix='items')
    if request.method == 'POST' and form.is_valid() and items.is_valid():
        try:
            entries = [d for d in items.cleaned_data if d and not d.get('DELETE')]
            obj = create_issue(author=request.user, entries=entries, **form.cleaned_data)
            messages.success(request, 'Выдача оформлена.')
            return redirect('issue_detail', pk=obj.pk)
        except ValidationError as exc: form.add_error(None, exc)
    availability = {}
    for row in StockBalance.objects.filter(condition=Condition.GOOD, quantity__gt=0).values('equipment_id', 'location_id', 'quantity'):
        availability.setdefault(str(row['equipment_id']), {})[str(row['location_id'])] = row['quantity']
    issued_units = IssueItem.objects.filter(unit__isnull=False, returned_quantity=0).values_list('unit_id', flat=True)
    unit_counts = EquipmentUnit.objects.filter(condition=Condition.GOOD, location__isnull=False).exclude(pk__in=issued_units).values('equipment_id', 'location_id').annotate(quantity=Count('pk'))
    for row in unit_counts:
        availability.setdefault(str(row['equipment_id']), {})[str(row['location_id'])] = row['quantity']
    unit_names = dict(EquipmentType.objects.filter(active=True).values_list('pk', 'unit_name'))
    has_errors = request.method == 'POST' and (bool(form.errors) or bool(items.non_form_errors()) or any(bool(entry.errors) for entry in items.forms))
    return render(request, 'issue_form.html', {'form': form, 'items': items, 'availability': availability, 'unit_names': unit_names, 'has_errors': has_errors})


@login_required
def issue_detail(request, pk):
    obj = get_object_or_404(Issue.objects.select_related('responsible', 'author'), pk=pk)
    items = list(obj.items.select_related('equipment', 'unit', 'source_location'))
    for item in items:
        labels = dict(Condition.choices)
        labels['unknown'] = 'Ранее возвращено (без детализации)'
        item.return_summary = ', '.join(f'{labels.get(value, value)}: {count}' for value, count in (item.returned_by_condition or {}).items() if count)
    return render(request, 'issue_detail.html', {'obj': obj, 'items': items})


@operator_required
def return_form(request, pk):
    item = get_object_or_404(IssueItem.objects.select_related('equipment', 'issue'), pk=pk)
    remaining = item.quantity - item.returned_quantity
    if remaining <= 0: raise ValidationError('Вся позиция уже возвращена.')
    bulk = item.equipment.mode == EquipmentType.BULK
    form = BulkReturnForm(request.POST or None, remaining=remaining) if bulk else ReturnForm(request.POST or None, initial={'quantity': 1})
    if request.method == 'POST' and form.is_valid():
        try:
            if bulk: return_by_condition(item=item, quantities=form.cleaned_data['quantities'], note=form.cleaned_data['note'], user=request.user)
            else: return_item(item=item, user=request.user, **form.cleaned_data)
            messages.success(request, 'Возврат сохранён.')
            return redirect('issue_detail', pk=item.issue_id)
        except ValidationError as exc: form.add_error(None, exc)
    return render(request, 'form.html', {'title': f'Возврат: {item.equipment.name} · осталось {remaining} {item.equipment.unit_name}', 'form': form, 'back_url': 'issue_list'})


@login_required
def inventory_list(request):
    return render(request, 'inventories.html', {'page': Paginator(InventoryCheck.objects.select_related('author').order_by('-started_at'), 25).get_page(request.GET.get('page'))})


@admin_required
def inventory_form(request):
    form = InventoryForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        obj = start_inventory(user=request.user, **form.cleaned_data)
        return redirect('inventory_detail', pk=obj.pk)
    return render(request, 'form.html', {'title': 'Новая проверка', 'form': form, 'back_url': 'inventory_list'})


@login_required
def inventory_detail(request, pk):
    obj = get_object_or_404(InventoryCheck, pk=pk)
    return render(request, 'inventory_detail.html', {'obj': obj, 'items': obj.items.select_related('equipment', 'unit', 'location').order_by('id')})


@operator_required
@require_POST
def inventory_count(request, pk):
    item = get_object_or_404(InventoryCheckItem.objects.select_related('inventory_check'), pk=pk)
    value = request.POST.get('actual_quantity', '')
    try: value = int(value)
    except ValueError: raise ValidationError('Введите целое количество.')
    if value < 0 or (item.unit_id and value > 1): raise ValidationError('Недопустимое фактическое количество.')
    with transaction.atomic():
        check = InventoryCheck.objects.select_for_update().get(pk=item.inventory_check_id)
        if check.status != 'draft': raise PermissionDenied
        item.actual_quantity = value; item.save(update_fields=['actual_quantity'])
        log(request.user, 'inventory_count', item, f'Факт: {value}')
    return redirect('inventory_detail', pk=item.inventory_check_id)


@admin_required
@require_POST
def inventory_complete(request, pk):
    obj = get_object_or_404(InventoryCheck, pk=pk)
    try: complete_inventory(obj, request.user)
    except ValidationError as exc: messages.error(request, '; '.join(exc.messages))
    return redirect('inventory_detail', pk=pk)
