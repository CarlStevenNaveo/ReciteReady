import re
from django import forms
from .models import Deck, Question, PracticeReminder


SHARE_CODE_PATTERN = re.compile(r'^RR-[A-Z0-9]{6}$')

VALID_DAY_LABELS = {
    'mon': 'Mon', 'monday': 'Mon',
    'tue': 'Tue', 'tues': 'Tue', 'tuesday': 'Tue',
    'wed': 'Wed', 'wednesday': 'Wed',
    'thu': 'Thu', 'thur': 'Thu', 'thurs': 'Thu', 'thursday': 'Thu',
    'fri': 'Fri', 'friday': 'Fri',
    'sat': 'Sat', 'saturday': 'Sat',
    'sun': 'Sun', 'sunday': 'Sun',
}
VALID_PRESETS = {
    'daily': 'Daily',
    'every day': 'Daily',
    'everyday': 'Daily',
    'weekdays': 'Weekdays',
    'weekends': 'Weekends',
}


class DeckForm(forms.ModelForm):
    class Meta:
        model = Deck
        fields = ['title', 'subject', 'description', 'is_public']
        widgets = {
            'title': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g. Information Management 2 - Normalization & SQL'
            }),
            'subject': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g. Database Systems / Software Engineering'
            }),
            'description': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Brief description of what recitation questions are covered in this deck...'
            }),
            'is_public': forms.CheckboxInput(attrs={
                'class': 'form-check-input'
            }),
        }

    def __init__(self, *args, **kwargs):
        self.owner = kwargs.pop('owner', None)
        super().__init__(*args, **kwargs)

    def clean_title(self):
        title = self.cleaned_data.get('title', '').strip()
        if len(title) < 3:
            raise forms.ValidationError("Deck title must be at least 3 characters long.")
        owner = self.owner or getattr(self.instance, 'owner', None)
        if owner is not None:
            qs = Deck.objects.filter(owner=owner, title__iexact=title)
            if self.instance and self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise forms.ValidationError("You already have a deck with this title.")
        return title

    def clean_subject(self):
        return self.cleaned_data.get('subject', '').strip()

    def clean_description(self):
        description = self.cleaned_data.get('description', '').strip()
        if len(description) > 2000:
            raise forms.ValidationError("Description cannot exceed 2,000 characters.")
        return description


class QuestionForm(forms.ModelForm):
    class Meta:
        model = Question
        fields = ['prompt', 'expected_answer', 'difficulty', 'tags']
        widgets = {
            'prompt': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 4,
                'placeholder': 'Enter the oral recitation prompt or question that the instructor might ask...'
            }),
            'expected_answer': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 4,
                'placeholder': 'Detail the expected answer, key formulas, bullet points, or grading criteria...'
            }),
            'difficulty': forms.Select(attrs={
                'class': 'form-select'
            }),
            'tags': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g. 1NF, 2NF, 3NF, BCNF, Relational Anomalies (comma separated)'
            }),
        }

    def __init__(self, *args, **kwargs):
        self.deck = kwargs.pop('deck', None)
        super().__init__(*args, **kwargs)

    def clean_prompt(self):
        prompt = self.cleaned_data.get('prompt', '').strip()
        if len(prompt) < 5:
            raise forms.ValidationError("Question prompt must be at least 5 characters long.")
        if len(prompt) > 2000:
            raise forms.ValidationError("Question prompt cannot exceed 2,000 characters.")
        deck = self.deck or getattr(self.instance, 'deck', None)
        if deck is not None:
            qs = Question.objects.filter(deck=deck, prompt__iexact=prompt)
            if self.instance and self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise forms.ValidationError("This exact question already exists in this deck.")
        return prompt

    def clean_expected_answer(self):
        answer = self.cleaned_data.get('expected_answer', '').strip()
        if len(answer) < 3:
            raise forms.ValidationError("Expected answer must be at least 3 characters long.")
        if len(answer) > 5000:
            raise forms.ValidationError("Expected answer cannot exceed 5,000 characters.")
        return answer

    def clean_tags(self):
        raw_tags = self.cleaned_data.get('tags', '').strip()
        if not raw_tags:
            return ''
        cleaned_tags = []
        seen = set()
        for tag in raw_tags.split(','):
            t = tag.strip()
            if not t:
                continue
            key = t.lower()
            if key not in seen:
                seen.add(key)
                cleaned_tags.append(t)
        if len(cleaned_tags) > 10:
            raise forms.ValidationError("Please enter at most 10 comma-separated topic tags.")
        joined = ', '.join(cleaned_tags)
        if len(joined) > 255:
            raise forms.ValidationError("Combined tags cannot exceed 255 characters.")
        return joined


class JoinDeckForm(forms.Form):
    share_code = forms.CharField(
        max_length=15,
        label="Deck Share Code",
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg text-uppercase font-monospace text-center',
            'placeholder': 'RR-XXXXXX'
        }),
        help_text="Ask your classmate or instructor for their 8-character deck share code."
    )

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop('user', None)
        super().__init__(*args, **kwargs)

    def clean_share_code(self):
        code = self.cleaned_data.get('share_code', '').strip().upper()
        if not SHARE_CODE_PATTERN.match(code):
            raise forms.ValidationError("Enter a valid share code in the format RR-XXXXXX.")
        deck = Deck.objects.select_related('owner').filter(share_code=code).first()
        if deck is None:
            raise forms.ValidationError("No accessible recitation deck found with this share code.")
        # Prevent leaking existence/metadata of another user's private deck
        if not deck.is_public and self.user is not None:
            if deck.owner != self.user and not getattr(self.user, 'is_staff', False):
                raise forms.ValidationError("No accessible recitation deck found with this share code.")
        self.matched_deck = deck
        return code


