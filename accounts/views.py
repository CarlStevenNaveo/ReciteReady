from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login as auth_login, logout as auth_logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db.models import Avg, Count, Q
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .forms import UserRegistrationForm, UserLoginForm, UserProfileUpdateForm, CustomPasswordChangeForm
from .decorators import role_required
from .models import User


def landing_page_view(request):
    """
    Public landing page for ReciteReady.
    If the user is already authenticated, redirect directly to their dashboard.
    """
    if request.user.is_authenticated:
        return redirect('role_dashboard')
    return render(request, 'home.html')


def register_view(request):
    """
    Handles user registration with comprehensive validation:
    - Unique username & email
    - Password hashing and strength validation
    - Password confirmation matching
    - Role selection (Student or Instructor)
    """
    if request.user.is_authenticated:
        return redirect('role_dashboard')

    if request.method == 'POST':
        form = UserRegistrationForm(request.POST, request.FILES)
        if form.is_valid():
            user = form.save()
            messages.success(
                request,
                f"Account successfully created for {user.username}! You can now sign in."
            )
            return redirect('login')
        else:
            messages.error(request, "Registration failed. Please check the errors below.")
    else:
        form = UserRegistrationForm()

    return render(request, 'accounts/register.html', {'form': form})


def login_view(request):
    """
    Authenticates registered users via either username or email.
    Provides clear error messages on failure and session redirection on success.
    """
    if request.user.is_authenticated:
        return redirect('role_dashboard')

    next_url = request.GET.get('next') or request.POST.get('next')

    if request.method == 'POST':
        form = UserLoginForm(request.POST, request=request)
        if form.is_valid():
            user = form.get_user()
            auth_login(request, user)
            messages.success(
                request,
                f"Welcome back, {user.first_name or user.username}! "
                f"Logged in as {user.portal_role_label}."
            )

            if next_url and url_has_allowed_host_and_scheme(
                next_url, allowed_hosts={request.get_host()}
            ):
                return redirect(next_url)

            return redirect('role_dashboard')
        else:
            messages.error(request, "Invalid username/email or password.")
    else:
        form = UserLoginForm()

    return render(request, 'accounts/login.html', {
        'form': form,
        'next': next_url,
    })


@require_POST
def logout_view(request):
    """
    Ends the user's session via POST only and redirects to the login page with a success message.
    """
    if request.user.is_authenticated:
        auth_logout(request)
        messages.info(request, "You have been logged out successfully.")
    return redirect('login')


@login_required
def role_dashboard_view(request):
    """
    Central dispatcher that routes authenticated users to their specific dashboard
    based on their assigned role (Admin / Maker -> Admin Portal).
    """
    if request.user.is_admin_portal_user:
        return redirect('admin_portal')
    if request.user.role == 'INSTRUCTOR':
        return redirect('instructor_dashboard')
    elif request.user.role == 'STUDENT':
        return redirect('student_dashboard')
    return redirect('student_dashboard')


@login_required
@role_required(['ADMIN'])
def admin_portal_view(request):
    """
    Maker / Administrator Portal:
    - Platform-wide live PostgreSQL stats (users, roles, decks, questions, drills, average mastery)
    - Searchable & filterable user management (activate/deactivate accounts, assign roles)
    - Platform-wide deck moderation (visibility toggle, edit, delete)
    - Live recent practice sessions across all users
    """
    from recitations.models import Deck, PracticeSession, Question

    search_q = request.GET.get('q', '').strip()
    role_filter = request.GET.get('role', 'ALL').upper()

    users_qs = (
        User.objects.annotate(
            deck_count=Count('decks', distinct=True),
            session_count=Count('practice_sessions', distinct=True),
        )
        .order_by('-is_superuser', '-is_staff', '-date_joined')
    )
    if search_q:
        users_qs = users_qs.filter(
            Q(username__icontains=search_q)
            | Q(email__icontains=search_q)
            | Q(first_name__icontains=search_q)
            | Q(last_name__icontains=search_q)
        )
    if role_filter == 'ADMIN':
        users_qs = users_qs.filter(Q(role='ADMIN') | Q(is_staff=True) | Q(is_superuser=True))
    elif role_filter in {'STUDENT', 'INSTRUCTOR'}:
        users_qs = users_qs.filter(role=role_filter, is_staff=False, is_superuser=False)

    all_users = User.objects.all()
    admin_count = all_users.filter(Q(role='ADMIN') | Q(is_staff=True) | Q(is_superuser=True)).count()
    student_count = all_users.filter(role='STUDENT', is_staff=False, is_superuser=False).count()
    instructor_count = all_users.filter(role='INSTRUCTOR', is_staff=False, is_superuser=False).count()

    all_decks = (
        Deck.objects.select_related('owner')
        .prefetch_related('questions')
        .order_by('-created_at')
    )
    completed_sessions = (
        PracticeSession.objects.filter(status='COMPLETED')
        .select_related('user', 'deck')
        .order_by('-completed_at')
    )
    avg_score = completed_sessions.aggregate(Avg('score_percentage'))['score_percentage__avg']

    context = {
        'role_title': 'Admin Portal',
        'search_q': search_q,
        'role_filter': role_filter,
        'stats': {
            'total_users': all_users.count(),
            'active_users': all_users.filter(is_active=True).count(),
            'admin_count': admin_count,
            'student_count': student_count,
            'instructor_count': instructor_count,
            'total_decks': all_decks.count(),
            'public_decks': all_decks.filter(is_public=True).count(),
            'total_questions': Question.objects.count(),
            'completed_sessions': completed_sessions.count(),
            'platform_avg': f"{round(avg_score, 1)}%" if avg_score is not None else "0.0%",
        },
        'users_list': users_qs[:50],
        'all_decks': all_decks[:15],
        'recent_sessions': completed_sessions[:8],
    }
    return render(request, 'accounts/admin_portal.html', context)


