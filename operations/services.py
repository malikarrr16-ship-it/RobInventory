from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F, Sum
from django.utils import timezone
from inventory.models import AuditLog, Condition, EquipmentType, EquipmentUnit, StockBalance
from .models import StockMovement, Issue, IssueItem, Malfunction, Repair, InventoryCheck, InventoryCheckItem


def log(user, action, obj, description):
    AuditLog.objects.create(user=user, action=action, object_type=obj.__class__.__name__, object_id=obj.pk, description=description)


def _bucket(equipment, location, condition):
    return StockBalance.objects.select_for_update().get_or_create(equipment=equipment, location=location, condition=condition, defaults={'quantity': 0})[0]


@transaction.atomic
def move_stock(*, equipment, kind, quantity, user, reason, source_location=None, destination_location=None, source_condition='', destination_condition='', unit=None):
    equipment = EquipmentType.objects.select_for_update().get(pk=equipment.pk)
    if quantity <= 0: raise ValidationError('Количество должно быть положительным.')
    if not reason.strip(): raise ValidationError('Укажите причину операции.')
    if kind == 'condition' and destination_condition == Condition.GOOD and source_condition != Condition.GOOD and not (user.is_superuser or user.groups.filter(name='Администратор').exists()):
        raise ValidationError('Вернуть оборудование в состояние «Исправно» может только администратор.')
    if equipment.mode == EquipmentType.BULK:
        if unit: raise ValidationError('Экземпляр не относится к количественному учёту.')
        if source_location:
            if not source_condition: raise ValidationError('Укажите исходное состояние.')
            b = _bucket(equipment, source_location, source_condition)
            if b.quantity < quantity:
                if kind == 'issue' and source_condition == Condition.GOOD:
                    other = StockBalance.objects.filter(equipment=equipment, condition=Condition.GOOD).exclude(location=source_location).aggregate(total=Sum('quantity'))['total'] or 0
                    detail = f' В других местах доступно {other} {equipment.unit_name}.' if other else ''
                    raise ValidationError(f'Нельзя выдать {quantity} {equipment.unit_name} «{equipment.name}» из места «{source_location}»: здесь доступно {b.quantity} {equipment.unit_name}.{detail} Проверьте место хранения и количество.')
                raise ValidationError(f'Недостаточный остаток «{equipment.name}» в месте «{source_location}»: доступно {b.quantity} {equipment.unit_name}, требуется {quantity} {equipment.unit_name}.')
            b.quantity -= quantity
            b.save(update_fields=['quantity'])
        if destination_location:
            if not destination_condition: raise ValidationError('Укажите конечное состояние.')
            b = _bucket(equipment, destination_location, destination_condition)
            b.quantity += quantity
            b.save(update_fields=['quantity'])
    else:
        if not unit or quantity != 1 or unit.equipment_id != equipment.pk: raise ValidationError('Выберите один экземпляр этой позиции.')
        unit = EquipmentUnit.objects.select_for_update().get(pk=unit.pk)
        if kind not in ('issue', 'return') and IssueItem.objects.filter(unit=unit, returned_quantity=0).exists(): raise ValidationError('Сначала оформите возврат выданного экземпляра.')
        if kind == 'receipt' and StockMovement.objects.filter(unit=unit, kind='receipt').exists(): raise ValidationError('Экземпляр уже оприходован.')
        if source_location and unit.location_id != source_location.pk: raise ValidationError('Исходное место изменилось.')
        if source_condition and unit.condition != source_condition: raise ValidationError('Состояние изменилось.')
        if destination_location: unit.location = destination_location
        if destination_condition: unit.condition = destination_condition
        if kind == 'writeoff':
            unit.condition = Condition.WRITTEN_OFF
            destination_condition = Condition.WRITTEN_OFF
            destination_location = source_location
        unit.save(update_fields=['location', 'condition'])
    movement = StockMovement.objects.create(equipment=equipment, unit=unit, kind=kind, source_location=source_location, destination_location=destination_location, source_condition=source_condition, destination_condition=destination_condition, quantity=quantity, reason=reason, author=user)
    log(user, kind, movement, reason)
    return movement


@transaction.atomic
def create_unit(*, equipment, code, location, condition, received_at, user, serial_number='', inventory_number='', note=''):
    equipment = EquipmentType.objects.select_for_update().get(pk=equipment.pk)
    if equipment.mode != EquipmentType.UNIT: raise ValidationError('Позиция не ведётся поштучно.')
    unit = EquipmentUnit(equipment=equipment, code=code, location=location, condition=condition, received_at=received_at, serial_number=serial_number, inventory_number=inventory_number, note=note)
    unit.full_clean()
    unit.save()
    move_stock(equipment=equipment, unit=unit, kind='receipt', quantity=1, user=user, reason='Поступление экземпляра', destination_location=location, destination_condition=condition)
    return unit


