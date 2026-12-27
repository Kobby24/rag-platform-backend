-- Replaces stored API keys with hashes, so a leaked database does not leak keys.
-- Existing keys keep working. Safe to run again.
--
-- Run AFTER the backend that supports hashed keys is live. The old backend
-- would reject every key. This cannot be undone: nobody can look a key up
-- afterwards, so users who did not save theirs need "Replace key".
update public.api_keys
set key_string = 'sha256:' || encode(sha256(convert_to(key_string, 'UTF8')), 'hex')
where key_string like 'sk_live_%';

-- Should say 0.
select count(*) as keys_still_readable
from public.api_keys
where key_string like 'sk_live_%';
