import uuid

from fastapi import status
from sqlalchemy import select

from app.models.user import User, UserRole


def test_register_successful(client) -> None:
    payload = {
        "username": "hunter_jinwoo",
        "email": "jinwoo@levelup.ai",
        "password": "SecurePassword123"
    }
    response = client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == status.HTTP_201_CREATED
    data = response.json()
    assert data["username"] == "hunter_jinwoo"
    assert data["email"] == "jinwoo@levelup.ai"
    assert data["role"] == "player"
    assert data["is_active"] is True
    assert data["is_verified"] is False
    assert "id" in data
    assert "profile" in data
    assert data["profile"]["level"] == 1
    assert data["profile"]["rank"] == "E"


def test_register_duplicate_username_email(client) -> None:
    payload = {
        "username": "hunter_jinwoo",
        "email": "jinwoo@levelup.ai",
        "password": "SecurePassword123"
    }
    # First signup
    client.post("/api/v1/auth/register", json=payload)

    # Duplicate Username signup
    payload_dup_user = {
        "username": "hunter_jinwoo",
        "email": "another@levelup.ai",
        "password": "SecurePassword123"
    }
    response_dup_user = client.post("/api/v1/auth/register", json=payload_dup_user)
    assert response_dup_user.status_code == status.HTTP_409_CONFLICT
    assert "already taken" in response_dup_user.json()["message"].lower()

    # Duplicate Email signup
    payload_dup_email = {
        "username": "another_hunter",
        "email": "jinwoo@levelup.ai",
        "password": "SecurePassword123"
    }
    response_dup_email = client.post("/api/v1/auth/register", json=payload_dup_email)
    assert response_dup_email.status_code == status.HTTP_409_CONFLICT
    assert "already exists" in response_dup_email.json()["message"].lower()


def test_login_successful(client) -> None:
    # Register
    register_payload = {
        "username": "hunter_jinwoo",
        "email": "jinwoo@levelup.ai",
        "password": "SecurePassword123"
    }
    client.post("/api/v1/auth/register", json=register_payload)

    # Login
    login_data = {
        "username": "jinwoo@levelup.ai",
        "password": "SecurePassword123"
    }
    response = client.post("/api/v1/auth/login", data=login_data)
    assert response.status_code == status.HTTP_200_OK
    tokens = response.json()
    assert "access_token" in tokens
    assert "refresh_token" in tokens
    assert tokens["token_type"] == "bearer"


def test_login_invalid_credentials(client) -> None:
    # Register
    register_payload = {
        "username": "hunter_jinwoo",
        "email": "jinwoo@levelup.ai",
        "password": "SecurePassword123"
    }
    client.post("/api/v1/auth/register", json=register_payload)

    # Login with wrong password
    login_data = {
        "username": "hunter_jinwoo",
        "password": "WrongPassword"
    }
    response = client.post("/api/v1/auth/login", data=login_data)
    assert response.status_code == status.HTTP_401_UNAUTHORIZED
    assert "invalid" in response.json()["message"].lower()


def test_account_lockout(client, db_session) -> None:
    # Register user
    register_payload = {
        "username": "hunter_lockout",
        "email": "lockout@levelup.ai",
        "password": "SecurePassword123"
    }
    client.post("/api/v1/auth/register", json=register_payload)

    # Trigger 5 failed login attempts
    login_data = {
        "username": "hunter_lockout",
        "password": "WrongPassword"
    }
    for i in range(5):
        response = client.post("/api/v1/auth/login", data=login_data)
        if i < 4:
            assert response.status_code == status.HTTP_401_UNAUTHORIZED
        else:
            # 5th attempt triggers account lockout
            assert response.status_code == status.HTTP_401_UNAUTHORIZED

    # Clear rate limit state so 6th login isn't blocked by RateLimiter but by Account Lockout
    from app.core.rate_limit import reset_rate_limits
    reset_rate_limits()

    # 6th attempt should block immediately with 403 Forbidden / Account Locked
    response_blocked = client.post("/api/v1/auth/login", data=login_data)
    assert response_blocked.status_code == status.HTTP_403_FORBIDDEN
    assert "lock" in response_blocked.json()["message"].lower()