class PracticeSetupForm(forms.Form):
    DIFFICULTY_CHOICES = [
        ('ALL', 'All Difficulties (Mixed)'),
        ('EASY', 'Easy Only'),
        ('MEDIUM', 'Medium Only'),
        ('HARD', 'Hard Only'),
    ]

    TIMER_CHOICES = [
        (30, '30 Seconds (Fast Recall)'),
        (45, '45 Seconds (Standard Recitation)'),
        (60, '60 Seconds (Detailed Defense)'),
        (90, '90 Seconds (Deep Explanation)'),
        (120, '2 Minutes (Extended Response)'),
        (0, 'Untimed (Self-Paced Practice)'),
    ]

    difficulty = forms.ChoiceField(
        choices=DIFFICULTY_CHOICES,
        required=False,
        initial='ALL',
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    time_limit = forms.TypedChoiceField(
        choices=TIMER_CHOICES,
        coerce=int,
        initial=45,
        label="Time Limit per Question",
        widget=forms.Select(attrs={'class': 'form-select'}),
        error_messages={'invalid_choice': 'Select a valid timer option.'},
    )
    question_count = forms.IntegerField(
        min_value=1,
        max_value=50,
        initial=10,
        label="Number of Questions",
        widget=forms.NumberInput(attrs={'class': 'form-control', 'min': 1, 'max': 50}),
        error_messages={
            'min_value': 'Select at least 1 question for a practice session.',
            'max_value': 'A single practice session cannot exceed 50 questions.',
        },
    )
    randomize = forms.BooleanField(
        required=False,
        initial=True,
        label="Randomize Question Order",
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'})
    )

    def __init__(self, *args, **kwargs):
        self.deck = kwargs.pop('deck', None)
        super().__init__(*args, **kwargs)

    def clean_difficulty(self):
        return self.cleaned_data.get('difficulty') or 'ALL'

    def clean(self):
        cleaned_data = super().clean()
        if self.deck is not None and not self.errors:
            difficulty = cleaned_data.get('difficulty') or 'ALL'
            count = cleaned_data.get('question_count')
            qs = self.deck.questions.all()
            if difficulty != 'ALL':
                qs = qs.filter(difficulty=difficulty)
            matching_count = qs.count()
            if matching_count == 0:
                self.add_error(
                    'difficulty',
                    f'No questions found matching difficulty "{difficulty}" in this deck.'
                )
            elif count and count > matching_count:
                self.add_error(
                    'question_count',
                    f'Only {matching_count} matching question(s) are available in this deck.'
                )
        return cleaned_data


class PracticeReminderForm(forms.ModelForm):
    class Meta:
        model = PracticeReminder
        fields = ['title', 'reminder_time', 'days_of_week', 'is_active']
        widgets = {
            'title': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g. Evening Recitation Drill'
            }),
            'reminder_time': forms.TimeInput(attrs={
                'class': 'form-control',
                'type': 'time'
            }),
            'days_of_week': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g. Mon, Wed, Fri or Daily'
            }),
            'is_active': forms.CheckboxInput(attrs={
                'class': 'form-check-input'
            }),
        }

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop('user', None)
        super().__init__(*args, **kwargs)

    def clean_title(self):
        title = self.cleaned_data.get('title', '').strip()
        if len(title) < 3:
            raise forms.ValidationError("Reminder title must be at least 3 characters long.")
        return title

    def clean_days_of_week(self):
        raw = self.cleaned_data.get('days_of_week', '').strip()
        if not raw:
            raise forms.ValidationError("Specify active days (e.g., Daily, Weekdays, or Mon, Wed, Fri).")
        lowered = raw.lower()
        if lowered in VALID_PRESETS:
            return VALID_PRESETS[lowered]

        tokens = [t.strip().lower() for t in raw.split(',') if t.strip()]
        if not tokens:
            raise forms.ValidationError("Specify at least one valid day of the week.")

        normalized = []
        invalid = []
        for token in tokens:
            if token in VALID_DAY_LABELS:
                label = VALID_DAY_LABELS[token]
                if label not in normalized:
                    normalized.append(label)
            else:
                invalid.append(token)

        if invalid:
            raise forms.ValidationError(
                f"Invalid day(s): {', '.join(invalid)}. Use Daily, Weekdays, Weekends, or Mon–Sun."
            )
        return ', '.join(normalized)

    def clean(self):
        cleaned_data = super().clean()
        title = cleaned_data.get('title')
        reminder_time = cleaned_data.get('reminder_time')
        if self.user is not None and title and reminder_time:
            qs = PracticeReminder.objects.filter(
                user=self.user,
                title__iexact=title,
                reminder_time=reminder_time,
            )
            if self.instance and self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise forms.ValidationError(
                    "You already have an identical reminder scheduled for this time."
                )
        return cleaned_data
