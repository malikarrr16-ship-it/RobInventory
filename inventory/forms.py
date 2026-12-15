from django import forms
import re
from PIL import Image, UnidentifiedImageError
from django.contrib.auth.models import User, Group
from .models import Category, Location, EquipmentType, EquipmentUnit


class CategoryForm(forms.ModelForm):
    class Meta: model = Category; fields = ['name', 'description']


class LocationForm(forms.ModelForm):
    class Meta:
        model = Location
        fields = ['name', 'description', 'parent']
        labels = {'parent': 'Родительское место'}
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['parent'].queryset = Location.objects.filter(active=True).exclude(pk=self.instance.pk)
    def clean(self):
        data = super().clean()
        name = data.get('name')
        if name:
            existing = Location.objects.filter(name=name, parent=data.get('parent')).exclude(pk=self.instance.pk).first()
            if existing:
                message = ('Место с таким названием уже находится в архиве. Откройте «Места хранения» → «Архив» и восстановите его.'
                           if not existing.active else 'Место с таким названием уже существует на этом уровне.')
                self.add_error('name', message)
        return data


class EquipmentForm(forms.ModelForm):
    class Meta: model = EquipmentType; fields = ['name', 'category', 'model', 'mode', 'description', 'unit_name', 'default_location', 'min_stock', 'photo']
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['category'].queryset = Category.objects.filter(active=True)
        self.fields['default_location'].queryset = Location.objects.filter(active=True)
        self.fields['mode'].help_text = 'Количественный — для одинаковых компонентов; поштучный — для экземпляров с отдельными кодами.'
        self.fields['unit_name'].help_text = 'Например: шт., набор, комплект, метр. Количество добавляется через операцию «Поступление».'
        self.fields['unit_name'].widget.attrs['placeholder'] = 'Например, шт.'
    def clean_unit_name(self):
        value = self.cleaned_data['unit_name'].strip()
        if re.fullmatch(r'\d+(?:[.,]\d+)?', value):
            raise forms.ValidationError('Здесь нужна единица измерения (например, «шт.»). Количество укажите в операции «Поступление».')
        return value
    def clean_photo(self):
        photo = self.cleaned_data.get('photo')
        if photo and hasattr(photo, 'read'):
            if photo.size > 3 * 1024 * 1024: raise forms.ValidationError('Файл должен быть не больше 3 МБ.')
            try:
                image = Image.open(photo); image.verify()
                if image.format not in ('JPEG', 'PNG', 'WEBP'): raise ValueError()
            except (UnidentifiedImageError, ValueError, OSError): raise forms.ValidationError('Допустимы только изображения JPG, PNG и WebP.')
            finally: photo.seek(0)
        return photo


class UnitForm(forms.ModelForm):
    class Meta:
        model = EquipmentUnit
        fields = ['code', 'serial_number', 'inventory_number', 'condition', 'location', 'received_at', 'note']
        labels = {'location': 'Место хранения'}
        widgets = {'received_at': forms.DateInput(attrs={'type': 'date'})}
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['location'].queryset = Location.objects.filter(active=True)


class UserForm(forms.ModelForm):
    password = forms.CharField(label='Пароль', widget=forms.PasswordInput, required=False)
    role = forms.ChoiceField(label='Роль', choices=[('Оператор', 'Оператор'), ('Администратор', 'Администратор')])
    class Meta: model = User; fields = ['username', 'first_name', 'last_name', 'email', 'is_active']
    def clean(self):
        data = super().clean()
        if not self.instance.pk and not data.get('password'): self.add_error('password', 'Введите пароль.')
        return data
    def save(self, commit=True):
        user = super().save(commit=False)
        password = self.cleaned_data.get('password')
        if password: user.set_password(password)
        if commit:
            user.save()
            user.groups.set([Group.objects.get(name=self.cleaned_data['role'])])
        return user
