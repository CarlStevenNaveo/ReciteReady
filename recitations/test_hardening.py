from datetime import time
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from .models import (
    Deck,
    Notification,
    PracticeAttempt,
    PracticeReminder,
    PracticeSession,
    Question,
)

User = get_user_model()


class RecitationHardeningTestCase(TestCase):
    """
    Project Development 3 (PD3) automated test suite covering:
    - Server-side form validation & business rules (valid & invalid input)
    - Authentication & role-based access control
    - Cross-user / IDOR blocking
    - POST-only state mutation & CSRF protection
    - Data integrity (constraints, atomic cloning, SET_NULL snapshots, N+1 prevention)
    - Custom 404 error handling & PD2 ISS-02 email reminder dispatch
    """

    def setUp(self):
        self.client = Client()
        self.owner = User.objects.create_user(
            username='student_owner',
            email='owner@reciteready.test',
            password='HardenedPassword123!',
            role='STUDENT',
            first_name='Carl',
            last_name='Naveo',
        )
        self.other_student = User.objects.create_user(
            username='student_other',
            email='other@reciteready.test',
            password='HardenedPassword123!',
            role='STUDENT',
            first_name='Jane',
            last_name='Reyes',
        )
        self.instructor = User.objects.create_user(
            username='instructor_demo_test',
            email='instructor@reciteready.test',
            password='HardenedPassword123!',
            role='INSTRUCTOR',
            first_name='Maria',
            last_name='Santos',
        )

        self.public_deck = Deck.objects.create(
            owner=self.owner,
            title='IM2 Public Normalization Deck',
            subject='Information Management 2',
            description='Public deck for recitation practice.',
            is_public=True,
        )
        self.private_deck = Deck.objects.create(
            owner=self.owner,
            title='IM2 Private Defense Notes',
            subject='Information Management 2',
            description='Private study deck.',
            is_public=False,
        )

        self.q_public_1 = Question.objects.create(
            deck=self.public_deck,
            prompt='What is First Normal Form (1NF)?',
            expected_answer='Atomic values in every column with no repeating groups.',
            difficulty='EASY',
            tags='1NF, Normalization',
        )
        self.q_public_2 = Question.objects.create(
            deck=self.public_deck,
            prompt='Explain Boyce-Codd Normal Form (BCNF).',
            expected_answer='Every determinant must be a candidate key.',
            difficulty='HARD',
            tags='BCNF, Keys',
        )
        self.q_private = Question.objects.create(
            deck=self.private_deck,
            prompt='Confidential oral defense prompt for thesis panel.',
            expected_answer='Private expected answer key points.',
            difficulty='MEDIUM',
            tags='Private',
        )

    # =========================================================================
    # 1. VALID & INVALID INPUT VALIDATION TESTS
    # =========================================================================

    def test_deck_create_valid_input(self):
        """Valid deck submission creates record, generates share code, and redirects (PRG)."""
        self.client.force_login(self.owner)
        response = self.client.post(reverse('deck_create'), {
            'title': 'Operating Systems Viva',
            'subject': 'CSIT340',
            'description': 'Processes, threads, and deadlocks.',
            'is_public': True,
        })
        created = Deck.objects.get(owner=self.owner, title='Operating Systems Viva')
        self.assertRedirects(response, reverse('deck_detail', args=[created.id]))
        self.assertRegex(created.share_code, r'^RR-[A-Z0-9]{6}$')

    def test_deck_create_invalid_short_and_duplicate_title(self):
        """Blank/short deck title and duplicate title for same owner are rejected server-side."""
        self.client.force_login(self.owner)

        short_resp = self.client.post(reverse('deck_create'), {
            'title': 'AB',
            'subject': 'IM2',
            'description': '',
        })
        self.assertEqual(short_resp.status_code, 200)
        self.assertIn('title', short_resp.context['form'].errors)

        dup_resp = self.client.post(reverse('deck_create'), {
            'title': 'im2 public normalization deck',  # case-insensitive duplicate
            'subject': 'IM2',
            'description': '',
        })
        self.assertEqual(dup_resp.status_code, 200)
        self.assertIn('You already have a deck with this title.', dup_resp.context['form'].errors['title'])

    def test_question_create_invalid_and_duplicate_prompt(self):
        """Too-short prompt, >10 tags, and duplicate question prompt in same deck fail validation."""
        self.client.force_login(self.owner)

        invalid_resp = self.client.post(reverse('question_create', args=[self.public_deck.id]), {
            'prompt': 'Why?',
            'expected_answer': 'Ok',
            'difficulty': 'EASY',
            'tags': 't1,t2,t3,t4,t5,t6,t7,t8,t9,t10,t11',
        })
        self.assertEqual(invalid_resp.status_code, 200)
        form_errors = invalid_resp.context['form'].errors
        self.assertIn('prompt', form_errors)
        self.assertIn('expected_answer', form_errors)
        self.assertIn('tags', form_errors)

        dup_resp = self.client.post(reverse('question_create', args=[self.public_deck.id]), {
            'prompt': 'what is first normal form (1nf)?',
            'expected_answer': 'Atomic column values.',
            'difficulty': 'EASY',
            'tags': '1NF',
        })
        self.assertEqual(dup_resp.status_code, 200)
        self.assertIn('This exact question already exists in this deck.', dup_resp.context['form'].errors['prompt'])

    def test_practice_setup_invalid_timer_and_excessive_count(self):
        """Arbitrary/negative timer and question_count exceeding available questions are rejected."""
        self.client.force_login(self.owner)
        resp = self.client.post(reverse('practice_setup', args=[self.public_deck.id]), {
            'difficulty': 'ALL',
            'time_limit': -30,
            'question_count': 25,
            'randomize': True,
        })
        self.assertEqual(resp.status_code, 200)
        self.assertIn('time_limit', resp.context['form'].errors)
        self.assertEqual(PracticeSession.objects.count(), 0)

        over_count_resp = self.client.post(reverse('practice_setup', args=[self.public_deck.id]), {
            'difficulty': 'ALL',
            'time_limit': 45,
            'question_count': 10,  # Only 2 questions exist in public_deck
            'randomize': True,
        })
        self.assertEqual(over_count_resp.status_code, 200)
        self.assertIn('question_count', over_count_resp.context['form'].errors)
        self.assertEqual(PracticeSession.objects.count(), 0)

    def test_reminder_invalid_days_preserves_errors_and_blocks_duplicates(self):
        """Invalid reminder weekdays preserve form errors on render; duplicate reminders rejected."""
        self.client.force_login(self.owner)
        bad_resp = self.client.post(reverse('reminders'), {
            'create_reminder': '1',
            'title': 'Evening Drill',
            'reminder_time': '19:30',
            'days_of_week': 'Funday, Marsday',
            'is_active': True,
        })
        self.assertEqual(bad_resp.status_code, 200)
        self.assertIn('days_of_week', bad_resp.context['form'].errors)
        self.assertContains(bad_resp, 'Invalid day(s)')

        # Create valid reminder first
        ok_resp = self.client.post(reverse('reminders'), {
            'create_reminder': '1',
            'title': 'Evening Drill',
            'reminder_time': '19:30',
            'days_of_week': 'mon, wed, fri',
            'is_active': True,
        })
        self.assertRedirects(ok_resp, reverse('reminders'))
        reminder = PracticeReminder.objects.get(user=self.owner, title='Evening Drill')
        self.assertEqual(reminder.days_of_week, 'Mon, Wed, Fri')

        # Duplicate title + time rejected
        dup_resp = self.client.post(reverse('reminders'), {
            'create_reminder': '1',
            'title': 'Evening Drill',
            'reminder_time': '19:30',
            'days_of_week': 'Daily',
            'is_active': True,
        })
        self.assertEqual(dup_resp.status_code, 200)
        self.assertTrue(dup_resp.context['form'].non_field_errors())
        self.assertEqual(PracticeReminder.objects.filter(user=self.owner).count(), 1)

    # =========================================================================
    # 2. AUTHENTICATION, ROLE CHECKS & CROSS-USER ACCESS CONTROL TESTS
    # =========================================================================

    def test_core_feature_views_require_login(self):
        """Anonymous users attempting to access any core feature view redirect to login."""
        protected_urls = [
            reverse('deck_list'),
            reverse('deck_create'),
            reverse('deck_join'),
            reverse('deck_detail', args=[self.public_deck.id]),
            reverse('deck_edit', args=[self.public_deck.id]),
            reverse('deck_delete', args=[self.public_deck.id]),
            reverse('question_create', args=[self.public_deck.id]),
            reverse('question_edit', args=[self.q_public_1.id]),
            reverse('question_delete', args=[self.q_public_1.id]),
            reverse('practice_setup', args=[self.public_deck.id]),
            reverse('analytics_dashboard'),
            reverse('reminders'),
        ]
        for url in protected_urls:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 302, f"Expected 302 login redirect for {url}")
            self.assertTrue(resp.url.startswith(reverse('login')))

    def test_cannot_view_other_users_private_deck(self):
        """Another student changing deck_id in URL to a private deck receives 403 Forbidden."""
        self.client.force_login(self.other_student)
        resp = self.client.get(reverse('deck_detail', args=[self.private_deck.id]))
        self.assertEqual(resp.status_code, 403)
        self.assertNotContains(resp, 'Confidential oral defense prompt', status_code=403)

    def test_cannot_edit_or_delete_other_users_deck(self):
        """Another student cannot edit or delete another user's deck via URL manipulation."""
        self.client.force_login(self.other_student)

        edit_get = self.client.get(reverse('deck_edit', args=[self.public_deck.id]))
        self.assertEqual(edit_get.status_code, 403)

        edit_post = self.client.post(reverse('deck_edit', args=[self.public_deck.id]), {
            'title': 'Hijacked Deck Title',
            'subject': 'Hacked',
            'description': 'Attempted tamper',
        })
        self.assertEqual(edit_post.status_code, 403)
        self.public_deck.refresh_from_db()
        self.assertEqual(self.public_deck.title, 'IM2 Public Normalization Deck')

        del_post = self.client.post(reverse('deck_delete', args=[self.public_deck.id]))
        self.assertEqual(del_post.status_code, 403)
        self.assertTrue(Deck.objects.filter(id=self.public_deck.id).exists())

    def test_cannot_add_edit_or_delete_other_users_question(self):
        """Non-owners receive 403 when attempting question CRUD on someone else's deck."""
        self.client.force_login(self.other_student)

        add_resp = self.client.post(reverse('question_create', args=[self.public_deck.id]), {
            'prompt': 'Injected question prompt?',
            'expected_answer': 'Injected answer',
            'difficulty': 'EASY',
        })
        self.assertEqual(add_resp.status_code, 403)

        edit_resp = self.client.post(reverse('question_edit', args=[self.q_public_1.id]), {
            'prompt': 'Tampered prompt?',
            'expected_answer': 'Tampered answer',
            'difficulty': 'HARD',
        })
        self.assertEqual(edit_resp.status_code, 403)

        del_resp = self.client.post(reverse('question_delete', args=[self.q_public_1.id]))
        self.assertEqual(del_resp.status_code, 403)
        self.assertTrue(Question.objects.filter(id=self.q_public_1.id).exists())

    def test_cannot_practice_other_users_private_deck_idor(self):
        """IDOR fix: another user cannot start a practice session on someone else's private deck."""
        self.client.force_login(self.other_student)
        get_resp = self.client.get(reverse('practice_setup', args=[self.private_deck.id]))
        self.assertEqual(get_resp.status_code, 403)

        post_resp = self.client.post(reverse('practice_setup', args=[self.private_deck.id]), {
            'difficulty': 'ALL',
            'time_limit': 45,
            'question_count': 1,
            'randomize': True,
        })
        self.assertEqual(post_resp.status_code, 403)
        self.assertEqual(PracticeSession.objects.filter(deck=self.private_deck).count(), 0)

    def test_cannot_join_or_leak_other_users_private_deck_by_share_code(self):
        """Entering another user's private share code returns generic error without leaking title."""
        self.client.force_login(self.other_student)
        resp = self.client.post(reverse('deck_join'), {
            'share_code': self.private_deck.share_code,
        })
        self.assertEqual(resp.status_code, 200)
        self.assertIn('share_code', resp.context['form'].errors)
        self.assertNotContains(resp, self.private_deck.title)

    def test_cannot_submit_answer_for_question_from_another_deck(self):
        """Submitting a question_id belonging to another (private) deck is rejected with 404."""
        self.client.force_login(self.other_student)
        session = PracticeSession.objects.create(
            user=self.other_student,
            deck=self.public_deck,
            total_questions=1,
            status='IN_PROGRESS',
        )
        resp = self.client.post(reverse('practice_submit_answer', args=[session.id]), {
            'question_id': self.q_private.id,
            'user_answer': 'Attempting cross-deck injection',
            'self_rating': 'MASTERED',
            'time_spent': 10,
        })
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(PracticeAttempt.objects.filter(session=session).count(), 0)

    def test_cannot_access_or_submit_other_users_practice_session(self):
        """Another student cannot open or submit answers to someone else's practice session."""
        session = PracticeSession.objects.create(
            user=self.owner,
            deck=self.public_deck,
            total_questions=1,
            status='IN_PROGRESS',
        )
        self.client.force_login(self.other_student)
        self.assertEqual(self.client.get(reverse('practice_session', args=[session.id])).status_code, 404)
        self.assertEqual(
            self.client.post(reverse('practice_submit_answer', args=[session.id]), {
                'question_id': self.q_public_1.id,
                'user_answer': 'Tamper',
                'self_rating': 'MASTERED',
                'time_spent': 5,
            }).status_code,
            404,
        )

    def test_cannot_toggle_or_delete_other_users_reminder(self):
        """Another student cannot toggle or delete another user's PracticeReminder by ID."""
        reminder = PracticeReminder.objects.create(
            user=self.owner,
            title='Owner Study Slot',
            reminder_time=time(20, 0),
            days_of_week='Daily',
            is_active=True,
        )
        self.client.force_login(self.other_student)
        toggle_resp = self.client.post(reverse('reminders'), {
            'toggle_reminder': '1',
            'reminder_id': reminder.id,
        })
        self.assertEqual(toggle_resp.status_code, 404)

        delete_resp = self.client.post(reverse('reminders'), {
            'delete_reminder': '1',
            'reminder_id': reminder.id,
        })
        self.assertEqual(delete_resp.status_code, 404)
        reminder.refresh_from_db()
        self.assertTrue(reminder.is_active)

    def test_role_check_enforced_in_core_views(self):
        """Users without an authorized role are rejected by @role_required on core views."""
        bad_role_user = User.objects.create_user(
            username='guest_invalid_role',
            email='guest@reciteready.test',
            password='HardenedPassword123!',
            role='GUEST',
        )
        self.client.force_login(bad_role_user)
        resp = self.client.get(reverse('deck_list'))
        self.assertEqual(resp.status_code, 403)

    # =========================================================================
    # 3. POST-ONLY MUTATIONS, INVALID IDS & ERROR HANDLING TESTS
    # =========================================================================

    def test_state_changing_actions_require_post_never_get(self):
        """GET on clone, submit answer, and logout is rejected with 405 Method Not Allowed."""
        self.client.force_login(self.other_student)
        clone_get = self.client.get(reverse('deck_clone', args=[self.public_deck.id]))
        self.assertEqual(clone_get.status_code, 405)
        self.assertEqual(Deck.objects.filter(owner=self.other_student).count(), 0)

        session = PracticeSession.objects.create(
            user=self.other_student,
            deck=self.public_deck,
            total_questions=1,
            status='IN_PROGRESS',
        )
        submit_get = self.client.get(reverse('practice_submit_answer', args=[session.id]))
        self.assertEqual(submit_get.status_code, 405)

        logout_get = self.client.get(reverse('logout'))
        self.assertEqual(logout_get.status_code, 405)

        # Delete GET renders confirmation without deleting
        self.client.force_login(self.owner)
        del_get = self.client.get(reverse('deck_delete', args=[self.private_deck.id]))
        self.assertEqual(del_get.status_code, 200)
        self.assertTrue(Deck.objects.filter(id=self.private_deck.id).exists())

    def test_invalid_ids_and_malformed_post_do_not_crash(self):
        """Non-existent IDs return 404; malformed POST parameters never raise HTTP 500."""
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse('deck_detail', args=[999999])).status_code, 404)
        self.assertEqual(self.client.get(reverse('question_edit', args=[999999])).status_code, 404)
        self.assertEqual(self.client.get(reverse('practice_results', args=[999999])).status_code, 404)

        session = PracticeSession.objects.create(
            user=self.owner,
            deck=self.public_deck,
            total_questions=2,
            status='IN_PROGRESS',
        )
        # Non-numeric question_id
        resp_bad_qid = self.client.post(reverse('practice_submit_answer', args=[session.id]), {
            'question_id': 'not-a-number',
            'self_rating': 'MASTERED',
            'time_spent': 'abc',
        })
        self.assertEqual(resp_bad_qid.status_code, 302)

        # Invalid self_rating
        resp_bad_rating = self.client.post(reverse('practice_submit_answer', args=[session.id]), {
            'question_id': self.q_public_1.id,
            'self_rating': 'HACKED_VALUE',
            'time_spent': '-50',
        })
        self.assertEqual(resp_bad_rating.status_code, 302)
        self.assertEqual(PracticeAttempt.objects.filter(session=session).count(), 0)

        # Non-numeric reminder_id
        resp_bad_rem = self.client.post(reverse('reminders'), {
            'delete_reminder': '1',
            'reminder_id': 'abc',
        })
        self.assertRedirects(resp_bad_rem, reverse('reminders'))

    @override_settings(DEBUG=False, ALLOWED_HOSTS=['testserver', 'localhost', '127.0.0.1'])
    def test_custom_404_error_page_when_debug_false(self):
        """Unknown URLs render custom 404.html instead of Django's debug traceback page."""
        self.client.force_login(self.owner)
        resp = self.client.get('/this-route-does-not-exist-pd3/')
        self.assertEqual(resp.status_code, 404)
        self.assertContains(resp, 'Page Not Found', status_code=404)
        self.assertNotContains(resp, 'Using the URLconf defined in', status_code=404)

    # =========================================================================
    # 4. DATA INTEGRITY, TRANSACTIONS, QUERY OPTIMIZATION & ISS-02 TESTS
    # =========================================================================

    def test_atomic_deck_cloning_and_repeated_clone_unique_title(self):
        """Cloning a public deck twice via POST succeeds atomically with unique titles."""
        self.client.force_login(self.other_student)
        r1 = self.client.post(reverse('deck_clone', args=[self.public_deck.id]))
        r2 = self.client.post(reverse('deck_clone', args=[self.public_deck.id]))
        self.assertEqual(r1.status_code, 302)
        self.assertEqual(r2.status_code, 302)

        clones = Deck.objects.filter(owner=self.other_student).order_by('id')
        self.assertEqual(clones.count(), 2)
        self.assertNotEqual(clones[0].title, clones[1].title)
        self.assertEqual(clones[0].question_count, 2)
        self.assertEqual(clones[1].question_count, 2)

    def test_duplicate_attempt_submission_prevented(self):
        """Submitting the same question twice in one session records only one PracticeAttempt."""
        self.client.force_login(self.owner)
        session = PracticeSession.objects.create(
            user=self.owner,
            deck=self.public_deck,
            total_questions=2,
            status='IN_PROGRESS',
        )
        payload = {
            'question_id': self.q_public_1.id,
            'user_answer': 'Atomic values.',
            'self_rating': 'MASTERED',
            'time_spent': 15,
        }
        self.client.post(reverse('practice_submit_answer', args=[session.id]), payload)
        self.client.post(reverse('practice_submit_answer', args=[session.id]), payload)
        self.assertEqual(PracticeAttempt.objects.filter(session=session, question=self.q_public_1).count(), 1)

    def test_deleting_question_preserves_attempt_history_via_set_null(self):
        """Deleting a practiced Question preserves the PracticeAttempt snapshot and session score."""
        self.client.force_login(self.owner)
        session = PracticeSession.objects.create(
            user=self.owner,
            deck=self.public_deck,
            status='COMPLETED',
            total_questions=1,
            completed_questions=1,
            mastered_count=1,
            score_percentage=100.0,
            completed_at=timezone.now(),
        )
        attempt = PracticeAttempt.objects.create(
            session=session,
            question=self.q_public_1,
            user_answer='Atomic values in every column.',
            self_rating='MASTERED',
            time_spent_seconds=18,
        )
        # Delete the underlying question
        self.q_public_1.delete()

        attempt.refresh_from_db()
        self.assertIsNone(attempt.question)
        self.assertEqual(attempt.question_prompt_snapshot, 'What is First Normal Form (1NF)?')

        # Results and analytics still render cleanly with 200 OK
        res_resp = self.client.get(reverse('practice_results', args=[session.id]))
        self.assertEqual(res_resp.status_code, 200)
        self.assertContains(res_resp, 'What is First Normal Form (1NF)?')

        analytics_resp = self.client.get(reverse('analytics_dashboard'))
        self.assertEqual(analytics_resp.status_code, 200)

    def test_deck_list_query_optimization_prevents_n_plus_one(self):
        """Query count on deck_list remains constant as deck count grows (select/prefetch_related)."""
        self.client.force_login(self.owner)
        with CaptureQueriesContext(connection) as baseline_queries:
            resp1 = self.client.get(reverse('deck_list'))
        self.assertEqual(resp1.status_code, 200)

        # Add 6 more decks with questions
        for i in range(6):
            d = Deck.objects.create(owner=self.owner, title=f'Extra Deck {i}', is_public=True)
            Question.objects.create(
                deck=d,
                prompt=f'Prompt number {i} for query check?',
                expected_answer='Expected answer text.',
                difficulty='MEDIUM',
            )

        with CaptureQueriesContext(connection) as scaled_queries:
            resp2 = self.client.get(reverse('deck_list'))
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(len(baseline_queries), len(scaled_queries))

    @override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
    def test_send_due_reminders_command_dispatches_email_and_in_app_without_duplicates(self):
        """PD2 ISS-02 fix: send_due_reminders sends email + in-app alert and avoids same-day duplicates."""
        now_local = timezone.localtime(timezone.now())
        PracticeReminder.objects.create(
            user=self.owner,
            title='Scheduled Oral Drill',
            reminder_time=now_local.time().replace(second=0, microsecond=0),
            days_of_week='Daily',
            is_active=True,
        )

        call_command('send_due_reminders', window=60)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('Scheduled Oral Drill', mail.outbox[0].subject)
        self.assertEqual(mail.outbox[0].to, [self.owner.email])
        self.assertEqual(
            Notification.objects.filter(user=self.owner, title='Reminder: Scheduled Oral Drill').count(),
            1,
        )

        # Running again same day skips duplicate send
        call_command('send_due_reminders', window=60)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(
            Notification.objects.filter(user=self.owner, title='Reminder: Scheduled Oral Drill').count(),
            1,
        )
