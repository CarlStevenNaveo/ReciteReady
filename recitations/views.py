import logging
import random
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.db.models import Avg, Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from .forms import (
    DeckForm,
    JoinDeckForm,
    PracticeReminderForm,
    PracticeSetupForm,
    QuestionForm,
)
from .models import (
    Deck,
    Notification,
    PracticeAttempt,
    PracticeReminder,
    PracticeSession,
    Question,
)

logger = logging.getLogger(__name__)

ALLOWED_ROLES = ['STUDENT', 'INSTRUCTOR', 'ADMIN']
VALID_RATINGS = {choice[0] for choice in PracticeAttempt.RATING_CHOICES}


def _can_view_deck(user, deck):
    return deck.is_public or deck.owner_id == user.id or user.is_admin_portal_user


def _can_edit_deck(user, deck):
    return deck.owner_id == user.id or user.is_admin_portal_user


def _parse_positive_int(raw_value):
    try:
        value = int(raw_value)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _unique_clone_title(user, base_title):
    candidate = f"{base_title} (Copy)"[:200]
    if not Deck.objects.filter(owner=user, title__iexact=candidate).exists():
        return candidate
    suffix = 2
    while True:
        candidate = f"{base_title[:185]} (Copy {suffix})"
        if not Deck.objects.filter(owner=user, title__iexact=candidate).exists():
            return candidate
        suffix += 1


# ==========================================
# QUESTION BANK & DECK MANAGEMENT
# ==========================================

@login_required
@role_required(ALLOWED_ROLES)
def deck_list_view(request):
    """
    Question Bank: Displays user's personal decks and public community decks.
    Uses select_related & prefetch_related to prevent N+1 queries.
    """
    search_query = request.GET.get('q', '').strip()
    my_decks = (
        Deck.objects.filter(owner=request.user)
        .select_related('owner')
        .prefetch_related('questions')
    )
    public_decks = (
        Deck.objects.filter(is_public=True)
        .exclude(owner=request.user)
        .select_related('owner')
        .prefetch_related('questions')
    )

    if search_query:
        query_filter = (
            Q(title__icontains=search_query)
            | Q(subject__icontains=search_query)
            | Q(description__icontains=search_query)
        )
        my_decks = my_decks.filter(query_filter)
        public_decks = public_decks.filter(query_filter)

    join_form = JoinDeckForm(user=request.user)

    context = {
        'my_decks': my_decks,
        'public_decks': public_decks,
        'search_query': search_query,
        'join_form': join_form,
        'total_user_questions': Question.objects.filter(deck__owner=request.user).count(),
    }
    return render(request, 'recitations/deck_list.html', context)


@login_required
@role_required(ALLOWED_ROLES)
def deck_create_view(request):
    """
    Creates a new recitation Question Deck.
    """
    if request.method == 'POST':
        form = DeckForm(request.POST, owner=request.user)
        if form.is_valid():
            deck = form.save(commit=False)
            deck.owner = request.user
            deck.save()
            messages.success(request, f'Deck "{deck.title}" created! Now add your first recitation questions.')
            return redirect('deck_detail', deck_id=deck.id)
        messages.error(request, 'Please correct the errors below.')
    else:
        form = DeckForm(owner=request.user)

    return render(request, 'recitations/deck_form.html', {
        'form': form,
        'title': 'Create New Question Deck',
        'btn_text': 'Create Deck'
    })


@login_required
@role_required(ALLOWED_ROLES)
def deck_detail_view(request, deck_id):
    """
    Displays questions in a deck, difficulty distribution, and action options.
    Blocks unauthorized access to private decks owned by other users.
    """
    deck = get_object_or_404(
        Deck.objects.select_related('owner').prefetch_related('questions'),
        id=deck_id,
    )
    if not _can_view_deck(request.user, deck):
        raise PermissionDenied('You do not have permission to view this private deck.')

    questions = deck.questions.all().order_by('id')
    recent_sessions = (
        PracticeSession.objects.filter(deck=deck, user=request.user)
        .select_related('deck')
        .order_by('-started_at')[:3]
    )

    context = {
        'deck': deck,
        'questions': questions,
        'is_owner': deck.owner_id == request.user.id,
        'recent_sessions': recent_sessions,
        'share_url': request.build_absolute_uri(f'/decks/join/?code={deck.share_code}'),
    }
    return render(request, 'recitations/deck_detail.html', context)


