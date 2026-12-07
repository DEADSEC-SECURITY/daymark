import { type Category, type CategoryKind } from './finance';

type Group = readonly [kind: CategoryKind, id: string, name: string, tone: string,
  children: readonly (readonly [id: string, name: string])[]];

const groups: Group[] = [
  ['income', 'income', 'Income', 'lavender', [
    ['paychecks', 'Paychecks'], ['interest', 'Interest'], ['business-income', 'Business Income'], ['other-income', 'Other Income'],
    ['investment-income', 'Investments'], ['dividends-capital-gains', 'Dividends & Capital Gains'],
  ]],
  ['expense', 'gifts-donations', 'Gifts & Donations', 'clay', [['charity', 'Charity'], ['gifts', 'Gifts']]],
  ['expense', 'auto-transport', 'Auto & Transport', 'blue', [
    ['auto-payment', 'Auto Payment'], ['public-transit', 'Public Transit'], ['gas', 'Gas'], ['auto-maintenance', 'Auto Maintenance'],
    ['parking-tolls', 'Parking & Tolls'], ['taxi-ride-shares', 'Taxi & Ride Shares'],
  ]],
  ['expense', 'housing', 'Housing', 'stone', [['mortgage', 'Mortgage'], ['rent', 'Rent'], ['home-improvement', 'Home Improvement']]],
  ['expense', 'bills-utilities', 'Bills & Utilities', 'aqua', [
    ['garbage', 'Garbage'], ['water', 'Water'], ['gas-electric', 'Gas & Electric'], ['internet-cable', 'Internet & Cable'], ['phone', 'Phone'],
  ]],
  ['expense', 'food-dining', 'Food & Dining', 'teal', [
    ['groceries', 'Groceries'], ['restaurants-bars', 'Restaurants & Bars'], ['coffee-shops', 'Coffee Shops'],
  ]],
  ['expense', 'travel-lifestyle', 'Travel & Lifestyle', 'blue', [
    ['entertainment-recreation', 'Entertainment & Recreation'], ['personal', 'Personal'], ['pets', 'Pets'], ['fun-money', 'Fun Money'],
  ]],
  ['expense', 'travel', 'Travel', 'blue', [
    ['flights', 'Flights'], ['hotels', 'Hotels'], ['car-rentals', 'Car Rentals'], ['travel-vacation', 'Other Travel'],
  ]],
  ['expense', 'shopping-group', 'Shopping', 'clay', [
    ['shopping', 'Shopping'], ['clothing', 'Clothing'], ['furniture-housewares', 'Furniture & Housewares'], ['electronics', 'Electronics'],
  ]],
  ['expense', 'children', 'Children', 'lavender', [['child-care', 'Child Care'], ['child-activities', 'Child Activities']]],
  ['expense', 'education-group', 'Education', 'blue', [['student-loans', 'Student Loans'], ['education', 'Education']]],
  ['expense', 'health-wellness', 'Health & Wellness', 'aqua', [
    ['medical', 'Medical Visits'], ['pharmacy', 'Pharmacy'], ['other-medical', 'Other Medical'], ['dentist', 'Dentist'], ['fitness', 'Fitness'],
  ]],
  ['expense', 'financial', 'Financial', 'stone', [
    ['loan-repayment', 'Loan Repayment'], ['financial-legal', 'Financial & Legal Services'], ['financial-fees', 'Financial Fees'],
    ['cash-atm', 'Cash & ATM'], ['insurance', 'Insurance'], ['taxes', 'Taxes'], ['fines', 'Fines'],
  ]],
  ['expense', 'other', 'Other', 'stone', [['check', 'Check'], ['miscellaneous', 'Miscellaneous']]],
  ['expense', 'business', 'Business', 'stone', [
    ['advertising-promotion', 'Advertising & Promotion'], ['business-utilities', 'Business Utilities & Communication'],
    ['employee-wages', 'Employee Wages & Contract Labor'], ['business-travel-meals', 'Business Travel & Meals'], ['business-auto', 'Business Auto Expenses'],
    ['business-insurance', 'Business Insurance'], ['office-supplies', 'Office Supplies & Expenses'], ['office-rent', 'Office Rent'], ['postage-shipping', 'Postage & Shipping'],
  ]],
  ['transfer', 'transfers', 'Transfers', 'stone', [
    ['transfer', 'Transfer'], ['credit-card-payment', 'Credit Card Payment'], ['balance-adjustments', 'Balance Adjustments'],
    ['sell', 'Sell'], ['buy', 'Buy'],
  ]],
];

export function seedCategories(): Category[] {
  return groups.flatMap(([kind, id, name, tone, children]) => [
    { id, name, tone, kind, parentId: null, group: true },
    ...children.map(([childId, childName]) => ({
      id: childId, name: childName, tone: childId === 'groceries' ? 'clay' : tone, kind, parentId: id,
    })),
  ]);
}
