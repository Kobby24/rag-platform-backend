from typing import Literal

from pydantic import BaseModel, Field


class UserCredentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(max_length=4000)


class ForgotPasswordRequest(BaseModel):
    email: str = Field(max_length=254)


class ResetPasswordRequest(BaseModel):
    access_token: str = Field(max_length=8000)
    refresh_token: str = Field(max_length=4000)
    password: str = Field(min_length=8, max_length=200)


class GenerateKeyRequest(BaseModel):
    project_name: str


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=8000)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    # Earlier messages in this conversation, oldest first.
    history: list[ChatTurn] = Field(default_factory=list, max_length=10)
