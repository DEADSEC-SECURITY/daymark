import type { IconName } from './icon';

export type AccountKind = 'checking' | 'savings' | 'credit' | 'loan' | 'investment' | 'other';
export type AccountSectionKind = AccountKind | 'crypto';
export type CategorySource = 'rule' | 'manual' | 'provider' | 'unassigned' | 'refund';
export type CategoryKind = 'income' | 'expense' | 'transfer';

export interface Category {
  id: string;
  name: string;
  parentId: string | null;
  tone: string;
  icon?: string | null;
  kind: CategoryKind;
  group?: boolean;
}

export interface Rule {
  id: string;
  categoryId: string;
  phrase: string;
  priority: number;
  match: 'phrase' | 'merchant' | 'any';
  filters?: {account_id?: string | null; minimum?: number | null; maximum?: number | null; flag_review?: boolean};
  enabled: boolean;
  fromCorrection: boolean;
}

export interface DisplayValue {
  amount: number;
  currency: string;
  rateDate: string | null;
}

export interface Account {
  id: string;
  institution: string;
  name: string;
  mask: string;
  kind: AccountKind;
  isCreditCard?: boolean;
  isCrypto?: boolean;
  isManual?: boolean;
  hasInvestmentFeed?: boolean;
  balance: number | null;
  currency?: string;
  displayValue?: DisplayValue | null;
  displayStatement?: DisplayValue | null;
  statement?: number;
  due?: string;
}

export interface RefundBadge {
  status: 'due' | 'paused' | 'refunded' | 'linked' | 'possible';
  remaining?: number;
  matches?: number;
}

export interface Transaction {
  id: string;
  accountId: string;
  merchant: string;
  description: string;
  date: string;
  amount: number;
  currency?: string;
  categoryId: string | null;
  categorySource: CategorySource;
  categoryRule?: Pick<Rule, 'match' | 'phrase' | 'fromCorrection'>;
  categoryReason?: string;
  icon: IconName;
  pending?: boolean;
  canEditAmount?: boolean;
  transfer?: boolean;
  originalMerchant?: string;
  merchantOverride?: string | null;
  reviewStatus?: 'needs_review' | 'reviewed' | null;
  tags?: string[];
  splits?: {categoryId: string; amount: number}[];
  monarchDetails?: { category: string; notes: string; tags: string };
  refund?: RefundBadge | null;
  reimbursement?: {id: string; role: 'purchase' | 'payment'};
  displayValue?: DisplayValue | null;
}

export function canTrackReimbursement(row: Transaction, categories: Category[]): boolean {
  return row.amount < 0 && !row.pending && !row.transfer && !row.refund && !row.reimbursement &&
    categories.find(category => category.id === row.categoryId)?.kind !== 'transfer';
}

export interface Profile {
  id: string;
  name: string;
  initials: string;
  updated: string;
  accounts: Account[];
  transactions: Transaction[];
  categories: Category[];
  rules: Rule[];
}

export const currencyDigits = { minimumFractionDigits: 2, maximumFractionDigits: 2 };
const decimal = new Intl.NumberFormat('en-US', { maximumFractionDigits: 2 });
export const currency = priceFormatter('USD');
const calendarDate = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });
const fullCalendarDate = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' });

export function formatDecimal(value: string | number): string {
  return decimal.format(Number(value));
}

export function priceFormatter(code: string, signed = false): Intl.NumberFormat {
  return new Intl.NumberFormat('en-US', {
    style: 'currency', currency: code, ...currencyDigits, signDisplay: signed ? 'exceptZero' : 'auto',
  });
}

export function formatPrice(value: string | number | null, code: string, signed = false): string {
  return value === null ? '—' : priceFormatter(code, signed).format(Number(value));
}

export function money(cents: number, signed = false, code = 'USD'): string {
  const value = Math.abs(cents) / 100;
  const amount = code === 'USD' ? currency.format(value) : /^[A-Z]{3}$/.test(code)
    ? formatPrice(value, code)
    : value.toFixed(2) + ' ' + code;
  if (cents < 0) return '−' + amount;
  return signed && cents > 0 ? '+' + amount : amount;
}

export function dateLabel(date: string, full = false): string {
  return (full ? fullCalendarDate : calendarDate).format(new Date(date + 'T00:00:00Z'));
}

const calendarMonth = new Intl.DateTimeFormat('en-US', { month: 'long', year: 'numeric', timeZone: 'UTC' });

export function monthName(month: string): string {
  return calendarMonth.format(new Date(month.slice(0, 7) + '-01T00:00:00Z'));
}

export function normalizeMatch(value: string): string {
  return value.normalize('NFKD').toLowerCase().replace(/\p{M}/gu, '')
    .replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
}

export function matchingRule(merchant: string, description: string, rules: readonly Rule[]): Rule | undefined {
  const normalizedMerchant = normalizeMatch(merchant);
  const haystacks = [normalizedMerchant, normalizeMatch(description)].map((value) => ` ${value} `);
  return rules.filter((rule) => rule.enabled)
    .map((rule) => ({ ...rule, normalized: normalizeMatch(rule.phrase) }))
    .sort((a, b) => Number(b.match === 'merchant') - Number(a.match === 'merchant') ||
      b.priority - a.priority || b.normalized.length - a.normalized.length ||
      (a.id < b.id ? -1 : a.id > b.id ? 1 : 0))
    .find((rule) => rule.match !== 'any' && rule.normalized && (rule.match === 'merchant'
      ? rule.normalized === normalizedMerchant
      : haystacks.some((value) => value.includes(` ${rule.normalized} `))));
}

export function applyRules(transaction: Transaction, rules: readonly Rule[]): Transaction {
  if (transaction.categorySource === 'manual' || transaction.categorySource === 'refund') return transaction;
  const rule = matchingRule(transaction.merchant, transaction.description, rules);
  return { ...transaction, categoryId: rule?.categoryId ?? null, categorySource: rule ? 'rule' : 'unassigned',
    categoryRule: rule && { match: rule.match, phrase: rule.phrase, fromCorrection: rule.fromCorrection } };
}

export function rememberMerchant(rules: Rule[], merchant: string, categoryId: string, newId: string): Rule[] {
  const exact = normalizeMatch(merchant);
  if (!exact) return rules;
  const existing = rules.find((rule) => rule.match === 'merchant' && normalizeMatch(rule.phrase) === exact);
  const remembered: Rule = { id: existing?.id ?? newId, categoryId, phrase: merchant, match: 'merchant',
    priority: existing?.priority ?? 0, enabled: true, fromCorrection: true };
  return existing ? rules.map((rule) => rule.id === existing.id ? remembered : rule) : [remembered, ...rules];
}

export function totals(accounts: readonly Account[]) {
  let cash = 0;
  let cards = 0;
  for (const account of accounts) {
    if (account.kind === 'credit' || account.kind === 'loan') cards += account.balance ?? 0;
    else cash += account.balance ?? 0;
  }
  return { cash, cards, netWorth: cash - cards };
}

export function categoryLabel(categories: readonly Category[], id: string): string {
  const category = categories.find((entry) => entry.id === id);
  if (!category) return 'Uncategorized';
  const parent = categories.find((entry) => entry.id === category.parentId);
  return parent ? parent.name + ' / ' + category.name : category.name;
}

export function categoryMatches(categories: readonly Category[], transaction: Transaction, choice: string): boolean {
  if (!choice) return true;
  if (choice === 'uncategorized') return transaction.categoryId === null;
  return transaction.categoryId === choice ||
    categories.some((category) => category.id === transaction.categoryId && category.parentId === choice);
}
