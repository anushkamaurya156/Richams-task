import re

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.core.exceptions import ValidationError
from django.urls import reverse

from accounts import services
from accounts.models import ApprovedEmail

User = get_user_model()


@pytest.mark.django_db
def test_1_add_approved_email_lowercases_returns_code_and_stores_hash(staff_user):
    approved, plain_code = services.add_approved_email(
        "  New.Hire@Example.COM  ", added_by=staff_user
    )
    assert approved.email == "new.hire@example.com"
    assert approved.added_by == staff_user
    assert approved.is_registered is False
    assert re.fullmatch(
        r"[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{4}-[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{4}",
        plain_code,
    )
    assert plain_code not in approved.invite_code_hash
    assert services.normalize_code(plain_code) not in approved.invite_code_hash
    assert check_password(
        services.normalize_code(plain_code), approved.invite_code_hash
    )


@pytest.mark.django_db
def test_2_add_approved_email_rejects_duplicates_and_existing_users(
    staff_user, user
):
    services.add_approved_email("dup@example.com", added_by=staff_user)

    with pytest.raises(ValidationError):
        services.add_approved_email("DUP@Example.com", added_by=staff_user)

    with pytest.raises(ValidationError):
        services.add_approved_email(user.email.upper(), added_by=staff_user)


@pytest.mark.django_db
def test_3_register_succeeds_links_user_and_allows_login(client, staff_user):
    approved, plain_code = services.add_approved_email(
        "welcome@example.com", added_by=staff_user
    )

    response = client.post(
        reverse("accounts:register"),
        {
            "email": "Welcome@Example.com",
            "invite_code": plain_code,
            "full_name": "  Welcome Person  ",
            "password1": "ValidPass987!",
            "password2": "ValidPass987!",
        },
    )
    assert response.status_code == 302
    assert response.url == reverse("accounts:login")

    approved.refresh_from_db()
    assert approved.is_registered is True
    created_user = User.objects.get(email="welcome@example.com")
    assert approved.user == created_user
    assert created_user.is_active is True
    assert created_user.full_name == "Welcome Person"

    login_resp = client.post(
        reverse("accounts:login"),
        {"username": "welcome@example.com", "password": "ValidPass987!"},
    )
    assert login_resp.status_code == 302
    assert login_resp.url == reverse("tasks:dashboard")


@pytest.mark.django_db
def test_4_register_invalid_cases_return_identical_generic_error(staff_user):
    approved, plain_code = services.add_approved_email(
        "valid@example.com", added_by=staff_user
    )
    already_reg, reg_code = services.add_approved_email(
        "done@example.com", added_by=staff_user
    )
    services.register_user(
        "done@example.com", reg_code, "Done User", "ValidPass987!"
    )

    errors = []
    # Wrong code
    with pytest.raises(ValidationError) as exc1:
        services.register_user(
            "valid@example.com", "WRONG-CODE", "Test", "ValidPass987!"
        )
    errors.append(exc1.value.messages)

    # Unknown email
    with pytest.raises(ValidationError) as exc2:
        services.register_user(
            "unknown@example.com", plain_code, "Test", "ValidPass987!"
        )
    errors.append(exc2.value.messages)

    # Already registered email
    with pytest.raises(ValidationError) as exc3:
        services.register_user(
            "done@example.com", reg_code, "Test", "ValidPass987!"
        )
    errors.append(exc3.value.messages)

    assert errors[0] == ["Invalid email or invite code."]
    assert errors[0] == errors[1] == errors[2]
    assert not User.objects.filter(email="valid@example.com").exists()
    assert not User.objects.filter(email="unknown@example.com").exists()


@pytest.mark.django_db
def test_5_register_accepts_lowercase_and_no_hyphen_code(staff_user):
    approved, plain_code = services.add_approved_email(
        "flex@example.com", added_by=staff_user
    )
    mangled = f"  {plain_code.replace('-', '').lower()}  "
    created = services.register_user(
        "flex@example.com", mangled, "Flex User", "ValidPass987!"
    )
    approved.refresh_from_db()
    assert approved.user == created


