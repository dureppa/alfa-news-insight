def test_options_are_the_placeholder_lists(client):
    response = client.get("/api/options")

    assert response.status_code == 200
    assert response.json() == {
        "teams": [
            {"id": "team-1", "name": "Команда 1"},
            {"id": "team-2", "name": "Команда 2"},
        ],
        "directions": [
            {"id": "finance", "name": "Финансы"},
            {"id": "management", "name": "Руководство"},
            {"id": "risk", "name": "Риски"},
        ],
    }


def test_me_requires_a_session(client):
    response = client.get("/api/me")

    assert response.status_code == 401
    assert response.json() == {"error": "Нужно войти."}


def test_register_opens_a_session_and_keeps_team(client, register):
    response = register(email="  Olya@Example.com  ")

    assert response.status_code == 200
    user = response.json()
    assert user["email"] == "olya@example.com"
    assert user["teamName"] == "Команда 1"
    assert user["directionName"] == "Финансы"
    assert client.get("/api/me").json()["id"] == user["id"]


def test_register_rejects_a_duplicate_email_ignoring_case(client, register):
    register(email="olya@example.com")

    response = register(email="OLYA@example.com")

    assert response.status_code == 400
    assert response.json() == {"error": "Аккаунт с такой почтой уже есть. Войдите."}


def test_register_rejects_empty_fields_short_password_and_unknown_options(client, register):
    empty = register(name="  ", email="", password="")
    short = register(password="12345")
    unknown = register(teamId="other", directionId="finance")

    assert empty.json()["error"] == "Заполните имя, почту и пароль."
    assert short.json()["error"] == "Пароль должен быть не короче 6 символов."
    assert unknown.json()["error"] == "Выберите команду и направление из списка."
    assert client.get("/api/me").status_code == 401


def test_login_rejects_a_wrong_password_and_accepts_the_right_one(client, register):
    register()
    client.post("/api/logout")

    wrong = client.post("/api/login", json={"email": "olya@example.com", "password": "wrong1"})
    right = client.post("/api/login", json={"email": " Olya@example.com ", "password": "secret1"})

    assert wrong.status_code == 400
    assert wrong.json() == {"error": "Неверная почта или пароль."}
    assert right.status_code == 200
    assert right.json()["name"] == "Оля"


def test_logout_closes_the_session(client, register):
    register()

    response = client.post("/api/logout")

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert client.get("/api/me").status_code == 401
