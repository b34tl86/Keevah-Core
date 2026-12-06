import { LiveStrip } from "@/features/live/LiveStrip";
import { PhoneTabBar } from "./PhoneTabBar";

/** The phone-only bottom chrome: the live strip above the tab bar. Loaded lazily by AppShell. */
export default function PhoneChrome() {
  return (
    <div className="fixed inset-x-0 bottom-0 z-30">
      <LiveStrip />
      <PhoneTabBar />
    </div>
  );
}
