import uuid
from datetime import datetime, timezone

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.models.hunter import AttributeType, HunterAttributeModel
from app.models.user import (
    AuditLog,
    EmailVerificationToken,
    HunterAttribute,
    HunterClass,
    HunterStatus,
    LoginHistory,
    PasswordResetToken,
    Profile,
    RefreshToken,
    User,
    UserRole,
)
from app.models.user import (
    Session as UserSession,
)
from app.schemas.user import UserRegister


class UserRepository:
    def get_by_id(self, db: Session, user_id: uuid.UUID) -> User | None:
        stmt = select(User).where(User.id == user_id)
        return db.execute(stmt).scalar_one_or_none()

    def get_by_email(self, db: Session, email: str) -> User | None:
        stmt = select(User).where(User.email == email)
        return db.execute(stmt).scalar_one_or_none()

    def get_by_username(self, db: Session, username: str) -> User | None:
        stmt = select(User).where(User.username == username)
        return db.execute(stmt).scalar_one_or_none()

    def get_by_email_or_username(self, db: Session, identity: str) -> User | None:
        stmt = select(User).where(
            or_(User.email == identity, User.username == identity)
        )
        return db.execute(stmt).scalar_one_or_none()

    def create(self, db: Session, user_in: UserRegister, hashed_password: str) -> User:
        db_user = User(
            username=user_in.username,
            email=user_in.email,
            hashed_password=hashed_password,
            role=UserRole.PLAYER,
        )
        db.add(db_user)
        db.flush()

        # Initialize default E-Rank profile (Hunter Card)
        db_profile = Profile(
            user_id=db_user.id,
            level=1,
            xp=0,
            power_score=830,
            guild="None",
            class_type=HunterClass.WARRIOR,
            title="None",
            status=HunterStatus.ACTIVE,
            streak=0,
            stat_points=0,
            gold=0,
            energy=100,
            max_energy=100,
            health=100,
            max_health=100,
            awakened_date=datetime.now(timezone.utc),
        )
        db.add(db_profile)
        db.flush()

        # Initialize the 8 core hunter attributes
        attributes_list = [
            "strength",
            "agility",
            "vitality",
            "intelligence",
            "perception",
            "discipline",
            "knowledge",
            "charisma",
        ]
        for name in attributes_list:
            db_attr = HunterAttribute(
                profile_id=db_user.id,
                name=name,
                current_value=10,
                growth_rate=1.0,
                last_updated=datetime.now(timezone.utc),
                source_of_increase="Awakening",
            )
            db.add(db_attr)

        # Initialize the 6 canonical hunter_attribute_records transactionally (GAP-02)
        for attr_enum in AttributeType:
            db.add(
                HunterAttributeModel(
                    user_id=db_user.id,
                    attribute_type=attr_enum,
                    base_value=10,
                    bonus_value=0,
                    equipment_bonus=0,
                    buff_bonus=0,
                )
            )

        db.commit()
        db.refresh(db_user)
        return db_user

    def update_lockout(
        self, db: Session, user: User, failed_attempts: int, locked_until: datetime | None
    ) -> None:
        user.failed_login_attempts = failed_attempts
        user.locked_until = locked_until
        db.add(user)
        db.commit()

    def mark_verified(self, db: Session, user: User) -> None:
        user.is_verified = True
        db.add(user)
        db.commit()

    def update_password(self, db: Session, user: User, hashed_pw: str) -> None:
        user.hashed_password = hashed_pw
        user.failed_login_attempts = 0
        user.locked_until = None
        db.add(user)
        db.commit()


