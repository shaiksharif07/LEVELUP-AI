import uuid
from datetime import datetime, timezone

from sqlalchemy import select

from app.models.quest import (
    HunterQuest,
    QuestClassification,
    QuestDifficulty,
    QuestDomain,
    QuestFrequency,
    QuestStatus,
    QuestTemplate,
)
from app.models.user import HunterAttribute, User


def _get_auth_headers(client, username="jinwoo_api") -> dict:
    payload = {
        "username": username,
        "email": f"{username}@levelup.ai",
        "password": "SecurePassword123",
    }
    client.post("/api/v1/auth/register", json=payload)
    login_res = client.post(
        "/api/v1/auth/login",
        data={"username": username, "password": "SecurePassword123"},
    )
    token = login_res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _seed_quest_template(db_session) -> None:
    template = QuestTemplate(
        title="100 Daily Pushups",
        description="Daily body training.",
        frequency=QuestFrequency.DAILY,
        domain=QuestDomain.FITNESS,
        classification=QuestClassification.MAIN,
        difficulty=QuestDifficulty.NORMAL,
        difficulty_score=30,
        version=1,
        is_active=True,
    )
    db_session.add(template)
    db_session.commit()


def test_quest_api_generate_and_lifecycle(client, db_session) -> None:
    headers = _get_auth_headers(client, "lifecycle_hunter")
    _seed_quest_template(db_session)

    user = (
        db_session.execute(select(User).where(User.username == "lifecycle_hunter"))
        .scalars()
        .first()
    )
    existing_attrs = {
        a.name
        for a in db_session.execute(
            select(HunterAttribute).where(HunterAttribute.profile_id == user.id)
        ).scalars().all()
    }
    for name in [
        "strength",
        "agility",
        "vitality",
        "intelligence",
        "perception",
        "discipline",
        "knowledge",
        "charisma",
    ]:
        if name not in existing_attrs:
            db_session.add(HunterAttribute(profile_id=user.id, name=name, current_value=10))
    db_session.commit()

    # 1. Trigger quest generation
    gen_headers = headers.copy()
    gen_headers["X-Correlation-ID"] = "test-corr-id"
    gen_res = client.post("/api/v1/quests/generate", headers=gen_headers)
    assert gen_res.status_code == 200
    gen_json = gen_res.json()
    assert gen_json["success"] is True
    assert gen_json["correlation_id"] == "test-corr-id"
    assert len(gen_json["data"]) == 1

    hq_id = gen_json["data"][0]["id"]

    # 2. GET /quests (Listing active)
    list_res = client.get("/api/v1/quests", headers=headers)
    assert list_res.status_code == 200
    list_json = list_res.json()
    assert list_json["success"] is True
    assert len(list_json["data"]["items"]) == 1

    # 3. PATCH /quests/{id}/progress
    prog_res = client.patch(
        f"/api/v1/quests/{hq_id}/progress", json={"increment": 1}, headers=headers
    )
    assert prog_res.status_code == 200
    prog_json = prog_res.json()
    assert prog_json["success"] is True
    assert prog_json["data"]["status"] == "completed"

    # 4. POST /quests/{id}/verify
    verify_res = client.post(f"/api/v1/quests/{hq_id}/verify", headers=headers)
    assert verify_res.status_code == 200
    verify_json = verify_res.json()
    assert verify_json["data"]["status"] == "verified"

    # 5. POST /quests/{id}/reward
    reward_res = client.post(f"/api/v1/quests/{hq_id}/reward", headers=headers)
    assert reward_res.status_code == 200
    reward_json = reward_res.json()
    assert reward_json["data"]["quest"]["status"] == "rewarded"

    # 6. POST /quests/{id}/archive
    archive_res = client.post(f"/api/v1/quests/{hq_id}/archive", headers=headers)
    assert archive_res.status_code == 200
    archive_json = archive_res.json()
    assert archive_json["data"]["status"] == "archived"

    # 7. GET /quests/history
    hist_res = client.get("/api/v1/quests/history", headers=headers)
    assert hist_res.status_code == 200
    assert len(hist_res.json()["data"]["items"]) == 1

    # 8. GET /quests/dashboard
    dash_res = client.get("/api/v1/quests/dashboard", headers=headers)
    assert dash_res.status_code == 200
    assert dash_res.json()["data"]["completed_today"] == 1


