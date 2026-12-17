from flask import Blueprint, g, make_response, redirect, render_template, request, url_for

from Controller.auth_session import (
    check_csrf,
    current_identity,
    current_user,
    end_session,
    landing_url,
    start_session,
)
from Logic.account_management import register_account
from Logic.account_recovery import (
    INVALID_TOKEN,
    RESET_RESPONSE,
    complete_email_verification,
    complete_password_reset,
    deliver_issued_token,
    request_password_reset,
    resend_verification_email,
    validate_password_reset_token,
)
from Logic.authentication import (
    MAX_PASSWORD_LENGTH,
    MIN_PASSWORD_LENGTH,
    authenticate_user,
)
from Logic.logic_utils import AccountAccessDenied, AuthenticationError, LogicError, ValidationError
from Logic.organization_settings import get_public_support_contact
from Model.user_profile_model import GENDER_OPTIONS

auth_bp = Blueprint("auth", __name__)

# Account types a visitor can choose. Admin is never offered, and
# register_account refuses it on the server as well.
ACCOUNT_TYPES = (
    ("Attendee", "Attendee", "Come to events. Active right away."),
    ("Donor", "Donor", "Support ACM with donations. Active right away."),
    ("Volunteer", "Volunteer", "Help run events. An administrator approves volunteer accounts."),
)

PASSWORD_RULES = {"min": MIN_PASSWORD_LENGTH, "max": MAX_PASSWORD_LENGTH}


def clean(value):
    """Blank form fields become None so optional fields stay empty."""
    value = (value or "").strip()
    return value or None


def finish_identity():
    """Forget this request's cached identity so the next check reads fresh data."""
    g.pop("auth_identity", None)
    g.pop("auth_user", None)
    return current_identity()


# ============================================================
# LOGIN AND LOGOUT
# ============================================================

def login_page(error=None, identifier="", status=200):
    return render_template(
        "Login.html",
        error=error,
        identifier=identifier,
        message=request.args.get("message"),
    ), status


def account_access_denied_page(account_status):
    support = get_public_support_contact()
    response = make_response(render_template(
        "account_access_denied.html",
        account_status=account_status,
        support=support,
    ), 403)
    response.headers["Cache-Control"] = "no-store"
    return response


# Login page. Users who are already signed in skip straight to their page.
@auth_bp.get("/")
def login_form():
    identity = current_identity()
    if identity is not None:
        return redirect(landing_url(identity))
    if g.get("account_access_denied"):
        return account_access_denied_page(g.account_access_denied)
    return login_page()


@auth_bp.post("/login")
def login():
    check_csrf()

    identifier = request.form.get("identifier", "").strip()
    password = request.form.get("password", "")

    if not identifier or not password:
        return login_page(
            "Please enter your username or email and your password.",
            identifier,
            400,
        )

    try:
        result = authenticate_user(identifier, password)
    except AccountAccessDenied as err:
        end_session()
        return account_access_denied_page(err.account_status)
    except AuthenticationError as err:
        # Unknown accounts, wrong passwords and rejected accounts stay generic.
        return login_page(str(err), identifier, 401)

    start_session(result)
    return redirect(landing_url(result))


# POST only, so a link or image on another site cannot sign someone out.
@auth_bp.post("/logout")
def logout():
    check_csrf()
    end_session()
    return redirect(url_for("auth.login_form", message="You have been signed out."))


# ============================================================
# REGISTRATION
# ============================================================

def register_page(error=None, form=None, status=200):
    return render_template(
        "register.html",
        error=error,
        form=form or {},
        accountTypes=ACCOUNT_TYPES,
        genders=GENDER_OPTIONS,
        passwordRules=PASSWORD_RULES,
    ), status


@auth_bp.get("/register")
def register_form():
    identity = current_identity()
    if identity is not None:
        return redirect(landing_url(identity))
    return register_page(form={"account_type": "Attendee"})


