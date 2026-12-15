from django import forms
from django.contrib.auth import get_user_model
from inventory.models import Condition, EquipmentType, EquipmentUnit, Location
from .models import Malfunction, Repair, Issue, InventoryCheck


class MovementForm(forms.Form):
    kind = forms.ChoiceField(label='Операция', choices=[('receipt', 'Поступление'), ('transfer', 'Перемещение'), ('condition', 'Смена состояния'), ('writeoff', 'Списание'), ('adjustment', 'Корректировка')])
    unit = forms.ModelChoiceField(label='Экземпляр', queryset=EquipmentUnit.objects.none(), required=False)
    quantity = forms.IntegerField(label='Количество', min_value=1, initial=1)
    source_location = forms.ModelChoiceField(label='Откуда', queryset=Location.objects.filter(active=True), required=False)
    destination_location = forms.ModelChoiceField(label='Куда', queryset=Location.objects.filter(active=True), required=False)
    source_condition = forms.ChoiceField(label='Исходное состояние', choices=[('', '—')] + list(Condition.choices), required=False)
    destination_condition = forms.ChoiceField(label='Конечное состояние', choices=[('', '—')] + list(Condition.choices), required=False)
    reason = forms.CharField(label='Причина', widget=forms.Textarea(attrs={'rows': 2}))
    def __init__(self, *args, equipment=None, **kwargs):
        super().__init__(*args, **kwargs)
        if equipment: self.fields['unit'].queryset = equipment.units.all()
    def clean(self):
        d = super().clean(); k = d.get('kind')
        required = {'receipt': ['destination_location', 'destination_condition'], 'transfer': ['source_location', 'destination_location', 'source_condition', 'destination_condition'], 'condition': ['source_location', 'destination_location', 'source_condition', 'destination_condition'], 'writeoff': ['source_location', 'source_condition'], 'adjustment': []}
        for name in required.get(k, []):
            if not d.get(name): self.add_error(name, 'Обязательное поле для этой операции.')
        if k == 'adjustment' and bool(d.get('source_location')) == bool(d.get('destination_location')): raise forms.ValidationError('Для корректировки укажите только исходное или только конечное место.')
        if k == 'transfer' and d.get('source_location') == d.get('destination_location'): raise forms.ValidationError('Для перемещения выберите другое место.')
        if k == 'condition' and d.get('source_condition') == d.get('destination_condition'): raise forms.ValidationError('Выберите другое конечное состояние.')
        return d


class MalfunctionForm(forms.Form):
    equipment = forms.ModelChoiceField(label='Оборудование', queryset=EquipmentType.objects.filter(active=True))
    unit = forms.ModelChoiceField(label='Экземпляр', queryset=EquipmentUnit.objects.all(), required=False)
    location = forms.ModelChoiceField(label='Место', queryset=Location.objects.filter(active=True))
    quantity = forms.IntegerField(label='Количество', min_value=1, initial=1)
    description = forms.CharField(label='Описание проблемы', widget=forms.Textarea)
    discovered_by = forms.CharField(label='Кто обнаружил', max_length=160)
    def clean(self):
        d = super().clean(); e, u = d.get('equipment'), d.get('unit')
        if e and ((e.mode == EquipmentType.UNIT and not u) or (e.mode == EquipmentType.BULK and u)): raise forms.ValidationError('Выберите экземпляр в соответствии с типом учёта.')
        if u and e and u.equipment_id != e.pk: raise forms.ValidationError('Экземпляр не относится к выбранной позиции.')
        return d


class RepairForm(forms.ModelForm):
    class Meta:
        model = Repair
        fields = ['started_at', 'work', 'responsible']
        labels = {'started_at': 'Дата начала', 'work': 'Описание работ', 'responsible': 'Ответственный'}
        widgets = {'started_at': forms.DateInput(attrs={'type': 'date'})}


class IssueForm(forms.ModelForm):
    class Meta:
        model = Issue
        fields = ['recipient', 'group', 'due_at', 'responsible', 'note']
        labels = {'recipient': 'Получатель', 'group': 'Группа', 'due_at': 'Плановая дата возврата', 'responsible': 'Ответственный', 'note': 'Примечание'}
        widgets = {'due_at': forms.DateInput(attrs={'type': 'date'})}


class IssueItemForm(forms.Form):
    equipment = forms.ModelChoiceField(label='Оборудование', queryset=EquipmentType.objects.filter(active=True))
    unit = forms.ModelChoiceField(label='Экземпляр', queryset=EquipmentUnit.objects.all(), required=False)
    location = forms.ModelChoiceField(label='Место хранения', queryset=Location.objects.filter(active=True))
    quantity = forms.IntegerField(label='Количество', min_value=1, initial=1)
    quantity.help_text = 'Минимальный остаток показывает предупреждение и не запрещает выдачу.'
    def clean(self):
        d = super().clean(); e, u = d.get('equipment'), d.get('unit')
        if e and ((e.mode == EquipmentType.UNIT and not u) or (e.mode == EquipmentType.BULK and u)): raise forms.ValidationError('Выберите экземпляр в соответствии с типом учёта.')
        if u and e and u.equipment_id != e.pk: raise forms.ValidationError('Экземпляр не относится к выбранной позиции.')
        return d


IssueItemFormSet = forms.formset_factory(IssueItemForm, extra=0, min_num=1, validate_min=True)


class ReturnForm(forms.Form):
    quantity = forms.IntegerField(label='Возвращено', min_value=1)
    condition = forms.ChoiceField(label='Состояние', choices=Condition.choices)
    note = forms.CharField(label='Примечание', required=False, widget=forms.Textarea(attrs={'rows': 2}))


class BulkReturnForm(forms.Form):
    good = forms.IntegerField(label='Исправно', min_value=0, required=False, initial=0)
    broken = forms.IntegerField(label='Неисправно', min_value=0, required=False, initial=0)
    check = forms.IntegerField(label='Требует проверки', min_value=0, required=False, initial=0)
    repair = forms.IntegerField(label='На ремонте', min_value=0, required=False, initial=0)
    written_off = forms.IntegerField(label='Списано / выведено', min_value=0, required=False, initial=0)
    note = forms.CharField(label='Примечание', required=False, widget=forms.Textarea(attrs={'rows': 2}))
    def __init__(self, *args, remaining, **kwargs):
        super().__init__(*args, **kwargs)
        self.remaining = remaining
        self.fields['good'].help_text = f'Сумма по всем состояниям — не больше {remaining}.'
    def clean(self):
        data = super().clean()
        if self.errors: return data
        quantities = {condition: data.get(condition) or 0 for condition in Condition.values}
        total = sum(quantities.values())
        if total < 1: raise forms.ValidationError('Укажите хотя бы одну возвращённую единицу.')
        if total > self.remaining: raise forms.ValidationError(f'Всего указано {total}, а осталось вернуть {self.remaining}. Уменьшите количество.')
        data['quantities'] = {condition: count for condition, count in quantities.items() if count}
        return data


class InventoryForm(forms.ModelForm):
    class Meta:
        model = InventoryCheck
        fields = ['name', 'comment']
        labels = {'name': 'Название проверки', 'comment': 'Комментарий'}
