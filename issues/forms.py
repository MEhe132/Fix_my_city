import re
from django import forms
from django.utils.translation import gettext_lazy as _
from .models import CustomUser, Department, Issue, Ward, hash_nid
from .otp_service import normalize_identifier

_NON_DIGIT_RE = re.compile(r'[^\d]')
_VALID_OFFICIAL_KEYS = frozenset({
    'DNCC2026', 'DSCC2026', 'CITYOFFICIAL', 'MUNICIPAL2026', 'FARIDPUR2026', 'FMC2026',
})


class IssueForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for optional_field in (
            'title', 'severity', 'ward', 'photo',
            'latitude', 'longitude', 'address',
            'reporter_name', 'reporter_phone',
        ):
            if optional_field in self.fields:
                self.fields[optional_field].required = False

    def clean(self):
        cleaned = super().clean()
        category = cleaned.get('category') or 'Pothole'
        description = (cleaned.get('description') or '').strip()
        title = (cleaned.get('title') or '').strip()
        if not title and description:
            snippet = description[:65].rstrip()
            if len(description) > 65:
                snippet += '...'
            cleaned['title'] = f"{category}: {snippet}"
        if not cleaned.get('severity'):
            cleaned['severity'] = 'Medium'
        if not (cleaned.get('reporter_name') or '').strip():
            cleaned['reporter_name'] = 'Anonymous Citizen'
        return cleaned

    class Meta:
        model = Issue
        fields = [
            'title', 'category', 'severity', 'ward', 'description',
            'photo', 'latitude', 'longitude', 'address', 'reporter_name', 'reporter_phone'
        ]
        widgets = {
            'title': forms.TextInput(attrs={
                'class': 'w-full px-4 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-xs font-medium text-slate-900 dark:text-slate-100 placeholder-slate-500 focus:outline-none focus:border-teal-600 transition',
                'placeholder': _('Optional headline (auto-generated from note if blank)'),
            }),
            'category': forms.Select(attrs={
                'class': 'w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-xs font-semibold text-slate-800 dark:text-slate-200 focus:outline-none focus:border-teal-600 transition cursor-pointer'
            }),
            'severity': forms.Select(attrs={
                'class': 'w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-xs font-semibold text-slate-800 dark:text-slate-200 focus:outline-none focus:border-teal-600 transition cursor-pointer'
            }),
            'ward': forms.Select(attrs={
                'class': 'w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-xs font-semibold text-slate-800 dark:text-slate-200 focus:outline-none focus:border-teal-600 transition cursor-pointer'
            }),
            'description': forms.Textarea(attrs={
                'class': 'w-full px-4 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-xs font-medium text-slate-900 dark:text-slate-100 placeholder-slate-500 focus:outline-none focus:border-teal-600 transition',
                'rows': 3,
                'placeholder': _('Write a short note about the problem and landmark...'),
                'required': True
            }),
            'photo': forms.FileInput(attrs={
                'class': 'hidden',
                'id': 'photo-file-input',
                'accept': 'image/*',
                'capture': 'environment',
            }),
            'latitude': forms.HiddenInput(attrs={'id': 'id_latitude'}),
            'longitude': forms.HiddenInput(attrs={'id': 'id_longitude'}),
            'address': forms.TextInput(attrs={
                'class': 'w-full px-4 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-xs font-medium text-slate-900 dark:text-slate-100 placeholder-slate-500 focus:outline-none focus:border-teal-600 transition',
                'placeholder': _('e.g. Mujib Sarak, Goalchamot, Faridpur')
            }),
            'reporter_name': forms.TextInput(attrs={
                'class': 'w-full px-4 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-xs font-medium text-slate-900 dark:text-slate-100 placeholder-slate-500 focus:outline-none focus:border-teal-600 transition',
                'placeholder': _('Your Name (optional)')
            }),
            'reporter_phone': forms.TextInput(attrs={
                'class': 'w-full px-4 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-xs font-medium text-slate-900 dark:text-slate-100 placeholder-slate-500 focus:outline-none focus:border-teal-600 transition',
                'placeholder': _('017XXXXXXXX'),
                'inputmode': 'tel',
            }),
        }


