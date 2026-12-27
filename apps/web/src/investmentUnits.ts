// Pure units × NAV helpers for stocks/mutual funds, using exact BigInt decimal arithmetic
// matching backend Decimal half-up rounding (no floating-point money math).

const UNITS_PLACES = 6;
const NAV_PAISE_PLACES = 4;
const UNITS_SCALE = 10 ** UNITS_PLACES;
const NAV_SCALE = 10 ** NAV_PAISE_PLACES;
const VALUE_DENOMINATOR = BigInt(UNITS_SCALE) * BigInt(NAV_SCALE); // 10^10
const MAX_UNITS_SCALED = 10n ** 18n; // 1e12 units at 6 decimals
const MAX_NAV_SCALED = 10n ** 18n; // 1e14 paise at 4 decimals (= ₹1e12 at 6 decimals)
const MAX_VALUE_PAISE = 9223372036854775807n; // BigInteger ceiling

export interface UnitsNavPreview {
  units: string;
  navPaise: string;
  valuePaise: bigint;
}

export type UnitsNavParseResult =
  | { status: 'empty' }
  | { status: 'ok'; preview: UnitsNavPreview }
  | { status: 'error'; error: string };

function scaledToPlain(value: bigint, places: number): string {
  const scale = 10n ** BigInt(places);
  const whole = value / scale;
  const fraction = value % scale;
  if (fraction === 0n) return whole.toString();
  const padded = fraction.toString().padStart(places, '0').replace(/0+$/, '');
  return `${whole.toString()}.${padded}`;
}

function plainToScaled(value: string, places: number): bigint | null {
  const text = value.trim();
  if (!/^\d+(?:\.\d+)?$/.test(text)) return null;
  const [whole, fraction = ''] = text.split('.');
  const trimmed = fraction.replace(/0+$/, '');
  if (trimmed.length > places) return null;
  return BigInt(whole) * 10n ** BigInt(places) + BigInt(
    trimmed.padEnd(places, '0') || '0',
  );
}

function groupIndianBig(value: bigint): string {
  const digits = value.toString();
  if (digits.length <= 3) return digits;
  const head = digits.slice(0, -3);
  const tail = digits.slice(-3);
  const groups: string[] = [];
  let rest = head;
  while (rest.length > 0) {
    groups.push(rest.slice(-2));
    rest = rest.slice(0, -2);
  }
  groups.reverse();
  return [...groups, tail].join(',');
}

/** Format integer paise with Indian grouping (supports values beyond Number safe range). */
export function formatInrBig(paise: bigint): string {
  const negative = paise < 0n;
  const abs = negative ? -paise : paise;
  const rupees = abs / 100n;
  const fraction = abs % 100n;
  const base = `${negative ? '-' : ''}₹${groupIndianBig(rupees)}`;
  if (fraction === 0n) return base;
  return `${base}.${fraction.toString().padStart(2, '0')}`;
}

function parseUnitsScaled(input: string): { scaled: bigint; canonical: string } | string {
  const cleaned = input.replace(/[,\s]/g, '');
  if (!/^\d+(?:\.\d+)?$/.test(cleaned)) {
    return 'Enter units as a positive number, for example 10.5.';
  }
  const [whole, fraction = ''] = cleaned.split('.');
  const trimmedFraction = fraction.replace(/0+$/, '');
  if (trimmedFraction.length > UNITS_PLACES) {
    return 'Units can have at most 6 decimal places.';
  }
  const scaled = BigInt(whole) * BigInt(UNITS_SCALE) + BigInt(
    trimmedFraction.padEnd(UNITS_PLACES, '0') || '0',
  );
  if (scaled <= 0n) return 'Units must be greater than 0.';
  if (scaled > MAX_UNITS_SCALED) return 'Units must be at most 10,00,00,00,00,000.';
  return { scaled, canonical: scaledToPlain(scaled, UNITS_PLACES) };
}

