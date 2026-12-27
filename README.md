# RAG-as-a-Service Backend

FastAPI service for accounts, projects, file uploads and chat. Data is in Supabase; Gemini writes the answers.

## Run locally

```bash
pip install -r requirements-dev.txt
uvicorn main:app --reload
pytest
```

The tests use a fake Supabase and a fake AI, so they need no keys.

## Environment variables

| Name | Needed | Purpose |
| --- | --- | --- |
| `SUPABASE_URL` | Yes | Your project's address |
| `SUPABASE_KEY` | Yes | The `service_role` or `sb_secret_...` key, never the public one |
| `GEMINI_API_KEY` | Yes | Embeddings and answers |
| `SENTRY_DSN` | No | Sends error alerts to Sentry |

Usage limits can also be changed this way. See `limits.py` for the names and defaults.
They are counted in memory, so they restart with the server and are per server process.

## Going live

1. Run `db/multi_user.sql` in the Supabase SQL editor and read its three checks.
2. Deploy, with `/health` as the health check path.
3. In Supabase, under Authentication, set the Site URL to the website's address. Email links open it.
4. Once the new version is live, run `db/hash_keys.sql`. It cannot be undone.
