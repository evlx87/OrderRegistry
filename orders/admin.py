"""Настройки админки приложения orders."""
from django.contrib import admin

from .models import Order


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = (
        'document_number',
        'doc_type',
        'issue_date',
        'document_title',
        'signed_by',
        'is_active',
    )
    list_filter = ('doc_type', 'is_active', 'issue_date')
    search_fields = ('document_number', 'document_title', 'signed_by')