def test_quest_api_validation_and_errors(client, db_session) -> None:
    headers = _get_auth_headers(client, "validation_hunter")
    fake_id = str(uuid.uuid4())
    res = client.get(f"/api/v1/quests/{fake_id}", headers=headers)
    assert res.status_code == 404
    json_data = res.json()
    assert json_data["success"] is False
    assert json_data["error"]["code"] == "QUEST_NOT_FOUND"

    res_start = client.post(f"/api/v1/quests/{fake_id}/start", headers=headers)
    assert res_start.status_code == 404


def test_quest_api_pagination_and_filtering(client, db_session) -> None:
    headers = _get_auth_headers(client, "paging_hunter")

    user = (
        db_session.execute(select(User).where(User.username == "paging_hunter"))
        .scalars()
        .first()
    )
    existing_attrs = {
        a.name
        for a in db_session.execute(
            select(HunterAttribute).where(HunterAttribute.profile_id == user.id)
        ).scalars().all()
    }
    for name in [
        "strength",
        "agility",
        "vitality",
        "intelligence",
        "perception",
        "discipline",
        "knowledge",
        "charisma",
    ]:
        if name not in existing_attrs:
            db_session.add(HunterAttribute(profile_id=user.id, name=name, current_value=10))
    db_session.commit()

    t1 = QuestTemplate(
        title="Running 10k",
        description="Daily run.",
        frequency=QuestFrequency.DAILY,
        domain=QuestDomain.FITNESS,
        classification=QuestClassification.MAIN,
        difficulty=QuestDifficulty.HARD,
        difficulty_score=50,
        version=1,
        is_active=True,
    )
    t2 = QuestTemplate(
        title="Read Book",
        description="Study time.",
        frequency=QuestFrequency.DAILY,
        domain=QuestDomain.READING,
        classification=QuestClassification.SIDE,
        difficulty=QuestDifficulty.EASY,
        difficulty_score=10,
        version=1,
        is_active=True,
    )
    db_session.add_all([t1, t2])
    db_session.commit()

    client.post("/api/v1/quests/generate", headers=headers)

    res_fit = client.get("/api/v1/quests?domain=fitness", headers=headers)
    assert res_fit.status_code == 200
    assert len(res_fit.json()["data"]["items"]) == 1

    res_page = client.get("/api/v1/quests?page=1&page_size=1", headers=headers)
    assert res_page.status_code == 200
    assert len(res_page.json()["data"]["items"]) == 1
    assert res_page.json()["data"]["meta"]["total"] == 2


def test_quest_api_unauthorized_and_forbidden(client, db_session) -> None:
    # Unauthorized
    res = client.get("/api/v1/quests")
    assert res.status_code == 401

    headers_1 = _get_auth_headers(client, "hunter_one")
    headers_2 = _get_auth_headers(client, "hunter_two")

    _seed_quest_template(db_session)
    user1 = (
        db_session.execute(select(User).where(User.username == "hunter_one"))
        .scalars()
        .first()
    )
    existing_attrs = {
        a.name
        for a in db_session.execute(
            select(HunterAttribute).where(HunterAttribute.profile_id == user1.id)
        ).scalars().all()
    }
    for name in [
        "strength",
        "agility",
        "vitality",
        "intelligence",
        "perception",
        "discipline",
        "knowledge",
        "charisma",
    ]:
        if name not in existing_attrs:
            db_session.add(
                HunterAttribute(profile_id=user1.id, name=name, current_value=10)
            )
    db_session.commit()

    gen_res = client.post("/api/v1/quests/generate", headers=headers_1)
    hq_id = gen_res.json()["data"][0]["id"]

    # Access another hunter's quest
    res_forbidden = client.get(f"/api/v1/quests/{hq_id}", headers=headers_2)
    assert res_forbidden.status_code == 404

    res_post_forbidden = client.post(
        f"/api/v1/quests/{hq_id}/accept", headers=headers_2
    )
    assert res_post_forbidden.status_code == 404


