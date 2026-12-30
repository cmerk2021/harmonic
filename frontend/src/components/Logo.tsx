export function Logo({ className = "h-8 w-8" }: { className?: string }) {
  return (
    <svg viewBox="0 0 64 64" className={className} aria-hidden="true">
      <defs>
        <linearGradient id="hg" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#8b5cf6" />
          <stop offset="1" stopColor="#ec4899" />
        </linearGradient>
      </defs>
      <rect width="64" height="64" rx="16" fill="url(#hg)" />
      <g fill="#fff">
        <rect x="12" y="26" width="6" height="12" rx="3" />
        <rect x="22" y="16" width="6" height="32" rx="3" />
        <rect x="32" y="22" width="6" height="20" rx="3" />
        <rect x="42" y="12" width="6" height="40" rx="3" />
      </g>
    </svg>
  );
}

export function Wordmark() {
  return (
    <span className="flex items-center gap-2">
      <Logo />
      <span className="bg-gradient-to-r from-brand-400 to-accent-400 bg-clip-text text-xl font-extrabold tracking-tight text-transparent">
        Harmonic
      </span>
    </span>
  );
}
