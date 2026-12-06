"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { apiPost, apiBeacon } from "@/lib/api";
import { storedUser } from "@/lib/auth";
import { formatDateNo, osloDateKey } from "@/lib/dates";
import { SITE_URL } from "@/lib/site";
import { addRecord } from "@/lib/storage";
import {
  LEVELS,
  LEVEL_LABEL,
  MAX_DAY_POINTS,
  POINTS_PER_CORRECT,
  isWeihnachtsOpen,
  type WeihnachtsLevel,
  type WeihnachtsResponse,
} from "@/lib/weihnachts-special";
import s from "./WeihnachtsSpecial.module.css";

type Reply = WeihnachtsResponse | { ok: false; error: string };

export function WeihnachtsSpecialGame() {
  const [game, setGame] = useState<WeihnachtsResponse | null>(null);
  const [choice, setChoice] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [shareText, setShareText] = useState("");
  const [restart, setRestart] = useState(0);
  const [newDay, setNewDay] = useState(false);
  const [closed, setClosed] = useState(false);
  const pending = useRef(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const recorded = useRef("");

  useEffect(() => {
    let active = true;
    if (!isWeihnachtsOpen(osloDateKey())) {
      setClosed(true);
      return;
    }
    const user = storedUser();
    const key = `tt-weihnachts-attempt:${user?.id ?? "guest"}`;
    let attemptId: string | undefined;
    try { attemptId = localStorage.getItem(key) ?? undefined; } catch { /* optional */ }
    apiPost<Reply>("/weihnachts-special/start", { attemptId }).then((r) => {
      if (!active) return;
      if (!r.ok) {
        if (r.error === "closed") { setClosed(true); return; }
        setError(
          r.error === "no-round" ? "Die Weihnachtsrunde des Tages ist noch nicht bereit. Versuch es etwas später noch einmal."
          : r.error === "unauthorised" ? "Die Anmeldung ist abgelaufen. Melde dich erneut an, um zu spielen."
          : "Die Runde des Tages konnte nicht geöffnet werden.",
        );
        return;
      }
      try { localStorage.setItem(key, r.attemptId); } catch { /* optional */ }
      setGame(r); setError(""); setNewDay(false); setChoice(null);
      apiBeacon({ name: "game_start", game: "weihnachts-special" });
    }).catch(() => { if (active) setError("Keine Verbindung zur Weihnachtsrunde. Versuch es noch einmal."); });
    return () => { active = false; };
  }, [restart]);

  useEffect(() => {
    if (!game || !game.complete || recorded.current === game.attemptId) return;
    recorded.current = game.attemptId;
    addRecord("weihnachts-special", {
      date: game.date,
      won: game.points === MAX_DAY_POINTS,
      score: game.points,
      archive: false,
      completedAt: new Date().toISOString(),
    });
    apiBeacon({ name: "game_complete", game: "weihnachts-special", props: { score: game.points } });
  }, [game]);

  const act = useCallback(async (action: "select" | "answer" | "next" | "hub", level?: WeihnachtsLevel) => {
    if (!game || pending.current) return;
    pending.current = true; setBusy(true); setError("");
    try {
      const r = await apiPost<Reply>(`/weihnachts-special/${action}`, {
        attemptId: game.attemptId,
        ...(action === "select" || action === "answer" || action === "next" ? { level: level ?? game.current } : {}),
        ...(action === "answer" || action === "next" ? { index: game.index } : {}),
        ...(action === "answer" ? { option: choice } : {}),
      });
      if (!r.ok) {
        if (r.error === "day-changed") { setNewDay(true); setError("Ein neuer Tag hat begonnen. Öffne die Runde des Tages, um weiterzuspielen."); }
        else if (r.error === "closed") { setClosed(true); }
        else if (r.error === "unauthorised" || r.error === "not-found") setError("Die Anmeldung hat sich geändert. Öffne die Runde neu oder melde dich erneut an.");
        else setError("Die Antwort konnte nicht gespeichert werden. Versuch es noch einmal.");
        return;
      }
      setGame(r);
      setChoice(null);
      if (action === "next" || action === "select" || action === "hub") requestAnimationFrame(() => heading.current?.focus());
    } catch {
      setError("Die Verbindung wurde unterbrochen. Versuch es noch einmal – die Antwort zählt nur einmal.");
    } finally {
      pending.current = false; setBusy(false);
    }
  }, [game, choice]);

  const share = async () => {
    if (!game) return;
    const text = `Weihnachts-Special #${game.number} · ${game.date}\n${LEVELS.map((level) => `${LEVEL_LABEL[level]}: ${game.levels[level].correct}/5`).join(" · ")}\n${game.points}/100 Punkte\n${SITE_URL}/weihnachts-special/`;
    try { await navigator.clipboard.writeText(text); setShareText("Ergebnis wurde kopiert!"); }
    catch { setShareText(text); }
  };

  const reveal = game?.phase === "reveal";
  const playing = !!game?.current && game.phase !== "done" && !game.complete;
  const last = game?.reveal;

  return (
    <div className={s.shell}>
      <div className={s.ribbon} aria-hidden="true" />
      <div className={s.flakes} aria-hidden="true" />
      <Link className={s.back} href="/">← Alle Spiele</Link>
      <div className={s.stage}>
        <header className={s.header}>
          <div>
            <p className={s.kicker}>X-Mas Special · 7.–31. Dezember</p>
            <h1>Weihnachts-<span>Special</span></h1>
            <p>Fünf leichte, fünf mittlere und fünf schwere Fragen. Die Punkte zählen in der Monatsliga.</p>
          </div>
          <span className={s.holly} aria-hidden="true" />
          <div className={s.score} aria-label={`${game?.points ?? 0} Punkte`}>
            <strong>{game?.points ?? 0}</strong>
            <span>PUNKTE</span>
          </div>
        </header>

        {closed && (
          <section className={s.closed}>
            <h2>Das Special ist geschlossen</h2>
            <p>Das Weihnachts-Special läuft vom 7. bis zum 31. Dezember 2026. Außerhalb dieses Zeitraums bleibt es unsichtbar auf der Startseite.</p>
            <Link className={s.primary} href="/" style={{ marginTop: 22, maxWidth: 280 }}>Zur Startseite</Link>
          </section>
        )}

        {!closed && !game && !error && (
          <div className={s.loading} role="status">
            <span className={s.badge}>RUNDE DES TAGES</span>
            <h2>Die fünfzehn Weihnachtsfragen werden geladen …</h2>
            <div /><div /><div />
          </div>
        )}

        {error && (
          <div className={s.error} role="alert">
            <p>{error}</p>
            <button onClick={() => { setGame(null); setError(""); setRestart((n) => n + 1); }}>{newDay ? "Runde des Tages öffnen" : "Runde neu öffnen"}</button>
            <Link href="/liga/#login">Anmelden</Link>
          </div>
        )}

        {game && !playing && !game.complete && (
          <section>
            <p className={s.badge}>RUNDE DES TAGES #{game.number} · {formatDateNo(game.date)}</p>
            <h2 ref={heading} tabIndex={-1} className={s.question}>Wähle den Schwierigkeitsgrad</h2>
            <div className={s.levels}>
              {LEVELS.map((level) => {
                const row = game.levels[level];
                return (
                  <button
                    key={level}
                    className={`${s.level} ${row.status === "done" ? s.done : row.status === "in_progress" ? s.inProgress : ""}`}
                    disabled={busy || newDay || row.status === "done"}
                    onClick={() => void act("select", level)}
                  >
                    <strong>{row.label}</strong>
                    <p>Fünf Fragen · {POINTS_PER_CORRECT[level]} Punkte je richtiger Antwort · höchstens {row.maxPoints} Punkte</p>
                    <small>
                      {row.status === "done" ? `Erledigt · ${row.correct}/5 · ${row.points} Punkte` : row.status === "in_progress" ? `Weiter spielen · ${row.answered}/5` : "Noch nicht gespielt"}
                    </small>
                  </button>
                );
              })}
            </div>
            <p className={s.note}>Du kannst alle drei Stufen am selben Tag spielen. Eine abgeschlossene Stufe lässt sich nicht wiederholen.</p>
            <details className={s.rules}>
              <summary>So wird gespielt</summary>
              <p>Jeden Tag gibt es fünfzehn neue Fußballfragen: fünf leichte (je 4 Punkte), fünf mittlere (je 6) und fünf schwere (je 10). Zusammen sind das höchstens 100 Ligapunkte.</p>
              <p>Melde dich vor dem Start an, damit die Punkte in der Monatsliga landen. Die Lösung erscheint nach jeder Antwort.</p>
            </details>
          </section>
        )}

        {game && playing && (
          <section className={s.panel} aria-busy={busy}>
            <div className={s.progress}>
              <span>{LEVEL_LABEL[game.current!].toUpperCase()} · FRAGE {game.index + 1} VON 5</span>
              <ol aria-label="Fortschritt">
                {[0, 1, 2, 3, 4].map((i) => {
                  const past = game.currentAnswers[i];
                  const cls = past ? (past.correct ? s.correctStep : s.wrongStep) : game.index === i ? s.activeStep : "";
                  return (
                    <li key={i} aria-current={game.index === i && !past ? "step" : undefined} className={cls}>
                      {past ? (past.correct ? "✓" : "×") : i + 1}
                    </li>
                  );
                })}
              </ol>
            </div>
            <div className={s.badge}>{LEVEL_LABEL[game.current!]} · FRAGE {game.index + 1} VON 5</div>
            <h2 ref={heading} tabIndex={-1} className={s.question}>{game.question?.prompt}</h2>
            <div className={s.options} role="group" aria-label="Antwortmöglichkeiten">
              {game.question?.options.map((option, i) => {
                const correct = reveal && game.reveal?.answerIndex === i;
                const wrong = reveal && last && last.option === i && !last.correct;
                return (
                  <button
                    key={i}
                    disabled={busy || reveal || newDay}
                    aria-pressed={!reveal && choice === i}
                    onClick={() => setChoice(i)}
                    className={`${s.option} ${choice === i && !reveal ? s.selected : ""} ${correct ? s.correct : ""} ${wrong ? s.wrong : ""}`}
                  >
                    <span className={s.letter}>{correct ? "✓" : wrong ? "×" : "ABCD"[i]}</span>
                    <span>{option}</span>
                  </button>
                );
              })}
            </div>
            {reveal && game.reveal ? (
              <div className={s.reveal} role="status">
                <div className={s.revealTitle}>
                  <strong>{game.reveal.correct ? "Richtig!" : "Richtige Antwort:"} {game.reveal.answer}</strong>
                  <b>{game.reveal.delta > 0 ? "+" : ""}{game.reveal.delta} Punkte</b>
                </div>
                <p>{game.reveal.fact}</p>
                <details>
                  <summary>Quelle ansehen</summary>
                  {game.reveal.sources.map((source) => <a key={source.url} href={source.url} target="_blank" rel="noreferrer">{source.title} ↗</a>)}
                </details>
                <button className={s.primary} disabled={busy || newDay} onClick={() => void act("next", game.current!)}>
                  {game.index === 4 ? "Zurück zur Auswahl" : "Nächste Frage"} →
                </button>
              </div>
            ) : (
              <>
                <button className={s.primary} disabled={choice === null || busy || newDay} onClick={() => void act("answer", game.current!)}>
                  {busy ? "Wird gespeichert …" : "Antwort festlegen"}
                </button>
                <p className={s.note}>{choice === null ? "Wähle zuerst eine Antwort" : `Richtig gibt ${POINTS_PER_CORRECT[game.current!]} Punkte.`}</p>
              </>
            )}
          </section>
        )}

        {game && game.complete && (
          <section className={s.results}>
            <span className={s.badge}>WEIHNACHTSRUNDE ERLEDIGT</span>
            <h2>{game.points === 100 ? "Volle Punktzahl!" : game.points >= 50 ? "Starke Runde!" : "Neue Fragen gibt es morgen!"}</h2>
            <div className={s.finalScore}>{game.points}<span>/100 Punkte</span></div>
            <p>{LEVELS.map((level) => `${LEVEL_LABEL[level]} ${game.levels[level].correct}/5`).join(" · ")}</p>
            <p className={s.rankNote}>{game.ranked ? "Die Punkte sind in der Monatsliga eingetragen." : "Du hast als Gast gespielt. Melde dich vor der nächsten Runde an, um Ligapunkte zu sammeln."}</p>
            <div className={s.recap}>
              {game.recap.map((q, i) => (
                <details key={`${q.level}-${i}`}>
                  <summary>
                    <span className={q.correct ? s.yes : s.no}>{q.correct ? "✓" : "×"}</span>
                    {LEVEL_LABEL[q.level]} · Frage {(i % 5) + 1}
                    <strong>{q.delta > 0 ? "+" : ""}{q.delta} p</strong>
                  </summary>
                  <p>{q.prompt}</p>
                  <b>{q.answer}</b>
                  <p>{q.fact}</p>
                </details>
              ))}
            </div>
            <button className={s.primary} onClick={() => void share()}>Ergebnis teilen ↗</button>
            {shareText && <p className={s.shareText} role="status">{shareText}</p>}
            <div className={s.resultLinks}><Link href="/liga/">Zur Monatsliga →</Link><Link href="/">Mehr Spiele →</Link></div>
            <p className={s.note}>Neue Fragen um 00:00 Uhr deutscher Zeit · bis 31. Dezember</p>
          </section>
        )}
      </div>
    </div>
  );
}