class SecurityRepository:
    """Repository handling Session, RefreshToken, LoginHistory, Verification Tokens, and Audit Logging."""

    # Sessions & Refresh Tokens
    def create_session(
        self,
        db: Session,
        user_id: uuid.UUID,
        device_name: str | None,
        browser: str | None,
        os: str | None,
        ip_address: str | None,
        expires_at: datetime,
    ) -> UserSession:
        db_session = UserSession(
            user_id=user_id,
            device_name=device_name,
            browser=browser,
            os=os,
            ip_address=ip_address,
            expires_at=expires_at,
        )
        db.add(db_session)
        db.commit()
        db.refresh(db_session)
        return db_session

    def get_session_by_id(self, db: Session, session_id: uuid.UUID) -> UserSession | None:
        stmt = select(UserSession).where(UserSession.id == session_id)
        return db.execute(stmt).scalar_one_or_none()

    def create_refresh_token(
        self, db: Session, session_id: uuid.UUID, token_hash: str, expires_at: datetime
    ) -> RefreshToken:
        db_token = RefreshToken(
            session_id=session_id,
            token_hash=token_hash,
            expires_at=expires_at,
        )
        db.add(db_token)
        db.commit()
        db.refresh(db_token)
        return db_token

    def get_refresh_token_by_hash(self, db: Session, token_hash: str) -> RefreshToken | None:
        stmt = select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        return db.execute(stmt).scalar_one_or_none()

    def revoke_refresh_token(self, db: Session, token_hash: str) -> None:
        token = self.get_refresh_token_by_hash(db, token_hash)
        if token:
            token.revoked_at = datetime.now(timezone.utc)
            db.commit()

    def revoke_all_session_tokens(self, db: Session, session_id: uuid.UUID) -> None:
        stmt = (
            update(RefreshToken)
            .where(RefreshToken.session_id == session_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=datetime.now(timezone.utc))
        )
        db.execute(stmt)
        db.commit()

    def revoke_all_user_sessions(self, db: Session, user_id: uuid.UUID) -> None:
        # Revoke all sessions
        stmt_sessions = (
            update(UserSession)
            .where(UserSession.user_id == user_id, UserSession.is_revoked.is_(False))
            .values(is_revoked=True)
        )
        db.execute(stmt_sessions)
        
        # Revoke all corresponding refresh tokens
        stmt_tokens = (
            update(RefreshToken)
            .where(
                RefreshToken.session_id.in_(
                    select(UserSession.id).where(UserSession.user_id == user_id)
                ),
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=datetime.now(timezone.utc))
        )
        db.execute(stmt_tokens)
        db.commit()

    # Login History
    def create_login_history(
        self,
        db: Session,
        user_id: uuid.UUID | None,
        device: str | None,
        browser: str | None,
        ip: str | None,
        country: str | None,
        success: bool,
    ) -> LoginHistory:
        db_history = LoginHistory(
            user_id=user_id,
            device=device,
            browser=browser,
            ip=ip,
            country=country,
            success=success,
        )
        db.add(db_history)
        db.commit()
        db.refresh(db_history)
        return db_history

    # Email Verification
    def create_verification_token(
        self, db: Session, user_id: uuid.UUID, token_hash: str, expires_at: datetime
    ) -> EmailVerificationToken:
        db_token = EmailVerificationToken(
            user_id=user_id,
            token_hash=token_hash,
            expires_at=expires_at,
        )
        db.add(db_token)
        db.commit()
        db.refresh(db_token)
        return db_token

    def get_verification_token_by_hash(
        self, db: Session, token_hash: str
    ) -> EmailVerificationToken | None:
        stmt = select(EmailVerificationToken).where(
            EmailVerificationToken.token_hash == token_hash
        )
        return db.execute(stmt).scalar_one_or_none()

    def mark_verification_token_used(self, db: Session, token_hash: str) -> None:
        stmt = (
            update(EmailVerificationToken)
            .where(EmailVerificationToken.token_hash == token_hash)
            .values(used_at=datetime.now(timezone.utc))
        )
        db.execute(stmt)
        db.commit()

    # Password Reset
    def create_reset_token(
        self, db: Session, user_id: uuid.UUID, token_hash: str, expires_at: datetime
    ) -> PasswordResetToken:
        db_token = PasswordResetToken(
            user_id=user_id,
            token_hash=token_hash,
            expires_at=expires_at,
        )
        db.add(db_token)
        db.commit()
        db.refresh(db_token)
        return db_token

    def get_reset_token_by_hash(self, db: Session, token_hash: str) -> PasswordResetToken | None:
        stmt = select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash)
        return db.execute(stmt).scalar_one_or_none()

    def mark_reset_token_used(self, db: Session, token_hash: str) -> None:
        stmt = (
            update(PasswordResetToken)
            .where(PasswordResetToken.token_hash == token_hash)
            .values(used_at=datetime.now(timezone.utc))
        )
        db.execute(stmt)
        db.commit()

    # Audit Logs
    def create_audit_log(
        self, db: Session, user_id: uuid.UUID | None, event_type: str, ip_address: str | None, details: str | None
    ) -> AuditLog:
        db_log = AuditLog(
            user_id=user_id,
            event_type=event_type,
            ip_address=ip_address,
            details=details,
        )
        db.add(db_log)
        db.commit()
        db.refresh(db_log)
        return db_log

    # Dashboard Metrics
    def get_dashboard_metrics(self, db: Session) -> dict:
        total_hunters = db.query(func.count(User.id)).scalar() or 0
        active_sessions = db.query(func.count(UserSession.id)).filter(
            UserSession.is_revoked.is_(False), UserSession.expires_at > datetime.now(timezone.utc)
        ).scalar() or 0
        
        # Locked accounts
        locked_accounts = db.query(func.count(User.id)).filter(
            User.locked_until > datetime.now(timezone.utc)
        ).scalar() or 0
        
        # Verified hunters
        verified_hunters = db.query(func.count(User.id)).filter(User.is_verified.is_(True)).scalar() or 0
        
        # Failed logins today (naive UTC check)
        today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        failed_logins_today = db.query(func.count(LoginHistory.id)).filter(
            LoginHistory.success.is_(False), LoginHistory.created_at >= today
        ).scalar() or 0

        return {
            "dashboard_name": "Hunter Association Monitoring Center",
            "active_hunters": total_hunters,
            "failed_logins_today": failed_logins_today,
            "locked_accounts_count": locked_accounts,
            "active_sessions_count": active_sessions,
            "verified_hunters_count": verified_hunters,
        }

    def get_active_sessions_by_user(self, db: Session, user_id: uuid.UUID) -> list[UserSession]:
        stmt = select(UserSession).where(
            UserSession.user_id == user_id,
            UserSession.is_revoked.is_(False),
            UserSession.expires_at > datetime.now(timezone.utc),
        )
        return list(db.execute(stmt).scalars().all())

    def revoke_session(self, db: Session, session_id: uuid.UUID) -> None:
        stmt_session = (
            update(UserSession)
            .where(UserSession.id == session_id)
            .values(is_revoked=True)
        )
        db.execute(stmt_session)
        stmt_tokens = (
            update(RefreshToken)
            .where(RefreshToken.session_id == session_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=datetime.now(timezone.utc))
        )
        db.execute(stmt_tokens)
        db.commit()

    def revoke_other_sessions(self, db: Session, user_id: uuid.UUID, active_session_id: uuid.UUID) -> None:
        stmt_sessions = (
            update(UserSession)
            .where(
                UserSession.user_id == user_id,
                UserSession.id != active_session_id,
                UserSession.is_revoked.is_(False)
            )
            .values(is_revoked=True)
        )
        db.execute(stmt_sessions)
        
        stmt_tokens = (
            update(RefreshToken)
            .where(
                RefreshToken.session_id.in_(
                    select(UserSession.id).where(
                        UserSession.user_id == user_id,
                        UserSession.id != active_session_id
                    )
                ),
                RefreshToken.revoked_at.is_(None)
            )
            .values(revoked_at=datetime.now(timezone.utc))
        )
        db.execute(stmt_tokens)
        db.commit()
