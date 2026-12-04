from django.contrib.auth.models import AbstractUser
from django.core.validators import RegexValidator
from django.db import models


phone_validator = RegexValidator(
    regex=r'^[+\d\s\-()]{7,20}$',
    message='Enter a valid contact number (7–20 digits, spaces, +, -, or parentheses).'
)


class User(AbstractUser):

    ROLE_CHOICES = [
        ('STUDENT', 'Student'),
        ('INSTRUCTOR', 'Instructor'),
        ('ADMIN', 'Admin'),
    ]

    email = models.EmailField(unique=True)

    role = models.CharField(
        max_length=20,
        choices=ROLE_CHOICES,
        default='STUDENT'
    )

    contact_number = models.CharField(
        max_length=20,
        blank=True,
        validators=[phone_validator]
    )

    profile_photo = models.ImageField(
        upload_to='profile_photos/',
        blank=True,
        null=True
    )

    @property
    def is_admin_portal_user(self):
        return bool(self.role == 'ADMIN' or self.is_staff or self.is_superuser)

    @property
    def portal_role_label(self):
        if self.is_admin_portal_user:
            return 'Admin'
        return self.get_role_display()

    def __str__(self):
        return self.username