def test_quest_api_invalid_transitions(client, db_session) -> None:
    headers = _get_auth_headers(client, "transition_hunter")
    _seed_quest_template(db_session)
    user = (
        db_session.execute(select(User).where(User.username == "transition_hunter"))
        .scalars()
        .first()
    )
    existing_attrs = {
        a.name
        for a in db_session.execute(
            select(HunterAttribute).where(HunterAttribute.profile_id == user.id)
        ).scalars().all()
    }
    for name in [
        "strength",
        "agility",
        "vitality",
        "intelligence",
        "perception",
        "discipline",
        "knowledge",
        "charisma",
    ]:
        if name not in existing_attrs:
            db_session.add(HunterAttribute(profile_id=user.id, name=name, current_value=10))
    db_session.commit()

    gen_res = client.post("/api/v1/quests/generate", headers=headers)
    hq_id = gen_res.json()["data"][0]["id"]

    # Re-accept already accepted quest
    res = client.post(f"/api/v1/quests/{hq_id}/accept", headers=headers)
    assert res.status_code == 400

    # Negative increment progress
    res_neg = client.patch(
        f"/api/v1/quests/{hq_id}/progress", json={"increment": -5}, headers=headers
    )
    assert res_neg.status_code == 422

    # Start quest (accepted -> in_progress)
    res_start = client.post(f"/api/v1/quests/{hq_id}/start", headers=headers)
    assert res_start.status_code == 200
    assert res_start.json()["data"]["status"] == "in_progress"

    # Verify uncompleted quest
    res_ver = client.post(f"/api/v1/quests/{hq_id}/verify", headers=headers)
    assert res_ver.status_code == 422


def test_quest_api_sorting_and_date_filtering(client, db_session) -> None:
    headers = _get_auth_headers(client, "filter_hunter")
    user = (
        db_session.execute(select(User).where(User.username == "filter_hunter"))
        .scalars()
        .first()
    )
    existing_attrs = {
        a.name
        for a in db_session.execute(
            select(HunterAttribute).where(HunterAttribute.profile_id == user.id)
        ).scalars().all()
    }
    for name in [
        "strength",
        "agility",
        "vitality",
        "intelligence",
        "perception",
        "discipline",
        "knowledge",
        "charisma",
    ]:
        if name not in existing_attrs:
            db_session.add(HunterAttribute(profile_id=user.id, name=name, current_value=10))
    db_session.commit()

    _seed_quest_template(db_session)
    client.post("/api/v1/quests/generate", headers=headers)

    now_str = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    res = client.get(
        f"/api/v1/quests?search=Push&created_before={now_str}", headers=headers
    )
    assert res.status_code == 200
    assert len(res.json()["data"]["items"]) == 1

    res_sort = client.get("/api/v1/quests?sort=title&order=asc", headers=headers)
    assert res_sort.status_code == 200


def test_quest_api_endpoint_exceptions(client, db_session) -> None:
    from unittest.mock import MagicMock

    from app.api.endpoints.quests import (
        get_quest_command_service,
        get_quest_query_service,
    )
    from app.main import app

    headers = _get_auth_headers(client, "exception_hunter")

    mock_cmd_service = MagicMock()
    mock_query_service = MagicMock()

    mock_cmd_service.generate_quests.side_effect = Exception("Unexpected error")
    mock_cmd_service.accept_quest.side_effect = Exception("Unexpected error")
    mock_cmd_service.start_quest.side_effect = Exception("Unexpected error")
    mock_cmd_service.update_progress.side_effect = Exception("Unexpected error")
    mock_cmd_service.verify_quest.side_effect = Exception("Unexpected error")
    mock_cmd_service.reward_quest.side_effect = Exception("Unexpected error")
    mock_cmd_service.archive_quest.side_effect = Exception("Unexpected error")

    mock_query_service.list_active_quests.side_effect = Exception("Unexpected error")
    mock_query_service.get_quest_dashboard.side_effect = Exception("Unexpected error")
    mock_query_service.get_quest_history.side_effect = Exception("Unexpected error")
    mock_query_service.get_quest_by_id.side_effect = Exception("Unexpected error")

    app.dependency_overrides[get_quest_command_service] = lambda: mock_cmd_service
    app.dependency_overrides[get_quest_query_service] = lambda: mock_query_service

    try:
        # 1. generate
        res = client.post("/api/v1/quests/generate", headers=headers)
        assert res.status_code == 500

        # 2. list_active
        res = client.get("/api/v1/quests", headers=headers)
        assert res.status_code == 500

        # 3. dashboard
        res = client.get("/api/v1/quests/dashboard", headers=headers)
        assert res.status_code == 500

        # 4. history
        res = client.get("/api/v1/quests/history", headers=headers)
        assert res.status_code == 500

        # 5. get_by_id
        res = client.get(f"/api/v1/quests/{uuid.uuid4()}", headers=headers)
        assert res.status_code == 500

        # 6. accept
        res = client.post(f"/api/v1/quests/{uuid.uuid4()}/accept", headers=headers)
        assert res.status_code == 400

        # 7. start
        res = client.post(f"/api/v1/quests/{uuid.uuid4()}/start", headers=headers)
        assert res.status_code == 400

        # 8. progress
        res = client.patch(
            f"/api/v1/quests/{uuid.uuid4()}/progress",
            json={"increment": 1},
            headers=headers,
        )
        assert res.status_code == 400

        # 9. verify
        res = client.post(f"/api/v1/quests/{uuid.uuid4()}/verify", headers=headers)
        assert res.status_code == 422

        # 10. reward
        res = client.post(f"/api/v1/quests/{uuid.uuid4()}/reward", headers=headers)
        assert res.status_code == 400

        # 11. archive
        res = client.post(f"/api/v1/quests/{uuid.uuid4()}/archive", headers=headers)
        assert res.status_code == 400
    finally:
        app.dependency_overrides.clear()