@login_required
@role_required(ALLOWED_ROLES)
def deck_edit_view(request, deck_id):
    """
    Updates an existing Question Deck (owner or staff only).
    """
    deck = get_object_or_404(Deck.objects.select_related('owner'), id=deck_id)
    if not _can_edit_deck(request.user, deck):
        raise PermissionDenied('You do not have permission to edit this deck.')

    if request.method == 'POST':
        form = DeckForm(request.POST, instance=deck, owner=deck.owner)
        if form.is_valid():
            form.save()
            messages.success(request, f'Deck "{deck.title}" updated successfully!')
            return redirect('deck_detail', deck_id=deck.id)
        messages.error(request, 'Please correct the errors below.')
    else:
        form = DeckForm(instance=deck, owner=deck.owner)

    return render(request, 'recitations/deck_form.html', {
        'form': form,
        'deck': deck,
        'title': f'Edit Deck: {deck.title}',
        'btn_text': 'Save Changes'
    })


@login_required
@role_required(ALLOWED_ROLES)
def deck_delete_view(request, deck_id):
    """
    Deletes a Question Deck (owner or staff only) after confirmation via POST.
    """
    deck = get_object_or_404(Deck.objects.select_related('owner'), id=deck_id)
    if not _can_edit_deck(request.user, deck):
        raise PermissionDenied('You do not have permission to delete this deck.')

    if request.method == 'POST':
        title = deck.title
        with transaction.atomic():
            deck.delete()
        messages.success(request, f'Deck "{title}" and all its questions have been deleted.')
        return redirect('deck_list')

    return render(request, 'recitations/deck_confirm_delete.html', {'deck': deck})


@login_required
@role_required(ALLOWED_ROLES)
def deck_join_view(request):
    """
    Deck Sharing: Allows users to find and open a public/shared deck using its share code.
    Private decks owned by other users are never exposed.
    """
    code = request.GET.get('code') or request.POST.get('share_code')
    if request.method == 'POST':
        form = JoinDeckForm(request.POST, user=request.user)
        if form.is_valid():
            deck = getattr(form, 'matched_deck', None) or get_object_or_404(
                Deck.objects.select_related('owner'),
                share_code=form.cleaned_data['share_code'],
            )
            messages.success(request, f'Found shared deck: "{deck.title}" by {deck.owner.username}!')
            return redirect('deck_detail', deck_id=deck.id)
        messages.error(request, 'Could not join deck. Please check the share code below.')
    else:
        initial = {'share_code': code} if code else {}
        form = JoinDeckForm(initial=initial, user=request.user)

    return render(request, 'recitations/deck_join.html', {'form': form})


@login_required
@role_required(ALLOWED_ROLES)
@require_POST
def deck_clone_view(request, deck_id):
    """
    Deck Sharing: Atomically clones a public (or own) deck into the user's library via POST only.
    """
    source_deck = get_object_or_404(
        Deck.objects.select_related('owner').prefetch_related('questions'),
        id=deck_id,
    )
    if not _can_view_deck(request.user, source_deck):
        raise PermissionDenied('Cannot clone a private deck.')

    with transaction.atomic():
        new_deck = Deck.objects.create(
            owner=request.user,
            title=_unique_clone_title(request.user, source_deck.title),
            description=source_deck.description,
            subject=source_deck.subject,
            is_public=False,
        )
        cloned_questions = [
            Question(
                deck=new_deck,
                prompt=q.prompt,
                expected_answer=q.expected_answer,
                difficulty=q.difficulty,
                tags=q.tags,
            )
            for q in source_deck.questions.all()
        ]
        if cloned_questions:
            Question.objects.bulk_create(cloned_questions)

    messages.success(
        request,
        f'Successfully cloned "{source_deck.title}" with {len(cloned_questions)} questions into your library!'
    )
    return redirect('deck_detail', deck_id=new_deck.id)


# ==========================================
# QUESTION CREATION & MANAGEMENT
# ==========================================

