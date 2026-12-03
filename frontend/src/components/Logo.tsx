import { useId } from "react";

const AFRICA =
  "M10 6.4Q11.1 4.6 15.6 4.3Q20 4 20.3 5Q20.6 6 22.9 6.8Q25.1 7.6 25.6 6.9Q26.2 6.3 29.3 6.8Q32.3 7.2 33.1 8.9Q34 10.7 34.7 12.1Q35.4 13.5 36 14.9Q36.5 16.3 37.5 17.3Q38.5 18.2 40.8 18.1Q43.1 18.1 42.2 20.1Q41.3 22.2 39.3 24Q37.4 25.8 36.8 27.2Q36.2 28.6 36.7 30.7Q37.1 32.8 35.5 34.3Q34 35.8 34 37.1Q34 38.4 33.3 39.5Q32.6 40.6 31.2 42Q29.8 43.4 27.6 43.7Q25.3 44 24.8 43Q24.2 42 23.4 40.3Q22.7 38.6 21.9 36.4Q21.2 34.2 21.6 32.3Q22 30.3 20.8 27.8Q19.5 25.2 19.6 23.8Q19.7 22.4 18.4 21.8Q17 21.2 14.6 21.5Q12.2 21.9 11.1 22Q10 22.2 8.6 21Q7.2 19.8 6.1 18.1Q4.9 16.5 5.1 14.6Q5.2 12.7 7.1 10.4Q8.9 8.2 10 6.4Z";

/** L'Afrique, et une lentille d'observation posée dessus. */
export function Logo({ size = 40 }: { size?: number }) {
  const id = useId();
  return (
    <svg className="logo" viewBox="0 0 48 48" width={size} height={size} aria-hidden="true">
      <mask id={id}>
        <path d={AFRICA} fill="#fff" stroke="#fff" strokeWidth="3" strokeLinejoin="round" />
        <circle cx="25" cy="18" r="12.1" fill="#000" />
        <circle cx="25" cy="18" r="9.5" fill="#fff" />
        <circle cx="25" cy="18" r="6.2" fill="#000" />
      </mask>
      <rect width="48" height="48" fill="var(--accent)" mask={`url(#${id})`} />
      <circle cx="25" cy="18" r="3.6" fill="var(--copper)" />
    </svg>
  );
}