@login_required
@role_required(['ADMIN'])
@require_POST
def admin_toggle_user_active_view(request, user_id):
    target = get_object_or_404(User, id=user_id)
    if target.id == request.user.id:
        messages.error(request, "You cannot deactivate your own admin account from here.")
        return redirect('admin_portal')
    if target.is_superuser and not request.user.is_superuser:
        messages.error(request, "Only a superuser maker can modify another superuser account.")
        return redirect('admin_portal')

    target.is_active = not target.is_active
    target.save(update_fields=['is_active'])
    state_label = "activated" if target.is_active else "deactivated"
    messages.success(request, f"Account @{target.username} has been {state_label}.")
    return redirect('admin_portal')


@login_required
@role_required(['ADMIN'])
@require_POST
def admin_change_user_role_view(request, user_id):
    target = get_object_or_404(User, id=user_id)
    new_role = request.POST.get('role', '').upper()
    if new_role not in {'STUDENT', 'INSTRUCTOR', 'ADMIN'}:
        messages.error(request, "Invalid role selection.")
        return redirect('admin_portal')
    if target.id == request.user.id:
        messages.error(request, "You cannot change your own role from the Admin Portal.")
        return redirect('admin_portal')
    if target.is_superuser and not request.user.is_superuser:
        messages.error(request, "Only a superuser maker can change a superuser's role.")
        return redirect('admin_portal')

    target.role = new_role
    target.save(update_fields=['role'])
    messages.success(request, f"Updated @{target.username}'s role to {target.get_role_display()}.")
    return redirect('admin_portal')


@login_required
@role_required(['ADMIN'])
@require_POST
def admin_toggle_deck_public_view(request, deck_id):
    from recitations.models import Deck

    deck = get_object_or_404(Deck, id=deck_id)
    deck.is_public = not deck.is_public
    deck.save(update_fields=['is_public'])
    vis = "Public" if deck.is_public else "Private"
    messages.success(request, f"Deck '{deck.title}' is now {vis}.")
    return redirect('admin_portal')


@login_required
@role_required(['ADMIN'])
@require_POST
def admin_delete_deck_view(request, deck_id):
    from recitations.models import Deck

    deck = get_object_or_404(Deck, id=deck_id)
    title = deck.title
    deck.delete()
    messages.info(request, f"Deck '{title}' was removed from the platform.")
    return redirect('admin_portal')


