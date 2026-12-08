# Dagsrapport kl. 18 fra Supabase (pg_cron + pg_net)

Migrasjon `drizzle/0015_dagsrapport_cron.sql` lar databasen selv kalle Edge Function-ene som sender
dagsrapporten, i stedet for å være avhengig av GitHub Actions-schedule (som har kommet sent eller
uteblitt). GitHub-workflowen «Dagsrapport kl. 18» står uendret som **reserve**.

## Slik virker det

- Samme Supabase-prosjekt (`dommer`) har to apper med hvert sitt skjema og hver sin funksjon:
  Quizkaiser (`tippkaiser`, funksjon `kaiser-api`) og Tippetuppen (`tippetuppen`, funksjon `api`).
  `cron` er global i databasen, så denne ene migrasjonen planlegger begge.
- To jobber: `dagsrapport-1600-utc` (`0 16 * * *`) og `dagsrapport-1700-utc` (`0 17 * * *`).
  pg_cron kjører i UTC. 18:00 Oslo er 17:00 UTC om vinteren og 16:00 UTC om sommeren.
- Begge jobbene kjører `select tippkaiser.call_daily_report()`. Funksjonen gjør bare noe når klokka i
  `Europe/Oslo` er 18. Den andre årstidens jobb returnerer 0 og gjør ingenting. Sommertid er dermed håndtert
  uten å røre jobbene.
- Jobbene kjører bare én gang per UTC-time (:00). Det er bevisst ingen ekstra kjøring kl. :15: en claim uten
  `sentAt` kan overtas etter 10 minutter, så et nytt forsøk 15 minutter senere kunne gitt dobbel e-post.
  Feiler sendingen, er GitHub-reserven og manuell kjøring veien videre.
- Kallet er `POST {base_url}/{kaiser-api|api}/report/daily` med `apikey` og `Authorization: Bearer <anon-nøkkel>`,
  nøyaktig som GitHub-workflowen. Ruten krever ingen ADMIN_KEY. Svaret er
  `{"ok":true,"sent":true}` eller `{"ok":true,"sent":false,"reason":"already-sent"|"too-early"}`.

## Manuell kjøring med force (workflow_dispatch)

Workflowen «Dagsrapport kl. 18» har fått et valg `force` (boolean, standard `false`) ved manuell kjøring.

- `force=true` går bare forbi **tidssperren i workflowen** («mer enn 20 minutter for tidlig», og ventingen til
  18:00). Schedule-kjøringer har alltid `force=false` og oppfører seg som før.
- **Det virker bare samme dag etter kl. 18:00 Oslo.** Edge Function-en (`POST /report/daily`) har sin egen
  sperre og svarer `too-early` før kl. 18:00. Kjøres force før 18:00, prøver workflowen tre ganger, blir
  **rød**, og **ingenting sendes**.
- **Maks én rapport per dag gjelder fortsatt.** Funksjonen har en claim per Oslo-dag og svarer `already-sent`
  hvis dagens rapport alt er sendt. Workflowen godtar det som OK, også med force.
- Force er nyttig etter kl. 18:00 Oslo når GitHub-cronen ikke har kjørt eller kom for sent.

## Vault-hemmeligheter Espen må opprette (ikke i repoet)

Opprettes én gang i Supabase Dashboard → SQL Editor (prosjekt `dommer`). Verdiene limes inn der og skal
aldri committes. **De skal være opprettet FØR merge, og senest før kl. 18:00 Oslo.**

```sql
select vault.create_secret('https://<prosjekt-ref>.supabase.co/functions/v1', 'daily_report_base_url',
                           'Base-URL til Edge Functions (uten /kaiser-api eller /api)');
select vault.create_secret('<anon/publishable-nøkkel>', 'daily_report_anon_key',
                           'Offentlig nøkkel som sendes som apikey og Bearer');
```

- `daily_report_base_url` = det samme som `NEXT_PUBLIC_API_URL` i GitHub, men uten siste segment
  (`/kaiser-api` eller `/api`).
- `daily_report_anon_key` = samme verdi som `NEXT_PUBLIC_SUPABASE_ANON_KEY`, altså **anon-nøkkelen**.
  Bruk **ikke** service_role-nøkkelen; ruten trenger den ikke.
- Mangler en av dem, feiler jobben høyt kl. 18 (`cron.job_run_details.status = 'failed'`, meldingen
  nevner navnene), og GitHub-reserven tar over.

Bytte verdi senere: `select vault.update_secret(id, '<ny verdi>') from vault.secrets where name = '...';`