def test_refresh_token_rotation_and_compromise(client) -> None:
    # Register & Login
    register_payload = {
        "username": "hunter_rotate",
        "email": "rotate@levelup.ai",
        "password": "SecurePassword123"
    }
    client.post("/api/v1/auth/register", json=register_payload)
    login_response = client.post(
        "/api/v1/auth/login",
        data={"username": "hunter_rotate", "password": "SecurePassword123"}
    )
    tokens = login_response.json()
    refresh_token = tokens["refresh_token"]

    # Trigger Rotation refresh
    refresh_response = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})
    assert refresh_response.status_code == status.HTTP_200_OK
    new_tokens = refresh_response.json()
    assert "access_token" in new_tokens
    assert "refresh_token" in new_tokens
    assert new_tokens["refresh_token"] != refresh_token

    # Attempt reusing the old refresh token (should detect compromise and revoke all sessions)
    reuse_response = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})
    assert reuse_response.status_code == status.HTTP_401_UNAUTHORIZED
    assert "compromised" in reuse_response.json()["message"].lower()

    # Now the new refresh token should also be revoked because of compromised propagation
    second_refresh_response = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": new_tokens["refresh_token"]}
    )
    assert second_refresh_response.status_code == status.HTTP_401_UNAUTHORIZED


def test_logout_invalidates_session(client) -> None:
    # Register & Login
    register_payload = {
        "username": "hunter_logout",
        "email": "logout@levelup.ai",
        "password": "SecurePassword123"
    }
    client.post("/api/v1/auth/register", json=register_payload)
    login_response = client.post(
        "/api/v1/auth/login",
        data={"username": "hunter_logout", "password": "SecurePassword123"}
    )
    tokens = login_response.json()
    refresh_token = tokens["refresh_token"]

    # Logout
    logout_response = client.post("/api/v1/auth/logout", json={"refresh_token": refresh_token})
    assert logout_response.status_code == status.HTTP_204_NO_CONTENT

    # Verify refresh token is invalid
    refresh_response_fail = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})
    assert refresh_response_fail.status_code == status.HTTP_401_UNAUTHORIZED


def test_get_me_profile(client) -> None:
    # Register & Login
    register_payload = {
        "username": "hunter_profile",
        "email": "profile@levelup.ai",
        "password": "SecurePassword123"
    }
    client.post("/api/v1/auth/register", json=register_payload)
    login_response = client.post(
        "/api/v1/auth/login",
        data={"username": "hunter_profile", "password": "SecurePassword123"}
    )
    access_token = login_response.json()["access_token"]

    # Query /me route
    headers = {"Authorization": f"Bearer {access_token}"}
    me_response = client.get("/api/v1/users/me", headers=headers)
    assert me_response.status_code == status.HTTP_200_OK
    data = me_response.json()
    assert data["username"] == "hunter_profile"
    assert data["profile"]["level"] == 1


def test_email_verification_workflow(client, db_session) -> None:
    # Register
    register_payload = {
        "username": "hunter_verify",
        "email": "verify@levelup.ai",
        "password": "SecurePassword123"
    }
    register_res = client.post("/api/v1/auth/register", json=register_payload)
    user_id = register_res.json()["id"]

    # In production a verification email would be sent.
    # In our stub context, we generate a verification token.
    from app.services.auth_service import AuthService
    auth_service = AuthService()
    token = auth_service.request_email_verification(db_session, uuid.UUID(user_id))

    # Verify with correct token
    verify_response = client.post("/api/v1/auth/verify-email", json={"token": token})
    assert verify_response.status_code == status.HTTP_200_OK
    assert verify_response.json()["status"] == "success"

    # Verify that the user model flag updated
    stmt = select(User).where(User.id == uuid.UUID(user_id))
    user = db_session.execute(stmt).scalar_one_or_none()
    assert user.is_verified is True

    # Re-verifying with the same token should fail
    verify_again = client.post("/api/v1/auth/verify-email", json={"token": token})
    assert verify_again.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
    assert "already been used" in verify_again.json()["message"].lower()


def test_password_reset_workflow(client, db_session) -> None:
    # Register
    register_payload = {
        "username": "hunter_reset",
        "email": "reset@levelup.ai",
        "password": "OldSecurePassword123"
    }
    client.post("/api/v1/auth/register", json=register_payload)

    # Forgot password request must NEVER expose raw reset token in HTTP response (DEF-01)
    forgot_res = client.post("/api/v1/auth/forgot-password", json={"email": "reset@levelup.ai"})
    assert forgot_res.status_code == status.HTTP_200_OK
    forgot_body = forgot_res.json()
    assert "reset_token_stub" not in forgot_body
    assert "token" not in forgot_body

    # Non-existent email returns identical generic response (prevents enumeration)
    unknown_res = client.post("/api/v1/auth/forgot-password", json={"email": "nobody@levelup.ai"})
    assert unknown_res.status_code == status.HTTP_200_OK
    assert unknown_res.json() == forgot_body

    # Exercise reset workflow via internal service token generation (simulating email delivery)
    from app.repositories.auth_repository import SecurityRepository, UserRepository
    from app.services.auth_service import AuthService

    auth_svc = AuthService(UserRepository(), SecurityRepository())
    token = auth_svc.request_password_reset(db_session, "reset@levelup.ai")
    assert token is not None

    # Reset password with correct token
    reset_res = client.post(
        "/api/v1/auth/reset-password",
        json={"token": token, "new_password": "NewSecurePassword123"},
    )
    assert reset_res.status_code == status.HTTP_200_OK

    # Try logging in with the new password
    login_response = client.post(
        "/api/v1/auth/login",
        data={"username": "reset@levelup.ai", "password": "NewSecurePassword123"},
    )
    assert login_response.status_code == status.HTTP_200_OK
    assert "access_token" in login_response.json()


