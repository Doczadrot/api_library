from datetime import date, timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase
from rest_framework.test import APITestCase, APIClient
from rest_framework import status
from rest_framework_simplejwt.tokens import RefreshToken

from core.models import User
from accounts.models import Member, Librarian
from library.models import Author, Book, BookItem
from .models import BorrowedBook


def get_jwt_for_user(user: User) -> str:
    refresh = RefreshToken.for_user(user)
    return str(refresh.access_token)


class BorrowingApiTests(APITestCase):
    def setUp(self):
        # Users
        self.admin = User.objects.create_user(username="admin", email="admin@example.com", password="Admin_pass_123!")
        self.admin.is_staff = True
        self.admin.save(update_fields=["is_staff"])

        self.librarian_user = User.objects.create_user(username="lib", email="lib@example.com", password="Lib_pass_123!")
        self.member_user = User.objects.create_user(username="mem", email="mem@example.com", password="Mem_pass_123!")

        # Roles
        Librarian.objects.create(user=self.librarian_user, staff_code="LIB0001")
        self.member = Member.objects.create(user=self.member_user, membership_code="MEM0001")

        # Book and item
        self.author = Author.objects.create(name="Author One")
        self.book = Book.objects.create(title="Book One", isbn="ISBN-0001", subject="Test", page_counts=100)
        self.book.author.add(self.author)
        self.book_item = BookItem.objects.create(
            book=self.book,
            barcode="BAR0001",
            status=BookItem.STATUS_AVAILABLE,
            publication_date=date(2020, 1, 1),
        )

        self.list_url = "/api/books/"  # BorrowedBookViewset router

    def auth_client(self, user: User) -> APIClient:
        client = APIClient()
        token = get_jwt_for_user(user)
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        return client

    def test_requires_auth_for_list(self):
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED, msg="Должен быть 401 без авторизации")

    def test_admin_can_create_borrowed_book(self):
        client = self.auth_client(self.admin)
        payload = {
            "book_item": self.book_item.id,
            "borrower": self.member.id,
            "due_date": (date.today() + timedelta(days=7)).isoformat(),
        }
        response = client.post(self.list_url, payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, msg="Админ должен уметь создавать выдачу")
        self.assertEqual(BorrowedBook.objects.count(), 1, msg="Должна быть создана одна запись выдачи")

    def test_member_cannot_create_borrowed_book(self):
        client = self.auth_client(self.member_user)
        payload = {
            "book_item": self.book_item.id,
            "borrower": self.member.id,
            "due_date": (date.today() + timedelta(days=3)).isoformat(),
        }
        response = client.post(self.list_url, payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN, msg="Обычный участник не должен создавать выдачу")
        self.assertEqual(BorrowedBook.objects.count(), 0, msg="Запись не должна создаваться")

    def test_librarian_can_delete_borrowed_book(self):
        # Pre-create borrowing
        borrowing = BorrowedBook.objects.create(
            book_item=self.book_item,
            borrower=self.member,
            due_date=date.today() + timedelta(days=5),
        )
        client = self.auth_client(self.librarian_user)
        url = f"/api/books/{borrowing.id}/"
        response = client.delete(url)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT, msg="Библиотекарь должен уметь удалять выдачу")
        self.assertEqual(BorrowedBook.objects.count(), 0, msg="Запись должна быть удалена")


    def test_extend_action_shifts_due_date(self):
        # why: CRAP(view.extend)=16.3 — экшен не покрывался вообще
        borrowing = BorrowedBook.objects.create(
            book_item=self.book_item, borrower=self.member,
            due_date=date.today() + timedelta(days=3),
        )
        client = self.auth_client(self.librarian_user)
        url = f"/api/books/{borrowing.id}/extend/"
        response = client.patch(url, {"days": 4}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK, msg="Продление на 4 дня должно пройти")
        borrowing.refresh_from_db()
        self.assertEqual(borrowing.due_date, date.today() + timedelta(days=7))

    def test_extend_action_default_days(self):
        borrowing = BorrowedBook.objects.create(
            book_item=self.book_item, borrower=self.member,
            due_date=date.today() + timedelta(days=3),
        )
        client = self.auth_client(self.admin)
        response = client.patch(f"/api/books/{borrowing.id}/extend/", {}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        borrowing.refresh_from_db()
        self.assertEqual(borrowing.due_date, date.today() + timedelta(days=10), msg="Без days — продление на 7")

    def test_extend_action_rejects_out_of_range_days(self):
        borrowing = BorrowedBook.objects.create(
            book_item=self.book_item, borrower=self.member,
            due_date=date.today() + timedelta(days=3),
        )
        client = self.auth_client(self.librarian_user)
        url = f"/api/books/{borrowing.id}/extend/"
        for bad in (0, 31, "abc"):
            response = client.patch(url, {"days": bad}, format="json")
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, msg=f"days={bad} должен отклоняться")
        borrowing.refresh_from_db()
        self.assertEqual(borrowing.due_date, date.today() + timedelta(days=3), msg="Дата не должна измениться")


