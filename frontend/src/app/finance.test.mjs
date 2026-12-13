import assert from 'node:assert/strict';
import { test } from 'node:test';
import { applyRules, assetParts, categoryMatches, formatDecimal, formatPrice, matchingRule, money, rememberMerchant, totals } from './finance.ts';
import { bestCards, isCreditCard } from './card-rewards.ts';
import { donutSlices, refundExchangeTotals, sankey, treemap } from './report-chart-data.ts';

const rules = [
  { id: 'b', categoryId: 'food', phrase: 'coffee', priority: 10 },
  { id: 'a', categoryId: 'coffee', phrase: 'café coffee', priority: 10 },
  { id: 'c', categoryId: 'transfer', phrase: 'card payment', priority: 20 },
].map((rule) => ({ ...rule, match: 'phrase', enabled: true, fromCorrection: false }));

test('asset breakdown separates physical items and vehicles without double-counting investments', () => {
  const accounts = [
    { id: 'mixed', kind: 'investment', balance: 34000 },
    { id: 'stash', kind: 'investment', balance: 16000 },
    { id: 'car', kind: 'car', balance: 7000 },
    { id: 'checking', kind: 'checking', balance: 2500 },
    { id: 'credit', kind: 'credit', balance: 1100 },
  ];
  const parts = assetParts(accounts, {
    mixed: { physical: 18400, vehicles: 4000 },
    stash: { physical: 16000, vehicles: 0 },
  });
  assert.deepEqual(parts, [['Physical assets', 34400], ['Investments', 11600], ['Vehicles', 11000], ['Checking', 2500]]);
  assert.equal(parts.reduce((sum, [, amount]) => sum + amount, 0), totals(accounts).cash);
  assert.deepEqual(assetParts([{ id: 'mixed', kind: 'investment', balance: 2000 }], {
    mixed: { physical: 3000, vehicles: 0 },
  }), [['Physical assets', 3000], ['Investments', -1000]]);
});

test('reward recommendations compare cash and valued points using the most specific rate', () => {
  const categories = [{ id: 'groceries', parentId: 'food' }, { id: 'restaurants', parentId: 'food' }, { id: 'misc', parentId: null }];
  const accounts = [{ id: 'cash', name: 'Cash', kind: 'credit' }, { id: 'points', name: 'Points', kind: 'credit', isCreditCard: true },
    { id: 'paypal', name: 'PayPal', kind: 'credit', isCreditCard: false }];
  assert.deepEqual(accounts.map(isCreditCard), [true, true, false]);
  const cards = [{ accountId: 'cash', unit: 'cash', baseRate: 200, recommend: true,
    categoryRates: [{ categoryId: 'food', rate: 300 }, { categoryId: 'groceries', rate: 0 }] },
  { accountId: 'points', unit: 'points', pointValue: 150, baseRate: 100, recommend: true,
    categoryRates: [{ categoryId: 'food', rate: 200 }] },
  { accountId: 'paypal', unit: 'cash', baseRate: 1000, recommend: true, categoryRates: [] }];
  const winners = (index, terms = cards) => bestCards(categories[index], accounts, terms).map(match => match.account.id);
  assert.deepEqual(winners(0), ['points']);
  assert.deepEqual(winners(1), ['cash', 'points']);
  assert.deepEqual(winners(2), ['cash']);
  assert.deepEqual(winners(0, [cards[0], { ...cards[1], pointValue: null }]), []);
  assert.deepEqual(winners(1, [cards[0], { ...cards[1], recommend: false }]), ['cash']);
});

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

test('monetary displays and fractional quantities round to at most two decimal places', () => {
  assert.equal(formatPrice('2848.1495', 'EUR', true), '+€2,848.15');
  assert.equal(formatPrice('-1220.7055', 'USD', true), '-$1,220.71');
  assert.equal(formatPrice('0.0001', 'USD', true), '$0.00');
  assert.equal(formatPrice(null, 'EUR'), '—');
  assert.match(money(12345, false, 'KWD'), /123\.45$/);
  assert.equal(formatDecimal('7.12682'), '7.13');
  assert.equal(formatDecimal('7.10000'), '7.1');
});