@auth_bp.post("/register")
def register():
    check_csrf()
    form = request.form
    username = form.get("username", "").strip()
    password = form.get("password", "")
    account_type = form.get("account_type", "")

    if password != form.get("confirm_password", ""):
        return register_page("The two passwords do not match.", form, 400)

    try:
        result = register_account(
            username=username,
            email=form.get("email", "").strip(),
            password=password,
            requested_role=account_type,
            first_name=form.get("first_name", ""),
            last_name=form.get("last_name", ""),
            phone=clean(form.get("phone")),
            date_of_birth=clean(form.get("date_of_birth")),
            gender=clean(form.get("gender")),
            volunteer_interest=form.get("volunteer_interest") == "yes",
            application_notes=clean(form.get("application_notes")) if account_type == "Volunteer" else None,
        )
    except LogicError as err:
        # Validation problems (password rules, taken username/email, ...)
        return register_page(str(err), form, 400)

    # Send the verification email only after the account is saved.
    deliver_issued_token(result.verification_token, url_for("auth.verify_email"))

    # Sign the new user in so the next page can show their status.
    try:
        start_session(authenticate_user(username, password))
    except AuthenticationError:
        return redirect(url_for("auth.login_form", message="Account created. Please log in."))

    return redirect(url_for("auth.account_status", created="1"))


# ============================================================
# EMAIL VERIFICATION
# ============================================================

# Signed-in accounts that do not have full access yet: unverified email
# and/or a volunteer application waiting for approval.
@auth_bp.get("/account/status")
def account_status():
    identity = current_identity()
    if identity is None:
        if g.get("account_access_denied"):
            return account_access_denied_page(g.account_access_denied)
        return redirect(url_for("auth.login_form"))
    if identity.has_full_access:
        return redirect(landing_url(identity))
    return render_template(
        "email_verification.html",
        mode="status",
        user=current_user(),
        created=request.args.get("created") == "1",
        message=request.args.get("message"),
    )


@auth_bp.post("/account/resend-verification")
def resend_verification():
    check_csrf()
    identity = current_identity()
    if identity is None:
        return redirect(url_for("auth.login_form"))
    try:
        resend_verification_email(
            identity.user_id, identity.session_version, url_for("auth.verify_email")
        )
    except AuthenticationError:
        end_session()
        return redirect(url_for("auth.login_form", message="Please log in again."))
    return redirect(url_for(
        "auth.account_status",
        message="A new verification link is on its way. Earlier links no longer work.",
    ))


# The link in the verification email. Works whether or not the person is
# signed in on this browser.
@auth_bp.get("/verify-email")
def verify_email():
    token = request.args.get("token", "")
    try:
        complete_email_verification(token)
        verified = True
    except LogicError:
        verified = False

    identity = finish_identity()
    if identity is None:
        next_url, next_label = url_for("auth.login_form"), "Log in"
    elif identity.has_full_access:
        next_url, next_label = landing_url(identity), "Go to the dashboard"
    else:
        next_url, next_label = url_for("auth.account_status"), "See your account status"

    return render_template(
        "email_verification.html",
        mode="verified" if verified else "invalid",
        user=current_user(),
        nextUrl=next_url,
        nextLabel=next_label,
    ), 200 if verified else 400


# ============================================================
# FORGOT AND RESET PASSWORD
# ============================================================

@auth_bp.get("/forgot-password")
def forgot_password_form():
    return render_template("forgot_password.html", sent=False)


@auth_bp.post("/forgot-password")
def forgot_password():
    check_csrf()
    # Always the same reply, so the page never reveals which emails have accounts.
    request_password_reset(
        request.form.get("email", "").strip(), url_for("auth.reset_password_form")
    )
    return render_template("forgot_password.html", sent=True, message=RESET_RESPONSE)


def reset_page(token, valid, error=None, status=200):
    return render_template(
        "reset_password.html",
        token=token,
        valid=valid,
        error=error,
        passwordRules=PASSWORD_RULES,
    ), status


# The link in the reset email. Only checks the link; nothing changes until
# the form is submitted.
@auth_bp.get("/reset-password")
def reset_password_form():
    token = request.args.get("token", "")
    valid = validate_password_reset_token(token)
    return reset_page(token, valid, status=200 if valid else 400)


@auth_bp.post("/reset-password")
def reset_password():
    check_csrf()
    token = request.form.get("token", "")
    password = request.form.get("password", "")

    if password != request.form.get("confirm_password", ""):
        return reset_page(token, True, "The two passwords do not match.", 400)

    try:
        complete_password_reset(token, password)
    except ValidationError as err:
        if str(err) == INVALID_TOKEN:
            return reset_page(token, False, status=400)
        return reset_page(token, True, str(err), 400)
    except LogicError:
        return reset_page(token, True, "Your password could not be changed. Please try again.", 400)

    # Changing the password signs the account out everywhere, this browser included.
    end_session()
    return redirect(url_for(
        "auth.login_form",
        message="Your password has been changed. Please log in with the new password.",
    ))