@transaction.atomic
def create_issue(*, recipient, group, due_at, responsible, author, note, entries):
    if not entries: raise ValidationError('Добавьте хотя бы одну позицию.')
    issue = Issue.objects.create(recipient=recipient, group=group, due_at=due_at, responsible=responsible, author=author, note=note)
    seen_units = set()
    for e in entries:
        equipment = EquipmentType.objects.select_for_update().get(pk=e['equipment'].pk)
        location, unit, quantity = e['location'], e.get('unit'), e['quantity']
        if equipment.mode == EquipmentType.UNIT:
            if not unit or unit.pk in seen_units: raise ValidationError('Экземпляр уже добавлен в выдачу.')
            seen_units.add(unit.pk)
            if IssueItem.objects.filter(unit=unit, returned_quantity=0).exists(): raise ValidationError('Экземпляр уже выдан.')
            unit = EquipmentUnit.objects.select_for_update().get(pk=unit.pk)
            if unit.condition != Condition.GOOD or unit.location_id != location.pk or quantity != 1: raise ValidationError('Экземпляр недоступен для выдачи.')
        item = IssueItem.objects.create(issue=issue, equipment=equipment, unit=unit, source_location=location, quantity=quantity)
        move_stock(equipment=equipment, unit=unit, kind='issue', quantity=quantity, user=author, reason=f'Выдача № {issue.pk} получателю {recipient}', source_location=location, source_condition=Condition.GOOD)
    log(author, 'issue', issue, f'Выдача {recipient}')
    return issue


@transaction.atomic
def return_item(*, item, quantity, condition, user, note=''):
    item = IssueItem.objects.select_for_update(of=('self',)).select_related('issue', 'equipment', 'unit', 'source_location').get(pk=item.pk)
    if quantity <= 0 or item.returned_quantity + quantity > item.quantity: raise ValidationError('Количество возврата превышает невозвращённое.')
    if condition not in Condition.values: raise ValidationError('Выберите состояние возврата.')
    if item.unit and quantity != 1: raise ValidationError('Экземпляр возвращается целиком.')
    move_stock(equipment=item.equipment, unit=item.unit, kind='return', quantity=quantity, user=user, reason=note or f'Возврат по выдаче № {item.issue_id}', destination_location=item.source_location, destination_condition=condition)
    item.returned_quantity += quantity
    breakdown = dict(item.returned_by_condition or {})
    breakdown[condition] = breakdown.get(condition, 0) + quantity
    item.returned_by_condition = breakdown
    item.return_condition = condition if len(breakdown) == 1 else ''
    item.save(update_fields=['returned_quantity', 'return_condition', 'returned_by_condition'])
    issue = item.issue
    remaining = issue.items.exclude(pk=item.pk).filter(returned_quantity__lt=F('quantity')).exists() or item.returned_quantity < item.quantity
    issue.status = ('overdue' if issue.due_at and issue.due_at < timezone.localdate() else 'partial') if remaining else 'returned'
    issue.save(update_fields=['status'])
    log(user, 'return', item, f'Возврат {quantity}; состояние: {Condition(condition).label}; {note}')
    if condition != Condition.GOOD:
        Malfunction.objects.create(equipment=item.equipment, unit=item.unit, location=item.source_location, quantity=quantity, discovered_at=timezone.localdate(), description=note or 'Повреждение при возврате', discovered_by=user.get_username(), author=user)
    return item


@transaction.atomic
def return_by_condition(*, item, quantities, user, note=''):
    item = IssueItem.objects.select_for_update().select_related('equipment').get(pk=item.pk)
    if item.unit_id: raise ValidationError('Экземпляр возвращается с одним состоянием.')
    if any(condition not in Condition.values or not isinstance(count, int) or count < 0 for condition, count in quantities.items()):
        raise ValidationError('Укажите корректные количества по состояниям.')
    total = sum(quantities.values())
    if total < 1 or total > item.quantity - item.returned_quantity:
        raise ValidationError(f'Всего указано {total}, а осталось вернуть {item.quantity - item.returned_quantity}.')
    for condition, count in quantities.items():
        if count:
            return_item(item=item, quantity=count, condition=condition, user=user, note=note)
    return item


@transaction.atomic
def register_malfunction(*, equipment, unit, location, quantity, description, discovered_by, user):
    if not description.strip(): raise ValidationError('Опишите неисправность.')
    if unit:
        if IssueItem.objects.filter(unit=unit, returned_quantity=0).exists(): raise ValidationError('Сначала оформите возврат экземпляра.')
        condition = EquipmentUnit.objects.select_for_update().get(pk=unit.pk).condition
        if condition != Condition.GOOD: raise ValidationError('Экземпляр уже не в исправном состоянии.')
    else:
        condition = Condition.GOOD
    move_stock(equipment=equipment, unit=unit, kind='condition', quantity=quantity, user=user, reason=description, source_location=location, destination_location=location, source_condition=condition, destination_condition=Condition.BROKEN)
    obj = Malfunction.objects.create(equipment=equipment, unit=unit, location=location, quantity=quantity, discovered_at=timezone.localdate(), description=description, discovered_by=discovered_by, author=user)
    log(user, 'malfunction', obj, description)
    return obj


