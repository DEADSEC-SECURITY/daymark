import { seedCategories } from './category-catalog';
import { applyRules, type Account, type AccountSectionKind, type Profile, type Rule, type Transaction } from './finance';

const entries = [
  ['groceries', 'market', 10], ['groceries', 'grocer', 10], ['groceries', 'food co op', 10],
  ['coffee-shops', 'coffee', 10], ['restaurants-bars', 'kitchen', 10], ['restaurants-bars', 'oak ember', 10],
  ['paychecks', 'payroll', 20], ['credit-card-payment', 'card payment', 20], ['transfer', 'savings transfer', 20],
  ['gas-electric', 'energy', 10], ['internet-cable', 'internet', 10], ['public-transit', 'metro', 10], ['shopping', 'books', 10],
] as const;

const rules: Rule[] = entries.map(([categoryId, phrase, priority], index) => ({
  id: String(index).padStart(3, '0'), categoryId, phrase, priority, match: 'phrase', enabled: true, fromCorrection: false,
}));

type SeedRow = [string, string, string, number, Transaction['icon'], boolean?, boolean?];

function transactions(rows: SeedRow[]): Transaction[] {
  return rows.map(([merchant, accountId, date, amount, icon, pending, transfer], index) =>
    applyRules({
      id: `${accountId}-${index}`, merchant, description: merchant, accountId, date, amount, icon,
      pending, transfer, categoryId: null, categorySource: 'unassigned',
    }, rules));
}

const tonyAccounts: Account[] = [
  { id: 'tony-checking', name: 'Everyday checking', institution: 'North Bank', mask: '1842', kind: 'checking', balance: 421842 },
  { id: 'tony-card', name: 'Travel card', institution: 'North Bank', mask: '7041', kind: 'credit', balance: 86811, statement: 71236, due: '2026-12-22' },
  { id: 'tony-savings', name: 'High-yield savings', institution: 'Juniper', mask: '9206', kind: 'savings', balance: 1162218 },
];

const alexAccounts: Account[] = [
  { id: 'alex-checking', name: 'Daily checking', institution: 'Quarry Credit Union', mask: '3681', kind: 'checking', balance: 310528 },
  { id: 'alex-card', name: 'Cashback card', institution: 'Cedar Card', mask: '5270', kind: 'credit', balance: 42056, statement: 38420, due: '2026-12-19' },
  { id: 'alex-savings', name: 'Rainy day savings', institution: 'Quarry Credit Union', mask: '1949', kind: 'savings', balance: 743000 },
];

export const profiles: Profile[] = [
  {
    id: 'tony', name: 'Tony', initials: 'T', updated: '9:42 AM', accounts: tonyAccounts,
    categories: seedCategories(), rules,
    transactions: transactions([
      ['Harbor Market', 'tony-card', '2026-12-06', -8426, 'shopping-cart', true],
      ['Northline Coffee', 'tony-card', '2026-12-05', -1240, 'coffee'],
      ['Payroll', 'tony-checking', '2026-12-05', 285000, 'briefcase-business'],
      ['Card payment', 'tony-checking', '2026-12-04', -45000, 'arrow-left-right', false, true],
      ['Evergreen Energy', 'tony-checking', '2026-12-03', -9315, 'zap'],
      ['Metro Pass', 'tony-card', '2026-12-02', -4200, 'bus-front'],
      ['Union Food Co-op', 'tony-card', '2026-11-29', -21865, 'shopping-cart'],
      ['Terrace Kitchen', 'tony-card', '2026-11-27', -13380, 'utensils'],
      ['Northline Coffee', 'tony-card', '2026-11-24', -895, 'coffee'],
    ]),
  },
  {
    id: 'alex', name: 'Alex Morgan', initials: 'A', updated: '8:15 AM', accounts: alexAccounts,
    categories: seedCategories(), rules,
    transactions: transactions([
      ['Good Ground Books', 'alex-card', '2026-12-06', -3250, 'book-open', true],
      ['Parkside Grocer', 'alex-card', '2026-12-05', -6704, 'shopping-cart'],
      ['Payroll', 'alex-checking', '2026-12-05', 235000, 'briefcase-business'],
      ['Savings transfer', 'alex-savings', '2026-12-04', 20000, 'arrow-left-right', false, true],
      ['Metro Transit', 'alex-card', '2026-12-03', -1875, 'bus-front'],
      ['Oak & Ember', 'alex-card', '2026-12-02', -3640, 'utensils'],
    ]),
  },
];

export const directory = [
  { id: 'alex', name: 'Alex Morgan', initials: 'A' },
  { id: 'jordan', name: 'Jordan Lee', initials: 'J' },
  { id: 'morgan', name: 'Morgan Ellis', initials: 'M' },
] as const;

export const importableAccounts: Account[] = [
  { id: 'summit-checking', name: 'Reserve checking', institution: 'Summit Credit Union', mask: '6172', kind: 'checking', balance: null },
  { id: 'summit-savings', name: 'Summit savings', institution: 'Summit Credit Union', mask: '2039', kind: 'savings', balance: null },
];

export function accountIcon(kind: AccountSectionKind): Transaction['icon'] {
  if (kind === 'car') return 'car';
  if (kind === 'credit') return 'credit-card';
  if (kind === 'investment') return 'reports';
  if (kind === 'loan') return 'accounts';
  return kind === 'savings' ? 'piggy-bank' : 'wallet';
}