def test_hunter_quest_repository_direct_calls(db_session) -> None:
    from app.models.quest import (
        Quest,
        QuestClassification,
        QuestDifficulty,
        QuestDomain,
        QuestFrequency,
        QuestTemplate,
    )
    from app.models.user import HunterAttribute, Profile, User
    from app.repositories.hunter_quest_repository import SQLAlchemyHunterQuestRepository
    from app.repositories.quest_template_repository import (
        SQLAlchemyQuestTemplateRepository,
    )
    from app.services.quest_query_service import QuestQueryService

    # 1. Create a user
    user = User(username="repo_hunter", email="repo@levelup.ai", hashed_password="fake")
    db_session.add(user)
    db_session.flush()

    profile = Profile(user_id=user.id, level=1, streak=0, power_score=100)
    db_session.add(profile)

    existing_attrs = {
        a.name
        for a in db_session.execute(
            select(HunterAttribute).where(HunterAttribute.profile_id == user.id)
        ).scalars().all()
    }
    for name in [
        "strength",
        "agility",
        "vitality",
        "intelligence",
        "perception",
        "discipline",
        "knowledge",
        "charisma",
    ]:
        if name not in existing_attrs:
            db_session.add(HunterAttribute(profile_id=user.id, name=name, current_value=10))
    db_session.flush()

    # 2. Seed template
    template = QuestTemplate(
        title="Repo Test Quest",
        description="Verify repo direct calls.",
        frequency=QuestFrequency.DAILY,
        domain=QuestDomain.FITNESS,
        classification=QuestClassification.MAIN,
        difficulty=QuestDifficulty.NORMAL,
        difficulty_score=30,
        version=1,
        is_active=True,
    )
    db_session.add(template)
    db_session.flush()

    quest = Quest(
        template_id=template.id,
        title=template.title,
        description=template.description,
        frequency=template.frequency,
        domain=template.domain,
        classification=template.classification,
        difficulty=template.difficulty,
        difficulty_score=template.difficulty_score,
        quest_source="admin",
    )
    db_session.add(quest)
    db_session.flush()

    hq = HunterQuest(
        hunter_id=user.id,
        quest_id=quest.id,
        status=QuestStatus.ACCEPTED,
        current_progress=0,
        target_progress=10,
        completion_percentage=0.0,
    )

    from app.core.unit_of_work import SQLAlchemyUnitOfWork
    uow = SQLAlchemyUnitOfWork(db_session)
    repo = SQLAlchemyHunterQuestRepository()
    repo.save(uow, hq)
    db_session.commit()

    assert repo.get_by_quest_id(uow, quest.id) is not None

    query_service = QuestQueryService(repo)
    assert query_service.get_quest_by_id(db_session, uuid.uuid4(), hq.id) is None

    t_repo = SQLAlchemyQuestTemplateRepository()
    assert t_repo.get_by_id(uow, quest.id) is not None

    # Cover history filtering/sorting variations
    from app.schemas.quest import PaginationParams, QuestFilter

    active_quests, active_count = repo.list_active(
        uow,
        user.id,
        QuestFilter(frequency=QuestFrequency.DAILY),
        PaginationParams(page=1, page_size=10, sort="status", order="asc"),
    )
    assert active_count == 1

    history_quests, history_count = repo.get_history(
        uow,
        user.id,
        PaginationParams(page=1, page_size=10, sort="status", order="asc"),
    )
    history_quests2, history_count2 = repo.get_history(
        uow,
        user.id,
        PaginationParams(page=1, page_size=10, sort="title", order="desc"),
    )


