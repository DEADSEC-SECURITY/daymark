import type { Account, Category } from './finance';

export interface RewardsTerms {
  unit: 'cash' | 'points';
  baseRate: number;
  pointValue: number | null;
  balance: number | null;
  categoryRates: {categoryId: string; rate: number}[];
  terms: string;
  recommend: boolean;
}

export interface CardRewards extends RewardsTerms {
  accountId: string;
  balanceUpdatedAt: string | null;
}

export interface RewardsOverview {
  cards: CardRewards[];
  topCategories: Record<string, string[]>;
}

export function isCreditCard(account: Account): boolean {
  return account.isCreditCard ?? account.kind === 'credit';
}

export function rewardRateLabel(rate: number, unit: RewardsTerms['unit']): string {
  return new Intl.NumberFormat(undefined, {maximumFractionDigits: 2}).format(rate / 100) + (unit === 'cash' ? '%' : '×');
}

export function bestCards(category: Category, accounts: Account[], cards: CardRewards[]) {
  const eligible = new Map(accounts.filter(isCreditCard).map(account => [account.id, account]));
  const matches = cards.flatMap(card => {
    const account = eligible.get(card.accountId);
    if (!account || !card.recommend) return [];
    const exact = card.categoryRates.find(rule => rule.categoryId === category.id);
    const parent = card.categoryRates.find(rule => rule.categoryId === category.parentId);
    const rate = (exact ?? parent)?.rate ?? card.baseRate;
    const score = rate * (card.unit === 'cash' ? 100 : (card.pointValue ?? 0));
    return score > 0 ? [{account, card, rate, score}] : [];
  });
  const best = Math.max(0, ...matches.map(match => match.score));
  return matches.filter(match => match.score === best).sort((a, b) =>
    a.account.name.localeCompare(b.account.name) || a.account.id.localeCompare(b.account.id));
}
