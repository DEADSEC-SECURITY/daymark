import assert from 'node:assert/strict';
import { test } from 'node:test';
import { applyRules, categoryMatches, matchingRule, money, rememberMerchant, totals } from './finance.ts';

const rules = [
  { id: 'b', categoryId: 'food', phrase: 'coffee', priority: 10 },
  { id: 'a', categoryId: 'coffee', phrase: 'café coffee', priority: 10 },
  { id: 'c', categoryId: 'transfer', phrase: 'card payment', priority: 20 },
].map((rule) => ({ ...rule, match: 'phrase', enabled: true, fromCorrection: false }));

test('matches normalized whole phrases with explicit priorities', () => {
  assert.equal(matchingRule('CAFÉ–COFFEE', '', rules)?.categoryId, 'coffee');
  assert.equal(matchingRule('Coffee', 'Card Payment', rules)?.categoryId, 'transfer');
  assert.equal(matchingRule('Coffeehouse', '', rules), undefined);
  assert.equal(matchingRule('Cafe', 'Coffee', rules)?.categoryId, 'food');
  assert.equal(matchingRule('Coffee', '', [...rules, { ...rules[0], id: '0', categoryId: 'tie' }])?.categoryId, 'tie');
});

test('remembered corrections override keywords only for the normalized exact merchant', () => {
  const learned = rememberMerchant(rules, 'Café Coffee', 'preferred', 'correction-1');
  const result = applyRules({ merchant: 'CAFE–COFFEE', description: 'Card payment', categorySource: 'unassigned' }, learned);
  assert.equal(result.categoryId, 'preferred');
  assert.deepEqual(result.categoryRule, { match: 'merchant', phrase: 'Café Coffee', fromCorrection: true });
  assert.equal(matchingRule('Café Coffee & Bakery', '', learned)?.categoryId, 'coffee');
  assert.equal(matchingRule('Other Coffee', 'Café Coffee', learned)?.categoryId, 'coffee');
  const revised = rememberMerchant(learned, 'cafe coffee', 'different', 'correction-2');
  assert.equal(revised.length, learned.length);
  assert.equal(matchingRule('Café Coffee', '', revised)?.id, 'correction-1');
  const disabled = revised.map((rule) => rule.id === 'correction-1' ? { ...rule, enabled: false } : rule);
  assert.equal(matchingRule('Café Coffee', '', disabled)?.categoryId, 'coffee');
});

test('rule refresh preserves a manual cleared or set category', () => {
  const original = { merchant: 'Cafe Coffee', description: '', categoryId: null, categorySource: 'manual' };
  assert.equal(applyRules(original, rules), original);
  const inferred = applyRules({ ...original, categoryId: 'food', categorySource: 'manual' }, rules);
  assert.equal(inferred.categoryId, 'food');
  assert.equal(applyRules({ ...original, categorySource: 'unassigned' }, rules).categoryId, 'coffee');
});

test('a parent filter includes its subcategories', () => {
  const categories = [{ id: 'dining', parentId: null }, { id: 'coffee', parentId: 'dining' }];
  assert.equal(categoryMatches(categories, { categoryId: 'coffee' }, 'dining'), true);
  assert.equal(categoryMatches(categories, { categoryId: null }, 'uncategorized'), true);
  assert.equal(categoryMatches(categories, { categoryId: 'dining' }, 'coffee'), false);
});

test('cash, liabilities, and signs use integer minor units', () => {
  assert.deepEqual(totals([{ kind: 'checking', balance: 421842 }, { kind: 'savings', balance: 1162218 },
    { kind: 'credit', balance: 86811 }, { kind: 'savings', balance: null }]),
  { cash: 1584060, cards: 86811, netWorth: 1497249 });
  assert.equal(money(-8426, true), '−$84.26');
  assert.equal(money(285000, true), '+$2,850.00');
});
