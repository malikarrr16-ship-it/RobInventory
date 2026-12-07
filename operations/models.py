from django.conf import settings
from django.db import models
from django.db.models import Q, F
from inventory.models import Condition, EquipmentType, EquipmentUnit, Location


class StockMovement(models.Model):
    TYPES = [('receipt', 'Поступление'), ('issue', 'Выдача'), ('return', 'Возврат'), ('transfer', 'Перемещение'), ('condition', 'Смена состояния'), ('writeoff', 'Списание'), ('adjustment', 'Корректировка')]
    equipment = models.ForeignKey(EquipmentType, on_delete=models.PROTECT)
    unit = models.ForeignKey(EquipmentUnit, null=True, blank=True, on_delete=models.PROTECT)
    kind = models.CharField(max_length=12, choices=TYPES)
    source_location = models.ForeignKey(Location, null=True, blank=True, on_delete=models.PROTECT, related_name='out_movements')
    destination_location = models.ForeignKey(Location, null=True, blank=True, on_delete=models.PROTECT, related_name='in_movements')
    source_condition = models.CharField(max_length=12, choices=Condition.choices, blank=True)
    destination_condition = models.CharField(max_length=12, choices=Condition.choices, blank=True)
    quantity = models.PositiveIntegerField()
    reason = models.TextField()
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.CheckConstraint(condition=Q(quantity__gt=0), name='movement_positive'), models.CheckConstraint(condition=Q(unit__isnull=True) | Q(quantity=1), name='movement_unit_one')]


class Malfunction(models.Model):
    STATUSES = [('new', 'Новая'), ('diagnostic', 'На диагностике'), ('repair', 'На ремонте'), ('resolved', 'Устранена'), ('irreparable', 'Не подлежит ремонту')]
    equipment = models.ForeignKey(EquipmentType, on_delete=models.PROTECT)
    unit = models.ForeignKey(EquipmentUnit, null=True, blank=True, on_delete=models.PROTECT)
    location = models.ForeignKey(Location, null=True, blank=True, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField(default=1)
    discovered_at = models.DateField()
    description = models.TextField()
    discovered_by = models.CharField(max_length=160)
    status = models.CharField(max_length=12, choices=STATUSES, default='new')
    resolution = models.TextField(blank=True)
    closed_at = models.DateField(null=True, blank=True)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    class Meta:
        constraints = [models.CheckConstraint(condition=Q(quantity__gt=0), name='malfunction_positive'), models.CheckConstraint(condition=Q(unit__isnull=True) | Q(quantity=1), name='malfunction_unit_one')]


class Repair(models.Model):
    malfunction = models.ForeignKey(Malfunction, on_delete=models.PROTECT, related_name='repairs')
    started_at = models.DateField()
    work = models.TextField()
    responsible = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    result = models.TextField(blank=True)
    completed_at = models.DateField(null=True, blank=True)


class Issue(models.Model):
    STATUS = [('issued', 'Выдано'), ('returned', 'Возвращено'), ('partial', 'Возвращено частично'), ('overdue', 'Просрочено')]
    recipient = models.CharField(max_length=160)
    group = models.CharField(max_length=60, blank=True)
    issued_at = models.DateTimeField(auto_now_add=True)
    due_at = models.DateField(null=True, blank=True)
    responsible = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='responsible_issues')
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='created_issues')
    status = models.CharField(max_length=8, choices=STATUS, default='issued')
    note = models.TextField(blank=True)


class IssueItem(models.Model):
    issue = models.ForeignKey(Issue, on_delete=models.PROTECT, related_name='items')
    equipment = models.ForeignKey(EquipmentType, on_delete=models.PROTECT)
    unit = models.ForeignKey(EquipmentUnit, null=True, blank=True, on_delete=models.PROTECT)
    source_location = models.ForeignKey(Location, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField()
    returned_quantity = models.PositiveIntegerField(default=0)
    return_condition = models.CharField(max_length=12, choices=Condition.choices, blank=True)
    returned_by_condition = models.JSONField(default=dict, blank=True)
    class Meta:
        constraints = [models.CheckConstraint(condition=Q(quantity__gt=0), name='issue_item_positive'), models.CheckConstraint(condition=Q(unit__isnull=True) | Q(quantity=1), name='issue_unit_one'), models.CheckConstraint(condition=Q(returned_quantity__lte=F('quantity')), name='return_not_excessive'), models.UniqueConstraint(fields=['unit'], condition=Q(unit__isnull=False, returned_quantity=0), name='one_open_issue_per_unit')]


class InventoryCheck(models.Model):
    STATUS = [('draft', 'Черновик'), ('completed', 'Завершена')]
    name = models.CharField(max_length=180)
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    status = models.CharField(max_length=10, choices=STATUS, default='draft')
    comment = models.TextField(blank=True)


class InventoryCheckItem(models.Model):
    inventory_check = models.ForeignKey(InventoryCheck, on_delete=models.PROTECT, related_name='items')
    equipment = models.ForeignKey(EquipmentType, on_delete=models.PROTECT)
    unit = models.ForeignKey(EquipmentUnit, null=True, blank=True, on_delete=models.PROTECT)
    location = models.ForeignKey(Location, null=True, blank=True, on_delete=models.PROTECT)
    condition = models.CharField(max_length=12, choices=Condition.choices)
    expected_quantity = models.PositiveIntegerField()
    actual_quantity = models.PositiveIntegerField(null=True, blank=True)
    equipment_name = models.CharField(max_length=180)
    equipment_model = models.CharField(max_length=180, blank=True)
    category_name = models.CharField(max_length=120)
    location_name = models.CharField(max_length=300, blank=True)
    unit_code = models.CharField(max_length=60, blank=True)
    unit_serial = models.CharField(max_length=100, blank=True)
    mode = models.CharField(max_length=4)
    unit_name = models.CharField(max_length=30)
    issued_to = models.CharField(max_length=160, blank=True)
    issued_quantity = models.PositiveIntegerField(default=0)
    @property
    def difference(self): return None if self.actual_quantity is None else self.actual_quantity - self.expected_quantity
