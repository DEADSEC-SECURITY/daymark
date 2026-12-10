import { UrlMatcher, UrlMatchResult } from '@angular/router';

export const researchPages = [
  {id: 'overview', label: 'Overview'},
  {id: 'valuation', label: 'Valuation'},
  {id: 'growth', label: 'Growth outlook'},
  {id: 'performance', label: 'Past performance'},
  {id: 'health', label: 'Financial health'},
  {id: 'dividends', label: 'Dividends'},
  {id: 'ownership', label: 'Ownership & management'},
  {id: 'news', label: 'News & filings'},
] as const;

export type ResearchPage = typeof researchPages[number]['id'];

export const companyResearchRoute: UrlMatcher = (segments): UrlMatchResult | null => {
  const [investments, company, symbol, page] = segments;
  if (segments.length < 3 || segments.length > 4 || investments.path !== 'investments' || company.path !== 'company') return null;
  if (page) return {consumed: segments, posParams: {symbol, page}};
  return {consumed: segments, posParams: {symbol}};
};