@login_required
@role_required(['INSTRUCTOR'])
def instructor_dashboard_view(request):
    """
    Role-specific dashboard for Instructors backed by live PostgreSQL/Supabase data:
    - Real counts of registered students, authored decks, completed student drills, and class average
    - Live list of instructor's recitation decks with share codes and question counts
    - Live feed of recent student recitation practice evaluations
    """
    from .models import User
    from recitations.models import Deck, PracticeSession, Question
    from django.db.models import Avg

    total_students = User.objects.filter(role='STUDENT').count()
    instructor_decks = (
        Deck.objects.filter(owner=request.user)
        .select_related('owner')
        .prefetch_related('questions')
        .order_by('-created_at')
    )
    total_questions_authored = Question.objects.filter(deck__owner=request.user).count()

    completed_sessions = PracticeSession.objects.filter(status='COMPLETED').select_related('user', 'deck').order_by('-completed_at')
    total_completed_sessions = completed_sessions.count()
    avg_score = completed_sessions.aggregate(Avg('score_percentage'))['score_percentage__avg']
    class_average = f"{round(avg_score, 1)}%" if avg_score is not None else "0.0%"

    context = {
        'role_title': 'Instructor Portal',
        'stats': {
            'total_students': total_students,
            'active_decks': instructor_decks.count(),
            'total_questions': total_questions_authored,
            'completed_sessions': total_completed_sessions,
            'class_average': class_average,
        },
        'instructor_decks': instructor_decks[:6],
        'recent_recitations': completed_sessions[:6],
    }
    return render(request, 'accounts/instructor_dashboard.html', context)


@login_required
@role_required(['STUDENT'])
def student_dashboard_view(request):
    """
    Role-specific dashboard for Students:
    - Real-time metrics: Completed Defenses, Decks Available, Overall Average, Readiness Score
    - Spotlight: Active/Next Recitation Deck to practice
    - Recitation attempt history with scores and timestamps
    """
    from recitations.models import PracticeSession, Deck
    from django.db.models import Avg

    user_sessions = PracticeSession.objects.filter(user=request.user, status='COMPLETED')
    completed_recitations = user_sessions.count()
    avg_score = user_sessions.aggregate(Avg('score_percentage'))['score_percentage__avg'] or 0.0

    user_decks = Deck.objects.filter(owner=request.user)
    total_decks = user_decks.count() + Deck.objects.filter(is_public=True).exclude(owner=request.user).count()
    readiness_score = min(100, int(avg_score * 1.05)) if avg_score > 0 else 0

    recent_sessions = user_sessions.select_related('deck').order_by('-completed_at')[:4]
    latest_deck = user_decks.first() or Deck.objects.filter(is_public=True).first()

    context = {
        'role_title': 'Student Portal',
        'stats': {
            'completed_recitations': completed_recitations,
            'upcoming_recitations': total_decks,
            'overall_grade': f"{round(avg_score, 1)}%",
            'readiness_score': f"{readiness_score}%",
            'readiness_num': readiness_score,
            'readiness_offset': round(314 - (314 * readiness_score / 100), 1),
        },
        'latest_deck': latest_deck,
        'recent_sessions': recent_sessions,
        'has_activity': completed_recitations > 0,
    }
    return render(request, 'accounts/student_dashboard.html', context)


@login_required
def profile_view(request):
    """
    Enables logged-in users to view their own profile.
    Strictly isolated: users can only view their own user account details.
    """
    return render(request, 'accounts/profile.html', {
        'user': request.user
    })


@login_required
def profile_edit_view(request):
    """
    Enables logged-in users to update their profile information.
    Strictly isolated: users can only edit their own account details (instance=request.user).
    """
    if request.method == 'POST':
        form = UserProfileUpdateForm(
            request.POST,
            request.FILES,
            instance=request.user
        )
        if form.is_valid():
            form.save()
            messages.success(request, "Your profile has been updated successfully!")
            return redirect('profile')
        else:
            messages.error(request, "Failed to update profile. Please check the errors below.")
    else:
        form = UserProfileUpdateForm(instance=request.user)

    return render(request, 'accounts/profile_edit.html', {
        'form': form
    })


@login_required
def account_settings_view(request):
    """
    Account Management: View account settings, change password, and account options.
    """
    password_form = CustomPasswordChangeForm(user=request.user)
    return render(request, 'accounts/account_settings.html', {
        'password_form': password_form,
    })


@login_required
def change_password_view(request):
    """
    Account Management: Handles password update securely.
    """
    if request.method == 'POST':
        form = CustomPasswordChangeForm(user=request.user, data=request.POST)
        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)
            messages.success(request, "Your password has been changed successfully!")
            return redirect('account_settings')
        else:
            messages.error(request, "Please correct the errors in the password form.")
            return render(request, 'accounts/account_settings.html', {'password_form': form})
    return redirect('account_settings')


@login_required
def deactivate_account_view(request):
    """
    Account Management: Deactivates student account upon confirmation.
    """
    if request.method == 'POST':
        user = request.user
        user.is_active = False
        user.save()
        auth_logout(request)
        messages.info(request, "Your account has been deactivated. Contact administration if you wish to reactivate.")
        return redirect('home')
    return render(request, 'accounts/account_deactivate_confirm.html')
