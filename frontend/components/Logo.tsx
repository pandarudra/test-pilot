export function LogoMark({ className = "size-7" }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={`${className} shrink-0`} fill="none" aria-hidden="true">
      <circle cx="16" cy="16" r="16" className="fill-ink" />
      <path
        d="M9.2 14.0C8.4 13.7 8.5 12.6 9.3 12.3L22.1 8.5C22.9 8.3 23.7 9.1 23.5 9.9L19.7 22.7C19.4 23.5 18.3 23.6 18.0 22.8L15.9 17.4C15.7 16.9 15.1 16.3 14.6 16.1L9.2 14.0Z"
        className="fill-block-lime"
      />
      <circle cx="10.4" cy="21.6" r="2.25" className="fill-block-lime" />
    </svg>
  );
}
