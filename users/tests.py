"""Тесты приложения users."""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from users.models import User


class UserTests(TestCase):
    def test_custom_user_model_is_active(self):
        self.assertIs(get_user_model(), User)

    def test_create_user(self):
        user = User.objects.create_user(
            username='ivanov', password='StrongPass123')
        self.assertEqual(str(user), 'ivanov')
        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff)

    def test_verbose_names(self):
        self.assertEqual(User._meta.verbose_name, 'Пользователь')
        self.assertEqual(User._meta.verbose_name_plural, 'Пользователи')


class LoginTests(TestCase):
    def setUp(self):
        User.objects.create_user(
            username='tester', password='TestPass123!')

    def test_login_page_renders(self):
        response = self.client.get(reverse('login'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'registration/login.html')

    def test_login_success_redirects_to_index(self):
        response = self.client.post(reverse('login'), {
            'username': 'tester',
            'password': 'TestPass123!',
        })
        self.assertRedirects(response, reverse('orders:index'))

    def test_login_invalid_shows_error(self):
        response = self.client.post(reverse('login'), {
            'username': 'tester',
            'password': 'wrong-password',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response, 'Неправильное имя пользователя или пароль')
