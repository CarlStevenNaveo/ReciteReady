import logging
from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from recitations.models import Notification, PracticeReminder

logger = logging.getLogger(__name__)

WEEKDAY_MAP = {
    'mon': 0, 'monday': 0,
    'tue': 1, 'tues': 1, 'tuesday': 1,
    'wed': 2, 'wednesday': 2,
    'thu': 3, 'thur': 3, 'thurs': 3, 'thursday': 3,
    'fri': 4, 'friday': 4,
    'sat': 5, 'saturday': 5,
    'sun': 6, 'sunday': 6,
}


def reminder_matches_weekday(days_str, weekday_index):
    """Return True if a reminder's days_of_week string includes weekday_index (0=Mon..6=Sun)."""
    normalized = (days_str or '').strip().lower()
    if not normalized or normalized in {'daily', 'every day', 'everyday', 'all'}:
        return True
    if normalized == 'weekdays':
        return weekday_index < 5
    if normalized == 'weekends':
        return weekday_index >= 5

    tokens = [token.strip().lower() for token in normalized.split(',') if token.strip()]
    matched_days = {WEEKDAY_MAP[t] for t in tokens if t in WEEKDAY_MAP}
    return weekday_index in matched_days


def is_within_time_window(reminder_time, now_local, window_minutes):
    """Check if reminder_time falls within +/- window_minutes of now_local."""
    reminder_dt = now_local.replace(
        hour=reminder_time.hour,
        minute=reminder_time.minute,
        second=0,
        microsecond=0,
    )
    diff_seconds = abs((now_local - reminder_dt).total_seconds())
    return diff_seconds <= window_minutes * 60


class Command(BaseCommand):
    help = (
        "Dispatches due PracticeReminder notifications both in-app and via configured "
        "Django email backend (resolves PD2 ISS-02)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--window',
            type=int,
            default=15,
            help='Match reminders within +/- N minutes of current local time (default: 15).',
        )
        parser.add_argument(
            '--force',
            action='store_true',
            help='Dispatch all active reminders regardless of current day/time window.',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Preview due reminders without creating notifications or sending emails.',
        )

    def handle(self, *args, **options):
        window = max(0, options['window'])
        force = options['force']
        dry_run = options['dry_run']

        now_local = timezone.localtime(timezone.now())
        today = now_local.date()
        weekday = now_local.weekday()

        active_reminders = PracticeReminder.objects.filter(
            is_active=True,
            user__is_active=True,
        ).select_related('user')

        dispatched = 0
        skipped = 0

        for reminder in active_reminders:
            if not force:
                if not reminder_matches_weekday(reminder.days_of_week, weekday):
                    continue
                if not is_within_time_window(reminder.reminder_time, now_local, window):
                    continue

            notif_title = f"Reminder: {reminder.title}"
            already_sent_today = Notification.objects.filter(
                user=reminder.user,
                notification_type='REMINDER',
                title=notif_title,
                created_at__date=today,
            ).exists()

            if already_sent_today and not force:
                skipped += 1
                continue

            body = (
                f"Hi {reminder.user.first_name or reminder.user.username},\n\n"
                f"It is time for your scheduled ReciteReady practice drill: \"{reminder.title}\" "
                f"({reminder.reminder_time.strftime('%I:%M %p').lstrip('0')} — {reminder.days_of_week}).\n\n"
                f"Log in to practice a randomized deck and keep your readiness score sharp!"
            )

            if dry_run:
                self.stdout.write(f"[DRY RUN] Would send reminder '{reminder.title}' to {reminder.user.email}")
                dispatched += 1
                continue

            with transaction.atomic():
                Notification.objects.create(
                    user=reminder.user,
                    title=notif_title,
                    message=f'Scheduled drill "{reminder.title}" is due ({reminder.days_of_week}).',
                    notification_type='REMINDER',
                )
                if reminder.user.email:
                    try:
                        send_mail(
                            subject=f"[ReciteReady] {notif_title}",
                            message=body,
                            from_email=settings.DEFAULT_FROM_EMAIL,
                            recipient_list=[reminder.user.email],
                            fail_silently=False,
                        )
                    except Exception as exc:
                        logger.warning("Failed sending reminder email to %s: %s", reminder.user.email, exc)
                        self.stderr.write(
                            self.style.WARNING(
                                f"Email delivery failed for {reminder.user.email} (in-app alert saved): {exc}"
                            )
                        )
            dispatched += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Reminder dispatch complete: {dispatched} sent, {skipped} skipped (already sent today)."
            )
        )
