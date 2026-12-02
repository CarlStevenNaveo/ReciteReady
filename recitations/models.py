import secrets
import string
from django.core.validators import MaxValueValidator, MinLengthValidator, MinValueValidator
from django.db import models, transaction
from django.db.models import Q
from django.conf import settings


def generate_unique_share_code():
    chars = string.ascii_uppercase + string.digits
    while True:
        code = 'RR-' + ''.join(secrets.choice(chars) for _ in range(6))
        if not Deck.objects.filter(share_code=code).exists():
            return code


class Deck(models.Model):
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='decks'
    )
    title = models.CharField(
        max_length=200,
        validators=[MinLengthValidator(3)]
    )
    description = models.TextField(blank=True)
    subject = models.CharField(max_length=100, blank=True)
    is_public = models.BooleanField(
        default=False,
        help_text="If public, any registered student can view and practice this deck."
    )
    share_code = models.CharField(
        max_length=12,
        unique=True,
        db_index=True,
        default=generate_unique_share_code,
        help_text="Unique share code for classmates to join or import this deck."
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['owner', 'title'],
                name='unique_deck_title_per_owner'
            )
        ]

    def __str__(self):
        return f"{self.title} ({self.owner.username})"

    def _prefetched_questions(self):
        cache = getattr(self, '_prefetched_objects_cache', None)
        if cache and 'questions' in cache:
            return cache['questions']
        return None

    @property
    def question_count(self):
        prefetched = self._prefetched_questions()
        if prefetched is not None:
            return len(prefetched)
        return self.questions.count()

    @property
    def easy_count(self):
        prefetched = self._prefetched_questions()
        if prefetched is not None:
            return sum(1 for q in prefetched if q.difficulty == 'EASY')
        return self.questions.filter(difficulty='EASY').count()

    @property
    def medium_count(self):
        prefetched = self._prefetched_questions()
        if prefetched is not None:
            return sum(1 for q in prefetched if q.difficulty == 'MEDIUM')
        return self.questions.filter(difficulty='MEDIUM').count()

    @property
    def hard_count(self):
        prefetched = self._prefetched_questions()
        if prefetched is not None:
            return sum(1 for q in prefetched if q.difficulty == 'HARD')
        return self.questions.filter(difficulty='HARD').count()