@login_required
@role_required(ALLOWED_ROLES)
def question_create_view(request, deck_id):
    """
    Adds a new recitation question with difficulty tag to a deck (owner/staff only).
    """
    deck = get_object_or_404(Deck.objects.select_related('owner'), id=deck_id)
    if not _can_edit_deck(request.user, deck):
        raise PermissionDenied('You do not have permission to add questions to this deck.')

    if request.method == 'POST':
        form = QuestionForm(request.POST, deck=deck)
        if form.is_valid():
            question = form.save(commit=False)
            question.deck = deck
            question.save()
            messages.success(request, 'Question added successfully!')
            if 'add_another' in request.POST:
                return redirect('question_create', deck_id=deck.id)
            return redirect('deck_detail', deck_id=deck.id)
        messages.error(request, 'Please correct the errors below.')
    else:
        form = QuestionForm(deck=deck)

    return render(request, 'recitations/question_form.html', {
        'form': form,
        'deck': deck,
        'title': f'Add Question to {deck.title}',
        'btn_text': 'Add Question'
    })


@login_required
@role_required(ALLOWED_ROLES)
def question_edit_view(request, question_id):
    """
    Edits an existing recitation question (deck owner/staff only).
    """
    question = get_object_or_404(
        Question.objects.select_related('deck', 'deck__owner'),
        id=question_id,
    )
    if not _can_edit_deck(request.user, question.deck):
        raise PermissionDenied('You do not have permission to edit this question.')

    if request.method == 'POST':
        form = QuestionForm(request.POST, instance=question, deck=question.deck)
        if form.is_valid():
            form.save()
            messages.success(request, 'Question updated successfully!')
            return redirect('deck_detail', deck_id=question.deck.id)
        messages.error(request, 'Please correct the errors below.')
    else:
        form = QuestionForm(instance=question, deck=question.deck)

    return render(request, 'recitations/question_form.html', {
        'form': form,
        'deck': question.deck,
        'question': question,
        'title': 'Edit Question',
        'btn_text': 'Save Changes'
    })


@login_required
@role_required(ALLOWED_ROLES)
def question_delete_view(request, question_id):
    """
    Deletes a recitation question (deck owner/staff only) after confirmation via POST.
    """
    question = get_object_or_404(
        Question.objects.select_related('deck', 'deck__owner'),
        id=question_id,
    )
    deck_id = question.deck_id
    if not _can_edit_deck(request.user, question.deck):
        raise PermissionDenied('You do not have permission to delete this question.')

    if request.method == 'POST':
        with transaction.atomic():
            question.delete()
        messages.success(request, 'Question deleted successfully.')
        return redirect('deck_detail', deck_id=deck_id)

    return render(request, 'recitations/question_confirm_delete.html', {
        'question': question,
        'deck': question.deck
    })


# ==========================================
# PRACTICE MANAGEMENT (RANDOM PRACTICE & SCORING)
# ==========================================

@login_required
@role_required(ALLOWED_ROLES)
def practice_setup_view(request, deck_id):
    """
    Practice Setup: Configures randomized practice session (question count, difficulty, countdown timer).
    Enforces privacy check so users cannot practice another user's private deck by ID.
    """
    deck = get_object_or_404(
        Deck.objects.select_related('owner').prefetch_related('questions'),
        id=deck_id,
    )
    if not _can_view_deck(request.user, deck):
        raise PermissionDenied('You do not have permission to practice this private deck.')

    available_count = deck.question_count

    if available_count == 0:
        messages.warning(request, 'This deck has no questions yet. Please add questions before practicing.')
        return redirect('deck_detail', deck_id=deck.id)

    if request.method == 'POST':
        form = PracticeSetupForm(request.POST, deck=deck)
        if form.is_valid():
            difficulty = form.cleaned_data['difficulty']
            time_limit = form.cleaned_data['time_limit']
            count = form.cleaned_data['question_count']
            randomize = form.cleaned_data['randomize']

            questions_qs = deck.questions.all()
            if difficulty and difficulty != 'ALL':
                questions_qs = questions_qs.filter(difficulty=difficulty)

            question_ids = list(questions_qs.values_list('id', flat=True))

            if not question_ids:
                messages.error(request, f'No questions found matching difficulty "{difficulty}".')
                return render(request, 'recitations/practice_setup.html', {
                    'deck': deck,
                    'form': form,
                    'available_count': available_count,
                })

            if randomize:
                random.shuffle(question_ids)

            selected_ids = question_ids[:count]

            with transaction.atomic():
                session = PracticeSession.objects.create(
                    user=request.user,
                    deck=deck,
                    time_limit_per_question=time_limit,
                    difficulty_filter=difficulty,
                    total_questions=len(selected_ids),
                    status='IN_PROGRESS'
                )

            request.session[f'practice_{session.id}_queue'] = selected_ids
            request.session[f'practice_{session.id}_index'] = 0

            return redirect('practice_session', session_id=session.id)
        messages.error(request, 'Please correct the practice settings below.')
    else:
        form = PracticeSetupForm(
            initial={'question_count': min(10, available_count)},
            deck=deck,
        )

    return render(request, 'recitations/practice_setup.html', {
        'deck': deck,
        'form': form,
        'available_count': available_count,
    })


