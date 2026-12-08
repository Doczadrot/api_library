from rest_framework.test import APITestCase
from django.urls import reverse
from rest_framework import status
from core.models import User


class AuthTests(APITestCase):
    def test_user_can_register(self):
        """
        Тестирует успешную регистрацию пользователя с email и подтверждением пароля.
        """
        # Данные для регистрации нового пользователя
        data = {
            'username': 'testuser',
            'email': 'test@example.com',  # Добавлено поле email
            'password': 'strong_password123',
            'password2': 'strong_password123'
        }
        # Отправляем Пост-запрос на эндпоинт регистрации
        response = self.client.post("/api/auth/registration/", data, format='json')

        
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(User.objects.get().username, 'testuser')

    def test_registration_fails_on_password_mismatch(self):
        """
        Тестирует, что регистрация не удаётся, если пароли не совпадают.
        """
        data = {
            'username': 'testuser2',
            'email': 'test2@example.com',
            'password': 'password_1',
            'password2': 'password_2'  
        }
        response = self.client.post("/api/auth/registration/", data, format='json')

        # Ожидаем статус 400
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        # Проверяем, что пользователь не был создан
        self.assertEqual(User.objects.count(), 0)

    def test_user_can_obtain_jwt_token(self):
        """
        Тестирует получение JWT-токена после успешной регистрации.
        """
        # Сначала создаем пользователя напрямую в базе данных
        User.objects.create_user(
            username='testuser',
            email='test@example.com',
            password='strong_password123'
        )

        # Данные для получения токена
        data = {
            'username': 'testuser',
            'password': 'strong_password123'
        }
        # Отправляем ПОСТ-запрос на эндпоинт получения токена
        response = self.client.post(reverse('token_obtain_pair'), data, format='json')

        # Проверяем, что ответ имеет статус 200
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        # Проверяем, что в ответе есть токены access и refresh
        self.assertIn('access', response.data)
        self.assertIn('refresh', response.data)

class AccountsProfileApiTests(APITestCase):
    """
    Поведенческие якоря для /accounts/api/accounts/members|librarians/ —
    реальных путей эндпоинтов (двойной префикс — особенность routing в repo),
    чьи сериализаторы и ViewSet'ы схлопнуты в миксины
    (CreateProfileSerializerMixin, ProfileViewSetMixin).

    Why: рефакторинг дублей обещает «поведение API не меняется», но раньше
    эти эндпоинты вообще не имели тестов; без якорей обещание недоказуемо.
    How proved: тесты зелёны и на старом коде, и после дедупа.
    """
    PASS = "Profile_pass_123!"
    OTHER_PASS = "Other_pass_456!"

    def setUp(self):
        from rest_framework_simplejwt.tokens import RefreshToken
        self.admin = User.objects.create_user(
            username="adm", email="adm@example.com", password=self.PASS
        )
        self.admin.is_staff = True
        self.admin.save(update_fields=["is_staff"])
        refresh = RefreshToken.for_user(self.admin)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {refresh.access_token}")

    @staticmethod
    def user_payload(username, email, pw1, pw2):
        return {"user": {
            "username": username,
            "email": email,
            "password": pw1,
            "password2": pw2,
        }}

    def test_admin_creates_profiles_with_generated_codes(self):
        """MEM/LIB коды генерируются по id; пароль хешируется — обе модели."""
        from accounts.models import Librarian, Member
        cases = (
            ("newmem", "newmem@example.com", "/accounts/api/accounts/members/",
             Member, "membership_code", "MEM"),
            ("newlib", "newlib@example.com", "/accounts/api/accounts/librarians/",
             Librarian, "staff_code", "LIB"),
        )
        for username, email, url, model, code_field, prefix in cases:
            with self.subTest(profile=username):
                payload = self.user_payload(username, email, self.PASS, self.PASS)
                resp = self.client.post(url, payload, format="json")
                self.assertEqual(resp.status_code, status.HTTP_201_CREATED, resp.content)
                created = model.objects.get(user__username=username)
                self.assertEqual(
                    getattr(created, code_field), f"{prefix}{created.id:05d}"
                )
        stored_hash = User.objects.get(username="newmem").password
        self.assertNotEqual(stored_hash, self.PASS, msg="пароль должен хешроваться")

    def test_password_mismatch_rejected_on_member_create(self):
        payload = self.user_payload("badmem", "bad@example.com", self.PASS, self.OTHER_PASS)
        resp = self.client.post("/accounts/api/accounts/members/", payload, format="json")
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(User.objects.filter(username="badmem").exists())

    def test_non_admin_cannot_list_members(self):
        from accounts.models import Member
        plain = User.objects.create_user(
            username="plain", email="plain@example.com", password=self.PASS
        )
        Member.objects.create(user=plain, membership_code="MEM00099")

        from rest_framework.test import APIClient
        from rest_framework_simplejwt.tokens import RefreshToken
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(plain).access_token}")
        resp = client.get("/accounts/api/accounts/members/")
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

    def test_delete_member_cascades_user(self):
        from accounts.models import Member
        u = User.objects.create_user(username="gone", email="gone@example.com", password=self.PASS)
        member = Member.objects.create(user=u, membership_code="MEM00098")
        resp = self.client.delete(f"/accounts/api/accounts/members/{member.id}/")
        self.assertEqual(resp.status_code, status.HTTP_204_NO_CONTENT, resp.content)
        self.assertFalse(Member.objects.filter(pk=member.pk).exists())
        self.assertFalse(User.objects.filter(pk=u.pk).exists())