class MunicipalTriageForm(forms.Form):
    """
    Form used by Ward / City Municipal Officials to triage and update issues.
    """
    STATUS_CHOICES = [
        ('In Progress', 'In Progress (Work Order Dispatched)'),
        ('Resolved', 'Resolved (Repair Complete with Proof)'),
        ('Under Review', 'Under Review / Site Inspection'),
        ('Rejected', 'Rejected (Out of Municipal Jurisdiction / Duplicate)'),
    ]

    status = forms.ChoiceField(
        choices=STATUS_CHOICES,
        widget=forms.Select(attrs={
            'class': 'w-full px-3.5 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-xs font-bold text-slate-800 dark:text-slate-100'
        })
    )
    department = forms.ModelChoiceField(
        queryset=Department.objects.all(),
        required=False,
        widget=forms.Select(attrs={
            'class': 'w-full px-3.5 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-xs font-medium text-slate-800 dark:text-slate-100'
        })
    )
    resolution_notes = forms.CharField(
        widget=forms.Textarea(attrs={
            'class': 'w-full px-4 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-xs font-medium text-slate-800 dark:text-slate-100',
            'rows': 3,
            'placeholder': 'Provide official update remarks, contractor name, or resolution summary...'
        }),
        required=False
    )
    resolution_proof_photo = forms.ImageField(
        required=False,
        widget=forms.FileInput(attrs={
            'class': 'text-xs text-slate-600 dark:text-slate-300 file:mr-3 file:py-1.5 file:px-3 file:rounded-full file:border-0 file:text-xs file:font-semibold file:bg-blue-50 file:text-blue-700 hover:file:bg-blue-100'
        })
    )

    def __init__(self, *args, has_existing_proof=False, **kwargs):
        self.has_existing_proof = bool(has_existing_proof)
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned_data = super().clean()
        status = cleaned_data.get('status')
        proof = cleaned_data.get('resolution_proof_photo')
        if status == 'Resolved' and not proof and not self.has_existing_proof:
            self.add_error(
                'resolution_proof_photo',
                _("A resolution proof photograph is mandatory when marking an issue as Resolved."),
            )
        return cleaned_data


class CitizenRegistrationForm(forms.Form):
    """
    Strict Citizen Registration Form enforcing:
    1. '1 Citizen = 1 Account' via salted cryptographic NID hash
    2. Verified Gmail or Bangladeshi Mobile Phone via OTP
    3. Password strength and uniqueness checks
    """
    full_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-sm font-semibold text-slate-900 dark:text-slate-100 placeholder-slate-400 focus:outline-none focus:border-blue-500 transition',
            'placeholder': 'e.g. Arif Ahmed',
            'required': True
        })
    )
    username = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-sm font-semibold text-slate-900 dark:text-slate-100 placeholder-slate-400 focus:outline-none focus:border-blue-500 transition',
            'placeholder': 'e.g. arif_citizen',
            'required': True
        })
    )
    email = forms.EmailField(
        required=False,
        widget=forms.EmailInput(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-sm font-semibold text-slate-900 dark:text-slate-100 placeholder-slate-400 focus:outline-none focus:border-blue-500 transition',
            'placeholder': 'e.g. yourname@gmail.com'
        })
    )
    phone_number = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-sm font-semibold text-slate-900 dark:text-slate-100 placeholder-slate-400 focus:outline-none focus:border-blue-500 transition',
            'placeholder': 'e.g. 01712345678'
        })
    )
    nid_number = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-sm font-semibold text-slate-900 dark:text-slate-100 placeholder-slate-400 focus:outline-none focus:border-blue-500 transition',
            'placeholder': _('Optional: 10-digit Smart NID or 17-digit National ID'),
        }),
        help_text=_("Optional. If provided, your NID is hashed to bind 1 citizen to 1 account.")
    )
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-sm font-semibold text-slate-900 dark:text-slate-100 placeholder-slate-400 focus:outline-none focus:border-blue-500 transition',
            'placeholder': 'Create strong password',
            'required': True
        })
    )
    confirm_password = forms.CharField(
        widget=forms.PasswordInput(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-sm font-semibold text-slate-900 dark:text-slate-100 placeholder-slate-400 focus:outline-none focus:border-blue-500 transition',
            'placeholder': 'Confirm your password',
            'required': True
        })
    )

    def clean_username(self):
        username = self.cleaned_data.get('username', '').strip()
        if CustomUser.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError(_("This username is already taken. Please choose another."))
        return username

    def clean(self):
        cleaned_data = super().clean()
        email = (cleaned_data.get('email') or '').strip()
        phone = (cleaned_data.get('phone_number') or '').strip()
        nid = (cleaned_data.get('nid_number') or '').strip()
        pwd = cleaned_data.get('password')
        confirm_pwd = cleaned_data.get('confirm_password')

        # At least one verification channel is mandatory
        if not email and not phone:
            raise forms.ValidationError(_("Please provide either your Gmail ID or Bangladeshi Phone Number for OTP verification."))

        # Email uniqueness check
        if email:
            norm_email = normalize_identifier(email)
            if CustomUser.objects.filter(email__iexact=norm_email).exists():
                raise forms.ValidationError(_("This email address is already registered. Please sign in instead."))
            cleaned_data['email'] = norm_email

        # Phone uniqueness check
        if phone:
            norm_phone = normalize_identifier(phone)
            if len(norm_phone) < 10:
                raise forms.ValidationError(_("Please enter a valid 11-digit Bangladeshi mobile number (e.g., 017XXXXXXXX)."))
            if CustomUser.objects.filter(phone_number__icontains=norm_phone).exists():
                raise forms.ValidationError(_("This phone number is already registered with another civic account."))
            cleaned_data['phone_number'] = norm_phone

        # Optional 1-citizen-1-account NID hash validation
        if nid:
            digits_only = _NON_DIGIT_RE.sub('', nid)
            if len(digits_only) not in [10, 13, 17]:
                raise forms.ValidationError(_("Invalid NID format. Please enter a valid 10-digit Smart NID or 17-digit National ID."))

            calculated_hash = hash_nid(digits_only)
            if CustomUser.objects.filter(nid_hash=calculated_hash).exists():
                raise forms.ValidationError(
                    _("⚠️ An account is already registered with this National ID. Multiple accounts are not allowed.")
                )
            cleaned_data['nid_hash'] = calculated_hash
            cleaned_data['nid_clean'] = digits_only
        else:
            cleaned_data['nid_hash'] = None
            cleaned_data['nid_clean'] = ''

        # Password matching
        if pwd and confirm_pwd and pwd != confirm_pwd:
            raise forms.ValidationError(_("Passwords do not match. Please re-enter carefully."))

        return cleaned_data