@login_required
@role_required(ALLOWED_ROLES)
def practice_session_view(request, session_id):
    """
    Interactive Randomized Practice Interface (owner only).
    """
    practice_session = get_object_or_404(
        PracticeSession.objects.select_related('deck'),
        id=session_id,
        user=request.user,
    )

    queue = request.session.get(f'practice_{practice_session.id}_queue', [])
    index = request.session.get(f'practice_{practice_session.id}_index', 0)

    # Skip any questions deleted from the deck mid-session
    question = None
    while index < len(queue) and practice_session.status != 'COMPLETED':
        question = Question.objects.filter(
            id=queue[index],
            deck=practice_session.deck,
        ).first()
        if question is not None:
            break
        index += 1
        request.session[f'practice_{practice_session.id}_index'] = index

    # Finalize when completed or queue exhausted
    if question is None or index >= len(queue) or practice_session.status == 'COMPLETED':
        if practice_session.status != 'COMPLETED':
            with transaction.atomic():
                practice_session.status = 'COMPLETED'
                practice_session.completed_at = timezone.now()
                practice_session.save(update_fields=['status', 'completed_at'])
                practice_session.calculate_score()
        return redirect('practice_results', session_id=practice_session.id)

    progress_percent = int((index / len(queue)) * 100) if queue else 0

    context = {
        'practice_session': practice_session,
        'question': question,
        'current_number': index + 1,
        'total_in_session': len(queue),
        'progress_percent': progress_percent,
        'time_limit': practice_session.time_limit_per_question,
    }
    return render(request, 'recitations/practice_session.html', context)


@login_required
@role_required(ALLOWED_ROLES)
@require_POST
def practice_submit_answer_view(request, session_id):
    """
    Records a recitation answer, self-rating, and elapsed time atomically via POST only.
    Validates question membership in the session's deck, self_rating choice, and time_spent.
    """
    practice_session = get_object_or_404(
        PracticeSession.objects.select_related('deck'),
        id=session_id,
        user=request.user,
    )

    if practice_session.status == 'COMPLETED':
        messages.info(request, 'This practice session has already been completed.')
        return redirect('practice_results', session_id=practice_session.id)

    question_id = _parse_positive_int(request.POST.get('question_id'))
    if question_id is None:
        messages.error(request, 'Invalid question submission.')
        return redirect('practice_session', session_id=practice_session.id)

    # Strictly enforce question belongs to this session's deck
    question = get_object_or_404(Question, id=question_id, deck=practice_session.deck)

    user_answer = request.POST.get('user_answer', '').strip()[:10000]
    self_rating = request.POST.get('self_rating', '').strip()
    if self_rating not in VALID_RATINGS:
        messages.error(request, 'Please select a valid self-evaluation rating.')
        return redirect('practice_session', session_id=practice_session.id)

    raw_time = request.POST.get('time_spent', '0')
    try:
        time_spent = max(0, min(86400, int(raw_time)))
    except (TypeError, ValueError):
        time_spent = 0

    with transaction.atomic():
        attempt, created = PracticeAttempt.objects.get_or_create(
            session=practice_session,
            question=question,
            defaults={
                'user_answer': user_answer,
                'self_rating': self_rating,
                'time_spent_seconds': time_spent,
                'question_prompt_snapshot': question.prompt,
                'expected_answer_snapshot': question.expected_answer,
            },
        )
        if not created:
            messages.info(request, 'Your answer for this question was already recorded.')
        else:
            practice_session.calculate_score()

    if created:
        current_index = request.session.get(f'practice_{practice_session.id}_index', 0)
        request.session[f'practice_{practice_session.id}_index'] = current_index + 1

    return redirect('practice_session', session_id=practice_session.id)


