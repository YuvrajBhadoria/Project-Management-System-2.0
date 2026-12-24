from src.data import userData
from src.models.Users import Users, UserLogin
from fastapi import HTTPException, status

def register(user):
    result = userData.register(user)

    if result == {"error": "email"}:
        return {"error": "Email already exists"}

    if result == {"error": "username"}:
        return {"error": "Username already exists"}

    return result


def login(user: UserLogin):
    return userData.login(user)


def serviceHealth():
    return userData.checkDbHealth()


def getUserById(user_id):
    return userData.getUserById(user_id)

def getMe(user_id):
    user = userData.getUserByIdForMe(user_id)

    if user is None:
        raise HTTPException(
            status_code=404,
            detail="User not found"
        )

    return user

def getUserByUsername(username):
    return userData.getUserByUsername(username)
