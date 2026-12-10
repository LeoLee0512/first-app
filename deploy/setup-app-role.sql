-- Run only in the dedicated CMS database, including on upgrades from v1.5.1.
BEGIN;
SET LOCAL search_path = pg_catalog;
SELECT pg_advisory_xact_lock(731405016);
SELECT 'CREATE ROLE cms_app LOGIN' WHERE NOT EXISTS
    (SELECT FROM pg_roles WHERE rolname = 'cms_app')
\gexec
ALTER ROLE cms_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_auth_members WHERE member = 'cms_app'::regrole) THEN
        RAISE EXCEPTION 'Unexpected cms_app role membership; inspect before upgrading';
    END IF;
END $$;
\password cms_app
GRANT CONNECT ON DATABASE cms TO cms_app;
GRANT USAGE, CREATE ON SCHEMA public TO cms_app;
-- Keep application migrations working on existing volumes. Leave unrelated objects alone.
SELECT format('ALTER TABLE public.%I OWNER TO cms_app', c.relname)
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relowner = 'cms'::regrole
  AND c.relname IN ('schema_migrations', 'roles', 'entitlements', 'subscription_plans',
    'users', 'sessions', 'user_entitlements', 'login_attempts', 'role_entitlements',
    'internal_access_grants', 'pinn_waitlist')
\gexec
COMMIT;
