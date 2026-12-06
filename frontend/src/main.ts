import { Component, inject, isDevMode, provideAppInitializer } from '@angular/core';
import { bootstrapApplication } from '@angular/platform-browser';
import { provideRouter, Router, RouterOutlet } from '@angular/router';
import { provideServiceWorker } from '@angular/service-worker';
import { iconProviders } from './app/icon';
import { PreviewStore } from './app/preview-store';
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
    provideRouter([
      { path: 'sign-in', title: 'Sign in · Daymark', loadComponent: () => import('./app/sign-in') },
      {
        path: '', component: Shell, canActivate: [() => {
          const store = inject(PreviewStore);
          return !store.live || !!store.api.session() || inject(Router).parseUrl('/sign-in');
        }], children: [
          { path: 'overview', title: 'Overview · Daymark', loadComponent: () => import('./app/overview') },
          { path: 'accounts', title: 'Accounts · Daymark', loadComponent: () => import('./app/accounts') },
          { path: 'transactions', title: 'Transactions · Daymark', loadComponent: () => import('./app/transactions') },
          { path: 'cash-flow', title: 'Cash flow · Daymark', data: {mode: 'cash-flow'}, loadComponent: () => import('./app/planning') },
          { path: 'budget', title: 'Budget · Daymark', data: {mode: 'budget'}, loadComponent: () => import('./app/planning') },
          { path: 'reports', title: 'Reports · Daymark', loadComponent: () => import('./app/reports') },
          { path: 'recurring', title: 'Recurring · Daymark', loadComponent: () => import('./app/recurring') },
          { path: 'review', title: 'Transaction review · Daymark', loadComponent: () => import('./app/review') },
          { path: 'goals', title: 'Savings goals · Daymark', loadComponent: () => import('./app/goals') },
          { path: 'settings', title: 'Settings · Daymark', loadComponent: () => import('./app/settings') },
          { path: 'categories', pathMatch: 'full', redirectTo: 'settings' },
          { path: 'sharing', title: 'Sharing · Daymark', loadComponent: () => import('./app/sharing') },
          { path: '', pathMatch: 'full', redirectTo: 'overview' },
          { path: '**', redirectTo: 'overview' },
        ],
      },
    ]),
  ],
}).catch((error: unknown) => console.error(error));