@pytest.mark.django_db
def test_6_register_rejects_weak_password_and_invite_remains_usable(staff_user):
    approved, plain_code = services.add_approved_email(
        "weak@example.com", added_by=staff_user
    )

    with pytest.raises(ValidationError):
        services.register_user("weak@example.com", plain_code, "Weak User", "123")

    assert not User.objects.filter(email="weak@example.com").exists()
    approved.refresh_from_db()
    assert approved.is_registered is False

    created = services.register_user(
        "weak@example.com", plain_code, "Weak User", "StrongPass987!"
    )
    assert created.email == "weak@example.com"


@pytest.mark.django_db
def test_7_register_ratelimit_blocks_11th_post_within_hour(client):
    url = reverse("accounts:register")
    payload = {
        "email": "nobody@example.com",
        "invite_code": "AAAA-BBBB",
        "full_name": "Test User",
        "password1": "StrongPass987!",
        "password2": "StrongPass987!",
    }
    for _ in range(10):
        resp = client.post(url, payload)
        assert resp.status_code == 200

    blocked = client.post(url, payload)
    assert blocked.status_code == 403


@pytest.mark.django_db
def test_8_deactivated_user_cannot_login_and_existing_session_is_dropped(
    client, user, staff_user
):
    client.force_login(user)
    home_init = client.get(reverse("core:home"))
    assert home_init.status_code == 302
    assert home_init.url == reverse("tasks:dashboard")

    services.set_user_active(user, False, acting_user=staff_user)

    # Existing session is dropped on next request
    resp = client.get(reverse("core:home"))
    assert resp.status_code == 302
    assert resp.url.startswith(reverse("accounts:login"))

    # Cannot log in again
    login_resp = client.post(
        reverse("accounts:login"),
        {"username": user.email, "password": "StrongPassword123!"},
    )
    assert login_resp.status_code == 200
    assert (
        "This account has been deactivated. Contact the Admin."
        in login_resp.content.decode()
    )


@pytest.mark.django_db
def test_9_axes_locks_account_after_5_wrong_passwords(client, user):
    login_url = reverse("accounts:login")
    for attempt in range(5):
        resp = client.post(
            login_url, {"username": user.email, "password": "WrongPassword!"}
        )
        if attempt < 4:
            assert resp.status_code == 200
        else:
            assert resp.status_code == 429

    # 6th attempt with the CORRECT password still fails
    locked_resp = client.post(
        login_url, {"username": user.email, "password": "StrongPassword123!"}
    )
    assert locked_resp.status_code == 429
    assert "_auth_user_id" not in client.session


@pytest.mark.django_db
def test_10_admin_panel_access_control(client, user, staff_user):
    admin_get_urls = [
        reverse("adminpanel:index"),
        reverse("adminpanel:emails"),
        reverse("adminpanel:users"),
    ]
    admin_post_urls = [
        reverse("adminpanel:email_add"),
        reverse("adminpanel:email_regenerate", args=[1]),
        reverse("adminpanel:email_delete", args=[1]),
        reverse("adminpanel:user_toggle_active", args=[user.pk]),
        reverse("adminpanel:user_reset_password", args=[user.pk]),
    ]

    # Anonymous -> redirected to login
    for url in admin_get_urls:
        resp = client.get(url)
        assert resp.status_code == 302
        assert resp.url.startswith(reverse("accounts:login"))
    for url in admin_post_urls:
        resp = client.post(url)
        assert resp.status_code == 302
        assert resp.url.startswith(reverse("accounts:login"))

    # Logged-in non-staff -> 403
    client.force_login(user)
    for url in admin_get_urls:
        assert client.get(url).status_code == 403
    for url in admin_post_urls:
        assert client.post(url).status_code == 403


@pytest.mark.django_db
def test_11_staff_adds_email_and_secret_is_shown_once(client, staff_user):
    client.force_login(staff_user)

    resp = client.post(
        reverse("adminpanel:email_add"),
        {"email": "invitee@example.com"},
        follow=True,
    )
    assert resp.status_code == 200
    body = resp.content.decode()
    assert "Shown once. Copy it now." in body
    match = re.search(
        r"[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{4}-[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{4}",
        body,
    )
    assert match is not None
    shown_code = match.group(0)

    # Second GET of the list does not contain the secret
    resp2 = client.get(reverse("adminpanel:emails"))
    assert resp2.status_code == 200
    body2 = resp2.content.decode()
    assert "Shown once. Copy it now." not in body2
    assert shown_code not in body2


