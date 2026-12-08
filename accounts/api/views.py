from django.contrib.auth import get_user_model
from django.db import transaction

from rest_framework.viewsets import ModelViewSet
from rest_framework.permissions import IsAdminUser
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework import status

from ..models import Librarian, Member
from .permissions import IsAdminOrLibrarian
from .serializers import (
    MemberSerializer,
    CreateMemberSerializer,
    LibrarianSerializer,
    CreateLibrarianSerializer,
)

User = get_user_model()


class ProfileViewSetMixin:
    """
    Общее поведение CRUD-ViewSet'ов «профиль пользователя» (Member/Librarian):
    выбор сериализатора по действию, атомарное создание, каскадное удаление
    вместе со связанным пользователем.

    Why: в accounts/api/views.py dryer давал score=1.00 на парах
    get_serializer_class (52-62 / 145-155), perform_create (65-76 / 158-169)
    и perform_destroy (79-91 / 172-184).
    How proved: поведение API не менялось — тесты зелёны до и после.

    Подклассы задают create_serializer_class и read_serializer_class.
    """
    create_serializer_class = None
    read_serializer_class = None

    def get_serializer_class(self):
        """Create-сериализатор для создания, read-сериализатор для остального."""
        if self.action == "create":
            return self.create_serializer_class
        return self.read_serializer_class

    @transaction.atomic
    def perform_create(self, serializer):
        """Пользователь и профиль создаются одной транзакцией."""
        super().perform_create(serializer)

    @transaction.atomic
    def perform_destroy(self, instance):
        """Удаляем связанного пользователя — профиль снимается каскадом."""
        instance.user.delete()


class MemberViewset(ProfileViewSetMixin, ModelViewSet):
    """
    ViewSet для управления читателями библиотеки.
    
    Предоставляет полный CRUD функционал для работы с читателями.
    Доступен только библиотекарям и администраторам.
    
    Permissions:
        - IsAdminOrLibrarian: Только библиотекари и админы могут управлять читателями
        
    Features:
        - Автоматическая генерация кода читательского билета
        - Каскадное удаление связанного пользователя
        - Оптимизированные запросы с select_related
        - Различные сериализаторы для создания и отображения
        
    Endpoints:
        - GET /api/accounts/members/ - Список читателей
        - POST /api/accounts/members/ - Создание читателя
        - GET /api/accounts/members/{id}/ - Детали читателя
        - PUT/PATCH /api/accounts/members/{id}/ - Обновление читателя
        - DELETE /api/accounts/members/{id}/ - Удаление читателя
        
    Note:
        При удалении читателя также удаляется связанный пользователь.
    """
    queryset = Member.objects.select_related("user").all()
    permission_classes = [IsAdminOrLibrarian]
    create_serializer_class = CreateMemberSerializer
    read_serializer_class = MemberSerializer

    @action(detail=True, methods=['get'])
    def borrowings(self, request, pk=None):
        """
        Получение списка выдач конкретного читателя.
        
        Args:
            request: HTTP запрос
            pk: ID читателя
            
        Returns:
            Response: Список активных выдач читателя
        """
        member = self.get_object()
        borrowings = member.borrowed_books.filter(due_date__isnull=False)
        # Здесь можно добавить сериализацию borrowings
        return Response({
            'member': member.id,
            'active_borrowings_count': borrowings.count()
        })


class LibrarianViewset(ProfileViewSetMixin, ModelViewSet):
    """
    ViewSet для управления библиотекарями.
    
    Предоставляет полный CRUD функционал для работы с библиотекарями.
    Доступен только администраторам системы.
    
    Permissions:
        - IsAdminUser: Только администраторы могут управлять библиотекарями
        
    Features:
        - Автоматическая генерация кода сотрудника
        - Каскадное удаление связанного пользователя
        - Оптимизированные запросы с select_related
        - Различные сериализаторы для создания и отображения
        
    Endpoints:
        - GET /api/accounts/librarians/ - Список библиотекарей
        - POST /api/accounts/librarians/ - Создание библиотекаря
        - GET /api/accounts/librarians/{id}/ - Детали библиотекаря
        - PUT/PATCH /api/accounts/librarians/{id}/ - Обновление библиотекаря
        - DELETE /api/accounts/librarians/{id}/ - Удаление библиотекаря
        
    Security:
        Создание и управление библиотекарями - критичная операция,
        доступная только администраторам.
    """
    queryset = Librarian.objects.select_related("user").all()
    permission_classes = [IsAdminUser]
    create_serializer_class = CreateLibrarianSerializer
    read_serializer_class = LibrarianSerializer

