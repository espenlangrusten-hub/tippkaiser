# Dagsrapport kl. 18 fra Supabase (pg_cron + pg_net)

Migrasjon `drizzle/0015_dagsrapport_cron.sql` lar databasen selv kalle Edge Function-ene som sender
dagsrapporten, i stedet for å være avhengig av GitHub Actions-schedule (som har kommet sent eller
uteblitt). GitHub-workflowen «Dagsrapport kl. 18» står uendret som **reserve**.

## Slik virker det

- Samme Supabase-prosjekt (`dommer`) har to apper med hvert sitt skjema og hver sin funksjon:
  Quizkaiser (`tippkaiser`, funksjon `kaiser-api`) og Tippetuppen (`tippetuppen`, funksjon `api`).
  `cron` er global i databasen, så denne ene migrasjonen planlegger begge.
- To jobber: `dagsrapport-1600-utc` (`0,15 16 * * *`) og `dagsrapport-1700-utc` (`0,15 17 * * *`).
  pg_cron kjører i UTC. 18:00 Oslo er 17:00 UTC om vinteren og 16:00 UTC om sommeren.
- Begge jobbene kjører `select tippkaiser.call_daily_report()`. Funksjonen gjør bare noe når klokka i
  `Europe/Oslo` er 18. Den andre årstidens jobb returnerer 0 og gjør ingenting. Sommertid er dermed håndtert
  uten å røre jobbene.
- Hver jobb kjører også :15, som ett nytt forsøk hvis første kall feilet. Funksjonene har en
  claim-rad per Oslo-dag (`<skjema>.settings`, key `dailyReport`) og svarer `already-sent` ved gjentatte
  kall, så det blir aldri mer enn én rapport per app per dag.
- Kallet er `POST {base_url}/{kaiser-api|api}/report/daily` med `apikey` og `Authorization: Bearer <anon-nøkkel>`,
  nøyaktig som GitHub-workflowen. Ruten krever ingen ADMIN_KEY. Svaret er
  `{"ok":true,"sent":true}` eller `{"ok":true,"sent":false,"reason":"already-sent"|"too-early"}`.

## Vault-hemmeligheter Espen må opprette (ikke i repoet)

Opprettes én gang i Supabase Dashboard → SQL Editor (prosjekt `dommer`). Verdiene limes inn der og skal
aldri committes:

```sql
select vault.create_secret('https://<prosjekt-ref>.supabase.co/functions/v1', 'daily_report_base_url',
                           'Base-URL til Edge Functions (uten /kaiser-api eller /api)');
select vault.create_secret('<anon/publishable-nøkkel>', 'daily_report_anon_key',
                           'Offentlig nøkkel som sendes som apikey og Bearer');
```

- `daily_report_base_url` = det samme som `NEXT_PUBLIC_API_URL` i GitHub, men uten siste segment
  (`/kaiser-api` eller `/api`).
- `daily_report_anon_key` = samme verdi som `NEXT_PUBLIC_SUPABASE_ANON_KEY`. Bruk ikke service_role-nøkkelen;
  ruten trenger den ikke.
- Mangler en av dem, feiler jobben høyt kl. 18 (`cron.job_run_details.status = 'failed'`, meldingen
  nevner navnene), og GitHub-reserven tar over.

Bytte verdi senere: `select vault.update_secret(id, '<ny verdi>') from vault.secrets where name = '...';`

## Rekkefølge ved utrulling

1. Opprett de to Vault-hemmelighetene (kan gjøres før eller etter merge).
2. Merge PR-en. Deploy-workflowen kjører `npm run db:migrate`, som oppretter funksjonen og planlegger jobbene.
   I CI-Postgres og PGlite finnes ikke pg_cron/pg_net, og migrasjonen hopper da over planleggingen (NOTICE).
3. Verifiser (under). Funksjonen tar tidspunktet som parameter (`call_daily_report(p_now)`), og gjør ingenting
   utenfor kl. 18 Oslo; et manuelt kall med et tidspunkt i 18-timen sender ekte kall til funksjonene (som uansett
   svarer `already-sent`/`too-early` hvis det ikke er på tide), så bruk det ikke som tørrkjøring.

## Verifisering

```sql
-- Er jobbene der?
select jobid, jobname, schedule, active from cron.job where jobname like 'dagsrapport-%';

-- Siste kjøringer (kjøretid er UTC)
select jobid, status, return_message, start_time, end_time
from cron.job_run_details
where jobid in (select jobid from cron.job where jobname like 'dagsrapport-%')
order by start_time desc limit 10;

-- HTTP-svar fra funksjonene. pg_net beholder svar i 6 timer, så sjekk samme kveld.
select id, status_code, content, timed_out, error_msg, created
from net._http_response
where created > now() - interval '6 hours'
order by created desc;

-- Er dagens rapport claimet og sendt?
select 'quizkaiser' as app, value from tippkaiser.settings where key = 'dailyReport'
union all
select 'tippetuppen', value from tippetuppen.settings where key = 'dailyReport';
```

Forventet kl. 18 Oslo: `status = 'succeeded'` på riktig jobb, to rader i `net._http_response` med 200 og
`"sent":true` (andre kall :15 gir `already-sent`), og `value` med `day` = dagens dato og `sentAt` satt.
På den andre årstidens jobb er `status = 'succeeded'` uten nye rader i `net._http_response`.

## Slå av / rydde opp

```sql
select cron.unschedule('dagsrapport-1600-utc');
select cron.unschedule('dagsrapport-1700-utc');
-- valgfritt: drop function "tippkaiser"."call_daily_report"(timestamptz);
```

## Testplan (før og etter merge)

1. CI: `npm run db:migrate` på vanlig Postgres 16 og PGlite går gjennom (planleggingen hoppes over).
2. Engangstest med stubber for `vault`, `net`: kall med 16:00 UTC vinter → 0 kall, 17:00 UTC vinter → 2 kall,
   16:00 UTC sommer → 2 kall, 17:00 UTC sommer → 0 kall, uten Vault-hemmeligheter → feil med tydelig melding.
   (Kjørt i PGlite da PR-en ble laget.)
3. Etter merge og Vault-oppsett: kontroller `cron.job` (to aktive jobber).
4. Første kveld kl. 18:00 Oslo: kjør verifiseringsspørringene over og sjekk at e-postene kom.
