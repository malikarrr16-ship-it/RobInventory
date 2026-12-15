from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import models
from django.db.models import Q


class Category(models.Model):
    name = models.CharField('Название', max_length=120, unique=True)
    description = models.TextField('Описание', blank=True)
    active = models.BooleanField('Активна', default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    def __str__(self): return self.name


class Location(models.Model):
    name = models.CharField('Название', max_length=120)
    description = models.TextField('Описание', blank=True)
    parent = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT, related_name='children')
    active = models.BooleanField('Активно', default=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['parent', 'name'], name='unique_location_with_parent'), models.UniqueConstraint(fields=['name'], condition=Q(parent__isnull=True), name='unique_root_location')]
    def clean(self):
        if self.parent_id and self.parent_id == self.pk: raise ValidationError('Место не может быть своим родителем.')
        p = self.parent
        while p:
            if p.pk == self.pk: raise ValidationError('Цикл мест хранения запрещён.')
            p = p.parent
    def __str__(self): return f'{self.parent} / {self.name}' if self.parent_id else self.name


class EquipmentType(models.Model):
    BULK, UNIT = 'bulk', 'unit'
    MODES = [(BULK, 'Количественный'), (UNIT, 'Поштучный')]
    name = models.CharField('Наименование', max_length=180)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, verbose_name='Категория')
    model = models.CharField('Модель / маркировка', max_length=180, blank=True)
    mode = models.CharField('Тип учёта', max_length=4, choices=MODES)
    description = models.TextField('Описание', blank=True)
    unit_name = models.CharField('Единица измерения', max_length=30, default='шт.')
    default_location = models.ForeignKey(Location, null=True, blank=True, on_delete=models.PROTECT, verbose_name='Место хранения')
    min_stock = models.PositiveIntegerField('Минимальный остаток', null=True, blank=True)
    photo = models.ImageField('Фотография', upload_to='equipment/', null=True, blank=True, validators=[FileExtensionValidator(['jpg', 'jpeg', 'png', 'webp'])])
    active = models.BooleanField('Активно', default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='created_equipment')
    def clean(self):
        if self.pk:
            old = type(self).objects.get(pk=self.pk)
            if old.mode != self.mode and (self.units.exists() or self.balances.exists()): raise ValidationError('Тип учёта нельзя изменить после начала учёта.')
        if self.photo and self.photo.size > 3 * 1024 * 1024: raise ValidationError({'photo': 'Фотография должна быть не больше 3 МБ.'})
    def __str__(self): return self.name


class Condition(models.TextChoices):
    GOOD = 'good', 'Исправно'
    BROKEN = 'broken', 'Неисправно'
    CHECK = 'check', 'Требует проверки'
    REPAIR = 'repair', 'На ремонте'
    WRITTEN_OFF = 'written_off', 'Списано / выведено'


class EquipmentUnit(models.Model):
    equipment = models.ForeignKey(EquipmentType, on_delete=models.PROTECT, related_name='units')
    code = models.CharField('Внутренний код', max_length=60, unique=True)
    serial_number = models.CharField('Серийный номер', max_length=100, blank=True)
    inventory_number = models.CharField('Инвентарный номер', max_length=100, blank=True)
    condition = models.CharField('Состояние', max_length=12, choices=Condition.choices, default=Condition.GOOD)
    location = models.ForeignKey(Location, null=True, blank=True, on_delete=models.PROTECT)
    received_at = models.DateField('Дата поступления')
    note = models.TextField('Примечание', blank=True)
    def clean(self):
        if not self.equipment_id: raise ValidationError('Укажите оборудование для экземпляра.')
        if self.equipment.mode != EquipmentType.UNIT: raise ValidationError('Экземпляр допустим только для поштучного учёта.')
    def __str__(self): return self.code


class StockBalance(models.Model):
    equipment = models.ForeignKey(EquipmentType, on_delete=models.PROTECT, related_name='balances')
    location = models.ForeignKey(Location, on_delete=models.PROTECT)
    condition = models.CharField(max_length=12, choices=Condition.choices)
    quantity = models.PositiveIntegerField(default=0)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['equipment', 'location', 'condition'], name='unique_stock_bucket'), models.CheckConstraint(condition=Q(quantity__gte=0), name='stock_not_negative')]
    def clean(self):
        if self.equipment.mode != EquipmentType.BULK: raise ValidationError('Остаток допустим только для количественного учёта.')


class AuditLog(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=40)
    object_type = models.CharField(max_length=80)
    object_id = models.PositiveBigIntegerField()
    description = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta: ordering = ['-created_at', '-id']
