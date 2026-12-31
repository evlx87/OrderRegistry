"""Формы приложения orders."""
from django import forms

from .models import Order


def add_bootstrap_class(field):
    """Добавляет полю класс 'form-control', если его ещё нет."""
    current_classes = field.widget.attrs.get('class', '')
    if 'form-control' not in current_classes:
        if current_classes:
            field.widget.attrs['class'] = f'{current_classes} form-control'
        else:
            field.widget.attrs['class'] = 'form-control'


class OrderForm(forms.ModelForm):
    """Форма создания и редактирования приказа."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Итерация по всем полям для добавления класса Bootstrap.
        for field_name, field in self.fields.items():
            # Поля-чекбоксы получают специальный класс.
            if field_name == 'is_active':
                field.widget.attrs['class'] = 'form-check-input'
                continue
            add_bootstrap_class(field)

    class Meta:
        model = Order
        fields = '__all__'
        widgets = {
            'issue_date': forms.DateInput(attrs={
                'type': 'date',
            }),
            # Виджет для файла скана.
            'scan': forms.FileInput(attrs={}),
            # Виджет для чекбокса.
            'is_active': forms.CheckboxInput(attrs={}),
        }

    def clean_issue_date(self):
        """Проверяем, если дата не указана, оставляем старую."""
        issue_date = self.cleaned_data.get('issue_date')
        if not issue_date:
            # ModelForm всегда содержит instance; у нового объекта pk пуст.
            if self.instance.pk:
                issue_date = self.instance.issue_date
        return issue_date
