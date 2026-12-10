// About Keevah (#62): what Keevah is, the first steps, what each page is for and what changed lately, on one page with
// a jump bar. Steps and cards for pages the person can't open are left out, and a section left empty goes too.
import {
  ArrowRightIcon,
  BookOpenIcon,
  CalendarCheckIcon,
  ChartColumnIcon,
  MessageCircleQuestionMarkIcon,
  MessageSquareIcon,
  PaletteIcon,
  PhoneIcon,
  RadioIcon,
  UserPlusIcon,
  UsersIcon,
  type LucideIcon,
} from "lucide-react";
import { useEffect, useState, type MouseEvent, type ReactNode } from "react";
import { Link } from "react-router";
import { cn } from "cn";
import { useUser } from "@/auth/auth";
import { ToneBadge } from "@/components/common/badges";
import { PageHeader } from "@/components/common/PageHeader";
import { Button } from "@/components/ui/button";
import { can } from "@/lib/capabilities";
import { TONE_CLASSES, type Tone } from "@/lib/status";
import { FEATURES, STEPS, visible, type Feature, type Step } from "./content";
import { MANUALS_PATH } from "./guide-api";
import releases from "./whats-new";
import { WhatsNew } from "./WhatsNew";

/** features.json names each card's icon; every name used there has its icon here (GuidePage.test.tsx checks). Only
 * these are bundled, not the whole icon set. */
const FEATURE_ICONS: Record<string, LucideIcon> = {
  radio: RadioIcon,
  phone: PhoneIcon,
  "message-square": MessageSquareIcon,
  "calendar-check": CalendarCheckIcon,
  "book-open": BookOpenIcon,
  users: UsersIcon,
  "chart-column": ChartColumnIcon,
  palette: PaletteIcon,
  "user-plus": UserPlusIcon,
};

/** The card tiles' tones (t1–t4 in features.json), as the badges' tone pairs. */
const TILE_TONES: Record<string, Tone> = { t1: "info", t2: "success", t3: "violet", t4: "warning" };

const STEP_COUNT = ["", "One step", "Two steps", "Three steps", "Four steps"];

/** A link in a step or card: 44 px tall on a phone. */
const pageLink =
  "inline-flex min-h-11 items-center gap-1 rounded-sm text-sm font-medium text-tone-info-fg underline-offset-4 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50 sm:min-h-8";

interface Section {
  id: string;
  /** The jump bar's word for it. */
  label: string;
}

export function GuidePage({ onAsk }: { onAsk?: () => void }) {
  const me = useUser();
  const steps = visible(STEPS, me);
  const features = visible(FEATURES, me);
  const sections: Section[] = [
    ...(steps.length ? [{ id: "start-here", label: "Start here" }] : []),
    ...(features.length ? [{ id: "what-you-can-do", label: "What you can do" }] : []),
    ...(releases.length ? [{ id: "whats-new", label: "What's new" }] : []),
  ];
  const [current, setCurrent] = useCurrentSection(sections.map((s) => s.id));

  return (
    <div data-guide-page className="min-w-0 max-w-5xl">
      <PageHeader
        title="About Keevah"
        description="Keevah answers your organisation's phone as an AI receptionist. It takes messages, books appointments, answers from what you've taught it, and puts callers through to the right person."
        aside={<ToneBadge tone="neutral">Version {__APP_VERSION__}</ToneBadge>}
        actions={
          <>
            <Button asChild variant="outline" className="min-h-11 sm:min-h-0">
              <Link to={MANUALS_PATH}>
                <BookOpenIcon data-icon="inline-start" aria-hidden="true" />
                Read the manuals
              </Link>
            </Button>
            {can(me, "guide.ask") && (
              <Button type="button" onClick={onAsk} className="min-h-11 sm:min-h-0">
                <MessageCircleQuestionMarkIcon data-icon="inline-start" aria-hidden="true" />
                Ask for help
              </Button>
            )}
          </>
        }
      />

      <nav
        aria-label="On this page"
        className="sticky top-14 z-10 -mx-4 mt-5 mb-7 flex overflow-x-auto border-b bg-background px-2 [scrollbar-width:none] sm:mx-0 sm:gap-1 sm:px-0"
      >
        {sections.map((s) => (
          <a
            key={s.id}
            href={`#${s.id}`}
            aria-current={current === s.id ? "location" : undefined}
            onClick={(event) => {
              jumpTo(event, s.id);
              setCurrent(s.id);
            }}
            className={cn(jumpLink, current === s.id && "text-foreground shadow-[inset_0_-3px_0_var(--wayfinding)]")}
          >
            {s.label}
          </a>
        ))}
        <Link to={MANUALS_PATH} className={jumpLink}>
          Manuals
        </Link>
      </nav>

      <div className="space-y-10">
        {steps.length > 0 && (
          <GuideSection id="start-here" title="Start here" lead={`${STEP_COUNT[steps.length] ?? `${steps.length} steps`} to a receptionist that works.`}>
            <ol className="grid grid-cols-1 divide-y divide-board-rule overflow-hidden rounded-lg border bg-card lg:grid-cols-none lg:auto-cols-fr lg:grid-flow-col lg:divide-x lg:divide-y-0">
              {steps.map((step, i) => (
                <StepItem key={step.id} step={step} n={i + 1} />
              ))}
            </ol>
            {steps.length < STEPS.length && (
              <p className="mt-3 text-xs text-muted-foreground">Steps you don't have access to are left out, so this list matches your role.</p>
            )}
          </GuideSection>
        )}

        {features.length > 0 && (
          <GuideSection id="what-you-can-do" title="What you can do with Keevah" lead="Each card opens the page. You only see what your role allows.">
            <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {features.map((feature) => (
                <FeatureCard key={feature.id} feature={feature} />
              ))}
            </ul>
          </GuideSection>
        )}

        {releases.length > 0 && (
          <GuideSection id="whats-new" title="What's new" lead="Changes in each release, newest first.">
            <WhatsNew releases={releases} updatesLink={me.is_super_admin} />
          </GuideSection>
        )}
      </div>
    </div>
  );
}