test('cash flow ribbons balance after refunds, income reversals, or a shortfall', () => {
  const values = (prefix, amounts) => amounts.map((value, index) => ({
    id: prefix + index, label: prefix + index, value, link: null,
  }));
  const diagram = sankey(values('income', [100, -20]), values('spending', [160, -30]));
  assert.equal(diagram.total, 180);
  assert.deepEqual(diagram.incoming.map(row => row.value), [100, 30, 50]);
  assert.deepEqual(diagram.outgoing.map(row => row.value), [160, 20]);
  assert.equal(diagram.incoming[2].label, 'Cash shortfall');
});

test('cash flow endpoint labels stay inside the plot and do not overlap on tiny branches', () => {
  const flows = (prefix, amounts) => amounts.map((value, index) => ({
    id: prefix + index, label: prefix + index, value, link: null,
  }));
  const diagram = sankey(flows('income', [100_000_000, 9, 6, 3, 1]), flows('spending', [100_001_000, 7, 4, 2, 1]));
  assert.equal(diagram.incoming.length, 6);
  for (const side of [diagram.incoming, diagram.outgoing]) {
    assert.ok(side[0].labelY >= 27);
    assert.ok(side.at(-1).labelY <= diagram.height - 27);
    side.slice(1).forEach((row, index) => assert.ok(row.labelY - side[index].labelY >= 54));
  }
  const interest = diagram.incoming.find(row => row.value === 1);
  assert.equal(interest.markerHeight, 1.5);
  assert.ok(interest.guide.startsWith(`M 0 ${interest.labelY}`));
});

test('share charts preserve positive totals and chart area when folding smaller groups', () => {
  const rows = [160, 130, 95, 70, 40, 33, 21, 14, -50].map((value, index) => ({
    id: String(index), label: String(index), value, link: null,
  }));
  const donut = donutSlices(rows);
  assert.equal(donut.length, 7);
  assert.equal(donut.at(-1).value, 35);
  assert.ok(Math.abs(donut.reduce((sum, row) => sum + row.percent, 0) - 100) < 1e-8);
  const tileAreas = treemap(rows).reduce((sum, tile) => sum + tile.width * tile.height, 0);
  assert.ok(Math.abs(tileAreas - 10000) < 1e-8);
});

test('warranty helpers follow the calendar and describe the time left', async () => {
  const { coverageShare, termLabel, timeLeft, warrantyEnd, warrantyState } = await import('./warranty-data.ts');
  assert.equal(warrantyEnd('2026-03-02', 1, 'year'), '2027-03-02');
  assert.equal(warrantyEnd('2024-02-29', 1, 'year'), '2025-02-28');
  assert.equal(warrantyEnd('2026-08-31', 18, 'month'), '2028-02-29');
  assert.equal(warrantyEnd('2026-12-09', 90, 'day'), '2027-03-09');
  assert.equal(warrantyEnd('2026-12-09', null, null), null);
  const today = '2026-12-09';
  const states = ['2027-01-05', '2027-03-09', '2027-03-10', '2026-12-09', '2026-12-08', null]
    .map(expiresOn => warrantyState({ expiresOn }, today));
  assert.deepEqual(states, ['ending', 'ending', 'active', 'ending', 'expired', 'active']);
  const left = ['2027-01-05', '2027-06-30', '2034-02-14', '2026-12-09', '2026-12-08', '2026-09-02', '2025-10-09', null]
    .map(expiresOn => timeLeft({ expiresOn }, today));
  assert.deepEqual(left, ['27 days left', '6 months left', '7 years left', 'Ends today', '1 day ago', '3 months ago',
    '14 months ago', 'Lifetime']);
  assert.equal(termLabel({ termLength: 2, termUnit: 'year' }), '2-year warranty');
  assert.equal(termLabel({ termLength: null, termUnit: null }), 'Lifetime warranty');
  assert.equal(coverageShare({ purchasedOn: '2026-06-09', expiresOn: '2027-06-09' }, today).toFixed(2), '0.50');
  assert.equal(coverageShare({ purchasedOn: '2020-01-01', expiresOn: '2021-01-01' }, today), 1);
});