@pytest.mark.django_db
def test_12_regenerate_invalidates_old_code_and_refuses_registered_rows(
    staff_user,
):
    approved, old_code = services.add_approved_email(
        "regen@example.com", added_by=staff_user
    )
    new_code = services.regenerate_invite_code(approved)
    assert new_code != old_code

    with pytest.raises(ValidationError):
        services.register_user(
            "regen@example.com", old_code, "Regen User", "StrongPass987!"
        )

    services.register_user(
        "regen@example.com", new_code, "Regen User", "StrongPass987!"
    )
    approved.refresh_from_db()
    assert approved.is_registered is True

    with pytest.raises(ValidationError):
        services.regenerate_invite_code(approved)

    with pytest.raises(ValidationError):
        services.delete_approved_email(approved)


@pytest.mark.django_db
def test_13_reset_password_flow_and_force_password_change_middleware(
    client, user, staff_user
):
    client.force_login(staff_user)
    resp = client.post(
        reverse("adminpanel:user_reset_password", args=[user.pk]),
        follow=True,
    )
    assert resp.status_code == 200
    body = resp.content.decode()
    assert "Shown once. Copy it now." in body
    match = re.search(r"<code[^>]*>([^<]+)</code>", body)
    assert match is not None
    temp_pw = match.group(1).strip()

    user.refresh_from_db()
    assert user.must_change_password is True

    # Log in as user with temporary password
    client.logout()
    login_resp = client.post(
        reverse("accounts:login"),
        {"username": user.email, "password": temp_pw},
    )
    assert login_resp.status_code == 302

    # Any page redirects to password change
    home_resp = client.get(reverse("core:home"))
    assert home_resp.status_code == 302
    assert home_resp.url == reverse("accounts:password_change")

    # healthz is still accessible
    assert client.get(reverse("core:healthz")).status_code == 200

    # Change password
    change_resp = client.post(
        reverse("accounts:password_change"),
        {
            "old_password": temp_pw,
            "new_password1": "BrandNewPass987!",
            "new_password2": "BrandNewPass987!",
        },
    )
    assert change_resp.status_code == 302
    assert change_resp.url == reverse("core:home")

    user.refresh_from_db()
    assert user.must_change_password is False
    after_resp = client.get(reverse("core:home"))
    assert after_resp.status_code == 302
    assert after_resp.url == reverse("tasks:dashboard")

    # Temporary password no longer works
    client.logout()
    old_login = client.post(
        reverse("accounts:login"),
        {"username": user.email, "password": temp_pw},
    )
    assert old_login.status_code == 200
    assert "_auth_user_id" not in client.session


@pytest.mark.django_db
def test_14_staff_cannot_deactivate_self_but_can_toggle_other_user(
    client, user, staff_user
):
    with pytest.raises(ValidationError):
        services.set_user_active(staff_user, False, acting_user=staff_user)
    staff_user.refresh_from_db()
    assert staff_user.is_active is True

    client.force_login(staff_user)
    resp = client.post(
        reverse("adminpanel:user_toggle_active", args=[user.pk]),
    )
    assert resp.status_code == 302
    user.refresh_from_db()
    assert user.is_active is False

    resp2 = client.post(
        reverse("adminpanel:user_toggle_active", args=[user.pk]),
    )
    assert resp2.status_code == 302
    user.refresh_from_db()
    assert user.is_active is True


@pytest.mark.django_db
def test_15_password_change_rejects_wrong_old_password(client, user):
    client.force_login(user)
    resp = client.post(
        reverse("accounts:password_change"),
        {
            "old_password": "WrongOldPassword!",
            "new_password1": "BrandNewPass987!",
            "new_password2": "BrandNewPass987!",
        },
    )
    assert resp.status_code == 200
    user.refresh_from_db()
    assert user.check_password("StrongPassword123!") is True
    assert user.check_password("BrandNewPass987!") is False


@pytest.mark.django_db
def test_16_password_change_renders_rules_as_escaped_list(client, user):
    client.force_login(user)
    resp = client.get(reverse("accounts:password_change"))
    assert resp.status_code == 200
    html = resp.content.decode()
    assert "at least 8 characters" in html
    assert '<ul class="form-text mb-0 ps-3">' in html
    assert "&lt;" not in html.split('<ul class="form-text mb-0 ps-3">')[1].split("</ul>")[0]
