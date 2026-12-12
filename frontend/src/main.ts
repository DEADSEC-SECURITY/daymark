import { Component, inject, isDevMode, provideAppInitializer } from '@angular/core';
import { bootstrapApplication } from '@angular/platform-browser';
import { provideRouter, Router, RouterOutlet } from '@angular/router';
import { provideServiceWorker } from '@angular/service-worker';
import { companyResearchRoute } from './app/company-research-routes';
import { Appearance } from './app/appearance';
import { iconProviders } from './app/icon';
import { PreviewStore } from './app/preview-store';
import { PwaUpdates } from './app/pwa-updates';
import { Shell } from './app/shell';

@Component({ selector: 'daymark-root', imports: [RouterOutlet], template: '<router-outlet />' })
class Daymark {}

bootstrapApplication(Daymark, {
  providers: [
    ...iconProviders,
    provideServiceWorker('ngsw-worker.js', {
      enabled: !isDevMode(),
      registrationStrategy: 'registerWhenStable:10000',
    }),
    provideAppInitializer(() => inject(PreviewStore).initialize()),
    provideAppInitializer(() => inject(Appearance).initialize()),
    provideAppInitializer(() => inject(PwaUpdates).start()),
    provideRouter([
      { path: 'sign-in', title: 'Sign in · Daymark', loadComponent: () => import('./app/sign-in') },
      {
        path: '', component: Shell, canActivate: [() => {
          const store = inject(PreviewStore);
          return !store.live || !!store.api.session() || inject(Router).parseUrl('/sign-in');
        }], children: [
          { path: 'overview', title: 'Overview · Daymark', loadComponent: () => import('./app/overview') },
          { path: 'accounts', title: 'Accounts · Daymark', loadComponent: () => import('./app/accounts') },
          { path: 'physical-assets', title: 'Physical assets · Daymark', loadComponent: () => import('./app/physical-assets') },
          { matcher: companyResearchRoute, title: 'Company research · Daymark', loadComponent: () => import('./app/company-research') },
          { path: 'investments', title: 'Investments · Daymark', loadComponent: () => import('./app/investments') },
          { path: 'transactions', title: 'Transactions · Daymark', loadComponent: () => import('./app/transactions') },
          { path: 'cash-flow', title: 'Cash flow · Daymark', data: {cashFlow: true}, loadComponent: () => import('./app/reports') },
          { path: 'budget', title: 'Budget · Daymark', loadComponent: () => import('./app/planning') },
          { path: 'reports', title: 'Reports · Daymark', loadComponent: () => import('./app/reports') },
          { path: 'taxes', title: 'Taxes · Daymark', loadComponent: () => import('./app/taxes') },
          { path: 'recurring', title: 'Recurring · Daymark', loadComponent: () => import('./app/recurring') },
          { path: 'review', title: 'Transaction review · Daymark', loadComponent: () => import('./app/review') },
          { path: 'goals', title: 'Savings goals · Daymark', loadComponent: () => import('./app/goals') },
          { path: 'goals/:goalId', title: 'Savings goal · Daymark', loadComponent: () => import('./app/goals') },
          { path: 'debts', title: 'Debts · Daymark', loadComponent: () => import('./app/debts') },
          { path: 'warranties', title: 'Warranties · Daymark', loadComponent: () => import('./app/warranties') },
          { path: 'settings', loadComponent: () => import('./app/settings'), children: [
            { path: 'general', title: 'General · Daymark settings', loadComponent: () => import('./app/general-settings') },
            { path: 'categories', title: 'Categories · Daymark settings', loadComponent: () => import('./app/category-settings') },
            { path: 'data', title: 'Data · Daymark settings', loadComponent: () => import('./app/data-settings') },
            { path: 'taxes', title: 'Taxes · Daymark settings', loadComponent: () => import('./app/tax-settings') },
            { path: 'notifications', title: 'Notifications · Daymark settings', loadComponent: () => import('./app/notification-settings') },
            { path: 'ai', title: 'AI features · Daymark settings', loadComponent: () => import('./app/ai-settings') },
            { path: 'api', title: 'API · Daymark settings', data: {integration: 'api'}, loadComponent: () => import('./app/integration-settings') },
            { path: 'mcp', title: 'MCP · Daymark settings', data: {integration: 'mcp'}, loadComponent: () => import('./app/integration-settings') },
            { path: '', pathMatch: 'full', redirectTo: 'general' },
          ] },
          { path: 'categories', pathMatch: 'full', redirectTo: 'settings/categories' },
          { path: 'admin', canActivate: [() =>
            inject(PreviewStore).api.session()?.admin === true || inject(Router).parseUrl('/overview'),
          ], loadComponent: () => import('./app/admin-settings'), children: [
            { path: 'api-keys', title: 'API keys · Daymark admin', loadComponent: () => import('./app/admin-keys') },
            { path: 'bank-connections', title: 'Bank connections · Daymark admin', loadComponent: () => import('./app/admin-bank-connections') },
            { path: 'ai-providers', title: 'AI providers · Daymark admin', loadComponent: () => import('./app/admin-ai-providers') },
            { path: 'ai-features', title: 'AI features · Daymark admin', loadComponent: () => import('./app/admin-ai-features') },
            { path: 'email', title: 'Email · Daymark admin', loadComponent: () => import('./app/admin-email') },
            { path: 'users', title: 'Users · Daymark admin', loadComponent: () => import('./app/admin-users') },
            { path: '', pathMatch: 'full', redirectTo: 'api-keys' },
          ] },
          { path: 'sharing', title: 'Sharing · Daymark', loadComponent: () => import('./app/sharing') },
          { path: '', pathMatch: 'full', redirectTo: 'overview' },
          { path: '**', redirectTo: 'overview' },
        ],
      },
    ]),
  ],
}).catch((error: unknown) => console.error(error));