test('pending purchases can join a reimbursement without admitting transfers or tracked purchases', async () => {
  const { canTrackReimbursement } = await import('./finance.ts');
  const categories = [{ id: 'move', kind: 'transfer' }];
  const purchase = { amount: -5000, pending: true };
  assert.equal(canTrackReimbursement(purchase, categories), true);
  for (const invalid of [{amount: 5000}, {amount: 0}, {transfer: true}, {categoryId: 'move'},
                         {refund: {status: 'due'}}, {reimbursement: {role: 'purchase'}}]) {
    assert.equal(canTrackReimbursement({...purchase, ...invalid}, categories), false);
  }
});

test('reimbursement changes relabel purchases, linked payments and suggested payments', async () => {
  const { reimbursementBadges } = await import('./finance.ts');
  const waiting = { id: 'g', remaining: 5000, purchases: [{ id: 'buy' }], payments: [],
    candidates: [{ id: 'match', pending: false }, { id: 'later', pending: true }] };
  const settled = { id: 'g', remaining: 0, purchases: [{ id: 'buy' }], payments: [{ id: 'match' }], candidates: [] };
  assert.deepEqual(reimbursementBadges(null, waiting), {
    match: { id: 'g', role: 'possible', status: 'possible' },
    buy: { id: 'g', role: 'purchase', status: 'due', remaining: 5000 },
  });
  assert.deepEqual(reimbursementBadges(waiting, settled), {
    later: null, match: { id: 'g', role: 'payment', status: 'linked' },
    buy: { id: 'g', role: 'purchase', status: 'reimbursed', remaining: 0 },
  });
  assert.deepEqual(reimbursementBadges(settled, null), { buy: null, match: null });
});

test('warranty claims move from open to a settled or rejected end', async () => {
  const { claimStep, claimSteps } = await import('./warranty-data.ts');
  assert.equal(claimStep('none').stage, 'none');
  assert.equal(claimStep(undefined).id, 'none');
  assert.equal(claimStep('awaiting_refund').label, 'Awaiting refund');
  assert.deepEqual(claimSteps.filter(step => step.stage === 'open').map(step => step.id),
    ['filed', 'awaiting_return', 'awaiting_refund', 'awaiting_replacement']);
  assert.deepEqual(claimSteps.filter(step => step.stage === 'settled').map(step => step.id), ['refunded', 'replaced']);
  assert.equal(claimStep('rejected').stage, 'rejected');
  // Every status sits on one of the three steps of the claim path, and "no claim" on none of them.
  assert.deepEqual(claimSteps.map(step => step.step), [0, 1, 2, 2, 2, 3, 3, 3]);
  assert.equal(claimStep('awaiting_replacement').short, 'Replacement');
});

test('refund exchange gains and losses remain separate from category spending and net cash balances', () => {
  const exchange = refundExchangeTotals([{fx: 667}, {fx: -2001}]);
  assert.deepEqual(exchange, {gains: 667, losses: -2001, net: -1334});
  const diagram = sankey([], [], exchange);
  assert.deepEqual(diagram.incoming.map(row => [row.label, row.value]), [
    ['Exchange gains', 667], ['Cash shortfall', 1334],
  ]);
  assert.deepEqual(diagram.outgoing.map(row => [row.label, row.value]), [['Exchange losses', 2001]]);
  const offset = sankey([], [], refundExchangeTotals([{fx: 100}, {fx: -100}]));
  assert.equal(offset.total, 100);
  assert.equal(offset.outgoing.length, 1);
});
