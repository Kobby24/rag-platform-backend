-- Run once in the Supabase SQL editor. Safe to run again.
--
-- BEFORE running: SUPABASE_KEY on the backend must be the service_role (or
-- sb_secret_...) key. With the public (anon) key, the backend would lose access.

-- Only the backend may read or write these tables directly. There are no
-- policies on purpose: the backend's service key bypasses row level security.
alter table public.api_keys enable row level security;
alter table public.documents enable row level security;

-- Keep lookups fast as users and documents grow.
create index if not exists api_keys_user_id_idx on public.api_keys (user_id);
create index if not exists api_keys_key_string_idx on public.api_keys (key_string);
create index if not exists documents_tenant_id_idx on public.documents ((metadata ->> 'tenant_id'));

-- Check 1: both rows should say true.
-- Check 2: any policy listed here gives users direct access. Review it.
-- Check 3: the function body must use "filter", for example:
--          where metadata @> filter
select relname, relrowsecurity as row_level_security
from pg_class
where oid in ('public.api_keys'::regclass, 'public.documents'::regclass);

select tablename, policyname, roles, cmd, qual
from pg_policies
where schemaname = 'public' and tablename in ('api_keys', 'documents');

select pg_get_functiondef(oid) as match_documents
from pg_proc
where proname = 'match_documents';