@transaction.atomic
def complete_repair(*, repair, result, user):
    repair = Repair.objects.select_for_update().select_related('malfunction').get(pk=repair.pk)
    if repair.completed_at: raise ValidationError('Ремонт уже завершён.')
    malfunction = repair.malfunction
    if malfunction.status in ('resolved', 'irreparable'): raise ValidationError('Неисправность уже закрыта.')
    source_condition = EquipmentUnit.objects.select_for_update().get(pk=malfunction.unit_id).condition if malfunction.unit_id else Condition.REPAIR
    move_stock(equipment=malfunction.equipment, unit=malfunction.unit, kind='condition', quantity=malfunction.quantity, user=user, reason=result, source_location=malfunction.location, destination_location=malfunction.location, source_condition=source_condition, destination_condition=Condition.GOOD)
    repair.result, repair.completed_at = result, timezone.localdate()
    repair.save(update_fields=['result', 'completed_at'])
    malfunction.status, malfunction.resolution, malfunction.closed_at = 'resolved', result, timezone.localdate()
    malfunction.save(update_fields=['status', 'resolution', 'closed_at'])
    log(user, 'repair', repair, result)
    return repair


@transaction.atomic
def start_inventory(*, name, comment, user):
    equipment_types = list(EquipmentType.objects.select_for_update().select_related('category').order_by('pk'))
    obj = InventoryCheck.objects.create(name=name, comment=comment, author=user)
    rows = []
    for b in StockBalance.objects.select_related('equipment__category', 'location').filter(quantity__gt=0):
        e = b.equipment
        rows.append(InventoryCheckItem(inventory_check=obj, equipment=e, location=b.location, condition=b.condition, expected_quantity=b.quantity, equipment_name=e.name, equipment_model=e.model, category_name=e.category.name, location_name=str(b.location), mode=e.mode, unit_name=e.unit_name))
    open_items = {x.unit_id: x for x in IssueItem.objects.select_related('issue').filter(unit__isnull=False, returned_quantity=0)}
    for u in EquipmentUnit.objects.select_related('equipment__category', 'location'):
        e = u.equipment
        issued = open_items.get(u.pk)
        rows.append(InventoryCheckItem(inventory_check=obj, equipment=e, unit=u, location=u.location, condition=u.condition, expected_quantity=0 if u.condition == Condition.WRITTEN_OFF else 1, equipment_name=e.name, equipment_model=e.model, category_name=e.category.name, location_name=str(u.location or ''), unit_code=u.code, unit_serial=u.serial_number, mode=e.mode, unit_name=e.unit_name, issued_to=issued.issue.recipient if issued else '', issued_quantity=1 if issued else 0))
    for item in IssueItem.objects.select_related('issue', 'equipment__category', 'source_location').filter(unit__isnull=True, returned_quantity__lt=F('quantity')):
        e = item.equipment
        rows.append(InventoryCheckItem(inventory_check=obj, equipment=e, location=item.source_location, condition=Condition.GOOD, expected_quantity=item.quantity-item.returned_quantity, equipment_name=e.name, equipment_model=e.model, category_name=e.category.name, location_name=str(item.source_location), mode=e.mode, unit_name=e.unit_name, issued_to=item.issue.recipient, issued_quantity=item.quantity-item.returned_quantity))
    existing_ids = {row.equipment_id for row in rows}
    for e in equipment_types:
        if e.pk not in existing_ids:
            rows.append(InventoryCheckItem(inventory_check=obj, equipment=e, location=e.default_location, condition=Condition.GOOD, expected_quantity=0, equipment_name=e.name, equipment_model=e.model, category_name=e.category.name, location_name=str(e.default_location or ''), mode=e.mode, unit_name=e.unit_name))
    InventoryCheckItem.objects.bulk_create(rows)
    log(user, 'inventory_start', obj, f'Снимок: {len(rows)} строк')
    return obj


@transaction.atomic
def complete_inventory(obj, user):
    obj = InventoryCheck.objects.select_for_update().get(pk=obj.pk)
    if obj.status != 'draft': raise ValidationError('Проверка уже завершена.')
    if obj.items.filter(actual_quantity__isnull=True).exists(): raise ValidationError('Укажите факт по всем строкам.')
    obj.status, obj.completed_at = 'completed', timezone.now()
    obj.save(update_fields=['status', 'completed_at'])
    log(user, 'inventory_complete', obj, obj.name)
    return obj