function parseNavScaled(
  input: string,
): { scaled: bigint; navPaise: string } | string {
  const cleaned = input.replace(/[₹,\s]/g, '');
  if (!/^\d+(?:\.\d+)?$/.test(cleaned)) {
    return 'Enter NAV per unit in rupees, for example 123.4567.';
  }
  const [whole, fraction = ''] = cleaned.split('.');
  const trimmedFraction = fraction.replace(/0+$/, '');
  if (trimmedFraction.length > 6) {
    return 'NAV per unit can have at most 6 decimal places (₹0.000001).';
  }
  // rupees × 1e6 == nav_paise × 1e4 (both equal navRupees × 1e6).
  const scaled = BigInt(whole) * 10n ** 6n + BigInt(
    trimmedFraction.padEnd(6, '0') || '0',
  );
  if (scaled <= 0n) return 'NAV per unit must be greater than 0.';
  if (scaled > MAX_NAV_SCALED) return 'NAV per unit must be at most ₹10,00,00,00,00,000.';
  return { scaled, navPaise: scaledToPlain(scaled, NAV_PAISE_PLACES) };
}

/** Exact round_half_up(units × nav_paise) in integer paise. */
export function computeUnitsNavValuePaise(
  unitsScaled: bigint,
  navPaiseScaled: bigint,
): bigint {
  const product = unitsScaled * navPaiseScaled;
  const quotient = product / VALUE_DENOMINATOR;
  const remainder = product % VALUE_DENOMINATOR;
  return remainder * 2n >= VALUE_DENOMINATOR ? quotient + 1n : quotient;
}

/** Parse optional units + NAV-rupee inputs (both blank, both valid, or a pair error). */
export function parseUnitsNavInputs(unitsInput: string, navInput: string): UnitsNavParseResult {
  const unitsSupplied = unitsInput.trim() !== '';
  const navSupplied = navInput.trim() !== '';
  if (!unitsSupplied && !navSupplied) return { status: 'empty' };
  if (unitsSupplied !== navSupplied) {
    return {
      status: 'error',
      error: 'Enter both units and NAV per unit, or leave both blank.',
    };
  }
  const units = parseUnitsScaled(unitsInput);
  if (typeof units === 'string') return { status: 'error', error: units };
  const nav = parseNavScaled(navInput);
  if (typeof nav === 'string') return { status: 'error', error: nav };
  const valuePaise = computeUnitsNavValuePaise(units.scaled, nav.scaled);
  if (valuePaise <= 0n) {
    return { status: 'error', error: 'Units × NAV must be at least ₹0.01.' };
  }
  if (valuePaise > MAX_VALUE_PAISE) {
    return { status: 'error', error: 'Units × NAV is too large to record.' };
  }
  return {
    status: 'ok',
    preview: { units: units.canonical, navPaise: nav.navPaise, valuePaise },
  };
}

/** Integer paise (BigInt) to editable rupee text with two decimals only when needed. */
export function paiseBigToRupeesInput(paise: bigint): string {
  const whole = paise / 100n;
  const fraction = paise % 100n;
  if (fraction === 0n) return whole.toString();
  return `${whole.toString()}.${fraction.toString().padStart(2, '0')}`;
}

/** Format stored nav_paise (decimal paise per unit) as a rupee display string. */
export function formatNavPaiseRupees(navPaise: string | null | undefined): string {
  if (navPaise === null || navPaise === undefined || navPaise === '') return '—';
  const scaled = plainToScaled(navPaise, NAV_PAISE_PLACES);
  if (scaled === null) return '—';
  // scaled is nav_paise × 1e4 == rupees × 1e6.
  const rupees = scaled / 10n ** 6n;
  const fraction = scaled % 10n ** 6n;
  const base = `₹${groupIndianBig(rupees)}`;
  if (fraction === 0n) return base;
  const digits = fraction.toString().padStart(6, '0').replace(/0+$/, '');
  return `${base}.${digits}`;
}

/** Convert stored nav_paise string into editable rupee text. */
export function navPaiseToRupeesInput(navPaise: string | null | undefined): string {
  if (navPaise === null || navPaise === undefined || navPaise === '') return '';
  const scaled = plainToScaled(navPaise, NAV_PAISE_PLACES);
  if (scaled === null) return '';
  return scaledToPlain(scaled, 6);
}

/** Normalize stored units string for editable input. */
export function unitsToInput(units: string | null | undefined): string {
  if (units === null || units === undefined || units === '') return '';
  const scaled = plainToScaled(units, UNITS_PLACES);
  return scaled === null ? units : scaledToPlain(scaled, UNITS_PLACES);
}