const jumpLink =
  "inline-flex min-h-11 shrink-0 items-center px-2 text-sm font-medium text-muted-foreground outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:ring-inset sm:px-3.5";

/** The link's own job (the address gets #id and the browser scrolls) plus focus, so the keyboard and a screen reader
 * carry on from the section, not from the bar. */
function jumpTo(event: MouseEvent<HTMLAnchorElement>, id: string) {
  if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  document.getElementById(id)?.focus({ preventScroll: true });
}

/** The section being read, for the jump bar's marker: the last one whose top has passed 40% of the way down the
 * screen. Worked out as the page scrolls (once a frame); the first until then. */
function useCurrentSection(ids: string[]) {
  const key = ids.join(" ");
  const [current, setCurrent] = useState<string | undefined>(ids[0]);
  useEffect(() => {
    const list = key.split(" ").filter(Boolean);
    let frame = 0;
    const update = () => {
      frame = 0;
      const line = window.innerHeight * 0.4;
      const passed = list.filter((id) => (document.getElementById(id)?.getBoundingClientRect().top ?? Infinity) <= line);
      setCurrent(passed.at(-1) ?? list[0]);
    };
    const onScroll = () => {
      if (!frame) frame = requestAnimationFrame(update);
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      window.removeEventListener("scroll", onScroll);
      cancelAnimationFrame(frame);
    };
  }, [key]);
  return [current, setCurrent] as const;
}

function GuideSection({ id, title, lead, children }: { id: string; title: string; lead: string; children: ReactNode }) {
  return (
    <section
      id={id}
      aria-labelledby={`${id}-title`}
      tabIndex={-1}
      // Clear of the sticky header (56 px) and jump bar when the browser scrolls here.
      className="scroll-mt-32 rounded-lg outline-none focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:ring-offset-4 focus-visible:ring-offset-background"
    >
      <h2 id={`${id}-title`} className="text-xl font-semibold tracking-[-0.01em]">
        {title}
      </h2>
      <p className="mt-1 mb-4 text-sm text-muted-foreground">{lead}</p>
      {children}
    </section>
  );
}

function StepItem({ step, n }: { step: Step; n: number }) {
  return (
    <li className="grid min-w-0 grid-cols-[2rem_minmax(0,1fr)] content-start gap-x-2.5 p-4 lg:grid-cols-1">
      <span
        aria-hidden="true"
        className="row-span-3 grid size-6 place-items-center rounded-full bg-primary text-xs font-semibold text-primary-foreground tabular-nums lg:row-span-1 lg:mb-2.5"
      >
        {n}
      </span>
      <h3 className="text-[0.9375rem] font-semibold">{step.title}</h3>
      <p className="mt-1 text-sm text-muted-foreground">{step.text}</p>
      <PageLink to={step.to}>{step.linkLabel}</PageLink>
    </li>
  );
}

function FeatureCard({ feature }: { feature: Feature }) {
  const Icon = FEATURE_ICONS[feature.icon];
  return (
    <li className="grid min-w-0 grid-cols-[2.25rem_minmax(0,1fr)] content-start gap-3 rounded-lg border bg-card p-3.5">
      <span
        aria-hidden="true"
        data-tile
        className={cn("grid size-9 place-items-center rounded-lg", TONE_CLASSES[TILE_TONES[feature.tone] ?? "neutral"])}
      >
        {Icon && <Icon className="size-4" />}
      </span>
      <div className="min-w-0">
        <h3 className="text-sm font-semibold">{feature.title}</h3>
        <p className="mt-0.5 text-sm text-muted-foreground">{feature.text}</p>
        <PageLink to={feature.to}>{feature.linkLabel}</PageLink>
      </div>
    </li>
  );
}

function PageLink({ to, children }: { to: string; children: ReactNode }) {
  return (
    <Link to={to} className={cn(pageLink, "mt-1 w-fit")}>
      {children}
      <ArrowRightIcon aria-hidden="true" className="size-3.5 rtl:rotate-180" />
    </Link>
  );
}
