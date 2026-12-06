"use client";

import { useEffect, useState, type ReactNode } from "react";
import { msUntilNextOsloMidnight, osloDateKey } from "@/lib/dates";
import { isWeihnachtsOpen } from "@/lib/weihnachts-special";

/** Client-only: the static export cannot know the visitor’s Berlin date at build time. */
export function useWeihnachtsSeason(): boolean {
  const [open, setOpen] = useState(false);

  useEffect(() => {
    let timer: number | undefined;
    const sync = () => {
      setOpen(isWeihnachtsOpen(osloDateKey()));
      timer = window.setTimeout(sync, msUntilNextOsloMidnight() + 50);
    };
    sync();
    return () => {
      if (timer) window.clearTimeout(timer);
    };
  }, []);

  return open;
}

/** Toggles `html.xmas-season` for the window 7–31 Dec (Europe/Berlin). */
export function WeihnachtsSeasonRoot() {
  const open = useWeihnachtsSeason();

  useEffect(() => {
    const root = document.documentElement;
    root.classList.toggle("xmas-season", open);
    return () => root.classList.remove("xmas-season");
  }, [open]);

  return null;
}

/** Ribbon + pixel snow for a relatively positioned hero or page heading. */
export function SeasonHeroDecor() {
  const open = useWeihnachtsSeason();
  if (!open) return null;
  return (
    <>
      <span className="xmas-ribbon" aria-hidden="true" />
      <span className="xmas-flakes" aria-hidden="true" />
    </>
  );
}

/** Same 9px uppercase kicker, with a seasonal middle word during the special. */
export function SeasonEyebrow({
  className,
  tail,
  children,
}: {
  className?: string;
  tail: string;
  children?: ReactNode;
}) {
  const xmas = useWeihnachtsSeason();
  return (
    <p className={className}>
      Fußballwissen <span>•</span> {xmas ? "Weihnachtszeit" : "Jeden Tag"} <span>•</span> {tail}
      {children}
    </p>
  );
}
