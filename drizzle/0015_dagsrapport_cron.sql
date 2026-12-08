-- Dagsrapporten kl. 18:00 Europe/Oslo fra selve databasen (pg_cron + pg_net).
--
-- Hvorfor: GitHub-cronene (15:50 / 16:50 / 20:50 UTC) har ikke kjørt til riktig tid. Her
-- kaller Postgres selv Edge Function-ene. Funksjonene tar maks én rapport per Oslo-dag
-- (claim i <schema>.settings, key 'dailyReport') og sender aldri før kl. 18:00, så ekstra
-- kall er ufarlige. GitHub-workflowen «Dagsrapport kl. 18» står uendret som reserve.
--
-- Sommertid: pg_cron kjører i UTC. 18:00 Oslo er 17:00 UTC om vinteren og 16:00 UTC om
-- sommeren, så to jobber (16:00 og 17:00 UTC) kaller tippkaiser.call_daily_report(), som
-- bare gjør noe når klokka i Europe/Oslo er 18. Den andre jobben gjør ingenting den dagen.
-- Hver jobb kjører også :15 som ett nytt forsøk hvis første kall feilet (Resend nede e.l.).
--
-- Hemmeligheter ligger i Supabase Vault, aldri her (se docs/DAGSRAPPORT-CRON.md):
--   daily_report_base_url   f.eks. https://<ref>.supabase.co/functions/v1
--   daily_report_anon_key   prosjektets anon/publishable-nøkkel (samme som NEXT_PUBLIC_SUPABASE_ANON_KEY)
--
-- Samme database brukes av Quizkaiser (tippkaiser, funksjon kaiser-api) og Tippetuppen
-- (tippetuppen, funksjon api). cron er global i databasen, så én migrasjon dekker begge.

CREATE OR REPLACE FUNCTION "tippkaiser"."call_daily_report"(p_now timestamptz DEFAULT now())
RETURNS integer
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = ''
AS $$
DECLARE
  v_base text;
  v_key text;
  v_slug text;
  v_calls integer := 0;
BEGIN
  -- Bare kl. 18 i Oslo. Den andre årstidens jobb havner her og gjør ingenting.
  IF extract(hour FROM p_now AT TIME ZONE 'Europe/Oslo') <> 18 THEN
    RETURN 0;
  END IF;

  SELECT decrypted_secret INTO v_base FROM vault.decrypted_secrets WHERE name = 'daily_report_base_url' LIMIT 1;
  SELECT decrypted_secret INTO v_key FROM vault.decrypted_secrets WHERE name = 'daily_report_anon_key' LIMIT 1;
  IF coalesce(v_base, '') = '' OR coalesce(v_key, '') = '' THEN
    -- Feiler høyt, slik at cron.job_run_details viser status = 'failed' og meldingen.
    RAISE EXCEPTION 'Dagsrapport: Vault-hemmelighetene daily_report_base_url og daily_report_anon_key må opprettes';
  END IF;

  FOREACH v_slug IN ARRAY ARRAY['kaiser-api', 'api'] LOOP
    PERFORM net.http_post(
      url := rtrim(v_base, '/') || '/' || v_slug || '/report/daily',
      body := '{}'::jsonb,
      headers := jsonb_build_object(
        'Content-Type', 'application/json',
        'apikey', v_key,
        'Authorization', 'Bearer ' || v_key
      ),
      timeout_milliseconds := 30000
    );
    v_calls := v_calls + 1;
  END LOOP;
  RETURN v_calls;
END;
$$;
--> statement-breakpoint
REVOKE ALL ON FUNCTION "tippkaiser"."call_daily_report"(timestamptz) FROM PUBLIC;
--> statement-breakpoint
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
    REVOKE ALL ON FUNCTION "tippkaiser"."call_daily_report"(timestamptz) FROM anon;
  END IF;
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
    REVOKE ALL ON FUNCTION "tippkaiser"."call_daily_report"(timestamptz) FROM authenticated;
  END IF;
END
$$;
--> statement-breakpoint
-- Planlegging. Hoppes over der pg_cron/pg_net/Vault ikke finnes (CI-Postgres, PGlite i tester).
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'pg_cron')
     OR NOT EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'pg_net')
     OR NOT EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'supabase_vault') THEN
    RAISE NOTICE 'pg_cron, pg_net eller supabase_vault finnes ikke her; dagsrapport-jobbene er ikke planlagt';
    RETURN;
  END IF;

  CREATE EXTENSION IF NOT EXISTS supabase_vault;
  CREATE EXTENSION IF NOT EXISTS pg_net WITH SCHEMA extensions;
  CREATE EXTENSION IF NOT EXISTS pg_cron WITH SCHEMA pg_catalog;

  -- cron.schedule(jobbnavn, ...) oppdaterer en eksisterende jobb med samme navn, så dette kan kjøres på nytt.
  PERFORM cron.schedule('dagsrapport-1600-utc', '0,15 16 * * *', 'select "tippkaiser"."call_daily_report"()');
  PERFORM cron.schedule('dagsrapport-1700-utc', '0,15 17 * * *', 'select "tippkaiser"."call_daily_report"()');
END
$$;
