"""A small in-memory stand-in for the parts of Supabase the backend uses."""

import base64
import itertools
import json
import time
from collections import Counter

import httpx

SERVICE_KEY = "SERVICE.KEY.x"


def encode(value: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")


class FakeSupabase:
    def __init__(self):
        self.reset()

    def reset(self):
        self.tables = {"api_keys": [], "documents": []}
        self.passwords = {}
        self.sessions = {}
        self.refresh_tokens = {}
        self.numbers = itertools.count(1)
        self.database_logins = Counter()
        self.reset_emails = []
        self.ignore_filter = False  # Imitates a badly written match_documents.
        self.down = False

    # Accounts

    def user(self, email):
        return {
            "id": f"uid-{email}",
            "aud": "authenticated",
            "role": "authenticated",
            "email": email,
            "app_metadata": {},
            "user_metadata": {},
            "created_at": "2026-01-01T00:00:00Z",
        }

    def new_session(self, email):
        number = next(self.numbers)
        payload = {"sub": email, "n": number, "exp": int(time.time()) + 3600}
        token = f"{encode({'alg': 'HS256', 'typ': 'JWT'})}.{encode(payload)}.c2ln"
        self.sessions[token] = email
        self.refresh_tokens[f"refresh-{number}"] = email
        return {
            "access_token": token,
            "refresh_token": f"refresh-{number}",
            "token_type": "bearer",
            "expires_in": 3600,
            "user": self.user(email),
        }

    def auth(self, request, path, body):
        def refuse(status, code, message):
            return httpx.Response(status, json={"code": code, "msg": message})

        if path == "signup":
            self.passwords[body["email"]] = body["password"]
            return httpx.Response(200, json=self.user(body["email"]))
        if path == "recover":
            self.reset_emails.append(body)
            return httpx.Response(200, json={})
        if path == "token" and request.url.params["grant_type"] == "refresh_token":
            email = self.refresh_tokens.pop(body["refresh_token"], None)
            if not email:
                return refuse(400, "refresh_token_not_found", "Invalid Refresh Token")
            return httpx.Response(200, json=self.new_session(email))
        if path == "token":
            if body["password"] == "unverified":
                return refuse(400, "email_not_confirmed", "Email not confirmed")
            if self.passwords.get(body["email"]) != body["password"]:
                return refuse(400, "invalid_credentials", "Invalid login credentials")
            return httpx.Response(200, json=self.new_session(body["email"]))
        if path == "user":
            email = self.sessions.get(request.headers["authorization"].removeprefix("Bearer "))
            if not email:
                return refuse(403, "bad_jwt", "token is expired")
            if request.method == "PUT":
                self.passwords[email] = body["password"]
            return httpx.Response(200, json=self.user(email))
        raise AssertionError(f"Unexpected auth call: {request.method} {path}")

    # Database

    @staticmethod
    def value(row, column):
        table, arrow, key = column.partition("->>")
        return (row.get(table) or {}).get(key) if arrow else row.get(column)

    def matches(self, row, params):
        for column, condition in params.items():
            if column in ("select", "limit", "offset", "order", "columns"):
                continue
            operator, _, expected = condition.partition(".")
            assert operator == "eq", f"Unexpected filter: {column}={condition}"
            if self.value(row, column) != expected:
                return False
        return True

    def table(self, request, name, body):
        rows, params = self.tables[name], request.url.params
        if request.method == "POST":
            new = body if isinstance(body, list) else [body]
            for row in new:
                row["created_at"] = f"2026-01-01T00:00:00.{next(self.numbers):06d}Z"
            rows.extend(new)
            return httpx.Response(201, json=new)
        found = [row for row in rows if self.matches(row, params)]
        if request.method == "PATCH":
            for row in found:
                row.update(body)
        if request.method == "DELETE":
            self.tables[name] = [row for row in rows if row not in found]
        if request.method == "HEAD":
            return httpx.Response(200, headers={"content-range": f"*/{len(found)}"})
        if "->>" in params.get("select", ""):
            alias, _, column = params["select"].partition(":")
            found = [{alias: self.value(row, column)} for row in found]
        start = int(params.get("offset", 0))
        return httpx.Response(200, json=found[start : start + int(params.get("limit", 1000))])

    def match_documents(self, body):
        return httpx.Response(
            200,
            json=[
                {**row, "similarity": 0.9}
                for row in self.tables["documents"]
                if self.ignore_filter
                or row["metadata"]["tenant_id"] == body["filter"]["tenant_id"]
            ][:3],
        )

    def handle(self, request: httpx.Request) -> httpx.Response:
        request.read()
        if self.down:
            response = httpx.Response(503, json={"message": "down"})
        else:
            body = json.loads(request.content) if request.content else None
            service, _, path = request.url.path.removeprefix("/").partition("/v1/")
            if service == "auth":
                response = self.auth(request, path, body)
            else:
                self.database_logins[request.headers["authorization"]] += 1
                if path == "rpc/match_documents":
                    response = self.match_documents(body)
                else:
                    response = self.table(request, path, body)
        response.request = request
        return response
