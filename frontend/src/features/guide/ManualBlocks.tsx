// A manual section's blocks as React elements (#62). Never HTML: every word is a text node, so a "<img onerror>" in
// the manual prints as those characters. A link is a dashboard page ("/…") or an https:// address; anything else is
// its words alone, whatever the server sent.
import type { ReactNode } from "react";
import { Link } from "react-router";
import type { Block, Inline } from "./guide-api";

/** The same test as the server's safe_href (guide_blocks.py): a page of the dashboard, or an https address. */
const LOCAL_HREF = /^\/(?![/\\])[^\s<>"'`\\]*$/;
const WEB_HREF = /^https:\/\/[A-Za-z0-9.-]+(?::\d{1,5})?(?:[/?#][^\s<>"'`\\]*)?$/;

const LINK =
  "rounded-sm text-tone-info-fg underline underline-offset-4 outline-none hover:no-underline focus-visible:ring-3 focus-visible:ring-ring/50";

function InlineRun({ inline }: { inline: Inline }) {
  let node: ReactNode = inline.text;
  if (inline.code) {
    node = <code className="rounded-sm bg-muted px-1 py-0.5 font-mono text-[0.9em] break-words">{node}</code>;
  }
  if (inline.bold) node = <strong className="font-semibold">{node}</strong>;
  const href = inline.href;
  if (href && LOCAL_HREF.test(href)) {
    return (
      <Link to={href} className={LINK}>
        {node}
      </Link>
    );
  }
  if (href && WEB_HREF.test(href)) {
    return (
      <a href={href} target="_blank" rel="noopener noreferrer" className={LINK}>
        {node}
      </a>
    );
  }
  return <>{node}</>;
}

function Inlines({ inlines }: { inlines: Inline[] }) {
  return (
    <>
      {inlines.map((inline, i) => (
        <InlineRun key={i} inline={inline} />
      ))}
    </>
  );
}

/** Indent per depth, in logical units, so a right-to-left page indents from the right. */
const INDENT = ["", "ms-6", "ms-12", "ms-[4.5rem]", "ms-24"];

function ManualBlock({ block, tableLabel }: { block: Block; tableLabel: string }) {
  switch (block.type) {
    case "heading": {
      // The section's title is the h1 and the page has no h2 of its own: a heading inside a section is an h3, deeper ones h4.
      const Tag = block.level <= 4 ? "h3" : "h4";
      return <Tag className="mt-6 font-heading text-base font-semibold text-balance break-words">{block.text}</Tag>;
    }
    case "paragraph":
      return (
        <p className="min-w-0 leading-7 text-pretty break-words">
          <Inlines inlines={block.inlines} />
        </p>
      );
    case "list": {
      const Tag = block.ordered ? "ol" : "ul";
      const depth = Math.min(Math.max(block.depth, 0), INDENT.length - 1);
      return (
        <Tag
          start={block.ordered && block.start != null ? block.start : undefined}
          className={`${block.ordered ? "list-decimal" : "list-disc"} space-y-1.5 ps-6 leading-7 break-words ${depth > 0 ? "-mt-2 " : ""}${INDENT[depth]}`}
        >
          {block.items.map((item, i) => (
            <li key={i}>
              <Inlines inlines={item} />
            </li>
          ))}
        </Tag>
      );
    }
    case "table":
      return (
        <div
          className="overflow-x-auto rounded-lg border border-border outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
          tabIndex={0}
          role="region"
          aria-label={tableLabel}
        >
          <table className="w-full min-w-max border-collapse text-start text-sm">
            <thead className="bg-muted/50">
              <tr>
                {block.header.map((cell, i) => (
                  <th key={i} scope="col" className="border-b border-border px-3 py-2 text-start font-semibold">
                    <Inlines inlines={cell} />
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {block.rows.map((row, r) => (
                <tr key={r} className="border-b border-border last:border-b-0">
                  {row.map((cell, c) => (
                    <td key={c} className="max-w-[40ch] px-3 py-2 align-top break-words">
                      <Inlines inlines={cell} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    case "code":
      return (
        <pre
          tabIndex={0}
          className="overflow-x-auto rounded-lg border border-border bg-muted p-3 font-mono text-sm leading-6 text-foreground outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          <code>{block.text}</code>
        </pre>
      );
  }
}

export function ManualBlocks({ blocks }: { blocks: Block[] }) {
  // A table's label says which one it is: its number, and the heading it comes under.
  const labels = blocks.map((block, i) => {
    if (block.type !== "table") return "";
    const number = blocks.slice(0, i + 1).filter((b) => b.type === "table").length;
    const before = blocks.slice(0, i).reverse().find((b) => b.type === "heading");
    return before?.type === "heading" ? `Table ${number}: ${before.text}` : `Table ${number}`;
  });
  return (
    <div className="max-w-[70ch] min-w-0 space-y-4">
      {blocks.map((block, i) => (
        <ManualBlock key={i} block={block} tableLabel={labels[i] ?? ""} />
      ))}
    </div>
  );
}