@login_required
@role_required(ALLOWED_ROLES)
def practice_results_view(request, session_id):
    """
    Scoring & Attempt Summary:
    Students can only view their own attempts; Instructors/staff can review student attempts.
    POST with end_early=1 cleanly finalizes an in-progress session (PRG pattern); GET is read-only.
    """
    base_qs = PracticeSession.objects.select_related('deck', 'user')
    if request.user.role == 'INSTRUCTOR' or request.user.is_admin_portal_user:
        practice_session = get_object_or_404(base_qs, id=session_id)
    else:
        practice_session = get_object_or_404(base_qs, id=session_id, user=request.user)

    if request.method == 'POST' and request.POST.get('end_early') == '1':
        if practice_session.user_id != request.user.id:
            raise PermissionDenied('Only the session owner can end an active practice session.')
        if practice_session.status != 'COMPLETED':
            with transaction.atomic():
                practice_session.status = 'COMPLETED'
                practice_session.completed_at = timezone.now()
                practice_session.save(update_fields=['status', 'completed_at'])
                practice_session.calculate_score()
            messages.info(request, 'Practice session ended early and scored based on completed questions.')
        return redirect('practice_results', session_id=practice_session.id)

    attempts = list(practice_session.attempts.select_related('question').all())
    total_time = sum(a.time_spent_seconds for a in attempts)
    avg_time = round(total_time / len(attempts), 1) if attempts else 0

    score_offset = round(314 - (314 * practice_session.score_percentage / 100), 1)

    context = {
        'session': practice_session,
        'attempts': attempts,
        'total_time': total_time,
        'avg_time': avg_time,
        'score_offset': score_offset,
    }
    return render(request, 'recitations/practice_results.html', context)


# ==========================================
# PERFORMANCE ANALYTICS & DASHBOARD
# ==========================================

@login_required
@role_required(ALLOWED_ROLES)
def analytics_dashboard_view(request):
    """
    Performance Analytics: Tracks user scores, attempt history, mastery rate,
    and identifies weak questions to revisit.
    """
    sessions = PracticeSession.objects.filter(user=request.user, status='COMPLETED')
    total_sessions = sessions.count()

    total_attempts = PracticeAttempt.objects.filter(session__user=request.user)
    total_questions_attempted = total_attempts.count()

    mastered_count = total_attempts.filter(self_rating='MASTERED').count()
    partial_count = total_attempts.filter(self_rating='PARTIAL').count()
    needs_practice_count = total_attempts.filter(self_rating='NEEDS_PRACTICE').count()

    avg_score = sessions.aggregate(Avg('score_percentage'))['score_percentage__avg'] or 0.0

    # Weak areas: Questions flagged as NEEDS_PRACTICE (excluding deleted questions)
    weak_attempts = (
        PracticeAttempt.objects.filter(
            session__user=request.user,
            self_rating='NEEDS_PRACTICE',
            question__isnull=False,
        )
        .values('question__id', 'question__prompt', 'question__difficulty', 'question__deck__title', 'question__deck__id')
        .annotate(fail_count=Count('id'))
        .order_by('-fail_count')[:5]
    )

    recent_history = sessions.select_related('deck').order_by('-completed_at')[:10]

    readiness_score = min(100, int(avg_score * 1.05)) if avg_score > 0 else 0
    readiness_offset = round(314 - (314 * readiness_score / 100), 1)

    context = {
        'total_sessions': total_sessions,
        'total_questions_attempted': total_questions_attempted,
        'mastered_count': mastered_count,
        'partial_count': partial_count,
        'needs_practice_count': needs_practice_count,
        'avg_score': round(avg_score, 1),
        'readiness_score': readiness_score,
        'readiness_offset': readiness_offset,
        'weak_questions': weak_attempts,
        'recent_history': recent_history,
    }
    return render(request, 'recitations/analytics_dashboard.html', context)


