// Sonner 2.0.8 (MIT) wrapper, adapted from shadcn/ui's Sonner (shadcn-ui/ui d2fba50); semantic kit tokens.
import { CircleCheck, Info, OctagonX, TriangleAlert } from "lucide-react";
import type { CSSProperties } from "react";
import { useTranslation } from "react-i18next";
import { Toaster as Sonner, type ToasterProps } from "sonner";
import { cn } from "@/lib/utils";
import { APPEARANCE_LAYER_ORDER } from "../styles/layer-order";
import { Icon } from "./icon";
import { Spinner } from "./spinner";

// Sonner 运行时注入与静态 CSS 同归 components；已有层（含前置注释）不重复包装。
for (const style of document.head.querySelectorAll("style")) {
  const css = style.textContent;
  if (
    css.includes("data-sonner-toaster") &&
    !/^(?:\s|\/\*[\s\S]*?\*\/)*@layer\b/.test(css)
  ) {
    style.textContent = `${APPEARANCE_LAYER_ORDER}\n@layer components{${css}}`;
  }
}

export type { ToasterProps } from "sonner";

// 避开 h-13 顶栏并留出栈间距，复用现有尺寸变量，不写死像素。
const DEFAULT_OFFSET: ToasterProps["offset"] = {
  top: "calc(var(--spacing) * 13 + var(--stack-gap))",
};

export function Toaster({
  className,
  icons,
  style,
  toastOptions,
  ...props
}: ToasterProps) {
  const { t } = useTranslation();
  return (
    <Sonner
      theme="light"
      position="top-center"
      offset={DEFAULT_OFFSET}
      mobileOffset={DEFAULT_OFFSET}
      visibleToasts={3}
      containerAriaLabel={t("kit.toast.region")}
      customAriaLabel={props.containerAriaLabel ?? t("kit.toast.region")}
      {...props}
      className={cn("pointer-events-auto", className)}
      icons={{
        success: <CircleCheck className="size-4 text-success" />,
        info: <Info className="size-4 text-info" />,
        warning: <TriangleAlert className="size-4 text-warning" />,
        error: <OctagonX className="size-4 text-destructive" />,
        loading: <Spinner />,
        close: <Icon iconId="close" />,
        ...icons,
      }}
      style={
        {
          "--normal-bg": "var(--popover)",
          "--normal-text": "var(--popover-foreground)",
          "--normal-border": "var(--border)",
          "--border-radius": "var(--r-md)",
          ...style,
        } as CSSProperties
      }
      toastOptions={{
        closeButtonAriaLabel: t("kit.toast.close"),
        ...toastOptions,
        classNames: {
          ...toastOptions?.classNames,
          toast: cn(
            "font-sans text-body shadow-popover focus-visible:outline-none",
            "focus-visible:ring-2 focus-visible:ring-ring",
            toastOptions?.classNames?.toast,
          ),
          description: cn(
            "text-body text-muted-foreground",
            toastOptions?.classNames?.description,
          ),
          closeButton: cn(
            "static order-last size-control shrink-0 transform-none",
            "rounded-control border-0 bg-transparent text-popover-foreground",
            "hover:bg-accent hover:text-accent-foreground",
            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            "[&_svg]:pointer-events-none",
            toastOptions?.classNames?.closeButton,
          ),
          actionButton: cn(
            "h-control rounded-md text-body focus-visible:outline-none",
            "focus-visible:ring-2 focus-visible:ring-ring",
            toastOptions?.classNames?.actionButton,
          ),
          cancelButton: cn(
            "h-control rounded-md bg-secondary text-body",
            "text-secondary-foreground focus-visible:outline-none",
            "focus-visible:ring-2 focus-visible:ring-ring",
            toastOptions?.classNames?.cancelButton,
          ),
        },
      }}
    />
  );
}
