"use client";

import { ReferenceArt } from "@/components/layout/ReferenceArt";
import { useSearchParams } from "next/navigation";
import { useGamePuzzle, GameSkeleton, GameUnavailable } from "@/components/GameLoader";
import { ManglerXiGame } from "@/components/mangler-xi/ManglerXiGame";
import type { MaskedPuzzle } from "@/lib/gameTypes";
import { formatDateNo } from "@/lib/dates";
import design from "@/components/mangler-xi/ManglerXi.module.css";
import { SeasonEyebrow, SeasonHeroDecor } from "@/components/layout/WeihnachtsSeason";

export function ManglerXiScreen() {
  const params = useSearchParams();
  const nrParam = params.get("nr");
  const nr = nrParam && /^\d+$/.test(nrParam) ? Number(nrParam) : null;
  const state = useGamePuzzle<MaskedPuzzle>("mangler-xi", nr);

  return (
    <div className={design.page}>
      <div className={`${design.pageHeading} season-surface`}><SeasonHeroDecor /><div className={design.headingArt}><ReferenceArt name="xiHero" /></div>
        <SeasonEyebrow className={design.eyebrow} tail="Fehlende Elf" />
        <h1 className={design.title}>
          Fehlende Elf{state.status === "ready" && state.isArchive && <span> #{state.puzzle.number}</span>}
        </h1>
        <p className={design.subtitle}>Welche Spieler fehlen in der Aufstellung? Finde die 11 richtigen Spieler und zeig, dass du Ahnung von Fußball hast.</p>
        {state.status === "ready" && (
          <p className={design.date}>{state.isArchive ? `Archiv · ${formatDateNo(state.puzzle.date)}` : formatDateNo(state.today)}</p>
        )}
      </div>
      <div className={design.gameArea}>
        {state.status === "loading" && <GameSkeleton />}
        {(state.status === "empty" || state.status === "error") && <GameUnavailable game="mangler-xi" kind={state.status} archive={nr !== null} />}
        {state.status === "ready" && <ManglerXiGame puzzle={state.puzzle} isArchive={state.isArchive} today={state.today} />}
      </div>
    </div>
  );
}
