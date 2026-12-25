from pydantic import BaseModel


class UserCredentials(BaseModel):
    email: str
    password: str


class GenerateKeyRequest(BaseModel):
    project_name: str


class RefreshRequest(BaseModel):
    refresh_token: str


class ChatRequest(BaseModel):
    message: str
