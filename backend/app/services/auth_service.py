import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import (
    AccountLockedException,
    AuthenticationException,
    ConflictException,
    ForbiddenException,
    ValidationException,
)
from app.core.security import (
    create_access_token,
    generate_secure_token,
    get_password_hash,
    hash_token,
    revoke_user_access_tokens,
    verify_password,
)
from app.models.user import User, UserRole
from app.repositories.auth_repository import SecurityRepository, UserRepository
from app.schemas.user import TokenResponse, UserLogin, UserRegister


class AuthService:
    def __init__(self, user_repo: UserRepository | None = None, security_repo: SecurityRepository | None = None):
        self.user_repo = user_repo or UserRepository()
        self.security_repo = security_repo or SecurityRepository()

    def register(self, db: Session, user_in: UserRegister) -> User:
        # Check duplicate entries
        if self.user_repo.get_by_email(db, user_in.email):
            raise ConflictException("A user with this email address already exists.")
        if self.user_repo.get_by_username(db, user_in.username):
            raise ConflictException("This username is already taken.")

        hashed_pw = get_password_hash(user_in.password)
        user = self.user_repo.create(db, user_in, hashed_pw)

        # Create security log
        self.security_repo.create_audit_log(
            db=db,
            user_id=user.id,
            event_type="REGISTER",
            ip_address=None,
            details=f"User {user.username} successfully registered.",
        )
        return user

    def login(self, db: Session, login_in: UserLogin, client_meta: dict) -> TokenResponse:
        user = self.user_repo.get_by_email_or_username(db, login_in.email_or_username)
        ip = client_meta.get("ip_address")

        if not user:
            # Audit log user enumeration attempt or failed login
            self.security_repo.create_login_history(
                db=db,
                user_id=None,
                device=client_meta.get("device_name"),
                browser=client_meta.get("browser"),
                ip=ip,
                country=client_meta.get("country"),
                success=False,
            )
            self.security_repo.create_audit_log(
                db=db,
                user_id=None,
                event_type="LOGIN_FAILED",
                ip_address=ip,
                details=f"Login attempt failed for non-existent user: {login_in.email_or_username}",
            )
            raise AuthenticationException("Invalid username/email or password.")

        # Check for account lockout
        now = datetime.now(timezone.utc)
        if user.locked_until and user.locked_until.replace(tzinfo=timezone.utc) > now:
            lock_duration = int((user.locked_until.replace(tzinfo=timezone.utc) - now).total_seconds())
            self.security_repo.create_audit_log(
                db=db,
                user_id=user.id,
                event_type="LOGIN_FAILED",
                ip_address=ip,
                details="Attempted login on locked account.",
            )
            raise AccountLockedException(f"Account is temporarily locked. Try again in {lock_duration} seconds.")

        # Validate password
        if not verify_password(login_in.password, user.hashed_password):
            failed_attempts = user.failed_login_attempts + 1
            locked_until = None
            
            # Brute force protection: lock account after 5 attempts for 15 minutes
            if failed_attempts >= 5:
                locked_until = now + timedelta(minutes=15)
                self.security_repo.create_audit_log(
                    db=db,
                    user_id=user.id,
                    event_type="ACCOUNT_LOCKED",
                    ip_address=ip,
                    details="Account locked due to 5 consecutive failed login attempts.",
                )
                
            self.user_repo.update_lockout(db, user, failed_attempts, locked_until)
            
            self.security_repo.create_login_history(
                db=db,
                user_id=user.id,
                device=client_meta.get("device_name"),
                browser=client_meta.get("browser"),
                ip=ip,
                country=client_meta.get("country"),
                success=False,
            )
            self.security_repo.create_audit_log(
                db=db,
                user_id=user.id,
                event_type="LOGIN_FAILED",
                ip_address=ip,
                details="Login attempt failed with invalid password.",
            )
            raise AuthenticationException("Invalid username/email or password.")

        # Handle disabled accounts
        if not user.is_active:
            self.security_repo.create_audit_log(
                db=db,
                user_id=user.id,
                event_type="LOGIN_FAILED",
                ip_address=ip,
                details="Attempted login on disabled account.",
            )
            raise ForbiddenException("This account has been disabled.")

        # Success - reset lockouts and log access
        self.user_repo.update_lockout(db, user, 0, None)
        self.security_repo.create_login_history(
            db=db,
            user_id=user.id,
            device=client_meta.get("device_name"),
            browser=client_meta.get("browser"),
            ip=ip,
            country=client_meta.get("country"),
            success=True,
        )
        
        self.security_repo.create_audit_log(
            db=db,
            user_id=user.id,
            event_type="LOGIN_SUCCESS",
            ip_address=ip,
            details=f"User {user.username} logged in successfully.",
        )
        
        if user.role == UserRole.ADMIN:
            self.security_repo.create_audit_log(
                db=db,
                user_id=user.id,
                event_type="ADMIN_LOGIN",
                ip_address=ip,
                details=f"Admin {user.username} logged into the Association Monitoring Center.",
            )

        return self._issue_session_and_tokens(db, user, client_meta)

    def refresh(self, db: Session, refresh_token: str, client_meta: dict) -> TokenResponse:
        ip = client_meta.get("ip_address")
        token_hash = hash_token(refresh_token)
        db_token = self.security_repo.get_refresh_token_by_hash(db, token_hash)

        if not db_token:
            self.security_repo.create_audit_log(
                db=db,
                user_id=None,
                event_type="TOKEN_REFRESH_FAILED",
                ip_address=ip,
                details="Untracked or invalid refresh token presented.",
            )
            raise AuthenticationException("Invalid or expired session token.")

        session = self.security_repo.get_session_by_id(db, db_token.session_id)
        if not session or session.is_revoked:
            raise AuthenticationException("Session expired or revoked.")

        # Strict token rotation check (token reuse verification)
        if db_token.revoked_at is not None:
            # Token reuse detected! Revoke all sessions for security reasons
            self.security_repo.revoke_all_user_sessions(db, session.user_id)
            self.security_repo.create_audit_log(
                db=db,
                user_id=session.user_id,
                event_type="SESSION_COMPROMISED",
                ip_address=ip,
                details=f"Token reuse detected for session {session.id}. Revoked all user sessions.",
            )
            raise AuthenticationException("Session compromised. Please log in again.")

        # Expiration checks
        now = datetime.now(timezone.utc)
        if db_token.expires_at.replace(tzinfo=timezone.utc) < now:
            raise AuthenticationException("Session expired. Please sign in again.")

        user = self.user_repo.get_by_id(db, session.user_id)
        if not user or not user.is_active:
            raise AuthenticationException("User not found or disabled.")

        # Revoke old refresh token (rotate)
        self.security_repo.revoke_refresh_token(db, token_hash)

        # Issue new token in this active session
        access_token = create_access_token(
            subject=str(user.id),
            role=user.role.value,
        )

        raw_new_refresh_token = generate_secure_token()
        hashed_new_refresh = hash_token(raw_new_refresh_token)
        refresh_expires = now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)

        self.security_repo.create_refresh_token(
            db=db,
            session_id=session.id,
            token_hash=hashed_new_refresh,
            expires_at=refresh_expires,
        )


        # Update last active timestamp
        session.last_active = now
        db.add(session)
        db.commit()

        self.security_repo.create_audit_log(
            db=db,
            user_id=user.id,
            event_type="TOKEN_REFRESH",
            ip_address=ip,
            details=f"Rotated tokens for session {session.id}.",
        )

        return TokenResponse(
            access_token=access_token,
            refresh_token=raw_new_refresh_token,
        )

    def logout(self, db: Session, refresh_token: str) -> None:
        token_hash = hash_token(refresh_token)
        db_token = self.security_repo.get_refresh_token_by_hash(db, token_hash)
        
        if db_token:
            session = self.security_repo.get_session_by_id(db, db_token.session_id)
            if session:
                session.is_revoked = True
                db.add(session)
                self.security_repo.revoke_all_session_tokens(db, session.id)
                self.security_repo.create_audit_log(
                    db=db,
                    user_id=session.user_id,
                    event_type="LOGOUT",
                    ip_address=None,
                    details=f"Session {session.id} successfully logged out.",
                )
                self.security_repo.create_audit_log(
                    db=db,
                    user_id=session.user_id,
                    event_type="SESSION_REVOKED",
                    ip_address=None,
                    details=f"Revoked token scope for session {session.id}.",
                )
        db.commit()

    def request_email_verification(self, db: Session, user_id: uuid.UUID) -> str:
        """Generates a secure email verification token hash and saves it."""
        raw_token = generate_secure_token()
        token_hash = hash_token(raw_token)
        expires = datetime.now(timezone.utc) + timedelta(hours=24)

        self.security_repo.create_verification_token(
            db=db,
            user_id=user_id,
            token_hash=token_hash,
            expires_at=expires,
        )
        return raw_token

    def verify_email(self, db: Session, token: str) -> bool:
        token_hash = hash_token(token)
        db_token = self.security_repo.get_verification_token_by_hash(db, token_hash)

        if not db_token:
            raise ValidationException("Invalid verification token.")
        
        if db_token.used_at is not None:
            raise ValidationException("Verification token has already been used.")

        now = datetime.now(timezone.utc)
        if db_token.expires_at.replace(tzinfo=timezone.utc) < now:
            raise ValidationException("Verification token has expired.")

        # Update verification state
        self.security_repo.mark_verification_token_used(db, token_hash)
        user = self.user_repo.get_by_id(db, db_token.user_id)
        if user:
            self.user_repo.mark_verified(db, user)
            self.security_repo.create_audit_log(
                db=db,
                user_id=user.id,
                event_type="EMAIL_VERIFIED",
                ip_address=None,
                details="Hunter email address verified successfully.",
            )
            return True
        return False

    def request_password_reset(self, db: Session, email: str) -> str | None:
        """Generates a secure reset token hash for forgot-password, saving it to DB."""
        user = self.user_repo.get_by_email(db, email)
        if not user:
            # Silent fallback to prevent user enumeration attacks
            return None

        raw_token = generate_secure_token()
        token_hash = hash_token(raw_token)
        expires = datetime.now(timezone.utc) + timedelta(minutes=15)

        self.security_repo.create_reset_token(
            db=db,
            user_id=user.id,
            token_hash=token_hash,
            expires_at=expires,
        )
        
        self.security_repo.create_audit_log(
            db=db,
            user_id=user.id,
            event_type="PASSWORD_RESET_REQUESTED",
            ip_address=None,
            details="Password reset token generated.",
        )
        return raw_token

    def reset_password(self, db: Session, token: str, new_password: str) -> None:
        token_hash = hash_token(token)
        db_token = self.security_repo.get_reset_token_by_hash(db, token_hash)

        if not db_token:
            raise ValidationException("Invalid reset token.")

        if db_token.used_at is not None:
            raise ValidationException("Reset token has already been used.")

        now = datetime.now(timezone.utc)
        if db_token.expires_at.replace(tzinfo=timezone.utc) < now:
            raise ValidationException("Reset token has expired.")

        user = self.user_repo.get_by_id(db, db_token.user_id)
        if not user:
            raise ValidationException("User not found.")

        # Update password and invalidate all existing sessions, refresh tokens, and access tokens (GAP-08)
        hashed_pw = get_password_hash(new_password)
        self.user_repo.update_password(db, user, hashed_pw)
        self.security_repo.mark_reset_token_used(db, token_hash)
        self.security_repo.revoke_all_user_sessions(db, user.id)
        revoke_user_access_tokens(str(user.id))

        self.security_repo.create_audit_log(
            db=db,
            user_id=user.id,
            event_type="PASSWORD_CHANGED",
            ip_address=None,
            details="User password reset successfully; all prior sessions revoked.",
        )

    def _issue_session_and_tokens(self, db: Session, user: User, client_meta: dict) -> TokenResponse:
        now = datetime.now(timezone.utc)
        session_expires = now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)

        # 1. Create a tracking session
        session = self.security_repo.create_session(
            db=db,
            user_id=user.id,
            device_name=client_meta.get("device_name"),
            browser=client_meta.get("browser"),
            os=client_meta.get("os"),
            ip_address=client_meta.get("ip_address"),
            expires_at=session_expires,
        )

        # 2. Generate and hash the opaque refresh token
        raw_refresh_token = generate_secure_token()
        hashed_refresh = hash_token(raw_refresh_token)

        self.security_repo.create_refresh_token(
            db=db,
            session_id=session.id,
            token_hash=hashed_refresh,
            expires_at=session_expires,
        )

        # 3. Create jwt access token
        access_token = create_access_token(
            subject=str(user.id),
            role=user.role.value,
        )

        self.security_repo.create_audit_log(
            db=db,
            user_id=user.id,
            event_type="SESSION_CREATED",
            ip_address=client_meta.get("ip_address"),
            details=f"Session {session.id} created.",
        )

        return TokenResponse(
            access_token=access_token,
            refresh_token=raw_refresh_token,
        )

    def change_password(
        self, db: Session, user_id: uuid.UUID, current_password: str, new_password: str
    ) -> None:
        """
        Validates the user's active password and updates it to the new one.
        """
        user = self.user_repo.get_by_id(db, user_id)
        if not user:
            raise ValidationException("User not found.")
        if not verify_password(current_password, user.hashed_password):
            raise ValidationException("Invalid current password.")

        hashed_pw = get_password_hash(new_password)
        self.user_repo.update_password(db, user, hashed_pw)
        # Invalidate all existing sessions, refresh tokens, and access tokens (GAP-08)
        self.security_repo.revoke_all_user_sessions(db, user_id)
        revoke_user_access_tokens(str(user_id))

        self.security_repo.create_audit_log(
            db=db,
            user_id=user_id,
            event_type="PASSWORD_CHANGED",
            ip_address=None,
            details="User password changed via active session; all prior sessions revoked.",
        )