def test_rbac_protection(client, db_session) -> None:
    # Register normal player & login
    player_payload = {
        "username": "normal_hunter",
        "email": "player@levelup.ai",
        "password": "SecurePassword123"
    }
    client.post("/api/v1/auth/register", json=player_payload)
    player_login = client.post(
        "/api/v1/auth/login",
        data={"username": "normal_hunter", "password": "SecurePassword123"}
    )
    player_access = player_login.json()["access_token"]

    # Access /admin-only route using player token (should fail with 403)
    player_headers = {"Authorization": f"Bearer {player_access}"}
    res_player_admin = client.get("/api/v1/users/admin-only", headers=player_headers)
    assert res_player_admin.status_code == status.HTTP_403_FORBIDDEN

    # Register admin user (S-Rank Hunter)
    # We update the role directly in the db session for testing setup
    admin_payload = {
        "username": "association_president",
        "email": "president@levelup.ai",
        "password": "SecurePassword123"
    }
    client.post("/api/v1/auth/register", json=admin_payload)
    stmt = select(User).where(User.username == "association_president")
    admin_user = db_session.execute(stmt).scalar_one_or_none()
    admin_user.role = UserRole.ADMIN
    db_session.add(admin_user)
    db_session.commit()

    admin_login = client.post(
        "/api/v1/auth/login",
        data={"username": "association_president", "password": "SecurePassword123"}
    )
    admin_access = admin_login.json()["access_token"]

    # Access /admin-only route using admin token (should succeed)
    admin_headers = {"Authorization": f"Bearer {admin_access}"}
    res_admin_only = client.get("/api/v1/users/admin-only", headers=admin_headers)
    assert res_admin_only.status_code == status.HTTP_200_OK
    assert "Association" in res_admin_only.json()["message"]

    # Query metrics dashboard center (dashboard metrics)
    metrics_res = client.get("/api/v1/users/admin/security/dashboard", headers=admin_headers)
    assert metrics_res.status_code == status.HTTP_200_OK
    metrics = metrics_res.json()
    assert metrics["dashboard_name"] == "Hunter Association Monitoring Center"
    assert metrics["active_hunters"] == 2
    assert metrics["verified_hunters_count"] == 0


def test_middleware_and_exceptions_and_health(client) -> None:
    # 1. Verification of request id headers
    response = client.get("/health")
    assert response.status_code == status.HTTP_200_OK
    assert "X-Request-ID" in response.headers
    request_id = response.headers["X-Request-ID"]
    assert uuid.UUID(request_id)

    # 2. Detailed Health Response format verification
    health_data = response.json()
    assert health_data["status"] in ("healthy", "unhealthy")
    assert health_data["checks"]["database"]["status"] == "healthy"
    assert health_data["version"] == "1.0.0"
    assert "uptime" in health_data

    # 3. Security Headers verification
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert "Strict-Transport-Security" in response.headers
    assert "Content-Security-Policy" in response.headers


def test_rate_limiter(client) -> None:
    # Register rate limiting is 3 per hour. Let's make 4 calls and verify 429
    payload = {
        "username": "rate_hunter",
        "email": "rate@levelup.ai",
        "password": "SecurePassword123"
    }
    for i in range(4):
        response = client.post("/api/v1/auth/register", json=payload)
        if i >= 3:
            # 4th request triggers Too Many Requests
            assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS
            assert "Rate limit exceeded" in response.json()["message"]
            assert "Retry-After" in response.headers


def test_production_health_endpoints(client) -> None:
    # 1. Live check
    response = client.get("/health/live")
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["status"] == "alive"
    assert "timestamp" in response.json()

    # 2. Ready check
    response = client.get("/health/ready")
    assert response.status_code in (status.HTTP_200_OK, status.HTTP_503_SERVICE_UNAVAILABLE)
    data = response.json()
    assert data["status"] in ("ready", "unready")
    assert "database" in data["components"]
    assert "redis" in data["components"]

    # 3. DB check
    response = client.get("/health/db")
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["status"] == "healthy"
    assert data["component"] == "database"
    assert "latency_ms" in data["details"]

    # 4. Cache check
    response = client.get("/health/cache")
    assert response.status_code in (status.HTTP_200_OK, status.HTTP_503_SERVICE_UNAVAILABLE)
    data = response.json()
    assert data["status"] in ("healthy", "unhealthy")
    assert data["component"] == "cache"
