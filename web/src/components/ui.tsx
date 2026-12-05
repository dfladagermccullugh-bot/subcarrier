import { ChevronDown } from "lucide-react";
import type { ButtonHTMLAttributes, ReactNode, SelectHTMLAttributes } from "react";

export function Button({
  variant = "secondary",
  size = "md",
  className = "",
  type = "button",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger";
  size?: "md" | "sm" | "icon";
}) {
  const base =
    "pressable inline-flex items-center justify-center gap-2 rounded-lg font-medium select-none cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed whitespace-nowrap";
  const sizes = {
    md: "h-10 px-4 type-meta",
    sm: "h-8 px-4 type-meta",
    icon: "h-8 w-8 p-0 type-meta",
  };
  const variants = {
    primary: "bg-[#0b7c76] text-white hover:bg-[#086560]",
    secondary: "border border-[#c5ced4] bg-white text-[#1b2024] hover:bg-[#edf1f3] hover:border-[#8d98a0]",
    ghost: "bg-transparent text-[#40494f] hover:bg-[#edf1f3] hover:text-[#1b2024]",
    danger: "bg-[#b91c1c] text-white hover:bg-[#991b1b]",
  };
  return <button type={type} className={`${base} ${sizes[size]} ${variants[variant]} ${className}`} {...props} />;
}

export function SelectField({
  size = "md",
  className = "",
  children,
  ...props
}: Omit<SelectHTMLAttributes<HTMLSelectElement>, "size"> & {
  size?: "md" | "sm";
}) {
  const h = size === "md" ? "h-10 pl-4 pr-8" : "h-8 pl-3 pr-8";
  return (
    <div className={`relative inline-flex items-center ${className}`}>
      <select
        {...props}
        className={`pressable w-full appearance-none rounded-lg border border-[#c5ced4] bg-white ${h} type-meta text-[#1b2024] hover:border-[#8d98a0] cursor-pointer`}
      >
        {children}
      </select>
      <ChevronDown className="pointer-events-none absolute right-2 h-4 w-4 text-[#59636a]" aria-hidden="true" />
    </div>
  );
}

export function SegmentedControl<T extends string>({
  value,
  options,
  onChange,
  ariaLabel,
}: {
  value: T;
  options: readonly { value: T; label: string }[];
  onChange: (next: T) => void;
  ariaLabel?: string;
}) {
  return (
    <div
      role="group"
      aria-label={ariaLabel}
      className="inline-flex h-10 items-center gap-1 rounded-lg border border-[#e3e8ec] bg-[#f6f8f9] p-1"
    >
      {options.map((opt) => {
        const active = opt.value === value;
        return (
          <button
            key={opt.value}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(opt.value)}
            className={`pressable h-8 rounded-md px-3 type-meta cursor-pointer ${
              active
                ? "border border-[#e3e8ec] bg-white font-semibold text-[#1b2024]"
                : "text-[#59636a] hover:text-[#1b2024]"
            }`}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}

export function EmptyState({
  title,
  description,
  actionLabel,
  onAction,
  secondaryAction,
}: {
  title: string;
  description: string;
  actionLabel?: string;
  onAction?: () => void;
  secondaryAction?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center border-y border-[#e3e8ec] bg-[#f6f8f9]/60 px-6 py-12 text-center gap-4">
      <div className="space-y-2 max-w-md">
        <p className="type-body font-semibold text-[#1b2024]">{title}</p>
        <p className="type-meta text-[#59636a]">{description}</p>
      </div>
      {(actionLabel || secondaryAction) && (
        <div className="flex flex-wrap items-center justify-center gap-4 pt-2">
          {actionLabel && onAction && (
            <Button variant="primary" onClick={onAction}>
              {actionLabel}
            </Button>
          )}
          {secondaryAction}
        </div>
      )}
    </div>
  );
}

export function SkeletonBlock({ className = "" }: { className?: string }) {
  return <div aria-hidden="true" className={`rounded-lg bg-[#edf1f3] ${className}`} />;
}

export function HomeSkeleton() {
  return (
    <div className="grid grid-cols-1 gap-8 md:grid-cols-3" aria-label="Loading active signals">
      {[0, 1, 2].map((i) => (
        <div key={i} className="border-t border-[#e3e8ec] pt-6 space-y-4">
          <div className="flex items-center justify-between gap-4">
            <SkeletonBlock className="h-5 w-40" />
            <SkeletonBlock className="h-4 w-16" />
          </div>
          <SkeletonBlock className="h-4 w-full" />
          <SkeletonBlock className="h-4 w-4/5" />
          <div className="flex items-center justify-between pt-2">
            <SkeletonBlock className="h-4 w-28" />
            <SkeletonBlock className="h-8 w-20" />
          </div>
        </div>
      ))}
    </div>
  );
}

export function WatchesSkeleton() {
  return (
    <div className="divide-y divide-[#e3e8ec] border-y border-[#e3e8ec]" aria-label="Loading watches">
      {[0, 1, 2, 3].map((i) => (
        <div key={i} className="grid grid-cols-12 items-center gap-4 py-6">
          <SkeletonBlock className="col-span-1 h-6 w-11 rounded-full" />
          <div className="col-span-4 space-y-2">
            <SkeletonBlock className="h-5 w-48" />
            <SkeletonBlock className="h-4 w-32" />
          </div>
          <SkeletonBlock className="col-span-2 h-5 w-16" />
          <SkeletonBlock className="col-span-2 h-4 w-28" />
          <SkeletonBlock className="col-span-3 h-8 w-32 justify-self-end" />
        </div>
      ))}
    </div>
  );
}

export function ExploreSkeleton() {
  return (
    <div className="space-y-12" aria-label="Loading trend comparison">
      <div className="border-t border-[#e3e8ec] pt-8 space-y-6">
        <div className="space-y-2">
          <SkeletonBlock className="h-6 w-56" />
          <SkeletonBlock className="h-4 w-80" />
        </div>
        <div className="flex items-end gap-8 pt-4">
          <div className="flex items-end gap-4 pb-6">
            <SkeletonBlock className="h-28 w-6" />
            <SkeletonBlock className="h-20 w-6" />
          </div>
          <div className="flex-1 space-y-8 pb-6">
            <SkeletonBlock className="h-[1px] w-full" />
            <SkeletonBlock className="h-[1px] w-full" />
            <SkeletonBlock className="h-[1px] w-full" />
            <SkeletonBlock className="h-[1px] w-full" />
          </div>
        </div>
      </div>
      <div className="grid grid-cols-1 gap-8 md:grid-cols-2 border-t border-[#e3e8ec] pt-8">
        {[0, 1].map((i) => (
          <div key={i} className="space-y-4">
            <SkeletonBlock className="h-5 w-44" />
            <SkeletonBlock className="h-3 w-full" />
            <SkeletonBlock className="h-4 w-64" />
          </div>
        ))}
      </div>
    </div>
  );
}

export function ChannelRowsSkeleton() {
  return (
    <div className="divide-y divide-[#e3e8ec]" aria-label="Loading channels">
      {[0, 1, 2, 3, 4, 5].map((i) => (
        <div key={i} className="flex items-center justify-between gap-4 py-4">
          <div className="space-y-2 flex-1">
            <SkeletonBlock className="h-5 w-52" />
            <SkeletonBlock className="h-4 w-36" />
          </div>
          <SkeletonBlock className="h-8 w-20" />
        </div>
      ))}
    </div>
  );
}
