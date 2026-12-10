export type TermUnit = 'day' | 'month' | 'year';
export type WarrantyState = 'active' | 'ending' | 'expired';
export type ClaimStatus = 'none' | 'filed' | 'awaiting_return' | 'awaiting_refund' | 'awaiting_replacement'
  | 'rejected' | 'refunded' | 'replaced';
/** A claim is open while something is still owed, settled once the money or a replacement arrived. */
export type ClaimStage = 'none' | 'open' | 'settled' | 'rejected';

export interface WarrantyTransaction {
  id: string; date: string; merchant: string; amount: number; currency: string; account: string; photos: string[];
}
export interface WarrantyDocument { id: string; name: string; contentType: string }
export interface Warranty {
  id: string; name: string; description: string; modelNumber: string; serialNumber: string; retailer: string; purchasedOn: string;
  claimStatus: ClaimStatus; claimUpdatedAt: string | null;
  price: number | null; currency: string | null; termLength: number | null; termUnit: TermUnit | null;
  expiresOn: string | null; returnBy: string | null;
  transaction: WarrantyTransaction | null; photo: string | null; documents: WarrantyDocument[];
}

export const endingSoonDays = 90;

/**
 * `step` places a status on the claim's path: 1 reported, 2 waiting, 3 outcome. `short` is the label used where the
 * step's heading already says the rest, such as "Refund" under "Waiting for".
 */
export const claimSteps: {id: ClaimStatus; label: string; short: string; step: 0 | 1 | 2 | 3; stage: ClaimStage; hint: string}[] = [
  {id: 'none', label: 'No claim', short: 'No claim', step: 0, stage: 'none', hint: 'Nothing has gone wrong with it yet.'},
  {id: 'filed', label: 'Claim filed', short: 'Claim filed', step: 1, stage: 'open',
    hint: 'You reported the problem and are waiting to hear back.'},
  {id: 'awaiting_return', label: 'Awaiting return', short: 'Return', step: 2, stage: 'open',
    hint: 'The product still has to get back to the seller.'},
  {id: 'awaiting_refund', label: 'Awaiting refund', short: 'Refund', step: 2, stage: 'open',
    hint: 'A refund was agreed and the money is on its way.'},
  {id: 'awaiting_replacement', label: 'Awaiting replacement', short: 'Replacement', step: 2, stage: 'open',
    hint: 'A replacement was agreed and is on its way.'},
  {id: 'refunded', label: 'Refunded', short: 'Refunded', step: 3, stage: 'settled', hint: 'You got your money back.'},
  {id: 'replaced', label: 'Replaced', short: 'Replaced', step: 3, stage: 'settled', hint: 'You got a replacement.'},
  {id: 'rejected', label: 'Claim rejected', short: 'Rejected', step: 3, stage: 'rejected',
    hint: 'The seller or maker turned the claim down.'},
];

export function claimStep(status: ClaimStatus | undefined) {
  return claimSteps.find(step => step.id === status) ?? claimSteps[0];
}

function parts(day: string): [number, number, number] {
  const [year, month, date] = day.split('-').map(Number);
  return [year, month, date];
}

function utc(day: string): number {
  const [year, month, date] = parts(day);
  return Date.UTC(year, month - 1, date);
}

export function daysBetween(from: string, to: string): number {
  return Math.round((utc(to) - utc(from)) / 86_400_000);
}

function monthsBetween(from: string, to: string): number {
  const [fromYear, fromMonth, fromDate] = parts(from);
  const [toYear, toMonth, toDate] = parts(to);
  return (toYear - fromYear) * 12 + toMonth - fromMonth - Number(toDate < fromDate);
}

/** The last covered day, or null for a lifetime warranty. Mirrors the API's calculation. */
export function warrantyEnd(start: string, length: number | null, unit: TermUnit | null): string | null {
  if (!unit || !length || !/^\d{4}-\d{2}-\d{2}$/.test(start)) return null;
  const [year, month, date] = parts(start);
  const end = unit === 'day'
    ? new Date(Date.UTC(year, month - 1, date + length))
    : (() => {
      const months = month - 1 + length * (unit === 'year' ? 12 : 1);
      const lastDay = new Date(Date.UTC(year + Math.floor(months / 12), months % 12 + 1, 0)).getUTCDate();
      return new Date(Date.UTC(year + Math.floor(months / 12), months % 12, Math.min(date, lastDay)));
    })();
  return Number.isNaN(end.getTime()) ? null : end.toISOString().slice(0, 10);
}

export function warrantyState(row: Pick<Warranty, 'expiresOn'>, today: string): WarrantyState {
  if (!row.expiresOn) return 'active';
  const left = daysBetween(today, row.expiresOn);
  return left < 0 ? 'expired' : left <= endingSoonDays ? 'ending' : 'active';
}

function count(value: number, unit: string): string {
  return value + ' ' + unit + (value === 1 ? '' : 's');
}

export function timeLeft(row: Pick<Warranty, 'expiresOn'>, today: string): string {
  if (!row.expiresOn) return 'Lifetime';
  const days = daysBetween(today, row.expiresOn);
  if (days === 0) return 'Ends today';
  const [from, to] = days > 0 ? [today, row.expiresOn] : [row.expiresOn, today];
  const months = monthsBetween(from, to);
  const span = Math.abs(days) <= endingSoonDays ? count(Math.abs(days), 'day')
    : months < 24 ? count(months, 'month') : count(Math.floor(months / 12), 'year');
  return span + (days > 0 ? ' left' : ' ago');
}

export function termLabel(row: Pick<Warranty, 'termLength' | 'termUnit'>): string {
  return row.termUnit && row.termLength ? row.termLength + '-' + row.termUnit + ' warranty' : 'Lifetime warranty';
}

/** How much of the coverage period has passed, from 0 to 1. */
export function coverageShare(row: Pick<Warranty, 'purchasedOn' | 'expiresOn'>, today: string): number {
  if (!row.expiresOn) return 0;
  const total = daysBetween(row.purchasedOn, row.expiresOn);
  if (total <= 0) return 1;
  return Math.min(1, Math.max(0, daysBetween(row.purchasedOn, today) / total));
}

function profilePath(profile: string): string {
  return '/api/profiles/' + encodeURIComponent(profile);
}

/** A receipt photo saved on a transaction. */
export function receiptUrl(profile: string, transaction: string, photo: string): string {
  return profilePath(profile) + '/transactions/' + encodeURIComponent(transaction) + '/photos/' +
    encodeURIComponent(photo) + '?ngsw-bypass=true';
}

/** A product photo or document saved on a warranty. */
export function warrantyFileUrl(profile: string, warranty: string, file: string): string {
  return profilePath(profile) + '/warranties/' + encodeURIComponent(warranty) + '/files/' +
    encodeURIComponent(file) + '?ngsw-bypass=true';
}
