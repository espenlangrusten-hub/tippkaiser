import type { Metadata } from "next";
import { WeihnachtsSpecialGame } from "./WeihnachtsSpecialGame";

export const metadata: Metadata = {
  title: "Weihnachts-Special – 15 Fußballfragen am Tag",
  description: "X-Mas Special auf Quizkaiser: täglich fünf leichte, fünf mittlere und fünf schwere Fußballfragen. Die Punkte zählen in der Liga. Vom 7. bis 31. Dezember 2026.",
  alternates: { canonical: "/weihnachts-special" },
};

export default function Page() {
  return <WeihnachtsSpecialGame />;
}
