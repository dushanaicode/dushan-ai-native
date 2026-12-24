// Original wrapper; dependency licenses and source references: ../SOURCES.md.
import { isValidElement, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import {
  type Components,
  defaultRehypePlugins,
  normalizeHtmlIndentation,
  Streamdown,
  type StreamdownProps,
} from "streamdown";
import { cn } from "@/lib/utils";
import { ScrollArea } from "./scroll-area";

export type RichTextProps = {
  content: string;
  className?: string;
};

const LEADING_HTML_TAG = /^<[a-zA-Z][a-zA-Z0-9-]*(?:[\s/][^>]*)?>/;

function isHtmlContent(trimmed: string): boolean {
  return LEADING_HTML_TAG.test(trimmed);
}

type HastNode = {
  type?: string;
  tagName?: string;
  properties?: Record<string, unknown>;
  children?: HastNode[];
};

function rewriteImageNodes(node: HastNode): void {
  if (!Array.isArray(node.children)) return;
  const next: HastNode[] = [];
  for (const child of node.children) {
    if (child.type === "element" && child.tagName === "source") {
      continue;
    }
    if (child.type === "element" && child.tagName === "img") {
      const alt =
        typeof child.properties?.alt === "string" ? child.properties.alt : "";
      next.push({
        type: "element",
        tagName: "rich-text-image",
        properties: alt ? { alt } : {},
        children: [],
      });
      continue;
    }
    rewriteImageNodes(child);
    next.push(child);
  }
  node.children = next;
}

function replaceImagesWithPlaceholders() {
  return (tree: HastNode) => {
    rewriteImageNodes(tree);
  };
}

function plainTextOf(value: ReactNode): string {
  if (typeof value === "string" || typeof value === "number") {
    return String(value);
  }
  if (Array.isArray(value)) {
    return value.map(plainTextOf).join("");
  }
  if (isValidElement<{ children?: ReactNode }>(value)) {
    return plainTextOf(value.props.children);
  }
  return "";
}

function ImagePlaceholder({ alt }: { alt?: unknown }) {
  const { t } = useTranslation();
  const label = typeof alt === "string" ? alt.trim() : "";
  return (
    <span
      data-slot="rich-text-image-placeholder"
      className="inline-flex items-center rounded-sm border border-border bg-muted px-2 py-0.5 text-xs text-muted-foreground"
    >
      {label
        ? t("kit.richText.imagePlaceholderWithAlt", { alt: label })
        : t("kit.richText.imagePlaceholder")}
    </span>
  );
}

const components: Components = {
  a: function StaticLink({ children, href }) {
    const trimmedHref = href?.trim() ?? "";
    const text = plainTextOf(children).trim();
    if (!trimmedHref) {
      return <span>{children}</span>;
    }
    if (!text) {
      return <span data-slot="rich-text-link">{trimmedHref}</span>;
    }
    if (text.replace(/\/$/, "") === trimmedHref.replace(/\/$/, "")) {
      return <span data-slot="rich-text-link">{children}</span>;
    }
    return (
      <span data-slot="rich-text-link">
        {children}{" "}
        <span className="text-muted-foreground">({trimmedHref})</span>
      </span>
    );
  },
  img: ({ alt }) => <ImagePlaceholder alt={alt} />,
  "rich-text-image": (props) => <ImagePlaceholder alt={props.alt} />,
  source: () => null,
  pre: ({ children }) => (
    <ScrollArea
      axis="both"
      className="max-h-100 rounded-md border border-border bg-muted p-panel"
    >
      <pre>{children}</pre>
    </ScrollArea>
  ),
  code: ({ children }) => <code>{children}</code>,
  inlineCode: ({ children }) => <code>{children}</code>,
  strong: ({ children }) => <strong>{children}</strong>,
  table: ({ children }) => (
    <ScrollArea axis="both" className="kit-stream-table">
      <table>{children}</table>
    </ScrollArea>
  ),
  thead: ({ children }) => <thead>{children}</thead>,
  tbody: ({ children }) => <tbody>{children}</tbody>,
  tr: ({ children }) => <tr>{children}</tr>,
  th: ({ children }) => <th>{children}</th>,
  td: ({ children }) => <td>{children}</td>,
};

type RehypePlugins = NonNullable<StreamdownProps["rehypePlugins"]>;

const hardenPlugin: RehypePlugins[number] = Array.isArray(
  defaultRehypePlugins.harden,
)
  ? [
      defaultRehypePlugins.harden[0],
      {
        ...(defaultRehypePlugins.harden[1] as Record<string, unknown>),
        linkBlockPolicy: "text-only",
      },
    ]
  : defaultRehypePlugins.harden;

const rehypePlugins: RehypePlugins = [
  defaultRehypePlugins.raw,
  defaultRehypePlugins.sanitize,
  replaceImagesWithPlaceholders,
  hardenPlugin,
];
const remarkPlugins: NonNullable<StreamdownProps["remarkPlugins"]> = [];
const remarkRehypeOptions = { allowDangerousHtml: true };
const linkSafety = { enabled: false };

export function RichText({ content, className }: RichTextProps) {
  const trimmed = content.trim();
  if (!isHtmlContent(trimmed)) {
    return (
      <div
        data-slot="rich-text"
        data-mode="plain"
        className={cn(
          "min-w-0 whitespace-pre-wrap break-words text-body leading-relaxed",
          className,
        )}
      >
        {content}
      </div>
    );
  }

  return (
    <div
      data-slot="rich-text"
      data-mode="html"
      className={cn("kit-stream-text", className)}
    >
      <Streamdown
        mode="static"
        animated={false}
        controls={false}
        linkSafety={linkSafety}
        remarkPlugins={remarkPlugins}
        rehypePlugins={rehypePlugins}
        remarkRehypeOptions={remarkRehypeOptions}
        components={components}
      >
        {normalizeHtmlIndentation(trimmed)}
      </Streamdown>
    </div>
  );
}
