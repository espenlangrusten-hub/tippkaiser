-- Dagsrapporten kl. 18:00 Europe/Oslo fra selve databasen (pg_cron + pg_net).
--
-- Hvorfor: GitHub-cronene (15:50 / 16:50 / 20:50 UTC) har ikke kjørt til riktig tid. Her
-- kaller Postgres selv Edge Function-ene. Funksjonene tar maks én rapport per Oslo-dag
-- (claim i <schema>.settings, key 'dailyReport') og sender aldri før kl. 18:00. Jobbene kjører
-- bare én gang per UTC-time (:00), uten ekstra forsøk: en claim uten sentAt kan overtas etter
-- 10 minutter, så et nytt forsøk 15 minutter senere kunne gitt dobbel e-post.
-- GitHub-workflowen «Dagsrapport kl. 18» står uendret som reserve.
--
-- Sommertid: pg_cron kjører i UTC. 18:00 Oslo er 17:00 UTC om vinteren og 16:00 UTC om
-- sommeren, så to jobber (16:00 og 17:00 UTC) kaller tippkaiser.call_daily_report(), som
-- bare gjør noe når klokka i Europe/Oslo er 18. Den andre jobben gjør ingenting den dagen.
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
-- Planlegging.
-- pg_cron og pg_net slås på i Supabase Dashboard FØR merge (postgres er ikke superuser, så
-- CREATE EXTENSION her kan feile og rulle tilbake hele migrasjonen). Derfor opprettes ingen
-- utvidelser her; migrasjonen planlegger bare jobbene når tabellen cron.job og skjemaet net finnes.
--
-- Mangler pg_cron/pg_net:
--   * i et Supabase-miljø (Vault installert)          -> EXCEPTION, migrasjonen rulles tilbake
--                                                       og blir ikke registrert som kjørt;
--   * i CI-Postgres og PGlite (ingen Vault, ingen
--     pg_cron/pg_net)                                 -> WARNING og hopp over (testene går gjennom).
-- Et stille NOTICE-skip i Supabase kunne registrert migrasjonen uten jobber; det unngås her.
DO $$
DECLARE
  v_cron boolean := to_regclass('cron.job') IS NOT NULL;
  v_net  boolean := to_regnamespace('net') IS NOT NULL;
  v_vault boolean := to_regclass('vault.decrypted_secrets') IS NOT NULL;
BEGIN
  IF v_cron AND v_net THEN
    -- cron.schedule(jobbnavn, ...) oppdaterer en eksisterende jobb med samme navn, så dette kan kjøres på nytt.
    PERFORM cron.schedule('dagsrapport-1600-utc', '0 16 * * *', 'select "tippkaiser"."call_daily_report"()');
    PERFORM cron.schedule('dagsrapport-1700-utc', '0 17 * * *', 'select "tippkaiser"."call_daily_report"()');
  ELSIF v_vault THEN
    RAISE EXCEPTION 'Dagsrapport: pg_cron (%) eller pg_net (%) mangler. Slå dem på i Supabase Dashboard (Database -> Extensions) før denne migrasjonen kjøres.',
      CASE WHEN v_cron THEN 'ok' ELSE 'mangler' END,
      CASE WHEN v_net THEN 'ok' ELSE 'mangler' END;
  ELSE
    RAISE WARNING 'pg_cron/pg_net/Vault finnes ikke her (CI/PGlite); dagsrapport-jobbene er ikke planlagt';
  END IF;
END
$$;