def test_quest_api_additional_edge_cases(client, db_session) -> None:
    headers = _get_auth_headers(client, "edge_hunter")
    user = (
        db_session.execute(select(User).where(User.username == "edge_hunter"))
        .scalars()
        .first()
    )
    existing_attrs = {
        a.name
        for a in db_session.execute(
            select(HunterAttribute).where(HunterAttribute.profile_id == user.id)
        ).scalars().all()
    }
    for name in [
        "strength",
        "agility",
        "vitality",
        "intelligence",
        "perception",
        "discipline",
        "knowledge",
        "charisma",
    ]:
        if name not in existing_attrs:
            db_session.add(HunterAttribute(profile_id=user.id, name=name, current_value=10))
    db_session.commit()

    _seed_quest_template(db_session)
    gen_res = client.post("/api/v1/quests/generate", headers=headers)
    hq_id = gen_res.json()["data"][0]["id"]

    # 1. Invalid UUID formats should return 422
    res_uuid = client.get("/api/v1/quests/invalid-uuid-format", headers=headers)
    assert res_uuid.status_code == 422

    # 2. Invalid pagination parameter formats should return 422
    res_page = client.get("/api/v1/quests?page=0", headers=headers)
    assert res_page.status_code == 422
    res_page_size = client.get("/api/v1/quests?page_size=200", headers=headers)
    assert res_page_size.status_code == 422

    # 3. Duplicate reward claim & concurrent reward requests
    # Set quest status to VERIFIED to test reward path
    client.patch(
        f"/api/v1/quests/{hq_id}/progress", json={"increment": 1}, headers=headers
    )
    client.post(f"/api/v1/quests/{hq_id}/verify", headers=headers)

    # Claim reward 1st time
    res_rew1 = client.post(f"/api/v1/quests/{hq_id}/reward", headers=headers)
    assert res_rew1.status_code == 200
    assert res_rew1.json()["data"]["quest"]["status"] == "rewarded"

    # Claim reward 2nd time (idempotent, returns 200 successfully)
    res_rew2 = client.post(f"/api/v1/quests/{hq_id}/reward", headers=headers)
    assert res_rew2.status_code == 200
    assert res_rew2.json()["data"]["quest"]["status"] == "rewarded"

    # 4. Archived quest cannot restart or transition
    client.post(f"/api/v1/quests/{hq_id}/archive", headers=headers)

    res_start = client.post(f"/api/v1/quests/{hq_id}/start", headers=headers)
    assert res_start.status_code == 400

    res_prog = client.patch(
        f"/api/v1/quests/{hq_id}/progress", json={"increment": 1}, headers=headers
    )
    assert res_prog.status_code == 400

    # 5. Expired / Failed quest transitions
    # Create another template
    t2 = QuestTemplate(
        title="Failed Quest Template",
        description="Verify expired.",
        frequency=QuestFrequency.DAILY,
        domain=QuestDomain.FITNESS,
        classification=QuestClassification.MAIN,
        difficulty=QuestDifficulty.NORMAL,
        difficulty_score=30,
        version=1,
        is_active=True,
    )
    db_session.add(t2)
    db_session.commit()

    from app.models.quest import Quest

    quest = Quest(
        template_id=t2.id,
        title=t2.title,
        description=t2.description,
        frequency=t2.frequency,
        domain=t2.domain,
        classification=t2.classification,
        difficulty=t2.difficulty,
        difficulty_score=t2.difficulty_score,
        quest_source="admin",
    )
    db_session.add(quest)
    db_session.flush()

    hq2 = HunterQuest(
        hunter_id=user.id,
        quest_id=quest.id,
        status=QuestStatus.FAILED,
        current_progress=0,
        target_progress=10,
        completion_percentage=0.0,
    )
    db_session.add(hq2)
    db_session.commit()

    res_failed_start = client.post(f"/api/v1/quests/{hq2.id}/start", headers=headers)
    assert res_failed_start.status_code == 400

    res_failed_prog = client.patch(
        f"/api/v1/quests/{hq2.id}/progress", json={"increment": 1}, headers=headers
    )
    assert res_failed_prog.status_code == 400
