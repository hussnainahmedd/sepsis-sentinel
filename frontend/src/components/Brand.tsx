/** Official SEPSIS SENTINEL brand mark — "The Sentinel Pulse".
 *  Inline SVG (crisp at any density, no extra request). The badge carries
 *  its own deep-green background so it reads on light and dark surfaces. */
export function SentinelMark({
  size = 40,
  className,
  title = "SEPSIS SENTINEL",
}: {
  size?: number;
  className?: string;
  title?: string;
}) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 64 64"
      className={className}
      role="img"
      aria-label={title}
    >
      <rect x="3" y="3" width="58" height="58" rx="14" fill="#0d7038" />
      <path
        d="M10 35 H17 L21 27 L25 43 L31 19 L37 35 H44"
        fill="none"
        stroke="#ffffff"
        strokeWidth="5.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx="50" cy="35" r="6" fill="#8fdcae" />
    </svg>
  );
}