# ==========================================
# NOTIFICATIONS & PRACTICE REMINDERS
# ==========================================

@login_required
@role_required(ALLOWED_ROLES)
def reminders_view(request):
    """
    Notifications: Configure practice reminders and manage notification alerts.
    Preserves bound validation errors on invalid POST and dispatches both in-app
    and email alerts on test reminder trigger.
    """
    form = PracticeReminderForm(user=request.user)

    if request.method == 'POST':
        if 'create_reminder' in request.POST:
            form = PracticeReminderForm(request.POST, user=request.user)
            if form.is_valid():
                try:
                    with transaction.atomic():
                        reminder = form.save(commit=False)
                        reminder.user = request.user
                        reminder.save()
                    messages.success(
                        request,
                        f'Practice reminder "{reminder.title}" set for {reminder.reminder_time.strftime("%I:%M %p").lstrip("0")}!'
                    )
                    return redirect('reminders')
                except IntegrityError:
                    form.add_error(None, 'You already have an identical reminder scheduled for this time.')
            messages.error(request, 'Please correct the errors in the reminder form.')

        elif 'toggle_reminder' in request.POST:
            reminder_id = _parse_positive_int(request.POST.get('reminder_id'))
            if reminder_id is None:
                messages.error(request, 'Invalid reminder selected.')
                return redirect('reminders')
            reminder = get_object_or_404(PracticeReminder, id=reminder_id, user=request.user)
            reminder.is_active = not reminder.is_active
            reminder.save(update_fields=['is_active'])
            status_text = "activated" if reminder.is_active else "paused"
            messages.info(request, f'Reminder "{reminder.title}" has been {status_text}.')
            return redirect('reminders')

        elif 'delete_reminder' in request.POST:
            reminder_id = _parse_positive_int(request.POST.get('reminder_id'))
            if reminder_id is None:
                messages.error(request, 'Invalid reminder selected.')
                return redirect('reminders')
            reminder = get_object_or_404(PracticeReminder, id=reminder_id, user=request.user)
            reminder.delete()
            messages.success(request, 'Practice reminder deleted.')
            return redirect('reminders')

        elif 'send_test_notification' in request.POST:
            with transaction.atomic():
                Notification.objects.create(
                    user=request.user,
                    title="Time for your Recitation Drill!",
                    message="Consistent practice builds confidence. Take 5 minutes to test yourself on a question deck.",
                    notification_type='REMINDER'
                )
            email_sent = False
            if request.user.email:
                try:
                    send_mail(
                        subject="[ReciteReady] Test Practice Reminder",
                        message=(
                            f"Hi {request.user.first_name or request.user.username},\n\n"
                            "This is a test practice reminder from ReciteReady. "
                            "Consistent oral drills build recitation confidence!"
                        ),
                        from_email=settings.DEFAULT_FROM_EMAIL,
                        recipient_list=[request.user.email],
                        fail_silently=False,
                    )
                    email_sent = True
                except Exception as exc:
                    logger.warning("Test reminder email delivery failed for %s: %s", request.user.email, exc)
            if email_sent:
                messages.success(request, 'Test reminder sent to your notification center and email!')
            else:
                messages.success(request, 'Test notification sent to your notification center!')
            return redirect('reminders')

        elif 'mark_read' in request.POST:
            Notification.objects.filter(user=request.user, is_read=False).update(is_read=True)
            messages.info(request, 'All notifications marked as read.')
            return redirect('reminders')

    reminders = PracticeReminder.objects.filter(user=request.user)
    notifications = Notification.objects.filter(user=request.user).order_by('-created_at')[:15]
    unread_count = Notification.objects.filter(user=request.user, is_read=False).count()

    context = {
        'form': form,
        'reminders': reminders,
        'notifications': notifications,
        'unread_count': unread_count,
    }
    return render(request, 'recitations/reminders.html', context)