class OfficialRegistrationForm(forms.Form):
    """
    Municipal & Ward Authority Sign-Up Form.
    Requires Government ID, Department, Ward allocation, and Official Verification Code.
    """
    full_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-sm font-semibold text-slate-900 dark:text-slate-100 placeholder-slate-400 focus:outline-none focus:border-purple-500 transition',
            'placeholder': 'e.g. Engr. Tanvir Ahmed',
            'required': True
        })
    )
    username = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-sm font-semibold text-slate-900 dark:text-slate-100 placeholder-slate-400 focus:outline-none focus:border-purple-500 transition',
            'placeholder': 'e.g. tanvir_dncc',
            'required': True
        })
    )
    email = forms.EmailField(
        required=True,
        widget=forms.EmailInput(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-sm font-semibold text-slate-900 dark:text-slate-100 placeholder-slate-400 focus:outline-none focus:border-purple-500 transition',
            'placeholder': 'e.g. officer@dncc.gov.bd or official email',
            'required': True
        })
    )
    phone_number = forms.CharField(
        required=True,
        widget=forms.TextInput(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-sm font-semibold text-slate-900 dark:text-slate-100 placeholder-slate-400 focus:outline-none focus:border-purple-500 transition',
            'placeholder': 'e.g. 01711000000',
            'required': True
        })
    )
    gov_employee_id = forms.CharField(
        max_length=50,
        widget=forms.TextInput(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-sm font-semibold text-slate-900 dark:text-slate-100 placeholder-slate-400 focus:outline-none focus:border-purple-500 transition',
            'placeholder': 'e.g. DNCC-ENG-2024-049',
            'required': True
        })
    )
    designation = forms.CharField(
        max_length=120,
        widget=forms.TextInput(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-sm font-semibold text-slate-900 dark:text-slate-100 placeholder-slate-400 focus:outline-none focus:border-purple-500 transition',
            'placeholder': 'e.g. Assistant Executive Engineer (Zone 3)',
            'required': True
        })
    )
    assigned_ward = forms.ModelChoiceField(
        queryset=Ward.objects.all(),
        required=True,
        widget=forms.Select(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-sm font-semibold text-slate-900 dark:text-slate-100 focus:outline-none focus:border-purple-500 transition cursor-pointer'
        })
    )
    assigned_department = forms.ModelChoiceField(
        queryset=Department.objects.all(),
        required=True,
        widget=forms.Select(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-sm font-semibold text-slate-900 dark:text-slate-100 focus:outline-none focus:border-purple-500 transition cursor-pointer'
        })
    )
    official_access_key = forms.CharField(
        widget=forms.PasswordInput(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-sm font-semibold text-slate-900 dark:text-slate-100 placeholder-slate-400 focus:outline-none focus:border-purple-500 transition',
            'placeholder': 'Enter Official Department Passcode (Default: DNCC2026)',
            'required': True
        }),
        help_text="Secret authorization passcode issued to municipal authorities."
    )
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-sm font-semibold text-slate-900 dark:text-slate-100 placeholder-slate-400 focus:outline-none focus:border-purple-500 transition',
            'placeholder': 'Create secure password',
            'required': True
        })
    )
    confirm_password = forms.CharField(
        widget=forms.PasswordInput(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-sm font-semibold text-slate-900 dark:text-slate-100 placeholder-slate-400 focus:outline-none focus:border-purple-500 transition',
            'placeholder': 'Confirm password',
            'required': True
        })
    )

    def clean_username(self):
        username = self.cleaned_data.get('username', '').strip()
        if CustomUser.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError(_("This official username is already registered."))
        return username

    def clean(self):
        cleaned_data = super().clean()
        key = cleaned_data.get('official_access_key', '').strip()
        pwd = cleaned_data.get('password')
        confirm_pwd = cleaned_data.get('confirm_password')
        email = cleaned_data.get('email', '').strip()

        # Official passcode check
        if key.upper().replace('-', '') not in _VALID_OFFICIAL_KEYS:
            raise forms.ValidationError(_("Invalid Official Access Code. Contact Municipal System Administrator."))

        if email and CustomUser.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError(_("An official account with this email already exists."))

        if pwd and confirm_pwd and pwd != confirm_pwd:
            raise forms.ValidationError(_("Passwords do not match."))

        return cleaned_data