## Rekkefølge ved utrulling (Boss' rekkefølge)

1. **Slå på pg_cron og pg_net i Supabase Dashboard** (Database → Extensions) først. `postgres` er ikke
   superuser, så `CREATE EXTENSION` i migrasjonen kan feile og rulle tilbake hele migrasjonen. Migrasjonen
   oppretter derfor ingen utvidelser selv.
2. **Opprett `daily_report_base_url` og `daily_report_anon_key` i Vault**, med anon-nøkkelen, ikke
   service_role (se over). Før merge, og senest før kl. 18:00 Oslo.
3. **Merge.** Deploy-workflowen kjører `npm run db:migrate`, som oppretter funksjonen og planlegger jobbene.
4. **Sjekk straks at `cron.job` har 2 rader som heter `dagsrapport-%`:**
   ```sql
   select jobid, jobname, schedule, active from cron.job where jobname like 'dagsrapport-%';
   ```
   Er det færre enn 2, er jobbene ikke planlagt. Migrasjonen feiler nå høyt (EXCEPTION) hvis pg_cron/pg_net
   mangler i et miljø som har Vault, men sjekken er likevel obligatorisk.
5. **Rundt kl. 18:20 Oslo:** sjekk `cron.job_run_details`, `net._http_response` og claim-radene (under), og
   at **begge e-postene** (Quizkaiser og Tippetuppen) kom.

## Hva migrasjonen gjør når pg_cron eller pg_net mangler

| Miljø | pg_cron + pg_net | Vault | Resultat |
|---|---|---|---|
| Supabase, utvidelser slått på | finnes | finnes | Planlegger de to jobbene |
| Supabase, utvidelser ikke slått på | mangler | finnes | **EXCEPTION** – migrasjonen rulles tilbake og registreres ikke som kjørt |
| CI-Postgres 16 / PGlite | mangler | mangler | WARNING og hopp over – testene går gjennom |

Valget: et stille NOTICE-skip i Supabase kunne registrert migrasjonen som kjørt uten at jobbene fantes, og
ingen ville merket det før rapporten uteble. Derfor feiler migrasjonen høyt når Vault finnes (Supabase), mens
CI og PGlite, som verken har Vault eller pg_cron/pg_net, bare får en WARNING og hopper over planleggingen.
Migrasjonen kan kjøres på nytt etter at utvidelsene er slått på.

## Verifisering

```sql
-- Er jobbene der? (forventet: 2 rader, '0 16 * * *' og '0 17 * * *')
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

Forventet rundt kl. 18:20 Oslo: `status = 'succeeded'` på jobben som traff 18 Oslo, to rader i
`net._http_response` med 200 og `"sent":true`, og `value` med `day` = dagens dato og `sentAt` satt i begge
skjemaene. På den andre årstidens jobb er `status = 'succeeded'` uten nye rader i `net._http_response`.

Merk: funksjonen tar tidspunktet som parameter (`call_daily_report(p_now)`). Et manuelt kall med et tidspunkt i
18-timen sender ekte kall til funksjonene, så bruk det ikke som tørrkjøring.

## Slå av / rydde opp

```sql
select cron.unschedule('dagsrapport-1600-utc');
select cron.unschedule('dagsrapport-1700-utc');
-- valgfritt: drop function "tippkaiser"."call_daily_report"(timestamptz);
```

## Testplan (før og etter merge)

1. CI: `npm run db:migrate` på vanlig Postgres 16 og PGlite går gjennom (WARNING, planleggingen hoppes over).
2. Engangstest med stubber for `vault`, `net` og `cron` i PGlite:
   - CI/PGlite uten Vault og uten pg_cron/pg_net → WARNING, ingen jobber;
   - Vault installert, men pg_cron/pg_net mangler → EXCEPTION;
   - alle tre installert → to jobber med `0 16 * * *` og `0 17 * * *`; kjørt to ganger gir fortsatt to jobber;
   - timeguard: 16:00 UTC vinter → 0 kall, 17:00 UTC vinter → 2 kall, 16:00 UTC sommer → 2 kall,
     17:00 UTC sommer → 0 kall, 29.3 og 25.10 (sommertidsskiftene) → riktig jobb;
   - uten Vault-hemmeligheter → feil med tydelig melding.
3. Etter merge: kontroller `cron.job` (to aktive jobber) – trinn 4 over.
4. Første kveld rundt kl. 18:20 Oslo: kjør verifiseringsspørringene over og sjekk at begge e-postene kom.
