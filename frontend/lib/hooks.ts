"use client";

import { useEffect, useState } from "react";

/** The value, `ms` after it last stopped changing. Keeps search boxes from querying on every keystroke. */
export function useDebounced<T>(value: T, ms = 250): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setSettled(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return settled;
}