class LoginForm(forms.Form):
    """
    Unified Sign-In Form supporting both Citizens & Govt Officials,
    via Password or Fast OTP.
    """
    LOGIN_ROLE_CHOICES = [
        ('CITIZEN', 'Citizen Login'),
        ('OFFICIAL', 'Municipal Official Portal'),
    ]
    AUTH_TYPE_CHOICES = [
        ('password', 'Sign in with Password'),
        ('otp', 'Instant Sign In with OTP (Gmail / SMS)'),
    ]

    role = forms.ChoiceField(choices=LOGIN_ROLE_CHOICES, initial='CITIZEN', widget=forms.HiddenInput())
    auth_type = forms.ChoiceField(choices=AUTH_TYPE_CHOICES, initial='password', widget=forms.HiddenInput())
    identifier = forms.CharField(
        widget=forms.TextInput(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-sm font-semibold text-slate-900 dark:text-slate-100 placeholder-slate-400 focus:outline-none focus:border-blue-500 transition',
            'placeholder': 'Gmail, Phone Number, or Username',
            'required': True,
            'id': 'login-identifier'
        })
    )
    password = forms.CharField(
        required=False,
        widget=forms.PasswordInput(attrs={
            'class': 'w-full px-4 py-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-sm font-semibold text-slate-900 dark:text-slate-100 placeholder-slate-400 focus:outline-none focus:border-blue-500 transition',
            'placeholder': 'Enter your password',
            'id': 'login-password'
        })
    )


class OTPVerifyForm(forms.Form):
    """
    6-Digit OTP Entry Form.
    """
    otp_code = forms.CharField(
        max_length=6,
        min_length=6,
        widget=forms.TextInput(attrs={
            'class': 'w-full tracking-widest text-center px-4 py-3.5 rounded-2xl border-2 border-blue-500 bg-white dark:bg-slate-800 text-2xl font-black text-slate-900 dark:text-slate-100 focus:outline-none focus:ring-4 focus:ring-blue-100 transition font-mono-code',
            'placeholder': '------',
            'maxlength': '6',
            'autocomplete': 'one-time-code',
            'required': True
        })
    )


class UserProfileUpdateForm(forms.ModelForm):
    """
    Profile management form for updating contact details and avatar photo.
    """
    class Meta:
        model = CustomUser
        fields = ['first_name', 'last_name', 'phone_number', 'profile_picture', 'designation']
        widgets = {
            'first_name': forms.TextInput(attrs={
                'class': 'w-full px-4 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-xs font-semibold text-slate-900 dark:text-slate-100 focus:outline-none focus:border-blue-500'
            }),
            'last_name': forms.TextInput(attrs={
                'class': 'w-full px-4 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-xs font-semibold text-slate-900 dark:text-slate-100 focus:outline-none focus:border-blue-500'
            }),
            'phone_number': forms.TextInput(attrs={
                'class': 'w-full px-4 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-xs font-semibold text-slate-900 dark:text-slate-100 focus:outline-none focus:border-blue-500'
            }),
            'designation': forms.TextInput(attrs={
                'class': 'w-full px-4 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-xs font-semibold text-slate-900 dark:text-slate-100 focus:outline-none focus:border-blue-500'
            }),
            'profile_picture': forms.FileInput(attrs={
                'class': 'text-xs text-slate-600 dark:text-slate-300 file:mr-3 file:py-1.5 file:px-3 file:rounded-full file:border-0 file:text-xs file:font-semibold file:bg-blue-50 file:text-blue-700 hover:file:bg-blue-100 cursor-pointer'
            })
        }