class BorrowedBookModelTests(TestCase):
    """
    Юнит-тесты бизнес-логики BorrowedBook (clean, is_due_date_past,
    how_many_days_past_from_due_date, extend_due_date, get_fine_amount, __str__).

    Why: mutator показывал 10 мутационных сайтов UNCOVERED в borrowing/models.py
    — границы (</<=, >=/>), сравнения дней и арифметика штрафа не проверялись.
    How proved: mutator на borrowing/models.py — все сайты killed.
    """

    PASSWORD = "unit-pass-123"

    def setUp(self):
        self.today = date.today()
        self.user = User.objects.create_user(
            username="u1", email="u1@example.com", password=self.PASSWORD
        )
        self.member = Member.objects.create(user=self.user, membership_code="MEM00001")
        self.author = Author.objects.create(name="Author U")
        self.book = Book.objects.create(
            title="Book U", isbn="978-5-17-000000-0", subject="Sub", page_counts=10
        )
        self.book.author.add(self.author)
        self.item = BookItem.objects.create(
            book=self.book, barcode="BAR-U",
            status=BookItem.STATUS_AVAILABLE, publication_date=date(2020, 1, 1),
        )

    def make_saved(self, due, borrowed=None):
        """Сохранённая выдача с произвольными датами.

        auto_now_add делает borrowed_date=today, а DB-check требует
        due_date >= borrowed_date, поэтому создаём с валидной датой, а
        целевые даты проставляем одним update() по обеим колонкам.
        """
        borrowing = BorrowedBook.objects.create(
            book_item=self.item, borrower=self.member,
            due_date=due if (due and due >= self.today) else self.today,
        )
        if borrowing.due_date != due or borrowed is not None:
            BorrowedBook.objects.filter(pk=borrowing.pk).update(
                borrowed_date=borrowed or self.today, due_date=due
            )
            borrowing.refresh_from_db()
        return borrowing

    def unsaved(self, due, borrowed):
        return BorrowedBook(
            book_item=self.item, borrower=self.member,
            due_date=due, borrowed_date=borrowed,
        )

    # ---- clean() ----

    def test_clean_raises_when_due_before_borrowed(self):
        with self.assertRaises(ValidationError):
            self.unsaved(self.today - timedelta(days=1), self.today).clean()

    def test_clean_allows_due_equal_to_borrowed(self):
        # граница: мутант `< -> <=` на models.py:68 должен быть killed
        self.unsaved(self.today, self.today).clean()

    def test_clean_allows_future_due(self):
        self.unsaved(self.today + timedelta(days=5), self.today).clean()

    def test_clean_tolerates_missing_due_date(self):
        # мутанты `and -> or`: короткое замыкание ломается TypeError-ом
        self.unsaved(None, self.today).clean()

    def test_clean_tolerates_missing_borrowed_date(self):
        # второй мутант `and -> or` на той же строке
        self.unsaved(self.today, None).clean()

    # ---- is_due_date_past / is_overdue ----

    def test_not_past_when_due_today(self):
        # граница: мутант `< -> <=` на models.py:80
        b = self.make_saved(self.today)
        self.assertFalse(b.is_due_date_past())
        self.assertFalse(b.is_overdue())

    def test_not_past_when_due_in_future(self):
        b = self.make_saved(self.today + timedelta(days=2))
        self.assertFalse(b.is_due_date_past())

    def test_past_when_due_in_yesterday(self):
        b = self.make_saved(self.today - timedelta(days=1),
                            borrowed=self.today - timedelta(days=10))
        self.assertTrue(b.is_due_date_past())
        self.assertTrue(b.is_overdue())

    # ---- how_many_days_past_from_due_date ----

    def test_days_past_positive_when_overdue(self):
        # мутант `- -> +` на models.py:98 (иначе дни = today+due, тысячи)
        b = self.make_saved(self.today - timedelta(days=3),
                            borrowed=self.today - timedelta(days=10))
        self.assertEqual(b.how_many_days_past_from_due_date(), 3)

    def test_days_past_zero_on_due_date(self):
        # границы `>= -> >` и `0 -> 1` на models.py:99
        b = self.make_saved(self.today)
        self.assertEqual(b.how_many_days_past_from_due_date(), 0)

    def test_days_past_none_when_not_due(self):
        b = self.make_saved(self.today + timedelta(days=2))
        self.assertIsNone(b.how_many_days_past_from_due_date())

    # ---- extend_due_date ----

    def test_extend_zero_days_is_allowed_noop(self):
        # границы `days < 0` -> `<=` и `0 -> 1` на models.py:113
        b = self.make_saved(self.today)
        b.extend_due_date(0)
        self.assertEqual(b.due_date, self.today)

    def test_extend_positive_days_shifts_and_persists(self):
        b = self.make_saved(self.today)
        b.extend_due_date(7)
        self.assertEqual(b.due_date, self.today + timedelta(days=7))
        b.refresh_from_db()
        self.assertEqual(b.due_date, self.today + timedelta(days=7))

    def test_extend_negative_days_raises_value_error(self):
        b = self.make_saved(self.today + timedelta(days=2))
        with self.assertRaises(ValueError):
            b.extend_due_date(-1)
        self.assertEqual(b.due_date, self.today + timedelta(days=2))

    # ---- get_fine_amount ----

    def test_fine_zero_when_not_overdue(self):
        b = self.make_saved(self.today + timedelta(days=1))
        self.assertEqual(b.get_fine_amount(), 0.0)

    def test_fine_uses_default_daily_rate_multiplication(self):
        # мутант `* -> /` на models.py:131: 3*10=30 против 3/10=0.3
        b = self.make_saved(self.today - timedelta(days=3),
                            borrowed=self.today - timedelta(days=10))
        self.assertAlmostEqual(b.get_fine_amount(), 30.0)

    def test_fine_respects_custom_daily_rate(self):
        b = self.make_saved(self.today - timedelta(days=2),
                            borrowed=self.today - timedelta(days=10))
        self.assertAlmostEqual(b.get_fine_amount(2.5), 5.0)

    # ---- __str__ ----

    def test_str_shows_book_and_borrower(self):
        # один saved-объект: book_item — OneToOne, второго нельзя
        b = self.make_saved(self.today + timedelta(days=1))
        rendered = str(b)
        self.assertIn("Book U", rendered)
        self.assertIn("u1", rendered)

    def test_str_marks_overdue(self):
        b = self.make_saved(self.today - timedelta(days=2),
                            borrowed=self.today - timedelta(days=10))
        self.assertIn("ПРОСРОЧЕНО", str(b))