class Question(models.Model):
    DIFFICULTY_CHOICES = [
        ('EASY', 'Easy'),
        ('MEDIUM', 'Medium'),
        ('HARD', 'Hard'),
    ]

    deck = models.ForeignKey(
        Deck,
        on_delete=models.CASCADE,
        related_name='questions'
    )
    prompt = models.TextField(
        validators=[MinLengthValidator(5)],
        help_text="The recitation prompt, question, or problem to answer."
    )
    expected_answer = models.TextField(
        validators=[MinLengthValidator(3)],
        help_text="Key points, formula, explanation, or ideal response for self-evaluation."
    )
    difficulty = models.CharField(
        max_length=10,
        choices=DIFFICULTY_CHOICES,
        default='MEDIUM'
    )
    tags = models.CharField(
        max_length=255,
        blank=True,
        help_text="Comma-separated keywords or topics (e.g. Normalization, 3NF, ERD)."
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']

    def __str__(self):
        return f"[{self.difficulty}] {self.prompt[:60]}"

    @property
    def tag_list(self):
        if not self.tags:
            return []
        return [t.strip() for t in self.tags.split(',') if t.strip()]


class PracticeSession(models.Model):
    STATUS_CHOICES = [
        ('IN_PROGRESS', 'In Progress'),
        ('COMPLETED', 'Completed'),
        ('ABANDONED', 'Abandoned'),
    ]

    DIFFICULTY_FILTER_CHOICES = [
        ('ALL', 'All Difficulties'),
        ('EASY', 'Easy'),
        ('MEDIUM', 'Medium'),
        ('HARD', 'Hard'),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='practice_sessions'
    )
    deck = models.ForeignKey(
        Deck,
        on_delete=models.CASCADE,
        related_name='practice_sessions'
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='IN_PROGRESS'
    )
    time_limit_per_question = models.PositiveIntegerField(
        default=60,
        validators=[MinValueValidator(0), MaxValueValidator(600)],
        help_text="Time limit in seconds per question (0 for untimed)."
    )
    difficulty_filter = models.CharField(
        max_length=10,
        choices=DIFFICULTY_FILTER_CHOICES,
        blank=True,
        default='ALL'
    )
    total_questions = models.PositiveIntegerField(default=0)
    completed_questions = models.PositiveIntegerField(default=0)
    mastered_count = models.PositiveIntegerField(default=0)
    partial_count = models.PositiveIntegerField(default=0)
    needs_practice_count = models.PositiveIntegerField(default=0)
    score_percentage = models.FloatField(
        default=0.0,
        validators=[MinValueValidator(0.0), MaxValueValidator(100.0)]
    )
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-started_at']

    def __str__(self):
        return f"Session #{self.id} - {self.user.username} on {self.deck.title} ({self.status})"

    def calculate_score(self):
        with transaction.atomic():
            attempts = list(self.attempts.all())
            if not attempts:
                self.mastered_count = 0
                self.partial_count = 0
                self.needs_practice_count = 0
                self.completed_questions = 0
                self.score_percentage = 0.0
                self.save(update_fields=[
                    'mastered_count', 'partial_count', 'needs_practice_count',
                    'completed_questions', 'score_percentage'
                ])
                return 0.0

            total_pts = 0.0
            max_pts = len(attempts) * 1.0
            m_count = 0
            p_count = 0
            np_count = 0

            for att in attempts:
                if att.self_rating == 'MASTERED':
                    total_pts += 1.0
                    m_count += 1
                elif att.self_rating == 'PARTIAL':
                    total_pts += 0.5
                    p_count += 1
                else:
                    np_count += 1

            self.mastered_count = m_count
            self.partial_count = p_count
            self.needs_practice_count = np_count
            self.completed_questions = len(attempts)
            self.score_percentage = round((total_pts / max_pts) * 100, 1) if max_pts > 0 else 0.0
            self.save(update_fields=[
                'mastered_count', 'partial_count', 'needs_practice_count',
                'completed_questions', 'score_percentage'
            ])
            return self.score_percentage


class PracticeAttempt(models.Model):
    RATING_CHOICES = [
        ('MASTERED', 'Mastered / Correct'),
        ('PARTIAL', 'Partially Correct'),
        ('NEEDS_PRACTICE', 'Needs Practice'),
        ('SKIPPED', 'Skipped'),
    ]

    session = models.ForeignKey(
        PracticeSession,
        on_delete=models.CASCADE,
        related_name='attempts'
    )
    question = models.ForeignKey(
        Question,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='attempts'
    )
    question_prompt_snapshot = models.TextField(blank=True, default='')
    expected_answer_snapshot = models.TextField(blank=True, default='')
    user_answer = models.TextField(
        blank=True,
        help_text="Spoken / transcribed or typed response during practice"
    )
    self_rating = models.CharField(
        max_length=20,
        choices=RATING_CHOICES,
        default='NEEDS_PRACTICE'
    )
    time_spent_seconds = models.PositiveIntegerField(
        default=0,
        validators=[MaxValueValidator(86400)]
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']
        constraints = [
            models.UniqueConstraint(
                fields=['session', 'question'],
                condition=Q(question__isnull=False),
                name='unique_attempt_per_session_question'
            )
        ]

    def save(self, *args, **kwargs):
        if self.question is not None:
            if not self.question_prompt_snapshot:
                self.question_prompt_snapshot = self.question.prompt
            if not self.expected_answer_snapshot:
                self.expected_answer_snapshot = self.question.expected_answer
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Attempt on Q#{self.question_id or 'deleted'}: {self.self_rating}"


class PracticeReminder(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='reminders'
    )
    title = models.CharField(
        max_length=150,
        default="Daily Recitation Drill",
        validators=[MinLengthValidator(3)]
    )
    reminder_time = models.TimeField()
    days_of_week = models.CharField(
        max_length=150,
        default="Mon, Wed, Fri",
        help_text="Days when reminder is active (e.g. Daily, Mon, Wed, Fri)"
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['reminder_time']
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'title', 'reminder_time'],
                name='unique_reminder_per_user_title_time'
            )
        ]

    def __str__(self):
        return f"{self.title} at {self.reminder_time} ({self.user.username})"


class Notification(models.Model):
    TYPE_CHOICES = [
        ('REMINDER', 'Practice Reminder'),
        ('ACHIEVEMENT', 'Achievement'),
        ('SYSTEM', 'System Alert'),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='notifications'
    )
    title = models.CharField(max_length=150)
    message = models.TextField()
    notification_type = models.CharField(
        max_length=20,
        choices=TYPE_CHOICES,
        default='REMINDER'
    )
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.title} for {self.user.username}"
